"""Source-code editor: line numbers, auto-indent, and compiler overlays.

After a compile the editor colours every token by category, underlines
problems, and can highlight a range chosen in one of the phase views.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from typing import Callable, Iterable, Optional, Sequence

import customtkinter as ctk

from compiler.errors import CompileError
from compiler.tokens import Token

from .theme import C, MONO, P

FONT_SIZE = 14
INDENT = "    "


class CodeEditor(ctk.CTkFrame):
    TOKEN_TAGS = {
        "keyword": "tok_keyword", "literal": "tok_literal", "string": "tok_string",
        "operator": "tok_operator", "punct": "tok_punct", "preprocessor": "tok_prep",
        "error": "tok_error",
    }
    TAG_COLORS = {
        "tok_keyword": "c_keyword", "tok_literal": "c_number", "tok_string": "c_string",
        "tok_operator": "c_operator", "tok_punct": "c_punct", "tok_prep": "c_prep",
        "tok_error": "err",
    }

    def __init__(
        self,
        master,
        on_compile: Optional[Callable[[], None]] = None,
        on_change: Optional[Callable[[], None]] = None,
        on_cursor: Optional[Callable[[int, int], None]] = None,
    ) -> None:
        super().__init__(master, fg_color=C("panel"), corner_radius=8, border_width=1,
                         border_color=C("border"))
        self.on_compile, self.on_change, self.on_cursor = on_compile, on_change, on_cursor
        self._lines = 0
        self._error_lines: set[int] = set()
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        self.gutter = tk.Text(
            self, width=4, padx=8, pady=1, takefocus=0, bd=0, highlightthickness=0,
            wrap="none", cursor="arrow", font=(MONO, FONT_SIZE), state="disabled",
        )
        self.gutter.grid(row=0, column=0, sticky="ns", padx=(4, 0), pady=6)
        self.text = ctk.CTkTextbox(
            self, wrap="none", font=(MONO, FONT_SIZE), corner_radius=0, border_width=0,
            fg_color=C("panel"), text_color=C("text"), undo=True,
        )
        self.text.grid(row=0, column=1, sticky="nsew", padx=(0, 4), pady=6)

        self._hook_scrolling()
        self._bind_keys()
        self._configure_tags()
        self._refresh_gutter()

    # ---------------------------------------------------------------- setup
    def _hook_scrolling(self) -> None:
        """Keep the line-number column scrolled together with the text."""
        try:
            tb = self.text._textbox  # the real tk.Text inside CTkTextbox
            set_scrollbar = self.text._y_scrollbar.set

            def on_yscroll(first, last):
                set_scrollbar(first, last)
                self.gutter.yview_moveto(first)

            tb.configure(yscrollcommand=on_yscroll)
        except AttributeError:  # different customtkinter internals: gutter just won't follow
            pass

        def wheel(event):
            up = getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0
            self.text._textbox.yview_scroll(-3 if up else 3, "units")
            return "break"

        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.gutter.bind(seq, wheel)

    def _bind_keys(self) -> None:
        self.text.bind("<Return>", self._on_return)
        self.text.bind("<Tab>", self._on_tab)
        self.text.bind("<KeyPress-braceright>", self._on_close_brace)
        self.text.bind("<KeyRelease>", self._on_key_release)
        self.text.bind("<ButtonRelease-1>", lambda _e: self._report_cursor())
        self.text.bind("<Control-Return>", self._on_ctrl_return)

    def _configure_tags(self) -> None:
        # A later tag has higher priority, so "hl" (selection) is created last.
        for tag, key in self.TAG_COLORS.items():
            self.text.tag_config(tag, foreground=P(key))
        self.text.tag_config("warn", background=P("warnbg"))
        self.text.tag_config("diag", background=P("errbg"))
        self.text.tag_config("hl", background=P("hl"))
        self.gutter.configure(bg=P("panel2"), fg=P("muted"))
        self.gutter.tag_configure("num", justify="right")
        # The gutter must use *exactly* the font of the code area or the numbers drift
        # away from their lines. CTkTextbox scales its font (pixels), a plain tk.Text
        # would read the same tuple as points - so clone the real one instead.
        real = tkfont.Font(root=self, font=self.text._textbox.cget("font"))
        bold = real.copy()
        bold.configure(weight="bold")
        self._gutter_fonts = (real, bold)  # keep references alive
        self.gutter.configure(font=real)
        self.gutter.tag_configure("errnum", foreground=P("err"), font=bold)

    def refresh_theme(self) -> None:
        self.configure(fg_color=C("panel"), border_color=C("border"))
        self._configure_tags()

    # ------------------------------------------------------------ text access
    def get_text(self) -> str:
        return self.text.get("1.0", "end-1c")

    def set_text(self, text: str) -> None:
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self._refresh_gutter()
        self._report_cursor()

    def focus_editor(self) -> None:
        self.text.focus_set()

    # ----------------------------------------------------------------- gutter
    def _refresh_gutter(self) -> None:
        count = int(self.text.index("end-1c").split(".")[0])
        if count != self._lines:
            self._lines = count
            g = self.gutter
            g.configure(state="normal", width=max(3, len(str(count))) + 1)
            g.delete("1.0", "end")
            g.insert("1.0", "\n".join(str(i) for i in range(1, count + 1)), "num")
            g.configure(state="disabled")
            self._paint_error_lines()
        self.gutter.yview_moveto(self.text.yview()[0])

    def _paint_error_lines(self) -> None:
        self.gutter.tag_remove("errnum", "1.0", "end")
        for line in self._error_lines:
            if 1 <= line <= self._lines:
                self.gutter.tag_add("errnum", f"{line}.0", f"{line}.end")

    # ------------------------------------------------------------ key handling
    def _report_cursor(self) -> None:
        if self.on_cursor:
            line, col = self.text.index("insert").split(".")
            self.on_cursor(int(line), int(col) + 1)

    def _on_key_release(self, _event) -> None:
        self._refresh_gutter()
        self._report_cursor()
        if self.on_change:
            self.on_change()

    def _on_ctrl_return(self, _event) -> str:
        if self.on_compile:
            self.on_compile()
        return "break"

    def _on_tab(self, _event) -> str:
        self.text.insert("insert", INDENT)
        return "break"

    def _on_return(self, _event) -> str:
        before = self.text.get("insert linestart", "insert")
        after = self.text.get("insert", "insert lineend")
        indent = before[: len(before) - len(before.lstrip(" \t"))]
        opens_block = before.rstrip().endswith("{")
        if opens_block and after.lstrip().startswith("}"):
            # {|}  ->  {\n    |\n}
            self.text.insert("insert", "\n" + indent + INDENT + "\n" + indent)
            self.text.mark_set("insert", f"insert -{len(indent) + 1}c")
        else:
            self.text.insert("insert", "\n" + indent + (INDENT if opens_block else ""))
        self.text.see("insert")
        self._refresh_gutter()
        return "break"

    def _on_close_brace(self, _event) -> None:
        before = self.text.get("insert linestart", "insert")
        if before and not before.strip() and before.endswith(INDENT):
            self.text.delete(f"insert -{len(INDENT)}c", "insert")  # outdent a lone '}'
        return None

    # ----------------------------------------------------------------- overlays
    @staticmethod
    def _span(line: int, col: int, length: int) -> tuple[str, str]:
        return f"{line}.{col - 1}", f"{line}.{col - 1 + max(1, length)}"

    def mark_tokens(self, tokens: Iterable[Token]) -> None:
        """Colour every token by category."""
        for tag in self.TOKEN_TAGS.values():
            self.text.tag_remove(tag, "1.0", "end")
        groups: dict[str, list[str]] = {}
        for tok in tokens:
            tag = self.TOKEN_TAGS.get(tok.category)
            if tag is None or not tok.lexeme or tok.length <= 0:
                continue
            groups.setdefault(tag, []).extend(self._span(tok.line, tok.col, tok.length))
        for tag, indexes in groups.items():
            # CTkTextbox.tag_add takes exactly one (start, end) pair per call
            for i in range(0, len(indexes), 2):
                self.text.tag_add(tag, indexes[i], indexes[i + 1])

    def mark_diagnostics(self, diagnostics: Sequence[CompileError]) -> None:
        self.text.tag_remove("diag", "1.0", "end")
        self.text.tag_remove("warn", "1.0", "end")
        self._error_lines = {d.line for d in diagnostics if d.is_error}
        for d in diagnostics:
            start, end = self._span(d.line, d.col, d.length)
            if self.text.compare(start, ">=", f"{d.line}.end"):
                # e.g. "missing ';'" points just past the last character of the line,
                # where there is nothing to paint - mark the last character instead
                if self.text.compare(f"{d.line}.end", ">", f"{d.line}.0"):
                    start, end = f"{d.line}.end -1c", f"{d.line}.end"
            self.text.tag_add("diag" if d.is_error else "warn", start, end)
        self._paint_error_lines()

    def highlight(self, ranges: Sequence[tuple[int, int, int]]) -> None:
        """Highlight [(line, col, length), ...] and scroll to the first one."""
        self.clear_highlight()
        for line, col, length in ranges:
            self.text.tag_add("hl", *self._span(line, col, length))
        if ranges:
            self.text.see(f"{ranges[0][0]}.{ranges[0][1] - 1}")

    def clear_highlight(self) -> None:
        self.text.tag_remove("hl", "1.0", "end")

    def clear_marks(self) -> None:
        for tag in (*self.TOKEN_TAGS.values(), "diag", "warn", "hl"):
            self.text.tag_remove(tag, "1.0", "end")
        self._error_lines = set()
        self._paint_error_lines()

    def goto(self, line: int, col: int) -> None:
        self.text.mark_set("insert", f"{line}.{max(0, col - 1)}")
        self.text.see("insert")
        self.text.focus_set()
        self._report_cursor()
