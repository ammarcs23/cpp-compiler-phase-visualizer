"""AJLang: a small programming language with its OWN compiler front end and middle.

AJLang is not translated to C++. It has its own phases:

    1. lexical analysis      scan()          tokens
    2. syntax analysis       _Parser         parse tree + abstract syntax tree (LL(1), recursive descent)
    3. semantic analysis     _Checker        symbol table, declared-before-use, block scopes, warnings
    4. intermediate code     _IcgGen         its own three-address code, generated from the AJLang AST

and then it joins the back end that the C++ compiler uses (a common back end, like GCC or LLVM):

    5. optimization          compiler.optimizer.optimize
    6. code generation       compiler.codegen.generate_code  (MiniASM, run by the simulator)

    let x = 5;            # declare a whole-number variable
    ask n;                # read a number
    while n > 0 { show n; n = n - 1; }
"""
from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Optional

from .ast_nodes import TreeNode
from .codegen import CodegenResult, generate_code
from .icg import FuncTriples, ICGResult, Instr, _number, _prune_labels, build_blocks, build_triples
from .optimizer import PASSES, OptResult, optimize

NAME = "AJLang"

# --------------------------------------------------------------------------- the six rules
RULES: tuple[tuple[str, str, str], ...] = (
    ("1", "Every statement ends with ;",
     "A statement is finished with a semicolon. Statements can be grouped with { and }. "
     "A # starts a comment that runs to the end of the line."),
    ("2", "Declare with let",
     "let x = 5;  creates a number variable (let x;  alone creates it with the value 0), let s = \"hi\";  creates a text variable (the type comes from the value). "
     "A name must be declared before it is used, "
     "and cannot be declared twice. A name declared inside { } lives only until the closing }. "
     "Names are case-sensitive (a and A are different) and start with a letter or _ ."),
    ("3", "Assign with =",
     "x = x + 1;  changes the value of a variable that was already declared (a number variable keeps numbers, a text "
     "variable keeps text). "
     "Expressions use + - * / % and brackets, with * / % binding tighter than + - ."),
    ("4", "Talk with show and ask",
     "show expr;  prints a number on its own line.  show \"some text\";  prints a text (a string in double quotes, "
     "on one line, without \" or \\ inside).  ask x;  reads a number from the user into x "
     "(if x is new, ask declares it, so no let is needed)."),
    ("5", "Choose with if / else",
     "if a < b { ... } else { ... }  The else part is optional. Braces are always required. "
     "Conditions compare two expressions with < > <= >= == !=, and may be written in brackets: if (a > 2) { ... }"),
    ("6", "Repeat with while, do-while and for",
     "while a < b { ... }  tests first.   do { ... } while a < b;  runs the block once, then tests.   "
     "for let i = 0; i < 5; i = i + 1 { ... }  start; test; step. A name made in the for header lives only inside the loop."),
)

GRAMMAR = """Program  -> StmtList
StmtList -> Stmt StmtList | ε
Stmt     -> let id LetTail ; | id = Value ; | show Value ; | ask id ; | if Cond Block ElsePart | while Cond Block | do Block while Cond ; | for Init ; Cond ; Step Block
LetTail  -> = Value | ε
Init     -> let id = Value | id = Value
Step     -> id = Value
ElsePart -> else Block | ε
Block    -> { StmtList }
Cond     -> Expr Rel Expr
Rel      -> < | > | <= | >= | == | !=
Value    -> str | Expr
Expr     -> Term Expr'
Expr'    -> + Term Expr' | - Term Expr' | ε
Term     -> Factor Term'
Term'    -> * Factor Term' | / Factor Term' | % Factor Term' | ε
Factor   -> ( Expr ) | num | id"""

GRAMMAR_SENTENCE = "let id = num ; while id > num { show id ; id = id - num ; }"

EXAMPLES: dict[str, str] = {
    "Hello: show a sum": (
        "# my first AJLang program\nlet a = 4;\nlet b = 6;\nshow a + b * 2;\n"),
    "Countdown (while)": (
        "let n = 5;\nwhile n > 0 {\n    show n;\n    n = n - 1;\n}\n"),
    "Bigger of two (if / else, ask)": (
        "ask a;\nask b;\nif a > b {\n    show a;\n} else {\n    show b;\n}\n"),
    "Sum of 1 to n": (
        "ask n;\nlet total = 0;\nlet i = 1;\nwhile i <= n {\n    total = total + i;\n    i = i + 1;\n}\nshow total;\n"),
    "Factorial": (
        "ask n;\nlet f = 1;\nwhile n > 1 {\n    f = f * n;\n    n = n - 1;\n}\nshow f;\n"),
    "Optimizer demo (folding, dead code)": (
        "ask n;\nlet unused = 3 * 4;\nlet k = 2 + 3;\nshow n * k + 0;\n"),
    "Dead code: unused variables": (
        "let a = 5;\nlet b = a * 2;     # b is never used\nlet c = 100;        # c is never used\nshow a;\n"),
    "Dead code: never-shown value": (
        "ask n;\nlet t = n * 3;      # t is computed but never shown\nt = t + 1;\nshow n;\n"),
    "Dead code: unreachable if": (
        "let x = 1;\nif 1 > 2 {         # always false\n    x = 99;\n    show x;\n}\nshow x;\n"),
    "Text: show messages": (
        "ask a;\nif a > 2 {\n    show \"a is greater\";\n} else {\n    show \"a is small\";\n}\nshow a;\n"),
    "Do-while loop": (
        "let n = 1;\ndo {\n    show n;\n    n = n * 2;\n} while n < 100;\n"),
    "For loop: table of 7": (
        "for let i = 1; i <= 10; i = i + 1 {\n    show 7 * i;\n}\n"),
    "Text variables": (
        "let greeting = \"hello\";\nlet name = \"Ammar\";\nshow greeting;\nshow name;\nname = \"Dr. Shafina\";\nshow name;\n"),
    "Error: text and number mixed": "let s = \"hi\";\nlet n = 5;\ns = n;\nshow s + 1;\n",
    "Error: undeclared name": "let a = 1;\nshow a + b;\n",
    "Error: name used outside its block": "let a = 1;\nif a > 0 {\n    let t = 5;\n}\nshow t;\n",
    "Error: missing semicolon": "let a = 1\nshow a;\n",
}

