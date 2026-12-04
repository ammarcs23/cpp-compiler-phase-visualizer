"""Main window of the Compiler Visualizer.

Layout:  [ pipeline sidebar ] [ C++ editor | phase views ]

Press Compile -> the compiler runs every implemented phase -> a small dialog
asks which phase you want to look at (lexical analysis or syntax analysis).
"""
from __future__ import annotations

from typing import Optional, Sequence

import customtkinter as ctk

from compiler import PHASES, CompilationResult, compile_source
from compiler.errors import CompileError
from compiler.lexer import Lexer

from .chooser import ResultChooser
from .editor import CodeEditor
from compiler.grammar_lab import PRESETS
from .lab_view import GrammarLabView
from .mylang_view import AJLangView
from .lexical_view import LexicalView
from .icg_view import IcgView
from .codegen_view import CodegenView
from .optimize_view import OptimizeView
from .semantic_view import SemanticView
from .syntax_view import SyntaxView
from .theme import C
from .tree_canvas import TreeCanvas  # noqa: F401  (kept so a missing module fails at start-up)

APP_NAME = "Compiler Visualizer"
APP_VERSION = "0.8.0"

STARTER_CODE = """\
#include <iostream>
using namespace std;

int main()
{
    int a = 10;
    int b = 20;
    int sum = a + b * 2;
    cout << "Sum = " << sum << endl;
    return 0;
}
"""

_DOT_COLORS = {
    "ok": "ok", "warning": "warn", "error": "err", "skipped": "warn",
    "pending": "muted", "locked": "muted",
}
LIVE_COLOR_DELAY_MS = 300


