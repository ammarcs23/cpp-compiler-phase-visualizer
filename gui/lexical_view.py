"""Phase 1 view: tokens, symbol table, token stream."""
from __future__ import annotations

from typing import Callable, Optional, Sequence

import customtkinter as ctk

from compiler.errors import CompileError
from compiler.lexer import LexResult
from compiler.tokens import Token, TokenType as T

from .theme import CATEGORY_COLOR, C, P
from .widgets import Banner, DataTable, MessageBox, make_box, set_text

Range = tuple[int, int, int]  # (line, col, length)


def _attribute(tok: Token) -> str:
    if tok.type == T.IDENTIFIER:
        return f"→ symbol table #{tok.symbol}"
    if tok.type == T.HEADER_NAME:
        return f"header: {tok.value}"
    if tok.value is not None:
        return repr(tok.value)
    return "—"


class LexicalView(ctk.CTkFrame):
    PAGES = ("Tokens", "Symbol Table", "Token Stream")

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
        self.pages = {
            "Tokens": self._build_tokens_page(host),
            "Symbol Table": self._build_symbols_page(host),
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
    def _build_tokens_page(self, host) -> ctk.CTkFrame:
        page = ctk.CTkFrame(host, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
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
        page = ctk.CTkFrame(host, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(
            page, anchor="w", justify="left", text_color=C("muted"), font=ctk.CTkFont(size=12),
            text="Every identifier is stored once. Select a row to highlight all its uses in the code.",
        ).grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.symbol_table = DataTable(
            page,
            columns=(("no", "#", 44, "center"), ("name", "Name", 130, "w"),
                     ("cat", "Category", 160, "w"), ("first", "First seen", 96, "center"),
                     ("uses", "Uses", 56, "center"), ("lines", "Lines", 110, "w")),
            stretch="lines", on_select=self._symbol_picked,
        )
        self.symbol_table.grid(row=1, column=0, sticky="nsew")
        self.symbol_note = ctk.CTkLabel(
            page, anchor="w", justify="left", text_color=C("muted"), font=ctk.CTkFont(size=12),
            wraplength=560,
        )
        self.symbol_note.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        return page

    def _build_stream_page(self, host) -> ctk.CTkFrame:
        self.stream_box = make_box(host, font_size=13)
        return self.stream_box

    # ---------------------------------------------------------------- theming
    def refresh_theme(self) -> None:
        self.banner.refresh_theme()
        self.messages.refresh_theme()
        self.token_table.set_row_colors({cat: key for cat, key in CATEGORY_COLOR.items()})
        self.symbol_table.set_row_colors({"identifier": "text", "library": "muted"})
        for cat, key in CATEGORY_COLOR.items():
            self.stream_box.tag_config(cat, foreground=P(key))

    def _switch(self, name: str) -> None:
        self.pages[name].tkraise()

    # ------------------------------------------------------------------- data
    def show_empty(self) -> None:
        self._tokens, self._symbols = [], []
        self.token_table.clear()
        self.symbol_table.clear()
        for label in self.stat_values.values():
            label.configure(text="–", text_color=C("text"))
        self.banner.set("info", "Press Compile to scan the source code.")
        self.symbol_note.configure(text="")
        set_text(self.stream_box, [])
        self.messages.show([])

    def show(self, lex: LexResult) -> None:
        self._tokens = list(lex.tokens)
        self._symbols = list(lex.symbols)
        self._fill_tokens()
        self._fill_symbols(lex)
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
            text=f"Reserved words are not stored here. Used in this program: {keywords}.\n"
                 "Type and scope of each name are filled in later, during Semantic Analysis."
        )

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
            self.on_highlight([(tok.line, tok.col, len(tok.lexeme))])

    def _symbol_picked(self, iid: str) -> None:
        sym = next((s for s in self._symbols if s.index == int(iid)), None)
        if sym is not None:
            self.on_highlight([(line, col, len(sym.name)) for line, col in sym.occurrences])

    def show_token(self, index: int) -> None:
        """Programmatic selection (used by tests)."""
        self.tabs.set("Tokens")
        self._switch("Tokens")
        self.token_table.select(str(index))
