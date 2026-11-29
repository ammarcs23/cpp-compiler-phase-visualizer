"""Phase 3 view: semantic analysis.

Tabs: the decorated AST, the order attributes were evaluated in, the symbol table with
types, implicit conversions, the attribute grammar (SDD) behind the checks, a small
SDT lab (annotated parse tree, dependency graph, top-down and bottom-up translation),
a note on the SDT notation, the lecture's "Why Semantics" page (why a parse tree is not enough, the
questions the compiler must answer) and the list of semantic errors with a live example of each.
"""
from __future__ import annotations

from tkinter import ttk
from typing import Callable, Optional, Sequence

import customtkinter as ctk

from compiler.ast_nodes import TreeNode
from compiler.errors import CompileError
from compiler.pipeline import CompilationResult
from compiler.sdt import (DECL_SDD, ERROR_EXAMPLES, EXPR_SDD, LECTURE, NOTATION, QUESTIONS, SCHEME_BOTTOMUP, SCHEME_TOPDOWN, run_decl,
                          run_sdt)
from compiler.semantic import SDD_ROWS, DNode, SemanticResult, iter_dnodes

from .theme import KIND_COLORS, C, MONO, P, style_treeview
from .tree_panel import TreePanel
from .widgets import Banner, DataTable, MessageBox, TabRows, make_box, set_text

Range = tuple[int, int, int]
MAX_TREE_ROWS = 4000
PLAY_DELAY_MS = 220
STEP_COLORS = {"synthesized": "accent", "inherited": "c_operator", "check": "ok", "failed": "err"}


def _muted(master, text: str, wrap: int = 600) -> ctk.CTkLabel:
    return ctk.CTkLabel(master, text=text, anchor="w", justify="left", text_color=C("muted"),
                        font=ctk.CTkFont(size=12), wraplength=wrap)


# ------------------------------------------------------------------ attribute tree
class AttrTree(ctk.CTkFrame):
    """A hierarchical table: the tree in the first column, one attribute per further column."""

    def __init__(self, master, columns: Sequence[tuple[str, str, int, str]], on_select: Optional[Callable[[str], None]] = None) -> None:
        super().__init__(master, fg_color=C("panel"), corner_radius=8)
        self.on_select = on_select
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        style_treeview(self)
        self.tree = ttk.Treeview(self, columns=[c[0] for c in columns], show="tree headings",
                                 style="CV.Treeview", selectmode="browse")
        self.tree.heading("#0", text="Node", anchor="w")
        self.tree.column("#0", width=230, stretch=False, minwidth=120)
        for i, (cid, title, width, anchor) in enumerate(columns):
            self.tree.heading(cid, text=title, anchor=anchor)
            self.tree.column(cid, width=width, anchor=anchor, stretch=(i == len(columns) - 1), minwidth=30)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(6, 0), pady=6)
        bar = ctk.CTkScrollbar(self, command=self.tree.yview)
        bar.grid(row=0, column=1, sticky="ns", pady=6)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.bind("<<TreeviewSelect>>", self._picked)
        self.nodes: dict[str, DNode] = {}
        self.refresh_theme()

    def _picked(self, _e) -> None:
        sel = self.tree.selection()
        if sel and self.on_select:
            self.on_select(sel[0])

    def refresh_theme(self) -> None:
        style_treeview(self)
        for kind, (_fill, line) in KIND_COLORS.items():
            self.tree.tag_configure(kind, foreground=P(line))
        self.tree.tag_configure("bad", foreground=P("err"))

    def clear(self) -> None:
        self.nodes = {}
        self.tree.delete(*self.tree.get_children())

    def fill(self, root: DNode, values: Callable[[DNode], Sequence[str]], open_depth: int = 99,
             limit: int = MAX_TREE_ROWS) -> bool:
        """Show the tree. Returns False if it was cut off at `limit` rows."""
        self.clear()
        count = 0
        stack: list[tuple[str, DNode, int]] = [("", root, 0)]
        while stack:
            parent, node, depth = stack.pop()
            if count >= limit:
                return False
            tag = "bad" if node.type == "error" else node.kind
            iid = self.tree.insert(parent, "end", text=node.label, values=tuple(values(node)),
                                   open=depth < open_depth, tags=(tag,))
            self.nodes[iid] = node
            count += 1
            for child in reversed(node.children):
                stack.append((iid, child, depth + 1))
        return True


