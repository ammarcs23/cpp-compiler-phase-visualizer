"""Phase 5 view: optimization.

Tabs: the code before and after side by side, the optimized code and its quadruples, the log of every
change, the pass switches (run again with some passes off), the liveness analysis, the optimized flow
graph, and the techniques explained.
"""
from __future__ import annotations

import difflib
from typing import Callable, Optional, Sequence

import customtkinter as ctk

from compiler.icg import ICGResult, Instr
from compiler.optimizer import LECTURE_EXAMPLES, NOTATION, PASSES, OptResult, optimize
from compiler.pipeline import CompilationResult

from .icg_view import CodePage, FlowPage, QuadPage
from .theme import MONO, C, P
from .widgets import Banner, DataTable, TabRows, make_box, set_text

Range = tuple[int, int, int]
PASS_COLORS = {
    "constprop": "accent", "copyprop": "accent", "fold": "accent", "algebra": "c_operator",
    "strength": "c_operator", "cse": "ok", "jumps": "warn", "unreachable": "warn", "licm": "c_keyword",
    "dce": "muted",
}
ALL_PASSES = "All passes"


def _muted(master, text: str, wrap: int = 580) -> ctk.CTkLabel:
    return ctk.CTkLabel(master, text=text, anchor="w", justify="left", text_color=C("muted"),
                        font=ctk.CTkFont(size=12), wraplength=wrap)


def _fmt(ins: Instr) -> str:
    return ins.text() if ins.op == "label" else "    " + ins.text()


def diff_rows(before: ICGResult, after: ICGResult) -> list[tuple[str, str, str, Optional[Instr]]]:
    """Line up the code before and after, function by function: (tag, before, after, instruction)."""
    rows: list[tuple[str, str, str, Optional[Instr]]] = []
    for f in before.functions:
        b = [i for i in before.instrs if i.func == f and i.op not in ("func", "endfunc")]
        a = [i for i in after.instrs if i.func == f and i.op not in ("func", "endfunc")]
        head = next((i for i in before.instrs if i.func == f and i.op == "func"), None)
        rows.append(("func", head.text() if head else f, head.text() if head else f, None))
        sm = difflib.SequenceMatcher(None, [x.text() for x in b], [x.text() for x in a], autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                rows += [("same", _fmt(b[i1 + k]), _fmt(a[j1 + k]), b[i1 + k]) for k in range(i2 - i1)]
            elif tag == "delete":
                rows += [("del", _fmt(x), "", x) for x in b[i1:i2]]
            elif tag == "insert":
                rows += [("add", "", _fmt(x), x) for x in a[j1:j2]]
            else:
                n = max(i2 - i1, j2 - j1)
                for k in range(n):
                    bx = b[i1 + k] if i1 + k < i2 else None
                    ax = a[j1 + k] if j1 + k < j2 else None
                    t = "chg" if (bx and ax) else ("del" if bx else "add")
                    rows.append((t, _fmt(bx) if bx else "", _fmt(ax) if ax else "", bx or ax))
    return rows


# --------------------------------------------------------------------------- pages
class BeforeAfterPage(ctk.CTkFrame):
    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.src: dict[str, Instr] = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self.stats = ctk.CTkLabel(self, text="", anchor="w", font=ctk.CTkFont(size=13, weight="bold"))
        self.stats.grid(row=0, column=0, sticky="w", pady=(0, 2))
        _muted(self, "Left: the code from the previous phase. Right: after optimization. "
                     "Red = removed, orange = changed, green = new or moved. Select a row to find it in the source."
               ).grid(row=1, column=0, sticky="w", pady=(0, 6))
        self.table = DataTable(
            self, columns=(("b", "Before", 300, "w"), ("a", "After", 300, "w")), stretch="a",
            on_select=self._picked, rows=14)
        self.table.grid(row=2, column=0, sticky="nsew")
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"same": "text", "del": "err", "chg": "warn", "add": "ok", "func": "accent"})

    def clear(self) -> None:
        self.src = {}
        self.table.clear()
        self.stats.configure(text="")

    def show(self, opt: OptResult) -> None:
        self.clear()
        for k, (tag, b, a, ins) in enumerate(diff_rows(opt.before, opt.after)):
            self.table.add(str(k), (b, a), tag=tag)
            if ins is not None:
                self.src[str(k)] = ins
        n0, n1 = len(opt.before.real), len(opt.after.real)
        pct = round(100 * (n0 - n1) / n0) if n0 else 0
        self.stats.configure(
            text=f"{n0} → {n1} instructions ({pct}% fewer)   ·   temporaries {opt.before.temps} → {opt.after.temps}"
                 f"   ·   {len(opt.steps)} changes in {opt.rounds} round{'s' if opt.rounds != 1 else ''}",
            text_color=C("ok") if n1 < n0 else C("muted"))

    def _picked(self, iid: str) -> None:
        ins = self.src.get(iid)
        self.on_highlight([(ins.line, ins.col, ins.length)] if ins is not None and ins.line else [])


