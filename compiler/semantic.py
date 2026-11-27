"""Phase 3: semantic analysis.

The parser only knows whether the program has the right *shape*. This phase
checks that it *means* something sensible: names are declared, types fit,
functions are called with the right arguments, and so on.

It is written as a syntax-directed definition (an attribute grammar) evaluated
over the AST:

* synthesized attributes flow up from the children  (E.type from E1.type, E2.type)
* inherited attributes flow down or sideways        (L.inh = T.type, Function.ret)
* checks are conditions that must hold ("compatible(id.type, E.type)")

Every attribute that gets computed is recorded as an `AttrStep` (the order the
GUI replays), and the result is a *decorated AST*: the AST with its attributes
attached to every node.
"""
from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Iterator, Optional

from .ast_nodes import TreeNode
from .errors import CompileError
from .scopes import ScopeTable, _Builder
from .symbols import LIBRARY_NAMES

# --------------------------------------------------------------------------- types
NUMERIC = {"bool": 0, "char": 1, "int": 2, "float": 3, "double": 4}
INTEGRAL = ("bool", "char", "int")
PRINTABLE = ("bool", "char", "int", "float", "double", "string", "manipulator")
SILENT = ("error", "unknown")  # an earlier error already explained these; do not pile on

# Library functions we know the signature of: name -> (return type, [parameter types]).
# "number" accepts any numeric type.
LIB_FUNCTIONS: dict[str, tuple[str, list[str]]] = {
    "sqrt": ("double", ["number"]), "pow": ("double", ["number", "number"]),
    "fabs": ("double", ["number"]), "floor": ("double", ["number"]), "ceil": ("double", ["number"]),
    "sin": ("double", ["number"]), "cos": ("double", ["number"]), "tan": ("double", ["number"]),
    "log": ("double", ["number"]), "exp": ("double", ["number"]), "abs": ("int", ["number"]),
    "max": ("number", ["number", "number"]), "min": ("number", ["number", "number"]),
    "rand": ("int", []), "srand": ("void", ["number"]),
}
STREAMS = {"cout": "ostream", "cerr": "ostream", "clog": "ostream", "cin": "istream"}


def base_of(type_name: str) -> tuple[str, bool]:
    """'const unsigned int' -> ('int', True).  Arrays/references are handled by the callers."""
    words = type_name.replace("&", " ").replace("[]", " ").split()
    const = "const" in words
    words = [w for w in words if w not in ("const", "unsigned", "signed", "static")]
    joined = " ".join(words)
    if not words:
        return "int", const
    if "double" in words:
        return "double", const
    if "string" in joined:
        return "string", const
    for w in ("float", "char", "bool", "void"):
        if w in words:
            return w, const
    if any(w in ("int", "long", "short") for w in words):
        return "int", const
    return words[-1], const


def is_array(t: str) -> bool:
    return t.endswith("[]")


def elem_of(t: str) -> str:
    return t[:-2] if is_array(t) else t


def is_num(t: str) -> bool:
    return t in NUMERIC


def promote(a: str, b: str) -> str:
    """The usual arithmetic conversions: the wider type wins, and nothing is narrower than int."""
    best = max(NUMERIC[a], NUMERIC[b], NUMERIC["int"])
    return next(k for k, v in NUMERIC.items() if v == best)


def compatible(dst: str, src: str) -> tuple[bool, str]:
    """Can a value of type `src` be stored in a `dst`?  -> (ok, warning text or '')."""
    if dst in SILENT or src in SILENT:
        return True, ""
    if dst == src:
        return True, ""
    if is_array(dst) or is_array(src):
        return (elem_of(dst) == elem_of(src) and is_array(dst) and is_array(src)), ""
    if is_num(dst) and is_num(src):
        if NUMERIC[src] > NUMERIC[dst] and dst != "bool":
            return True, f"possible loss of data converting '{src}' to '{dst}'"
        return True, ""
    return False, ""


def fmt_value(v, t: str = "") -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return repr(v) if t == "char" else '"' + v + '"'
    if isinstance(v, float):
        return f"{v:.6g}"
    return str(v)


# ---------------------------------------------------------------------- result data
class DNode:
    """A node of the decorated AST: the AST node plus its attributes."""

    __slots__ = ("label", "kind", "ast_type", "children", "token", "attrs", "type", "value",
                 "lvalue", "line", "col", "length")

    def __init__(self, label: str, kind: str = "stmt", children: Optional[list["DNode"]] = None,
                 token=None, ast_type: Optional[str] = None) -> None:
        self.label = label
        self.kind = kind
        self.ast_type = ast_type
        self.children: list[DNode] = children if children is not None else []
        self.token = token
        self.attrs: dict[str, str] = {}  # display name -> text, in the order they were computed
        self.type: str = ""
        self.value = None
        self.lvalue = False
        self.line = token.line if token is not None else 0
        self.col = token.col if token is not None else 0
        self.length = token.length if token is not None else 1

    def __repr__(self) -> str:
        return f"DNode({self.label!r}, type={self.type!r})"

    def describe(self) -> str:
        """The attributes in one line, e.g.  type=int, val=5."""
        return ", ".join(f"{k}={v}" for k, v in self.attrs.items())


def iter_dnodes(node: DNode) -> Iterator[DNode]:
    stack = [node]
    while stack:
        cur = stack.pop()
        yield cur
        stack.extend(reversed(cur.children))


@dataclass
class AttrStep:
    """One attribute evaluation: `rule` is the grammar production, `equation` the semantic rule."""

    no: int
    kind: str  # "synthesized" | "inherited" | "check"
    node: str  # label of the node
    line: int
    col: int
    length: int
    rule: str
    equation: str
    result: str
    ok: bool = True


@dataclass
class Conversion:
    line: int
    col: int
    length: int
    what: str  # the expression, e.g. "a"
    src: str
    dst: str
    kind: str  # "widening" | "narrowing"
    where: str  # "operand", "initializer", "assignment", "argument", "return value"