def _plain_tree(root: DNode) -> TreeNode:
    """DNode -> TreeNode whose labels carry the attributes, so the diagram view can draw it."""
    def label(d: DNode) -> str:
        bits = []
        if d.type and d.type not in ("—",):
            bits.append(d.type)
        if "val" in d.attrs:
            bits.append("= " + d.attrs["val"])
        if "convert" in d.attrs:
            bits.append("(" + d.attrs["convert"] + ")")
        return d.label + ("   ⟨" + " ".join(bits) + "⟩" if bits else "")

    new = TreeNode(label(root), root.kind, [], root.token, root.ast_type)
    stack = [(root, new)]
    while stack:
        src, dst = stack.pop()
        for kid in src.children:
            child = TreeNode(label(kid), kid.kind, [], kid.token, kid.ast_type)
            dst.children.append(child)
            stack.append((kid, child))
    return new


def _info(d: DNode) -> str:
    parts = []
    for key in ("lvalue", "const", "symbol", "convert", "returns"):
        if key in d.attrs:
            parts.append({"lvalue": "lvalue", "const": "const", "symbol": f"symbol {d.attrs.get('symbol')}",
                          "convert": f"convert {d.attrs.get('convert')}",
                          "returns": f"returns {d.attrs.get('returns')}"}[key])
    return ",  ".join(parts)


# -------------------------------------------------------------------------- pages
class DecoratedPage(ctk.CTkFrame):
    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.root: Optional[DNode] = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        _muted(self, "The decorated (annotated) AST: the AST from syntax analysis, with the attributes the "
                     "semantic rules computed written on every node. Select a node to find it in the code.",
               580).grid(row=0, column=0, sticky="ew", pady=(0, 6))
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self.mode = ctk.CTkSegmentedButton(top, values=["Table", "Diagram"], command=self._apply_mode)
        self.mode.pack(side="left")
        self.info = ctk.CTkLabel(top, text="", text_color=C("muted"), font=ctk.CTkFont(size=12))
        self.info.pack(side="left", padx=10)
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=2, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)
        self.table = AttrTree(
            body, columns=(("type", "type", 100, "w"), ("val", "val", 70, "w"), ("info", "other attributes", 220, "w")),
            on_select=self._picked)
        self.diagram = TreePanel(body)
        self.table.grid(row=0, column=0, sticky="nsew")
        self.diagram.grid(row=0, column=0, sticky="nsew")
        self.mode.set("Table")
        self._apply_mode("Table")

    def _apply_mode(self, mode: str) -> None:
        (self.table if mode == "Table" else self.diagram).tkraise()

    def refresh_theme(self) -> None:
        self.table.refresh_theme()
        self.diagram.refresh_theme()

    def clear(self, message: str) -> None:
        self.root = None
        self.table.clear()
        self.diagram.show_message(message)
        self.info.configure(text="")

    def show(self, root: DNode) -> None:
        self.root = root
        complete = self.table.fill(root, lambda d: (d.type if d.type != "—" else "", d.attrs.get("val", ""), _info(d)),
                                   open_depth=6)
        n = sum(1 for _ in iter_dnodes(root))
        self.info.configure(text=f"{n} nodes" + ("  (table cut off - use the diagram or a shorter program)" if not complete else ""))
        self.diagram.set_tree(_plain_tree(root))
        self.mode.set("Table")
        self._apply_mode("Table")

    def _picked(self, iid: str) -> None:
        d = self.table.nodes.get(iid)
        if d is not None and d.line:
            self.on_highlight([(d.line, d.col, d.length)])


