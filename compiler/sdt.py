"""Syntax-directed definitions (SDD) and syntax-directed translation (SDT), made visible.

Two small, classic examples that show the ideas with every step:

* an arithmetic-expression SDD  -  `3 + 4 * 2`  ->  annotated parse tree, the order the
  attributes are evaluated in, the dependency graph, the postfix translation and the value;
* a declaration-list SDD        -  `int a, b, c`  ->  an *inherited* attribute (the type)
  flowing down from `int` to every name.

`run_sdt` also runs the same translation as an SDT (a scheme with actions embedded in the
productions): top-down with a predictive parser, and bottom-up with a value stack.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from .semantic import DNode, fmt_value

# ----------------------------------------------------------------- the definitions
# (no, production, semantic rules, stack action used by a bottom-up parser)
EXPR_SDD: list[tuple[int, str, str, str]] = [
    (1, "E → E1 + T", "E.val = E1.val + T.val ;  E.post = E1.post || T.post || '+'", "val[top-2] = val[top-2] + val[top]"),
    (2, "E → E1 - T", "E.val = E1.val - T.val ;  E.post = E1.post || T.post || '-'", "val[top-2] = val[top-2] - val[top]"),
    (3, "E → T", "E.val = T.val ;  E.post = T.post", "(nothing: the value is already on top)"),
    (4, "T → T1 * F", "T.val = T1.val * F.val ;  T.post = T1.post || F.post || '*'", "val[top-2] = val[top-2] * val[top]"),
    (5, "T → T1 / F", "T.val = T1.val / F.val ;  T.post = T1.post || F.post || '/'", "val[top-2] = val[top-2] / val[top]"),
    (6, "T → F", "T.val = F.val ;  T.post = F.post", "(nothing)"),
    (7, "F → ( E )", "F.val = E.val ;  F.post = E.post", "val[top-2] = val[top-1]"),
    (8, "F → num", "F.val = num.lexval ;  F.post = num.lexval", "(nothing: num.lexval is the value)"),
]
_RULE_OF = {text: row for row in EXPR_SDD for text in [row[1].replace("E1", "E").replace("T1", "T")]}

SCHEME_TOPDOWN = """\
E → T R
R → + T { print('+') } R
  | - T { print('-') } R
  | ε
T → F S
S → * F { print('*') } S
  | / F { print('/') } S
  | ε
F → ( E )
  | num { print(num.lexval) }"""

SCHEME_BOTTOMUP = """\
E → E1 + T   { val[top-2] = val[top-2] + val[top] }
E → E1 - T   { val[top-2] = val[top-2] - val[top] }
E → T
T → T1 * F   { val[top-2] = val[top-2] * val[top] }
T → T1 / F   { val[top-2] = val[top-2] / val[top] }
T → F
F → ( E )    { val[top-2] = val[top-1] }
F → num"""

NOTATION = """\
SDD vs SDT
  A syntax-directed DEFINITION (SDD, also called an attribute grammar) attaches attributes to the
  grammar symbols and a semantic rule to every production:   E → E1 + T    E.val = E1.val + T.val
  It says WHAT is computed. It does not say when.
  A syntax-directed TRANSLATION SCHEME (SDT) puts program fragments, the semantic actions,
  inside the production body, in braces:   R → + T { print('+') } R
  It says WHEN each action runs: exactly when the parser reaches that point.

Syntax of an SDT
  A → X1 { action1 } X2 { action2 } ... Xn { actionn }
  - the braces { } hold ordinary code; the position of the braces is the moment it runs;
  - an action may use the attributes of the symbols to its LEFT in the same production;
  - an action at the very END of a production is a "postfix SDT": it fits bottom-up (LR) parsing,
    because it runs when the parser reduces by that production.

Attributes
  Synthesized  A.s is computed from the attributes of A's CHILDREN.   Information flows UP.
               Example: E.val = E1.val + T.val.
  Inherited    B.i is computed from A (the parent) or from B's LEFT siblings.   Flows DOWN or ACROSS.
               Example: L.inh = T.type in  D → T L.

Two classes you can evaluate in one pass
  S-attributed  only synthesized attributes. Evaluated bottom-up, in the same pass as LR parsing.
  L-attributed  inherited attributes may depend only on the parent and on siblings to the LEFT.
                Evaluated top-down (or during a depth-first walk), in the same pass as LL parsing.

Annotated (decorated) parse tree
  A parse tree whose nodes show their attribute values. The order of evaluation follows the
  dependency graph: an attribute can be computed only after every attribute it depends on.
