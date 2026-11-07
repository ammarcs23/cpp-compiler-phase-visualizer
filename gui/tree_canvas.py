"""Scrollable, zoomable canvas that draws any tree of `compiler.ast_nodes.Node`s."""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from typing import Callable, Optional

import customtkinter as ctk

from compiler.ast_nodes import Node

from .theme import C, MONO, P

_KIND_COLORS = {
    "nonterminal": ("nt_fill", "nt_line"),
    "terminal": ("term_fill", "term_line"),
    "operator": ("op_fill", "op_line"),
    "number": ("num_fill", "num_line"),
}


class TreeCanvas(ctk.CTkFrame):
    MIN_ZOOM, MAX_ZOOM = 0.5, 2.0

    def __init__(self, master, **kwargs) -> None:
        super().__init__(master, fg_color=C("panel"), corner_radius=8, **kwargs)
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0, bg=P("panel"), cursor="fleur")
        self.canvas.grid(row=0, column=0, sticky="nsew", padx=(4, 0), pady=(4, 0))
        self.vbar = ctk.CTkScrollbar(self, orientation="vertical", command=self.canvas.yview)
        self.vbar.grid(row=0, column=1, sticky="ns", pady=(4, 0))
        self.hbar = ctk.CTkScrollbar(self, orientation="horizontal", command=self.canvas.xview)
        self.hbar.grid(row=1, column=0, sticky="ew", padx=(4, 0))
        self.canvas.configure(xscrollcommand=self.hbar.set, yscrollcommand=self.vbar.set)

        self.root_node: Optional[Node] = None
        self.message = "Nothing to show yet"
        self.zoom = 1.0
        self.on_zoom: Optional[Callable[[float], None]] = None  # told when zoom changes
        self._fit_pending = False
        self._font: Optional[tkfont.Font] = None  # keep a reference alive
        self._pending: Optional[str] = None

        c = self.canvas
        c.bind("<Configure>", lambda e: self._schedule())
        c.bind("<ButtonPress-1>", lambda e: c.scan_mark(e.x, e.y))
        c.bind("<B1-Motion>", lambda e: c.scan_dragto(e.x, e.y, gain=1))
        c.bind("<MouseWheel>", self._on_wheel)
        c.bind("<Button-4>", self._on_wheel)  # Linux
        c.bind("<Button-5>", self._on_wheel)

    # ------------------------------------------------------------ public API
    def set_tree(self, root: Node, fit: bool = True) -> None:
        """Show a new tree; by default shrink it (never enlarge) to fit the view."""
        self.root_node = root
        self.zoom = 1.0
        self._fit_pending = fit
        self._notify_zoom()
        self._schedule()

    def show_message(self, text: str) -> None:
        self.root_node = None
        self.message = text
        self._schedule()

    def set_zoom(self, zoom: float) -> float:
        self.zoom = max(self.MIN_ZOOM, min(self.MAX_ZOOM, zoom))
        self._notify_zoom()
        self._schedule()
        return self.zoom

    def fit(self) -> None:
        """Choose the zoom (at most 100%) at which the whole tree is visible."""
        self._fit_pending = True
        self._schedule()

    def _notify_zoom(self) -> None:
        if self.on_zoom is not None:
            self.on_zoom(self.zoom)

    def refresh_theme(self) -> None:
        self.configure(fg_color=C("panel"))
        self._schedule()

    # -------------------------------------------------------------- internals
    def _schedule(self) -> None:
        if self._pending is not None:
            self.after_cancel(self._pending)
        self._pending = self.after(40, self._render)

    def _on_wheel(self, event) -> None:
        if getattr(event, "num", None) == 4:
            up = True
        elif getattr(event, "num", None) == 5:
            up = False
        else:
            up = event.delta > 0
        if event.state & 0x4:  # Ctrl + wheel = zoom
            self.set_zoom(self.zoom * (1.1 if up else 1 / 1.1))
        elif event.state & 0x1:  # Shift + wheel = horizontal scroll
            self.canvas.xview_scroll(-3 if up else 3, "units")
        else:
            self.canvas.yview_scroll(-3 if up else 3, "units")

    @staticmethod
    def _round_rect(c: tk.Canvas, x1, y1, x2, y2, r, **kw) -> int:
        pts = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
            x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        return c.create_polygon(pts, smooth=True, **kw)

    def _render(self) -> None:
        self._pending = None
        c = self.canvas
        c.delete("all")
        c.configure(bg=P("panel"))
        view_w = max(c.winfo_width(), 200)
        view_h = max(c.winfo_height(), 100)

        if self.root_node is None:
            c.configure(scrollregion=(0, 0, view_w, view_h))
            c.create_text(
                view_w / 2, view_h / 2, text=self.message, fill=P("muted"),
                font=(MONO, 12), justify="center",
            )
            return

        z = self.zoom
        self._font = tkfont.Font(family=MONO, size=max(6, round(11 * z)))
        font = self._font
        pad_x, pad_y = 12 * z, 7 * z
        h_gap, v_gap, margin = 18 * z, 34 * z, 20 * z
        node_h = font.metrics("linespace") + 2 * pad_y

        node_w: dict[int, float] = {}
        sub_w: dict[int, float] = {}

        def measure(n: Node) -> float:
            w = max(36 * z, font.measure(n.label) + 2 * pad_x)
            node_w[id(n)] = w
            total = sum(measure(k) for k in n.children)
            sub_w[id(n)] = max(w + h_gap, total)
            return sub_w[id(n)]

        total_w = measure(self.root_node)

        pos: dict[int, tuple[float, float]] = {}
        nodes: list[Node] = []
        edges: list[tuple[Node, Node]] = []
        max_depth = 0

        def place(n: Node, left: float, depth: int) -> None:
            nonlocal max_depth
            max_depth = max(max_depth, depth)
            nodes.append(n)
            kids = n.children
            if kids:
                kids_total = sum(sub_w[id(k)] for k in kids)
                x = left + (sub_w[id(n)] - kids_total) / 2
                centers = []
                for k in kids:
                    place(k, x, depth + 1)
                    edges.append((n, k))
                    centers.append(pos[id(k)][0])
                    x += sub_w[id(k)]
                cx = (centers[0] + centers[-1]) / 2
            else:
                cx = left + sub_w[id(n)] / 2
            pos[id(n)] = (cx, margin + depth * (node_h + v_gap) + node_h / 2)

        place(self.root_node, max(margin, (view_w - total_w) / 2), 0)

        height = 2 * margin + (max_depth + 1) * node_h + max_depth * v_gap
        if self._fit_pending:
            self._fit_pending = False
            factor = min(view_w / (total_w + 2 * margin), view_h / height)
            target = max(self.MIN_ZOOM, min(1.0, z * factor * 0.97))
            if abs(target - z) > 0.01:
                self.zoom = target
                self._notify_zoom()
                self._render()  # draw again at the fitted zoom
                return

        for parent, child in edges:
            px, py = pos[id(parent)]
            cx, cy = pos[id(child)]
            c.create_line(
                px, py + node_h / 2, cx, cy - node_h / 2,
                fill=P("edge"), width=max(1.0, 1.5 * z),
            )
        for n in nodes:
            cx, cy = pos[id(n)]
            w = node_w[id(n)]
            fill_key, line_key = _KIND_COLORS.get(n.kind, _KIND_COLORS["nonterminal"])
            self._round_rect(
                c, cx - w / 2, cy - node_h / 2, cx + w / 2, cy + node_h / 2, 10 * z,
                fill=P(fill_key), outline=P(line_key), width=max(1.0, 1.6 * z),
            )
            c.create_text(cx, cy, text=n.label, fill=P("text"), font=font)

        c.configure(
            scrollregion=(0, 0, max(total_w + 2 * margin, view_w), max(height, view_h))
        )
        c.xview_moveto(0)
        c.yview_moveto(0)
