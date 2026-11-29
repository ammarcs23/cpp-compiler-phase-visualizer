"""Phase 6 view: code generation.

A control bar (number of registers, which three-address code to start from, peephole on / off) and the tabs:
Assembly, Allocation Trace (register / address descriptors step by step), Stack Frames, Peephole,
Execution (run the generated code on the simulator), Registers (what the number of registers costs),
Machine (the instruction set and the data section) and Techniques.
"""
from __future__ import annotations

from typing import Callable, Optional, Sequence

import customtkinter as ctk

from compiler.codegen import (CONCEPTS, PEEPHOLE_RULES, CodegenOptions, CodegenResult, FrameInfo, compare_registers,
                              generate_code)
from compiler.machine import REFERENCE, STACK_TOP, WORD, RunResult, simulate
from compiler.pipeline import CompilationResult
from compiler.tacvm import VMError, run as run_tac

from .theme import MONO, C, P
from .widgets import Banner, DataTable, TabRows, make_box, set_text

Range = tuple[int, int, int]
SRC_OPTIONS = ("Optimized code", "Original code")


def _muted(master, text: str, wrap: int = 600) -> ctk.CTkLabel:
    return ctk.CTkLabel(master, text=text, anchor="w", justify="left", text_color=C("muted"),
                        font=ctk.CTkFont(size=12), wraplength=wrap)


def parse_inputs(text: str) -> list:
    out: list = []
    for tok in text.replace(",", " ").split():
        try:
            out.append(int(tok))
        except ValueError:
            try:
                out.append(float(tok))
            except ValueError:
                out.append(tok)
    return out


# --------------------------------------------------------------------------- pages
class AssemblyPage(ctk.CTkFrame):
    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.cg: Optional[CodegenResult] = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 2))
        ctk.CTkButton(top, text="Copy assembly", width=120, height=26, command=self._copy).pack(side="right", padx=(8, 0))
        self.stats = ctk.CTkLabel(top, text="", anchor="w", font=ctk.CTkFont(size=12, weight="bold"), wraplength=480,
                                  justify="left")
        self.stats.pack(side="left", fill="x", expand=True)
        _muted(self, "The generated program for the register machine. Select a line to see which C++ statement it "
                     "comes from. A comment tells which three-address instruction produced the line.").grid(
            row=1, column=0, sticky="w", pady=(0, 6))
        self.table = DataTable(
            self, columns=(("no", "#", 40, "center"), ("code", "Assembly", 300, "w"), ("why", "Comment", 280, "w")),
            stretch="why", on_select=self._picked, rows=16)
        self.table.grid(row=2, column=0, sticky="nsew")
        self.src: dict[str, int] = {}
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"label": "c_keyword", "dir": "muted", "comment": "muted", "ins": "text",
                                   "func": "accent"})

    def clear(self) -> None:
        self.table.clear()
        self.stats.configure(text="")
        self.src = {}
        self.cg = None

    def show(self, cg: CodegenResult) -> None:
        self.clear()
        self.cg = cg
        n = 0
        for k, ln in enumerate(cg.lines):
            if ln.kind == "blank":
                continue
            n += 1
            tag = ln.kind
            text = ln.text if ln.kind in ("label", "dir") else ("    " + ln.text if ln.kind == "ins" else "; " + ln.text)
            if ln.kind == "comment" and ln.text.startswith("function"):
                tag = "func"
            self.table.add(str(k), (n if ln.kind == "ins" else "", text, ln.comment), tag=tag)
            if ln.src >= 0:
                self.src[str(k)] = ln.src
        st = cg.stats
        self.stats.configure(
            text=f"{st['tac']} three-address → {st['asm']} machine instructions  ·  "
                 f"{st['loads']} loads, {st['stores']} stores, {st['spills']} spills")

    def _copy(self) -> None:
        if self.cg is not None:
            self.clipboard_clear()
            self.clipboard_append(self.cg.text)
            self.stats.configure(text="Assembly copied to the clipboard.")

    def _picked(self, iid: str) -> None:
        k = self.src.get(iid)
        if self.cg is None or k is None or k >= len(self.cg.steps):
            self.on_highlight([])
            return
        st = self.cg.steps[k]
        self.on_highlight([(st.line, st.col or 1, st.length)] if st.line else [])