class LogPage(ctk.CTkFrame):
    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.opt: Optional[OptResult] = None
        self.shown: dict[str, object] = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        _muted(self, "Every change the optimizer made, in order. A pass can enable another one, so the passes run "
                     "again and again (rounds) until a round changes nothing.").grid(row=0, column=0, sticky="ew", pady=(0, 6))
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self.menu = ctk.CTkOptionMenu(top, values=[ALL_PASSES] + [t for _k, t, *_ in PASSES], command=self._filter,
                                      width=230, height=28)
        self.menu.pack(side="left")
        self.count = ctk.CTkLabel(top, text="", text_color=C("muted"), font=ctk.CTkFont(size=12))
        self.count.pack(side="left", padx=10)
        self.table = DataTable(
            self, columns=(("no", "#", 36, "center"), ("rnd", "Rnd", 38, "center"), ("pass", "Pass", 190, "w"),
                           ("func", "Function", 78, "w"), ("before", "Before", 170, "w"), ("after", "After", 190, "w")),
            stretch="after", on_select=self._picked, rows=12)
        self.table.grid(row=3, column=0, sticky="nsew")
        self.grid_rowconfigure(3, weight=1)
        self.grid_rowconfigure(2, weight=0)
        self.why = ctk.CTkLabel(self, text="", anchor="w", justify="left", wraplength=640, font=ctk.CTkFont(size=12))
        self.why.grid(row=4, column=0, sticky="ew", pady=(6, 0))
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors(dict(PASS_COLORS))

    def clear(self) -> None:
        self.opt = None
        self.shown = {}
        self.table.clear()
        self.count.configure(text="")
        self.why.configure(text="")

    def show(self, opt: OptResult) -> None:
        self.opt = opt
        self.why.configure(text="")
        self.menu.set(ALL_PASSES)
        self._render(None)

    def _filter(self, title: str) -> None:
        key = next((k for k, t, *_ in PASSES if t == title), None)
        self._render(key)

    def _render(self, key: Optional[str]) -> None:
        self.table.clear()
        self.shown = {}
        if self.opt is None:
            return
        n = 0
        for st in self.opt.steps:
            if key is not None and st.key != key:
                continue
            self.shown[str(st.no)] = st
            self.table.add(str(st.no), (st.no, st.round, st.title, st.func, st.before, st.after), tag=st.key)
            n += 1
        self.count.configure(text=f"{n} change{'s' if n != 1 else ''} shown of {len(self.opt.steps)}")

    def _picked(self, iid: str) -> None:
        st = self.shown.get(iid)
        if st is not None:
            self.why.configure(text="Why:  " + st.why)  # type: ignore[attr-defined]
        if st is not None and getattr(st, "line", 0):
            self.on_highlight([(st.line, st.col, st.length)])  # type: ignore[attr-defined]


