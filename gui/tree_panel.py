"""A tree viewer with two modes: a drawn diagram and an expandable outline.

Small trees read best as a diagram; a real program's tree is far easier to
explore as an outline you can expand and collapse.
"""
from __future__ import annotations

from tkinter import ttk
from typing import Optional

import customtkinter as ctk

from compiler.ast_nodes import TreeNode, count_nodes, tree_depth

from .theme import C, KIND_COLORS, P, style_treeview
from .tree_canvas import TreeCanvas

DIAGRAM_AUTO_LIMIT = 60  # bigger trees open as an outline
DIAGRAM_MAX_NODES = 1500
DIAGRAM_MAX_DEPTH = 150


class TreeOutline(ctk.CTkFrame):
    def __init__(self, master) -> None:
        super().__init__(master, fg_color=C("panel"), corner_radius=8)
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        style_treeview(self)
        self.tree = ttk.Treeview(self, show="tree", style="CV.Treeview", selectmode="browse")
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(6, 0), pady=6)
        bar = ctk.CTkScrollbar(self, command=self.tree.yview)
        bar.grid(row=0, column=1, sticky="ns", pady=6)
        self.tree.configure(yscrollcommand=bar.set)
        self.refresh_theme()

    def refresh_theme(self) -> None:
        style_treeview(self)
        for kind, (_fill, line) in KIND_COLORS.items():
            self.tree.tag_configure(kind, foreground=P(line))

    def clear(self) -> None:
        self.tree.delete(*self.tree.get_children())

    def set_tree(self, root: TreeNode) -> None:
        self.clear()
        stack = [("", root, 0)]
        while stack:
            parent, node, depth = stack.pop()
            iid = self.tree.insert(parent, "end", text=node.label, open=depth < 3, tags=(node.kind,))
            for child in reversed(node.children):
                stack.append((iid, child, depth + 1))

    def set_all_open(self, is_open: bool) -> None:
        stack = list(self.tree.get_children())
        while stack:
            iid = stack.pop()
            self.tree.item(iid, open=is_open)
            stack.extend(self.tree.get_children(iid))
        if not is_open:  # keep the root visible
            for iid in self.tree.get_children():
                self.tree.item(iid, open=True)


class TreePanel(ctk.CTkFrame):
    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.root: Optional[TreeNode] = None

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        head.grid_columnconfigure(1, weight=1)
        self.mode = ctk.CTkSegmentedButton(head, values=["Diagram", "Outline"], command=self._apply_mode)
        self.mode.grid(row=0, column=0, sticky="w")
        self.info = ctk.CTkLabel(head, text="", text_color=C("muted"), font=ctk.CTkFont(size=12))
        self.info.grid(row=0, column=1, sticky="w", padx=12)

        self.diagram_tools = ctk.CTkFrame(head, fg_color="transparent")
        self.zoom_label = ctk.CTkLabel(self.diagram_tools, text="100%", width=48)
        for text, width, cmd in (("−", 30, lambda: self._zoom(0.85)), ("+", 30, lambda: self._zoom(1.15))):
            btn = ctk.CTkButton(self.diagram_tools, text=text, width=width, command=cmd)
            if text == "−":
                btn.pack(side="left", padx=2)
                self.zoom_label.pack(side="left")
            else:
                btn.pack(side="left", padx=2)
        ctk.CTkButton(self.diagram_tools, text="Fit", width=42, command=lambda: self._zoom("fit")
                      ).pack(side="left", padx=(6, 0))
        ctk.CTkButton(self.diagram_tools, text="100%", width=50, command=lambda: self._zoom(None)
                      ).pack(side="left", padx=(4, 0))

        self.outline_tools = ctk.CTkFrame(head, fg_color="transparent")
        ctk.CTkButton(self.outline_tools, text="Expand all", width=84,
                      command=lambda: self.outline.set_all_open(True)).pack(side="left", padx=2)
        ctk.CTkButton(self.outline_tools, text="Collapse all", width=90,
                      command=lambda: self.outline.set_all_open(False)).pack(side="left", padx=2)

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)
        self.canvas = TreeCanvas(body)
        self.outline = TreeOutline(body)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.outline.grid(row=0, column=0, sticky="nsew")
        self.canvas.on_zoom = lambda z: self.zoom_label.configure(text=f"{round(z * 100)}%")
        self.mode.set("Diagram")
        self._apply_mode("Diagram")

    # ------------------------------------------------------------ public API
    def set_tree(self, root: TreeNode) -> None:
        self.root = root
        nodes, depth = count_nodes(root), tree_depth(root)
        self.info.configure(text=f"{nodes} nodes · depth {depth}")
        self.outline.set_tree(root)
        if nodes > DIAGRAM_MAX_NODES or depth > DIAGRAM_MAX_DEPTH:
            self.canvas.show_message(
                f"This tree has {nodes} nodes - too big to draw.\nSwitch to Outline to explore it."
            )
        else:
            self.canvas.set_tree(root)
        mode = "Diagram" if nodes <= DIAGRAM_AUTO_LIMIT else "Outline"
        self.mode.set(mode)
        self._apply_mode(mode)

    def show_message(self, text: str) -> None:
        self.root = None
        self.info.configure(text="")
        self.outline.clear()
        self.canvas.show_message(text)
        self.mode.set("Diagram")
        self._apply_mode("Diagram")

    def refresh_theme(self) -> None:
        self.canvas.refresh_theme()
        self.outline.refresh_theme()

    # -------------------------------------------------------------- internals
    def _apply_mode(self, mode: str) -> None:
        if mode == "Diagram":
            self.canvas.tkraise()
            self.outline_tools.grid_forget()
            self.diagram_tools.grid(row=0, column=2, sticky="e")
        else:
            self.outline.tkraise()
            self.diagram_tools.grid_forget()
            self.outline_tools.grid(row=0, column=2, sticky="e")

    def _zoom(self, action) -> None:
        if action == "fit":
            self.canvas.fit()
        elif action is None:
            self.canvas.set_zoom(1.0)
        else:
            self.canvas.set_zoom(self.canvas.zoom * action)
