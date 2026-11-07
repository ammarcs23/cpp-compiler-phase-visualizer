"""Tree node classes for the parse tree (concrete) and the AST (abstract).

Every node exposes the same tiny interface - `label`, `kind`, `children` -
so one generic tree renderer in the GUI can draw both kinds of tree.
"""
from __future__ import annotations

from typing import Iterator, Optional

from .tokens import Token


class Node:
    kind = "node"  # "nonterminal" | "terminal" | "operator" | "number"

    @property
    def label(self) -> str:
        raise NotImplementedError

    @property
    def children(self) -> list["Node"]:
        return []


# --------------------------------------------------------------- parse tree
class ParseNode(Node):
    """Node of the concrete syntax tree: grammar symbols and tokens."""

    def __init__(
        self,
        symbol: str,
        children: Optional[list[Node]] = None,
        token: Optional[Token] = None,
    ) -> None:
        self.symbol = symbol
        self.kids: list[Node] = children if children is not None else []
        self.token = token

    @property
    def kind(self) -> str:  # type: ignore[override]
        return "terminal" if self.token is not None else "nonterminal"

    @property
    def label(self) -> str:
        return self.symbol

    @property
    def children(self) -> list[Node]:
        return self.kids


# ---------------------------------------------------------------------- AST
class ASTNode(Node):
    def sexpr(self) -> str:
        """Lisp-style rendering, handy for tests: (+ 2 (* 3 4))."""
        raise NotImplementedError


class NumberLit(ASTNode):
    kind = "number"

    def __init__(self, token: Token) -> None:
        self.token = token
        self.value = token.value

    @property
    def label(self) -> str:
        return self.token.lexeme

    def sexpr(self) -> str:
        return self.token.lexeme


class UnaryOp(ASTNode):
    kind = "operator"

    def __init__(self, op: str, operand: ASTNode, token: Token) -> None:
        self.op = op
        self.operand = operand
        self.token = token

    @property
    def label(self) -> str:
        return f"unary {self.op}"

    @property
    def children(self) -> list[Node]:
        return [self.operand]

    def sexpr(self) -> str:
        name = "neg" if self.op == "-" else "pos"
        return f"({name} {self.operand.sexpr()})"


class BinaryOp(ASTNode):
    kind = "operator"

    def __init__(self, op: str, left: ASTNode, right: ASTNode, token: Token) -> None:
        self.op = op
        self.left = left
        self.right = right
        self.token = token

    @property
    def label(self) -> str:
        return self.op

    @property
    def children(self) -> list[Node]:
        return [self.left, self.right]

    def sexpr(self) -> str:
        return f"({self.op} {self.left.sexpr()} {self.right.sexpr()})"


# ------------------------------------------------------------------ helpers
def iter_nodes(node: Node) -> Iterator[Node]:
    """Pre-order traversal."""
    yield node
    for child in node.children:
        yield from iter_nodes(child)


def count_nodes(node: Node) -> int:
    return sum(1 for _ in iter_nodes(node))


def format_tree(node: Node) -> str:
    """Plain-text tree drawing (used by the CLI mode)."""
    lines = [node.label]

    def walk(n: Node, prefix: str) -> None:
        kids = n.children
        for i, kid in enumerate(kids):
            last = i == len(kids) - 1
            lines.append(prefix + ("└── " if last else "├── ") + kid.label)
            walk(kid, prefix + ("    " if last else "│   "))

    walk(node, "")
    return "\n".join(lines)