class TracePage(ctk.CTkFrame):
    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.cg: Optional[CodegenResult] = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=3)
        self.grid_rowconfigure(2, weight=2)
        _muted(self, "How the registers were used, one three-address instruction at a time. Select a row: below you "
                     "see the reasoning (getReg), the register descriptor and the address descriptor. "
                     "A star * means the value is only in the register (memory is out of date).").grid(
            row=0, column=0, sticky="w", pady=(0, 6))
        self.table = DataTable(
            self, columns=(("no", "#", 36, "center"), ("fn", "Function", 86, "w"), ("tac", "Three-address code", 190, "w"),
                           ("asm", "Machine code", 330, "w")), stretch="asm", on_select=self._picked, rows=10)
        self.table.grid(row=1, column=0, sticky="nsew")
        self.box = make_box(self, font_size=12)
        self.box.grid(row=2, column=0, sticky="nsew", pady=(6, 0))
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"ins": "text", "block": "accent"})
        for tag, key in (("head", "accent"), ("ok", "ok"), ("warn", "warn"), ("muted", "muted"), ("code", "c_operator")):
            self.box.tag_config(tag, foreground=P(key))

    def clear(self) -> None:
        self.table.clear()
        set_text(self.box, [])
        self.cg = None

    def show(self, cg: CodegenResult) -> None:
        self.clear()
        self.cg = cg
        for st in cg.steps:
            self.table.add(str(st.index), (st.index + 1, st.func.replace("(globals)", "__globals"), st.tac,
                                           "   |   ".join(st.asm)), tag=st.kind)
        if cg.steps:
            self.table.select("0")

    def _picked(self, iid: str) -> None:
        if self.cg is None:
            return
        st = self.cg.steps[int(iid)]
        self.on_highlight([(st.line, st.col or 1, st.length)] if st.line else [])
        chunks: list[tuple[str, Optional[str]]] = [(st.tac + "\n", "head")]
        if st.asm:
            chunks += [("emits:\n", "muted")] + [("    " + a + "\n", "code") for a in st.asm]
        chunks.append(("\nwhat the generator decided:\n", "muted"))
        if st.notes:
            chunks += [("  • " + n + "\n", None) for n in st.notes]
        else:
            chunks.append(("  (nothing special)\n", "muted"))
        chunks.append(("\nregister descriptor (after this step):\n", "muted"))
        k = self.cg.options.registers
        for r in (f"R{i}" for i in range(k)):
            v = st.regs.get(r, "")
            chunks.append((f"    {r}: ", "head"))
            chunks.append((v if v else "—", None if v else "muted"))
            chunks.append(("\n", None))
        chunks.append(("\naddress descriptor (values that are in registers):\n", "muted"))
        if st.where:
            chunks += [(f"    {n}: {w}\n", None) for n, w in st.where.items()]
        else:
            chunks.append(("    (everything is in memory)\n", "muted"))
        set_text(self.box, chunks)