KEYWORDS = {"let", "show", "ask", "if", "else", "while", "do", "for"}
_TWO = {"<=", ">=", "==", "!="}
_ONE = set("+-*/%()<>={};")
_NEGATE = {"<": ">=", ">": "<=", "<=": ">", ">=": "<", "==": "!=", "!=": "=="}


# --------------------------------------------------------------------------- data
@dataclass
class Tok:
    kind: str     # keyword | id | num | op | eof
    text: str
    line: int
    col: int


@dataclass
class Problem:
    line: int
    col: int
    message: str
    phase: str    # lexical | syntax | semantic
    warning: bool = False
    length: int = 1

    def __str__(self) -> str:
        kind = "warning" if self.warning else "error"
        return f"{self.phase} {kind} at line {self.line}, column {self.col}: {self.message}"


@dataclass
class AJSymbol:
    name: str
    line: int
    col: int
    level: int            # 1 = top level, 2 = inside one block, ...
    how: str              # "let" or "ask"
    type: str = "int"
    uses: int = 0
    assigns: int = 0


@dataclass
class AJCompilation:
    """Everything the AJLang page shows. Same idea as CompilationResult for C++."""
    source: str
    tokens: list[Tok] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    parse_tree: Optional[TreeNode] = None
    ast: Optional[TreeNode] = None
    symbols: list[AJSymbol] = field(default_factory=list)
    icg: Optional[ICGResult] = None
    opt: Optional[OptResult] = None
    codegen: Optional[CodegenResult] = None
    codegen_error: str = ""
    status: dict[str, str] = field(default_factory=dict)
    positions: dict[int, tuple[int, int, int]] = field(default_factory=dict)  # id(ast node) -> line, col, length

    @property
    def errors(self) -> list[Problem]:
        return [p for p in self.problems if not p.warning]

    @property
    def warnings(self) -> list[Problem]:
        return [p for p in self.problems if p.warning]

    @property
    def ok(self) -> bool:
        return not self.errors


# --------------------------------------------------------------------------- phase 1: scanner
def scan(src: str) -> tuple[list[Tok], list[Problem]]:
    toks: list[Tok] = []
    errs: list[Problem] = []
    i, line, col = 0, 1, 1
    n = len(src)
    while i < n:
        ch = src[i]
        if ch == "\n":
            i, line, col = i + 1, line + 1, 1
        elif ch in " \t\r":
            i, col = i + 1, col + 1
        elif ch == "#":
            while i < n and src[i] != "\n":
                i, col = i + 1, col + 1
        elif ch.isdigit():
            j = i
            while j < n and src[j].isdigit():
                j += 1
            if j < n and (src[j].isalpha() or src[j] == "_"):
                errs.append(Problem(line, col, f"a number cannot be followed by letters ('{src[i:j + 1]}')", "lexical"))
                while j < n and (src[j].isalnum() or src[j] == "_"):
                    j += 1
            else:
                toks.append(Tok("num", src[i:j], line, col))
            col += j - i
            i = j
        elif ch == '"':
            j = i + 1
            while j < n and src[j] not in '"\n':
                j += 1
            if j >= n or src[j] == "\n":
                errs.append(Problem(line, col, "text is not closed: add a closing \" on the same line", "lexical", length=j - i))
            elif "\\" in src[i:j]:
                errs.append(Problem(line, col, "a backslash inside text is not supported", "lexical", length=j - i + 1))
                j += 1
            else:
                toks.append(Tok("str", src[i:j + 1], line, col))
                j += 1
            col += j - i
            i = j
        elif ch.isalpha() or ch == "_":
            j = i
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            word = src[i:j]
            toks.append(Tok("keyword" if word in KEYWORDS else "id", word, line, col))
            col += j - i
            i = j
        elif src[i:i + 2] in _TWO:
            toks.append(Tok("op", src[i:i + 2], line, col))
            i, col = i + 2, col + 2
        elif ch in _ONE:
            toks.append(Tok("op", ch, line, col))
            i, col = i + 1, col + 1
        else:
            errs.append(Problem(line, col, f"unknown character '{ch}'", "lexical"))
            i, col = i + 1, col + 1
    toks.append(Tok("eof", "end of file", line, col))
    return toks, errs


