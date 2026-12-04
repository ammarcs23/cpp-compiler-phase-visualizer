"""AJLang page: our own small language, with its six rules, its grammar and a translator.

Left: an example list and the AJLang program. Right: the six rules, the grammar, the tokens and the
translated C++. The button "Compile through all 6 phases" sends the translated program through the
ordinary pipeline (all the work is done by `compiler.mylang`; this file only displays it).
"""
from __future__ import annotations

from typing import Callable, Optional

import customtkinter as ctk

from compiler.mylang import EXAMPLES, GRAMMAR, NAME, RULES, AJResult, translate

from .theme import C, MONO, P
from .widgets import Banner, DataTable, TabRows, make_box, set_text

TABS = (("The 6 Rules", "Grammar", "Tokens", "C++ Output"),)


class AJLangView(ctk.CTkFrame):
    def __init__(self, master, on_compile: Callable[[str], None], on_grammar: Callable[[], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_compile = on_compile
        self.on_grammar = on_grammar
        self.result: Optional[AJResult] = None
        self.grid_columnconfigure(0, weight=0, minsize=380)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_left()
        self._build_right()
        self._fill_static()
        self.refresh_theme()
        self._load_example(next(iter(EXAMPLES)))

    # ------------------------------------------------------------------ layout
    def _build_left(self) -> None:
        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(3, weight=1)
        self._label(left, f"{NAME.upper()} EXAMPLES").grid(row=0, column=0, sticky="w", pady=(0, 3))
        self.menu = ctk.CTkOptionMenu(left, values=list(EXAMPLES), command=self._load_example,
                                      dynamic_resizing=False, anchor="w", height=32)
        self.menu.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self._label(left, f"{NAME.upper()} PROGRAM").grid(row=2, column=0, sticky="w")
        self.editor = ctk.CTkTextbox(left, font=(MONO, 14), wrap="none", fg_color=C("panel"), text_color=C("text"),
                                     corner_radius=8, border_width=1, border_color=C("border"), undo=True)
        self.editor.grid(row=3, column=0, sticky="nsew", pady=(3, 10))
        self.editor.bind("<Control-Return>", lambda _e: (self.translate(), "break")[1])
        ctk.CTkButton(left, text="▶  Translate", height=38, font=ctk.CTkFont(size=14, weight="bold"),
                      command=self.translate).grid(row=4, column=0, sticky="ew")
        self.send_btn = ctk.CTkButton(left, text="Compile through all 6 phases  →", height=38, state="disabled",
                                      fg_color="transparent", border_width=1, border_color=C("border"),
                                      text_color=C("text"), hover_color=C("panel2"), command=self._send)
        self.send_btn.grid(row=5, column=0, sticky="ew", pady=(8, 0))
        ctk.CTkLabel(left, text="Ctrl+Enter in the program box also translates", text_color=C("muted"),
                     font=ctk.CTkFont(size=11)).grid(row=6, column=0, sticky="w", pady=(4, 0))

    def _build_right(self) -> None:
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)
        self.banner = Banner(right)
        self.banner.grid(row=0, column=0, sticky="ew")
        self.tabs = TabRows(right, TABS, self._switch)
        self.tabs.grid(row=1, column=0, sticky="w", pady=8)
        host = ctk.CTkFrame(right, fg_color="transparent")
        host.grid(row=2, column=0, sticky="nsew")
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self.rules_box = make_box(host, font_size=13)
        self.rules_box.grid(row=0, column=0, sticky="nsew")

        gram = ctk.CTkFrame(host, fg_color="transparent")
        gram.grid(row=0, column=0, sticky="nsew")
        gram.grid_columnconfigure(0, weight=1)
        gram.grid_rowconfigure(0, weight=1)
        self.grammar_box = make_box(gram, font_size=13, wrap="none")
        self.grammar_box.grid(row=0, column=0, sticky="nsew")
        ctk.CTkButton(gram, text="Open this grammar in the Grammar Lab  →", height=34,
                      command=self.on_grammar).grid(row=1, column=0, sticky="w", pady=(8, 0))

        self.tokens = DataTable(host, [("kind", "Kind", 110, "w"), ("lexeme", "Lexeme", 170, "w"),
                                       ("line", "Line", 60, "center"), ("col", "Column", 70, "center")],
                                stretch="lexeme", rows=14)
        self.tokens.grid(row=0, column=0, sticky="nsew")
        self.cpp_box = make_box(host, font_size=13, wrap="none")
        self.cpp_box.grid(row=0, column=0, sticky="nsew")
        self.pages = {"The 6 Rules": self.rules_box, "Grammar": gram, "Tokens": self.tokens, "C++ Output": self.cpp_box}
        self.tabs.set("The 6 Rules")
        self._switch("The 6 Rules")

    @staticmethod
    def _label(master, text: str) -> ctk.CTkLabel:
        return ctk.CTkLabel(master, text=text, text_color=C("muted"), font=ctk.CTkFont(size=11, weight="bold"))

    def _fill_static(self) -> None:
        chunks: list[tuple[str, Optional[str]]] = [
            (f"{NAME}: a small language with six rules\n\n", "head"),
            ("Designed by Ammar Jahangir. It has its own scanner, an LL(1) recursive-descent parser, its own checks\n"
             "(declared before use), and a translator to C++, so every program can go through all six phases.\n\n", None)]
        for num, title, text in RULES:
            chunks.append((f"Rule {num}.  {title}\n", "head"))
            chunks.append((f"    {text}\n\n", None))
        set_text(self.rules_box, chunks)
        set_text(self.grammar_box, [("Context-free grammar of AJLang (LL(1), no left recursion, left factored)\n\n", "head"),
                                    (GRAMMAR + "\n\n", None),
                                    ("Terminals: let show ask if else while  id num  = ; { } ( ) + - * / %  < > <= >= == !=\n"
                                     "ε means empty. Expr' and Term' remove the left recursion of  Expr -> Expr + Term.\n", None)])

    def refresh_theme(self) -> None:
        self.banner.refresh_theme()
        self.editor.configure(fg_color=C("panel"), text_color=C("text"), border_color=C("border"))
        self.send_btn.configure(border_color=C("border"), text_color=C("text"), hover_color=C("panel2"))
        for box in (self.rules_box, self.grammar_box, self.cpp_box):
            box.tag_config("head", foreground=P("accent"))
            box.tag_config("err", foreground=P("err"))

    def _switch(self, name: str) -> None:
        self.pages[name].tkraise()

    # ------------------------------------------------------------------- logic
    def _load_example(self, name: str) -> None:
        self.menu.set(name)
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", EXAMPLES[name])
        self.translate()

    def translate(self) -> None:
        res = self.result = translate(self.editor.get("1.0", "end-1c"))
        self.tokens.clear()
        for i, t in enumerate(res.tokens):
            self.tokens.add(str(i), (t.kind, t.text, t.line, t.col))
        if res.ok:
            set_text(self.cpp_box, [("// translated from AJLang, ready for the six phases\n", "head"), (res.cpp, None)])
            self.banner.set("ok", f"{len(res.tokens) - 1} tokens, no errors. The program was translated to C++.")
            self.send_btn.configure(state="normal")
            self._switch("C++ Output")
            self.tabs.set("C++ Output")
        else:
            set_text(self.cpp_box, [("No C++ was produced because of these errors:\n\n", "err")]
                     + [(f"{p}\n", None) for p in res.problems])
            self.banner.set("err", str(res.problems[0]))
            self.send_btn.configure(state="disabled")
            self._switch("C++ Output")
            self.tabs.set("C++ Output")

    def _send(self) -> None:
        if self.result is not None and self.result.ok:
            self.on_compile(self.result.cpp)