class PassesPage(ctk.CTkFrame):
    """Switch passes on and off and run the optimizer again: see what each one contributes."""

    def __init__(self, master, on_rerun: Callable[[set[str]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_rerun = on_rerun
        self.vars: dict[str, ctk.BooleanVar] = {}
        self.counts: dict[str, ctk.CTkLabel] = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        _muted(self, "Switch passes on or off and press Optimize again. Turn a pass off to see what the others "
                     "can still do without it.").grid(row=0, column=0, sticky="ew", pady=(0, 6))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        ctk.CTkButton(bar, text="Optimize again", width=130, height=30, command=self._rerun).pack(side="left")
        ctk.CTkButton(bar, text="All on", width=70, height=30, fg_color=C("panel2"), text_color=C("text"),
                      command=lambda: self._set_all(True)).pack(side="left", padx=6)
        ctk.CTkButton(bar, text="All off", width=70, height=30, fg_color=C("panel2"), text_color=C("text"),
                      command=lambda: self._set_all(False)).pack(side="left")
        self.status = ctk.CTkLabel(bar, text="", text_color=C("muted"), font=ctk.CTkFont(size=12))
        self.status.pack(side="left", padx=12)
        body = ctk.CTkScrollableFrame(self, fg_color=C("panel"), corner_radius=8)
        body.grid(row=2, column=0, sticky="nsew")
        body.grid_columnconfigure(1, weight=1)
        for r, (key, title, what, before, after) in enumerate(PASSES):
            var = ctk.BooleanVar(value=True)
            self.vars[key] = var
            ctk.CTkCheckBox(body, text=title, variable=var, font=ctk.CTkFont(size=13, weight="bold")).grid(
                row=2 * r, column=0, sticky="w", padx=10, pady=(10, 0))
            lab = ctk.CTkLabel(body, text="", text_color=C("muted"), font=ctk.CTkFont(size=12))
            lab.grid(row=2 * r, column=2, sticky="e", padx=10, pady=(10, 0))
            self.counts[key] = lab
            ctk.CTkLabel(body, text=what, anchor="w", justify="left", wraplength=330, text_color=C("muted"),
                         font=ctk.CTkFont(size=12)).grid(row=2 * r + 1, column=0, sticky="w", padx=(36, 6), pady=(0, 2))
            ctk.CTkLabel(body, text=before.replace("\n", "\n") + "\n→\n" + after, anchor="w", justify="left",
                         font=ctk.CTkFont(family=MONO, size=11), text_color=P(PASS_COLORS[key])).grid(
                row=2 * r + 1, column=1, columnspan=2, sticky="w", padx=8, pady=(0, 6))

    def refresh_theme(self) -> None:
        pass

    def _set_all(self, value: bool) -> None:
        for v in self.vars.values():
            v.set(value)

    def _rerun(self) -> None:
        self.on_rerun({k for k, v in self.vars.items() if v.get()})

    def show(self, opt: OptResult) -> None:
        for key, var in self.vars.items():
            var.set(key in opt.enabled)
            n = opt.counts.get(key, 0)
            self.counts[key].configure(text=(f"{n} change{'s' if n != 1 else ''}" if key in opt.enabled else "off"),
                                       text_color=C("ok") if n else C("muted"))
        self.status.configure(text=f"{len(opt.enabled)} of {len(PASSES)} passes on")

    def clear(self) -> None:
        for lab in self.counts.values():
            lab.configure(text="")


class DataFlowPage(ctk.CTkFrame):
    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        _muted(self, "Liveness analysis of the ORIGINAL code, per basic block. A variable is live if its value may be "
                     "read later. Definitions of variables that are not live are dead and get removed. "
                     "Temporaries (t1, t2 ...) are left out of the sets.").grid(
            row=0, column=0, sticky="ew", pady=(0, 4))
        self.note = ctk.CTkLabel(self, text="", anchor="w", font=ctk.CTkFont(size=12, weight="bold"))
        self.note.grid(row=1, column=0, sticky="w", pady=(0, 6))
        self.table = DataTable(
            self, columns=(("f", "Function", 70, "w"), ("b", "Block", 52, "center"), ("l", "Label", 46, "w"),
                           ("use", "USE", 120, "w"), ("def", "DEF", 120, "w"), ("in", "IN", 130, "w"), ("out", "OUT", 130, "w")),
            stretch="out", rows=10)
        self.table.grid(row=2, column=0, sticky="nsew")
        box = make_box(self, height=112, font_size=12, wrap="none")
        box.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.eq = box
        self.refresh_theme()
        set_text(box, [
            ("USE[B]  = variables read in B before they are written in B\n", None),
            ("DEF[B]  = variables written in B\n", None),
            ("OUT[B]  = union of IN[S] over all successors S of B\n", None),
            ("IN[B]   = USE[B]  ∪  ( OUT[B] − DEF[B] )      repeat, backwards, until nothing changes", None)])

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"row": "text"})

    def clear(self) -> None:
        self.table.clear()
        self.note.configure(text="")

    def show(self, opt: OptResult) -> None:
        self.clear()
        for k, r in enumerate(opt.liveness):
            self.table.add(str(k), (r.func, f"B{r.block}", r.labels, r.use, r.defs, r.live_in, r.live_out), tag="row")
        parts = [f"{f}: {n} pass{'es' if n != 1 else ''}" for f, n in opt.liveness_rounds.items()]
        self.note.configure(text="Fixed point reached after  " + ",  ".join(parts) if parts else "", text_color=C("text"))


class FlowCompare(ctk.CTkFrame):
    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.opt: Optional[OptResult] = None
        self.switch = ctk.CTkSegmentedButton(self, values=["Before", "After"], command=self._pick)
        self.switch.grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.flow = FlowPage(self)
        self.flow.grid(row=1, column=0, sticky="nsew")
        self.switch.set("After")

    def refresh_theme(self) -> None:
        self.flow.refresh_theme()

    def clear(self) -> None:
        self.opt = None
        self.flow.clear()

    def show(self, opt: OptResult) -> None:
        self.opt = opt
        self._pick(self.switch.get() or "After")

    def _pick(self, which: str) -> None:
        if self.opt is not None:
            self.flow.show(self.opt.before if which == "Before" else self.opt.after)


class LectureExamplesPage(ctk.CTkFrame):
    """The examples of the lecture slides: load one, press Compile, watch the technique in the Pass Log."""

    def __init__(self, master, on_try: Optional[Callable[[str], None]]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_try = on_try
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self.grid_rowconfigure(3, weight=1)
        _muted(self, "The examples from the lecture slides, written as small programs. Select one and press the button: "
                     "it goes into the editor and is compiled. Then open Pass Log or Before / After to see the technique "
                     "work.").grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.btn = ctk.CTkButton(self, text="Load this example and compile", width=230, height=28, command=self._try,
                                 state="disabled")
        self.btn.grid(row=1, column=0, sticky="w", pady=(0, 6))
        self.table = DataTable(
            self, columns=(("tech", "Technique", 170, "w"), ("ex", "Example", 250, "w"), ("look", "What to look for", 300, "w")),
            stretch="look", on_select=self._picked, rows=7)
        self.table.grid(row=2, column=0, sticky="nsew")
        self.box = make_box(self, font_size=12, wrap="none")
        self.box.grid(row=3, column=0, sticky="nsew", pady=(6, 0))
        self.refresh_theme()
        for k, (title, tech, _code, _key, look, _inp) in enumerate(LECTURE_EXAMPLES):
            self.table.add(str(k), (tech, title, look), tag="row")

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"row": "text"})

    def _picked(self, iid: str) -> None:
        self.btn.configure(state="normal" if self.on_try else "disabled")
        set_text(self.box, [(LECTURE_EXAMPLES[int(iid)][2], None)])

    def _try(self) -> None:
        sel = self.table.tree.selection()
        if sel and self.on_try:
            self.on_try(LECTURE_EXAMPLES[int(sel[0])][2])


