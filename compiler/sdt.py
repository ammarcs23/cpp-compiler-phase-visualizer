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
  An attribute can stand for any reasonable property of a program: a character string, a number, a type,
  a memory location ... Each attribute has a domain of values (integer, float, character, string, expression).
  Synthesized  A.s is computed from the attributes of A's CHILDREN.   Information flows UP.
               Example: E.val = E1.val + T.val.
               Take  S → A B C :  if S takes its value from A, B and C, S.val is synthesized.
               A synthesized attribute never takes a value from its parent or from a sibling.
  Inherited    B.i is computed from A (the parent) or from B's LEFT siblings.   Flows DOWN or ACROSS.
               Example: L.inh = T.type in  D → T L.
               In the lecture's  S → A B C  the slide lets A read S, B and C, and B read S, A and C. That is the
               general inherited attribute; the L-attributed form below keeps only the parent and LEFT siblings,
               so one left-to-right pass is enough.

Translation scheme (from the lecture)
  A syntax-directed translation scheme is a context-free grammar whose productions carry semantic actions.
  It fixes the ORDER in which the semantic rules run: the braces sit at the exact place in the right-hand
  side where the action must be executed.
  Parsed top-down and left to right, an action runs when the parser reaches its position; parsed bottom-up,
  the actions of a production run when the parser REDUCES by it.
  Implementation: add code to the parser that computes and propagates the attribute values.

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


# ====================================================================== the examples of the lecture slides
@dataclass
class ExampleResult:
    ok: bool
    error: str = ""
    tree: Optional[DNode] = None
    steps: list[EvalStep] = field(default_factory=list)
    summary: str = ""
    note: str = ""


SLIDE_EXAMPLES: dict[str, dict] = {
    "calc": {
        "title": "Desk calculator  (Example SDD)",
        "default": "2 * (3 + 4) + 5",
        "hint": "numbers, + * and ( )",
        "sdd": [("L → E $", "L.val = E.val"), ("E → E1 + T", "E.val = E1.val + T.val"), ("E → T", "E.val = T.val"),
                ("T → T1 * F", "T.val = T1.val × F.val"), ("T → F", "T.val = F.val"), ("F → ( E )", "F.val = E.val"),
                ("F → digit", "F.val = digit.lexval")],
    },
    "ambig": {
        "title": "SDT with  I → I digit  (E → E + E | E * E)",
        "default": "23*5+4",
        "hint": "digits, + * and ( ).  The slide uses 23*5+4 = 119",
        "sdd": [("S → E $", "{ print(E.VAL) }"), ("E → E1 + E2", "{ E.VAL := E1.VAL + E2.VAL }"),
                ("E → E1 * E2", "{ E.VAL := E1.VAL * E2.VAL }"), ("E → ( E1 )", "{ E.VAL := E1.VAL }"),
                ("E → I", "{ E.VAL := I.VAL }"), ("I → I1 digit", "{ I.VAL := 10 * I1.VAL + LEXVAL }"),
                ("I → digit", "{ I.VAL := LEXVAL }")],
    },
    "postfix": {
        "title": "Infix to postfix  (SDD)",
        "default": "1-2+3",
        "hint": "single digits with + and -.  The slide uses 12-3+",
        "sdd": [("E → E1 + T", "E.x = E1.x || T.x || '+'"), ("E → E1 - T", "E.x = E1.x || T.x || '-'"),
                ("E → T", "E.x = T.x"), ("T → 0 | 1 | ... | 9", "T.x = '0' | '1' | ... | '9'")],
    },
    "hash": {
        "title": "Grammar with # and &  (Example)",
        "default": "5#3&4",
        "hint": "numbers joined with # and &.  The slide uses 5#3&4",
        "sdd": [("S → S1 # A", "S.val = S1.val * A.val"), ("S → A", "S.val = A.val"),
                ("A → A1 & B", "A.val = A1.val + B.val"), ("A → B", "A.val = B.val"), ("B → id", "B.val = id.lexval")],
    },
}


