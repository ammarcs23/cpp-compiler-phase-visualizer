"""Phase 1 view: tokens, symbol table, table operations, scopes, patterns, macros, error recovery."""
from __future__ import annotations

from typing import Callable, Optional, Sequence

import customtkinter as ctk

from compiler.errors import CompileError
from compiler.lexer import LexResult
from compiler.patterns import RELOP_DFA, pattern_rows
from compiler.grammar_lab import render_table
from compiler.scopes import ScopeTable
from compiler.tokens import KEYWORDS, Token, TokenType as T

from .theme import CATEGORY_COLOR, C, P
from .widgets import Banner, DataTable, MessageBox, TabRows, make_box, set_text

Range = tuple[int, int, int]  # (line, col, length)


def _attribute(tok: Token) -> str:
    if tok.type == T.IDENTIFIER:
        return f"→ symbol table #{tok.symbol}"
    if tok.type == T.HEADER_NAME:
        return f"header: {tok.value}"
    if tok.value is not None:
        return repr(tok.value)
    return "—"


def _note(master, text: str, wrap: int = 580) -> ctk.CTkLabel:
    return ctk.CTkLabel(master, anchor="w", justify="left", text_color=C("muted"),
                        font=ctk.CTkFont(size=12), text=text, wraplength=wrap)