class FramePage(ctk.CTkFrame):
    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.cg: Optional[CodegenResult] = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        _muted(self, "The stack frame of a function while it runs: the caller's arguments above FP, then the return "
                     "address and the saved FP, then the function's own locals, arrays and spilled temporaries.").grid(
            row=0, column=0, sticky="w", pady=(0, 6))
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        ctk.CTkLabel(top, text="Function:", text_color=C("muted")).pack(side="left")
        self.menu = ctk.CTkOptionMenu(top, values=["-"], command=self._pick, width=180, height=28)
        self.menu.pack(side="left", padx=8)
        self.info = ctk.CTkLabel(top, text="", text_color=C("muted"), font=ctk.CTkFont(size=12))
        self.info.pack(side="left", padx=6)
        self.table = DataTable(
            self, columns=(("where", "Address", 70, "center"), ("name", "Contents", 150, "w"), ("kind", "Kind", 150, "w"),
                           ("size", "Bytes", 58, "center"), ("note", "Note", 240, "w")), stretch="note", rows=8)
        self.table.grid(row=2, column=0, sticky="ew")
        self.box = make_box(self, font_size=12, wrap="none")
        self.box.grid(row=3, column=0, sticky="nsew", pady=(6, 0))
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"argument": "c_keyword", "return address": "warn", "saved FP": "warn",
                                   "local": "text", "array": "c_operator", "spilled temporary": "err"})
        self.box.tag_config("head", foreground=P("accent"))
        self.box.tag_config("muted", foreground=P("muted"))

    def clear(self) -> None:
        self.table.clear()
        set_text(self.box, [])
        self.cg = None

    def show(self, cg: CodegenResult) -> None:
        self.cg = cg
        names = [f.func for f in cg.frames]
        self.menu.configure(values=names or ["-"])
        pick = "main" if "main" in names else (names[0] if names else "-")
        self.menu.set(pick)
        self._pick(pick)

    def _pick(self, name: str) -> None:
        self.table.clear()
        if self.cg is None:
            return
        fr = next((f for f in self.cg.frames if f.func == name), None)
        if fr is None:
            return
        for k, s in enumerate(fr.slots):
            self.table.add(str(k), (s.where, s.name, s.kind, s.size, s.note), tag=s.kind)
        self.info.configure(text=f"{len(fr.params)} argument(s) · frame of {fr.size} bytes below FP")
        set_text(self.box, self._diagram(fr))

    @staticmethod
    def _diagram(fr: FrameInfo) -> list[tuple[str, Optional[str]]]:
        out: list[tuple[str, Optional[str]]] = [("higher addresses (older)\n", "muted")]
        width = 34
        out.append(("   ┌" + "─" * width + "┐\n", None))
        for s in fr.slots:
            label = f"{s.name}" if s.kind not in ("return address", "saved FP") else s.name
            body = f" {label}"
            if s.kind == "array":
                body += f"  ({s.size} bytes)"
            out.append((f"   │{body:<{width - 8}}{s.where:>7} │\n", None))
            out.append(("   ├" + "─" * width + "┤\n", None))
        out.append((f"   │{' SP points here after the prologue':<{width}}│\n", "head"))
        out.append(("   └" + "─" * width + "┘\n", None))
        out.append(("lower addresses (the stack grows down)\n", "muted"))
        return out


class PeepPage(ctk.CTkFrame):
    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.cg: Optional[CodegenResult] = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self.grid_rowconfigure(5, weight=2)
        self.stats = ctk.CTkLabel(self, text="", anchor="w", font=ctk.CTkFont(size=13, weight="bold"))
        self.stats.grid(row=0, column=0, sticky="w", pady=(0, 2))
        _muted(self, "Peephole optimization: a small window slides over the finished assembly and replaces wasteful "
                     "patterns. A label stops every pattern, because a jump may arrive there.").grid(
            row=1, column=0, sticky="w", pady=(0, 6))
        self.table = DataTable(
            self, columns=(("no", "#", 34, "center"), ("fn", "Function", 86, "w"), ("rule", "Rule", 140, "w"),
                           ("before", "Before", 190, "w"), ("after", "After", 170, "w")), stretch="after",
            on_select=self._picked, rows=5)
        self.table.grid(row=2, column=0, sticky="nsew")
        self.why = ctk.CTkLabel(self, text="", anchor="w", justify="left", text_color=C("muted"),
                                font=ctk.CTkFont(size=12), wraplength=600)
        self.why.grid(row=3, column=0, sticky="w", pady=(6, 0))
        ctk.CTkLabel(self, text="THE RULES  (applied again and again until nothing changes)", text_color=C("muted"),
                     font=ctk.CTkFont(size=11, weight="bold")).grid(row=4, column=0, sticky="w", pady=(6, 3))
        self.rules = DataTable(self, columns=(("rule", "Rule", 160, "w"), ("pat", "Pattern", 270, "w"),
                                              ("rep", "Replaced by", 220, "w")), stretch="rep", rows=7)
        self.rules.grid(row=5, column=0, sticky="nsew")
        for k, (a, b, c) in enumerate(PEEPHOLE_RULES):
            self.rules.add(str(k), (a, b, c))
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"ev": "text"})

    def clear(self) -> None:
        self.table.clear()
        self.stats.configure(text="")
        self.why.configure(text="")
        self.cg = None

    def show(self, cg: CodegenResult) -> None:
        self.clear()
        self.cg = cg
        for k, e in enumerate(cg.peeps):
            self.table.add(str(k), (k + 1, e.func, e.rule, "  ;  ".join(e.before), "  ;  ".join(e.after) or "(removed)"), tag="ev")
        before, after = cg.stats["asm_before_peephole"], cg.stats["asm"]
        if not cg.options.peephole:
            self.stats.configure(text="The peephole optimizer is switched off (see the bar above).", text_color=C("muted"))
        elif not cg.peeps:
            self.stats.configure(text="Nothing to clean up: no wasteful pattern was found.", text_color=C("muted"))
        else:
            self.stats.configure(text=f"{len(cg.peeps)} rewrites: {before} → {after} instructions", text_color=C("ok"))

    def _picked(self, iid: str) -> None:
        if self.cg is not None:
            self.why.configure(text="Why: " + self.cg.peeps[int(iid)].why)