class _Ex:
    """Helper: build nodes and record every attribute evaluation."""

    def __init__(self) -> None:
        self.steps: list[EvalStep] = []

    def leaf(self, label: str, **attrs: str) -> DNode:
        d = DNode(label, "terminal")
        d.attrs = dict(attrs)
        return d

    def node(self, prod: str, kids: list[DNode], attrs: dict, rule: str, eq: str, kind: str = "synthesized") -> DNode:
        head = prod.split(" → ")[0]
        n = DNode(head, "nonterminal", kids)
        n.attrs = {k: str(v) for k, v in attrs.items()}
        n.value = next(iter(attrs.values()), None)
        self.steps.append(EvalStep(len(self.steps) + 1, kind, head, prod, rule, eq))
        return n


def _tokens(text: str, pattern: str, hint: str) -> list[str]:
    toks, pos, text = [], 0, text.strip()
    rx = re.compile(pattern)
    while pos < len(text):
        m = rx.match(text, pos)
        if not m:
            raise SdtError(f"Unexpected '{text[pos:].lstrip()[0]}'. {hint}")
        toks.append(m.group(1))
        pos = m.end()
        while pos < len(text) and text[pos].isspace():
            pos += 1
    if not toks:
        raise SdtError("Type an input first")
    return toks


def _ex_calc(text: str) -> ExampleResult:
    toks = _tokens(text, r"\s*(\d+|[()+*])", "Use numbers, + * and ( ).")
    ex, i = _Ex(), [0]
    peek = lambda: toks[i[0]] if i[0] < len(toks) else None  # noqa: E731

    def take() -> str:
        i[0] += 1
        return toks[i[0] - 1]

    def F() -> DNode:
        t = peek()
        if t == "(":
            lp = ex.leaf(take())
            e = E()
            if peek() != ")":
                raise SdtError("A ')' is missing")
            rp = ex.leaf(take())
            v = e.attrs["val"]
            return ex.node("F → ( E )", [lp, e, rp], {"val": v}, "F.val = E.val", f"F.val = E.val = {v}")
        if t is not None and t.isdigit():
            d = ex.leaf("digit", lexval=take())
            return ex.node("F → digit", [d], {"val": d.attrs["lexval"]}, "F.val = digit.lexval",
                           f"F.val = digit.lexval = {d.attrs['lexval']}")
        raise SdtError("A number or '(' was expected" + (f", found '{t}'" if t else " but the input ended"))

    def T() -> DNode:
        f = F()
        node = ex.node("T → F", [f], {"val": f.attrs["val"]}, "T.val = F.val", f"T.val = F.val = {f.attrs['val']}")
        while peek() == "*":
            star = ex.leaf(take())
            f = F()
            v = int(node.attrs["val"]) * int(f.attrs["val"])
            node = ex.node("T → T1 * F", [node, star, f], {"val": v}, "T.val = T1.val × F.val",
                           f"T.val = {node.attrs['val']} × {f.attrs['val']} = {v}")
        return node

    def E() -> DNode:
        t = T()
        node = ex.node("E → T", [t], {"val": t.attrs["val"]}, "E.val = T.val", f"E.val = T.val = {t.attrs['val']}")
        while peek() == "+":
            plus = ex.leaf(take())
            t = T()
            v = int(node.attrs["val"]) + int(t.attrs["val"])
            node = ex.node("E → E1 + T", [node, plus, t], {"val": v}, "E.val = E1.val + T.val",
                           f"E.val = {node.attrs['val']} + {t.attrs['val']} = {v}")
        return node

    e = E()
    if peek() is not None:
        raise SdtError(f"Unexpected '{peek()}' after a complete expression")
    root = ex.node("L → E $", [e, ex.leaf("$")], {"val": e.attrs["val"]}, "L.val = E.val", f"L.val = E.val = {e.attrs['val']}")
    return ExampleResult(True, "", root, ex.steps, f"L.val = {root.attrs['val']}")