class NotationPage(ctk.CTkFrame):
    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.box = make_box(self, font_size=12, wrap="none")
        self.box.grid(row=0, column=0, sticky="nsew")
        self.refresh_theme()
        set_text(self.box, [(line + "\n", "head" if line and not line.startswith(" ") else None)
                            for line in NOTATION.split("\n")])

    def refresh_theme(self) -> None:
        self.box.tag_config("head", foreground=P("accent"))


# ---------------------------------------------------------------------------- view
class OptimizeView(ctk.CTkFrame):
    TAB_ROWS = (("Before / After", "Optimized Code", "Pass Log", "Passes"),
                ("Data Flow", "Flow Graph", "Quadruples", "Techniques"),
                ("Lecture Examples",))

    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None],
                 on_try: Optional[Callable[[str], None]] = None) -> None:
        super().__init__(master, fg_color="transparent")
        self.result: Optional[CompilationResult] = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self.banner = Banner(self)
        self.banner.grid(row=0, column=0, sticky="ew")
        self.tabs = TabRows(self, self.TAB_ROWS, self._switch)
        self.tabs.grid(row=1, column=0, sticky="w", pady=8)
        host = ctk.CTkFrame(self, fg_color="transparent")
        host.grid(row=2, column=0, sticky="nsew")
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self.compare = BeforeAfterPage(host, on_highlight)
        self.code = CodePage(host, on_highlight)
        self.log = LogPage(host, on_highlight)
        self.passes = PassesPage(host, self._rerun)
        self.flow_data = DataFlowPage(host)
        self.flow = FlowCompare(host)
        self.quads = QuadPage(host, on_highlight)
        self.notation = NotationPage(host)
        self.examples = LectureExamplesPage(host, on_try)
        self.pages = {
            "Before / After": self.compare, "Optimized Code": self.code, "Pass Log": self.log, "Passes": self.passes,
            "Data Flow": self.flow_data, "Flow Graph": self.flow, "Quadruples": self.quads, "Techniques": self.notation,
            "Lecture Examples": self.examples,
        }
        for page in self.pages.values():
            page.grid(row=0, column=0, sticky="nsew")
        self.tabs.set("Before / After")
        self._switch("Before / After")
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
        for page in (self.compare, self.code, self.log, self.passes, self.flow_data, self.flow, self.quads):
            page.clear()

    def show_empty(self) -> None:
        self._clear()
        self.banner.set("info", "Press Compile to optimize the three-address code.")

    def show(self, result: CompilationResult) -> None:
        self.result = result
        opt = result.opt
        if opt is None:
            self._clear()
            self.banner.set("err", "Optimization was skipped: it needs the three-address code, so fix the errors of "
                                   "the earlier phases first.")
            return
        self._render(opt)

    def _render(self, opt: OptResult) -> None:
        self.compare.show(opt)
        self.code.show(opt.after)
        self.log.show(opt)
        self.passes.show(opt)
        self.flow_data.show(opt)
        self.flow.show(opt)
        self.quads.show(opt.after)
        n0, n1 = len(opt.before.real), len(opt.after.real)
        if not opt.steps:
            self.banner.set("info", f"Nothing to optimize: the {n0} instructions are already as good as this "
                                    f"optimizer can make them.")
        else:
            used = sum(1 for v in opt.counts.values() if v)
            self.banner.set("ok", f"Optimized: {n0} → {n1} instructions, {len(opt.steps)} changes by {used} different "
                                  f"passes in {opt.rounds} round{'s' if opt.rounds != 1 else ''}.")

    def _rerun(self, enabled: set[str]) -> None:
        if self.result is None or self.result.icg is None or self.result.semantic is None:
            return
        opt = optimize(self.result.icg, self.result.semantic.symbols, enabled)
        self._render(opt)
        self.tabs.set("Before / After")
        self._switch("Before / After")