class ExecutionPage(ctk.CTkFrame):
    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.cg: Optional[CodegenResult] = None
        self.result: Optional[CompilationResult] = None
        self.run: Optional[RunResult] = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        ctk.CTkButton(bar, text="▶ Run the machine code", width=170, height=30, command=self.run_now).pack(side="left")
        ctk.CTkLabel(bar, text="input values:", text_color=C("muted"), font=ctk.CTkFont(size=12)).pack(side="left", padx=(12, 4))
        self.inputs = ctk.CTkEntry(bar, width=150, height=28, placeholder_text="e.g.  5 7 2.5")
        self.inputs.pack(side="left")
        self.verdict = ctk.CTkLabel(self, text="", anchor="w", justify="left", wraplength=640,
                                    font=ctk.CTkFont(size=12, weight="bold"))
        self.verdict.grid(row=1, column=0, columnspan=2, sticky="w")
        self.out = make_box(self, height=84, font_size=12)
        self.out.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(4, 6))
        self.table = DataTable(
            self, columns=(("n", "Step", 44, "center"), ("pc", "PC", 40, "center"), ("ins", "Instruction", 190, "w"),
                           ("chg", "Changed", 110, "w"), ("note", "Memory / output", 170, "w")), stretch="note",
            on_select=self._picked, rows=10)
        self.table.grid(row=3, column=0, sticky="nsew")
        self.state = make_box(self, font_size=11, wrap="none")
        self.state.configure(width=230)
        self.state.grid(row=3, column=1, sticky="ns", padx=(6, 0))
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"ok": "text", "jump": "c_operator", "call": "accent", "out": "ok"})
        self.state.tag_config("head", foreground=P("accent"))
        self.state.tag_config("muted", foreground=P("muted"))
        self.state.tag_config("hot", foreground=P("warn"))
        self.out.tag_config("err", foreground=P("err"))

    def clear(self) -> None:
        self.table.clear()
        set_text(self.out, [])
        set_text(self.state, [])
        self.verdict.configure(text="")
        self.run = None

    def show(self, cg: CodegenResult, result: CompilationResult) -> None:
        self.clear()
        self.cg, self.result = cg, result
        needs_input = any(i.op == "read" for i in cg.source_tac)
        if needs_input:
            self.verdict.configure(text="This program reads input: type the values above and press Run.", text_color=C("muted"))
        else:
            self.run_now()

    def run_now(self) -> None:
        if self.cg is None or self.cg.program is None:
            self.verdict.configure(text="There is no program to run (the assembler rejected the code).", text_color=C("err"))
            return
        inputs = parse_inputs(self.inputs.get())
        res = simulate(self.cg.program, list(inputs))
        self.run = res
        self.table.clear()
        for s in res.trace:
            tag = "out" if s.out else ("call" if s.note.startswith(("call", "return")) else ("jump" if "jump" in s.note else "ok"))
            extra = []
            if s.writes:
                extra.append(", ".join(f"[{a:#x}]={v}" for a, v in s.writes[:2]))
            if s.out:
                extra.append("prints " + repr(s.out))
            if s.note:
                extra.append(s.note)
            self.table.add(str(s.n - 1), (s.n, s.pc, s.text, ", ".join(s.changed), "  ".join(extra)), tag=tag)
        chunks: list[tuple[str, Optional[str]]] = [(res.text if res.text else "(no output)", None if res.text else None)]
        if res.error:
            chunks.append(("\n✖ " + res.error, "err"))
        set_text(self.out, chunks)
        same = ""
        color = "ok" if res.ok else "err"
        if self.result is not None and self.result.icg is not None:
            try:
                want = "".join(run_tac(self.cg.source_icg or self.result.icg, list(inputs)))
                if res.ok and want == res.text:
                    same = "  ·  same output as the three-address code ✔"
                elif res.ok:
                    same = "   ·   ⚠ the output differs from the three-address code"
                    color = "warn"
            except (VMError, KeyError, IndexError, ValueError):
                same = ""
        self.verdict.configure(
            text=(f"{res.steps} executed · {res.loads} loads · {res.stores} stores · stack {res.max_stack} bytes" + same) if res.ok else f"Stopped: {res.error}  (after {res.steps} instructions)",
            text_color=C(color))
        if res.trace:
            self.table.select("0")
            self._picked("0")

    def _picked(self, iid: str) -> None:
        if self.run is None or self.cg is None or self.cg.program is None:
            return
        n = int(iid)
        if n >= len(self.run.trace):
            return
        step = self.run.trace[n]
        names = self.run.reg_names
        mem = dict(self.cg.program.memory)
        for s in self.run.trace[:n + 1]:
            for a, v in s.writes:
                mem[a] = v
        chunks: list[tuple[str, Optional[str]]] = [(f"after step {step.n}:  {step.text}\n\n", "head"), ("registers\n", "muted")]
        for nm, v in zip(names, step.regs):
            chunks.append((f"  {nm:<3} {v}\n", "hot" if nm in step.changed else None))
        sp, fp = step.regs[-2], step.regs[-1]
        chunks.append(("\nstack  (top = lowest address)\n", "muted"))
        a = sp
        shown = 0
        while a < STACK_TOP and shown < 14:
            mark = "  ← SP" if a == sp else ""
            mark += "  ← FP" if a == fp else ""
            v = mem.get(a, 0)
            chunks.append((f"  {a:#x}  {v}{mark}\n", "hot" if any(a == w[0] for w in step.writes) else None))
            a += WORD
            shown += 1
        if a < STACK_TOP:
            chunks.append(("  …\n", "muted"))
        set_text(self.state, chunks)