def _ex_ambig(text: str) -> ExampleResult:
    toks = _tokens(text, r"\s*(\d|[()+*])", "Use digits, + * and ( ).")
    ex, i = _Ex(), [0]
    peek = lambda: toks[i[0]] if i[0] < len(toks) else None  # noqa: E731

    def take() -> str:
        i[0] += 1
        return toks[i[0] - 1]

    def number() -> DNode:
        d = ex.leaf("digit", LEXVAL=take())
        node = ex.node("I → digit", [d], {"I.VAL": d.attrs["LEXVAL"]}, "I.VAL := LEXVAL", f"I.VAL = LEXVAL = {d.attrs['LEXVAL']}")
        while peek() is not None and peek().isdigit():  # type: ignore[union-attr]
            d = ex.leaf("digit", LEXVAL=take())
            v = 10 * int(node.attrs["I.VAL"]) + int(d.attrs["LEXVAL"])
            node = ex.node("I → I1 digit", [node, d], {"I.VAL": v}, "I.VAL := 10 * I1.VAL + LEXVAL",
                           f"I.VAL = 10 * {node.attrs['I.VAL']} + {d.attrs['LEXVAL']} = {v}")
        return node

    def primary() -> DNode:
        t = peek()
        if t == "(":
            lp = ex.leaf(take())
            e = expr(1)
            if peek() != ")":
                raise SdtError("A ')' is missing")
            rp = ex.leaf(take())
            return ex.node("E → ( E1 )", [lp, e, rp], {"E.VAL": e.attrs["E.VAL"]}, "E.VAL := E1.VAL",
                           f"E.VAL = E1.VAL = {e.attrs['E.VAL']}")
        if t is not None and t.isdigit():
            n = number()
            return ex.node("E → I", [n], {"E.VAL": n.attrs["I.VAL"]}, "E.VAL := I.VAL", f"E.VAL = I.VAL = {n.attrs['I.VAL']}")
        raise SdtError("A digit or '(' was expected" + (f", found '{t}'" if t else " but the input ended"))

    def expr(minp: int) -> DNode:
        left = primary()
        while peek() in ("+", "*") and {"+": 1, "*": 2}[peek()] >= minp:  # type: ignore[index]
            op = take()
            p = {"+": 1, "*": 2}[op]
            right = expr(p + 1)
            a, b = int(left.attrs["E.VAL"]), int(right.attrs["E.VAL"])
            v = a + b if op == "+" else a * b
            left = ex.node(f"E → E1 {op} E2", [left, ex.leaf(op), right], {"E.VAL": v},
                           f"E.VAL := E1.VAL {op} E2.VAL", f"E.VAL = {a} {op} {b} = {v}")
        return left

    e = expr(1)
    if peek() is not None:
        raise SdtError(f"Unexpected '{peek()}' after a complete expression")
    root = ex.node("S → E $", [e, ex.leaf("$")], {"S.VAL": e.attrs["E.VAL"]}, "{ print(E.VAL) }",
                   f"print({e.attrs['E.VAL']})   → the translation prints {e.attrs['E.VAL']}")
    return ExampleResult(True, "", root, ex.steps, f"prints {e.attrs['E.VAL']}",
                         "The grammar E → E + E | E * E is ambiguous; the parser here gives * a higher precedence than +, "
                         "so 23*5+4 is (23*5)+4 = 119, the tree of the slide.")


def _ex_postfix(text: str) -> ExampleResult:
    toks = _tokens(text, r"\s*(\d|[+\-])", "Use single digits with + and -.")
    ex = _Ex()

    def term(t: str) -> DNode:
        if not t.isdigit():
            raise SdtError(f"A digit was expected, found '{t}'")
        d = ex.leaf(t)
        return ex.node(f"T → {t}", [d], {"x": t}, f"T.x = '{t}'", f"T.x = '{t}'")

    t0 = term(toks[0])
    node = ex.node("E → T", [t0], {"x": t0.attrs["x"]}, "E.x = T.x", f"E.x = T.x = {t0.attrs['x']}")
    k = 1
    while k < len(toks):
        op = toks[k]
        if op not in "+-" or k + 1 >= len(toks):
            raise SdtError("An operator + or - followed by a digit was expected")
        t = term(toks[k + 1])
        x = node.attrs["x"] + t.attrs["x"] + op
        node = ex.node(f"E → E1 {op} T", [node, ex.leaf(op), t], {"x": x}, f"E.x = E1.x || T.x || '{op}'",
                       f"E.x = {node.attrs['x']} || {t.attrs['x']} || '{op}' = {x}")
        k += 2
    return ExampleResult(True, "", node, ex.steps, f"postfix = {node.attrs['x']}")