class EvalStepsPage(ctk.CTkFrame):
    """Replays the evaluation of attributes, one semantic rule at a time."""

    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.steps: list = []
        self.index = -1
        self._job: Optional[str] = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        _muted(self, "Every semantic rule that ran, in order. SYNTHESIZED = computed from the children (flows up), "
                     "INHERITED = passed down from the parent (flows down), CHECK = a condition that must hold. "
                     "A red row is a semantic error.", 580).grid(row=0, column=0, sticky="ew", pady=(0, 6))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        for text, width, cmd in (("⏮", 38, self.first), ("◀ Back", 70, self.back), ("Next ▶", 76, self.next),
                                 ("⏭", 38, self.last)):
            ctk.CTkButton(bar, text=text, width=width, command=cmd).pack(side="left", padx=(0, 4))
        self.play_btn = ctk.CTkButton(bar, text="▶ Play", width=80, command=self.toggle_play,
                                      fg_color=C("ok"), hover_color=C("okbg"))
        self.play_btn.pack(side="left", padx=(6, 10))
        self.counter = ctk.CTkLabel(bar, text="", text_color=C("muted"))
        self.counter.pack(side="left")
        self.table = DataTable(
            self, columns=(("no", "#", 40, "center"), ("kind", "Kind", 112, "w"), ("node", "Node", 110, "w"),
                           ("eq", "Semantic rule", 220, "w"), ("res", "Result", 220, "w")),
            stretch="res", on_select=self._picked, rows=9)
        self.table.grid(row=2, column=0, sticky="nsew")
        self.detail = make_box(self, height=84, font_size=12)
        self.detail.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({k: v for k, v in STEP_COLORS.items()})
        self.detail.tag_config("lab", foreground=P("muted"))
        self.detail.tag_config("bad", foreground=P("err"))

    def clear(self) -> None:
        self.stop()
        self.steps, self.index = [], -1
        self.table.clear()
        self.counter.configure(text="")
        set_text(self.detail, [])

    def show(self, steps) -> None:
        self.clear()
        self.steps = list(steps)
        for i, st in enumerate(self.steps[:5000]):
            tag = "failed" if not st.ok else st.kind
            self.table.add(str(i), (st.no, st.kind.upper(), st.node, st.equation, st.result), tag=tag)
        if self.steps:
            self.go(0)

    def go(self, i: int) -> None:
        if self.steps:
            self.table.select(str(max(0, min(min(len(self.steps), 5000) - 1, i))))

    def first(self) -> None:
        self.stop()
        self.go(0)

    def last(self) -> None:
        self.stop()
        self.go(len(self.steps) - 1)

    def back(self) -> None:
        self.stop()
        self.go(self.index - 1)

    def next(self) -> None:
        self.stop()
        self.go(self.index + 1)

    def toggle_play(self) -> None:
        if self._job is not None:
            self.stop()
            return
        if self.index >= len(self.steps) - 1:
            self.go(0)
        self.play_btn.configure(text="⏸ Pause")
        self._tick()

    def _tick(self) -> None:
        if self.index >= min(len(self.steps), 5000) - 1:
            self.stop()
            return
        self.go(self.index + 1)
        self._job = self.after(PLAY_DELAY_MS, self._tick)

    def stop(self) -> None:
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        self.play_btn.configure(text="▶ Play")

    def _picked(self, iid: str) -> None:
        self.index = int(iid)
        st = self.steps[self.index]
        self.counter.configure(text=f"Step {self.index + 1} of {len(self.steps)}")
        self.on_highlight([(st.line, st.col, st.length)] if st.line else [])
        bad = "bad" if not st.ok else None
        set_text(self.detail, [
            ("Grammar rule   ", "lab"), (st.rule + "\n", None),
            ("Semantic rule  ", "lab"), (st.equation + "\n", None),
            ("Result         ", "lab"), (st.result + "\n", bad),
            ("Kind           ", "lab"), (st.kind, None),
        ])


class SymbolsPage(ctk.CTkFrame):
    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.symbols: list = []
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        _muted(self, "The symbol table after semantic analysis: every name with its type, where it lives, and how it "
                     "was used. Names that are never used are flagged.", 580).grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.table = DataTable(
            self, columns=(("no", "#", 36, "center"), ("name", "Name", 86, "w"), ("kind", "Kind", 76, "w"),
                           ("type", "Type", 124, "w"), ("scope", "Scope", 100, "w"), ("reads", "Read", 44, "center"),
                           ("writes", "Write", 46, "center"), ("note", "Notes", 200, "w")),
            stretch="note", on_select=self._picked)
        self.table.grid(row=1, column=0, sticky="nsew")
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"normal": "text", "unused": "warn", "func": "c_keyword"})

    def clear(self) -> None:
        self.symbols = []
        self.table.clear()

    def show(self, symbols) -> None:
        self.clear()
        self.symbols = list(symbols)
        for i, s in enumerate(self.symbols):
            notes = []
            if s.kind == "function":
                notes.append("(" + ", ".join(f"{t}{'&' if r else ''} {n}".strip() for t, n, r in s.params) + ")"
                             + ("" if s.defined else "  prototype only"))
            if s.const:
                notes.append("const" + (f" = {s.value}" if s.value is not None else ""))
            if s.array_len is not None:
                notes.append(f"[0..{s.array_len - 1}]")
            unused = s.kind in ("variable", "array") and not s.used and not s.const and s.level > 1
            if unused:
                notes.append("never used")
            shown_type = s.type if s.kind != "function" else f"{s.type}(" + ", ".join(p[0] for p in s.params) + ")"
            self.table.add(str(i), (s.index if s.index is not None else "–", s.name, s.kind, shown_type, s.scope,
                                    s.reads, s.writes, ";  ".join(notes)),
                           tag="unused" if unused else ("func" if s.kind == "function" else "normal"))

    def _picked(self, iid: str) -> None:
        s = self.symbols[int(iid)]
        if s.line:
            self.on_highlight([(s.line, s.col, len(s.name))])