class _Stop(Exception):
    pass


# --------------------------------------------------------------------------- phase 2: parser
def _nt(label: str, *kids: TreeNode) -> TreeNode:
    return TreeNode(label, "nonterminal", [k for k in kids if k is not None])


def _term(text: str) -> TreeNode:
    return TreeNode(text, "terminal")


def _eps() -> TreeNode:
    return TreeNode("ε", "terminal")


class _Parser:
    """Recursive descent: one function per grammar rule, one token of lookahead (the grammar is LL(1)).

    Every function returns two trees: the parse tree (one node per grammar symbol) and the AST (what the
    program means). After a syntax error the parser skips to the next ';' or '}' and carries on."""

    def __init__(self, toks: list[Tok]) -> None:
        self.toks = toks
        self.p = 0
        self.problems: list[Problem] = []
        self.pos: dict[int, tuple[int, int, int]] = {}

    @property
    def cur(self) -> Tok:
        return self.toks[self.p]

    def _is(self, text: str) -> bool:
        t = self.cur
        return t.text == text and t.kind in ("keyword", "op")

    def _fail(self, msg: str, tok: Optional[Tok] = None) -> None:
        t = tok or self.cur
        self.problems.append(Problem(t.line, t.col, msg, "syntax", length=max(1, len(t.text) if t.kind != "eof" else 1)))
        raise _Stop

    def _expect(self, text: str, why: str = "") -> TreeNode:
        if not self._is(text):
            if text == ";" and self.p > 0:  # a missing ';' is reported where the statement ended
                prev = self.toks[self.p - 1]
                self._fail(f"expected ';' after '{prev.text}' (found '{self.cur.text}')", prev)
            self._fail(f"expected '{text}'{(' ' + why) if why else ''} but found '{self.cur.text}'")
        self.p += 1
        return _term(text)

    def _ast(self, label: str, kind: str, typ: str, tok: Tok, *kids: TreeNode) -> TreeNode:
        node = TreeNode(label, kind, list(kids), None, typ)
        self.pos[id(node)] = (tok.line, tok.col, max(1, len(tok.text)))
        return node

    # Program -> StmtList
    def program(self) -> tuple[TreeNode, TreeNode]:
        ptree, stmts = self.stmt_list(top=True)
        root = TreeNode("Program", "stmt", stmts, None, "Program")
        self.pos[id(root)] = (1, 1, 1)
        return _nt("Program", ptree), root

    # StmtList -> Stmt StmtList | ε      (ε when the next token is } or the end of the file)
    def stmt_list(self, top: bool = False) -> tuple[TreeNode, list[TreeNode]]:
        trees: list[TreeNode] = []
        asts: list[TreeNode] = []
        while True:
            if self.cur.kind == "eof" or self._is("}"):
                if top and self._is("}"):
                    self.problems.append(Problem(self.cur.line, self.cur.col, "'}' without a matching '{'", "syntax"))
                    self.p += 1
                    continue
                break
            start = self.p
            try:
                t, a = self.stmt()
                trees.append(t)
                asts.append(a)
            except _Stop:
                self._sync(start)
        # right-nested StmtList chain, as the grammar says
        node = _nt("StmtList", _eps())
        for t in reversed(trees):
            node = _nt("StmtList", t, node)
        return node, asts

    def _sync(self, start: int) -> None:
        """Panic mode: skip to just after the next ';', or stop in front of a '}' ."""
        while self.cur.kind != "eof" and not self._is("}"):
            if self._is(";"):
                self.p += 1
                break
            self.p += 1
        if self.p == start:  # always make progress
            self.p += 1

    def stmt(self) -> tuple[TreeNode, TreeNode]:
        t = self.cur
        if self._is("let"):
            self.p += 1
            name = self._ident("after 'let'")
            if self._is(";"):                      # LetTail -> ε :  let a;   (the value is 0)
                semi = self._expect(";")
                node = self._ast("let", "stmt", "Let", t, self._id_ast(name))
                return _nt("Stmt", _term("let"), _term(name.text), _nt("LetTail", _eps()), semi), node
            eq = self._expect("=", "or ';' after the name")
            pe, ae = self.value()
            semi = self._expect(";")
            node = self._ast("let", "stmt", "Let", t, self._id_ast(name), ae)
            return _nt("Stmt", _term("let"), _term(name.text), _nt("LetTail", eq, pe), semi), node
        if self._is("show"):
            self.p += 1
            pe, ae = self.value()
            semi = self._expect(";")
            return _nt("Stmt", _term("show"), pe, semi), self._ast("show", "stmt", "Show", t, ae)
        if self._is("ask"):
            self.p += 1
            name = self._ident("after 'ask'")
            semi = self._expect(";")
            return (_nt("Stmt", _term("ask"), _term(name.text), semi),
                    self._ast("ask", "stmt", "Ask", t, self._id_ast(name)))
        if self._is("if"):
            self.p += 1
            pc, ac = self.cond()
            pb, ab = self.block()
            pe_nodes = [_term("if"), pc, pb]
            kids = [ac, ab]
            if self._is("else"):
                self.p += 1
                pb2, ab2 = self.block()
                pe_nodes.append(_nt("ElsePart", _term("else"), pb2))
                kids.append(ab2)
            else:
                pe_nodes.append(_nt("ElsePart", _eps()))
            return _nt("Stmt", *pe_nodes), self._ast("if", "stmt", "If", t, *kids)
        if self._is("while"):
            self.p += 1
            pc, ac = self.cond()
            pb, ab = self.block()
            return _nt("Stmt", _term("while"), pc, pb), self._ast("while", "stmt", "While", t, ac, ab)
        if self._is("do"):
            self.p += 1
            pb, ab = self.block()
            w = self._expect("while", "after the block of a do-loop")
            pc, ac = self.cond()
            semi = self._expect(";")
            return _nt("Stmt", _term("do"), pb, w, pc, semi), self._ast("do", "stmt", "DoWhile", t, ab, ac)
        if self._is("for"):
            self.p += 1
            paren = self._is("(")
            if paren:
                self.p += 1
            pi, ai = self.for_part(True)
            s1 = self._expect(";", "after the start of the for loop")
            pc, ac = self.cond()
            s2 = self._expect(";", "after the test of the for loop")
            ps, as_ = self.for_part(False)
            if paren:
                self._expect(")")
            pb, ab = self.block()
            return (_nt("Stmt", _term("for"), pi, s1, pc, s2, ps, pb),
                    self._ast("for", "stmt", "For", t, ai, ac, as_, ab))
        if t.kind == "id":
            self.p += 1
            eq = self._expect("=", "to assign a value")
            pe, ae = self.value()
            semi = self._expect(";")
            node = self._ast("=", "stmt", "Assign", t, self._id_ast(t), ae)
            return _nt("Stmt", _term(t.text), eq, pe, semi), node
        self._fail(f"a statement cannot start with '{t.text}'")
        raise _Stop

    def for_part(self, init: bool) -> tuple[TreeNode, TreeNode]:
        """Init -> let id = Value | id = Value ;  Step -> id = Value"""
        t = self.cur
        if init and self._is("let"):
            self.p += 1
            name = self._ident("after 'let'")
            eq = self._expect("=")
            pe, ae = self.value()
            return (_nt("Init", _term("let"), _term(name.text), eq, pe),
                    self._ast("let", "stmt", "Let", t, self._id_ast(name), ae))
        name = self._ident("to assign in the for loop")
        eq = self._expect("=", "to assign a value")
        pe, ae = self.value()
        return (_nt("Init" if init else "Step", _term(name.text), eq, pe),
                self._ast("=", "stmt", "Assign", name, self._id_ast(name), ae))

    def block(self) -> tuple[TreeNode, TreeNode]:
        open_tok = self.cur
        o = self._expect("{", "to start the block")
        ptree, stmts = self.stmt_list()
        c = self._expect("}", "to close the block")
        node = self._ast("block", "stmt", "Block", open_tok, *stmts)
        return _nt("Block", o, ptree, c), node

    def cond(self) -> tuple[TreeNode, TreeNode]:
        """Cond -> Expr Rel Expr. As a convenience the whole condition may also be in brackets:  if (a > 2) { }
        (the parser tries the bracketed form first and goes back if it does not fit)."""
        if self._is("("):
            start, nprob = self.p, len(self.problems)
            try:
                self.p += 1
                pc, ac = self._cond_core()
                if not self._is(")"):
                    raise _Stop
                self.p += 1
                return _nt("Cond", _term("("), pc, _term(")")), ac
            except _Stop:
                self.p = start
                del self.problems[nprob:]
        return self._cond_core()

    def _cond_core(self) -> tuple[TreeNode, TreeNode]:
        pa, aa = self.expr()
        if not (self.cur.kind == "op" and self.cur.text in _NEGATE):
            self._fail(f"expected a comparison (< > <= >= == !=) but found '{self.cur.text}'")
        op = self.cur
        self.p += 1
        pb, ab = self.expr()
        node = self._ast(op.text, "operator", "Cond", op, aa, ab)
        return _nt("Cond", pa, _nt("Rel", _term(op.text)), pb), node

    # Value -> str | Expr
    def value(self) -> tuple[TreeNode, TreeNode]:
        if self.cur.kind == "str":
            t = self.cur
            self.p += 1
            return _nt("Value", _term(t.text)), self._ast(t.text, "literal", "String", t)
        pe, ae = self.expr()
        return _nt("Value", pe), ae

    # Expr -> Term Expr' ;  Expr' -> + Term Expr' | - Term Expr' | ε   (the AST is left-associative)
    def expr(self) -> tuple[TreeNode, TreeNode]:
        pt, left = self.term()
        ops: list[tuple[Tok, TreeNode, TreeNode]] = []
        while self._is("+") or self._is("-"):
            op = self.cur
            self.p += 1
            p2, a2 = self.term()
            ops.append((op, p2, a2))
            left = self._ast(op.text, "operator", "BinaryOp", op, left, a2)
        tail = _nt("Expr'", _eps())
        for op, p2, _a in reversed(ops):
            tail = _nt("Expr'", _term(op.text), p2, tail)
        return _nt("Expr", pt, tail), left

    def term(self) -> tuple[TreeNode, TreeNode]:
        pf, left = self.factor()
        ops: list[tuple[Tok, TreeNode]] = []
        while self._is("*") or self._is("/") or self._is("%"):
            op = self.cur
            self.p += 1
            p2, a2 = self.factor()
            ops.append((op, p2))
            left = self._ast(op.text, "operator", "BinaryOp", op, left, a2)
        tail = _nt("Term'", _eps())
        for op, p2 in reversed(ops):
            tail = _nt("Term'", _term(op.text), p2, tail)
        return _nt("Term", pf, tail), left

    def factor(self) -> tuple[TreeNode, TreeNode]:
        t = self.cur
        if self._is("("):
            self.p += 1
            pe, ae = self.expr()
            close = self._expect(")")
            return _nt("Factor", _term("("), pe, close), ae
        if t.kind == "num":
            self.p += 1
            return _nt("Factor", _term(t.text)), self._ast(t.text, "literal", "Number", t)
        if t.kind == "id":
            self.p += 1
            return _nt("Factor", _term(t.text)), self._id_ast(t)
        self._fail(f"expected a number, a name or '(' but found '{t.text}'"
                   + (" (text can only be used directly after show)" if t.kind == "str" else ""))
        raise _Stop

    def _ident(self, where: str) -> Tok:
        if self.cur.kind != "id":
            self._fail(f"expected a name {where} but found '{self.cur.text}'")
        t = self.cur
        self.p += 1
        return t

    def _id_ast(self, t: Tok) -> TreeNode:
        return self._ast(t.text, "ident", "Identifier", t)


