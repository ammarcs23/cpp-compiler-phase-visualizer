"""Leftmost and rightmost derivations, read off a parse tree.

A derivation starts with the start symbol and, in every step, rewrites ONE
non-terminal using one production until only terminals are left. A leftmost
derivation always rewrites the leftmost non-terminal, a rightmost derivation
the rightmost one. Both derivations of a tree build the same tree (Lecture 5).
"""
from __future__ import annotations

from dataclasses import dataclass

from .ast_nodes import TreeNode

EPS = "ε"
MAX_STEPS = 2500
MAX_FORM_CHARS = 260


@dataclass(frozen=True)
class DerivStep:
    step: int
    rule: str  # "A → X Y Z"  ("" for the start symbol)
    form: str  # the sentential form after this step (clipped if very long)


@dataclass
class Derivation:
    mode: str  # "left" | "right"
    steps: list[DerivStep]
    truncated: bool


def _is_nt(node: TreeNode) -> bool:
    return node.kind == "nonterminal"


def _clip_form(labels: list[str], focus: int) -> str:
    text = " ".join(labels)
    if len(text) <= MAX_FORM_CHARS:
        return text
    before = " ".join(labels[:focus])
    start = max(0, len(before) - MAX_FORM_CHARS // 2)
    chunk = text[start : start + MAX_FORM_CHARS]
    return ("… " if start else "") + chunk + " …"


def derive(root: TreeNode, mode: str = "left", limit: int = MAX_STEPS) -> Derivation:
    """Derivation of the string below `root` ('left' = leftmost, 'right' = rightmost)."""
    form: list[TreeNode] = [root]
    steps = [DerivStep(0, "", _clip_form([root.label], 0))]
    truncated = False
    while True:
        indexes = [i for i, n in enumerate(form) if _is_nt(n)]
        if not indexes:
            break
        if len(steps) > limit:
            truncated = True
            break
        i = indexes[0] if mode == "left" else indexes[-1]
        node = form[i]
        kids = node.children
        visible = [k for k in kids if k.label != EPS]
        rule = f"{node.label} → " + (" ".join(k.label for k in kids) if kids else EPS)
        form[i : i + 1] = visible
        steps.append(DerivStep(len(steps), rule, _clip_form([n.label for n in form], i)))
    return Derivation(mode, steps, truncated)


_STATEMENT_NODES = {
    "declaration", "expression_statement", "return_statement", "if_statement", "while_statement",
    "for_statement", "do_while_statement", "include_directive", "using_directive",
    "function_definition", "function_declaration",
}


def _first_token_line(node: TreeNode) -> int:
    stack = [node]
    while stack:
        cur = stack.pop()
        if cur.token is not None:
            return cur.token.line
        stack.extend(reversed(cur.children))
    return 0


def _source_text(node: TreeNode, limit: int = 46) -> str:
    parts: list[str] = []
    stack = [node]
    while stack and sum(len(p) + 1 for p in parts) < limit + 20:
        cur = stack.pop()
        if cur.token is not None:
            parts.append(cur.token.lexeme)
        stack.extend(reversed(cur.children))
    text = " ".join(parts)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def derivation_roots(parse_tree: TreeNode, limit: int = 80) -> list[tuple[str, TreeNode]]:
    """Subtrees worth deriving on their own: every statement-like node, plus the whole program."""
    roots: list[tuple[str, TreeNode]] = []
    stack = [parse_tree]
    while stack and len(roots) < limit:
        node = stack.pop()
        if node.label in _STATEMENT_NODES and node is not parse_tree:
            roots.append((f"line {_first_token_line(node)}: {_source_text(node)}", node))
        stack.extend(reversed(node.children))
    # a function is big; put the small statements first and whole program last
    roots.sort(key=lambda item: (item[1].label in ("function_definition", "function_declaration"),))
    roots.append(("whole program (long)", parse_tree))
    return roots
