"""One view per compiler phase. Each view only *displays* results; all the real
work happens in the `compiler` package."""
from __future__ import annotations

from tkinter import ttk
from typing import Callable, Optional

import customtkinter as ctk

from compiler.ast_nodes import count_nodes
from compiler.lexer import LexResult
from compiler.parser import GRAMMAR, TraceEvent
from compiler.pipeline import CompilationResult
from compiler.tokens import Token

from .theme import C, MONO, P, style_treeview
from .tree_canvas import TreeCanvas


def _set_text(box: ctk.CTkTextbox, chunks: list[tuple[str, Optional[str]]]) -> None:
    """Replace the content of a read-only textbox. chunks = [(text, tag), ...]"""
    box.configure(state="normal")
    box.delete("1.0", "end")
    for text, tag in chunks:
        if tag:
            box.insert("end", text, tag)
        else:
            box.insert("end", text)
    box.configure(state="disabled")


def _make_box(master, height: int = 0, font_size: int = 12) -> ctk.CTkTextbox:
    kwargs = {"height": height} if height else {}
    box = ctk.CTkTextbox(
        master, wrap="word", font=(MONO, font_size), fg_color=C("panel"),
        text_color=C("text"), corner_radius=8, border_width=0, **kwargs,
    )
    box.configure(state="disabled")
    return box