# --------------------------------------------------------------------------- phase 3: semantic analysis
class _Checker:
    """Symbol table with block scopes and two types: int (numbers) and text. Rule 2: declare before use, never twice,
    and a name lives in its block."""

    def __init__(self, pos: dict[int, tuple[int, int, int]]) -> None:
        self.pos = pos
        self.problems: list[Problem] = []
        self.scopes: list[dict[str, AJSymbol]] = [{}]
        self.symbols: list[AJSymbol] = []
        self.all_names: set[str] = set()
        self.name_type: dict[str, str] = {}   # the back end keeps one type per name

    def _p(self, node: TreeNode) -> tuple[int, int, int]:
        return self.pos.get(id(node), (1, 1, 1))

    def err(self, node: TreeNode, msg: str) -> None:
        line, col, ln = self._p(node)
        self.problems.append(Problem(line, col, msg, "semantic", length=ln))

    def lookup(self, name: str) -> Optional[AJSymbol]:
        for sc in reversed(self.scopes):
            if name in sc:
                return sc[name]
        return None

    def declare(self, node: TreeNode, how: str, typ: str) -> Optional[AJSymbol]:
        line, col, ln = self._p(node)
        old = self.name_type.get(node.label)
        if old is not None and old != typ:
            self.err(node, f"the name '{node.label}' is already used for a {old} variable elsewhere in the program; "
                           f"use another name for this {typ} variable")
            return None
        sym = AJSymbol(node.label, line, col, len(self.scopes), how, typ)
        self.scopes[-1][node.label] = sym
        self.symbols.append(sym)
        self.all_names.add(node.label)
        self.name_type[node.label] = typ
        return sym

    def hint(self, name: str) -> str:
        visible = [n for sc in self.scopes for n in sc]
        for n in visible:
            if n.lower() == name.lower():
                return f" Did you mean '{n}'? (names are case-sensitive)"
        close = difflib.get_close_matches(name, visible, n=1, cutoff=0.7)
        if close:
            return f" Did you mean '{close[0]}'?"
        if name in self.all_names:
            return " It was declared inside a block and is not visible here."
        return ""

    def use(self, node: TreeNode, assign: bool = False) -> Optional[AJSymbol]:
        sym = self.lookup(node.label)
        if sym is None:
            self.err(node, f"'{node.label}' is used before it is declared (use let)." + self.hint(node.label))
            return None
        if assign:
            sym.assigns += 1
        else:
            sym.uses += 1
        return sym

    # ---- expressions: returns the type ("int", "text") or "" after an error
    def expr(self, n: TreeNode) -> str:
        if n.type == "Number":
            return "int"
        if n.type == "String":
            return "text"
        if n.type == "Identifier":
            sym = self.use(n)
            return sym.type if sym else ""
        a, b = self.expr(n.children[0]), self.expr(n.children[1])
        for side, ty in ((n.children[0], a), (n.children[1], b)):
            if ty == "text":
                self.err(side, f"'{n.label}' works on numbers only, but this is text")
        r = n.children[1]
        if n.label in ("/", "%") and r.type == "Number" and int(r.label) == 0:
            self.err(r, "division by zero")
        return "int" if a == b == "int" else ""

    def let(self, n: TreeNode) -> None:
        ty = self.expr(n.children[1]) if len(n.children) > 1 else "int"   # 'let a;' is a number, 0
        name = n.children[0]
        if self.lookup(name.label) is not None:
            self.err(name, f"'{name.label}' is already declared")
        elif ty:
            self.declare(name, "let", ty)

    def assign(self, n: TreeNode) -> None:
        ty = self.expr(n.children[1])
        sym = self.use(n.children[0], assign=True)
        if sym and ty and sym.type != ty:
            self.err(n.children[1], f"'{sym.name}' holds {sym.type}, so it cannot be given {ty}"
                     + (" (use another variable for text)" if ty == "text" else ""))

    def stmt(self, n: TreeNode) -> None:
        t = n.type
        if t == "Let":
            self.let(n)
        elif t == "Assign":
            self.assign(n)
        elif t == "Show":
            self.expr(n.children[0])
        elif t == "Ask":
            name = n.children[0]
            sym = self.lookup(name.label)
            if sym is None:
                s2 = self.declare(name, "ask", "int")
                if s2:
                    s2.assigns += 1
            elif sym.type != "int":
                self.err(name, f"ask reads a number, but '{name.label}' is a text variable")
            else:
                sym.assigns += 1
        elif t == "If":
            self.cond(n.children[0])
            self.block(n.children[1])
            if len(n.children) > 2:
                self.block(n.children[2])
        elif t == "While":
            self.cond(n.children[0])
            self.block(n.children[1])
        elif t == "DoWhile":
            self.block(n.children[0])
            self.cond(n.children[1])
        elif t == "For":
            self.scopes.append({})            # the loop variable lives only inside the loop
            init, cond, step, body = n.children
            self.stmt(init)
            self.cond(cond)
            self.stmt(step)
            self.block(body)
            self.scopes.pop()

    def cond(self, n: TreeNode) -> None:
        for side in n.children:
            if self.expr(side) == "text":
                self.err(side, "a condition compares numbers; text cannot be compared")

    def block(self, n: TreeNode) -> None:
        self.scopes.append({})
        for s in n.children:
            self.stmt(s)
        self.scopes.pop()

    def run(self, root: TreeNode) -> None:
        for s in root.children:
            self.stmt(s)
        for sym in self.symbols:
            if sym.uses == 0:
                self.problems.append(Problem(sym.line, sym.col, f"'{sym.name}' is declared but never used", "semantic",
                                             warning=True, length=len(sym.name)))