class ConversionsPage(ctk.CTkFrame):
    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self.items: list = []
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        _muted(self, "Implicit type conversions (coercions) the compiler inserts. WIDENING never loses information "
                     "(int → double). NARROWING can (double → int cuts the fraction), so it gets a warning.",
               580).grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.empty = _muted(self, "", 580)
        self.empty.grid(row=1, column=0, sticky="ew", pady=(0, 4))
        self.table = DataTable(
            self, columns=(("pos", "Line:Col", 76, "center"), ("expr", "Expression", 110, "w"),
                           ("src", "From", 70, "w"), ("dst", "To", 70, "w"), ("kind", "Kind", 86, "w"),
                           ("where", "Where", 140, "w")),
            stretch="where", on_select=self._picked)
        self.table.grid(row=2, column=0, sticky="nsew")
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"widening": "ok", "narrowing": "warn"})

    def clear(self) -> None:
        self.items = []
        self.table.clear()
        self.empty.configure(text="")

    def show(self, conversions) -> None:
        self.clear()
        self.items = list(conversions)
        self.empty.configure(text="" if self.items else "No implicit conversions in this program: every operand already has the type it needs.")
        for i, c in enumerate(self.items):
            self.table.add(str(i), (f"{c.line}:{c.col}", c.what, c.src, c.dst, c.kind, c.where), tag=c.kind)

    def _picked(self, iid: str) -> None:
        c = self.items[int(iid)]
        self.on_highlight([(c.line, c.col, c.length)])


class GrammarPage(ctk.CTkFrame):
    """The attribute grammar (SDD) that the semantic analyzer implements."""

    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        _muted(self, "The attribute grammar (syntax-directed definition) behind this phase: a semantic rule for each "
                     "production of the C++ subset. The Evaluation Steps tab shows these rules running on your code.",
               580).grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.counts = ctk.CTkLabel(self, text="", anchor="w", font=ctk.CTkFont(size=12, weight="bold"))
        self.counts.grid(row=1, column=0, sticky="w", pady=(0, 6))
        self.table = DataTable(
            self, columns=(("group", "Group", 84, "w"), ("prod", "Production", 190, "w"),
                           ("rule", "Semantic rule", 330, "w"), ("kind", "Attribute", 110, "w")),
            stretch="rule", rows=12)
        self.table.grid(row=2, column=0, sticky="nsew")
        for i, (group, prod, rule, kind) in enumerate(SDD_ROWS):
            self.table.add(str(i), (group, prod, rule, kind), tag="inherited" if kind.startswith("inherited") else "synth")
        self.note = make_box(self, height=96, font_size=12)
        self.note.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        set_text(self.note, [(
            "S-attributed: only synthesized attributes (information flows up). Evaluated bottom-up.\n"
            "L-attributed: inherited attributes depend only on the parent and on siblings to the LEFT. "
            "Evaluated in one left-to-right depth-first pass.\n"
            "This analyzer is L-attributed: the type of a declaration flows DOWN to its names, "
            "the function's return type flows DOWN to every return statement, and expression types flow UP.", None)])
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"synth": "accent", "inherited": "c_operator"})

    def show_counts(self, result: Optional[SemanticResult]) -> None:
        if result is None:
            self.counts.configure(text="", text_color=C("muted"))
            return
        n = {"synthesized": 0, "inherited": 0, "check": 0}
        for st in result.steps:
            n[st.kind] += 1
        self.counts.configure(
            text=f"In your program:  {n['synthesized']} synthesized,  {n['inherited']} inherited,  {n['check']} checks evaluated",
            text_color=C("text"))