class App(ctk.CTk):
    def __init__(self) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        super().__init__()
        self.title(f"{APP_NAME}  -  every phase of compilation, step by step")
        self.geometry("1440x880")
        self.minsize(1180, 700)
        self.configure(fg_color=C("bg"))
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.result: Optional[CompilationResult] = None
        self.current_phase = "lexical"
        self.phase_rows: dict[str, tuple[ctk.CTkLabel, ctk.CTkButton]] = {}
        self.tool_buttons: dict[str, ctk.CTkButton] = {}
        self._chooser: Optional[ResultChooser] = None
        self._recolor_job: Optional[str] = None
        self._stale = False

        self._build_sidebar()
        self._build_main()

        self.editor.set_text(STARTER_CODE)
        self._recolor_now()
        self.show_phase("lexical")
        self._status("Ready. Write your C++ code on the left and press Compile (Ctrl+Enter).")
        self.bind("<F5>", lambda _e: self.run_compile())

    # ============================================================== layout
    def _build_sidebar(self) -> None:
        sb = ctk.CTkFrame(self, width=240, corner_radius=0, fg_color=C("panel"))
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

        ctk.CTkLabel(
            sb, text="TOOLS", text_color=C("muted"), font=ctk.CTkFont(size=11, weight="bold"),
        ).pack(anchor="w", padx=20, pady=(18, 6))
        lab_row = ctk.CTkFrame(sb, fg_color="transparent")
        lab_row.pack(fill="x", padx=10, pady=2)
        ctk.CTkLabel(lab_row, text="●", width=18, text_color=C("accent")).pack(side="left", padx=(6, 0))
        lab_btn = ctk.CTkButton(
            lab_row, text="Grammar Lab", anchor="w", height=36, fg_color="transparent",
            hover_color=C("panel2"), text_color=C("text"), command=lambda: self.show_phase("lab"),
        )
        lab_btn.pack(side="left", fill="x", expand=True)
        self.tool_buttons["lab"] = lab_btn
        ctk.CTkLabel(
            sb, text="FIRST/FOLLOW, LL(1), shift-reduce,\nambiguity for any grammar", justify="left",
            text_color=C("muted"), font=ctk.CTkFont(size=11),
        ).pack(anchor="w", padx=20, pady=(0, 0))
        aj_row = ctk.CTkFrame(sb, fg_color="transparent")
        aj_row.pack(fill="x", padx=10, pady=(10, 2))
        ctk.CTkLabel(aj_row, text="●", width=18, text_color=C("accent")).pack(side="left", padx=(6, 0))
        aj_btn = ctk.CTkButton(
            aj_row, text="AJLang (our language)", anchor="w", height=36, fg_color="transparent",
            hover_color=C("panel2"), text_color=C("text"), command=lambda: self.show_phase("aj"),
        )
        aj_btn.pack(side="left", fill="x", expand=True)
        self.tool_buttons["aj"] = aj_btn
        ctk.CTkLabel(
            sb, text="6 rules, own grammar, translator", justify="left",
            text_color=C("muted"), font=ctk.CTkFont(size=11),
        ).pack(anchor="w", padx=20, pady=(0, 0))

        bottom = ctk.CTkFrame(sb, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=20, pady=18)
        self.theme_switch = ctk.CTkSwitch(
            bottom, text="Dark mode", command=self.toggle_theme, onvalue=1, offvalue=0,
        )
        self.theme_switch.select()
        self.theme_switch.pack(anchor="w", pady=(0, 10))
        ctk.CTkLabel(
            bottom, text="Developed by", text_color=C("muted"), font=ctk.CTkFont(size=10)
        ).pack(anchor="w")
        ctk.CTkLabel(
            bottom, text="Ammar Jahangir", font=ctk.CTkFont(size=13, weight="bold")
        ).pack(anchor="w", pady=(0, 6))
        ctk.CTkLabel(
            bottom, text="Supervised by", text_color=C("muted"), font=ctk.CTkFont(size=10)
        ).pack(anchor="w")
        ctk.CTkLabel(
            bottom, text="Dr. Shafina Bibi", font=ctk.CTkFont(size=13, weight="bold")
        ).pack(anchor="w")
        ctk.CTkLabel(
            bottom, text="University of Kotli, AJ&K", text_color=C("muted"), font=ctk.CTkFont(size=11)
        ).pack(anchor="w", pady=(0, 8))
        ctk.CTkLabel(
            bottom, text=f"v{APP_VERSION}", text_color=C("muted"), font=ctk.CTkFont(size=11)
        ).pack(anchor="w")

    def _try_example(self, code: str) -> None:
        """Put an example program in the editor and compile it (used by the Semantic Errors tab)."""
        self.editor.set_text(code)
        self.run_compile()

    def _compile_translated(self, cpp: str) -> None:
        """AJLang page: the translated C++ goes into the editor and through the six phases."""
        self.editor.set_text(cpp)
        self.run_compile()

    def _aj_grammar(self) -> None:
        """AJLang page: show the AJLang grammar in the Grammar Lab."""
        name = next(n for n in PRESETS if n.startswith("Own language"))
        self.lab_view._load_preset(name)
        self.show_phase("lab")

    def _build_main(self) -> None:
        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew", padx=16, pady=14)
        main.grid_columnconfigure(0, weight=2, uniform="cols", minsize=380)
        main.grid_columnconfigure(1, weight=3, uniform="cols", minsize=620)
        main.grid_rowconfigure(1, weight=1)

        # --- toolbar: just the Compile button
        bar = self.bar = ctk.CTkFrame(main, fg_color="transparent")
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        ctk.CTkButton(
            bar, text="▶  Compile", width=140, height=38,
            font=ctk.CTkFont(size=14, weight="bold"), command=self.run_compile,
        ).pack(side="left")
        ctk.CTkLabel(
            bar, text="Ctrl+Enter or F5", text_color=C("muted"), font=ctk.CTkFont(size=12),
        ).pack(side="left", padx=12)

        # --- left: editor
        left = self.left = ctk.CTkFrame(main, fg_color="transparent")
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 12))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(
            left, text="SOURCE CODE  (C++)", text_color=C("muted"),
            font=ctk.CTkFont(size=11, weight="bold"),
        ).grid(row=0, column=0, sticky="w", pady=(0, 3))
        self.editor = CodeEditor(
            left, on_compile=self.run_compile, on_change=self._on_source_changed,
            on_cursor=self._on_cursor,
        )
        self.editor.grid(row=1, column=0, sticky="nsew")

        # --- right: phase views (stacked; the sidebar / chooser decide which is on top)
        host = self.host = ctk.CTkFrame(main, fg_color="transparent")
        host.grid(row=1, column=1, sticky="nsew")
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self.lex_view = LexicalView(host, on_highlight=self._highlight, on_goto=self._goto)
        self.syntax_view = SyntaxView(host, on_highlight=self._highlight, on_goto=self._goto)
        self.sem_view = SemanticView(host, on_highlight=self._highlight, on_goto=self._goto, on_try=self._try_example)
        self.icg_view = IcgView(host, on_highlight=self._highlight)
        self.opt_view = OptimizeView(host, on_highlight=self._highlight, on_try=self._try_example)
        self.cg_view = CodegenView(host, on_highlight=self._highlight)
        self.lab_view = GrammarLabView(host)
        self.aj_view = AJLangView(host, on_compile=self._compile_translated, on_grammar=self._aj_grammar)
        self.views = {"lexical": self.lex_view, "syntax": self.syntax_view, "semantic": self.sem_view,
                      "icg": self.icg_view, "optimize": self.opt_view,
                      "codegen": self.cg_view, "lab": self.lab_view, "aj": self.aj_view}
        for view in self.views.values():
            view.grid(row=0, column=0, sticky="nsew")

        # --- status bar
        self.status = ctk.CTkLabel(main, text="", anchor="w", text_color=C("muted"))
        self.status.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.cursor_label = ctk.CTkLabel(main, text="Ln 1, Col 1", text_color=C("muted"))
        self.cursor_label.grid(row=2, column=1, sticky="e", pady=(8, 0))

    # ============================================================ editor events
    def _on_cursor(self, line: int, col: int) -> None:
        self.cursor_label.configure(text=f"Ln {line}, Col {col}")

    def _on_source_changed(self) -> None:
        """The user typed: drop stale markers, keep the colours up to date."""
        self.editor.clear_highlight()
        self.editor.mark_diagnostics([])
        if self.result is not None and not self._stale:
            self._stale = True
            self._status("Code changed - press Compile to refresh the phase views.", "warn")
        if self._recolor_job is not None:
            self.after_cancel(self._recolor_job)
        self._recolor_job = self.after(LIVE_COLOR_DELAY_MS, self._recolor_now)

    def _recolor_now(self) -> None:
        self._recolor_job = None
        self.editor.mark_tokens(Lexer(self.editor.get_text()).tokenize().tokens)

    def _highlight(self, ranges: Sequence[tuple[int, int, int]]) -> None:
        if ranges:
            self.editor.highlight(ranges)
        else:
            self.editor.clear_highlight()

    def _goto(self, diag: CompileError) -> None:
        self.editor.goto(diag.line, diag.col)
        self.editor.highlight([(diag.line, diag.col, diag.length)])
        self._status(str(diag), "err" if diag.is_error else "warn")

    # ============================================================ commands
    def run_compile(self) -> None:
        source = self.editor.get_text()
        if not source.strip():
            self._status("Nothing to compile - the editor is empty.", "warn")
            return
        try:
            result = compile_source(source)
            self.lex_view.show(result.lex, result.scopes)
            self.syntax_view.show(result)
            self.sem_view.show(result)
            self.icg_view.show(result)
            self.opt_view.show(result)
            self.cg_view.show(result)
        except Exception as exc:  # a bug in a phase must not freeze the window
            self._status(f"Internal compiler error: {type(exc).__name__}: {exc}", "err")
            raise

        self.result = result
        self._stale = False
        if self._recolor_job is not None:
            self.after_cancel(self._recolor_job)
            self._recolor_job = None
        self.editor.mark_tokens(result.lex.tokens)
        self.editor.mark_diagnostics(result.diagnostics)
        self._update_phase_dots(result.status)
        self.show_phase("lexical")

        if result.ok:
            self._status(f"Compiled: {len(result.lex.tokens) - 1} tokens, parse tree, AST, three-address code, optimization and machine code done.", "ok")
        else:
            n = len(result.errors)
            self._status(f"{n} error{'s' if n != 1 else ''} found. {result.errors[0]}", "err")
        self._ask_which_phase(result)

    def _ask_which_phase(self, result: CompilationResult) -> None:
        if self._chooser is not None:
            try:
                self._chooser.destroy()
            except Exception:
                pass
        self._chooser = ResultChooser(self, result, on_pick=self.show_phase)

    def show_phase(self, key: str) -> None:
        if key not in self.views:
            return
        self.current_phase = key
        lab = key in ("lab", "aj")
        # The Grammar Lab has its own inputs: it takes the whole window, without the C++ editor.
        if lab:
            self.left.grid_remove()
            self.bar.grid_remove()
            self.host.grid(row=1, column=0, columnspan=2, sticky="nsew")
        else:
            self.left.grid()
            self.bar.grid()
            self.host.grid(row=1, column=1, columnspan=1, sticky="nsew")
        self.views[key].tkraise()
        for phase_key, (_dot, btn) in self.phase_rows.items():
            btn.configure(fg_color=C("nt_fill") if phase_key == key else "transparent")
        for tool_key, btn in self.tool_buttons.items():
            btn.configure(fg_color=C("nt_fill") if tool_key == key else "transparent")

    def toggle_theme(self) -> None:
        ctk.set_appearance_mode("dark" if self.theme_switch.get() else "light")
        self.after(60, self._restyle)

    def _restyle(self) -> None:
        self.configure(fg_color=C("bg"))
        self.editor.refresh_theme()
        self.lex_view.refresh_theme()
        self.syntax_view.refresh_theme()
        self.sem_view.refresh_theme()
        self.icg_view.refresh_theme()
        self.opt_view.refresh_theme()
        self.cg_view.refresh_theme()
        self.lab_view.refresh_theme()
        self.aj_view.refresh_theme()

    # ============================================================ status
    def _update_phase_dots(self, status: dict[str, str]) -> None:
        for key, (dot, _btn) in self.phase_rows.items():
            dot.configure(text_color=C(_DOT_COLORS.get(status.get(key, "pending"), "muted")))

    def _status(self, text: str, kind: str = "info") -> None:
        color = {"ok": "ok", "err": "err", "warn": "warn"}.get(kind, "muted")
        self.status.configure(text=text, text_color=C(color))


def run() -> None:
    App().mainloop()