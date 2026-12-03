"""Phase 4 view: intermediate code generation (three-address code).

Tabs: the TAC itself, quadruples, triples, indirect triples, basic blocks, the flow graph, the
generation steps (which grammar rule and action produced each instruction), the address tree,
an expression lab (postfix, DAG, tree vs DAG code), the translation scheme and a notation page.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from typing import Callable, Optional, Sequence

import customtkinter as ctk

from compiler.icg import LAB_PRESETS, NOTATION, SCHEME_ROWS, Block, ICGResult, Instr, run_expr_lab
from compiler.pipeline import CompilationResult

from .semantic_view import AttrTree
from .theme import MONO, C, P
from .widgets import Banner, DataTable, TabRows, make_box, set_text

Range = tuple[int, int, int]
HEADER_TAG = "func"
GRAPH_MAX_LINES = 9


def _muted(master, text: str, wrap: int = 580) -> ctk.CTkLabel:
    return ctk.CTkLabel(master, text=text, anchor="w", justify="left", text_color=C("muted"),
                        font=ctk.CTkFont(size=12), wraplength=wrap)


def _src(ins: Instr) -> str:
    return f"{ins.line}:{ins.col}  {ins.node}" if ins.line else ins.node


# --------------------------------------------------------------------------- pages
class CodePage(ctk.CTkFrame):
    """The three-address code, one instruction per row."""

    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.rows: dict[str, Instr] = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        _muted(self, "Three-address code: every instruction has at most one operator. Intermediate results get "
                     "temporaries (t1, t2 ...), conditions become jumps to labels (L1, L2 ...). "
                     "Select a line to see the source it came from.").grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.stats = ctk.CTkLabel(self, text="", anchor="w", font=ctk.CTkFont(size=12, weight="bold"))
        self.stats.grid(row=1, column=0, sticky="w", pady=(0, 6))
        self.table = DataTable(
            self, columns=(("no", "#", 44, "center"), ("code", "Three-address code", 340, "w"),
                           ("src", "From the source", 190, "w")),
            stretch="src", on_select=self._picked, rows=12)
        self.table.grid(row=2, column=0, sticky="nsew")
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"func": "accent", "label": "c_operator", "code": "text", "jump": "warn"})

    def clear(self) -> None:
        self.rows = {}
        self.table.clear()
        self.stats.configure(text="")

    def show(self, icg: ICGResult) -> None:
        self.clear()
        for k, ins in enumerate(icg.instrs):
            if ins.op in ("func", "endfunc"):
                tag, no, text, src = HEADER_TAG, "", ins.text(), ""
            elif ins.op == "label":
                tag, no, text, src = "label", "", ins.text(), ""
            else:
                tag = "jump" if ins.op in ("goto", "if", "ifFalse") else "code"
                no, text, src = ins.no, "    " + ins.text(), _src(ins)
            self.rows[str(k)] = ins
            self.table.add(str(k), (no, text, src), tag=tag)
        n = len(icg.real)
        self.stats.configure(
            text=f"{n} instructions · {icg.temps} temporaries · {icg.labels} labels · "
                 f"{len(icg.functions)} function{'s' if len(icg.functions) != 1 else ''}", text_color=C("text"))

    def _picked(self, iid: str) -> None:
        ins = self.rows.get(iid)
        self.on_highlight([(ins.line, ins.col, ins.length)] if ins is not None and ins.line else [])


class QuadPage(ctk.CTkFrame):
    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.rows: dict[str, Instr] = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        _muted(self, "Quadruples (op, arg1, arg2, result). The result is always a NAME, so an optimizer can move or "
                     "delete an instruction without touching the others. Jump targets are labels; the number in "
                     "brackets is the instruction the label points to.").grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.table = DataTable(
            self, columns=(("no", "#", 44, "center"), ("op", "op", 86, "w"), ("a1", "arg1", 110, "w"),
                           ("a2", "arg2", 110, "w"), ("res", "result", 150, "w")),
            stretch="res", on_select=self._picked)
        self.table.grid(row=1, column=0, sticky="nsew")
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"func": "accent", "quad": "text", "jump": "warn"})

    def clear(self) -> None:
        self.rows = {}
        self.table.clear()

    def show(self, icg: ICGResult) -> None:
        self.clear()
        target: dict[tuple[str, str], int] = {}
        pending: list[str] = []
        for ins in icg.instrs:  # label -> number of the next real instruction
            if ins.op == "label":
                pending.append(ins.res)
            elif ins.is_real:
                for lab in pending:
                    target[(ins.func, lab)] = ins.no
                pending = []
        for k, ins in enumerate(icg.instrs):
            if ins.op == "label":
                continue
            op, a1, a2, res = ins.quad()
            if ins.op in ("func", "endfunc"):
                self.table.add(str(k), ("", op, a1, "", ""), tag=HEADER_TAG)
                continue
            if ins.op in ("goto", "if", "ifFalse"):
                res = f"{res}  [{target.get((ins.func, res), '?')}]"
            self.rows[str(k)] = ins
            self.table.add(str(k), (ins.no, op, a1, a2, res), tag="jump" if ins.op in ("goto", "if", "ifFalse") else "quad")

    def _picked(self, iid: str) -> None:
        ins = self.rows.get(iid)
        self.on_highlight([(ins.line, ins.col, ins.length)] if ins is not None and ins.line else [])


class TriplePage(ctk.CTkFrame):
    """Triples, or indirect triples (the second one adds the instruction list)."""

    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None], indirect: bool) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.indirect = indirect
        self.pos: dict[str, tuple[int, int]] = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)
        if indirect:
            text = ("Indirect triples: the triples never move. A separate instruction list points at them, so an "
                    "optimizer reorders the LIST and every (n) reference stays valid. Triples are numbered from 100.")
        else:
            text = ("Triples (op, arg1, arg2): no result field. A value is referred to by the NUMBER of the triple "
                    "that computed it, written (n). Smaller than quadruples, but moving a triple breaks the numbers.")
        _muted(self, text).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self.order: Optional[DataTable] = None
        cols = (("no", "#", 64, "center"), ("op", "op", 70, "w"), ("a1", "arg1", 100, "w"),
                ("a2", "arg2", 100, "w"), ("from", "from TAC", 200, "w"))
        self.table = DataTable(self, columns=cols, stretch="from", on_select=self._picked)
        if indirect:
            self.order = DataTable(self, columns=(("pos", "pos", 48, "center"), ("ptr", "→ triple", 84, "center")),
                                   stretch="ptr")
            self.order.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
            self.table.grid(row=1, column=1, sticky="nsew")
            self.grid_columnconfigure(0, weight=0, minsize=190)
            self.grid_columnconfigure(1, weight=1)
        else:
            self.table.grid(row=1, column=0, columnspan=2, sticky="nsew")
        self.rows: dict[str, Instr] = {}
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"func": "accent", "row": "text"})
        if self.order is not None:
            self.order.set_row_colors({"func": "accent", "row": "text"})

    def clear(self) -> None:
        self.rows = {}
        self.table.clear()
        if self.order is not None:
            self.order.clear()

    def show(self, icg: ICGResult) -> None:
        self.clear()
        by_func: dict[str, dict[int, Instr]] = {}
        for ins in icg.instrs:
            if ins.is_real:
                by_func.setdefault(ins.func, {})[ins.no] = ins
        for fi, ft in enumerate(icg.triples):
            self.table.add(f"h{fi}", ("", ft.func, "", "", ""), tag=HEADER_TAG)
            if self.order is not None:
                self.order.add(f"h{fi}", ("", ft.func), tag=HEADER_TAG)
            rows = ft.indirect_triples if self.indirect else ft.triples
            for t in rows:
                src = by_func.get(ft.func, {}).get(t.src)
                self.rows[f"{fi}.{t.no}"] = src  # type: ignore[assignment]
                self.table.add(f"{fi}.{t.no}", (f"({t.no})", t.op, t.a1, t.a2, src.text() if src else ""), tag="row")
            if self.order is not None:
                for pos, ptr in ft.order:
                    self.order.add(f"o{fi}.{pos}", (pos, ptr), tag="row")

    def _picked(self, iid: str) -> None:
        ins = self.rows.get(iid)
        self.on_highlight([(ins.line, ins.col, ins.length)] if ins is not None and ins.line else [])


class BlocksPage(ctk.CTkFrame):
    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.blocks: dict[str, Block] = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        _muted(self, "Basic blocks: straight-line code with one entry and one exit. A new block starts at a LEADER: "
                     "the first instruction, every jump target, and every instruction right after a jump.").grid(
            row=0, column=0, sticky="ew", pady=(0, 6))
        self.table = DataTable(
            self, columns=(("id", "Block", 54, "center"), ("func", "Function", 80, "w"), ("lead", "Leader label", 90, "w"),
                           ("n", "Instr.", 50, "center"), ("to", "Goes to", 120, "w"), ("note", "", 80, "w")),
            stretch="note", on_select=self._picked, rows=9)
        self.table.grid(row=1, column=0, sticky="nsew")
        self.detail = make_box(self, height=150, font_size=12, wrap="none")
        self.detail.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"entry": "accent", "exit": "ok", "mid": "text"})
        self.detail.tag_config("head", foreground=P("accent"))

    def clear(self) -> None:
        self.blocks = {}
        self.table.clear()
        set_text(self.detail, [])

    def show(self, icg: ICGResult) -> None:
        self.clear()
        for b in icg.blocks:
            self.blocks[str(b.id)] = b
            kind = b.kind or "mid"
            self.table.add(str(b.id), (f"B{b.id}", b.func, ", ".join(b.labels), len(b.instrs),
                                       ", ".join(f"B{s}" for s in b.succ) or "(end)", b.kind),
                           tag="entry" if "entry" in kind else ("exit" if kind == "exit" else "mid"))
        first = next(iter(self.blocks), None)
        if first:
            self.table.select(first)

    def _picked(self, iid: str) -> None:
        b = self.blocks.get(iid)
        if b is None:
            return
        lead = b.labels[0] if b.labels else "(first instruction)"
        chunks: list[tuple[str, Optional[str]]] = [(f"B{b.id}  ", "head"), (f"leader: {lead}\n", None)]
        for ins in b.instrs:
            chunks.append((f"  {ins.no:>2}  {ins.text()}\n", None))
        chunks.append(("goes to: " + (", ".join(f"B{s}" for s in b.succ) or "nothing (function ends)"), "head"))
        set_text(self.detail, chunks)
        first = b.instrs[0] if b.instrs else None
        last = b.instrs[-1] if b.instrs else None
        if first is not None and first.line and last is not None:
            self.on_highlight([(first.line, first.col, first.length)])


class FlowPage(ctk.CTkFrame):
    """The control-flow graph, drawn on a canvas: blocks are boxes, jumps are arrows."""

    PAD = 24
    GAP_X = 40
    GAP_Y = 46

    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.blocks: list[Block] = []
        self.func = ""
        self.font = tkfont.Font(family=MONO, size=9)
        self.bold = tkfont.Font(family=MONO, size=9, weight="bold")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.menu = ctk.CTkOptionMenu(top, values=["-"], command=self._pick_func, width=150, height=28)
        self.menu.pack(side="left")
        self.legend = ctk.CTkLabel(top, text="  orange arrow = jump taken   ·   grey arrow = falls through   ·   "
                                             "blue box = entry, green box = exit", text_color=C("muted"),
                                   font=ctk.CTkFont(size=12))
        self.legend.pack(side="left", padx=6)
        wrap = ctk.CTkFrame(self, fg_color=C("panel"), corner_radius=8)
        wrap.grid(row=1, column=0, sticky="nsew")
        wrap.grid_rowconfigure(0, weight=1)
        wrap.grid_columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(wrap, highlightthickness=0, bg=P("panel"))
        self.canvas.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        vs = ctk.CTkScrollbar(wrap, command=self.canvas.yview)
        vs.grid(row=0, column=1, sticky="ns", pady=4)
        hs = ctk.CTkScrollbar(wrap, orientation="horizontal", command=self.canvas.xview)
        hs.grid(row=1, column=0, sticky="ew", padx=4)
        self.canvas.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        self.canvas.bind("<ButtonPress-1>", lambda e: self.canvas.scan_mark(e.x, e.y))
        self.canvas.bind("<B1-Motion>", lambda e: self.canvas.scan_dragto(e.x, e.y, gain=1))

    def refresh_theme(self) -> None:
        self.canvas.configure(bg=P("panel"))
        self.draw()

    def clear(self) -> None:
        self.blocks = []
        self.canvas.delete("all")

    def show(self, icg: ICGResult) -> None:
        self.blocks = icg.blocks
        funcs = []
        for b in icg.blocks:
            if b.func not in funcs:
                funcs.append(b.func)
        self.menu.configure(values=funcs or ["-"])
        self.func = next((f for f in funcs if f == "main"), funcs[0] if funcs else "")
        self.menu.set(self.func or "-")
        self.draw()

    def _pick_func(self, name: str) -> None:
        self.func = name
        self.draw()

    # ------------------------------------------------------------------ layout
    def _levels(self, blocks: list[Block]) -> tuple[dict[int, int], set[tuple[int, int]]]:
        succ = {b.id: [s for s in b.succ if any(x.id == s for x in blocks)] for b in blocks}
        state: dict[int, int] = {}
        post: list[int] = []
        back: set[tuple[int, int]] = set()
        for start in [b.id for b in blocks]:
            if start in state:
                continue
            state[start] = 1
            stack = [(start, iter(succ[start]))]
            while stack:
                node, it = stack[-1]
                nxt = next(it, None)
                if nxt is None:
                    state[node] = 2
                    post.append(node)
                    stack.pop()
                elif state.get(nxt, 0) == 1:
                    back.add((node, nxt))
                elif nxt not in state:
                    state[nxt] = 1
                    stack.append((nxt, iter(succ[nxt])))
        level = {b.id: 0 for b in blocks}
        for node in reversed(post):
            for s in succ[node]:
                if (node, s) not in back:
                    level[s] = max(level[s], level[node] + 1)
        return level, back

    def draw(self) -> None:
        c = self.canvas
        c.delete("all")
        blocks = [b for b in self.blocks if b.func == self.func]
        if not blocks:
            return
        level, back = self._levels(blocks)
        lines: dict[int, list[str]] = {}
        for b in blocks:
            head = f"B{b.id}" + (f"  ({', '.join(b.labels)})" if b.labels else "")
            body = [i.text() for i in b.instrs]
            if len(body) > GRAPH_MAX_LINES:
                body = body[:GRAPH_MAX_LINES - 1] + [f"... {len(body) - GRAPH_MAX_LINES + 1} more"]
            lines[b.id] = [head] + body
        size = {bid: (max(self.font.measure(t) for t in ls) + 18, len(ls) * 16 + 10) for bid, ls in lines.items()}
        rows: dict[int, list[int]] = {}
        for b in blocks:
            rows.setdefault(level[b.id], []).append(b.id)
        widths = {lv: sum(size[i][0] for i in ids) + self.GAP_X * (len(ids) - 1) for lv, ids in rows.items()}
        total_w = max(widths.values())
        # edges that jump over a level (or are not simple down-arrows) run in channels on the left
        skips = [(b.id, t) for b in blocks for t in b.succ
                 if t in level and (b.id, t) not in back and level[t] - level[b.id] != 1]
        left = self.PAD + 12 * len(skips)
        pos: dict[int, tuple[float, float]] = {}
        y = self.PAD
        for lv in sorted(rows):
            x = left + (total_w - widths[lv]) / 2
            row_h = max(size[i][1] for i in rows[lv])
            for i in rows[lv]:
                pos[i] = (x, y)
                x += size[i][0] + self.GAP_X
            y += row_h + self.GAP_Y
        right_edge = left + total_w
        by_id = {b.id: b for b in blocks}
        # edges first, so the boxes cover their ends
        back_n = 0
        for b in blocks:
            for k, s in enumerate(b.succ):
                if s not in pos:
                    continue
                last = b.instrs[-1] if b.instrs else None
                jumped = last is not None and last.op in ("goto", "if", "ifFalse") and k == 0
                color = P("warn") if jumped else P("muted")
                sx, sy = pos[b.id]
                sw, sh = size[b.id]
                dx, dy = pos[s]
                dw, dh = size[s]
                if (b.id, s) in back:
                    back_n += 1
                    rx = right_edge + 18 + 10 * back_n
                    pts = [sx + sw, sy + sh / 2, rx, sy + sh / 2, rx, dy + dh / 2, dx + dw, dy + dh / 2]
                elif (b.id, s) in skips:
                    chan = self.PAD + 12 * skips.index((b.id, s))
                    pts = [sx + sw / 2, sy + sh, sx + sw / 2, sy + sh + 14, chan, sy + sh + 14,
                           chan, dy - 14, dx + dw / 2, dy - 14, dx + dw / 2, dy]
                else:
                    pts = [sx + sw / 2, sy + sh, dx + dw / 2, dy]
                c.create_line(*pts, fill=color, width=2, arrow="last", arrowshape=(9, 11, 4))
        for b in blocks:
            x, y0 = pos[b.id]
            w, h = size[b.id]
            outline = P("accent") if "entry" in b.kind else (P("ok") if "exit" in b.kind else P("border"))
            c.create_rectangle(x, y0, x + w, y0 + h, fill=P("panel2"), outline=outline, width=2)
            for n, text in enumerate(lines[b.id]):
                c.create_text(x + 9, y0 + 13 + n * 16, text=text, anchor="w",
                              fill=P("accent") if n == 0 else P("text"),
                              font=self.bold if n == 0 else self.font)
        c.configure(scrollregion=(0, 0, right_edge + 30 + 10 * back_n + self.PAD, y + self.PAD))


class StepsPage(ctk.CTkFrame):
    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.rows: dict[str, Instr] = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        _muted(self, "Syntax-directed translation at work: for every instruction, the grammar rule being reduced and "
                     "the action that called gen(). Read down the list to follow the code being built.").grid(
            row=0, column=0, sticky="ew", pady=(0, 6))
        self.table = DataTable(
            self, columns=(("no", "#", 40, "center"), ("code", "Instruction", 210, "w"),
                           ("rule", "Grammar rule", 190, "w"), ("act", "Translation action", 300, "w")),
            stretch="act", on_select=self._picked, rows=10)
        self.table.grid(row=1, column=0, sticky="nsew")
        self.detail = make_box(self, height=96, font_size=12)
        self.detail.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"code": "text", "label": "c_operator"})
        self.detail.tag_config("lab", foreground=P("muted"))

    def clear(self) -> None:
        self.rows = {}
        self.table.clear()
        set_text(self.detail, [])

    def show(self, icg: ICGResult) -> None:
        self.clear()
        for k, ins in enumerate(icg.instrs):
            if ins.op in ("func", "endfunc"):
                continue
            self.rows[str(k)] = ins
            self.table.add(str(k), (ins.no if ins.no >= 0 else "", ins.text(), ins.rule, ins.action),
                           tag="label" if ins.op == "label" else "code")
        first = next(iter(self.rows), None)
        if first:
            self.table.select(first)

    def _picked(self, iid: str) -> None:
        ins = self.rows.get(iid)
        if ins is None:
            return
        self.on_highlight([(ins.line, ins.col, ins.length)] if ins.line else [])
        set_text(self.detail, [("Instruction   ", "lab"), (ins.text() + "\n", None),
                               ("Source node   ", "lab"), (f"{ins.node}   (line {ins.line}, col {ins.col})\n", None),
                               ("Grammar rule  ", "lab"), (ins.rule + "\n", None),
                               ("Action        ", "lab"), (ins.action, None)])


class TreePage(ctk.CTkFrame):
    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        _muted(self, "The AST with the synthesized attribute  addr  on every expression: the name, constant or "
                     "temporary that holds its value. Statements have no addr; they only produce code.").grid(
            row=0, column=0, sticky="ew", pady=(0, 6))
        self.tree = AttrTree(self, columns=(("type", "type", 90, "w"), ("addr", "addr", 120, "w")), on_select=self._picked)
        self.tree.grid(row=1, column=0, sticky="nsew")

    def refresh_theme(self) -> None:
        self.tree.refresh_theme()

    def clear(self) -> None:
        self.tree.clear()

    def show(self, icg: ICGResult) -> None:
        if icg.tree is not None:
            self.tree.fill(icg.tree, lambda d: (d.type if d.type != "—" else "", d.attrs.get("addr", "")), open_depth=6)

    def _picked(self, iid: str) -> None:
        d = self.tree.nodes.get(iid)
        if d is not None and d.line:
            self.on_highlight([(d.line, d.col, d.length)])


class ExprLabPage(ctk.CTkFrame):
    SUBTABS = (("Postfix & DAG", "Tree Forms", "Tree vs DAG code", "Quads & Triples"),)
    PRESETS = LAB_PRESETS

    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        _muted(self, "Type one expression (names become variables). See it as postfix, as a DAG that shares equal "
                     "sub-expressions, and as three-address code, quadruples and triples. Names inside [ ] are integers."
               ).grid(row=0, column=0, sticky="ew", pady=(0, 6))
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self.entry = ctk.CTkEntry(row, font=(MONO, 14), height=32, width=330)
        self.entry.insert(0, "a + a * (b - c) + (b - c) * d")
        self.entry.pack(side="left")
        self.entry.bind("<Return>", lambda _e: self.run())
        self.type_menu = ctk.CTkOptionMenu(row, values=["int", "double"], width=84, height=32)
        self.type_menu.pack(side="left", padx=6)
        ctk.CTkButton(row, text="Run", width=70, height=32, command=self.run).pack(side="left")
        self.preset_menu = ctk.CTkOptionMenu(row, values=[n for n, _e in self.PRESETS], width=210, height=32,
                                             command=self._preset)
        self.preset_menu.pack(side="left", padx=(10, 0))
        self.summary = ctk.CTkLabel(self, text="", anchor="w", font=ctk.CTkFont(size=12, weight="bold"))
        self.summary.grid(row=2, column=0, sticky="w")
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=3, column=0, sticky="nsew", pady=(4, 0))
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)
        self.tabs = TabRows(body, self.SUBTABS, self._switch)
        self.tabs.grid(row=0, column=0, sticky="w", pady=(0, 6))
        host = ctk.CTkFrame(body, fg_color="transparent")
        host.grid(row=1, column=0, sticky="nsew")
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self.pages: dict[str, ctk.CTkFrame] = {}

        p = ctk.CTkFrame(host, fg_color="transparent")
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(2, weight=1)
        self.postfix = ctk.CTkLabel(p, text="", anchor="w", font=ctk.CTkFont(family=MONO, size=14, weight="bold"))
        self.postfix.grid(row=0, column=0, sticky="w")
        _muted(p, "DAG: a node is created only once per (operator, left, right). 'uses' > 1 means the "
                  "sub-expression is shared: it is computed once and reused.").grid(row=1, column=0, sticky="w", pady=4)
        self.dag = DataTable(p, columns=(("id", "node", 46, "center"), ("op", "label", 80, "w"), ("l", "left", 56, "center"),
                                         ("r", "right", 56, "center"), ("u", "uses", 50, "center"), ("n", "", 200, "w")),
                             stretch="n", rows=9)
        self.dag.grid(row=2, column=0, sticky="nsew")
        self.pages["Postfix & DAG"] = p

        p = ctk.CTkFrame(host, fg_color="transparent")
        p.grid_columnconfigure((0, 1, 2), weight=1)
        p.grid_rowconfigure(1, weight=1)
        self.forms_heads = []
        self.forms_boxes = []
        for col in range(3):
            head = ctk.CTkLabel(p, text="", anchor="w", font=ctk.CTkFont(size=12, weight="bold"))
            head.grid(row=0, column=col, sticky="w", padx=(0 if col == 0 else 6, 0))
            box = make_box(p, font_size=12, wrap="none")
            box.grid(row=1, column=col, sticky="nsew", padx=(0 if col == 0 else 4, 0 if col == 2 else 4))
            self.forms_heads.append(head)
            self.forms_boxes.append(box)
        self.forms_note = ctk.CTkLabel(p, text="", anchor="w", justify="left", text_color=C("muted"),
                                       font=ctk.CTkFont(size=12), wraplength=640)
        self.forms_note.grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self.pages["Tree Forms"] = p

        p = ctk.CTkFrame(host, fg_color="transparent")
        p.grid_columnconfigure((0, 1), weight=1)
        p.grid_rowconfigure(1, weight=1)
        self.tree_head = ctk.CTkLabel(p, text="", anchor="w", font=ctk.CTkFont(size=12, weight="bold"))
        self.tree_head.grid(row=0, column=0, sticky="w")
        self.dag_head = ctk.CTkLabel(p, text="", anchor="w", font=ctk.CTkFont(size=12, weight="bold"))
        self.dag_head.grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.tree_code = make_box(p, font_size=13, wrap="none")
        self.tree_code.grid(row=1, column=0, sticky="nsew", padx=(0, 4))
        self.dag_code = make_box(p, font_size=13, wrap="none")
        self.dag_code.grid(row=1, column=1, sticky="nsew", padx=(4, 0))
        self.saving = ctk.CTkLabel(p, text="", anchor="w", text_color=C("muted"), font=ctk.CTkFont(size=12))
        self.saving.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.pages["Tree vs DAG code"] = p

        p = ctk.CTkFrame(host, fg_color="transparent")
        p.grid_columnconfigure((0, 1, 2), weight=1)
        p.grid_rowconfigure(1, weight=1)
        for col, title in enumerate(("Quadruples", "Triples", "Indirect triples (statement → triple)")):
            ctk.CTkLabel(p, text=title, anchor="w", font=ctk.CTkFont(size=12, weight="bold")).grid(
                row=0, column=col, sticky="w", padx=(0 if col == 0 else 4, 0))
        self.quads = DataTable(p, columns=(("no", "#", 28, "center"), ("op", "op", 46, "w"), ("a1", "arg1", 50, "w"),
                                           ("a2", "arg2", 50, "w"), ("res", "result", 52, "w")), stretch="res")
        self.quads.grid(row=1, column=0, sticky="nsew", padx=(0, 4))
        self.trip = DataTable(p, columns=(("no", "#", 34, "center"), ("op", "op", 46, "w"), ("a1", "arg1", 56, "w"),
                                          ("a2", "arg2", 56, "w")), stretch="a2")
        self.trip.grid(row=1, column=1, sticky="nsew", padx=4)
        self.indirect = DataTable(p, columns=(("st", "stmt", 40, "center"), ("ptr", "→", 46, "center"),
                                              ("op", "op", 46, "w"), ("a1", "arg1", 52, "w"), ("a2", "arg2", 52, "w")),
                                  stretch="a2")
        self.indirect.grid(row=1, column=2, sticky="nsew", padx=(4, 0))
        self.pages["Quads & Triples"] = p
        for page in self.pages.values():
            page.grid(row=0, column=0, sticky="nsew")
        self.tabs.set("Postfix & DAG")
        self._switch("Postfix & DAG")
        self.refresh_theme()
        self.run()

    def refresh_theme(self) -> None:
        self.dag.set_row_colors({"leaf": "muted", "op": "text", "shared": "warn"})
        self.quads.set_row_colors({"q": "text"})
        self.trip.set_row_colors({"q": "text"})
        self.indirect.set_row_colors({"q": "text"})
        for box in self.forms_boxes:
            box.tag_config("shared", foreground=P("warn"))
        for box in (self.tree_code, self.dag_code):
            box.tag_config("shared", foreground=P("warn"))

    def _switch(self, name: str) -> None:
        self.pages[name].tkraise()

    def _preset(self, name: str) -> None:
        expr = dict(self.PRESETS).get(name, "")
        if expr:
            self.entry.delete(0, "end")
            self.entry.insert(0, expr)
            self.run()

    def run(self) -> None:
        lab = run_expr_lab(self.entry.get(), self.type_menu.get())
        if not lab.ok:
            self.summary.configure(text="✖ " + lab.error, text_color=C("err"))
            return
        n_tree = len(lab.tac)
        n_dag = len(lab.dag_code) - 1
        self.summary.configure(text=f"{n_tree} instructions from the tree, {n_dag} from the DAG "
                                    f"({lab.shared} shared sub-expression{'s' if lab.shared != 1 else ''})",
                               text_color=C("ok"))
        self.postfix.configure(text="postfix:  " + lab.postfix)
        self.dag.clear()
        for n in lab.dag:
            tag = "leaf" if n.leaf else ("shared" if n.uses > 1 else "op")
            note = "leaf (a name or a constant)" if n.leaf else ("SHARED: used more than once" if n.uses > 1 else "")
            self.dag.add(str(n.id), (n.id, n.op, n.left or "", n.right or "", n.uses, note), tag=tag)
        self.tree_head.configure(text=f"From the syntax tree  ({n_tree} instructions)")
        self.dag_head.configure(text=f"From the DAG  ({n_dag} instructions)")
        set_text(self.tree_code, [(i.text() + "\n", None) for i in lab.tac])
        set_text(self.dag_code, [(t + "\n", None) for t in lab.dag_code])
        self.saving.configure(
            text=("The DAG code computes each shared sub-expression once, so it is shorter."
                  if n_dag < n_tree else "Nothing is shared in this expression, so both give the same code."))
        self.quads.clear()
        for k, ins in enumerate(lab.tac):
            op, a1, a2, res = ins.quad()
            self.quads.add(str(k), (k, op, a1, a2, res), tag="q")
        self.trip.clear()
        self.indirect.clear()
        if lab.triples is not None:
            for t in lab.triples.triples:
                self.trip.add(str(t.no), (f"({t.no})", t.op, t.a1, t.a2), tag="q")
            by_no = {t.no: t for t in lab.triples.indirect_triples}
            for k, ptr in lab.triples.order:
                t = by_no.get(int(ptr.strip("()")))
                if t is not None:
                    self.indirect.add(str(k), (f"({k})", ptr, t.op, t.a1, t.a2), tag="q")
        heads = (f"Parse tree  ({lab.parse_nodes} nodes)" if lab.parse_tree else "Parse tree",
                 f"Syntax tree  ({lab.syntax_nodes} nodes)", f"DAG  ({len(lab.dag)} nodes)")
        for head, text in zip(self.forms_heads, heads):
            head.configure(text=text)
        set_text(self.forms_boxes[0], [(ln + "\n", None) for ln in lab.parse_tree] or
                 [("(no parse tree: " + lab.parse_note + ")\n", None)])
        set_text(self.forms_boxes[1], [(ln + "\n", None) for ln in lab.syntax_tree])
        set_text(self.forms_boxes[2], [(ln + "\n", "shared" if "SHARED" in ln or "used" in ln else None) for ln in lab.dag_text])
        if lab.parse_tree:
            self.forms_note.configure(
                text=f"The parse tree has a node for every grammar symbol of  E → E+T | T,  T → T*F | F,  F → (E) | id  "
                     f"({lab.parse_nodes} nodes). The syntax tree keeps only operators and operands ({lab.syntax_nodes}). "
                     f"The DAG shares equal sub-expressions ({len(lab.dag)} nodes, yellow = shared).")
        else:
            self.forms_note.configure(text="The parse tree is drawn for the lecture's arithmetic grammar only: " + lab.parse_note + ".")


class SchemePage(ctk.CTkFrame):
    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        _muted(self, "The syntax-directed translation scheme this phase implements. E.addr = where the value is; "
                     "S.next, B.true and B.false are inherited labels; 'fall' = no jump, just fall through. "
                     "|| means concatenate code.").grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.table = DataTable(self, columns=(("g", "Group", 76, "w"), ("p", "Production", 190, "w"),
                                              ("a", "Semantic rule / translation action", 420, "w")),
                               stretch="a", rows=14)
        self.table.grid(row=1, column=0, sticky="nsew")
        for i, (g, p, a) in enumerate(SCHEME_ROWS):
            self.table.add(str(i), (g, p, a), tag=g)
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"expression": "accent", "statement": "text", "array": "c_operator", "call": "c_keyword",
                                   "boolean": "warn", "control": "ok"})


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
class IcgView(ctk.CTkFrame):
    TAB_ROWS = (("Three-Address Code", "Quadruples", "Triples", "Indirect Triples"),
                ("Basic Blocks", "Flow Graph", "Generation Steps", "Address Tree"),
                ("Expression Lab", "Translation Scheme", "Notation"))

    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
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
        self.code = CodePage(host, on_highlight)
        self.quads = QuadPage(host, on_highlight)
        self.triples = TriplePage(host, on_highlight, indirect=False)
        self.indirect = TriplePage(host, on_highlight, indirect=True)
        self.blocks = BlocksPage(host, on_highlight)
        self.flow = FlowPage(host)
        self.steps = StepsPage(host, on_highlight)
        self.tree = TreePage(host, on_highlight)
        self.lab = ExprLabPage(host)
        self.scheme = SchemePage(host)
        self.notation = NotationPage(host)
        self.pages = {
            "Three-Address Code": self.code, "Quadruples": self.quads, "Triples": self.triples,
            "Indirect Triples": self.indirect, "Basic Blocks": self.blocks, "Flow Graph": self.flow,
            "Generation Steps": self.steps, "Address Tree": self.tree, "Expression Lab": self.lab,
            "Translation Scheme": self.scheme, "Notation": self.notation,
        }
        for page in self.pages.values():
            page.grid(row=0, column=0, sticky="nsew")
        self.tabs.set("Three-Address Code")
        self._switch("Three-Address Code")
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
        for page in (self.code, self.quads, self.triples, self.indirect, self.blocks, self.flow, self.steps, self.tree):
            page.clear()

    def show_empty(self) -> None:
        self._clear()
        self.banner.set("info", "Press Compile to generate three-address code. The Expression Lab below works without it.")

    def show(self, result: CompilationResult) -> None:
        icg = result.icg
        if icg is None:
            self._clear()
            if result.semantic is None:
                why = "Fix the syntax errors first."
            else:
                n = len(result.semantic.errors)
                why = f"Fix the {n} semantic error{'s' if n != 1 else ''} first: code is generated only for a correct program."
            self.banner.set("err", "Intermediate code was not generated. " + why)
            return
        for page in (self.code, self.quads, self.triples, self.indirect, self.blocks, self.flow, self.steps, self.tree):
            page.show(icg)
        real = len(icg.real)
        text = (f"Three-address code generated: {real} instructions, {icg.temps} temporaries, "
                f"{len(icg.blocks)} basic blocks.")
        if icg.notes:
            self.banner.set("warn", text + f" {len(icg.notes)} construct(s) were skipped: " + icg.notes[0])
        else:
            self.banner.set("ok", text)