class SdtLabPage(ctk.CTkFrame):
    """A tiny SDD / SDT you can play with: type an expression or a declaration."""

    SUBTABS = (("Annotated Tree", "Evaluation Order", "Dependencies"),
               ("Top-down SDT", "Bottom-up SDT", "Inherited (declaration)"))

    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        _muted(self, "Type an arithmetic expression. The SDD from the table below computes val (value) and post "
                     "(postfix form) for every node. Each tab shows the same translation from a different angle.",
               580).grid(row=0, column=0, sticky="ew", pady=(0, 6))
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self.entry = ctk.CTkEntry(row, font=(MONO, 14), height=32, width=300)
        self.entry.insert(0, "3 + 4 * (2 - 1) / 2")
        self.entry.pack(side="left")
        self.entry.bind("<Return>", lambda _e: self.run())
        ctk.CTkButton(row, text="Run", width=70, height=32, command=self.run).pack(side="left", padx=8)
        self.summary = ctk.CTkLabel(row, text="", anchor="w", font=ctk.CTkFont(size=12, weight="bold"))
        self.summary.pack(side="left", padx=4)
        self.tabs = TabRows(self, self.SUBTABS, self._switch)
        self.tabs.grid(row=2, column=0, sticky="w", pady=(0, 6))
        host = ctk.CTkFrame(self, fg_color="transparent")
        host.grid(row=3, column=0, sticky="nsew")
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self.pages: dict[str, ctk.CTkFrame] = {}

        # annotated tree
        p = ctk.CTkFrame(host, fg_color="transparent")
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(0, weight=1)
        self.tree = AttrTree(p, columns=(("attrs", "attributes", 400, "w"),))
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.pages["Annotated Tree"] = p
        # evaluation order
        p = ctk.CTkFrame(host, fg_color="transparent")
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(0, weight=1)
        self.order = DataTable(p, columns=(("no", "#", 36, "center"), ("node", "Node", 50, "w"),
                                           ("rule", "Production", 130, "w"), ("res", "Equation (with values)", 300, "w")),
                               stretch="res", rows=10)
        self.order.grid(row=0, column=0, sticky="nsew")
        self.pages["Evaluation Order"] = p
        # dependencies
        self.deps = make_box(host, font_size=12, wrap="none")
        self.deps.grid(row=0, column=0, sticky="nsew")
        self.pages["Dependencies"] = self.deps
        # top-down
        self.td_scheme, self.td_table, p = self._scheme_page(host, "state")
        self.pages["Top-down SDT"] = p
        self.bu_scheme, self.bu_table, p = self._scheme_page(host, "state")
        self.pages["Bottom-up SDT"] = p
        # inherited declaration
        p = ctk.CTkFrame(host, fg_color="transparent")
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(3, weight=1)
        _muted(p, "Inherited attributes: in  D → T L  the type of T is handed DOWN to every name in L "
                  "(L.inh = T.type). Type a declaration:", 560).grid(row=0, column=0, sticky="w")
        drow = ctk.CTkFrame(p, fg_color="transparent")
        drow.grid(row=1, column=0, sticky="ew", pady=4)
        self.decl_entry = ctk.CTkEntry(drow, font=(MONO, 14), height=30, width=240)
        self.decl_entry.insert(0, "int a, b, c;")
        self.decl_entry.pack(side="left")
        self.decl_entry.bind("<Return>", lambda _e: self.run_decl())
        ctk.CTkButton(drow, text="Run", width=70, height=30, command=self.run_decl).pack(side="left", padx=8)
        self.decl_msg = ctk.CTkLabel(drow, text="", anchor="w", font=ctk.CTkFont(size=12))
        self.decl_msg.pack(side="left")
        self.decl_tree = AttrTree(p, columns=(("attrs", "attributes", 300, "w"),))
        self.decl_tree.grid(row=3, column=0, sticky="nsew")
        self.decl_steps = make_box(p, height=120, font_size=12, wrap="none")
        self.decl_steps.grid(row=4, column=0, sticky="ew", pady=(6, 0))
        self.pages["Inherited (declaration)"] = p
        for page in self.pages.values():
            page.grid(row=0, column=0, sticky="nsew")
        self.tabs.set("Annotated Tree")
        self._switch("Annotated Tree")
        self.refresh_theme()
        self.run()
        self.run_decl()

    def _scheme_page(self, host, last: str):
        p = ctk.CTkFrame(host, fg_color="transparent")
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(1, weight=1)
        scheme = make_box(p, height=128, font_size=12, wrap="none")
        scheme.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        table = DataTable(p, columns=(("no", "#", 36, "center"), ("event", "Event", 66, "w"),
                                      ("detail", "Production / action", 260, "w"), ("state", "", 220, "w")),
                          stretch="state", rows=9)
        table.grid(row=1, column=0, sticky="nsew")
        return scheme, table, p

    def refresh_theme(self) -> None:
        self.tree.refresh_theme()
        self.decl_tree.refresh_theme()
        self.order.set_row_colors({"synthesized": "accent", "inherited": "c_operator"})
        self.td_table.set_row_colors({"expand": "accent", "match": "ok", "action": "c_operator"})
        self.bu_table.set_row_colors({"shift": "ok", "reduce": "c_operator"})
        for box in (self.deps, self.td_scheme, self.bu_scheme, self.decl_steps):
            box.tag_config("lab", foreground=P("muted"))
            box.tag_config("hi", foreground=P("accent"))

    def _switch(self, name: str) -> None:
        self.pages[name].tkraise()

    # ----------------------------------------------------------------- running
    def run(self) -> None:
        res = run_sdt(self.entry.get())
        if not res.ok:
            self.summary.configure(text="✖ " + res.error, text_color=C("err"))
            return
        self.summary.configure(text=f"value = {res.value}  ({res.type})     postfix:  {res.postfix}", text_color=C("ok"))
        self.tree.fill(res.tree, lambda d: (d.describe() if d.attrs else "",), open_depth=99)  # type: ignore[arg-type]
        self.order.clear()
        for i, st in enumerate(res.steps):
            self.order.add(str(i), (st.no, st.node, st.rule, st.result), tag=st.kind)
        lines = [("Dependency graph: an arrow A → B means  B's attribute is computed from A's attribute,\n"
                  "so A must be evaluated first.  That is why evaluation goes bottom-up here.\n\n", "lab")]
        lines += [(d + "\n", None) for d in res.deps]
        set_text(self.deps, lines)
        set_text(self.td_scheme, [("L-attributed scheme (left recursion removed, actions embedded):\n", "lab"),
                                  (SCHEME_TOPDOWN, None)])
        set_text(self.bu_scheme, [("S-attributed scheme (actions at the end: a postfix SDT, run on each reduction):\n", "lab"),
                                  (SCHEME_BOTTOMUP, None)])
        self.td_table.clear()
        self.td_table.tree.heading("state", text="Output so far", anchor="w")
        for r in res.topdown:
            self.td_table.add(str(r.no), (r.no, r.event, r.detail, r.state), tag=r.event)
        self.bu_table.clear()
        self.bu_table.tree.heading("state", text="Parser stack  (value in brackets)", anchor="w")
        for r in res.bottomup:
            self.bu_table.add(str(r.no), (r.no, r.event, r.detail, r.state), tag=r.event)

    def run_decl(self) -> None:
        res = run_decl(self.decl_entry.get())
        if not res.ok:
            self.decl_msg.configure(text="✖ " + res.error, text_color=C("err"))
            return
        self.decl_msg.configure(
            text="symbol table:  " + ",  ".join(f"{n} : {t}" for n, t in reversed(res.table)), text_color=C("ok"))
        self.decl_tree.fill(res.tree, lambda d: (d.describe() if d.attrs else "",), open_depth=99)  # type: ignore[arg-type]
        chunks: list[tuple[str, Optional[str]]] = []
        for st in res.steps:
            chunks.append((f"{st.no:>2}  {st.kind:<12} ", "lab"))
            chunks.append((f"{st.equation:<28} → {st.result}\n", None))
        set_text(self.decl_steps, chunks)


