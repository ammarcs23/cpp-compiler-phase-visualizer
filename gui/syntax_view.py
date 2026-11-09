"""Phase 2 view: step-by-step parsing, parse tree, AST, grammar."""
from __future__ import annotations

from typing import Callable, Optional, Sequence

import customtkinter as ctk

from compiler.ast_nodes import count_nodes
from compiler.errors import CompileError
from compiler.parser import GRAMMAR, GRAMMAR_NOTES, TraceEvent
from compiler.pipeline import CompilationResult
from compiler.tokens import Token

from .theme import C, MONO, P
from .tree_panel import TreePanel
from .widgets import Banner, DataTable, MessageBox, make_box, set_text

Range = tuple[int, int, int]
MAX_STEP_ROWS = 6000
PLAY_DELAY_MS = 260
ACTION_NAMES = {"enter": "ENTER", "rule": "CHOOSE", "match": "MATCH", "exit": "EXIT", "error": "ERROR"}
ACTION_COLORS = {"enter": "accent", "rule": "c_operator", "match": "ok", "exit": "muted", "error": "err"}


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
                 "production, MATCH consumes a token, EXIT closes the rule.",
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
        self.on_focus([(look.line, look.col, max(1, len(look.lexeme)))] if look.lexeme else [])

        def words(toks: Sequence[Token]) -> str:
            return " ".join(t.lexeme for t in toks if t.lexeme)

        done = self.tokens[max(0, pos - 12): pos]
        ahead = self.tokens[pos: pos + 12]
        stack = "  ›  ".join(ev.stack) if ev.stack else "(empty)"
        action = f"{ACTION_NAMES[ev.kind]}  {ev.text}"
        set_text(self.state, [
            ("Action      ", "label"), (action + "\n", "err" if ev.kind == "error" else None),
            ("Rule stack  ", "label"), (stack + "\n", "stack"),
            ("Consumed    ", "label"), (("… " if pos > 12 else "") + words(done) + "\n", "done"),
            ("Next input  ", "label"), (words(ahead) + (" …" if pos + 12 < len(self.tokens) else ""), "next"),
        ])


class SyntaxView(ctk.CTkFrame):
    PAGES = ("Parsing Steps", "Parse Tree", "AST", "Grammar")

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
        self.tabs = ctk.CTkSegmentedButton(self, values=list(self.PAGES), command=self._switch)
        self.tabs.grid(row=1, column=0, sticky="w", pady=8)

        host = ctk.CTkFrame(self, fg_color="transparent")
        host.grid(row=2, column=0, sticky="nsew")
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self.steps = StepsPage(host, on_highlight)
        self.parse_tree = TreePanel(host)
        self.ast = TreePanel(host)
        self.grammar_box = make_box(host, font_size=12, wrap="none")
        self.pages = {"Parsing Steps": self.steps, "Parse Tree": self.parse_tree,
                      "AST": self.ast, "Grammar": self.grammar_box}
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
        self.messages.show([])

    def show(self, result: CompilationResult) -> None:
        parse = result.parse
        if parse is None:
            self.banner.set("warn", "Syntax analysis was skipped because lexical analysis found errors. "
                                    "Fix them first.")
            self.steps.clear()
            for panel in (self.parse_tree, self.ast):
                panel.show_message("Syntax analysis skipped")
            self.messages.show([])
            return

        self.steps.show(parse.trace, result.lex.tokens)
        self.messages.show(parse.errors)
        if parse.errors:
            err = parse.errors[0]
            self.banner.set("err", f"Syntax error at {err.line}:{err.col}. Parsing stops at the first "
                                   "error - fix it and compile again.")
            msg = "No tree: the parser stopped at the first syntax error.\nOpen 'Parsing Steps' to see where."
            self.parse_tree.show_message(msg)
            self.ast.show_message(msg)
            self.select_page("Parsing Steps")
            self.steps.last()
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
        self.select_page("Parsing Steps")