@dataclass
class SemSymbol:
    name: str
    kind: str  # variable | array | parameter | function
    type: str
    scope: str
    level: int
    line: int
    col: int
    index: Optional[int] = None  # entry number in the scoped symbol table
    const: bool = False
    value: object = None  # known compile-time value of a const variable
    array_len: Optional[int] = None
    params: list[tuple[str, str, bool]] = field(default_factory=list)  # (type, name, by reference)
    defined: bool = True
    assigned: bool = False
    used: bool = False
    reads: int = 0
    writes: int = 0
    warned_uninit: bool = False


@dataclass
class SemanticResult:
    decorated: Optional[DNode]
    diagnostics: list[CompileError]
    steps: list[AttrStep]
    symbols: list[SemSymbol]
    conversions: list[Conversion]

    @property
    def errors(self) -> list[CompileError]:
        return [d for d in self.diagnostics if d.is_error]

    @property
    def warnings(self) -> list[CompileError]:
        return [d for d in self.diagnostics if not d.is_error]


# ----------------------------------------------------------- the attribute grammar
# The same table is shown in the GUI ("Attribute Grammar" tab) and quoted by the steps.
SDD_ROWS: list[tuple[str, str, str, str]] = [
    # (group, production, semantic rules, kind)
    ("Declarations", "D → T L", "L.inh = T.type", "inherited"),
    ("Declarations", "L → id = E", "declare(id, L.inh) ;  check compatible(L.inh, E.type)", "inherited + check"),
    ("Declarations", "L → id [ num ]", "declare(id, L.inh[]) ;  check num.val > 0", "inherited + check"),
    ("Expressions", "E → num", "E.type = int ;  E.val = num.lexval", "synthesized"),
    ("Expressions", "E → floatnum", "E.type = double ;  E.val = floatnum.lexval", "synthesized"),
    ("Expressions", "E → string | char | true | false", "E.type = string | char | bool ;  E.val = literal", "synthesized"),
    ("Expressions", "E → id", "E.type = lookup(id).type ;  E.lvalue = true", "synthesized"),
    ("Expressions", "E → E1 + E2   (also - * / %)", "E.type = widen(E1.type, E2.type) ;  E.val = E1.val + E2.val", "synthesized"),
    ("Expressions", "E → E1 < E2   (also > <= >= == !=)", "E.type = bool ;  check comparable(E1.type, E2.type)", "synthesized + check"),
    ("Expressions", "E → E1 && E2   (also ||)", "E.type = bool ;  check E1.type, E2.type are conditions", "synthesized + check"),
    ("Expressions", "E → ! E1  |  - E1", "E.type = bool  |  E.type = E1.type", "synthesized"),
    ("Expressions", "E → E1 [ E2 ]", "E.type = elem(E1.type) ;  check integral(E2.type) ;  E.lvalue = true", "synthesized + check"),
    ("Expressions", "E → id ( A )", "E.type = id.returnType ;  check args(A) match id.params", "synthesized + check"),
    ("Expressions", "E → E1 = E2", "check E1.lvalue and not const ;  check compatible(E1.type, E2.type) ;  E.type = E1.type", "check"),
    ("Statements", "S → return E ;", "check compatible(Function.ret, E.type)      (Function.ret is inherited)", "inherited + check"),
    ("Statements", "S → if ( E ) S1 [else S2]", "check condition(E.type)", "check"),
    ("Statements", "S → while ( E ) S1", "check condition(E.type) ;  S1.inLoop = true", "inherited + check"),
    ("Statements", "S → break ;  |  continue ;", "check inLoop      (inLoop is inherited from the loop)", "inherited + check"),
    ("Functions", "F → T id ( P ) B", "declare(id) ;  B.ret = T.type ;  check every path returns", "inherited + check"),
]


class _Abort(Exception):
    pass