class RegistersPage(ctk.CTkFrame):
    """Compile with 3 .. 8 registers and compare the memory traffic."""

    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        _muted(self, "The same program compiled with 3 to 8 registers. With fewer registers more values must be kept in "
                     "memory: more spills, more loads and stores, longer code.").grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.note = ctk.CTkLabel(self, text="", anchor="w", font=ctk.CTkFont(size=13, weight="bold"))
        self.note.grid(row=1, column=0, sticky="w", pady=(0, 4))
        self.table = DataTable(
            self, columns=(("k", "Registers", 76, "center"), ("asm", "Instructions", 90, "center"),
                           ("ld", "Loads", 60, "center"), ("st", "Stores", 60, "center"), ("sp", "Spills", 60, "center"),
                           ("bar", "Memory instructions", 260, "w")), stretch="bar", rows=6)
        self.table.grid(row=2, column=0, sticky="nsew")
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"row": "text", "cur": "accent"})

    def clear(self) -> None:
        self.table.clear()
        self.note.configure(text="")

    def show(self, cg: CodegenResult, source) -> None:
        self.clear()
        rows = compare_registers(source, (3, 4, 5, 6, 7, 8), cg.options.peephole)
        top = max((r["loads"] + r["stores"] for r in rows), default=1) or 1
        for r in rows:
            n = r["loads"] + r["stores"]
            self.table.add(str(r["registers"]), (r["registers"], r["asm"], r["loads"], r["stores"], r["spills"],
                                                 "█" * max(1, round(24 * n / top)) + f"  {n}"),
                           tag="cur" if r["registers"] == cg.options.registers else "row")
        first, last = rows[0], rows[-1]
        self.note.configure(text=f"3 registers: {first['loads'] + first['stores']} memory instructions   ·   "
                                 f"8 registers: {last['loads'] + last['stores']}   (current: {cg.options.registers}, in blue)")