# --------------------------------------------------------------------------- phase 4: intermediate code
class _IcgGen:
    """AJLang AST -> three-address code. Same instruction format as the C++ compiler, so the optimizer and the
    code generator can be shared. Each instruction remembers the AJLang grammar rule and action that made it."""

    FUNC = "main"

    def __init__(self, pos: dict[int, tuple[int, int, int]]) -> None:
        self.pos = pos
        self.out: list[Instr] = []
        self.ntemp = 0
        self.nlabel = 0
        self.types: dict[str, str] = {f"ret:{self.FUNC}": "int"}
        self.here = (1, 1, 1)
        self.node = ""

    def emit(self, op: str, a1: str = "", a2: str = "", res: str = "", sym: str = "", rule: str = "", act: str = "") -> None:
        self.out.append(Instr(op, a1, a2, res, sym, self.FUNC, -1, *self.here, self.node, rule, act))

    def temp(self) -> str:
        self.ntemp += 1
        return f"t{self.ntemp}"

    def label(self) -> str:
        self.nlabel += 1
        return f"L{self.nlabel}"

    def at(self, n: TreeNode) -> None:
        self.here = self.pos.get(id(n), self.here)
        self.node = n.label

    # ---- expressions: the value ends up in `dest` if given, otherwise in a constant, a name or a new temporary
    def expr(self, n: TreeNode, dest: Optional[str] = None) -> str:
        saved = (self.here, self.node)
        self.at(n)
        if n.type in ("Number", "String"):
            addr = n.label
        elif n.type == "Identifier":
            addr = n.label
        else:
            a = self.expr(n.children[0])
            b = self.expr(n.children[1])
            addr = dest or self.temp()
            self.at(n)
            self.emit("bin", a, b, addr, n.label, "Expr → Term op Term",
                      "E.addr = new Temp();  gen( E.addr '=' E1.addr op E2.addr )")
            self.here, self.node = saved
            return addr
        self.here, self.node = saved
        if dest is not None and dest != addr:
            self.emit("copy", addr, "", dest, "", "Stmt → id = Expr ;", "gen( id.addr '=' Expr.addr )")
        return addr

    def jump_if_false(self, c: TreeNode, target: str) -> None:
        """Condition -> 'if a !rel b goto target' (the true case falls through)."""
        a = self.expr(c.children[0])
        b = self.expr(c.children[1])
        self.at(c)
        self.emit("if", a, b, target, _NEGATE[c.label], "Cond → Expr rel Expr",
                  "B.true falls through, so test the opposite relation:  gen( 'if' E1.addr !rel E2.addr 'goto' B.false )")

    def stmt(self, n: TreeNode) -> None:
        self.at(n)
        t = n.type
        if t in ("Let", "Assign"):
            dest = n.children[0].label
            self.types.setdefault(f"{self.FUNC}:{dest}", self.type_of(n.children[1]) if len(n.children) > 1 else "int")
            rule = "Stmt → let id = Expr ;" if t == "Let" else "Stmt → id = Expr ;"
            if len(n.children) == 1:                  # let a;  ->  a = 0
                self.emit("copy", "0", "", dest, "", "Stmt → let id ;", "gen( id.addr '=' 0 )   (a new number starts at 0)")
                return
            val = n.children[1]
            if val.type == "BinaryOp":
                self.expr(val, dest)
            else:
                addr = self.expr(val)
                self.at(n)
                self.emit("copy", addr, "", dest, "", rule, "gen( id.addr '=' Expr.addr )")
        elif t == "Show":
            arg = n.children[0]
            addr = self.expr(arg)
            self.at(n)
            self.emit("print", addr, rule="Stmt → show Arg ;",
                      act="gen( 'print' str.lexeme )" if arg.type == "String" else "gen( 'print' Expr.addr )")
            self.emit("print", "endl", rule="Stmt → show Arg ;", act="gen( 'print' 'endl' )   (a new line)")
        elif t == "Ask":
            name = n.children[0].label
            self.types.setdefault(f"{self.FUNC}:{name}", "int")
            self.emit("read", res=name, rule="Stmt → ask id ;", act="gen( 'read' id.addr )")
        elif t == "While":
            begin, after = self.label(), self.label()
            self.emit("label", res=begin, rule="Stmt → while Cond Block", act="begin = newlabel();  label( begin ) before Cond")
            self.jump_if_false(n.children[0], after)
            self.block(n.children[1])
            self.at(n)
            self.emit("goto", res=begin, rule="Stmt → while Cond Block", act="gen( 'goto' begin ) after Block")
            self.emit("label", res=after, rule="Stmt → while Cond Block", act="label( S.next ) = B.false")
        elif t == "DoWhile":
            begin = self.label()
            self.emit("label", res=begin, rule="Stmt → do Block while Cond ;", act="begin = newlabel();  label( begin ) before the Block")
            self.block(n.children[0])
            self.jump_if_true(n.children[1], begin)
        elif t == "For":
            init, cond, step, body = n.children
            begin, after = self.label(), self.label()
            self.stmt(init)
            self.emit("label", res=begin, rule="Stmt → for Init ; Cond ; Step Block", act="begin = newlabel();  label( begin ) after Init")
            self.jump_if_false(cond, after)
            self.block(body)
            self.stmt(step)
            self.at(n)
            self.emit("goto", res=begin, rule="Stmt → for Init ; Cond ; Step Block", act="gen( 'goto' begin ) after Step")
            self.emit("label", res=after, rule="Stmt → for Init ; Cond ; Step Block", act="label( S.next ) = Cond.false")
        elif t == "If":
            has_else = len(n.children) > 2
            else_l = self.label()
            end_l = self.label() if has_else else else_l
            self.jump_if_false(n.children[0], else_l)
            self.block(n.children[1])
            if has_else:
                self.at(n)
                self.emit("goto", res=end_l, rule="Stmt → if Cond Block else Block", act="gen( 'goto' S.next ) after the then-part")
                self.emit("label", res=else_l, rule="Stmt → if Cond Block else Block", act="label( B.false ) before the else-part")
                self.block(n.children[2])
                self.at(n)
                self.emit("label", res=end_l, rule="Stmt → if Cond Block else Block", act="label( S.next )")
            else:
                self.emit("label", res=else_l, rule="Stmt → if Cond Block", act="label( B.false ) = S.next")

    def type_of(self, n: TreeNode) -> str:
        if n.type == "String":
            return "string"
        if n.type == "Identifier":
            return self.types.get(f"{self.FUNC}:{n.label}", "int")
        return "int"

    def jump_if_true(self, c: TreeNode, target: str) -> None:
        a = self.expr(c.children[0])
        b = self.expr(c.children[1])
        self.at(c)
        self.emit("if", a, b, target, c.label, "Cond → Expr rel Expr",
                  "jump back while the condition is true:  gen( 'if' E1.addr rel E2.addr 'goto' begin )")

    def block(self, n: TreeNode) -> None:
        for s in n.children:
            self.stmt(s)

    def run(self, root: TreeNode) -> ICGResult:
        self.here = self.pos.get(id(root), (1, 1, 1))
        self.node = "Program"
        self.emit("func", res=self.FUNC, rule="Program → StmtList", act="gen( 'func' main ':' )")
        for s in root.children:
            self.stmt(s)
        self.here, self.node = (1, 1, 1), "Program"
        self.emit("ret", "0", rule="Program → StmtList", act="gen( 'return' 0 )   (the end of the program)")
        self.emit("endfunc", res=self.FUNC, rule="Program → StmtList", act="gen( 'end' main )")
        code = _prune_labels(self.out)
        _number(code)
        multi: set[str] = set()
        trip = build_triples(code, multi, 0)
        ind = build_triples(code, multi, 100)
        ft = FuncTriples(self.FUNC, trip, ind, [(k, f"({t.no})") for k, t in enumerate(ind)])
        return ICGResult(code, [self.FUNC], [ft], build_blocks(code), None, [], self.ntemp, multi, self.types)


