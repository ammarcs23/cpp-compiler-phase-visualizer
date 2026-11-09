"""One tree node class used for both the parse tree and the AST.

The GUI draws any tree of `TreeNode`s the same way: it only needs `label`,
`kind` (for colour) and `children`. AST nodes additionally carry a `type`
name ("BinaryOp", "FunctionDef" ...) so later phases (semantic analysis,
code generation) can dispatch on it.
"""
from __future__ import annotations

from typing import Iterator, Optional

from .tokens import Token

# `kind` decides the colour in the GUI:
#   parse tree: "nonterminal", "terminal"
#   AST:        "stmt", "operator", "ident", "literal"


class TreeNode:
    __slots__ = ("label", "kind", "children", "token", "type")

    def __init__(
        self,
        label: str,
        kind: str = "nonterminal",
        children: Optional[list["TreeNode"]] = None,
        token: Optional[Token] = None,
        type: Optional[str] = None,
    ) -> None:
        self.label = label
        self.kind = kind
        self.children: list[TreeNode] = children if children is not None else []
        self.token = token
        self.type = type

    def __repr__(self) -> str:
        return f"TreeNode({self.label!r}, {len(self.children)} children)"


def iter_nodes(node: TreeNode) -> Iterator[TreeNode]:
    """Pre-order traversal (iterative, so very deep trees are fine)."""
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.children))


def count_nodes(node: TreeNode) -> int:
    return sum(1 for _ in iter_nodes(node))


def tree_depth(node: TreeNode) -> int:
    best = 0
    stack = [(node, 1)]
    while stack:
        current, depth = stack.pop()
        best = max(best, depth)
        stack.extend((c, depth + 1) for c in current.children)
    return best


def sexpr(node: TreeNode) -> str:
    """Lisp-style rendering used by the tests: (+ 2 (* 3 4))."""
    if not node.children:
        return node.label
    return "(" + node.label + " " + " ".join(sexpr(c) for c in node.children) + ")"


def format_tree(node: TreeNode) -> str:
    """Plain-text tree drawing (used by the CLI mode)."""
    lines = [node.label]

    def walk(n: TreeNode, prefix: str) -> None:
        for i, kid in enumerate(n.children):
            last = i == len(n.children) - 1
            lines.append(prefix + ("└── " if last else "├── ") + kid.label)
            walk(kid, prefix + ("    " if last else "│   "))

    walk(node, "")
    return "\n".join(lines)