def _ex_hash(text: str) -> ExampleResult:
    toks = _tokens(text, r"\s*(\d+|[#&])", "Use numbers joined with # and &.")
    ex, i = _Ex(), [0]
    peek = lambda: toks[i[0]] if i[0] < len(toks) else None  # noqa: E731

    def take() -> str:
        i[0] += 1
        return toks[i[0] - 1]

    def B() -> DNode:
        t = peek()
        if t is None or not t.isdigit():
            raise SdtError("A number was expected" + (f", found '{t}'" if t else " but the input ended"))
        d = ex.leaf("id", lexval=take())
        return ex.node("B → id", [d], {"val": d.attrs["lexval"]}, "B.val = id.lexval", f"B.val = id.lexval = {d.attrs['lexval']}")

    def A() -> DNode:
        b = B()
        node = ex.node("A → B", [b], {"val": b.attrs["val"]}, "A.val = B.val", f"A.val = B.val = {b.attrs['val']}")
        while peek() == "&":
            amp = ex.leaf(take())
            b = B()
            v = int(node.attrs["val"]) + int(b.attrs["val"])
            node = ex.node("A → A1 & B", [node, amp, b], {"val": v}, "A.val = A1.val + B.val",
                           f"A.val = {node.attrs['val']} + {b.attrs['val']} = {v}")
        return node

    a = A()
    node = ex.node("S → A", [a], {"val": a.attrs["val"]}, "S.val = A.val", f"S.val = A.val = {a.attrs['val']}")
    while peek() == "#":
        h = ex.leaf(take())
        a = A()
        v = int(node.attrs["val"]) * int(a.attrs["val"])
        node = ex.node("S → S1 # A", [node, h, a], {"val": v}, "S.val = S1.val * A.val",
                       f"S.val = {node.attrs['val']} * {a.attrs['val']} = {v}")
    if peek() is not None:
        raise SdtError(f"Unexpected '{peek()}'")
    return ExampleResult(True, "", node, ex.steps, f"S.val = {node.attrs['val']}",
                         "With these rules A is lower in the grammar than S, so  3 & 4  is grouped first (3 + 4 = 7) and then "
                         "5 # 7 = 35. The handwritten answer on the slide (19 = 5 × 3 + 4) would need # to bind tighter "
                         "than &, which these productions do not say.")


_EXAMPLE_RUNNERS = {"calc": _ex_calc, "ambig": _ex_ambig, "postfix": _ex_postfix, "hash": _ex_hash}


def run_example(key: str, text: str) -> ExampleResult:
    try:
        return _EXAMPLE_RUNNERS[key](text)
    except SdtError as exc:
        return ExampleResult(False, str(exc))
    except RecursionError:
        return ExampleResult(False, "The input is too deeply nested")


