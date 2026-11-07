"""Main window of the Compiler Visualizer."""
from __future__ import annotations

from pathlib import Path
from tkinter import filedialog
from typing import Optional

import customtkinter as ctk

from compiler import PHASES, CompilationResult, compile_source
from compiler.tokens import Token, TokenType

from .samples import SAMPLES
from .theme import C, MONO, P
from .views import LexicalView, SyntaxView

APP_NAME = "Compiler Visualizer"
APP_VERSION = "0.1.0"

_DOT_COLORS = {
    "ok": "ok", "error": "err", "skipped": "warn", "pending": "muted", "locked": "muted",
}
_EDITOR_TAGS = ("tok_literal", "tok_operator", "tok_punctuation", "tok_error", "diag", "hl")


class App(ctk.CTk):
    def __init__(self) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        super().__init__()
        self.title(f"{APP_NAME}  -  every phase of compilation, step by step")
        self.geometry("1320x840")
        self.minsize(1080, 700)
        self.configure(fg_color=C("bg"))
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.result: Optional[CompilationResult] = None
        self.current_phase = "lexical"
        self.phase_rows: dict[str, tuple[ctk.CTkLabel, ctk.CTkButton]] = {}

        self._build_sidebar()
        self._build_main()
        self._configure_editor_tags()

        first = next(iter(SAMPLES))
        self.sample_menu.set(first)
        self._set_source(SAMPLES[first])
        self.show_phase("lexical")
        self._status("Ready. Write some code and press Compile (Ctrl+Enter).")

        self.bind("<F5>", lambda _e: self.run_compile())

    # ============================================================== layout
    def _build_sidebar(self) -> None:
        sb = ctk.CTkFrame(self, width=250, corner_radius=0, fg_color=C("panel"))
        sb.grid(row=0, column=0, sticky="nsw")
        sb.pack_propagate(False)

        ctk.CTkLabel(
            sb, text="Compiler\nVisualizer", justify="left",
            font=ctk.CTkFont(size=26, weight="bold"),
        ).pack(anchor="w", padx=20, pady=(26, 2))
        ctk.CTkLabel(
            sb, text="See every phase of compilation", text_color=C("muted"),
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w", padx=20, pady=(0, 22))
        ctk.CTkLabel(
            sb, text="PIPELINE", text_color=C("muted"),
            font=ctk.CTkFont(size=11, weight="bold"),
        ).pack(anchor="w", padx=20, pady=(0, 6))

        for index, phase in enumerate(PHASES, start=1):
            row = ctk.CTkFrame(sb, fg_color="transparent")
            row.pack(fill="x", padx=10, pady=2)
            dot = ctk.CTkLabel(row, text="●", width=18, text_color=C("muted"))
            dot.pack(side="left", padx=(6, 0))
            suffix = "" if phase.implemented else "   (soon)"
            btn = ctk.CTkButton(
                row, text=f"{index}  {phase.title}{suffix}", anchor="w", height=36,
                fg_color="transparent", hover_color=C("panel2"),
                text_color=C("text"), text_color_disabled=C("muted"),
                state="normal" if phase.implemented else "disabled",
                command=lambda key=phase.key: self.show_phase(key),
            )
            btn.pack(side="left", fill="x", expand=True)
            self.phase_rows[phase.key] = (dot, btn)

        bottom = ctk.CTkFrame(sb, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=20, pady=18)
        self.theme_switch = ctk.CTkSwitch(
            bottom, text="Dark mode", command=self.toggle_theme, onvalue=1, offvalue=0,
        )
        self.theme_switch.select()
        self.theme_switch.pack(anchor="w", pady=(0, 10))
        ctk.CTkLabel(
            bottom, text=f"v{APP_VERSION}", text_color=C("muted"), font=ctk.CTkFont(size=11)
        ).pack(anchor="w")

    def _build_main(self) -> None:
        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew", padx=16, pady=14)
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(2, weight=1)

        # --- toolbar
        bar = ctk.CTkFrame(main, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew")
        ctk.CTkButton(
            bar, text="▶  Compile", width=130, height=36,
            font=ctk.CTkFont(size=14, weight="bold"), command=self.run_compile,
        ).pack(side="left")
        self.sample_menu = ctk.CTkOptionMenu(
            bar, values=list(SAMPLES), width=290, height=36, command=self.load_sample,
        )
        self.sample_menu.pack(side="left", padx=10)
        ctk.CTkButton(
            bar, text="Open file…", width=100, height=36, fg_color=C("panel2"),
            text_color=C("text"), hover_color=C("border"), command=self.open_file,
        ).pack(side="left")
        ctk.CTkButton(
            bar, text="Clear", width=70, height=36, fg_color=C("panel2"),
            text_color=C("text"), hover_color=C("border"), command=self.clear,
        ).pack(side="left", padx=10)
        ctk.CTkLabel(
            bar, text="Ctrl+Enter or F5 to compile", text_color=C("muted"),
            font=ctk.CTkFont(size=12),
        ).pack(side="right")

        # --- editor
        card = ctk.CTkFrame(main, fg_color="transparent")
        card.grid(row=1, column=0, sticky="ew", pady=(12, 12))
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            card, text="SOURCE CODE", text_color=C("muted"),
            font=ctk.CTkFont(size=11, weight="bold"),
        ).grid(row=0, column=0, sticky="w", pady=(0, 3))
        self.editor = ctk.CTkTextbox(
            card, height=110, wrap="none", font=(MONO, 15), fg_color=C("panel"),
            text_color=C("text"), border_width=1, border_color=C("border"),
            corner_radius=8, undo=True,
        )
        self.editor.grid(row=1, column=0, sticky="ew")
        self.editor.bind("<Control-Return>", self._on_run_key)
        self.editor.bind("<KeyRelease>", self._update_cursor)
        self.editor.bind("<ButtonRelease-1>", self._update_cursor)

        # --- phase views (stacked; the sidebar decides which one is on top)
        host = ctk.CTkFrame(main, fg_color="transparent")
        host.grid(row=2, column=0, sticky="nsew")
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self.lex_view = LexicalView(host, on_select=self._on_token_selected)
        self.syntax_view = SyntaxView(host)
        self.views = {"lexical": self.lex_view, "syntax": self.syntax_view}
        for view in self.views.values():
            view.grid(row=0, column=0, sticky="nsew")

        # --- status bar
        self.status = ctk.CTkLabel(main, text="", anchor="w", text_color=C("muted"))
        self.status.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.cursor_label = ctk.CTkLabel(main, text="Ln 1, Col 1", text_color=C("muted"))
        self.cursor_label.grid(row=3, column=0, sticky="e", pady=(8, 0))

    # ============================================================ editor
    def _configure_editor_tags(self) -> None:
        # Later-created tags win, so "hl" (selected token) is created last.
        self.editor.tag_config("tok_literal", foreground=P("c_number"))
        self.editor.tag_config("tok_operator", foreground=P("c_operator"))
        self.editor.tag_config("tok_punctuation", foreground=P("c_paren"))
        self.editor.tag_config("tok_error", foreground=P("err"))
        self.editor.tag_config("diag", background=P("errbg"))
        self.editor.tag_config("hl", background=P("hl"))

    def _set_source(self, text: str) -> None:
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", text)
        self._update_cursor()

    def _highlight_editor(self, result: CompilationResult) -> None:
        for tag in _EDITOR_TAGS:
            self.editor.tag_remove(tag, "1.0", "end")
        for tok in result.lex.tokens:
            if tok.type == TokenType.EOF:
                continue
            start = f"{tok.line}.{tok.col - 1}"
            end = f"{tok.line}.{tok.col - 1 + len(tok.lexeme)}"
            self.editor.tag_add(f"tok_{tok.category}", start, end)
        for err in result.errors:
            start = f"{err.line}.{err.col - 1}"
            end = f"{err.line}.{err.col - 1 + err.length}"
            self.editor.tag_add("diag", start, end)

    def _on_token_selected(self, token: Optional[Token]) -> None:
        self.editor.tag_remove("hl", "1.0", "end")
        if token is None or token.type == TokenType.EOF:
            return
        start = f"{token.line}.{token.col - 1}"
        end = f"{token.line}.{token.col - 1 + len(token.lexeme)}"
        self.editor.tag_add("hl", start, end)
        self.editor.see(start)

    def _update_cursor(self, _event=None) -> None:
        line, col = self.editor.index("insert").split(".")
        self.cursor_label.configure(text=f"Ln {line}, Col {int(col) + 1}")

    def _on_run_key(self, _event) -> str:
        self.run_compile()
        return "break"

    # ========================================================== commands
    def run_compile(self) -> None:
        source = self.editor.get("1.0", "end-1c")
        if not source.strip():
            self._status("Nothing to compile - the editor is empty.", "warn")
            return

        result = compile_source(source)
        self.result = result
        self.lex_view.show(result.lex)
        self.syntax_view.show(result)
        self._highlight_editor(result)
        self._update_phase_dots(result.status)
        self.show_phase("lexical" if result.status["lexical"] == "error" else "syntax")

        if result.ok:
            self._status(
                f"Compiled successfully: {len(result.lex.tokens) - 1} tokens, "
                "parse tree and AST built.", "ok",
            )
        else:
            n = len(result.errors)
            self._status(f"{n} error{'s' if n != 1 else ''} found. {result.errors[0]}", "err")

    def show_phase(self, key: str) -> None:
        if key not in self.views:
            return
        self.current_phase = key
        self.views[key].tkraise()
        for phase_key, (_dot, btn) in self.phase_rows.items():
            btn.configure(fg_color=C("nt_fill") if phase_key == key else "transparent")

    def load_sample(self, name: str) -> None:
        self._set_source(SAMPLES[name])
        self._status(f"Loaded sample: {name}")

    def open_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Open source file",
            filetypes=[("Source files", "*.txt *.c *.cpp *.cc *.cxx *.h *.hpp"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            self._status(f"Could not open file: {exc}", "err")
            return
        self._set_source(text)
        self._status(f"Loaded {Path(path).name}")

    def clear(self) -> None:
        self.editor.delete("1.0", "end")
        self.result = None
        self.lex_view.show_empty()
        self.syntax_view.show_empty()
        self._update_phase_dots({})
        self._update_cursor()
        self._status("Cleared.")

    def toggle_theme(self) -> None:
        ctk.set_appearance_mode("dark" if self.theme_switch.get() else "light")
        self.after(60, self._restyle)

    def _restyle(self) -> None:
        self.configure(fg_color=C("bg"))
        self._configure_editor_tags()
        if self.result is not None:
            self._highlight_editor(self.result)
        self.lex_view.refresh_theme()
        self.syntax_view.refresh_theme()

    # ============================================================ status
    def _update_phase_dots(self, status: dict[str, str]) -> None:
        for key, (dot, _btn) in self.phase_rows.items():
            dot.configure(text_color=C(_DOT_COLORS.get(status.get(key, "pending"), "muted")))

    def _status(self, text: str, kind: str = "info") -> None:
        color = {"ok": "ok", "err": "err", "warn": "warn"}.get(kind, "muted")
        self.status.configure(text=text, text_color=C(color))


def run() -> None:
    App().mainloop()