class MachinePage(ctk.CTkFrame):
    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=3)
        self.grid_rowconfigure(3, weight=2)
        _muted(self, "The target machine: 8 general registers R0-R7, SP, FP, a word of 8 bytes, a downward-growing stack. "
                     "Arguments are pushed left to right, the result comes back in R0, all registers are caller-saved.").grid(
            row=0, column=0, sticky="w", pady=(0, 6))
        self.ref = DataTable(self, columns=(("ins", "Instruction", 210, "w"), ("what", "What it does", 280, "w"),
                                            ("ex", "Example", 150, "w")), stretch="what", rows=9)
        self.ref.grid(row=1, column=0, sticky="nsew")
        ctk.CTkLabel(self, text="DATA SECTION  (globals and text constants of this program)", text_color=C("muted"),
                     font=ctk.CTkFont(size=11, weight="bold")).grid(row=2, column=0, sticky="w", pady=(8, 3))
        self.data = DataTable(self, columns=(("lab", "Label", 90, "w"), ("dir", "Directive", 110, "w"),
                                             ("what", "Meaning", 330, "w")), stretch="what", rows=5)
        self.data.grid(row=3, column=0, sticky="nsew")
        for k, (a, b, c) in enumerate(REFERENCE):
            self.ref.add(str(k), (a, b, c))
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.ref.refresh_theme()
        self.data.refresh_theme()

    def clear(self) -> None:
        self.data.clear()

    def show(self, cg: CodegenResult) -> None:
        self.data.clear()
        for k, (lab, d, what) in enumerate(cg.data):
            self.data.add(str(k), (lab, d, what))


class ConceptsPage(ctk.CTkFrame):
    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.box = make_box(self, font_size=13)
        self.box.grid(row=0, column=0, sticky="nsew")
        self.refresh_theme()
        chunks: list[tuple[str, Optional[str]]] = []
        for title, body in CONCEPTS:
            chunks += [(title + "\n", "head"), (body + "\n\n", None)]
        set_text(self.box, chunks)

    def refresh_theme(self) -> None:
        self.box.tag_config("head", foreground=P("accent"))


