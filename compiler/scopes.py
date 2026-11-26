"""Scoped symbol table (what Lecture 4 calls "Understanding Nested Levels").

Built from the AST after parsing. Every declaration is stored with the
attributes a compiler keeps: name, kind, type, scope level, address, array
bounds and (for functions) the parameter list. Each name that is *used* is
looked up the way the lecture describes: first in the current scope, then in
the parent scope, up to the global scope.

The scanner's flat table (`compiler/symbols.py`) knows names only. This one
knows what they mean, so it is the table semantic analysis will build on.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .ast_nodes import TreeNode
from .symbols import LIBRARY_NAMES

TYPE_SIZES = {
    "int": 4, "float": 4, "double": 8, "char": 1, "bool": 1, "short": 2, "long": 8,
    "string": 32, "void": 0,
}


def _size_of(type_name: str) -> int:
    words = type_name.replace("const", "").split()
    if not words:
        return 4
    if "double" in words:
        return 16 if "long" in words else 8
    if "long" in words and words.count("long") > 1:
        return 8
    for w in ("string", "float", "char", "bool", "short", "long", "int", "void"):
        if w in words:
            return TYPE_SIZES[w]
    return 4


@dataclass
class ScopeEntry:
    index: int
    name: str
    kind: str  # "variable" | "array" | "parameter" | "function" | "prototype"
    type: str
    level: int
    scope: str
    address: Optional[int]  # byte offset inside its scope's storage area (None for functions)
    size: int = 0
    storage: str = "automatic"  # "static" for globals, "const" for const variables
    lower: Optional[int] = None  # arrays
    upper: Optional[int] = None
    params: list[str] = field(default_factory=list)  # functions: ["int a", "float b"]
    line: int = 0
    col: int = 0
    note: str = ""


@dataclass
class Scope:
    id: int
    level: int
    name: str
    parent: Optional[int]
    line: int
    entries: list[ScopeEntry] = field(default_factory=list)
    next_offset: int = 0


@dataclass
class ScopeOp:
    """One operation on the scoped table - `insert x` or `lookup y` with the scopes searched."""

    step: int
    op: str  # "insert" | "lookup"
    name: str
    line: int
    col: int
    searched: list[str]  # scope names visited, innermost first
    result: str
    found: bool


@dataclass
class ScopeTable:
    scopes: list[Scope]
    ops: list[ScopeOp]

    @property
    def entries(self) -> list[ScopeEntry]:
        return [e for s in self.scopes for e in s.entries]

    @property
    def max_level(self) -> int:
        return max((s.level for s in self.scopes), default=1)


class _Builder:
    def __init__(self) -> None:
        self.scopes: list[Scope] = []
        self.ops: list[ScopeOp] = []
        self.stack: list[Scope] = []
        self.counter = 0
        self.frame: list[int] = [0]  # storage offset counter per function (globals at the bottom)

    # ---------------------------------------------------------------- scopes
    def push(self, name: str, line: int, new_frame: bool = False) -> Scope:
        parent = self.stack[-1].id if self.stack else None
        scope = Scope(len(self.scopes), len(self.stack) + 1, name, parent, line)
        self.scopes.append(scope)
        self.stack.append(scope)
        if new_frame:
            self.frame.append(0)
        return scope

    def pop(self, end_frame: bool = False) -> None:
        self.stack.pop()
        if end_frame:
            self.frame.pop()

    # ------------------------------------------------------------ operations
    def _step(self) -> int:
        return len(self.ops) + 1

    def lookup_local(self, name: str) -> Optional[ScopeEntry]:
        return next((e for e in self.stack[-1].entries if e.name == name), None)

    def declare(self, entry_kwargs: dict, line: int, col: int) -> ScopeEntry:
        scope = self.stack[-1]
        name = entry_kwargs["name"]
        clash = self.lookup_local(name)
        self.ops.append(ScopeOp(self._step(), "lookup", name, line, col, [scope.name],
                                "already declared in this scope" if clash else "not found here (ok to insert)",
                                clash is not None))
        entry = ScopeEntry(index=len(self.all_entries()) + 1, scope=scope.name, level=scope.level,
                           line=line, col=col, **{k: v for k, v in entry_kwargs.items()})
        if clash is not None:
            entry.note = f"redeclaration (first declared at {clash.line}:{clash.col})"
        scope.entries.append(entry)
        self.ops.append(ScopeOp(self._step(), "insert", name, line, col, [scope.name],
                                f"inserted into '{scope.name}' (level {scope.level})", False))
        return entry

    def all_entries(self) -> list[ScopeEntry]:
        return [e for s in self.scopes for e in s.entries]

    def use(self, name: str, line: int, col: int) -> None:
        searched: list[str] = []
        for scope in reversed(self.stack):
            searched.append(scope.name)
            hit = next((e for e in scope.entries if e.name == name), None)
            if hit is not None:
                where = "in the current scope" if scope is self.stack[-1] else f"in the parent scope '{scope.name}'"
                self.ops.append(ScopeOp(self._step(), "lookup", name, line, col, searched,
                                        f"found {where}: entry #{hit.index} ({hit.type})", True))
                return
        base = name.split("::")[0]
        if base in LIBRARY_NAMES:
            result, found = "found: standard library name", True
        else:
            result, found = "not found in any scope (undeclared)", False
        self.ops.append(ScopeOp(self._step(), "lookup", name, line, col, searched, result, found))

    # ------------------------------------------------------------------ walk
    def _addr(self, size: int) -> int:
        at = self.frame[-1]
        self.frame[-1] += size
        return at

    def walk(self, node: TreeNode) -> None:
        t = node.type
        if t == "Program":
            self.push("global", 0)
            for kid in node.children:
                self.walk(kid)
            self.pop()
        elif t in ("FunctionDef", "FunctionDecl"):
            self._function(node)
        elif t == "VarDecl":
            self._var_decl(node)
        elif t == "Block":
            self.push(f"block (line {self._first_line(node)})", self._first_line(node))
            for kid in node.children:
                self.walk(kid)
            self.pop()
        elif t == "For":
            self.push(f"for (line {self._first_line(node)})", self._first_line(node))
            for kid in node.children:
                self.walk(kid)
            self.pop()
        elif t == "Identifier":
            if node.token is not None:
                self.use(node.label, node.token.line, node.token.col)
        elif t == "Call":
            # children[0] is the function name; it is looked up like any other name
            for kid in node.children:
                self.walk(kid)
        else:
            for kid in node.children:
                self.walk(kid)

    @staticmethod
    def _first_line(node: TreeNode) -> int:
        stack = [node]
        while stack:
            cur = stack.pop()
            if cur.token is not None:
                return cur.token.line
            stack.extend(reversed(cur.children))
        return 0

    def _function(self, node: TreeNode) -> None:
        head = node.label.split(" ", 1)[1]  # "name : type"
        name, _, rtype = head.partition(" : ")
        tok = node.token
        line, col = (tok.line, tok.col) if tok else (0, 0)
        params = [k for k in node.children if k.type == "Param"]
        body = next((k for k in node.children if k.type == "Block"), None)
        pdesc = [self._param_text(p) for p in params]
        kind = "function" if node.type == "FunctionDef" else "prototype"
        entry = self.declare(dict(name=name, kind=kind, type=rtype, address=None, size=0,
                                  storage="static", params=pdesc), line, col)
        entry.note = (entry.note + "; " if entry.note else "") + f"{len(params)} parameter(s)"
        if body is None:
            return
        self.push(f"{name}()", line, new_frame=True)  # parameters + body share one scope
        for p in params:
            ptype, pname = self._split_param(p)
            if pname:
                size = _size_of(ptype)
                self.declare(dict(name=pname.rstrip("[]"), kind="parameter", type=ptype,
                                  address=self._addr(size), size=size, storage="automatic"),
                             p.token.line if p.token else line, p.token.col if p.token else col)
        for kid in body.children:
            self.walk(kid)
        self.pop(end_frame=True)

    @staticmethod
    def _split_param(p: TreeNode) -> tuple[str, str]:
        text = p.label[len("param "):] if p.label.startswith("param ") else p.label
        if p.token is not None and text.endswith(p.token.lexeme + ("[]" if text.endswith("[]") else "")):
            name = text[len(text) - len(p.token.lexeme) - (2 if text.endswith("[]") else 0):]
            return text[: len(text) - len(name)].strip(), name
        return text.strip(), ""

    def _param_text(self, p: TreeNode) -> str:
        ptype, pname = self._split_param(p)
        return f"{ptype} {pname}".strip()

    def _var_decl(self, node: TreeNode) -> None:
        type_name = node.label[len("declare "):]
        is_const = "const" in type_name.split()
        is_global = len(self.stack) == 1
        for decl in node.children:
            if decl.type != "Declarator" or decl.token is None:
                continue
            name = decl.token.lexeme
            elem = _size_of(type_name)
            is_array = "[" in decl.label
            lower = upper = None
            size = elem
            if is_array:
                size_group = next((k for k in decl.children if k.label == "size"), None)
                length = None
                if size_group and size_group.children and size_group.children[0].type == "IntLit":
                    try:
                        length = int(size_group.children[0].token.value)  # type: ignore[union-attr]
                    except (TypeError, ValueError):
                        length = None
                init = next((k for k in decl.children if k.type == "InitList"), None)
                if length is None and init is not None:
                    length = len(init.children)
                if length is not None:
                    lower, upper = 0, length - 1
                    size = elem * length
            # the initialiser may use names, so look them up before the new name exists
            for kid in decl.children:
                self.walk(kid)
            storage = "const" if is_const else ("static" if is_global else "automatic")
            self.declare(dict(
                name=name, kind="array" if is_array else "variable", type=type_name,
                address=self._addr(size), size=size, storage=storage, lower=lower, upper=upper,
            ), decl.token.line, decl.token.col)


def build_scope_table(ast: TreeNode) -> ScopeTable:
    builder = _Builder()
    try:
        builder.walk(ast)
    except RecursionError:  # absurdly deep nesting: keep what was collected so far
        pass
    return ScopeTable(builder.scopes, builder.ops)
