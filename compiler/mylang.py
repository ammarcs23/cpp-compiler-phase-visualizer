"""AJLang: a tiny programming language designed for this project.

The language has six rules, a small LL(1) grammar, its own scanner, a recursive-descent parser,
its own checks (declared before use), and a translator to the C++ subset that the rest of the
Compiler Visualizer understands. So a program written in AJLang can be sent through all six phases.

    let x = 5;            # declare a whole-number variable
    ask n;                # read a number
    while n > 0 { show n; n = n - 1; }
"""
from __future__ import annotations

from dataclasses import dataclass, field

NAME = "AJLang"

# --------------------------------------------------------------------------- the six rules
RULES: tuple[tuple[str, str, str], ...] = (
    ("1", "Every statement ends with ;",
     "A statement is finished with a semicolon. Statements can be grouped with { and }. "
     "A # starts a comment that runs to the end of the line."),
    ("2", "Declare with let",
     "let x = 5;  creates a whole-number variable. A name must be declared before it is used, "
     "and cannot be declared twice. Names start with a letter or _ ."),
    ("3", "Assign with =",
     "x = x + 1;  changes the value of a variable that was already declared. "
     "Expressions use + - * / % and brackets, with * / % binding tighter than + -."),
    ("4", "Talk with show and ask",
     "show expr;  prints a number on its own line.  ask x;  reads a number from the user into x (if x is new, ask declares it, so no let is needed)."),
    ("5", "Choose with if / else",
     "if a < b { ... } else { ... }  The else part is optional. Braces are always required. "
     "Conditions compare two expressions with < > <= >= == !=."),
    ("6", "Repeat with while",
     "while a < b { ... }  repeats the block while the condition is true."),
)

