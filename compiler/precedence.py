"""Operator precedence and associativity of the supported C++ subset (Lecture 7).

The table is generated from the parser's own level list, so it can never
disagree with the grammar the parser really uses.
"""
from __future__ import annotations

from dataclasses import dataclass

from .parser import ASSIGN_OPS, BINARY_LEVELS

_SYMBOL = {
    "OR": "||", "AND": "&&", "EQ": "==", "NEQ": "!=", "LT": "<", "GT": ">", "LE": "<=", "GE": ">=",
    "LSHIFT": "<<", "RSHIFT": ">>", "PLUS": "+", "MINUS": "-", "STAR": "*", "SLASH": "/",
    "PERCENT": "%", "ASSIGN": "=", "PLUS_ASSIGN": "+=", "MINUS_ASSIGN": "-=", "STAR_ASSIGN": "*=",
    "SLASH_ASSIGN": "/=", "PERCENT_ASSIGN": "%=",
}


@dataclass(frozen=True)
class PrecedenceRow:
    rank: int  # 1 = binds loosest, grows tighter
    operators: str
    associativity: str
    rule: str
    example: str


_EXAMPLES = {
    "assignment_expr": "a = b = c   means   a = (b = c)",
    "logical_or_expr": "a || b || c   means   (a || b) || c",
    "logical_and_expr": "a && b && c   means   (a && b) && c",
    "equality_expr": "a == b != c   means   (a == b) != c",
    "relational_expr": "a < b < c   means   (a < b) < c",
    "shift_expr": "cout << a << b   means   (cout << a) << b",
    "additive_expr": "10 - 4 - 3   means   (10 - 4) - 3",
    "multiplicative_expr": "a + b * c   means   a + (b * c)",
}


def precedence_rows() -> list[PrecedenceRow]:
    rows = [PrecedenceRow(
        1, "  ".join(_SYMBOL[t.name] for t in ASSIGN_OPS), "right to left", "assignment_expr",
        _EXAMPLES["assignment_expr"],
    )]
    for name, ops in BINARY_LEVELS:
        rows.append(PrecedenceRow(
            len(rows) + 1, "  ".join(_SYMBOL[t.name] for t in ops), "left to right", name,
            _EXAMPLES.get(name, ""),
        ))
    rows.append(PrecedenceRow(len(rows) + 1, "!  +  -  ++  --   (prefix)", "right to left", "unary_expr",
                              "- - a   means   -(-a)"))
    rows.append(PrecedenceRow(len(rows) + 1, "f(...)  a[i]  ++  --   (postfix)", "left to right",
                              "postfix_expr", "a[i]++   means   (a[i])++"))
    return rows


# --- the same idea, shown with real parse trees (Lecture 5 / 7) ---------------------------
AMBIGUOUS_EXPR = "E -> E + E | E - E | E * E | E / E | ( E ) | id | num"
LAYERED_EXPR = "E -> E + T | E - T | T\nT -> T * F | T / F | F\nF -> ( E ) | id | num"


def _expr_tokens(expr: str) -> list[str]:
    import re
    out: list[str] = []
    for part in re.findall(r"[A-Za-z_]\w*|\d+(?:\.\d+)?|[()+\-*/]", expr):
        if part[0].isdigit():
            out.append("num")
        elif part[0].isalpha() or part[0] == "_":
            out.append("id")
        else:
            out.append(part)
    return out


def precedence_demo(expr: str) -> str:
    """Parse `expr` with an ambiguous grammar and with the layered grammar."""
    from .grammar_lab import all_parse_trees, grouping, parse_grammar, tree_text

    toks = _expr_tokens(expr)
    if not toks:
        return "Type an arithmetic expression such as  x - 2 * y  to compare the two grammars."
    shown = " ".join(toks)
    lines = [f"Expression: {expr.strip()}", f"As terminals:  {shown}", ""]
    amb, _ = parse_grammar(AMBIGUOUS_EXPR, "words")
    lay, _ = parse_grammar(LAYERED_EXPR, "words")
    t1, _ = all_parse_trees(amb, toks, 8)
    t2, _ = all_parse_trees(lay, toks, 8)
    lines += ["1) AMBIGUOUS GRAMMAR  (one rule, no precedence)", "   " + AMBIGUOUS_EXPR, ""]
    if not t1:
        lines.append("   not a valid expression for this grammar.")
    else:
        verdict = f"{len(t1)} different parse trees - the grammar cannot tell which meaning you want." \
            if len(t1) > 1 else "exactly one parse tree."
        lines.append("   " + verdict)
        for i, t in enumerate(t1, 1):
            lines.append(f"   tree {i} reads it as   {grouping(t)}")
    lines += ["", "2) LAYERED GRAMMAR  (one non-terminal per precedence level - what this compiler's parser does)"]
    lines += ["   " + row for row in LAYERED_EXPR.splitlines()] + [""]
    if not t2:
        lines.append("   not a valid expression for this grammar.")
    else:
        lines.append("   exactly one parse tree." if len(t2) == 1 else f"   {len(t2)} parse trees.")
        lines.append(f"   it reads the expression as   {grouping(t2[0])}")
        lines += ["", tree_text(t2[0])]
    lines += ["", "Why it works: * and / live deeper in the grammar (T, F), so they are grouped first;",
              "the left-recursive rules (E → E + T) make + - * / group from the left: 10 - 4 - 3 = (10 - 4) - 3."]
    return "\n".join(lines)