# --------------------------------------------------------------------------- the whole AJLang pipeline
def _passes(optimize_on: bool, dead_code: bool) -> Optional[set[str]]:
    if optimize_on and dead_code:
        return None                       # every pass
    if not optimize_on:
        return set()
    return {k for k, *_ in PASSES if k != "dce"}


def compile_aj(src: str, optimize_on: bool = True, dead_code: bool = True) -> AJCompilation:
    """Run all six phases on an AJLang program (the last two are shared with the C++ compiler).

    optimize_on=False skips every optimization pass; dead_code=False switches off only dead code elimination."""
    res = AJCompilation(src)
    st = res.status = {k: "pending" for k in ("lexical", "syntax", "semantic", "icg", "optimize", "codegen")}
    toks, lex_errs = scan(src)
    res.tokens = toks
    res.problems += lex_errs
    if lex_errs:
        st["lexical"] = "error"
        for k in ("syntax", "semantic", "icg", "optimize", "codegen"):
            st[k] = "skipped"
        return res
    st["lexical"] = "ok"

    ps = _Parser(toks)
    ptree, ast = ps.program()
    res.parse_tree, res.ast, res.positions = ptree, ast, ps.pos
    res.problems += ps.problems
    if ps.problems:
        st["syntax"] = "error"
        for k in ("semantic", "icg", "optimize", "codegen"):
            st[k] = "skipped"
        return res
    st["syntax"] = "ok"

    ck = _Checker(ps.pos)
    ck.run(ast)
    res.symbols = ck.symbols
    res.problems += ck.problems
    if any(not p.warning for p in ck.problems):
        st["semantic"] = "error"
        for k in ("icg", "optimize", "codegen"):
            st[k] = "skipped"
        return res
    st["semantic"] = "warning" if ck.problems else "ok"

    res.icg = _IcgGen(ps.pos).run(ast)
    st["icg"] = "ok"
    res.opt = optimize(res.icg, [], _passes(optimize_on, dead_code))   # shared back end
    st["optimize"] = "ok"
    try:
        res.codegen = generate_code(res.opt.after)
        st["codegen"] = "warning" if res.codegen.notes else "ok"
    except Exception as e:  # never let a generator bug break the other phases
        res.codegen_error = f"{type(e).__name__}: {e}"
        st["codegen"] = "error"
    return res