# ====================================================================== concepts from the lecture
CONCEPTS: list[tuple[str, str]] = [
    ("What is semantics?",
     "Semantics gives meaning to the constructs of a language: its tokens and its syntax structure. It helps to interpret "
     "symbols, their types and their relations with each other. Semantic analysis judges whether the syntax structure that "
     "was built from the source program means anything at all.\n"
     "    CFG + semantic rules  =  Syntax-Directed Definition (SDD)"),
    ("Why the parse tree is not enough",
     "The plain parse tree of the syntax phase says nothing about how to evaluate it. A production such as  E → E + T  "
     "only describes the shape of the code; it has no semantic rule, so it cannot make sense of the production. Semantic "
     "rules are added to the productions:  E → E + T { E.value = E.value + T.value }."),
    ("The need for semantic analysis",
     "Not every property of a program can be written in a context-free grammar. 'A variable must be declared before it is "
     "used' is not a context-free property, and parsing context-sensitive grammars is expensive. So compilers combine two "
     "kinds of checking: context-free parsing checks the 'code shape', and additional rules check the context-sensitive "
     "parts (declarations, types, scopes, arguments). That second part is the semantic analyzer."),
    ("Two notations for semantic rules",
     "1. Syntax-directed definition (SDD): every grammar symbol has attributes, split into synthesized and inherited ones; "
     "each production has rules that compute them.\n"
     "2. Syntax-directed translation (SDT): the actions are written inside the production body, in braces, and run when "
     "the parser reaches that position (top-down, left to right; for a bottom-up parser, at each reduction).\n"
     "The semantic analysis of this tool is an SDD evaluated over the AST (see the Attribute Grammar tab) and the SDT Lab "
     "shows both notations running."),
    ("Attributes",
     "Synthesized: the value comes from the children (S → A B C: S takes values from A, B, C). Information flows up; never "
     "from the parent or from siblings.  Example: E.val = E1.val + T.val.\n"
     "Inherited: the value comes from the parent and / or the siblings (A can use S, B and C; B can use S, A and C ...). "
     "Information flows down or across.  Example: the type of  int a, b, c  flows from T to every name (L.inh = T.type).\n"
     "A parse tree that shows the attribute values at every node is an annotated parse tree."),
    ("Scheme of an SDT",
     "A syntax-directed translation scheme is a context-free grammar whose productions contain semantic actions. The "
     "position of an action, in braces inside the right-hand side, is the moment it executes. It decides the order in which "
     "the semantic rules are evaluated."),
    ("Compilation in a nutshell",
     "Source code (characters) → lexical analysis → tokens → parsing → abstract syntax tree (AST) → semantic analysis → "
     "decorated AST (every node knows its type, and whether it is an lvalue) → intermediate code → optimization → code "
     "generation. The box on the right shows exactly this for  if (b == 0) a = b;  computed by this tool."),
]

# (question from the slide, where this tool answers it)
QUESTIONS: list[tuple[str, str]] = [
    ("Has a variable been declared?", "Errors: \"'x' is not declared in this scope\". Symbols & Types: every declaration."),
    ("What is the type and size of a variable?", "Symbols & Types tab (type column); Lexical phase > Scopes (size and address)."),
    ("Is the variable a scalar or an array?", "Symbols & Types tab (kind: variable / array / parameter)."),
    ("If x is a function, how many arguments does it take?", "Symbols & Types tab (parameters). Checked at every call: "
                                                             "\"Function 'f' takes 1 argument(s) but 2 were given\"."),
    ("What kind of value, if any, does a function return?", "Symbols & Types tab (return type). Checked at every return "
                                                            "statement, including void functions."),
    ("Track the inheritance relationship", "Not applicable: classes are outside the C++ subset of this project."),
    ("Are classes and methods multiply defined?", "Functions and variables: \"Redeclaration / Redefinition of ...\". "
                                                  "(classes are outside the subset)"),
]

# (semantic error from the slide, an example program, key words of the expected message)
ERROR_CASES: list[tuple[str, str, str]] = [
    ("Type mismatch", 'int main() { int x = 5; string s = "a"; x = s; return 0; }', "Cannot convert"),
    ("Undeclared variable", 'int main() { y = 5; return 0; }', "not declared"),
    ("Reserved identifier misuse", 'int main() { int cout = 5; return 0; }', "reserved"),
    ("Multiple declaration of a variable in a scope", 'int main() { int x = 1; int x = 2; return 0; }', "Redeclaration"),
    ("Accessing an out-of-scope variable", 'int main() { { int y = 1; } y = 2; return 0; }', "not declared"),
    ("Actual and formal parameter mismatch", 'int f(int a) { return a; }\nint main() { f(1, 2); return 0; }', "takes"),
    ("Wrong argument type", 'int f(int a) { return a; }\nint main() { string s = "q"; f(s); return 0; }', "expects"),
    ("Calling something that is not a function", 'int main() { int x = 1; x(3); return 0; }', "not a function"),
    ("Indexing something that is not an array", 'int main() { int x = 1; x[0] = 2; return 0; }', "not an array"),
    ("Wrong return value", 'void f() { return 1; }\nint main() { return 0; }', "void function"),
]