"""


@dataclass
class EvalStep:
    no: int
    kind: str  # "synthesized" | "inherited"
    node: str
    rule: str
    equation: str
    result: str


@dataclass
class TraceRow:
    no: int
    event: str
    detail: str
    state: str


@dataclass
class SdtResult:
    ok: bool
    error: str = ""
    expr: str = ""
    tokens: list[str] = field(default_factory=list)
    tree: Optional[DNode] = None
    steps: list[EvalStep] = field(default_factory=list)
    deps: list[str] = field(default_factory=list)
    postfix: str = ""
    value: object = None
    type: str = ""
    topdown: list[TraceRow] = field(default_factory=list)
    bottomup: list[TraceRow] = field(default_factory=list)


class SdtError(Exception):
    pass


_TOKEN = re.compile(r"\s*(\d+\.\d+|\d+|[()+\-*/])")


def _scan(text: str) -> list[str]:
    toks: list[str] = []
    pos = 0
    text = text.strip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            raise SdtError(f"Unexpected character '{text[pos:].lstrip()[0]}'. Use numbers, + - * / and ( ).")
        toks.append(m.group(1))
        pos = m.end()
        while pos < len(text) and text[pos].isspace():
            pos += 1
    if not toks:
        raise SdtError("Type an expression such as  3 + 4 * 2")
    return toks


def _num(tok: str):
    return float(tok) if "." in tok else int(tok)


def _typ(v) -> str:
    return "double" if isinstance(v, float) else "int"


# ---------------------------------------------------------- annotated parse tree
class _Builder:
    """Recursive-descent for the left-recursive SDD; each reduction fills in the attributes."""

    def __init__(self, toks: list[str]) -> None:
        self.toks = toks
        self.i = 0
        self.steps: list[EvalStep] = []
        self.deps: list[str] = []

    def peek(self) -> Optional[str]:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self) -> str:
        tok = self.toks[self.i]
        self.i += 1
        return tok

    def leaf(self, tok: str) -> DNode:
        d = DNode(tok, "terminal")
        if tok[0].isdigit():
            d.label = "num"
            d.attrs["lexval"] = tok
        return d

    def reduce(self, prod: str, kids: list[DNode]) -> DNode:
        """Create the parent node for `prod` and evaluate its semantic rules (post-order)."""
        head = prod.split(" → ")[0]
        node = DNode(head, "nonterminal", kids)
        row = _RULE_OF[prod]
        no = row[0]
        vals = [k for k in kids if k.label in ("E", "T", "F")]
        if no in (1, 2, 4, 5):
            a, b = vals
            op = {1: "+", 2: "-", 4: "*", 5: "/"}[no]
            if op == "/" and b.value == 0:
                raise SdtError("Division by zero in the expression")
            if op == "+":
                v = a.value + b.value
            elif op == "-":
                v = a.value - b.value
            elif op == "*":
                v = a.value * b.value
            else:
                v = int(a.value / b.value) if isinstance(a.value, int) and isinstance(b.value, int) else a.value / b.value
            node.value = v
            post = f"{a.attrs['post']} {b.attrs['post']} {op}"
            eq = f"{head}.val = {fmt_value(a.value)} {op} {fmt_value(b.value)} = {fmt_value(v)}"
        elif no in (3, 6):
            node.value = vals[0].value
            post = vals[0].attrs["post"]
            eq = f"{head}.val = {vals[0].label}.val = {fmt_value(node.value)}"
        elif no == 7:
            node.value = vals[0].value
            post = vals[0].attrs["post"]
            eq = f"F.val = E.val = {fmt_value(node.value)}"
        else:  # F → num
            lex = kids[0].attrs["lexval"]
            node.value = _num(lex)
            post = lex
            eq = f"F.val = num.lexval = {lex}"
        node.type = _typ(node.value)
        node.attrs = {"val": fmt_value(node.value), "type": node.type, "post": post}
        self.steps.append(EvalStep(len(self.steps) + 1, "synthesized", head, prod, row[2].split(" ;")[0], eq))
        for k in kids:
            if k.kind == "nonterminal":
                self.deps.append(f"{k.label}.val  →  {head}.val      (rule {no}: {prod})")
            elif k.attrs.get("lexval"):
                self.deps.append(f"num.lexval  →  {head}.val      (rule {no}: {prod})")
        return node

    # grammar:  E → E + T | E - T | T      T → T * F | T / F | F      F → ( E ) | num
    def E(self) -> DNode:
        node = self.reduce("E → T", [self.T()])
        while self.peek() in ("+", "-"):
            op = self.take()
            t = self.T()
            node = self.reduce(f"E → E {op} T", [node, self.leaf(op), t])
        return node

    def T(self) -> DNode:
        node = self.reduce("T → F", [self.F()])
        while self.peek() in ("*", "/"):
            op = self.take()
            f = self.F()
            node = self.reduce(f"T → T {op} F", [node, self.leaf(op), f])
        return node

    def F(self) -> DNode:
        tok = self.peek()
        if tok is None:
            raise SdtError("The expression ends too early: a number or '(' was expected")
        if tok == "(":
            lp = self.leaf(self.take())
            e = self.E()
            if self.peek() != ")":
                raise SdtError("A ')' is missing")
            rp = self.leaf(self.take())
            return self.reduce("F → ( E )", [lp, e, rp])
        if tok[0].isdigit():
            return self.reduce("F → num", [self.leaf(self.take())])
        raise SdtError(f"Unexpected '{tok}': a number or '(' was expected")


# ------------------------------------------------------------------ the two traces
def _topdown_trace(toks: list[str]) -> tuple[list[TraceRow], str]:
    """Run the L-attributed scheme with a predictive parser; the actions print the postfix form."""
    rows: list[TraceRow] = []
    out: list[str] = []
    pos = [0]

    def log(event: str, detail: str) -> None:
        rows.append(TraceRow(len(rows) + 1, event, detail, " ".join(out)))

    def peek() -> Optional[str]:
        return toks[pos[0]] if pos[0] < len(toks) else None

    def match(tok: str) -> None:
        log("match", f"'{tok}'")
        pos[0] += 1

    def E() -> None:
        log("expand", "E → T R")
        T()
        R()

    def R() -> None:
        t = peek()
        if t in ("+", "-"):
            log("expand", f"R → {t} T {{ print('{t}') }} R")
            match(t)
            T()
            out.append(t)
            log("action", f"print('{t}')")
            R()
        else:
            log("expand", "R → ε")

    def T() -> None:
        log("expand", "T → F S")
        F()
        S()

    def S() -> None:
        t = peek()
        if t in ("*", "/"):
            log("expand", f"S → {t} F {{ print('{t}') }} S")
            match(t)
            F()
            out.append(t)
            log("action", f"print('{t}')")
            S()
        else:
            log("expand", "S → ε")

    def F() -> None:
        t = peek()
        if t == "(":
            log("expand", "F → ( E )")
            match("(")
            E()
            match(")")
        else:
            log("expand", "F → num { print(num.lexval) }")
            match(t)  # type: ignore[arg-type]
            out.append(t)  # type: ignore[arg-type]
            log("action", f"print({t})")

    E()
    return rows, " ".join(out)


def _bottomup_trace(tree: DNode) -> list[TraceRow]:
    """LR parsing = a post-order walk of the parse tree: leaves are shifted, nodes are reduced."""
    rows: list[TraceRow] = []
    stack: list[tuple[str, object]] = []

    def shown() -> str:
        return "  ".join(f"{s}({fmt_value(v)})" if v is not None else s for s, v in stack)

    def walk(node: DNode, prod_of: dict[int, str]) -> None:
        if node.kind == "terminal":
            tok = node.attrs.get("lexval", node.label)
            stack.append((node.label if node.label == "num" else tok, _num(tok) if node.label == "num" else None))
            rows.append(TraceRow(len(rows) + 1, "shift", tok, shown()))
            return
        for k in node.children:
            walk(k, prod_of)
        prod = prod_of[id(node)]
        n = len(node.children)
        del stack[len(stack) - n:]
        stack.append((node.label, node.value))
        row = _RULE_OF[prod]
        rows.append(TraceRow(len(rows) + 1, "reduce", f"{prod}   {{ {row[3]} }}", shown()))

    prods = _productions(tree)
    walk(tree, prods)
    return rows


def _productions(tree: DNode) -> dict[int, str]:
    """Rebuild the production text of every nonterminal node from its children."""
    out: dict[int, str] = {}
    stack = [tree]
    while stack:
        n = stack.pop()
        if n.kind == "nonterminal":
            out[id(n)] = f"{n.label} → " + " ".join(k.label for k in n.children)
            stack.extend(n.children)
    return out


def run_sdt(expr: str) -> SdtResult:
    """Parse `expr` with the expression SDD and return everything the GUI shows."""
    res = SdtResult(ok=False, expr=expr)
    try:
        toks = _scan(expr)
        builder = _Builder(toks)
        tree = builder.E()
        if builder.peek() is not None:
            raise SdtError(f"Unexpected '{builder.peek()}' after a complete expression")
    except SdtError as exc:
        res.error = str(exc)
        return res
    res.ok = True
    res.tokens = toks
    res.tree = tree
    res.steps = builder.steps
    res.deps = builder.deps
    res.value = tree.value
    res.type = tree.type
    res.postfix = tree.attrs["post"]
    res.topdown, _post = _topdown_trace(toks)
    res.bottomup = _bottomup_trace(tree)
    return res


# ------------------------------------------------- inherited attribute: declarations
DECL_SDD: list[tuple[str, str, str]] = [
    ("D → T L", "L.inh = T.type", "inherited"),
    ("T → int | float | double | char | bool", "T.type = int | float | double | char | bool", "synthesized"),
    ("L → L1 , id", "L1.inh = L.inh ;  addtype(id.entry, L.inh)", "inherited"),
    ("L → id", "addtype(id.entry, L.inh)", "inherited"),
]

_DECL_TYPES = ("int", "float", "double", "char", "bool", "string", "long", "short")


@dataclass
class DeclResult:
    ok: bool
    error: str = ""
    tree: Optional[DNode] = None
    steps: list[EvalStep] = field(default_factory=list)
    table: list[tuple[str, str]] = field(default_factory=list)  # (name, type) in insertion order


def run_decl(text: str) -> DeclResult:
    """`int a, b, c`  ->  annotated tree showing the inherited attribute L.inh."""
    words = re.findall(r"[A-Za-z_]\w*|[,;]", text.replace("\n", " "))
    if not words or words[-1] == ";":
        words = words[:-1]
    if not words:
        return DeclResult(False, "Type a declaration such as  int a, b, c")
    if words[0] not in _DECL_TYPES:
        return DeclResult(False, f"A declaration starts with a type ({', '.join(_DECL_TYPES[:5])} ...), not '{words[0]}'")
    names: list[str] = []
    expect_name = True
    for w in words[1:]:
        if expect_name:
            if w in (",", ";") or w in _DECL_TYPES:
                return DeclResult(False, f"A name was expected here, but found '{w}'")
            names.append(w)
            expect_name = False
        else:
            if w != ",":
                return DeclResult(False, f"A ',' was expected between names, but found '{w}'")
            expect_name = True
    if expect_name or not names:
        return DeclResult(False, "A name is missing after the last ','")

    ty = words[0]
    t_node = DNode("T", "nonterminal", [DNode(ty, "terminal")])
    t_node.attrs = {"type": ty}
    steps = [EvalStep(1, "synthesized", "T", f"T → {ty}", "T.type = " + ty, f"T.type = {ty}")]

    # build L bottom-up (L → L1 , id), then evaluate inherited attributes top-down
    l_node: Optional[DNode] = None
    for i, name in enumerate(names):
        idn = DNode("id", "terminal")
        idn.attrs = {"name": name}
        if l_node is None:
            l_node = DNode("L", "nonterminal", [idn])
        else:
            l_node = DNode("L", "nonterminal", [l_node, DNode(",", "terminal"), idn])
    root = DNode("D", "nonterminal", [t_node, l_node])  # type: ignore[list-item]
    l_node.attrs["inh"] = ty  # type: ignore[union-attr]
    steps.append(EvalStep(2, "inherited", "L", "D → T L", "L.inh = T.type", f"L.inh = {ty}"))
    walk_order: list[DNode] = []

    def descend(node: DNode) -> None:
        walk_order.append(node)
        if len(node.children) == 3:
            node.children[0].attrs["inh"] = ty
            descend(node.children[0])

    descend(l_node)  # type: ignore[arg-type]
    for node in walk_order[1:]:
        steps.append(EvalStep(len(steps) + 1, "inherited", "L1", "L → L1 , id", "L1.inh = L.inh", f"L1.inh = {ty}"))
    table: list[tuple[str, str]] = []
    for node in walk_order:  # top-down: the LAST name is reached first
        idn = node.children[-1]
        steps.append(EvalStep(len(steps) + 1, "inherited", "id", "L → L1 , id" if len(node.children) == 3 else "L → id",
                              "addtype(id.entry, L.inh)", f"addtype({idn.attrs['name']}, {ty})"))
        table.append((idn.attrs["name"], ty))
    return DeclResult(True, "", root, steps, table)
