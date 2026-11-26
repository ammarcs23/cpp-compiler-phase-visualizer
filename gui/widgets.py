"""Small reusable widgets shared by the phase views."""
from __future__ import annotations

from tkinter import ttk
from typing import Callable, Optional, Sequence

import customtkinter as ctk

from compiler.errors import CompileError

from .theme import C, MONO, P, style_treeview


def set_text(box: ctk.CTkTextbox, chunks: Sequence[tuple[str, Optional[str]]]) -> None:
    """Replace the content of a read-only textbox. chunks = [(text, tag), ...]"""
    box.configure(state="normal")
    box.delete("1.0", "end")
    for text, tag in chunks:
        if tag:
            box.insert("end", text, tag)
        else:
            box.insert("end", text)
    box.configure(state="disabled")


def make_box(master, height: int = 0, font_size: int = 12, wrap: str = "word") -> ctk.CTkTextbox:
    kwargs = {"height": height} if height else {}
    box = ctk.CTkTextbox(
        master, wrap=wrap, font=(MONO, font_size), fg_color=C("panel"),
        text_color=C("text"), corner_radius=8, border_width=0, **kwargs,
    )
    box.configure(state="disabled")
    return box


class Banner(ctk.CTkFrame):
    """One-line coloured status strip at the top of a phase view."""

    COLORS = {"ok": ("okbg", "ok"), "err": ("errbg", "err"), "warn": ("warnbg", "warn"),
              "info": ("panel2", "muted")}

    def __init__(self, master) -> None:
        super().__init__(master, corner_radius=8)
        self.kind = "info"
        self.text = ""
        self.label = ctk.CTkLabel(self, text="", anchor="w", justify="left")
        self.label.pack(fill="x", padx=12, pady=8)
        self.bind("<Configure>", lambda e: self.label.configure(wraplength=max(200, e.width - 28)))

    def set(self, kind: str, text: str) -> None:
        self.kind, self.text = kind, text
        bg, fg = self.COLORS[kind]
        self.configure(fg_color=C(bg))
        self.label.configure(text=text, text_color=C(fg))

    def refresh_theme(self) -> None:
        self.set(self.kind, self.text)


class MessageBox(ctk.CTkFrame):
    """List of errors / warnings. Clicking a line jumps to it in the editor."""

    def __init__(self, master, on_goto: Callable[[CompileError], None], height: int = 88) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_goto = on_goto
        ctk.CTkLabel(
            self, text="PROBLEMS  (click a line to jump to it)", text_color=C("muted"),
            font=ctk.CTkFont(size=11, weight="bold"),
        ).pack(anchor="w", pady=(0, 3))
        self.box = make_box(self, height=height, font_size=12)
        self.box.pack(fill="x")
        self._tags: list[str] = []
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.box.tag_config("err", foreground=P("err"))
        self.box.tag_config("warn", foreground=P("warn"))
        self.box.tag_config("ok", foreground=P("ok"))

    def show(self, diagnostics: Sequence[CompileError]) -> None:
        for tag in self._tags:
            self.box.tag_delete(tag)
        self._tags = []
        if not diagnostics:
            set_text(self.box, [("✔  No problems found.", "ok")])
            return
        chunks = []
        for i, d in enumerate(diagnostics):
            icon, color = ("✖", "err") if d.is_error else ("⚠", "warn")
            chunks.append((f"{icon}  line {d.line}, col {d.col}:  {d.message}\n", color))
        set_text(self.box, chunks)
        for i, d in enumerate(diagnostics):
            tag = f"msg{i}"
            self._tags.append(tag)
            self.box.tag_add(tag, f"{i + 1}.0", f"{i + 1}.end")
            self.box.tag_bind(tag, "<Button-1>", lambda _e, diag=d: self.on_goto(diag))


class DataTable(ctk.CTkFrame):
    """A ttk.Treeview with a scrollbar, in the app's style."""

    def __init__(
        self,
        master,
        columns: Sequence[tuple[str, str, int, str]],  # (id, title, width, anchor)
        stretch: str = "",
        on_select: Optional[Callable[[str], None]] = None,
        rows: int = 10,
    ) -> None:
        super().__init__(master, fg_color=C("panel"), corner_radius=8)
        self.on_select = on_select
        self.row_colors: dict[str, str] = {}
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        style_treeview(self)
        self.tree = ttk.Treeview(
            self, columns=[c[0] for c in columns], show="headings",
            style="CV.Treeview", selectmode="browse", height=rows,
        )
        for col_id, title, width, anchor in columns:
            self.tree.heading(col_id, text=title, anchor=anchor)
            self.tree.column(col_id, width=width, anchor=anchor, stretch=(col_id == stretch),
                             minwidth=30)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(6, 0), pady=6)
        bar = ctk.CTkScrollbar(self, command=self.tree.yview)
        bar.grid(row=0, column=1, sticky="ns", pady=6)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.bind("<<TreeviewSelect>>", self._picked)

    def _picked(self, _event) -> None:
        sel = self.tree.selection()
        if sel and self.on_select:
            self.on_select(sel[0])

    def set_row_colors(self, mapping: dict[str, str]) -> None:
        """mapping: row tag -> palette key."""
        self.row_colors = mapping
        self.refresh_theme()

    def refresh_theme(self) -> None:
        style_treeview(self)
        for tag, key in self.row_colors.items():
            self.tree.tag_configure(tag, foreground=P(key))

    def clear(self) -> None:
        self.tree.delete(*self.tree.get_children())

    def add(self, iid: str, values: Sequence, tag: str = "") -> None:
        self.tree.insert("", "end", iid=iid, values=tuple(values), tags=(tag,) if tag else ())

    def select(self, iid: str) -> None:
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.tree.see(iid)


class TabRows(ctk.CTkFrame):
    """Tab buttons laid out in several rows (one segmented button per row).

    Many tabs do not fit in one row of a narrow window, so the names are given
    as a list of rows. Exactly one tab is selected across all rows.
    """

    def __init__(self, master, rows: Sequence[Sequence[str]], command: Callable[[str], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.command = command
        self.names = [list(r) for r in rows]
        self.buttons: list[ctk.CTkSegmentedButton] = []
        for i, names in enumerate(rows):
            btn = ctk.CTkSegmentedButton(self, values=list(names), command=self._clicked)
            btn.grid(row=i, column=0, sticky="w", pady=(0, 4) if i < len(rows) - 1 else 0)
            self.buttons.append(btn)

    def _clicked(self, name: str) -> None:
        self.set(name)
        self.command(name)

    def set(self, name: str) -> None:
        for btn, names in zip(self.buttons, self.names):
            btn.set(name if name in names else "")
