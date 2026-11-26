"""Phase 2 view: step-by-step parsing, parse tree, AST, derivations, precedence, grammar."""
from __future__ import annotations

from typing import Callable, Optional, Sequence

import customtkinter as ctk

from compiler.ast_nodes import TreeNode, count_nodes
from compiler.derivation import derivation_roots, derive
from compiler.errors import CompileError
from compiler.parser import GRAMMAR, GRAMMAR_NOTES, TraceEvent
from compiler.precedence import precedence_demo, precedence_rows
from compiler.pipeline import CompilationResult
from compiler.tokens import Token

from .theme import C, MONO, P
from .tree_panel import TreePanel
from .widgets import Banner, DataTable, MessageBox, TabRows, make_box, set_text

Range = tuple[int, int, int]
MAX_STEP_ROWS = 6000
PLAY_DELAY_MS = 260
ACTION_NAMES = {"enter": "ENTER", "rule": "CHOOSE", "match": "MATCH", "exit": "EXIT", "error": "ERROR",
                "recover": "RECOVER"}
ACTION_COLORS = {"enter": "accent", "rule": "c_operator", "match": "ok", "exit": "muted", "error": "err",
                 "recover": "warn"}


class StepsPage(ctk.CTkFrame):
    """Replays the parser's work one step at a time."""

    def __init__(self, master, on_focus: Callable[[Sequence[Range]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_focus = on_focus
        self.trace: list[TraceEvent] = []
        self.tokens: list[Token] = []
        self.index = -1
        self._job: Optional[str] = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(
            self, anchor="w", justify="left", text_color=C("muted"), font=ctk.CTkFont(size=12),
            text="The parser reads tokens left to right. ENTER opens a grammar rule, CHOOSE picks a "
                 "production, MATCH consumes a token, EXIT closes the rule. After an error the parser "
                 "RECOVERs (panic mode) and keeps checking the rest of the code.",
            wraplength=560,
        ).grid(row=0, column=0, sticky="ew", pady=(0, 6))

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        for text, width, cmd in (("⏮", 38, self.first), ("◀ Back", 70, self.back),
                                 ("Next ▶", 76, self.next), ("⏭", 38, self.last)):
            ctk.CTkButton(bar, text=text, width=width, command=cmd).pack(side="left", padx=(0, 4))
        self.play_btn = ctk.CTkButton(bar, text="▶ Play", width=80, command=self.toggle_play,
                                      fg_color=C("ok"), hover_color=C("okbg"))
        self.play_btn.pack(side="left", padx=(6, 10))
        self.counter = ctk.CTkLabel(bar, text="", text_color=C("muted"))
        self.counter.pack(side="left")

        self.table = DataTable(
            self,
            columns=(("step", "Step", 52, "center"), ("action", "Action", 76, "w"),
                     ("detail", "Rule / token", 330, "w"), ("look", "Lookahead", 120, "w")),
            stretch="detail", on_select=self._picked,
        )
        self.table.grid(row=2, column=0, sticky="nsew")

        self.state = make_box(self, height=112, font_size=12)
        self.state.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        self.refresh_theme()

    # ----------------------------------------------------------------- theme
    def refresh_theme(self) -> None:
        self.table.set_row_colors({k: v for k, v in ACTION_COLORS.items()})
        for tag, key in (("label", "muted"), ("stack", "accent"), ("done", "ok"),
                         ("next", "c_operator"), ("err", "err")):
            self.state.tag_config(tag, foreground=P(key))

    # ------------------------------------------------------------------ data
    def clear(self) -> None:
        self.stop()
        self.trace, self.tokens, self.index = [], [], -1
        self.table.clear()
        self.counter.configure(text="")
        set_text(self.state, [("Nothing to show yet.", "label")])

    def show(self, trace: list[TraceEvent], tokens: list[Token]) -> None:
        self.clear()
        self.trace, self.tokens = trace, tokens
        for i, ev in enumerate(trace[:MAX_STEP_ROWS]):
            look = tokens[min(ev.pos, len(tokens) - 1)]
            detail = "  " * min(ev.depth, 10) + ev.text
            self.table.add(str(i), (i + 1, ACTION_NAMES[ev.kind], detail,
                                    "EOF" if look.lexeme == "" else look.lexeme), tag=ev.kind)
        if trace:
            self.go(0)

    # ------------------------------------------------------------ navigation
    def go(self, i: int) -> None:
        if not self.trace:
            return
        i = max(0, min(min(len(self.trace), MAX_STEP_ROWS) - 1, i))
        self.table.select(str(i))  # fires _picked

    def first(self) -> None:
        self.stop()
        self.go(0)

    def last(self) -> None:
        self.stop()
        self.go(len(self.trace) - 1)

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
        if self.trace and self.index >= min(len(self.trace), MAX_STEP_ROWS) - 1:
            self.go(0)
        self.play_btn.configure(text="⏸ Pause")
        self._tick()

    def _tick(self) -> None:
        limit = min(len(self.trace), MAX_STEP_ROWS) - 1
        if self.index >= limit:
            self.stop()
            return
        self.go(self.index + 1)
        self._job = self.after(PLAY_DELAY_MS, self._tick)

    def stop(self) -> None:
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        self.play_btn.configure(text="▶ Play")

    # ------------------------------------------------------------ one step
    def _picked(self, iid: str) -> None:
        self.index = int(iid)
        ev = self.trace[self.index]
        self.counter.configure(text=f"Step {self.index + 1} of {len(self.trace)}")
        pos = min(ev.pos, len(self.tokens) - 1)
        look = self.tokens[pos]
        self.on_focus([(look.line, look.col, max(1, look.length))] if look.lexeme else [])

        def words(toks: Sequence[Token]) -> str:
            return " ".join(t.lexeme for t in toks if t.lexeme)

        done = self.tokens[max(0, pos - 12): pos]
        ahead = self.tokens[pos: pos + 12]
        stack = "  ›  ".join(ev.stack) if ev.stack else "(empty)"
        action = f"{ACTION_NAMES[ev.kind]}  {ev.text}"
        set_text(self.state, [
            ("Action      ", "label"), (action + "\n", "err" if ev.kind == "error" else ("next" if ev.kind == "recover" else None)),
            ("Rule stack  ", "label"), (stack + "\n", "stack"),
            ("Consumed    ", "label"), (("… " if pos > 12 else "") + words(done) + "\n", "done"),
            ("Next input  ", "label"), (words(ahead) + (" …" if pos + 12 < len(self.tokens) else ""), "next"),
        ])


class DerivationsPage(ctk.CTkFrame):
    """Leftmost and rightmost derivation of a statement (or the whole program)."""

    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self._roots: list[tuple[str, TreeNode]] = []
        ctk.CTkLabel(
            self, anchor="w", justify="left", text_color=C("muted"), font=ctk.CTkFont(size=12), wraplength=580,
            text="A derivation starts with the start symbol and rewrites ONE non-terminal per step. Leftmost "
                 "always rewrites the leftmost non-terminal, rightmost the rightmost one - and both build the "
                 "same parse tree (Lecture 5). Pick a statement; a whole program is very long.",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 6))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self.menu = ctk.CTkOptionMenu(bar, values=["-"], width=330, command=lambda _v: self._refresh())
        self.menu.pack(side="left")
        self.mode = ctk.CTkSegmentedButton(bar, values=["Leftmost", "Rightmost"], command=lambda _v: self._refresh())
        self.mode.pack(side="left", padx=10)
        self.mode.set("Leftmost")
        self.table = DataTable(
            self, columns=(("step", "Step", 48, "center"), ("rule", "Rule applied", 300, "w"),
                           ("form", "Sentential form", 360, "w")),
            stretch="form",
        )
        self.table.grid(row=2, column=0, sticky="nsew")
        self.footer = ctk.CTkLabel(self, text="", anchor="w", text_color=C("muted"), font=ctk.CTkFont(size=12))
        self.footer.grid(row=3, column=0, sticky="ew", pady=(6, 0))

    def refresh_theme(self) -> None:
        self.table.refresh_theme()

    def clear(self, message: str = "") -> None:
        self._roots = []
        self.table.clear()
        self.menu.configure(values=["-"])
        self.menu.set("-")
        self.footer.configure(text=message)

    def show(self, tree: TreeNode) -> None:
        self._roots = derivation_roots(tree)
        labels, seen = [], {}
        for label, _node in self._roots:
            seen[label] = seen.get(label, 0) + 1
            labels.append(label if seen[label] == 1 else f"{label}  ({seen[label]})")
        self._labels = labels
        self.menu.configure(values=labels)
        # open on something interesting: skip the one-step #include / using lines when we can
        pick = next((i for i, (_l, n) in enumerate(self._roots)
                     if n.label not in ("include_directive", "using_directive")), 0)
        self.menu.set(labels[pick])
        self._refresh()

    def _refresh(self) -> None:
        if not self._roots:
            return
        idx = self._labels.index(self.menu.get()) if self.menu.get() in self._labels else 0
        node = self._roots[idx][1]
        d = derive(node, "left" if self.mode.get() == "Leftmost" else "right")
        self.table.clear()
        for st in d.steps:
            self.table.add(str(st.step), (st.step, st.rule or "(start symbol)", st.form))
        last = d.steps[-1]
        self.footer.configure(text=f"{len(d.steps) - 1} step{'s' if len(d.steps) != 2 else ''}" + ("  (cut off - too long)" if d.truncated else "")
                                   + ".  The parse tree below this node skips single-child chains, so the "
                                     "step count is smaller than in a textbook grammar.")
        if d.steps:
            self.table.select(str(last.step))


class PrecedencePage(ctk.CTkFrame):
    """Precedence/associativity table and the ambiguity demonstration (Lecture 7)."""

    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=2)
        self.grid_rowconfigure(4, weight=3)
        ctk.CTkLabel(
            self, anchor="w", justify="left", text_color=C("muted"), font=ctk.CTkFont(size=12), wraplength=580,
            text="Precedence says which operator takes a shared operand (2+3*4 is 2+(3*4)); associativity "
                 "says how equal operators group. This table is generated from the parser's own grammar "
                 "levels, loosest first.",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.table = DataTable(
            self, columns=(("rank", "#", 30, "center"), ("ops", "Operators", 138, "w"),
                           ("assoc", "Groups", 122, "w"), ("rule", "Grammar rule", 152, "w"),
                           ("ex", "Example", 220, "w")),
            stretch="ex", rows=10,
        )
        self.table.grid(row=1, column=0, sticky="nsew")
        for row in precedence_rows():
            self.table.add(str(row.rank), (row.rank, row.operators, row.associativity, row.rule, row.example))
        ctk.CTkLabel(
            self, anchor="w", text_color=C("muted"), font=ctk.CTkFont(size=12), wraplength=580,
            text="Ambiguity demo: type an expression and compare an ambiguous grammar with the layered one.",
        ).grid(row=2, column=0, sticky="ew", pady=(10, 4))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=3, column=0, sticky="ew", pady=(0, 6))
        self.entry = ctk.CTkEntry(bar, width=260)
        self.entry.insert(0, "x - 2 * y")
        self.entry.pack(side="left")
        self.entry.bind("<Return>", lambda _e: self.run())
        ctk.CTkButton(bar, text="Compare grammars", width=150, command=self.run).pack(side="left", padx=8)
        self.box = make_box(self, font_size=12, wrap="none")
        self.box.grid(row=4, column=0, sticky="nsew")
        self.run()

    def refresh_theme(self) -> None:
        self.table.refresh_theme()

    def run(self) -> None:
        set_text(self.box, [(precedence_demo(self.entry.get()), None)])


class SyntaxView(ctk.CTkFrame):
    TAB_ROWS = (("Parsing Steps", "Parse Tree", "AST"), ("Derivations", "Precedence", "Grammar"))
    PAGES = tuple(name for row in TAB_ROWS for name in row)

    def __init__(
        self,
        master,
        on_highlight: Callable[[Sequence[Range]], None],
        on_goto: Callable[[CompileError], None],
    ) -> None:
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
        self.steps = StepsPage(host, on_highlight)
        self.parse_tree = TreePanel(host)
        self.ast = TreePanel(host)
        self.derivations = DerivationsPage(host)
        self.precedence = PrecedencePage(host)
        self.grammar_box = make_box(host, font_size=12, wrap="none")
        self.pages = {"Parsing Steps": self.steps, "Parse Tree": self.parse_tree, "AST": self.ast,
                      "Derivations": self.derivations, "Precedence": self.precedence,
                      "Grammar": self.grammar_box}
        for page in self.pages.values():
            page.grid(row=0, column=0, sticky="nsew")
        set_text(self.grammar_box, [(GRAMMAR, None), (GRAMMAR_NOTES, "note")])

        self.messages = MessageBox(self, on_goto, height=60)
        self.messages.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.tabs.set("Parsing Steps")
        self._switch("Parsing Steps")
        self.refresh_theme()
        self.show_empty()

    def refresh_theme(self) -> None:
        self.banner.refresh_theme()
        self.messages.refresh_theme()
        self.steps.refresh_theme()
        self.parse_tree.refresh_theme()
        self.ast.refresh_theme()
        self.derivations.refresh_theme()
        self.precedence.refresh_theme()
        self.grammar_box.tag_config("note", foreground=P("muted"))

    def _switch(self, name: str) -> None:
        self.pages[name].tkraise()

    def select_page(self, name: str) -> None:
        self.tabs.set(name)
        self._switch(name)

    # ------------------------------------------------------------------ data
    def show_empty(self) -> None:
        self.banner.set("info", "Press Compile to run the parser.")
        self.steps.clear()
        self.parse_tree.show_message("The parse tree will appear here.")
        self.ast.show_message("The AST will appear here.")
        self.derivations.clear("Compile a program that parses without errors to see its derivations.")
        self.messages.show([])

    def show(self, result: CompilationResult) -> None:
        parse = result.parse
        if parse is None:
            self.banner.set("warn", "Syntax analysis was skipped because lexical analysis found errors. "
                                    "Fix them first.")
            self.steps.clear()
            for panel in (self.parse_tree, self.ast):
                panel.show_message("Syntax analysis skipped")
            self.derivations.clear("Syntax analysis was skipped.")
            self.messages.show([])
            return

        self.steps.show(parse.trace, result.lex.tokens)
        self.messages.show(parse.errors)
        if parse.errors:
            n = len(parse.errors)
            err = parse.errors[0]
            self.banner.set("err", f"{n} syntax error{'s' if n != 1 else ''} found, first at {err.line}:{err.col}. "
                                   "After each error the parser recovers (panic mode) and keeps checking.")
            msg = "No tree: the code has syntax errors.\nOpen 'Parsing Steps' to see where the parser failed."
            self.parse_tree.show_message(msg)
            self.ast.show_message(msg)
            self.derivations.clear("No derivation: the code has syntax errors.")
            self.select_page("Parsing Steps")
            first_error = next((i for i, ev in enumerate(parse.trace) if ev.kind == "error"), len(parse.trace) - 1)
            self.steps.go(first_error)
            return

        assert parse.parse_tree is not None and parse.ast is not None
        items = parse.ast.children
        includes = sum(1 for n in items if n.type == "Include")
        functions = sum(1 for n in items if n.type in ("FunctionDef", "FunctionDecl"))
        self.banner.set(
            "ok",
            f"Parsed successfully: {includes} include(s), {functions} function(s) · "
            f"{len(parse.trace)} parsing steps · parse tree {count_nodes(parse.parse_tree)} nodes · "
            f"AST {count_nodes(parse.ast)} nodes",
        )
        self.parse_tree.set_tree(parse.parse_tree)
        self.ast.set_tree(parse.ast)
        self.derivations.show(parse.parse_tree)
        self.select_page("Parsing Steps")
