"""The dialog shown after Compile: which phase do you want to look at?"""
from __future__ import annotations

import tkinter as tk
from typing import Callable

import customtkinter as ctk

from compiler.pipeline import CompilationResult

from .theme import C

_CHIPS = {
    "ok": ("✔  Passed", "okbg", "ok"),
    "warning": ("⚠  Passed with warnings", "warnbg", "warn"),
    "error": ("✖  Errors found", "errbg", "err"),
    "skipped": ("–  Skipped", "panel2", "muted"),
}


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


class ResultChooser(ctk.CTkToplevel):
    def __init__(self, master, result: CompilationResult, on_pick: Callable[[str], None]) -> None:
        super().__init__(master)
        self.on_pick = on_pick
        self.title("Compilation finished")
        self.resizable(True, True)
        self.minsize(560, 360)
        self.transient(master)
        self.configure(fg_color=C("bg"))

        lex, parse = result.lex, result.parse
        heading = "Compilation finished" if result.ok else "Compilation finished with errors"
        ctk.CTkLabel(self, text=heading, font=ctk.CTkFont(size=22, weight="bold")
                     ).pack(anchor="w", padx=24, pady=(22, 2))
        ctk.CTkLabel(self, text="Which phase do you want to look at?", text_color=C("muted"),
                     font=ctk.CTkFont(size=13)).pack(anchor="w", padx=24, pady=(0, 8))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(side="bottom", fill="x", padx=24, pady=(6, 14))
        ctk.CTkLabel(footer, text="You can switch phases later from the pipeline list on the left.",
                     text_color=C("muted"), font=ctk.CTkFont(size=12)).pack(side="left")
        ctk.CTkButton(footer, text="Close", width=90, fg_color=C("panel2"), text_color=C("text"),
                      hover_color=C("border"), command=self.destroy).pack(side="right")
        self.body = ctk.CTkScrollableFrame(self, fg_color="transparent")  # scrolls when the screen is small
        self.body.pack(side="top", fill="both", expand=True, padx=12)

        lex_summary = (f"{len(lex.tokens) - 1} tokens · {len(lex.symbols)} symbols · "
                       f"{len(lex.errors)} errors · {len(lex.warnings)} warnings")
        self._card(
            "lexical", "1  Lexical Analysis", result.status["lexical"], lex_summary,
            "Splits the code into tokens and builds the symbol table.", "View tokens & symbol table",
        )
        if parse is None:
            syn_summary = "Not run: fix the lexical errors first."
        elif parse.errors:
            e = parse.errors[0]
            syn_summary = f"Line {e.line}: {_clip(e.message, 70)}"
        else:
            syn_summary = f"{len(parse.trace)} parsing steps · parse tree and AST built"
        self._card(
            "syntax", "2  Syntax Analysis", result.status["syntax"], syn_summary,
            "Checks the grammar step by step and builds the parse tree and AST.", "View parsing & trees",
        )

        sem = result.semantic
        if sem is None:
            sem_summary = "Not run: fix the syntax errors first."
        elif sem.errors:
            e = sem.errors[0]
            sem_summary = f"{len(sem.errors)} error(s). Line {e.line}: {_clip(e.message, 60)}"
        else:
            sem_summary = (f"{len(sem.steps)} rules evaluated · {len(sem.symbols)} symbols typed · "
                           f"{len(sem.warnings)} warnings")
        self._card(
            "semantic", "3  Semantic Analysis", result.status.get("semantic", "skipped"), sem_summary,
            "Type and scope checking, decorated AST, attribute grammar and SDT.", "View semantic analysis",
        )

        icg = result.icg
        if icg is None:
            icg_summary = "Not run: fix the errors above first."
        else:
            icg_summary = f"{len(icg.real)} instructions · {icg.temps} temporaries · {len(icg.blocks)} basic blocks"
        self._card(
            "icg", "4  Intermediate Code", result.status.get("icg", "skipped"), icg_summary,
            "Three-address code, quadruples / triples, basic blocks and the flow graph.", "View intermediate code",
        )

        opt = result.opt
        if opt is None:
            opt_summary = "Not run: fix the errors above first."
        else:
            n0, n1 = len(opt.before.real), len(opt.after.real)
            opt_summary = f"{n0} → {n1} instructions · {len(opt.steps)} changes"
        self._card(
            "optimize", "5  Optimization", result.status.get("optimize", "skipped"), opt_summary,
            "Constant folding, common sub-expressions, loop-invariant code, dead code and more.", "View optimization",
        )

        cg = result.codegen
        if cg is None:
            cg_summary = ("The code generator failed: " + _clip(result.codegen_error, 60)) if result.codegen_error \
                else "Not run: fix the errors above first."
        else:
            st = cg.stats
            cg_summary = f"{st['asm']} machine instructions · {st['registers']} registers · {st['spills']} spills"
        self._card(
            "codegen", "6  Code Generation", result.status.get("codegen", "skipped"), cg_summary,
            "Machine code for a register machine: registers, stack frames, peephole, and a simulator to run it.",
            "View code generation",
        )

        self.bind("<Escape>", lambda _e: self.destroy())
        self._place(master)
        self.after(60, self._grab)

    def _card(self, key: str, title: str, state: str, summary: str, blurb: str, button: str) -> None:
        text, bg, fg = _CHIPS[state]
        card = ctk.CTkFrame(self.body, fg_color=C("panel"), corner_radius=10, border_width=1,
                            border_color=C("border"))
        card.pack(fill="x", padx=12, pady=4)
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(10, 0))
        ctk.CTkLabel(top, text=title, font=ctk.CTkFont(size=16, weight="bold")).pack(side="left")
        ctk.CTkLabel(top, text=text, fg_color=C(bg), text_color=C(fg), corner_radius=10,
                     font=ctk.CTkFont(size=12, weight="bold"), padx=10, pady=1).pack(side="right")
        ctk.CTkLabel(card, text=blurb, anchor="w", justify="left", wraplength=480, text_color=C("muted"),
                     font=ctk.CTkFont(size=12)).pack(fill="x", padx=14)
        bottom = ctk.CTkFrame(card, fg_color="transparent")
        bottom.pack(fill="x", padx=14, pady=(4, 10))
        ctk.CTkButton(bottom, text=button, height=30, command=lambda: self._choose(key)).pack(side="right")
        ctk.CTkLabel(bottom, text=summary, anchor="w", justify="left", wraplength=300,
                     font=ctk.CTkFont(size=12)).pack(side="left", fill="x", expand=True)

    def _choose(self, key: str) -> None:
        self.destroy()
        self.on_pick(key)

    def _place(self, master) -> None:
        self.update_idletasks()
        screen_h = self.winfo_screenheight()
        content = 120 + 6 * 108 + 50  # header + six cards + footer (a card is about 108 px high)
        w = 640
        h = max(420, min(content, screen_h - 140))
        x = master.winfo_rootx() + (master.winfo_width() - w) // 2
        y = master.winfo_rooty() + max(0, (master.winfo_height() - h) // 4)
        self.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")

    def _grab(self, tries: int = 0) -> None:
        """Make the dialog modal. Never blocks: grab_set fails until the window is
        on screen, so retry a few times instead of waiting (wait_visibility can hang
        forever on some window managers)."""
        try:
            if not self.winfo_exists():
                return
            self.focus_set()
            self.grab_set()
        except tk.TclError:
            if tries < 20:
                self.after(50, lambda: self._grab(tries + 1))