GRAMMAR = """Program  -> StmtList
StmtList -> Stmt StmtList | ε
Stmt     -> let id = Expr ; | id = Expr ; | show Expr ; | ask id ; | if Cond Block ElsePart | while Cond Block
ElsePart -> else Block | ε
Block    -> { StmtList }
Cond     -> Expr Rel Expr
Rel      -> < | > | <= | >= | == | !=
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
    "Error: undeclared name": "let a = 1;\nshow a + b;\n",
    "Error: missing semicolon": "let a = 1\nshow a;\n",
}

KEYWORDS = {"let", "show", "ask", "if", "else", "while"}
_RESERVED = {"int", "float", "char", "bool", "string", "void", "return", "for", "do", "main", "cout", "cin",
             "endl", "true", "false", "const", "break", "continue", "switch", "case", "using", "namespace"}
_TWO = {"<=", ">=", "==", "!="}
_ONE = set("+-*/%()<>={};")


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

    def __str__(self) -> str:
        return f"{self.phase} error at line {self.line}, column {self.col}: {self.message}"


@dataclass
class AJResult:
    source: str
    tokens: list[Tok] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    cpp: str = ""

    @property
    def ok(self) -> bool:
        return not self.problems


# --------------------------------------------------------------------------- scanner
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


# --------------------------------------------------------------------------- parser + checker + translator
class _Parser:
    """Recursive descent: one function per grammar rule, one token of lookahead (the grammar is LL(1))."""

    def __init__(self, toks: list[Tok]) -> None:
        self.toks = toks
        self.p = 0
        self.problems: list[Problem] = []
        self.declared: set[str] = set()
        self.out: list[str] = []
        self.depth = 1

    # helpers
    @property
    def cur(self) -> Tok:
        return self.toks[self.p]

    def _is(self, text: str) -> bool:
        t = self.cur
        return t.text == text and t.kind in ("keyword", "op")

    def _fail(self, msg: str, tok: Tok | None = None) -> None:
        t = tok or self.cur
        self.problems.append(Problem(t.line, t.col, msg, "syntax"))
        raise _Stop

    def _expect(self, text: str, why: str = "") -> Tok:
        if not self._is(text):
            found = self.cur.text
            # a missing ';' is reported where the statement ended, which is the end of the previous token
            if text == ";" and self.p > 0:
                prev = self.toks[self.p - 1]
                self._fail(f"expected ';' after '{prev.text}' (found '{found}')", prev)
            self._fail(f"expected '{text}'{(' ' + why) if why else ''} but found '{found}'")
        t = self.cur
        self.p += 1
        return t

    def _emit(self, line: str) -> None:
        self.out.append("    " * self.depth + line)

    # Program -> StmtList
    def program(self) -> None:
        self.stmt_list(top=True)
        if self.cur.kind != "eof":
            self._fail(f"unexpected '{self.cur.text}'")

    # StmtList -> Stmt StmtList | ε      (ε when the next token is } or end of file)
    def stmt_list(self, top: bool = False) -> None:
        while self.cur.kind != "eof" and not self._is("}"):
            self.stmt()
        if top and self._is("}"):
            self._fail("'}' without a matching '{'")

    def stmt(self) -> None:
        t = self.cur
        if self._is("let"):
            self.p += 1
            name = self._ident("after 'let'")
            if name.text in self.declared:
                self.problems.append(Problem(name.line, name.col, f"'{name.text}' is already declared", "semantic"))
            self._expect("=")
            e = self.expr()
            self._expect(";")
            self.declared.add(name.text)
            self._emit(f"int {self._cname(name)} = {e};")
        elif self._is("show"):
            self.p += 1
            e = self.expr()
            self._expect(";")
            self._emit(f"cout << {e} << endl;")
        elif self._is("ask"):
            self.p += 1
            name = self._ident("after 'ask'")
            self._expect(";")
            if name.text not in self.declared:      # ask creates the variable when it is new
                self.declared.add(name.text)
                self._emit(f"int {self._cname(name)} = 0;")
            self._emit(f"cin >> {self._cname(name)};")
        elif self._is("if"):
            self.p += 1
            c = self.cond()
            self._emit(f"if ({c}) {{")
            self.block()
            if self._is("else"):
                self.p += 1
                self._emit("} else {")
                self.block()
            self._emit("}")
        elif self._is("while"):
            self.p += 1
            c = self.cond()
            self._emit(f"while ({c}) {{")
            self.block()
            self._emit("}")
        elif t.kind == "id":
            self.p += 1
            self._use(t)
            self._expect("=", "to assign a value")
            e = self.expr()
            self._expect(";")
            self._emit(f"{self._cname(t)} = {e};")
        else:
            self._fail(f"a statement cannot start with '{t.text}'")

    def block(self) -> None:
        self._expect("{", "to start the block")
        self.depth += 1
        self.stmt_list()
        self.depth -= 1
        self._expect("}", "to close the block")

    def cond(self) -> str:
        a = self.expr()
        if not (self.cur.kind == "op" and self.cur.text in ("<", ">", "<=", ">=", "==", "!=")):
            self._fail(f"expected a comparison (< > <= >= == !=) but found '{self.cur.text}'")
        op = self.cur.text
        self.p += 1
        return f"{a} {op} {self.expr()}"

    def expr(self) -> str:
        s = self.term()
        while self._is("+") or self._is("-"):
            op = self.cur.text
            self.p += 1
            s = f"{s} {op} {self.term()}"
        return s

    def term(self) -> str:
        s = self.factor()
        while self._is("*") or self._is("/") or self._is("%"):
            op = self.cur.text
            self.p += 1
            s = f"{s} {op} {self.factor()}"
        return s

    def factor(self) -> str:
        t = self.cur
        if self._is("("):
            self.p += 1
            e = self.expr()
            self._expect(")")
            return f"({e})"
        if t.kind == "num":
            self.p += 1
            return t.text
        if t.kind == "id":
            self.p += 1
            self._use(t)
            return self._cname(t)
        self._fail(f"expected a number, a name or '(' but found '{t.text}'")
        return ""

    def _ident(self, where: str) -> Tok:
        if self.cur.kind != "id":
            self._fail(f"expected a name {where} but found '{self.cur.text}'")
        t = self.cur
        self.p += 1
        return t

    def _use(self, t: Tok) -> None:
        if t.text not in self.declared:
            self.problems.append(Problem(t.line, t.col, f"'{t.text}' is used before it is declared (use let)", "semantic"))

    @staticmethod
    def _cname(t: Tok) -> str:
        # names that mean something in C++ get a prefix so the translated program stays valid
        return f"aj_{t.text}" if t.text in _RESERVED else t.text


def translate(src: str) -> AJResult:
    """Scan, parse and check an AJLang program, and translate it to C++ for the rest of the pipeline."""
    toks, errs = scan(src)
    res = AJResult(src, toks, list(errs))
    if errs:
        return res
    ps = _Parser(toks)
    try:
        ps.program()
    except _Stop:
        pass
    res.problems += ps.problems
    if not res.problems:
        res.cpp = ("#include <iostream>\nusing namespace std;\n\nint main() {\n"
                   + "\n".join(ps.out) + "\n    return 0;\n}\n")
    return res