# ====================================================================== lecture: why semantic analysis
LECTURE: list[tuple[str, str]] = [
    ("Why a parse tree is not enough",
     "The parse tree built by the syntax analyzer says how the tokens are grouped, nothing more. It carries no "
     "information about how to evaluate it. A production such as  E → E + T  of the context-free grammar has no "
     "semantic rule attached, so it cannot make any sense of the production: the grammar describes the SHAPE of the "
     "language, not what the shape means."),
    ("What semantics is",
     "Semantics gives meaning to the constructs of the language (the tokens and the syntax structure). It helps "
     "interpret symbols, their types and their relations with each other. Semantic analysis judges whether the "
     "syntax structure of the source program means anything at all.\n"
     "    context-free grammar  +  semantic rules  =  syntax-directed definition (SDD)"),
    ("Why it is needed",
     "Not every property of a program can be written with a context-free grammar. 'A variable must be declared "
     "before it is used' is not a context-free property. Parsing a context-sensitive grammar is expensive, so a "
     "real compiler combines the two: context-free parsing checks the 'shape' of the code, and additional rules "
     "check the context-sensitive parts (declarations, types, scopes, argument lists)."),
    ("Two notations for the rules",
     "1. Syntax-directed definition (SDD): a generalisation of a context-free grammar in which every grammar symbol "
     "has attributes, split into synthesized and inherited ones.\n"
     "2. Syntax-directed translation (SDT): the semantic actions are written inside the productions; syntax trees are "
     "parsed top-down and left to right, and whenever a reduction happens the corresponding action is applied. "
     "Semantic analysis uses syntax-directed translation to do the tasks below."),
    ("Where this phase sits",
     "source code → lexical analysis (token stream) → parsing (parse tree / AST) → SEMANTIC ANALYSIS (decorated AST: "
     "every node gets a type, lvalue-ness and so on) → intermediate code generation → optimization → code generation.\n"
     "Example from the lecture:  if (b == 0) a = b;   the AST becomes a decorated AST in which b and 0 are int, "
     "b == 0 is boolean, and a (an lvalue, int) receives the int b. The Decorated AST tab shows exactly this for "
     "your code."),
]

# (question from the lecture, how this analyzer answers it, key used for the live column)
QUESTIONS: list[tuple[str, str, str]] = [
    ("Has a variable been declared?", "Scoped symbol table lookup; otherwise \"'x' is not declared in this scope\"", "declared"),
    ("What is the type and size of a variable?", "Symbols & Types tab: type, scope, address (offset) and size", "types"),
    ("Is the variable a scalar or an array?", "kind = variable or array; array length; indexing a non-array is an error", "arrays"),
    ("If x is a function, how many arguments does it take?", "Parameter list in the symbol table; a call with the wrong number is an error", "args"),
    ("What kind of value, if any, does a function return?", "Return type of the function; 'return' is checked against it (void / value)", "returns"),
    ("Track the inheritance relationship", "Not applicable: the C++ subset has no classes, so there is no inheritance to track", "none"),
    ("Ensure that classes and methods are not multiply defined",
     "Applied to variables and functions: redeclaration and redefinition are reported", "dups"),
    ("Understand the structure of the computation to translate it", "The decorated AST is what the next phase (three-address code) reads", "ast"),
]

# (lecture error, example program, the part of the message that proves the analyzer found it)
ERROR_EXAMPLES: list[tuple[str, str]] = [
    ("Type mismatch", 'int main() { int a = 10; string b = "hi"; double c = a + b; return 0; }'),
    ("Undeclared variable", "int main() { x = 5; return 0; }"),
    ("Reserved identifier misuse", "int main() { int cout = 1; return 0; }"),
    ("Multiple declaration in a scope", "int main() { int a = 1; int a = 2; return 0; }"),
    ("Accessing an out-of-scope variable", "int main() { if (1) { int t = 1; } t = 2; return 0; }"),
    ("Actual / formal parameter mismatch (count)", "int f(int a) { return a; }\nint main() { f(1, 2); return 0; }"),
    ("Actual / formal parameter mismatch (type)", 'int f(int a) { return a; }\nint main() { f("text"); return 0; }'),
]