class WhyPage(ctk.CTkFrame):
    """The lecture's motivation (why semantic analysis) and the questions the compiler must answer."""

    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=3)
        self.grid_rowconfigure(2, weight=2)
        self.box = make_box(self, font_size=12, wrap="word")
        self.box.grid(row=0, column=0, sticky="nsew")
        chunks = []
        for title, body in LECTURE:
            chunks += [(title + "\n", "head"), (body.replace("\\n", "\n") + "\n\n", None)]
        set_text(self.box, chunks)
        ctk.CTkLabel(self, text="QUESTIONS THE COMPILER MUST ANSWER  (and where this analyzer answers them)",
                     text_color=C("muted"), font=ctk.CTkFont(size=11, weight="bold")).grid(
            row=1, column=0, sticky="w", pady=(8, 3))
        self.table = DataTable(
            self, columns=(("q", "Question", 230, "w"), ("how", "How this analyzer answers it", 270, "w"),
                           ("live", "In your program", 190, "w")), stretch="live", rows=6, on_select=self._picked)
        self.table.grid(row=2, column=0, sticky="nsew")
        self.detail = ctk.CTkLabel(self, text="Select a question to read it in full.", anchor="w", justify="left",
                                   text_color=C("muted"), font=ctk.CTkFont(size=12), wraplength=620)
        self.detail.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        self.rows: dict[str, tuple] = {}
        self.refresh_theme()
        self.show(None)

    def _picked(self, iid: str) -> None:
        q, how, live = self.rows[iid]
        self.detail.configure(text=f"{q}\n→ {how}\n→ In your program: {live or '—'}", text_color=C("text"))

    def refresh_theme(self) -> None:
        self.box.tag_config("head", foreground=P("accent"))
        self.table.set_row_colors({"row": "text", "na": "muted"})

    def show(self, sem: Optional[SemanticResult]) -> None:
        self.table.clear()
        live = {}
        if sem is not None:
            syms = sem.symbols
            funcs = [x for x in syms if x.kind == "function"]
            arrays = [x for x in syms if x.kind == "array"]
            scalars = [x for x in syms if x.kind in ("variable", "parameter")]
            msgs = [e.message for e in sem.errors]
            live = {
                "declared": f"{len(syms)} names declared, {sum('not declared' in m for m in msgs)} undeclared use(s)",
                "types": f"{len(syms)} symbols typed (see Symbols & Types)",
                "arrays": f"{len(arrays)} array(s), {len(scalars)} scalar(s)",
                "args": ", ".join(f"{f.name}({len(f.params)})" for f in funcs) or "no functions",
                "returns": ", ".join(f"{f.name} → {f.type}" for f in funcs) or "no functions",
                "none": "no classes in the subset",
                "dups": f"{sum(('Redeclaration' in m or 'Redefinition' in m) for m in msgs)} duplicate(s)",
                "ast": f"{len(sem.steps)} attribute rules evaluated",
            }
        self.rows = {}
        for k, (q, how, key) in enumerate(QUESTIONS):
            now = live.get(key, "— compile first —" if sem is None else "")
            self.rows[str(k)] = (q, how, now)
            self.table.add(str(k), (q, how, now), tag="na" if key == "none" else "row")