# ---------------------------------------------------------------------------- view
class CodegenView(ctk.CTkFrame):
    TAB_ROWS = (("Assembly", "Allocation Trace", "Stack Frames", "Peephole"),
                ("Execution", "Registers", "Machine", "Techniques"))

    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.result: Optional[CompilationResult] = None
        self.cg: Optional[CodegenResult] = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        self.banner = Banner(self)
        self.banner.grid(row=0, column=0, sticky="ew")
        # ---- options
        opt = ctk.CTkFrame(self, fg_color="transparent")
        opt.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        ctk.CTkLabel(opt, text="Registers", text_color=C("muted"), font=ctk.CTkFont(size=12)).pack(side="left")
        self.regs = ctk.CTkOptionMenu(opt, values=[str(k) for k in range(3, 9)], width=64, height=28, command=lambda _v: self._regen())
        self.regs.set("4")
        self.regs.pack(side="left", padx=(6, 14))
        ctk.CTkLabel(opt, text="Start from", text_color=C("muted"), font=ctk.CTkFont(size=12)).pack(side="left")
        self.source = ctk.CTkOptionMenu(opt, values=list(SRC_OPTIONS), width=140, height=28, command=lambda _v: self._regen())
        self.source.pack(side="left", padx=(6, 14))
        self.peep = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(opt, text="Peephole", variable=self.peep, command=self._regen, width=20).pack(side="left")
        self.tabs = TabRows(self, self.TAB_ROWS, self._switch)
        self.tabs.grid(row=2, column=0, sticky="w", pady=8)
        host = ctk.CTkFrame(self, fg_color="transparent")
        host.grid(row=3, column=0, sticky="nsew")
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self.asm = AssemblyPage(host, on_highlight)
        self.trace = TracePage(host, on_highlight)
        self.frames = FramePage(host)
        self.peeps = PeepPage(host)
        self.exec = ExecutionPage(host)
        self.regcmp = RegistersPage(host)
        self.machine = MachinePage(host)
        self.concepts = ConceptsPage(host)
        self.pages = {"Assembly": self.asm, "Allocation Trace": self.trace, "Stack Frames": self.frames,
                      "Peephole": self.peeps, "Execution": self.exec, "Registers": self.regcmp,
                      "Machine": self.machine, "Techniques": self.concepts}
        for page in self.pages.values():
            page.grid(row=0, column=0, sticky="nsew")
        self.tabs.set("Assembly")
        self._switch("Assembly")
        self.refresh_theme()
        self.show_empty()

    def _switch(self, name: str) -> None:
        self.pages[name].tkraise()

    def refresh_theme(self) -> None:
        self.banner.refresh_theme()
        for page in self.pages.values():
            if hasattr(page, "refresh_theme"):
                page.refresh_theme()

    def _clear(self) -> None:
        for page in (self.asm, self.trace, self.frames, self.peeps, self.exec, self.regcmp, self.machine):
            page.clear()
        self.cg = None

    def show_empty(self) -> None:
        self._clear()
        self.banner.set("info", "Press Compile to generate machine code.")

    def show(self, result: CompilationResult) -> None:
        self.result = result
        if result.icg is None:
            self._clear()
            self.banner.set("err", "Code generation was skipped: it needs the three-address code, so fix the errors "
                                   "of the earlier phases first.")
            return
        if result.codegen_error:
            self._clear()
            self.banner.set("err", "The code generator failed: " + result.codegen_error)
            return
        self.regs.set(str(result.codegen.options.registers) if result.codegen else "4")
        self.source.set(SRC_OPTIONS[0])
        self.peep.set(True)
        self._render(result.codegen)

    def _source(self):
        r = self.result
        if r is None or r.icg is None:
            return None
        if self.source.get() == SRC_OPTIONS[0] and r.opt is not None:
            return r.opt.after
        return r.icg

    def _regen(self) -> None:
        src = self._source()
        if src is None:
            return
        opts = CodegenOptions(int(self.regs.get()), "optimized" if self.source.get() == SRC_OPTIONS[0] else "original",
                              bool(self.peep.get()))
        try:
            cg = generate_code(src, opts)
        except Exception as e:
            self.banner.set("err", f"The code generator failed: {type(e).__name__}: {e}")
            return
        self._render(cg)

    def _render(self, cg: CodegenResult) -> None:
        self.cg = cg
        src = self._source()
        self.asm.show(cg)
        self.trace.show(cg)
        self.frames.show(cg)
        self.peeps.show(cg)
        self.machine.show(cg)
        self.regcmp.show(cg, src)
        if self.result is not None:
            self.exec.show(cg, self.result)
        st = cg.stats
        if cg.notes:
            self.banner.set("warn", f"Code generated, but {len(cg.notes)} instruction(s) are not supported: " + cg.notes[0])
        else:
            self.banner.set("ok", f"Generated {st['asm']} machine instructions for {st['functions']} function(s) with "
                                  f"{st['registers']} registers: {st['loads']} loads, {st['stores']} stores, "
                                  f"{st['spills']} spills, {st['peephole']} peephole rewrites.")