class LexicalView(ctk.CTkFrame):
    TAB_ROWS = (
        ("Tokens", "Symbol Table", "Operations", "Scopes"),
        ("Patterns", "Preprocessor", "Recovery", "Token Stream"),
    )
    PAGES = tuple(name for row in TAB_ROWS for name in row)

    def __init__(
        self,
        master,
        on_highlight: Callable[[Sequence[Range]], None],
        on_goto: Callable[[CompileError], None],
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_highlight = on_highlight
        self._tokens: list[Token] = []
        self._symbols: list = []
        self._scope_entries: dict[str, tuple[int, int, int]] = {}
        self._scope_ops: dict[str, tuple[int, int, int]] = {}
        self._sym_ops: dict[str, tuple[int, int, int]] = {}
        self._recoveries: dict[str, tuple[int, int, int]] = {}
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
        self.pages = {
            "Tokens": self._build_tokens_page(host),
            "Symbol Table": self._build_symbols_page(host),
            "Operations": self._build_ops_page(host),
            "Scopes": self._build_scopes_page(host),
            "Patterns": self._build_patterns_page(host),
            "Preprocessor": self._build_macros_page(host),
            "Recovery": self._build_recovery_page(host),
            "Token Stream": self._build_stream_page(host),
        }
        for page in self.pages.values():
            page.grid(row=0, column=0, sticky="nsew")

        self.messages = MessageBox(self, on_goto)
        self.messages.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.tabs.set("Tokens")
        self._switch("Tokens")
        self.refresh_theme()
        self.show_empty()

    # ----------------------------------------------------------------- pages
    def _page(self, host, rows: int) -> ctk.CTkFrame:
        page = ctk.CTkFrame(host, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        for r in range(rows):
            page.grid_rowconfigure(r, weight=0)
        return page

    def _build_tokens_page(self, host) -> ctk.CTkFrame:
        page = self._page(host, 2)
        page.grid_rowconfigure(1, weight=1)
        stats = ctk.CTkFrame(page, fg_color="transparent")
        stats.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.stat_values: dict[str, ctk.CTkLabel] = {}
        titles = (("tokens", "Tokens"), ("symbols", "Symbols"), ("comments", "Comments skipped"),
                  ("errors", "Errors"), ("warnings", "Warnings"))
        for i, (key, title) in enumerate(titles):
            card = ctk.CTkFrame(stats, fg_color=C("panel2"), corner_radius=8)
            card.grid(row=0, column=i, sticky="ew", padx=(0, 6 if i < len(titles) - 1 else 0))
            stats.grid_columnconfigure(i, weight=1, uniform="stat")
            value = ctk.CTkLabel(card, text="–", font=ctk.CTkFont(size=20, weight="bold"))
            value.pack(anchor="w", padx=10, pady=(6, 0))
            ctk.CTkLabel(card, text=title, text_color=C("muted"), font=ctk.CTkFont(size=11)
                         ).pack(anchor="w", padx=10, pady=(0, 6))
            self.stat_values[key] = value
        self.token_table = DataTable(
            page,
            columns=(("no", "#", 46, "center"), ("pos", "Line:Col", 76, "center"),
                     ("type", "Token type", 140, "w"), ("lexeme", "Lexeme", 150, "w"),
                     ("attr", "Attribute", 180, "w")),
            stretch="attr", on_select=self._token_picked,
        )
        self.token_table.grid(row=1, column=0, sticky="nsew")
        return page

    def _build_symbols_page(self, host) -> ctk.CTkFrame:
        page = self._page(host, 3)
        page.grid_rowconfigure(1, weight=1)
        _note(page, "Every identifier is stored once. Select a row to highlight all its uses in the code."
              ).grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.symbol_table = DataTable(
            page,
            columns=(("no", "#", 44, "center"), ("name", "Name", 130, "w"),
                     ("cat", "Category", 160, "w"), ("first", "First seen", 96, "center"),
                     ("uses", "Uses", 56, "center"), ("lines", "Lines", 110, "w")),
            stretch="lines", on_select=self._symbol_picked,
        )
        self.symbol_table.grid(row=1, column=0, sticky="nsew")
        self.symbol_note = _note(page, "")
        self.symbol_note.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        return page

    def _build_ops_page(self, host) -> ctk.CTkFrame:
        page = self._page(host, 3)
        page.grid_rowconfigure(1, weight=1)
        _note(page, "Symbol table operations (Lecture 4). For every word the scanner calls lookup(name). "
                    "If it is a reserved word it becomes a keyword; if it is new, insert(name) adds it; "
                    "otherwise the existing entry is reused.").grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.ops_table = DataTable(
            page,
            columns=(("step", "#", 46, "center"), ("op", "Operation", 112, "w"),
                     ("result", "Result", 280, "w"), ("pos", "Line:Col", 80, "center")),
            stretch="result", on_select=self._op_picked,
        )
        self.ops_table.grid(row=1, column=0, sticky="nsew")
        self.ops_note = _note(page, "")
        self.ops_note.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        return page

    def _build_scopes_page(self, host) -> ctk.CTkFrame:
        page = self._page(host, 5)
        page.grid_rowconfigure(1, weight=3)
        page.grid_rowconfigure(3, weight=2)
        self.scope_note = _note(page, "")
        self.scope_note.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.scope_table = DataTable(
            page,
            columns=(("no", "#", 34, "center"), ("name", "Name", 80, "w"), ("kind", "Kind", 98, "w"),
                     ("type", "Type", 84, "w"), ("level", "Level", 48, "center"),
                     ("scope", "Scope", 100, "w"), ("addr", "Addr", 50, "center"),
                     ("size", "Size", 46, "center"), ("info", "Bounds / parameters", 150, "w")),
            stretch="info", on_select=self._scope_entry_picked, rows=7,
        )
        self.scope_table.grid(row=1, column=0, sticky="nsew")
        _note(page, "Lookups: a name is searched in the current scope first, then in each parent scope up to "
                    "the global scope (Lecture 4, Scope Management)."
              ).grid(row=2, column=0, sticky="ew", pady=(8, 4))
        self.lookup_table = DataTable(
            page,
            columns=(("step", "#", 34, "center"), ("op", "Op", 66, "w"), ("name", "Name", 72, "w"),
                     ("pos", "Line:Col", 78, "center"), ("search", "Scopes searched", 128, "w"),
                     ("result", "Result", 280, "w")),
            stretch="result", on_select=self._scope_op_picked, rows=6,
        )
        self.lookup_table.grid(row=3, column=0, sticky="nsew")
        return page

    def _build_patterns_page(self, host) -> ctk.CTkFrame:
        page = self._page(host, 4)
        page.grid_rowconfigure(1, weight=3)
        page.grid_rowconfigure(3, weight=2)
        _note(page, "A token is a class of words, a pattern is the regular expression that describes it, "
                    "a lexeme is one piece of source text that matched (Lecture 3)."
              ).grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.pattern_table = DataTable(
            page,
            columns=(("token", "Token", 112, "w"), ("pattern", "Pattern (regular expression)", 220, "w"),
                     ("seen", "Lexemes in your code", 200, "w"), ("count", "Count", 48, "center")),
            stretch="seen", rows=9,
        )
        self.pattern_table.grid(row=1, column=0, sticky="nsew")
        _note(page, "Relational operators need LOOKAHEAD: after '<' the scanner must read one more character "
                    "to know if it is <, <= or <<. If it was not part of the lexeme it is pushed back "
                    "(Lecture 3 and 5)."
              ).grid(row=2, column=0, sticky="ew", pady=(8, 4))
        self.dfa_box = make_box(page, font_size=12, wrap="none")
        self.dfa_box.grid(row=3, column=0, sticky="nsew")
        set_text(self.dfa_box, [(render_table(
            ["State", "Input", "Next", "What the scanner does"],
            [list(r) for r in RELOP_DFA], 62), None)])
        return page

    def _build_macros_page(self, host) -> ctk.CTkFrame:
        page = self._page(host, 5)
        page.grid_rowconfigure(1, weight=1)
        page.grid_rowconfigure(3, weight=1)
        self.macro_note = _note(page, "")
        self.macro_note.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.macro_table = DataTable(
            page,
            columns=(("name", "Macro", 150, "w"), ("body", "Replacement text", 250, "w"),
                     ("line", "Line", 50, "center"), ("uses", "Uses", 50, "center")),
            stretch="body", rows=5,
        )
        self.macro_table.grid(row=1, column=0, sticky="nsew")
        _note(page, "Expansions: every place a macro was replaced by its body (the preprocessor's job, "
                    "done by the scanner here)."
              ).grid(row=2, column=0, sticky="ew", pady=(8, 4))
        self.expansion_table = DataTable(
            page,
            columns=(("pos", "Line:Col", 80, "center"), ("written", "Written as", 170, "w"),
                     ("becomes", "Becomes", 250, "w")),
            stretch="becomes", on_select=self._expansion_picked, rows=5,
        )
        self.expansion_table.grid(row=3, column=0, sticky="nsew")
        self._expansions: dict[str, tuple[int, int, int]] = {}
        return page

    def _build_recovery_page(self, host) -> ctk.CTkFrame:
        page = self._page(host, 3)
        page.grid_rowconfigure(1, weight=1)
        _note(page, "Lexical errors do not stop the scanner. It recovers, so one run reports every error. "
                    "Panic mode deletes characters until a well-formed token can start; other strategies "
                    "insert, replace or transpose a character (Lecture 5)."
              ).grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.recovery_table = DataTable(
            page,
            columns=(("pos", "Line:Col", 80, "center"), ("problem", "Problem", 220, "w"),
                     ("action", "What the scanner did", 300, "w")),
            stretch="action", on_select=self._recovery_picked,
        )
        self.recovery_table.grid(row=1, column=0, sticky="nsew")
        self.recovery_note = _note(page, "")
        self.recovery_note.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        return page

    def _build_stream_page(self, host) -> ctk.CTkFrame:
        self.stream_box = make_box(host, font_size=13)
        return self.stream_box

    # ---------------------------------------------------------------- theming
    def _tables(self):
        return (self.token_table, self.symbol_table, self.ops_table, self.scope_table, self.lookup_table,
                self.pattern_table, self.macro_table, self.expansion_table, self.recovery_table)

    def refresh_theme(self) -> None:
        self.banner.refresh_theme()
        self.messages.refresh_theme()
        self.token_table.set_row_colors({cat: key for cat, key in CATEGORY_COLOR.items()})
        self.symbol_table.set_row_colors({"identifier": "text", "library": "muted"})
        self.ops_table.set_row_colors({"keyword": "c_keyword", "hit": "ok", "miss": "warn", "insert": "accent"})
        self.scope_table.set_row_colors({"function": "accent", "variable": "text", "array": "c_number",
                                         "parameter": "c_operator", "prototype": "muted", "redecl": "err"})
        self.lookup_table.set_row_colors({"hit": "ok", "miss": "err", "insert": "accent", "check": "muted"})
        for table in (self.pattern_table, self.macro_table, self.expansion_table, self.recovery_table):
            table.refresh_theme()
        for cat, key in CATEGORY_COLOR.items():
            self.stream_box.tag_config(cat, foreground=P(key))

    def _switch(self, name: str) -> None:
        self.pages[name].tkraise()

    def select_page(self, name: str) -> None:
        self.tabs.set(name)
        self._switch(name)

    # ------------------------------------------------------------------- data
    def show_empty(self) -> None:
        self._tokens, self._symbols = [], []
        for table in self._tables():
            table.clear()
        for label in self.stat_values.values():
            label.configure(text="–", text_color=C("text"))
        self.banner.set("info", "Press Compile to scan the source code.")
        self.symbol_note.configure(text="")
        self.ops_note.configure(text="")
        self.scope_note.configure(text="Press Compile. The scoped symbol table is built after a successful parse.")
        self.macro_note.configure(text="Press Compile.")
        self.recovery_note.configure(text="")
        set_text(self.stream_box, [])
        self.messages.show([])

    def show(self, lex: LexResult, scopes: Optional[ScopeTable] = None) -> None:
        self._tokens = list(lex.tokens)
        self._symbols = list(lex.symbols)
        self._fill_tokens()
        self._fill_symbols(lex)
        self._fill_ops(lex)
        self._fill_scopes(scopes)
        self._fill_patterns()
        self._fill_macros(lex)
        self._fill_recovery(lex)
        self._fill_stream()

        real = len(self._tokens) - 1  # not counting EOF
        self.stat_values["tokens"].configure(text=str(real))
        self.stat_values["symbols"].configure(text=str(len(self._symbols)))
        self.stat_values["comments"].configure(text=str(lex.comments_skipped))
        self.stat_values["errors"].configure(
            text=str(len(lex.errors)), text_color=C("err") if lex.errors else C("text"))
        self.stat_values["warnings"].configure(
            text=str(len(lex.warnings)), text_color=C("warn") if lex.warnings else C("text"))

        if lex.errors:
            n = len(lex.errors)
            self.banner.set("err", f"{n} lexical error{'s' if n != 1 else ''} found. "
                                   "Syntax analysis was skipped - fix these first.")
        elif lex.warnings:
            self.banner.set("warn", f"Lexical analysis complete: {real} tokens, "
                                    f"{len(self._symbols)} symbols - with {len(lex.warnings)} warning(s).")
        else:
            self.banner.set("ok", f"Lexical analysis complete: {real} tokens, "
                                  f"{len(self._symbols)} symbols in the symbol table.")
        self.messages.show(lex.diagnostics)

    def _fill_tokens(self) -> None:
        self.token_table.clear()
        for i, tok in enumerate(self._tokens):
            self.token_table.add(
                str(i),
                (i + 1, tok.position, tok.type.name, tok.lexeme or "<EOF>", _attribute(tok)),
                tag=tok.category,
            )

    def _fill_symbols(self, lex: LexResult) -> None:
        self.symbol_table.clear()
        for sym in self._symbols:
            lines = sym.lines
            shown = ", ".join(str(n) for n in lines[:8]) + (" …" if len(lines) > 8 else "")
            self.symbol_table.add(
                str(sym.index),
                (sym.index, sym.name, sym.category, f"{sym.first_line}:{sym.first_col}",
                 len(sym.occurrences), shown),
                tag="library" if sym.library else "identifier",
            )
        used: list[str] = []
        for tok in self._tokens:
            if tok.type == T.KEYWORD and tok.lexeme not in used:
                used.append(tok.lexeme)
        keywords = ", ".join(used) if used else "none"
        self.symbol_note.configure(
            text=f"Reserved words are kept in the keyword table, not here. Used in this program: {keywords}.\n"
                 "Type, scope and address of each name are in the Scopes tab."
        )

    def _fill_ops(self, lex: LexResult) -> None:
        self.ops_table.clear()
        self._sym_ops = {}
        for op in lex.symbols.ops:
            kind = "keyword" if op.keyword else ("insert" if op.op == "insert" else ("hit" if op.found else "miss"))
            self.ops_table.add(
                str(op.step), (op.step, f"{op.op}({op.name})", op.result, f"{op.line}:{op.col}"), tag=kind)
            self._sym_ops[str(op.step)] = (op.line, op.col, len(op.name))
        more = "  (log cut off - the program is very long)" if lex.symbols.ops_truncated else ""
        self.ops_note.configure(
            text=f"The keyword table is pre-filled with {len(KEYWORDS)} reserved words, so a word found there "
                 f"is a keyword and is never inserted.{more}")

    def _fill_scopes(self, scopes: Optional[ScopeTable]) -> None:
        self.scope_table.clear()
        self.lookup_table.clear()
        self._scope_entries, self._scope_ops = {}, {}
        if scopes is None:
            self.scope_note.configure(
                text="The scoped symbol table is built after the code parses successfully. "
                     "Fix the errors, then compile again.")
            return
        entries = scopes.entries
        self.scope_note.configure(
            text=f"{len(entries)} declaration(s) in {len(scopes.scopes)} scope(s), {scopes.max_level} nesting "
                 "level(s). Level 1 is global; every { } block opens one level deeper. "
                 "Addr = byte offset inside the function's storage (globals start at 0).")
        for e in entries:
            if e.kind in ("array",):
                info = f"[{e.lower} .. {e.upper}]" if e.lower is not None else "[ ]"
            elif e.params or e.kind in ("function", "prototype"):
                info = "(" + ", ".join(e.params) + ")"
            else:
                info = e.storage
            if e.note and "redeclaration" in e.note:
                info = e.note
            tag = "redecl" if "redeclaration" in e.note else e.kind
            self.scope_table.add(
                str(e.index),
                (e.index, e.name, e.kind, e.type, e.level, e.scope,
                 "—" if e.address is None else e.address, e.size or "—", info),
                tag=tag,
            )
            self._scope_entries[str(e.index)] = (e.line, e.col, len(e.name))
        for op in scopes.ops:
            tag = "insert" if op.op == "insert" else ("hit" if op.found else ("miss" if "undeclared" in op.result else "check"))
            self.lookup_table.add(
                str(op.step),
                (op.step, op.op, op.name, f"{op.line}:{op.col}", " → ".join(op.searched), op.result),
                tag=tag,
            )
            self._scope_ops[str(op.step)] = (op.line, op.col, len(op.name))

    def _fill_patterns(self) -> None:
        self.pattern_table.clear()
        for i, row in enumerate(pattern_rows(self._tokens)):
            seen = ", ".join(row.seen[:6]) + (" …" if len(row.seen) > 6 else "")
            self.pattern_table.add(str(i), (row.token, row.pattern, seen or "—", row.count))

    def _fill_macros(self, lex: LexResult) -> None:
        self.macro_table.clear()
        self.expansion_table.clear()
        self._expansions = {}
        if not lex.macros:
            self.macro_note.configure(
                text="No #define in this program. Try:  #define PI 3.14  or  #define SQUARE(x) ((x) * (x))  "
                     "- the scanner replaces every use of the name by its body. "
                     "(#include is the other job of a preprocessor: file inclusion.)")
        else:
            self.macro_note.configure(
                text=f"{len(lex.macros)} macro(s) defined. Macros are expanded while scanning, so the parser "
                     "only ever sees the replacement tokens (Lecture 2, Cousins of the Compiler: preprocessor).")
        for i, m in enumerate(lex.macros):
            self.macro_table.add(str(i), (m.signature, m.body or "(empty)", m.line, m.uses))
        for i, ex in enumerate(lex.expansions):
            self.expansion_table.add(str(i), (f"{ex.line}:{ex.col}", ex.invocation, ex.result))
            self._expansions[str(i)] = (ex.line, ex.col, len(ex.invocation))

    def _fill_recovery(self, lex: LexResult) -> None:
        self.recovery_table.clear()
        self._recoveries = {}
        for i, r in enumerate(lex.recoveries):
            self.recovery_table.add(str(i), (f"{r.line}:{r.col}", r.problem, r.action))
            self._recoveries[str(i)] = (r.line, r.col, max(1, len(r.text)))
        self.recovery_note.configure(
            text="" if lex.recoveries else "No lexical errors, so the scanner had nothing to recover from. "
                                           "Try typing  int a = 5 @ 3;  to see panic mode.")

    def _fill_stream(self) -> None:
        chunks: list[tuple[str, Optional[str]]] = []
        for tok in self._tokens:
            chunks.append((tok.as_pair(), tok.category))
            newline = tok.type in (T.SEMICOLON, T.LBRACE, T.RBRACE, T.HEADER_NAME, T.EOF)
            chunks.append(("\n" if newline else "  ", None))
        set_text(self.stream_box, chunks)

    # ---------------------------------------------------------------- events
    def _token_picked(self, iid: str) -> None:
        tok = self._tokens[int(iid)]
        if tok.type == T.EOF:
            self.on_highlight([])
        else:
            self.on_highlight([(tok.line, tok.col, max(1, tok.length))])

    def _symbol_picked(self, iid: str) -> None:
        sym = next((s for s in self._symbols if s.index == int(iid)), None)
        if sym is not None:
            self.on_highlight([(line, col, len(sym.name)) for line, col in sym.occurrences])

    def _op_picked(self, iid: str) -> None:
        rng = self._sym_ops.get(iid)
        self.on_highlight([rng] if rng else [])

    def _scope_entry_picked(self, iid: str) -> None:
        rng = self._scope_entries.get(iid)
        self.on_highlight([rng] if rng else [])

    def _scope_op_picked(self, iid: str) -> None:
        rng = self._scope_ops.get(iid)
        self.on_highlight([rng] if rng else [])

    def _expansion_picked(self, iid: str) -> None:
        rng = self._expansions.get(iid)
        self.on_highlight([rng] if rng else [])

    def _recovery_picked(self, iid: str) -> None:
        rng = self._recoveries.get(iid)
        self.on_highlight([rng] if rng else [])

    def show_token(self, index: int) -> None:
        """Programmatic selection (used by tests)."""
        self.select_page("Tokens")
        self.token_table.select(str(index))