class ErrorsPage(ctk.CTkFrame):
    """The semantic errors named in the lecture, each with a program that triggers it and the real message."""

    def __init__(self, master, on_try: Optional[Callable[[str], None]]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_try = on_try
        self.codes: dict[str, str] = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        _muted(self, "The semantic errors named in the lecture. The analyzer really runs on each example program, so "
                     "the message in the last column is what it reports. Select a row and press the button to try "
                     "the example in the editor.", 580).grid(row=0, column=0, sticky="ew", pady=(0, 6))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self.btn = ctk.CTkButton(bar, text="Load this example and compile", width=230, height=28, command=self._try,
                                 state="disabled")
        self.btn.pack(side="left")
        self.table = DataTable(
            self, columns=(("err", "Semantic error", 200, "w"), ("code", "Example program", 280, "w"),
                           ("msg", "Message of the analyzer", 330, "w")), stretch="msg", on_select=self._picked, rows=6)
        self.table.grid(row=2, column=0, sticky="nsew")
        self.detail = make_box(self, height=110, font_size=12, wrap="word")
        self.detail.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        self.detail.tag_config("head", foreground=P("accent"))
        self.msgs: dict[str, str] = {}
        self.names: dict[str, str] = {}
        self.refresh_theme()
        from compiler.pipeline import compile_source
        for k, (name, code) in enumerate(ERROR_EXAMPLES):
            res = compile_source(code)
            errs = [e for e in res.errors if e.phase == "semantic"]
            msg = errs[0].message if errs else "(no error reported)"
            self.codes[str(k)] = code
            self.msgs[str(k)] = msg
            self.names[str(k)] = name
            self.table.add(str(k), (name, code.replace("\n", "  "), msg), tag="row" if errs else "na")

    def refresh_theme(self) -> None:
        self.table.set_row_colors({"row": "text", "na": "err"})

    def _picked(self, iid: str) -> None:
        self.btn.configure(state="normal" if self.on_try else "disabled")
        set_text(self.detail, [(self.names[iid] + "\n", "head"), (self.codes[iid] + "\n\n", None),
                               ("The analyzer says:  " + self.msgs[iid], None)])

    def _try(self) -> None:
        sel = self.table.tree.selection() if hasattr(self.table, "tree") else ()
        if sel and self.on_try:
            self.on_try(self.codes[sel[0]])


class NotationPage(ctk.CTkFrame):
    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.box = make_box(self, font_size=13, wrap="word")
        self.box.grid(row=0, column=0, sticky="nsew")
        self.refresh_theme()
        lines = []
        for line in NOTATION.split("\n"):
            lines.append((line + "\n", "head" if line and not line.startswith(" ") else None))
        set_text(self.box, lines)

    def refresh_theme(self) -> None:
        self.box.tag_config("head", foreground=P("accent"))


# ---------------------------------------------------------------------------- view
class SemanticView(ctk.CTkFrame):
    TAB_ROWS = (("Decorated AST", "Evaluation Steps", "Symbols & Types", "Conversions"),
                ("Attribute Grammar", "SDT Lab", "SDT Notation"),
                ("Why Semantics", "Semantic Errors"))

    def __init__(self, master, on_highlight: Callable[[Sequence[Range]], None],
                 on_goto: Callable[[CompileError], None], on_try: Optional[Callable[[str], None]] = None) -> None:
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
        self.decorated = DecoratedPage(host, on_highlight)
        self.steps = EvalStepsPage(host, on_highlight)
        self.symbols = SymbolsPage(host, on_highlight)
        self.conversions = ConversionsPage(host, on_highlight)
        self.grammar = GrammarPage(host)
        self.lab = SdtLabPage(host)
        self.notation = NotationPage(host)
        self.why = WhyPage(host)
        self.errors_page = ErrorsPage(host, on_try)
        self.pages = {
            "Decorated AST": self.decorated, "Evaluation Steps": self.steps, "Symbols & Types": self.symbols,
            "Conversions": self.conversions, "Attribute Grammar": self.grammar, "SDT Lab": self.lab,
            "SDT Notation": self.notation, "Why Semantics": self.why, "Semantic Errors": self.errors_page,
        }
        for page in self.pages.values():
            page.grid(row=0, column=0, sticky="nsew")
        self.messages = MessageBox(self, on_goto)
        self.messages.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.tabs.set("Decorated AST")
        self._switch("Decorated AST")
        self.refresh_theme()
        self.show_empty()

    def _switch(self, name: str) -> None:
        self.pages[name].tkraise()

    def refresh_theme(self) -> None:
        self.banner.refresh_theme()
        self.messages.refresh_theme()
        for page in self.pages.values():
            if hasattr(page, "refresh_theme"):
                page.refresh_theme()

    def _clear_pages(self, message: str) -> None:
        self.decorated.clear(message)
        self.steps.clear()
        self.symbols.clear()
        self.conversions.clear()
        self.grammar.show_counts(None)
        self.why.show(None)

    def show_empty(self) -> None:
        self._clear_pages("Press Compile to analyze the program.")
        self.banner.set("info", "Press Compile to check types, scopes and the meaning of the program.")
        self.messages.show([])

    def show(self, result: CompilationResult) -> None:
        sem = result.semantic
        if sem is None or sem.decorated is None:
            reason = ("Fix the lexical errors first." if result.parse is None
                      else "Fix the syntax errors first: semantic analysis needs a complete AST.")
            self._clear_pages("Not run. " + reason)
            self.banner.set("err", "Semantic analysis was skipped. " + reason)
            self.messages.show([])
            return
        self.decorated.show(sem.decorated)
        self.steps.show(sem.steps)
        self.symbols.show(sem.symbols)
        self.conversions.show(sem.conversions)
        self.grammar.show_counts(sem)
        self.why.show(sem)
        e, w = len(sem.errors), len(sem.warnings)
        if e:
            self.banner.set("err", f"{e} semantic error{'s' if e != 1 else ''} found"
                                   + (f" and {w} warning{'s' if w != 1 else ''}" if w else "")
                                   + ". The code has the right shape but does not make sense yet.")
        elif w:
            self.banner.set("warn", f"Semantic analysis passed with {w} warning{'s' if w != 1 else ''}: "
                                    f"{len(sem.steps)} rules evaluated, {len(sem.symbols)} symbols typed.")
        else:
            self.banner.set("ok", f"Semantic analysis passed: {len(sem.steps)} rules evaluated, "
                                  f"{len(sem.symbols)} symbols typed, no problems.")
        self.messages.show(sem.diagnostics)