# =============================================================== lexical view
class LexicalView(ctk.CTkFrame):
    COLUMNS = (
        ("no", "#", 56, "center"),
        ("pos", "Line:Col", 90, "center"),
        ("type", "Token type", 170, "w"),
        ("lexeme", "Lexeme", 160, "w"),
        ("value", "Value", 140, "w"),
    )
    ROW_TAGS = {
        "literal": "c_number", "operator": "c_operator", "punctuation": "c_paren",
        "special": "muted", "error": "err",
    }

    def __init__(self, master, on_select: Callable[[Optional[Token]], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_select = on_select
        self._tokens: list[Token] = []
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # --- stat cards
        stats = ctk.CTkFrame(self, fg_color="transparent")
        stats.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.stat_values: dict[str, ctk.CTkLabel] = {}
        for i, (key, title) in enumerate(
            (("tokens", "Tokens"), ("errors", "Errors"),
             ("comments", "Comments skipped"), ("lines", "Lines"))
        ):
            card = ctk.CTkFrame(stats, fg_color=C("panel2"), corner_radius=8)
            card.grid(row=0, column=i, sticky="ew", padx=(0, 8 if i < 3 else 0))
            stats.grid_columnconfigure(i, weight=1, uniform="stat")
            value = ctk.CTkLabel(card, text="–", font=ctk.CTkFont(size=22, weight="bold"))
            value.pack(anchor="w", padx=12, pady=(8, 0))
            ctk.CTkLabel(
                card, text=title, text_color=C("muted"), font=ctk.CTkFont(size=12)
            ).pack(anchor="w", padx=12, pady=(0, 8))
            self.stat_values[key] = value

        # --- token table
        table = ctk.CTkFrame(self, fg_color=C("panel"), corner_radius=8)
        table.grid(row=1, column=0, sticky="nsew")
        table.grid_rowconfigure(0, weight=1)
        table.grid_columnconfigure(0, weight=1)
        style_treeview(self)
        self.tree = ttk.Treeview(
            table, columns=[c[0] for c in self.COLUMNS], show="headings",
            style="CV.Treeview", selectmode="browse",
        )
        for col_id, title, width, anchor in self.COLUMNS:
            self.tree.heading(col_id, text=title, anchor=anchor)
            self.tree.column(col_id, width=width, anchor=anchor, stretch=(col_id == "value"))
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(6, 0), pady=6)
        sb = ctk.CTkScrollbar(table, command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns", pady=6)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<<TreeviewSelect>>", self._on_row_select)
        self._apply_row_colors()

        # --- token stream + diagnostics
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        bottom.grid_columnconfigure((0, 1), weight=1, uniform="bottom")
        self.stream_box = self._titled_box(bottom, "Token stream", 0)
        self.diag_box = self._titled_box(bottom, "Diagnostics", 1)
        self._apply_tag_colors()
        self.show_empty()

    def _titled_box(self, master, title: str, column: int) -> ctk.CTkTextbox:
        holder = ctk.CTkFrame(master, fg_color="transparent")
        holder.grid(row=0, column=column, sticky="nsew", padx=(0, 8 if column == 0 else 0))
        ctk.CTkLabel(
            holder, text=title.upper(), text_color=C("muted"),
            font=ctk.CTkFont(size=11, weight="bold"),
        ).pack(anchor="w", pady=(0, 3))
        box = _make_box(holder, height=84)
        box.pack(fill="x")
        return box

    # ------------------------------------------------------------- theming
    def _apply_row_colors(self) -> None:
        for tag, key in self.ROW_TAGS.items():
            self.tree.tag_configure(tag, foreground=P(key))

    def _apply_tag_colors(self) -> None:
        self.diag_box.tag_config("err", foreground=P("err"))
        self.diag_box.tag_config("ok", foreground=P("ok"))
        self.stream_box.tag_config("literal", foreground=P("c_number"))
        self.stream_box.tag_config("operator", foreground=P("c_operator"))
        self.stream_box.tag_config("punctuation", foreground=P("c_paren"))
        self.stream_box.tag_config("special", foreground=P("muted"))
        self.stream_box.tag_config("error", foreground=P("err"))

    def refresh_theme(self) -> None:
        style_treeview(self)
        self._apply_row_colors()
        self._apply_tag_colors()

    # ---------------------------------------------------------------- data
    def show_empty(self) -> None:
        self._tokens = []
        self.tree.delete(*self.tree.get_children())
        for label in self.stat_values.values():
            label.configure(text="–")
        _set_text(self.stream_box, [("Press Compile to scan the source code.", None)])
        _set_text(self.diag_box, [])

    def show(self, lex: LexResult) -> None:
        self._tokens = list(lex.tokens)
        self.tree.delete(*self.tree.get_children())
        for i, tok in enumerate(self._tokens):
            lexeme = "<EOF>" if tok.lexeme == "" else tok.lexeme
            value = "—" if tok.value is None else repr(tok.value)
            self.tree.insert(
                "", "end", iid=str(i), tags=(tok.category,),
                values=(i + 1, tok.position, tok.type.value, lexeme, value),
            )

        self.stat_values["tokens"].configure(text=str(len(self._tokens)))
        self.stat_values["errors"].configure(
            text=str(len(lex.errors)), text_color=C("err") if lex.errors else C("text"),
        )
        self.stat_values["comments"].configure(text=str(lex.comments_skipped))
        self.stat_values["lines"].configure(text=str(lex.line_count))

        chunks: list[tuple[str, Optional[str]]] = []
        for tok in self._tokens:
            chunks.append((tok.as_pair() + "  ", tok.category))
        _set_text(self.stream_box, chunks)

        if lex.errors:
            _set_text(
                self.diag_box,
                [(f"{e.line}:{e.col}  {e.message}\n", "err") for e in lex.errors],
            )
        else:
            _set_text(self.diag_box, [("No lexical errors.", "ok")])

    def _on_row_select(self, _event) -> None:
        sel = self.tree.selection()
        if sel:
            self.on_select(self._tokens[int(sel[0])])


# ============================================================== syntax view
class SyntaxView(ctk.CTkFrame):
    PAGES = ("Parse Tree", "AST", "Parser Trace", "Grammar")
    TRACE_TAGS = {
        "enter": "accent", "rule": "c_operator", "match": "ok",
        "exit": "muted", "error": "err",
    }
    GRAMMAR_NOTES = (
        "\n\nHow to read it\n"
        "  - One parser function per non-terminal (recursive descent).\n"
        "  - Left recursion is removed: ( ... )* loops replace expr → expr + term.\n"
        "  - Precedence: factor binds tighter than term, term tighter than expr,\n"
        "    so  2 + 3 * 4  groups as  2 + (3 * 4).\n"
        "  - Associativity: the loops build trees to the left, so\n"
        "    10 - 4 - 3  means  (10 - 4) - 3.\n"
        "  - The parse tree keeps every grammar symbol and token; the AST drops\n"
        "    the grammar scaffolding and the parentheses and keeps only meaning."
    )

    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self._banner_kind = "warn"

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        head.grid_columnconfigure(0, weight=1)
        self.tabs = ctk.CTkSegmentedButton(head, values=list(self.PAGES), command=self._switch)
        self.tabs.grid(row=0, column=0, sticky="w")
        zoom = ctk.CTkFrame(head, fg_color="transparent")
        zoom.grid(row=0, column=1, sticky="e")
        ctk.CTkButton(zoom, text="−", width=32, command=lambda: self._zoom(0.85)).pack(side="left", padx=2)
        self.zoom_label = ctk.CTkLabel(zoom, text="100%", width=52)
        self.zoom_label.pack(side="left")
        ctk.CTkButton(zoom, text="+", width=32, command=lambda: self._zoom(1.15)).pack(side="left", padx=2)
        ctk.CTkButton(zoom, text="Fit", width=44, command=lambda: self._zoom("fit")).pack(side="left", padx=(6, 0))
        ctk.CTkButton(zoom, text="100%", width=52, command=lambda: self._zoom(None)).pack(side="left", padx=(4, 0))

        self.banner = ctk.CTkFrame(self, corner_radius=8)
        self.banner.grid(row=1, column=0, sticky="ew", pady=8)
        self.banner_label = ctk.CTkLabel(self.banner, text="", anchor="w", justify="left")
        self.banner_label.pack(fill="x", padx=12, pady=8)

        host = ctk.CTkFrame(self, fg_color="transparent")
        host.grid(row=2, column=0, sticky="nsew")
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self.tree_canvas = TreeCanvas(host)
        self.ast_canvas = TreeCanvas(host)
        self.trace_box = _make_box(host, font_size=12)
        self.grammar_box = _make_box(host, font_size=13)
        self.pages = {
            "Parse Tree": self.tree_canvas, "AST": self.ast_canvas,
            "Parser Trace": self.trace_box, "Grammar": self.grammar_box,
        }
        for widget in self.pages.values():
            widget.grid(row=0, column=0, sticky="nsew")
        for canvas in (self.tree_canvas, self.ast_canvas):
            canvas.on_zoom = lambda z, c=canvas: self._on_canvas_zoom(c, z)

        _set_text(self.grammar_box, [(GRAMMAR + self.GRAMMAR_NOTES, None)])
        self._apply_tag_colors()
        self.tabs.set("Parse Tree")
        self._switch("Parse Tree")
        self.show_empty()

    # ------------------------------------------------------------- helpers
    def _active_canvas(self, name: Optional[str] = None) -> Optional[TreeCanvas]:
        page = self.pages[name or self.tabs.get()]
        return page if isinstance(page, TreeCanvas) else None

    def _switch(self, name: str) -> None:
        self.pages[name].tkraise()
        canvas = self._active_canvas(name)
        if canvas is not None:
            self._on_canvas_zoom(canvas, canvas.zoom)

    def _zoom(self, action) -> None:
        """action: a multiplier, None for 100%, or "fit". Applies to the visible tree."""
        canvas = self._active_canvas()
        if canvas is None:
            return
        if action == "fit":
            canvas.fit()
        elif action is None:
            canvas.set_zoom(1.0)
        else:
            canvas.set_zoom(canvas.zoom * action)

    def _on_canvas_zoom(self, canvas: TreeCanvas, zoom: float) -> None:
        if canvas is self._active_canvas():
            self.zoom_label.configure(text=f"{round(zoom * 100)}%")

    def _set_banner(self, kind: str, text: str) -> None:
        self._banner_kind = kind
        colors = {"ok": ("okbg", "ok"), "err": ("errbg", "err"), "warn": ("warnbg", "warn")}
        bg, fg = colors[kind]
        self.banner.configure(fg_color=C(bg))
        self.banner_label.configure(text=text, text_color=C(fg))

    def _apply_tag_colors(self) -> None:
        for tag, key in self.TRACE_TAGS.items():
            self.trace_box.tag_config(tag, foreground=P(key))

    def refresh_theme(self) -> None:
        self._apply_tag_colors()
        self.tree_canvas.refresh_theme()
        self.ast_canvas.refresh_theme()
        self._set_banner(self._banner_kind, self.banner_label.cget("text"))

    def _fill_trace(self, trace: list[TraceEvent]) -> None:
        if not trace:
            _set_text(self.trace_box, [("No trace: the parser did not run.", None)])
            return
        chunks = [
            (f"{ev.kind:<6}{'  ' * ev.depth}{ev.text}\n", ev.kind) for ev in trace
        ]
        _set_text(self.trace_box, chunks)

    # ---------------------------------------------------------------- data
    def show_empty(self) -> None:
        self._set_banner("warn", "Press Compile to run the parser.")
        self.tree_canvas.show_message("The parse tree will appear here.")
        self.ast_canvas.show_message("The AST will appear here.")
        _set_text(self.trace_box, [("The parser trace will appear here.", None)])

    def show(self, result: CompilationResult) -> None:
        parse = result.parse
        if parse is None:
            self._set_banner(
                "warn",
                "Syntax analysis was skipped because lexical analysis found errors. Fix them first.",
            )
            for canvas in (self.tree_canvas, self.ast_canvas):
                canvas.show_message("Syntax analysis skipped")
            self._fill_trace([])
            return

        self._fill_trace(parse.trace)
        if parse.errors:
            err = parse.errors[0]
            self._set_banner("err", f"Syntax error at {err.line}:{err.col}  —  {err.message}")
            msg = "No tree: the parser stopped at the first syntax error.\nOpen 'Parser Trace' to see where."
            self.tree_canvas.show_message(msg)
            self.ast_canvas.show_message(msg)
            return

        assert parse.parse_tree is not None and parse.ast is not None
        self._set_banner(
            "ok",
            f"Parsed successfully  —  parse tree: {count_nodes(parse.parse_tree)} nodes,"
            f"  AST: {count_nodes(parse.ast)} nodes",
        )
        self.tree_canvas.set_tree(parse.parse_tree)
        self.ast_canvas.set_tree(parse.ast)