# --------------------------------------------------------------------------- C++ text (used only by the tests)
def to_cpp(ast: TreeNode) -> str:
    """The same program as C++. Not used by the application any more: the tests run the C++ compiler on this text
    and compare its output with the output of AJLang's own compiler."""
    lines: list[str] = []
    declared: list[set[str]] = [set()]
    text_names: set[str] = set()

    def is_text(n: TreeNode) -> bool:
        return n.type == "String" or (n.type == "Identifier" and n.label in text_names)

    def ex(n: TreeNode) -> str:
        if n.type in ("Number", "Identifier", "String"):
            return n.label
        return f"({ex(n.children[0])} {n.label} {ex(n.children[1])})"

    def decl(n: TreeNode) -> str:
        name = n.children[0].label
        if len(n.children) == 1:
            declared[-1].add(name)
            return f"int {name} = 0"
        val = n.children[1]
        if is_text(val):
            text_names.add(name)
        declared[-1].add(name)
        return f"{'string' if is_text(val) else 'int'} {name} = {ex(val)}"

    def cond(c: TreeNode) -> str:
        return f"{ex(c.children[0])} {c.label} {ex(c.children[1])}"

    def st(n: TreeNode, d: int) -> None:
        pad = "    " * d
        if n.type == "Let":
            lines.append(f"{pad}{decl(n)};")
        elif n.type == "Assign":
            lines.append(f"{pad}{n.children[0].label} = {ex(n.children[1])};")
        elif n.type == "Show":
            lines.append(f"{pad}cout << {ex(n.children[0])} << endl;")
        elif n.type == "Ask":
            name = n.children[0].label
            if not any(name in s for s in declared):
                declared[-1].add(name)
                lines.append(f"{pad}int {name} = 0;")
            lines.append(f"{pad}cin >> {name};")
        elif n.type in ("If", "While"):
            kw = "if" if n.type == "If" else "while"
            lines.append(f"{pad}{kw} ({cond(n.children[0])}) {{")
            blk(n.children[1], d + 1)
            if len(n.children) > 2:
                lines.append(f"{pad}}} else {{")
                blk(n.children[2], d + 1)
            lines.append(f"{pad}}}")
        elif n.type == "DoWhile":
            lines.append(f"{pad}do {{")
            blk(n.children[0], d + 1)
            lines.append(f"{pad}}} while ({cond(n.children[1])});")
        elif n.type == "For":
            init, c, step, body = n.children
            declared.append(set())
            i_txt = decl(init) if init.type == "Let" else f"{init.children[0].label} = {ex(init.children[1])}"
            lines.append(f"{pad}for ({i_txt}; {cond(c)}; {step.children[0].label} = {ex(step.children[1])}) {{")
            blk(body, d + 1)
            lines.append(f"{pad}}}")
            declared.pop()

    def blk(b: TreeNode, d: int) -> None:
        declared.append(set())
        for s in b.children:
            st(s, d)
        declared.pop()

    for s in ast.children:
        st(s, 1)
    return ("#include <iostream>\n#include <string>\nusing namespace std;\n\nint main() {\n"
            + "\n".join(lines) + "\n    return 0;\n}\n")