class Analyzer:
    def __init__(self, ast: TreeNode, table: Optional[ScopeTable] = None) -> None:
        self.ast = ast
        self.diags: list[CompileError] = []
        self.steps: list[AttrStep] = []
        self.conversions: list[Conversion] = []
        self.symbols: list[SemSymbol] = []
        self.stack: list[tuple[str, dict[str, SemSymbol]]] = []
        self.func: Optional[SemSymbol] = None
        self.loops = 0
        self.index_at: dict[tuple[int, int], int] = {}
        if table is not None:
            self.index_at = {(e.line, e.col): e.index for e in table.entries}
        self.later_functions = {
            n.label.split(" ", 1)[1].split(" : ")[0]
            for n in ast.children if n.type in ("FunctionDef", "FunctionDecl")
        }
        self.defined: set[str] = set()

    # ------------------------------------------------------------- diagnostics
    def _where(self, node: TreeNode) -> tuple[int, int, int]:
        if node.token is not None:
            return node.token.line, node.token.col, max(1, node.token.length)
        stack = [node]
        while stack:
            cur = stack.pop()
            if cur.token is not None:
                return cur.token.line, cur.token.col, max(1, cur.token.length)
            stack.extend(reversed(cur.children))
        return 1, 1, 1

    def error(self, node: TreeNode, message: str, length: Optional[int] = None) -> None:
        line, col, n = self._where(node)
        self.diags.append(CompileError("semantic", message, line, col, length or n, "error"))

    def warn(self, node: TreeNode, message: str, length: Optional[int] = None) -> None:
        line, col, n = self._where(node)
        self.diags.append(CompileError("semantic", message, line, col, length or n, "warning"))

    def step(self, node: TreeNode, kind: str, rule: str, equation: str, result: str, ok: bool = True) -> None:
        line, col, n = self._where(node)
        label = node.token.lexeme if node.token is not None and node.type in ("Identifier", "Declarator") else node.label
        self.steps.append(AttrStep(len(self.steps) + 1, kind, label, line, col, n, rule, equation, result, ok))

    # ------------------------------------------------------------------ scopes
    def push(self, name: str) -> None:
        self.stack.append((name, {}))

    def pop(self) -> None:
        name, table = self.stack.pop()
        for sym in table.values():
            if sym.kind in ("variable", "array") and sym.level > 1 and not sym.used and not sym.const:
                self.diags.append(CompileError(
                    "semantic", f"Variable '{sym.name}' is declared but never used",
                    sym.line, sym.col, len(sym.name), "warning"))

    def lookup(self, name: str) -> Optional[SemSymbol]:
        for _, table in reversed(self.stack):
            if name in table:
                return table[name]
        return None

    def declare(self, node: TreeNode, sym: SemSymbol) -> None:
        scope_name, table = self.stack[-1]
        clash = table.get(sym.name)
        if clash is not None:
            if clash.kind == "function" and sym.kind == "function":
                if clash.defined and sym.defined:
                    self.error(node, f"Redefinition of function '{sym.name}' (first defined at line {clash.line})",
                               len(sym.name))
                elif clash.type != sym.type or [p[0] for p in clash.params] != [p[0] for p in sym.params]:
                    self.error(node, f"Conflicting declaration of '{sym.name}': it differs from the one at line {clash.line}",
                               len(sym.name))
                else:  # a prototype followed by its definition is fine
                    clash.defined = clash.defined or sym.defined
                return
            self.error(node, f"Redeclaration of '{sym.name}' (first declared at line {clash.line}, column {clash.col})",
                       len(sym.name))
            return
        sym.scope, sym.level = scope_name, len(self.stack)
        sym.index = self.index_at.get((sym.line, sym.col))
        table[sym.name] = sym
        self.symbols.append(sym)

    # ---------------------------------------------------------- type conversion
    def convert(self, d: DNode, node: TreeNode, dst: str, where: str) -> None:
        """Record the implicit conversion of expression `d` to type `dst`, if there is one."""
        if d.type in SILENT or dst in SILENT or d.type == dst or not (is_num(d.type) and is_num(dst)):
            return
        kind = "widening" if NUMERIC[dst] > NUMERIC[d.type] else "narrowing"
        line, col, n = self._where(node)
        self.conversions.append(Conversion(line, col, n, d.label, d.type, dst, kind, where))
        d.attrs["convert"] = f"{d.type} → {dst}"

    def check_store(self, node: TreeNode, d: DNode, dst: str, what: str, where: str) -> None:
        """compatible(dst, d.type) with its error / warning and a recorded conversion."""
        ok, warning = compatible(dst, d.type)
        self.step(node, "check", f"{what}", f"compatible({dst}, {d.type})",
                  "ok" if ok and not warning else ("ok, but " + warning if ok else "FAILS"), ok)
        if not ok:
            self.error(node, f"Cannot convert '{d.type}' to '{dst}' in {what}")
            return
        if warning and not (d.value is not None and d.ast_type in ("IntLit", "FloatLit")):
            self.warn(node, warning.capitalize())
        self.convert(d, node, dst, where)

    # ------------------------------------------------------------- decoration
    def make(self, node: TreeNode, children: Optional[list[DNode]] = None) -> DNode:
        label = node.token.lexeme if node.type == "Declarator" and node.token else node.label
        return DNode(label, node.kind, children, node.token, node.type)

    def finish(self, d: DNode, t: str, value=None, lvalue: bool = False) -> DNode:
        d.type, d.value, d.lvalue = t, value, lvalue
        attrs = {"type": t}
        if value is not None:
            attrs["val"] = fmt_value(value, t)
        if lvalue:
            attrs["lvalue"] = "yes"
        for k, v in d.attrs.items():  # keep anything set earlier (convert, symbol, ...)
            attrs.setdefault(k, v)
        d.attrs = attrs
        return d

    # =================================================================== program
    def run(self) -> DNode:
        self.push("global")
        top = self.ast
        kids: list[DNode] = []
        for item in top.children:
            kids.append(self.top_item(item))
        if "main" not in self.defined:
            self.diags.append(CompileError(
                "semantic", "The program has no main() function, so it cannot run", 1, 1, 1, "warning"))
        self.pop()
        return self.finish(self.make(top, kids), "program")

    def top_item(self, node: TreeNode) -> DNode:
        if node.type == "FunctionDef" or node.type == "FunctionDecl":
            return self.function(node)
        if node.type == "VarDecl":
            return self.var_decl(node)
        return self.finish(self.make(node), "—")

    # ================================================================ functions
    def function(self, node: TreeNode) -> DNode:
        head = node.label.split(" ", 1)[1]
        name, _, rtype_text = head.partition(" : ")
        rtype, _ = base_of(rtype_text)
        tok = node.token
        params: list[tuple[str, str, bool]] = []
        pnodes = [k for k in node.children if k.type == "Param"]
        for p in pnodes:
            ptype, pname = _Builder._split_param(p)
            by_ref = "&" in ptype
            ptype_b, _c = base_of(ptype)
            if pname.endswith("[]"):
                ptype_b += "[]"
                pname = pname[:-2]
            params.append((ptype_b, pname, by_ref))
        is_def = node.type == "FunctionDef"
        sym = SemSymbol(name, "function", rtype, "global", 1, tok.line if tok else 0, tok.col if tok else 0,
                        params=params, defined=is_def)
        self.declare(node, sym)
        if is_def:
            self.defined.add(name)
        self.step(node, "synthesized", "F → T id ( P ) B", f"declare({name}) with type {rtype}({', '.join(p[0] for p in params)})",
                  f"{name}: ({', '.join(p[0] for p in params)}) → {rtype}")
        d = self.make(node)
        self.finish(d, f"{rtype}({', '.join(p[0] for p in params)})")
        d.attrs["returns"] = rtype
        body = next((k for k in node.children if k.type == "Block"), None)
        if body is None:
            return d
        shown = self.lookup(name) or sym
        self.push(f"{name}()")
        prev, self.func = self.func, shown
        self.step(node, "inherited", "F → T id ( P ) B", "B.ret = T.type", f"B.ret = {rtype}")
        for (ptype, pname, _ref), pn in zip(params, pnodes):
            if not pname:
                continue
            ps = SemSymbol(pname, "parameter", ptype, name, 2, pn.token.line if pn.token else 0,
                           pn.token.col if pn.token else 0, assigned=True, used=True)
            self.declare(pn, ps)
            self.step(pn, "inherited", "P → T id", "declare(id, T.type)", f"{pname} : {ptype}")
            pd = self.make(pn)
            self.finish(pd, ptype)
            d.children.append(pd)
        body_d = self.block_body(body)
        d.children.append(body_d)
        if rtype != "void" and name != "main" and not self.always_returns(body):
            self.warn(node, f"Control may reach the end of non-void function '{name}' without returning a value",
                      len(name))
            self.step(node, "check", "F → T id ( P ) B", "every path of B returns a value", "FAILS", False)
        self.func = prev
        self.pop()
        return d

    def always_returns(self, node: TreeNode) -> bool:
        t = node.type
        if t == "Return":
            return True
        if t == "Block":
            return any(self.always_returns(k) for k in node.children)
        if t == "If":
            then = next((k for k in node.children if k.label == "then"), None)
            other = next((k for k in node.children if k.label == "else"), None)
            return bool(then and other and any(self.always_returns(k) for k in then.children)
                        and any(self.always_returns(k) for k in other.children))
        if t == "DoWhile":
            body = next((k for k in node.children if k.label == "body"), None)
            return bool(body and any(self.always_returns(k) for k in body.children))
        return False

    # ================================================================ statements
    def block_body(self, node: TreeNode) -> DNode:
        """Statements of a block, in the *current* scope (function bodies share their parameters' scope)."""
        d = self.make(node)
        dead = False
        for stmt in node.children:
            if dead:
                self.warn(stmt, "Unreachable code: it follows a return, break or continue")
                dead = False  # report once per block
            d.children.append(self.stmt(stmt))
            if stmt.type in ("Return",) or (stmt.type == "Jump"):
                dead = True
        return self.finish(d, "—")

    def stmt(self, node: TreeNode) -> DNode:
        t = node.type
        if t == "Block":
            self.push(f"block (line {self._where(node)[0]})")
            d = self.block_body(node)
            self.pop()
            return d
        if t == "VarDecl":
            return self.var_decl(node)
        if t == "Return":
            return self.return_stmt(node)
        if t == "Jump":
            ok = self.loops > 0
            self.step(node, "check", f"S → {node.label} ;", "inLoop = true", "ok" if ok else "FAILS", ok)
            if not ok:
                self.error(node, f"'{node.label}' can only be used inside a loop")
            return self.finish(self.make(node), "—")
        if t in ("If", "While", "DoWhile", "For"):
            return self.control(node)
        if t == "Group":
            return self.finish(self.make(node, [self.stmt(k) for k in node.children]), "—")
        return self.expr(node)  # an expression statement

    def return_stmt(self, node: TreeNode) -> DNode:
        d = self.make(node)
        fn = self.func
        rtype = fn.type if fn else "void"
        if node.children:
            e = self.expr(node.children[0])
            d.children.append(e)
            if rtype == "void":
                self.step(node, "check", "S → return E ;", "Function.ret = void, so E is not allowed", "FAILS", False)
                self.error(node, f"A void function cannot return a value")
            else:
                self.check_store(node, e, rtype, "the return statement", "return value")
        else:
            if rtype not in ("void",) and fn is not None and fn.name != "main":
                self.step(node, "check", "S → return ;", f"Function.ret = {rtype} needs a value", "FAILS", False)
                self.error(node, f"This function returns '{rtype}', so 'return' needs a value")
            else:
                self.step(node, "check", "S → return ;", f"Function.ret = {rtype}", "ok")
        return self.finish(d, "—")

    def condition(self, holder: TreeNode, what: str) -> DNode:
        e = self.expr(holder)
        ok = e.type in SILENT or e.type in NUMERIC
        self.step(holder, "check", f"S → {what} ( E ) ...", f"condition({e.type})",
                  "ok" if ok else "FAILS", ok)
        if not ok:
            self.error(holder, f"The condition of '{what}' must be a number or bool, not '{e.type}'")
        return e

    def control(self, node: TreeNode) -> DNode:
        d = self.make(node)
        groups = {k.label: k for k in node.children}
        if node.type == "For":
            self.push(f"for (line {self._where(node)[0]})")
            for name in ("init", "condition", "update"):
                g = groups[name]
                gd = self.make(g)
                for k in g.children:
                    if name == "condition":
                        gd.children.append(self.condition(k, "for"))
                    else:
                        gd.children.append(self.stmt(k))
                d.children.append(self.finish(gd, "—"))
            self.loop_body(groups["body"], d)
            self.pop()
        elif node.type in ("While", "DoWhile"):
            what = "while" if node.type == "While" else "do-while"
            order = ("condition", "body") if node.type == "While" else ("body", "condition")
            for name in order:
                g = groups[name]
                if name == "condition":
                    gd = self.make(g, [self.condition(k, what) for k in g.children])
                    d.children.append(self.finish(gd, "—"))
                else:
                    self.loop_body(g, d)
            if node.type == "DoWhile":
                d.children.sort(key=lambda c: 0 if c.label == "body" else 1)
        else:  # If
            for name in ("condition", "then", "else"):
                g = groups.get(name)
                if g is None:
                    continue
                if name == "condition":
                    gd = self.make(g, [self.condition(k, "if") for k in g.children])
                else:
                    gd = self.make(g, [self.stmt(k) for k in g.children])
                d.children.append(self.finish(gd, "—"))
        return self.finish(d, "—")

    def loop_body(self, g: TreeNode, parent: DNode) -> None:
        self.step(g, "inherited", "S → while ( E ) S1", "S1.inLoop = true", "S1.inLoop = true")
        self.loops += 1
        gd = self.make(g, [self.stmt(k) for k in g.children])
        self.loops -= 1
        parent.children.append(self.finish(gd, "—"))

    # ============================================================== declarations
    def var_decl(self, node: TreeNode) -> DNode:
        type_text = node.label[len("declare "):]
        base, is_const = base_of(type_text)
        d = self.make(node)
        self.step(node, "synthesized", "D → T L", "T.type = " + base, f"T.type = {base}")
        if base == "void":
            self.error(node, "A variable cannot have type 'void'")
        for decl in node.children:
            if decl.type != "Declarator":
                continue
            d.children.append(self.declarator(decl, base, is_const))
        return self.finish(d, base)

    def declarator(self, decl: TreeNode, base: str, is_const: bool) -> DNode:
        name = decl.token.lexeme if decl.token else decl.label
        arr = "[" in decl.label
        dtype = base + "[]" if arr else base
        self.step(decl, "inherited", "D → T L", "L.inh = T.type", f"L.inh = {base}")
        d = self.make(decl)
        length: Optional[int] = None
        size_group = next((k for k in decl.children if k.label == "size"), None)
        if size_group is not None and size_group.children:
            sd = self.expr(size_group.children[0])
            d.children.append(self.finish(self.make(size_group, [sd]), "—"))
            ok = sd.type in SILENT or sd.type in INTEGRAL
            if not ok:
                self.error(size_group.children[0], f"The size of an array must be an integer, not '{sd.type}'")
            elif isinstance(sd.value, (int, float)) and not isinstance(sd.value, bool):
                length = int(sd.value)
                if length <= 0:
                    self.error(size_group.children[0], f"The size of array '{name}' must be positive, not {length}")
                    length = None
            self.step(size_group, "check", "L → id [ num ]", "num.val > 0",
                      f"size = {length}" if length else "FAILS", length is not None)
        init = next((k for k in decl.children if k.type != "Group"), None)
        value = None
        if init is not None:
            if init.type == "InitList":
                items = [self.expr(k) for k in init.children]
                for item, kid in zip(items, init.children):
                    self.check_store(kid, item, base, f"the initializer of '{name}'", "initializer")
                if length is None:
                    length = len(items) if arr else None
                elif len(items) > length:
                    self.error(init, f"Too many initializers: array '{name}' holds {length} element(s), "
                                     f"but {len(items)} were given")
                if not arr:
                    self.error(init, f"'{name}' is not an array, so it cannot use a {{ }} list")
                idn = self.make(init, items)
                d.children.append(self.finish(idn, f"{base}[{len(items)}]"))
            else:
                e = self.expr(init)
                d.children.append(e)
                if arr:
                    self.error(init, f"Array '{name}' must be initialised with a {{ }} list")
                else:
                    self.check_store(init, e, dtype, f"the initializer of '{name}'", "initializer")
                    value = e.value if is_const and e.value is not None else None
        sym = SemSymbol(name, "array" if arr else "variable", dtype, "", 0,
                        decl.token.line if decl.token else 0, decl.token.col if decl.token else 0,
                        const=is_const, value=value, array_len=length, assigned=init is not None or arr)
        if is_const and init is None:
            self.error(decl, f"The constant '{name}' must be given a value", len(name))
        self.declare(decl, sym)
        self.step(decl, "synthesized", "L → id", f"declare(id, L.inh)", f"{name} : {dtype}")
        d.label = name
        self.finish(d, dtype)
        if value is not None:
            d.attrs["val"] = fmt_value(value, base)
        if sym.index is not None:
            d.attrs["symbol"] = f"#{sym.index}"
        return d

    # ================================================================ expressions
    def expr(self, node: TreeNode, write: bool = False) -> DNode:
        t = node.type
        fn = getattr(self, "x_" + t, None)
        if fn is None:  # a node kind we do not model: keep going quietly
            kids = [self.expr(k) for k in node.children]
            return self.finish(self.make(node, kids), "unknown")
        return fn(node, write) if t == "Identifier" else fn(node)

    # ---- literals
    def x_IntLit(self, node: TreeNode) -> DNode:
        tok = node.token
        try:
            value = int(str(tok.value), 0) if not isinstance(tok.value, int) else tok.value  # type: ignore[union-attr]
        except (TypeError, ValueError):
            try:
                value = int(tok.lexeme.rstrip("uUlL"), 0)  # type: ignore[union-attr]
            except ValueError:
                value = None
        self.step(node, "synthesized", "E → num", "E.type = int ;  E.val = num.lexval", f"type=int, val={value}")
        return self.finish(self.make(node), "int", value)

    def x_FloatLit(self, node: TreeNode) -> DNode:
        tok = node.token
        text = tok.lexeme  # type: ignore[union-attr]
        t = "float" if text[-1] in "fF" else "double"
        try:
            value = float(tok.value) if tok.value is not None else float(text.rstrip("fFlL"))  # type: ignore[union-attr]
        except (TypeError, ValueError):
            value = None
        self.step(node, "synthesized", "E → floatnum", f"E.type = {t} ;  E.val = floatnum.lexval", f"type={t}, val={value}")
        return self.finish(self.make(node), t, value)

    def x_StringLit(self, node: TreeNode) -> DNode:
        value = node.token.value if node.token is not None and isinstance(node.token.value, str) else node.label.strip('"')
        self.step(node, "synthesized", "E → string", "E.type = string", "type=string")
        return self.finish(self.make(node), "string", value)

    def x_CharLit(self, node: TreeNode) -> DNode:
        value = node.token.value if node.token is not None and isinstance(node.token.value, str) else node.label.strip("'")
        self.step(node, "synthesized", "E → char", "E.type = char", "type=char")
        return self.finish(self.make(node), "char", value)

    def x_BoolLit(self, node: TreeNode) -> DNode:
        self.step(node, "synthesized", "E → true | false", "E.type = bool", "type=bool")
        return self.finish(self.make(node), "bool", node.label == "true")

    # ---- names
    def x_Identifier(self, node: TreeNode, write: bool = False) -> DNode:
        name = node.label
        base = name.split("::")[-1]
        sym = self.lookup(base) if "::" not in name or name.startswith("std::") else None
        d = self.make(node)
        if sym is not None:
            if not write:
                sym.used = True
                sym.reads += 1
                if sym.kind == "variable" and not sym.assigned and not sym.warned_uninit:
                    sym.warned_uninit = True
                    self.warn(node, f"'{name}' is used before it has been given a value")
            self.step(node, "synthesized", "E → id", "E.type = lookup(id).type ;  E.lvalue = true",
                      f"type={sym.type}" + (f", symbol #{sym.index}" if sym.index else ""))
            if sym.index is not None:
                d.attrs["symbol"] = f"#{sym.index}"
            if sym.const and sym.value is not None:
                self.finish(d, sym.type, sym.value, lvalue=False)
                d.attrs["const"] = "yes"
                d.lvalue = True
                return d
            self.finish(d, sym.type, None, lvalue=sym.kind in ("variable", "array", "parameter"))
            if sym.const:
                d.attrs["const"] = "yes"
            return d
        if base in STREAMS:
            self.step(node, "synthesized", "E → id", "E.type = lookup(id).type", f"type={STREAMS[base]} (std library)")
            return self.finish(d, STREAMS[base])
        if base == "endl":
            self.step(node, "synthesized", "E → id", "E.type = lookup(id).type", "type=manipulator (std library)")
            return self.finish(d, "manipulator")
        if base in LIB_FUNCTIONS or base in LIBRARY_NAMES:
            self.step(node, "synthesized", "E → id", "E.type = lookup(id).type", "type=function (std library)")
            return self.finish(d, "function" if base in LIB_FUNCTIONS else "unknown")
        visible = [n for _, tab in self.stack for n in tab]
        close = difflib.get_close_matches(name, visible, n=1, cutoff=0.6)
        hint = f" Did you mean '{close[0]}'?" if close else ""
        if name in self.later_functions:
            hint = f" '{name}' is defined later in the file; declare it (or write a prototype) before it is used."
        self.step(node, "synthesized", "E → id", "E.type = lookup(id).type", "NOT FOUND in any scope", False)
        self.error(node, f"'{name}' is not declared in this scope.{hint}", len(name))
        return self.finish(d, "error")

    # ---- operators
    def x_UnaryOp(self, node: TreeNode) -> DNode:
        op = node.label.split(" ", 1)[1]
        pre = node.label.startswith("pre")
        e = self.expr(node.children[0])
        d = self.make(node, [e])
        if e.type in SILENT:
            return self.finish(d, "error")
        if pre:  # ++x  --x
            ok = is_num(e.type) and e.lvalue and not self.is_const(node.children[0])
            self.step(node, "check", f"E → {op} E1", "E1.lvalue and numeric and not const", "ok" if ok else "FAILS", ok)
            if not ok:
                self.error(node, f"'{op}' needs a variable that can be changed (a non-const number)")
                return self.finish(d, "error")
            self.mark_written(node.children[0])
            return self.finish(d, e.type)
        if op == "!":
            ok = e.type in NUMERIC
            self.step(node, "synthesized", "E → ! E1", "E.type = bool", "type=bool" if ok else "FAILS", ok)
            if not ok:
                self.error(node, f"'!' cannot be applied to '{e.type}'")
                return self.finish(d, "error")
            val = None if e.value is None else (not e.value)
            return self.finish(d, "bool", val)
        if not is_num(e.type):
            self.step(node, "synthesized", f"E → {op} E1", "E.type = E1.type", "FAILS", False)
            self.error(node, f"Unary '{op}' cannot be applied to '{e.type}'")
            return self.finish(d, "error")
        t = promote(e.type, "int")
        self.step(node, "synthesized", f"E → {op} E1", "E.type = E1.type", f"type={t}")
        val = None if e.value is None else (-e.value if op == "-" else e.value)
        return self.finish(d, t, val)

    def x_PostfixOp(self, node: TreeNode) -> DNode:
        op = node.label.split(" ", 1)[1]
        e = self.expr(node.children[0])
        d = self.make(node, [e])
        if e.type in SILENT:
            return self.finish(d, "error")
        ok = is_num(e.type) and e.lvalue and not self.is_const(node.children[0])
        self.step(node, "check", f"E → E1 {op}", "E1.lvalue and numeric and not const", "ok" if ok else "FAILS", ok)
        if not ok:
            self.error(node, f"'{op}' needs a variable that can be changed (a non-const number)")
            return self.finish(d, "error")
        self.mark_written(node.children[0])
        return self.finish(d, e.type)

    def x_BinaryOp(self, node: TreeNode) -> DNode:
        op = node.label
        left, right = node.children
        # `cin >> x` writes to x, so do not warn that x is read before it has a value
        a = self.expr(left)
        b_write = op == ">>" and a.type == "istream"
        b = self.expr(right, write=b_write) if right.type == "Identifier" else self.expr(right)
        d = self.make(node, [a, b])
        if a.type in SILENT or b.type in SILENT:
            return self.finish(d, "error")
        rule = f"E → E1 {op} E2"

        if op in ("<<", ">>") and a.type in ("ostream", "istream"):
            if op == "<<" and a.type == "ostream":
                ok = b.type in PRINTABLE
                self.step(node, "synthesized", rule, "E.type = ostream ;  check printable(E2.type)",
                          "type=ostream" if ok else "FAILS", ok)
                if not ok:
                    self.error(right, f"'cout' cannot print a value of type '{b.type}'")
                    return self.finish(d, "error")
                return self.finish(d, "ostream")
            if op == ">>" and a.type == "istream":
                ok = b.lvalue and not self.is_const(right) and b.type in PRINTABLE and b.type != "manipulator"
                self.step(node, "synthesized", rule, "E.type = istream ;  check E2.lvalue", "type=istream" if ok else "FAILS", ok)
                if not ok:
                    self.error(right, "'cin >>' needs a variable to store the input in")
                    return self.finish(d, "error")
                self.mark_written(right)
                return self.finish(d, "istream")
            self.step(node, "synthesized", rule, "E.type = stream", "FAILS", False)
            self.error(node, f"'{op}' cannot be used between '{a.type}' and '{b.type}'")
            return self.finish(d, "error")

        if op in ("&&", "||"):
            ok = a.type in NUMERIC and b.type in NUMERIC
            self.step(node, "synthesized", rule, "E.type = bool ;  check both are conditions", "type=bool" if ok else "FAILS", ok)
            if not ok:
                self.error(node, f"'{op}' needs numbers or bools, not '{a.type}' and '{b.type}'")
                return self.finish(d, "error")
            val = None
            if a.value is not None and b.value is not None:
                val = bool(a.value) and bool(b.value) if op == "&&" else bool(a.value) or bool(b.value)
            return self.finish(d, "bool", val)

        if op in ("<", ">", "<=", ">=", "==", "!="):
            same_str = a.type == "string" and b.type == "string"
            same_char = a.type == "char" and b.type == "char"
            ok = (is_num(a.type) and is_num(b.type)) or same_str or same_char
            self.step(node, "synthesized", rule, "E.type = bool ;  check comparable(E1.type, E2.type)",
                      "type=bool" if ok else "FAILS", ok)
            if not ok:
                self.error(node, f"Cannot compare '{a.type}' with '{b.type}'")
                return self.finish(d, "error")
            if is_num(a.type) and is_num(b.type) and a.type != b.type:
                wide = promote(a.type, b.type)
                self.convert(a, left, wide, "operand")
                self.convert(b, right, wide, "operand")
            val = None
            if a.value is not None and b.value is not None and is_num(a.type) and is_num(b.type):
                val = {"<": a.value < b.value, ">": a.value > b.value, "<=": a.value <= b.value,
                       ">=": a.value >= b.value, "==": a.value == b.value, "!=": a.value != b.value}[op]
            return self.finish(d, "bool", val)

        # arithmetic and shifts
        if op == "+" and a.type == "string" and b.type in ("string", "char"):
            self.step(node, "synthesized", rule, "E.type = string (concatenation)", "type=string")
            return self.finish(d, "string")
        if is_num(a.type) and is_num(b.type):
            if op == "%" or op in ("<<", ">>"):
                ok = a.type in INTEGRAL and b.type in INTEGRAL
                if not ok:
                    self.step(node, "synthesized", rule, "check both operands are integers", "FAILS", False)
                    self.error(node, f"'{op}' needs integer operands, not '{a.type}' and '{b.type}'")
                    return self.finish(d, "error")
            t = promote(a.type, b.type)
            wide = f"widen({a.type}, {b.type})"
            self.step(node, "synthesized", rule, f"E.type = {wide}", f"type={t}")
            self.convert(a, left, t, "operand")
            self.convert(b, right, t, "operand")
            val = self.fold(node, op, a, b, t)
            return self.finish(d, t, val)
        self.step(node, "synthesized", rule, "E.type = widen(E1.type, E2.type)", "FAILS", False)
        self.error(node, f"Invalid operands for '{op}': '{a.type}' and '{b.type}'")
        return self.finish(d, "error")

    def fold(self, node: TreeNode, op: str, a: DNode, b: DNode, t: str):
        """Constant folding: the val attribute of E when both operands are known."""
        if op in ("/", "%") and b.value is not None and b.value == 0 and not isinstance(b.value, str):
            self.error(node.children[1], f"Division by zero: the right operand of '{op}' is 0")
            return None
        if a.value is None or b.value is None or isinstance(a.value, str) or isinstance(b.value, str):
            return None
        x, y = a.value, b.value
        try:
            if op == "+":
                v = x + y
            elif op == "-":
                v = x - y
            elif op == "*":
                v = x * y
            elif op == "/":
                v = int(x / y) if t in INTEGRAL else x / y
            elif op == "%":
                v = int(x) - int(y) * int(int(x) / int(y))
            elif op == "<<":
                v = int(x) << int(y)
            elif op == ">>":
                v = int(x) >> int(y)
            else:
                return None
        except (ZeroDivisionError, OverflowError, ValueError):
            return None
        if t in INTEGRAL:
            return int(v)
        return float(v)

    def is_const(self, node: TreeNode) -> bool:
        if node.type == "Identifier":
            sym = self.lookup(node.label)
            return bool(sym and sym.const)
        if node.type == "Index":
            return self.is_const(node.children[0])
        return False

    def mark_written(self, node: TreeNode) -> None:
        base = node
        while base.type == "Index" and base.children:
            base = base.children[0]
        if base.type == "Identifier":
            sym = self.lookup(base.label)
            if sym is not None:
                sym.assigned = True
                sym.writes += 1

    def x_Assign(self, node: TreeNode) -> DNode:
        op = node.label
        left, right = node.children
        compound = op != "="
        a = self.expr(left, write=not compound)
        b = self.expr(right)
        d = self.make(node, [a, b])
        rule = f"E → E1 {op} E2"
        if a.type in SILENT or b.type in SILENT:
            self.mark_written(left)
            return self.finish(d, "error")
        if not a.lvalue:
            self.step(node, "check", rule, "E1.lvalue", "FAILS (not a variable)", False)
            self.error(left, "The left side of an assignment must be a variable (something that can be assigned to)")
            return self.finish(d, "error")
        if self.is_const(left):
            self.step(node, "check", rule, "not const(E1)", "FAILS (const)", False)
            self.error(left, f"Cannot assign to '{left.label}' because it is const")
            return self.finish(d, "error")
        if is_array(a.type):
            self.step(node, "check", rule, "E1 is not a whole array", "FAILS", False)
            self.error(left, f"An array cannot be assigned as a whole: assign to its elements, e.g. {left.label}[0]")
            return self.finish(d, "error")
        self.step(node, "check", rule, "E1.lvalue and not const(E1)", "ok")
        if compound:
            ok = (is_num(a.type) and is_num(b.type)) or (op == "+=" and a.type == "string" and b.type in ("string", "char"))
            if op == "%=" and ok and not (a.type in INTEGRAL and b.type in INTEGRAL):
                ok = False
            self.step(node, "check", rule, f"operator {op[:-1]} accepts ({a.type}, {b.type})", "ok" if ok else "FAILS", ok)
            if not ok:
                self.error(node, f"Invalid operands for '{op}': '{a.type}' and '{b.type}'")
                return self.finish(d, "error")
            if op in ("/=", "%=") and b.value == 0 and not isinstance(b.value, str):
                self.error(right, f"Division by zero: the right operand of '{op}' is 0")
            self.convert(b, right, a.type, "operand")
        else:
            self.check_store(right, b, a.type, f"the assignment to '{left.label}'", "assignment")
        self.mark_written(left)
        return self.finish(d, a.type)

    def x_Index(self, node: TreeNode) -> DNode:
        base, index = node.children
        a = self.expr(base)
        i = self.expr(index)
        d = self.make(node, [a, i])
        if a.type in SILENT or i.type in SILENT:
            return self.finish(d, "error")
        if not is_array(a.type):
            self.step(node, "synthesized", "E → E1 [ E2 ]", "E.type = elem(E1.type)", "FAILS (not an array)", False)
            self.error(node, f"'{base.label}' is not an array, so it cannot be indexed")
            return self.finish(d, "error")
        ok = i.type in INTEGRAL
        self.step(node, "check", "E → E1 [ E2 ]", "integral(E2.type)", "ok" if ok else "FAILS", ok)
        if not ok:
            self.error(index, f"An array index must be an integer, not '{i.type}'")
        sym = self.lookup(base.label) if base.type == "Identifier" else None
        if ok and sym is not None and sym.array_len is not None and isinstance(i.value, int):
            if not 0 <= i.value < sym.array_len:
                self.warn(index, f"Index {i.value} is outside the bounds of '{sym.name}' (valid: 0 to {sym.array_len - 1})")
        t = elem_of(a.type)
        self.step(node, "synthesized", "E → E1 [ E2 ]", "E.type = elem(E1.type) ;  E.lvalue = true", f"type={t}")
        return self.finish(d, t, None, lvalue=True)

    def x_Call(self, node: TreeNode) -> DNode:
        callee, *args = node.children
        arg_d = [self.expr(a) for a in args]
        d = self.make(node)
        name = callee.label
        base = name.split("::")[-1]
        sym = self.lookup(base)
        cd = self.make(callee)
        d.children = [cd] + arg_d
        if sym is None and base in LIB_FUNCTIONS:
            ret, ptypes = LIB_FUNCTIONS[base]
            self.step(callee, "synthesized", "E → id ( A )", "E.type = id.returnType", f"library function {base}")
            if len(args) != len(ptypes):
                self.error(node, f"'{base}' takes {len(ptypes)} argument(s) but {len(args)} were given", len(base))
                return self.finish(d, "error")
            for a, ad in zip(args, arg_d):
                if ad.type not in SILENT and not is_num(ad.type):
                    self.error(a, f"'{base}' needs a number, not '{ad.type}'")
                    return self.finish(d, "error")
            if ret == "number":
                ret = promote(arg_d[0].type, arg_d[1].type) if all(is_num(x.type) for x in arg_d) else "int"
            self.finish(cd, f"{ret}(...)")
            return self.finish(d, ret)
        if sym is None:
            if base in LIBRARY_NAMES:
                self.finish(cd, "unknown")
                return self.finish(d, "unknown")
            visible = [n for _, tab in self.stack for n in tab] + list(LIB_FUNCTIONS)
            close = difflib.get_close_matches(name, visible, n=1, cutoff=0.6)
            hint = f" Did you mean '{close[0]}'?" if close else ""
            if name in self.later_functions:
                hint = f" It is defined later in the file; write a prototype before main."
            self.step(callee, "synthesized", "E → id ( A )", "E.type = id.returnType", "function NOT FOUND", False)
            self.error(callee, f"Function '{name}' is not declared.{hint}", len(name))
            self.finish(cd, "error")
            return self.finish(d, "error")
        sym.used = True
        if sym.kind != "function":
            self.step(callee, "synthesized", "E → id ( A )", "id must be a function", f"FAILS ({sym.kind})", False)
            self.error(callee, f"'{name}' is a {sym.kind}, not a function, so it cannot be called", len(name))
            self.finish(cd, sym.type)
            return self.finish(d, "error")
        sig = ", ".join(p[0] for p in sym.params)
        self.finish(cd, f"{sym.type}({sig})")
        n_given, n_need = len(args), len(sym.params)
        self.step(callee, "check", "E → id ( A )", f"count(A) = {n_need}", f"{n_given} given",
                  n_given == n_need)
        if n_given != n_need:
            self.error(node, f"Function '{name}' takes {n_need} argument(s) but {n_given} were given", len(name))
        else:
            for (ptype, pname, by_ref), a, ad in zip(sym.params, args, arg_d):
                if by_ref and not ad.lvalue:
                    self.error(a, f"Argument for the reference parameter '{pname}' must be a variable")
                    continue
                if ad.type in SILENT:
                    continue
                ok, warning = compatible(ptype, ad.type)
                self.step(a, "check", "E → id ( A )", f"compatible({ptype}, {ad.type})",
                          "ok" if ok and not warning else ("ok, but " + warning if ok else "FAILS"), ok)
                if not ok:
                    self.error(a, f"Argument '{pname}' of '{name}' expects '{ptype}' but got '{ad.type}'")
                else:
                    if warning and ad.value is None:
                        self.warn(a, warning.capitalize())
                    self.convert(ad, a, ptype, "argument")
        self.step(node, "synthesized", "E → id ( A )", "E.type = id.returnType", f"type={sym.type}")
        return self.finish(d, sym.type)


def analyze(ast: TreeNode, table: Optional[ScopeTable] = None) -> SemanticResult:
    """Run semantic analysis over a parsed program."""
    an = Analyzer(ast, table)
    try:
        decorated: Optional[DNode] = an.run()
    except RecursionError:  # absurdly deep nesting
        decorated = None
    diags = sorted(an.diags, key=lambda e: (e.line, e.col))
    return SemanticResult(decorated, diags, an.steps, an.symbols, an.conversions)
