"""Colour palettes and ttk styling shared by the GUI widgets.

`C(key)` returns a (light, dark) pair for customtkinter widgets, which switch
automatically. `P(key)` returns the colour for the *current* mode and is used
for raw tkinter widgets (Canvas, Treeview, text tags) that must be refreshed
by hand when the theme changes.
"""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import ttk

import customtkinter as ctk

if sys.platform.startswith("win"):
    MONO = "Consolas"
elif sys.platform == "darwin":
    MONO = "Menlo"
else:
    MONO = "DejaVu Sans Mono"

DARK = {
    "bg": "#0d1117", "panel": "#161b22", "panel2": "#1c232d", "border": "#30363d",
    "text": "#e6edf3", "muted": "#8b949e", "accent": "#58a6ff",
    "ok": "#3fb950", "err": "#f85149", "warn": "#d29922",
    "okbg": "#12301c", "errbg": "#4b1d1f", "warnbg": "#3a2f0b",
    # source-code colours
    "c_keyword": "#d2a8ff", "c_number": "#79c0ff", "c_string": "#7ee787",
    "c_operator": "#ffa657", "c_punct": "#8b949e", "c_prep": "#e3b341",
    # tree colours
    "nt_fill": "#16263d", "nt_line": "#58a6ff",
    "term_fill": "#12301c", "term_line": "#3fb950",
    "op_fill": "#3a2810", "op_line": "#ffa657",
    "num_fill": "#2a1f44", "num_line": "#d2a8ff",
    "edge": "#4a5565", "hl": "#264f78",
}
LIGHT = {
    "bg": "#f6f8fa", "panel": "#ffffff", "panel2": "#eef1f5", "border": "#d0d7de",
    "text": "#1f2328", "muted": "#656d76", "accent": "#0969da",
    "ok": "#1a7f37", "err": "#cf222e", "warn": "#9a6700",
    "okbg": "#dafbe1", "errbg": "#ffd7d5", "warnbg": "#fff8c5",
    "c_keyword": "#8250df", "c_number": "#0550ae", "c_string": "#0a7d33",
    "c_operator": "#bc4c00", "c_punct": "#656d76", "c_prep": "#9a6700",
    "nt_fill": "#ddf4ff", "nt_line": "#0969da",
    "term_fill": "#dafbe1", "term_line": "#1a7f37",
    "op_fill": "#fff1e5", "op_line": "#bc4c00",
    "num_fill": "#fbefff", "num_line": "#8250df",
    "edge": "#a0a8b3", "hl": "#b6e3ff",
}

# Source-token category (compiler.tokens.Token.category) -> palette key.
CATEGORY_COLOR = {
    "keyword": "c_keyword", "identifier": "text", "literal": "c_number",
    "string": "c_string", "operator": "c_operator", "punct": "c_punct",
    "preprocessor": "c_prep", "special": "muted", "error": "err",
}

# Tree-node kind -> (fill key, outline key) for the diagram, and text colour for the outline.
KIND_COLORS = {
    "nonterminal": ("nt_fill", "nt_line"), "stmt": ("nt_fill", "nt_line"),
    "terminal": ("term_fill", "term_line"), "ident": ("term_fill", "term_line"),
    "operator": ("op_fill", "op_line"), "literal": ("num_fill", "num_line"),
}


def is_dark() -> bool:
    return ctk.get_appearance_mode().lower() == "dark"


def P(key: str) -> str:
    """Colour for the current appearance mode."""
    return (DARK if is_dark() else LIGHT)[key]


def C(key: str) -> tuple[str, str]:
    """(light, dark) colour pair for customtkinter widgets."""
    return (LIGHT[key], DARK[key])


def style_treeview(widget: tk.Misc) -> None:
    """Style used by every table and outline ("CV.Treeview")."""
    style = ttk.Style(widget)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.layout("CV.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    style.configure(
        "CV.Treeview",
        background=P("panel"), fieldbackground=P("panel"), foreground=P("text"),
        rowheight=26, borderwidth=0, relief="flat", font=(MONO, 11),
    )
    style.configure(
        "CV.Treeview.Heading",
        background=P("panel2"), foreground=P("text"), relief="flat",
        borderwidth=0, padding=(8, 6), font=(MONO, 10, "bold"),
    )
    style.map(
        "CV.Treeview",
        background=[("selected", P("accent"))],
        foreground=[("selected", "#ffffff")],
    )
    style.map("CV.Treeview.Heading", background=[("active", P("border"))])
