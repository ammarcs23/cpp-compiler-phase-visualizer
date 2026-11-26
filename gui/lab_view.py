"""Grammar Lab: type any context-free grammar and watch the parsing theory run on it.

Left: the grammar, a sentence to parse, and an example list taken from the lectures.
Right: one tab per topic (cleanup, FIRST/FOLLOW, LL(1) table, parsers, ambiguity ...).
All the work is done by `compiler.grammar_lab.analyze`; this file only displays it.
"""
from __future__ import annotations

from typing import Optional

import customtkinter as ctk

from compiler.grammar_lab import PRESETS, SECTION_ORDER, GrammarError, LabResult, analyze

from .theme import C, MONO, P
from .widgets import Banner, TabRows, make_box, set_text

_MODES = {"Auto-detect": "auto", "Words (id, num, E')": "words", "Single letters (abc)": "chars"}
_MODE_NAMES = {v: k for k, v in _MODES.items()}
_EMPTY_HINT = "Press Analyze to run the lab on the grammar on the left."


class GrammarLabView(ctk.CTkFrame):
    TAB_ROWS = (SECTION_ORDER[:4], SECTION_ORDER[4:])

    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.result: Optional[LabResult] = None
        self.grid_columnconfigure(0, weight=0, minsize=380)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_inputs()
        self._build_outputs()
        self.refresh_theme()
        self._load_preset(next(iter(PRESETS)), run=False)
        self._show_hint()

    # ------------------------------------------------------------------ layout
    def _build_inputs(self) -> None:
        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(3, weight=1)

        self._label(left, "EXAMPLES FROM THE LECTURES").grid(row=0, column=0, sticky="w", pady=(0, 3))
        self.preset_menu = ctk.CTkOptionMenu(
            left, values=list(PRESETS), command=self._load_preset, dynamic_resizing=False,
            anchor="w", height=32,
        )
        self.preset_menu.grid(row=1, column=0, sticky="ew", pady=(0, 10))

        head = ctk.CTkFrame(left, fg_color="transparent")
        head.grid(row=2, column=0, sticky="ew")
        self._label(head, "GRAMMAR   (A -> alpha | beta,  ε = empty)").pack(side="left")
        self.grammar_box = ctk.CTkTextbox(
            left, font=(MONO, 14), wrap="none", fg_color=C("panel"), text_color=C("text"),
            corner_radius=8, border_width=1, border_color=C("border"), undo=True,
        )
        self.grammar_box.grid(row=3, column=0, sticky="nsew", pady=(3, 10))
        self.grammar_box.bind("<Control-Return>", lambda _e: (self.run(), "break")[1])

        self._label(left, "INPUT  (sentence to parse, e.g.  id + id * id)").grid(row=4, column=0, sticky="w")
        self.input_entry = ctk.CTkEntry(left, font=(MONO, 14), height=34)
        self.input_entry.grid(row=5, column=0, sticky="ew", pady=(3, 10))
        self.input_entry.bind("<Return>", lambda _e: self.run())

        self._label(left, "HOW TO READ SYMBOLS").grid(row=6, column=0, sticky="w")
        self.mode_menu = ctk.CTkOptionMenu(left, values=list(_MODES), dynamic_resizing=False, anchor="w", height=30)
        self.mode_menu.grid(row=7, column=0, sticky="ew", pady=(3, 10))

        ctk.CTkButton(
            left, text="▶  Analyze", height=38, font=ctk.CTkFont(size=14, weight="bold"), command=self.run,
        ).grid(row=8, column=0, sticky="ew")
        ctk.CTkLabel(
            left, text="Ctrl+Enter in the grammar box also works", text_color=C("muted"),
            font=ctk.CTkFont(size=11),
        ).grid(row=9, column=0, sticky="w", pady=(4, 8))

        self._label(left, "SUMMARY").grid(row=10, column=0, sticky="w")
        self.summary_box = make_box(left, height=130, font_size=12)
        self.summary_box.grid(row=11, column=0, sticky="ew", pady=(3, 0))

    def _build_outputs(self) -> None:
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)

        self.banner = Banner(right)
        self.banner.grid(row=0, column=0, sticky="ew")
        self.tabs = TabRows(right, self.TAB_ROWS, self._switch)
        self.tabs.grid(row=1, column=0, sticky="w", pady=8)

        host = ctk.CTkFrame(right, fg_color="transparent")
        host.grid(row=2, column=0, sticky="nsew")
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self.pages: dict[str, ctk.CTkTextbox] = {}
        for name in SECTION_ORDER:
            box = make_box(host, font_size=13, wrap="none")
            box.grid(row=0, column=0, sticky="nsew")
            self.pages[name] = box
        self.tabs.set(SECTION_ORDER[0])
        self._switch(SECTION_ORDER[0])

    @staticmethod
    def _label(master, text: str) -> ctk.CTkLabel:
        return ctk.CTkLabel(master, text=text, text_color=C("muted"), font=ctk.CTkFont(size=11, weight="bold"))

    # ----------------------------------------------------------------- theming
    def refresh_theme(self) -> None:
        self.banner.refresh_theme()
        self.grammar_box.configure(fg_color=C("panel"), text_color=C("text"), border_color=C("border"))
        for box in (*self.pages.values(), self.summary_box):
            box.tag_config("ok", foreground=P("ok"))
            box.tag_config("err", foreground=P("err"))
            box.tag_config("head", foreground=P("accent"))

    def _switch(self, name: str) -> None:
        self.pages[name].tkraise()

    # ------------------------------------------------------------------- logic
    def _load_preset(self, name: str, run: bool = True) -> None:
        text, sentence, mode = PRESETS[name]
        self.preset_menu.set(name)
        self.grammar_box.delete("1.0", "end")
        self.grammar_box.insert("1.0", text)
        self.input_entry.delete(0, "end")
        self.input_entry.insert(0, sentence)
        self.mode_menu.set(_MODE_NAMES.get(mode, "Auto-detect"))
        if run:
            self.run()

    def _show_hint(self) -> None:
        self.banner.set("info", _EMPTY_HINT)
        for box in self.pages.values():
            set_text(box, [(_EMPTY_HINT, None)])
        set_text(self.summary_box, [])

    @staticmethod
    def _chunks(text: str) -> list[tuple[str, Optional[str]]]:
        """Colour the ✔ / ✖ result lines and the capitalised section headings."""
        out: list[tuple[str, Optional[str]]] = []
        for line in text.split("\n"):
            tag = None
            if line.startswith("✔"):
                tag = "ok"
            elif line.startswith("✖") or line.startswith("CONFLICTS"):
                tag = "err"
            elif (line and line.upper() == line and len(line) > 12 and not line.startswith(" ")
                  and sum(c.isalpha() for c in line) >= 8 and not any(c in line for c in "│→|")):
                tag = "head"  # section headings are written in capitals; table rows are not headings
            out.append((line + "\n", tag))
        return out

    def run(self) -> None:
        text = self.grammar_box.get("1.0", "end-1c")
        sentence = self.input_entry.get()
        mode = _MODES.get(self.mode_menu.get(), "auto")
        if not text.strip():
            self.banner.set("warn", "Type a grammar first, for example:  E -> E + T | T")
            return
        try:
            res = analyze(text, sentence, mode)
        except GrammarError as exc:
            self.result = None
            self.banner.set("err", f"Grammar problem: {exc}")
            return
        except RecursionError:
            self.result = None
            self.banner.set("err", "This grammar is too large or too deeply nested to analyze.")
            return
        self.result = res
        for name in SECTION_ORDER:
            set_text(self.pages[name], self._chunks(res.sections.get(name, "")))
        lines = [(f"{ln}\n", "err" if ("NO" in ln or "AMBIGUOUS" in ln or "rejected" in ln) else None)
                 for ln in res.summary]
        set_text(self.summary_box, lines)
        self.banner.set(
            "ok", f"Analyzed: start symbol {res.grammar.start}, {len(res.grammar.rules)} non-terminals, "
                  f"{len(res.cleaned.rules)} after cleanup. Open the tabs to see each step."
        )
