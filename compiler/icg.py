"""Phase 4: intermediate code generation (three-address code).

`generate(decorated, symbols)` walks the decorated AST from semantic analysis and produces

* the three-address code (TAC) as a list of `Instr`,
* the same code written as quadruples, triples and indirect triples,
* the basic blocks (leaders) and the control-flow graph,
* the list of generation steps: which grammar rule and translation action produced each instruction,
* an "address tree": the AST with the `addr` attribute of every expression.

Boolean expressions in conditions use jumping code (short-circuit, with true / false / fall-through
labels), the way the Dragon book does it. `run_expr_lab` shows the other representations for one
expression: postfix, DAG (common sub-expressions shared) and the TAC from the tree versus the DAG.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from .lexer import Lexer
from .semantic import NUMERIC, DNode, SemSymbol, SemanticResult, base_of, elem_of, is_array, promote

TEMP_RE = re.compile(r"^t\d+$")
NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")
WIDTH = {"bool": 1, "char": 1, "short": 2, "int": 4, "float": 4, "long": 8, "double": 8, "string": 8}
RELOPS = {"<", ">", "<=", ">=", "==", "!="}
NEGATE = {"<": ">=", ">=": "<", ">": "<=", "<=": ">", "==": "!=", "!=": "=="}
STREAMS = {"cout", "cerr", "clog", "cin"}
MAX_ZERO_FILL = 64

# default grammar rule and translation action for each kind of instruction
DEFAULT_RULES = {
    "bin": ("E → E1 op E2", "E.addr = new Temp();  gen( E.addr '=' E1.addr op E2.addr )"),
    "un": ("E → op E1", "E.addr = new Temp();  gen( E.addr '=' op E1.addr )"),
    "copy": ("S → id = E ;", "gen( id.addr '=' E.addr )"),
    "cast": ("E → E1   (implicit conversion)", "E.addr = new Temp();  gen( E.addr '=' '(' type ')' E1.addr )"),
    "load": ("E → id [ E1 ]", "E.addr = new Temp();  gen( E.addr '=' id.addr '[' E1.addr ']' )"),
    "store": ("S → id [ E1 ] = E2 ;", "gen( id.addr '[' E1.addr ']' '=' E2.addr )"),
    "if": ("B → E1 rel E2", "gen( 'if' E1.addr rel E2.addr 'goto' B.true );  gen( 'goto' B.false )"),
    "ifFalse": ("B → E", "gen( 'ifFalse' E.addr 'goto' B.false )"),
    "goto": ("S → break ;  |  continue ;", "gen( 'goto' target )"),
    "label": ("(label)", "gen( label ':' )"),
    "param": ("E → id ( E1 , E2 ... )", "for each argument:  gen( 'param' Ei.addr )"),
    "call": ("E → id ( args )", "E.addr = new Temp();  gen( E.addr '=' 'call' id.addr ',' n )"),
    "ret": ("S → return E ;", "gen( 'return' E.addr )"),
    "print": ("S → cout << E ;", "gen( 'print' E.addr )"),
    "read": ("S → cin >> id ;", "gen( 'read' id.addr )"),
    "alloc": ("D → T id [ num ]", "gen( 'alloc' id.addr ':' num '×' T.width )"),
    "func": ("F → T id ( params ) B", "gen( 'func' id.name ':' )"),
    "endfunc": ("F → T id ( params ) B", "gen( 'end' id.name )"),
}


# ---------------------------------------------------------------------------- data
@dataclass
class Instr:
    op: str  # copy bin un cast load store if ifFalse goto label param call ret print read alloc func endfunc
    a1: str = ""
    a2: str = ""
    res: str = ""
    sym: str = ""  # operator, relation or type name, depending on op
    func: str = ""
    no: int = -1  # position among the real instructions of the function (labels / func lines have -1)
    line: int = 0
    col: int = 0
    length: int = 1
    node: str = ""  # label of the AST node it came from
    rule: str = ""
    action: str = ""

    @property
    def is_real(self) -> bool:
        return self.op not in ("label", "func", "endfunc")

    def text(self) -> str:
        o = self.op
        if o == "copy":
            return f"{self.res} = {self.a1}"
        if o == "bin":
            return f"{self.res} = {self.a1} {self.sym} {self.a2}"
        if o == "un":
            return f"{self.res} = {self.sym} {self.a1}"
        if o == "cast":
            return f"{self.res} = ({self.sym}) {self.a1}"
        if o == "load":
            return f"{self.res} = {self.a1}[{self.a2}]"
        if o == "store":
            return f"{self.a1}[{self.a2}] = {self.res}"
        if o == "if":
            return f"if {self.a1} {self.sym} {self.a2} goto {self.res}" if self.sym else f"if {self.a1} goto {self.res}"
        if o == "ifFalse":
            return f"ifFalse {self.a1} goto {self.res}"
        if o == "goto":
            return f"goto {self.res}"
        if o == "label":
            return f"{self.res}:"
        if o == "param":
            return f"param {self.a1}"
        if o == "call":
            head = f"{self.res} = " if self.res else ""
            return f"{head}call {self.a1}, {self.a2}"
        if o == "ret":
            return f"return {self.a1}".rstrip()
        if o == "print":
            return f"print {self.a1}"
        if o == "read":
            return f"read {self.res}"
        if o == "alloc":
            return f"alloc {self.res} : {self.a1} × {self.sym}  ({self.a2} bytes)"
        if o == "func":
            return "globals:" if self.res == "(globals)" else f"func {self.res}({self.a1}):"
        return f"end {self.res}"

    def quad(self) -> tuple[str, str, str, str]:
        """(op, arg1, arg2, result), the quadruple form."""
        o = self.op
        if o == "copy":
            return ("=", self.a1, "", self.res)
        if o == "bin":
            return (self.sym, self.a1, self.a2, self.res)
        if o == "un":
            return ("uminus" if self.sym == "-" else ("uplus" if self.sym == "+" else self.sym), self.a1, "", self.res)
        if o == "cast":
            return (f"({self.sym})", self.a1, "", self.res)
        if o == "load":
            return ("=[]", self.a1, self.a2, self.res)
        if o == "store":
            return ("[]=", self.a1, self.a2, self.res)
        if o == "if":
            return ("if" + self.sym, self.a1, self.a2, self.res)
        if o == "ifFalse":
            return ("ifFalse", self.a1, "", self.res)
        if o == "goto":
            return ("goto", "", "", self.res)
        if o == "param":
            return ("param", self.a1, "", "")
        if o == "call":
            return ("call", self.a1, self.a2, self.res)
        if o == "ret":
            return ("return", self.a1, "", "")
        if o == "print":
            return ("print", self.a1, "", "")
        if o == "read":
            return ("read", "", "", self.res)
        if o == "alloc":
            return ("alloc", self.a1, self.sym, self.res)
        if o == "func":
            return ("func", self.res, "", "")
        if o == "endfunc":
            return ("endfunc", self.res, "", "")
        return ("label", "", "", self.res)


@dataclass
class Triple:
    no: int
    op: str
    a1: str
    a2: str
    src: int  # number of the instruction it was made from


@dataclass
class FuncTriples:
    func: str
    triples: list[Triple]  # numbered from 0
    indirect_triples: list[Triple]  # same triples, numbered from 100
    order: list[tuple[int, str]]  # the instruction list of indirect triples: (position, "(id)")


@dataclass
class Block:
    id: int
    func: str
    labels: list[str]
    instrs: list[Instr]
    succ: list[int] = field(default_factory=list)
    kind: str = ""  # "entry" for the first block of a function, "exit" if it ends with return


@dataclass
class ICGResult:
    instrs: list[Instr]
    functions: list[str]
    triples: list[FuncTriples]
    blocks: list[Block]
    tree: Optional[DNode]
    notes: list[str]
    temps: int = 0
    multi_temps: set[str] = field(default_factory=set)
    types: dict[str, str] = field(default_factory=dict)  # "function:name" -> type, "ret:function" -> return type

    @property
    def real(self) -> list[Instr]:
        return [i for i in self.instrs if i.is_real]

    @property
    def labels(self) -> int:
        return sum(1 for i in self.instrs if i.op == "label")


# ------------------------------------------------------------------------ generator
def _groups(node: DNode) -> dict[str, DNode]:
    return {c.label: c for c in node.children if c.ast_type == "Group"}


def _width(type_name: str) -> int:
    return WIDTH.get(base_of(type_name)[0], 4)


def _is_intlike(t: str) -> bool:
    return NUMERIC.get(t, 9) <= NUMERIC["int"]


class _Gen:
    def __init__(self, symbols: list[SemSymbol]) -> None:
        self.out: list[Instr] = []
        self.notes: list[str] = []
        self.func = ""
        self.ntemp = 0  # temps are numbered per function
        self.total_temps = 0
        self.nlabel = 0  # labels are numbered across the program
        self.sym_names: dict[str, str] = {}
        self.used_names: dict[str, int] = {}
        self.global_names: set[str] = set()
        self.by_pos = {(s.line, s.col): s for s in symbols if s.index is not None}
        self.by_index = {f"#{s.index}": s for s in symbols if s.index is not None}
        self.global_set = {s.name for s in symbols if s.level <= 1 and s.kind != "function"}
        self.fsyms = {s.name: s for s in symbols if s.kind == "function"}
        self.ref_names: set[str] = set()  # reference parameters of the current function (they hold an address)
        self.types: dict[str, str] = {}
        self.loops: list[tuple[str, str]] = []  # (continue label, break label)
        self.ret_type = "int"
        self.pos = (0, 0, 1)
        self.node_label = ""
        self.addr: dict[int, str] = {}
        self.multi: set[str] = set()

    # ------------------------------------------------------------- small helpers
    def emit(self, op: str, a1: str = "", a2: str = "", res: str = "", sym: str = "",
             rule: Optional[str] = None, act: Optional[str] = None) -> Instr:
        d_rule, d_act = DEFAULT_RULES[op]
        ins = Instr(op, a1, a2, res, sym, self.func, -1, *self.pos, self.node_label,
                    rule if rule is not None else d_rule, act if act is not None else d_act)
        self.out.append(ins)
        return ins

    def temp(self) -> str:
        self.ntemp += 1
        self.total_temps += 1
        return f"t{self.ntemp}"

    def label(self) -> str:
        self.nlabel += 1
        return f"L{self.nlabel}"

    def place(self, lab: str, rule: Optional[str] = None, act: Optional[str] = None) -> None:
        self.emit("label", res=lab, rule=rule, act=act)

    def jump_to(self, lab: str, rule: Optional[str] = None, act: Optional[str] = None) -> None:
        self.emit("goto", res=lab, rule=rule, act=act)

    def name_of(self, node: DNode) -> str:
        """The name used in the TAC. A shadowing variable gets a suffix:  x, x_2, x_3 ..."""
        sym_id = node.attrs.get("symbol")
        sym = self.by_index.get(sym_id) if sym_id else self.by_pos.get((node.line, node.col))
        if sym is None:
            return node.label
        key = f"#{sym.index}"
        if key in self.sym_names:
            return self.sym_names[key]
        if sym.level <= 1 or sym.kind == "function":
            name = sym.name
            self.global_names.add(name)
        else:
            n = self.used_names.get(sym.name, 0) + 1
            self.used_names[sym.name] = n
            name = sym.name if n == 1 else f"{sym.name}_{n}"
        self.sym_names[key] = name
        self.types[f"{'' if sym.level <= 1 else self.func}:{name}"] = sym.type
        return name

    def is_ref(self, n: DNode) -> bool:
        return n.ast_type == "Identifier" and self.name_of(n) in self.ref_names

    def into(self, dest: str, addr: str) -> None:
        if addr != dest:
            self.emit("copy", addr, "", dest)

    def cast(self, addr: str, src: str, dst: str, dest: Optional[str] = None) -> str:
        """Insert an implicit conversion, unless it changes nothing."""
        if src == dst or src not in NUMERIC or dst not in NUMERIC:
            return addr
        if _is_intlike(src) and _is_intlike(dst) and NUMERIC[dst] >= NUMERIC[src]:
            return addr  # char/bool -> int: same bits
        if NUM_RE.match(addr) and "." not in addr and not _is_intlike(dst):
            return addr + ".0"  # a constant is converted when the code is generated
        res = dest or self.temp()
        self.emit("cast", addr, "", res, dst)
        return res

    @staticmethod
    def convert_of(node: DNode) -> Optional[tuple[str, str]]:
        c = node.attrs.get("convert")
        if not c or "→" not in c:
            return None
        a, b = c.split("→")
        return a.strip(), b.strip()

    def eff_type(self, node: DNode) -> str:
        conv = self.convert_of(node)
        return conv[1] if conv else node.type

    # ----------------------------------------------------------------- expressions
    def expr(self, n: DNode, dest: Optional[str] = None, want: bool = True) -> str:
        saved_pos, saved_label = self.pos, self.node_label
        if n.line:
            self.pos = (n.line, n.col, n.length)
        self.node_label = n.label
        conv = self.convert_of(n)
        if conv:
            addr = self.cast(self._raw(n, None, True), conv[0], conv[1], dest)
        else:
            addr = self._raw(n, dest, want)
        self.addr[id(n)] = addr
        self.pos, self.node_label = saved_pos, saved_label
        return addr

    def _raw(self, n: DNode, dest: Optional[str], want: bool) -> str:
        t = n.ast_type
        if t in ("IntLit", "FloatLit", "StringLit", "CharLit", "BoolLit"):
            return n.label
        if t == "Identifier":
            if self.is_ref(n):
                res = dest or self.temp()
                self.emit("load", self.name_of(n), "0", res, rule="E → id   (reference parameter)",
                          act="id holds an address:  E.addr = new Temp();  gen( E.addr '=' id.addr '[' 0 ']' )")
                return res
            return self.name_of(n)
        if t == "BinaryOp":
            return self.binary(n, dest)
        if t == "UnaryOp":
            return self.unary(n, dest, want)
        if t == "PostfixOp":
            return self.incdec(n, post=True, want=want)
        if t == "Assign":
            return self.assign(n, want)
        if t == "Call":
            return self.call(n, dest, want)
        if t == "Index":
            arr, off = self.element(n)
            res = dest or self.temp()
            self.emit("load", arr, off, res)
            return res
        self.notes.append(f"line {n.line}: '{n.label}' is not translated (not supported yet).")
        return n.label

    def binary(self, n: DNode, dest: Optional[str]) -> str:
        op = n.label
        if n.type in ("ostream", "istream"):
            return self.stream(n)
        if op in ("&&", "||"):
            return self.bool_value(n, dest)
        l = self.expr(n.children[0])
        r = self.expr(n.children[1])
        res = dest or self.temp()
        self.emit("bin", l, r, res, op)
        return res

    def unary(self, n: DNode, dest: Optional[str], want: bool) -> str:
        word = n.label.split()[-1]
        if n.label.startswith("pre"):
            return self.incdec(n, post=False, want=want)
        if word == "+":
            return self.expr(n.children[0], dest)
        x = self.expr(n.children[0])
        res = dest or self.temp()
        self.emit("un", x, "", res, word)
        return res

    def bool_value(self, n: DNode, dest: Optional[str]) -> str:
        """&& and || used as a value: run the jumping code and set 1 or 0."""
        res = dest or self.temp()
        if res.startswith("t") and TEMP_RE.match(res):
            self.multi.add(res)
        lf, lend = self.label(), self.label()
        self.jump(n, None, lf)
        self.emit("copy", "1", "", res, rule="E → B", act="E.addr = new Temp();  gen( E.addr '=' 1 )")
        self.jump_to(lend)
        self.place(lf)
        self.emit("copy", "0", "", res, rule="E → B", act="gen( E.addr '=' 0 )")
        self.place(lend)
        return res

    # ------------------------------------------------ places that can be assigned to
    def element(self, n: DNode) -> tuple[str, str]:
        """a[i]  ->  (array name, byte offset address)."""
        base, idx = n.children[0], n.children[1]
        arr = self.name_of(base) if base.ast_type == "Identifier" else self.expr(base)
        i = self.expr(idx)
        w = _width(elem_of(base.type) if is_array(base.type) else n.type)
        if w == 1:
            return arr, i
        off = self.temp()
        self.emit("bin", i, str(w), off, "*", rule="E → id [ E1 ]", act=f"E1.addr * width({n.type}) = E1.addr * {w}")
        return arr, off

    def read_place(self, n: DNode) -> tuple[str, Optional[tuple[str, str]]]:
        """Evaluate an lvalue once. -> (value address, (array, offset) or None for a plain variable)."""
        if n.ast_type == "Index":
            arr, off = self.element(n)
            cur = self.temp()
            self.emit("load", arr, off, cur)
            return cur, (arr, off)
        if self.is_ref(n):
            cur = self.temp()
            self.emit("load", self.name_of(n), "0", cur)
            return cur, (self.name_of(n), "0")
        return self.name_of(n), None

    def write_place(self, n: DNode, place: Optional[tuple[str, str]], value: str) -> None:
        if place is None:
            self.into(self.name_of(n), value)
        else:
            self.emit("store", place[0], place[1], value)

    def assign(self, n: DNode, want: bool) -> str:
        lhs, rhs = n.children[0], n.children[1]
        op = n.label
        if op == "=":
            if lhs.ast_type == "Index":
                arr, off = self.element(lhs)
                v = self.expr(rhs)
                self.emit("store", arr, off, v)
                return v
            if self.is_ref(lhs):
                v = self.expr(rhs)
                self.emit("store", self.name_of(lhs), "0", v, rule="S → id = E ;   (reference parameter)",
                          act="gen( id.addr '[' 0 ']' '=' E.addr )   store through the address")
                return v
            name = self.name_of(lhs)
            v = self.expr(rhs, dest=name)
            self.into(name, v)
            return name
        # compound:  a += e   ->   a = a + e   (with conversions if the types differ)
        bop = op[:-1]
        cur, place = self.read_place(lhs)
        lt, rt = lhs.type, self.eff_type(rhs)
        ct = promote(lt, rt) if lt in NUMERIC and rt in NUMERIC else lt
        r = self.expr(rhs)
        left = self.cast(cur, lt, ct)
        right = self.cast(r, rt, ct)
        direct = place is None and ct == lt
        res = self.name_of(lhs) if direct else self.temp()
        self.emit("bin", left, right, res, bop, rule="S → id op= E ;", act="gen( id.addr '=' id.addr op E.addr )")
        if not direct:
            res = self.cast(res, ct, lt)
            self.write_place(lhs, place, res)
        return self.name_of(lhs) if place is None else res

    def incdec(self, n: DNode, post: bool, want: bool) -> str:
        word = n.label.split()[-1]
        op = "+" if word == "++" else "-"
        target = n.children[0]
        cur, place = self.read_place(target)
        old = cur
        if post and want:
            old = self.temp()
            self.emit("copy", cur, "", old, rule="E → id ++", act="E.addr = new Temp();  gen( E.addr '=' id.addr )   (the old value)")
        direct = place is None
        res = self.name_of(target) if direct else self.temp()
        one = "1.0" if target.type in ("float", "double") else "1"
        self.emit("bin", cur, one, res, op, rule="E → id ++  |  id --  |  ++ id  |  -- id",
                  act=f"gen( id.addr '=' id.addr {op} {one} )")
        if not direct:
            self.write_place(target, place, res)
        return old if post else (self.name_of(target) if direct else res)

    def call(self, n: DNode, dest: Optional[str], want: bool) -> str:
        callee = n.children[0].label
        flags = [p[2] for p in self.fsyms[callee].params] if callee in self.fsyms else []
        args = []
        for k, a in enumerate(n.children[1:]):
            if k < len(flags) and flags[k] and a.ast_type == "Identifier":
                # a reference parameter gets the address of the variable (or its own pointer, passed on)
                args.append(self.name_of(a) if self.is_ref(a) else "&" + self.name_of(a))
            elif k < len(flags) and flags[k] and a.ast_type == "Index":
                arr, off = self.element(a)
                args.append(f"&{arr}[{off}]")
            else:
                args.append(self.expr(a))
        for a in args:
            self.emit("param", a)
        returns = n.type not in ("void", "", "—")
        res = ""
        if returns and want:
            res = dest or self.temp()
        self.emit("call", callee, str(len(args)), res)
        return res or callee

    def stream(self, n: DNode) -> str:
        items: list[DNode] = []
        cur = n
        while cur.ast_type == "BinaryOp" and cur.label in ("<<", ">>") and cur.type in ("ostream", "istream"):
            items.append(cur.children[1])
            cur = cur.children[0]
        items.reverse()
        reading = cur.label == "cin"
        for it in items:
            if reading:
                if it.ast_type == "Index":
                    arr, off = self.element(it)
                    t = self.temp()
                    self.emit("read", res=t)
                    self.emit("store", arr, off, t)
                elif self.is_ref(it):
                    t = self.temp()
                    self.emit("read", res=t)
                    self.emit("store", self.name_of(it), "0", t)
                else:
                    self.emit("read", res=self.name_of(it))
            else:
                self.emit("print", self.expr(it))
        return cur.label

    # --------------------------------------------------------------- jumping code
    def jump(self, n: DNode, true: Optional[str], false: Optional[str]) -> None:
        """Code for a condition. `true` / `false` are labels; None means 'fall through'."""
        saved_pos, saved_label = self.pos, self.node_label
        if n.line:
            self.pos = (n.line, n.col, n.length)
        self.node_label = n.label
        self._jump(n, true, false)
        self.pos, self.node_label = saved_pos, saved_label

    def _jump(self, n: DNode, true: Optional[str], false: Optional[str]) -> None:
        t, op = n.ast_type, n.label
        if t == "BinaryOp" and op == "&&":
            if false is not None:
                self.jump(n.children[0], None, false)
                self.jump(n.children[1], true, false)
            else:
                mid = self.label()
                self.jump(n.children[0], None, mid)
                self.jump(n.children[1], true, None)
                self.place(mid, rule="B → B1 && B2", act="B1.false = newlabel() (B2 is skipped when B1 is false);  label( B1.false ) after B2")
            return
        if t == "BinaryOp" and op == "||":
            if true is not None:
                self.jump(n.children[0], true, None)
                self.jump(n.children[1], true, false)
            else:
                mid = self.label()
                self.jump(n.children[0], mid, None)
                self.jump(n.children[1], None, false)
                self.place(mid, rule="B → B1 || B2", act="B1.true = newlabel() (B2 is skipped when B1 is true);  label( B1.true ) after B2")
            return
        if t == "UnaryOp" and op == "unary !":
            self.jump(n.children[0], false, true)
            return
        if t == "BoolLit":
            go = true if op == "true" else false
            if go is not None:
                self.jump_to(go, rule="B → true | false", act="gen( 'goto' B.true )  or  gen( 'goto' B.false )")
            return
        if t == "BinaryOp" and op in RELOPS and n.type == "bool":
            l, r = self.expr(n.children[0]), self.expr(n.children[1])
            if true is not None:
                self.emit("if", l, r, true, op)
                if false is not None:
                    self.jump_to(false, rule="B → E1 rel E2", act="gen( 'goto' B.false )")
            elif false is not None:
                self.emit("if", l, r, false, NEGATE[op], rule="B → E1 rel E2",
                          act="B.true falls through, so test the opposite relation:  gen( 'if' E1.addr !rel E2.addr 'goto' B.false )")
            return
        a = self.expr(n)
        if true is not None:
            self.emit("if", a, "", true, rule="B → E", act="gen( 'if' E.addr 'goto' B.true )")
            if false is not None:
                self.jump_to(false)
        elif false is not None:
            self.emit("ifFalse", a, "", false)

    # ------------------------------------------------------------------ statements
    def stmt(self, n: DNode) -> None:
        saved_pos, saved_label = self.pos, self.node_label
        if n.line:
            self.pos = (n.line, n.col, n.length)
        self.node_label = n.label
        handler = getattr(self, "s_" + (n.ast_type or ""), None)
        if handler is not None:
            handler(n)
        else:
            self.expr(n, want=False)
        self.pos, self.node_label = saved_pos, saved_label

    def stmts(self, node: Optional[DNode]) -> None:
        if node is None:
            return
        for c in node.children:
            self.stmt(c)

    def s_Include(self, n: DNode) -> None:
        pass

    s_UsingNamespace = s_Include
    s_FunctionDecl = s_Include

    def s_Block(self, n: DNode) -> None:
        self.stmts(n)

    def s_VarDecl(self, n: DNode) -> None:
        for d in n.children:
            self.declarator(d)

    def declarator(self, d: DNode) -> None:
        self.pos = (d.line, d.col, d.length) if d.line else self.pos
        self.node_label = d.label
        name = self.name_of(d)
        init = [c for c in d.children if c.ast_type != "Group"]
        if is_array(d.type):
            w = _width(d.type)
            size_node = next((c for c in d.children if c.ast_type == "Group" and c.label == "size"), None)
            ilist = next((c for c in init if c.ast_type == "InitList"), None)
            if size_node is not None and size_node.children:
                s = size_node.children[0]
                count = s.attrs.get("val") or s.label
            else:
                count = str(len(ilist.children)) if ilist is not None else "?"
            total = str(int(count) * w) if count.isdigit() else "?"
            self.emit("alloc", count, total, name, base_of(d.type)[0])
            if ilist is not None:
                for i, e in enumerate(ilist.children):
                    v = self.expr(e)
                    self.emit("store", name, str(i * w), v, rule="D → T id [ num ] = { E1 , E2 ... }",
                              act="for each element:  gen( id.addr '[' i * width ']' '=' Ei.addr )")
                if count.isdigit():
                    for i in range(len(ilist.children), min(int(count), MAX_ZERO_FILL)):
                        self.emit("store", name, str(i * w), "0", rule="D → T id [ num ] = { ... }",
                                  act="elements without an initializer are set to 0")
            return
        if init:
            v = self.expr(init[0], dest=name)
            self.emit_copy_decl(name, v)

    def emit_copy_decl(self, name: str, v: str) -> None:
        if v != name:
            self.emit("copy", v, "", name, rule="D → T id = E ;", act="gen( id.addr '=' E.addr )")

    def s_Return(self, n: DNode) -> None:
        if n.children:
            v = self.expr(n.children[0])
            self.emit("ret", v)
        else:
            self.emit("ret")

    def s_If(self, n: DNode) -> None:
        g = _groups(n)
        cond = g["condition"].children[0]
        lelse = self.label()
        self.jump(cond, None, lelse)
        self.stmts(g.get("then"))
        if "else" in g and g["else"].children:
            lend = self.label()
            self.jump_to(lend, rule="S → if ( B ) S1 else S2", act="gen( 'goto' S.next )  after S1")
            self.place(lelse, rule="S → if ( B ) S1 else S2", act="B.false = newlabel();  label( B.false ) before S2")
            self.stmts(g["else"])
            self.place(lend, rule="S → if ( B ) S1 else S2", act="label( S.next ) after S2")
        else:
            self.place(lelse, rule="S → if ( B ) S1", act="B.true = fall through;  B.false = S.next;  label( B.false ) after S1")

    def s_While(self, n: DNode) -> None:
        g = _groups(n)
        begin, end = self.label(), self.label()
        self.place(begin, rule="S → while ( B ) S1", act="begin = newlabel();  label( begin ) before B")
        self.jump(g["condition"].children[0], None, end)
        self.loops.append((begin, end))
        self.stmts(g.get("body"))
        self.loops.pop()
        self.jump_to(begin, rule="S → while ( B ) S1", act="gen( 'goto' begin ) after S1")
        self.place(end, rule="S → while ( B ) S1", act="label( S.next ) = B.false")

    def s_DoWhile(self, n: DNode) -> None:
        g = _groups(n)
        begin, cont, end = self.label(), self.label(), self.label()
        self.place(begin, rule="S → do S1 while ( B ) ;", act="begin = newlabel();  label( begin ) before S1")
        self.loops.append((cont, end))
        self.stmts(g.get("body"))
        self.loops.pop()
        self.place(cont, rule="S → do S1 while ( B ) ;", act="label( continue ) before B")
        self.jump(g["condition"].children[0], begin, None)
        self.place(end, rule="S → do S1 while ( B ) ;", act="label( S.next ) = B.false")

    def s_For(self, n: DNode) -> None:
        g = _groups(n)
        cond, upd, end = self.label(), self.label(), self.label()
        self.stmts(g.get("init"))
        self.place(cond, rule="S → for ( S0 ; B ; S2 ) S1", act="label( cond ) after S0")
        if "condition" in g and g["condition"].children:
            self.jump(g["condition"].children[0], None, end)
        self.loops.append((upd, end))
        self.stmts(g.get("body"))
        self.loops.pop()
        self.place(upd, rule="S → for ( S0 ; B ; S2 ) S1", act="label( update ) after S1  (continue jumps here)")
        self.stmts(g.get("update"))
        self.jump_to(cond, rule="S → for ( S0 ; B ; S2 ) S1", act="gen( 'goto' cond ) after S2")
        self.place(end, rule="S → for ( S0 ; B ; S2 ) S1", act="label( S.next ) = B.false")

    def s_Jump(self, n: DNode) -> None:
        if not self.loops:
            return
        cont, brk = self.loops[-1]
        self.jump_to(brk if n.label == "break" else cont)

    def s_FunctionDef(self, n: DNode) -> None:
        name = n.label.replace("function", "", 1).split(":")[0].strip()
        self.func = name
        self.ntemp = 0
        self.used_names = dict.fromkeys(self.global_set, 1)  # a local never reuses a global's name
        self.loops = []
        self.pos = (n.line, n.col, n.length)
        self.node_label = n.label
        self.ret_type = n.attrs.get("returns", "int")
        self.types[f"ret:{name}"] = self.ret_type
        fs = self.fsyms.get(name)
        self.ref_names = set()
        params = []
        for p in n.children:
            if p.ast_type == "Param":
                pname = self.name_of(p) if (p.line, p.col) in self.by_pos else p.label.split()[-1]
                params.append(pname)
                if fs is not None and len(params) <= len(fs.params) and fs.params[len(params) - 1][2]:
                    self.ref_names.add(pname)
        self.emit("func", ", ".join(params), "", name)
        for c in n.children:
            if c.ast_type == "Block":
                self.stmt(c)
        real = [i for i in self.out if i.func == name and i.is_real]
        if not real or real[-1].op != "ret":
            if name == "main":
                self.emit("ret", "0", rule="F → T id ( ) B", act="main falls off its end:  gen( 'return' 0 )")
            else:
                self.emit("ret", rule="F → T id ( params ) B", act="end of the body:  gen( 'return' )")
        self.emit("endfunc", res=name)
        self.func = ""

    def s_Program(self, n: DNode) -> None:
        globals_: list[DNode] = [c for c in n.children if c.ast_type == "VarDecl"]
        if globals_:
            self.func = "(globals)"
            self.emit("func", "", "", "(globals)")
            for g in globals_:
                self.stmt(g)
            self.emit("endfunc", res="(globals)")
            self.func = ""
        for c in n.children:
            if c.ast_type == "FunctionDef":
                self.stmt(c)


# ----------------------------------------------------------- post-processing
def _prune_labels(code: list[Instr]) -> list[Instr]:
    used = {i.res for i in code if i.op in ("goto", "if", "ifFalse")}
    return [i for i in code if i.op != "label" or i.res in used]


def _number(code: list[Instr]) -> None:
    n = 0
    for ins in code:
        if ins.op == "func":
            n = 0
        if ins.is_real:
            ins.no = n
            n += 1


def _is_temp(x: str, multi: set[str]) -> bool:
    return bool(TEMP_RE.match(x)) and x not in multi


def build_triples(code: list[Instr], multi: set[str], base: int = 0) -> list[Triple]:
    """Quadruples of one function -> triples. A temporary becomes a reference to its triple."""
    out: list[Triple] = []
    defs: dict[str, int] = {}
    label_at: dict[str, int] = {}
    fixups: list[tuple[int, str]] = []  # (triple index, label)

    def ref(x: str) -> str:
        return f"({defs[x]})" if x in defs else x

    def add(op: str, a1: str, a2: str, src: int) -> int:
        out.append(Triple(base + len(out), op, a1, a2, src))
        return base + len(out) - 1

    def result(res: str, tid: int, src: int) -> None:
        if _is_temp(res, multi):
            defs[res] = tid
        elif res:
            add("=", res, f"({tid})", src)

    for ins in code:
        o = ins.op
        if o == "label":
            label_at[ins.res] = base + len(out)
            continue
        if o in ("func", "endfunc"):
            continue
        s = ins.no
        if o == "copy":
            if _is_temp(ins.res, multi):
                defs[ins.res] = add("copy", ref(ins.a1), "", s)
            else:
                add("=", ins.res, ref(ins.a1), s)
        elif o == "bin":
            result(ins.res, add(ins.sym, ref(ins.a1), ref(ins.a2), s), s)
        elif o == "un":
            result(ins.res, add("uminus" if ins.sym == "-" else ins.sym, ref(ins.a1), "", s), s)
        elif o == "cast":
            result(ins.res, add(f"({ins.sym})", ref(ins.a1), "", s), s)
        elif o == "load":
            result(ins.res, add("=[]", ins.a1, ref(ins.a2), s), s)
        elif o == "store":
            tid = add("[]=", ins.a1, ref(ins.a2), s)
            add("=", f"({tid})", ref(ins.res), s)
        elif o == "if":
            if ins.sym:
                c = add(ins.sym, ref(ins.a1), ref(ins.a2), s)
                add("if", f"({c})", "@" + ins.res, s)
            else:
                add("if", ref(ins.a1), "@" + ins.res, s)
            fixups.append((len(out) - 1, ins.res))
        elif o == "ifFalse":
            add("ifFalse", ref(ins.a1), "@" + ins.res, s)
            fixups.append((len(out) - 1, ins.res))
        elif o == "goto":
            add("goto", "@" + ins.res, "", s)
            fixups.append((len(out) - 1, ins.res))
        elif o == "param":
            add("param", ref(ins.a1), "", s)
        elif o == "call":
            tid = add("call", ins.a1, ins.a2, s)
            if ins.res:
                result(ins.res, tid, s)
        elif o == "ret":
            add("return", ref(ins.a1), "", s)
        elif o == "print":
            add("print", ref(ins.a1), "", s)
        elif o == "read":
            add("read", ins.res, "", s)
        elif o == "alloc":
            add("alloc", ins.res, f"{ins.a1}×{ins.sym}", s)
    for idx, lab in fixups:
        t = out[idx]
        target = f"({label_at.get(lab, base + len(out))})"
        if t.a1.startswith("@"):
            t.a1 = target
        else:
            t.a2 = target
    return out


def build_blocks(code: list[Instr]) -> list[Block]:
    """Basic blocks of every function: split at leaders, then connect them."""
    blocks: list[Block] = []
    funcs: dict[str, list[Instr]] = {}
    for ins in code:
        funcs.setdefault(ins.func, []).append(ins)
    for fname, body in funcs.items():
        real_idx = [k for k, i in enumerate(body) if i.is_real]
        if not real_idx:
            continue
        label_to_real: dict[str, int] = {}
        pending: list[str] = []
        for k, ins in enumerate(body):
            if ins.op == "label":
                pending.append(ins.res)
            elif ins.is_real:
                for lab in pending:
                    label_to_real[lab] = k
                pending = []
        leaders = {real_idx[0]}
        for pos, k in enumerate(real_idx):
            ins = body[k]
            if ins.op in ("goto", "if", "ifFalse"):
                if ins.res in label_to_real:
                    leaders.add(label_to_real[ins.res])
            if ins.op in ("goto", "if", "ifFalse", "ret") and pos + 1 < len(real_idx):
                leaders.add(real_idx[pos + 1])
        ordered = sorted(leaders)
        first_id = len(blocks) + 1
        starts = {k: first_id + n for n, k in enumerate(ordered)}
        for n, k in enumerate(ordered):
            end = ordered[n + 1] if n + 1 < len(ordered) else len(body)
            chunk = body[k:end]
            labels: list[str] = []
            # the labels that sit just before the leader belong to this block
            j = k - 1
            while j >= 0 and body[j].op == "label":
                labels.insert(0, body[j].res)
                j -= 1
            instrs = [i for i in chunk if i.is_real]
            blk = Block(first_id + n, fname, labels, instrs)
            last = instrs[-1] if instrs else None
            nxt = first_id + n + 1 if n + 1 < len(ordered) else None
            if last is not None:
                if last.op == "goto":
                    tgt = label_to_real.get(last.res)
                    if tgt is not None:
                        blk.succ.append(starts[tgt])
                elif last.op in ("if", "ifFalse"):
                    tgt = label_to_real.get(last.res)
                    if tgt is not None:
                        blk.succ.append(starts[tgt])
                    if nxt is not None and nxt not in blk.succ:
                        blk.succ.append(nxt)
                elif last.op == "ret":
                    blk.kind = "exit"
                elif nxt is not None:
                    blk.succ.append(nxt)
            if n == 0:
                blk.kind = "entry" if blk.kind != "exit" else "entry/exit"
            blocks.append(blk)
    return blocks


def _address_tree(root: DNode, addr: dict[int, str]) -> DNode:
    def make(src: DNode) -> DNode:
        d = DNode(src.label, src.kind, [], src.token, src.ast_type)
        d.type = src.type
        d.line, d.col, d.length = src.line, src.col, src.length
        if id(src) in addr:
            d.attrs["addr"] = addr[id(src)]
        return d

    new_root = make(root)
    stack = [(root, new_root)]
    while stack:
        src, dst = stack.pop()
        for kid in src.children:
            child = make(kid)
            dst.children.append(child)
            stack.append((kid, child))
    return new_root


def generate(decorated: DNode, symbols: list[SemSymbol]) -> ICGResult:
    gen = _Gen(symbols)
    gen.stmt(decorated)
    code = _prune_labels(gen.out)
    _number(code)
    funcs = []
    per: dict[str, list[Instr]] = {}
    for ins in code:
        per.setdefault(ins.func, []).append(ins)
        if ins.op == "func":
            funcs.append(ins.res)
    triples = []
    for fname in funcs:
        order_src = per.get(fname, [])
        trip = build_triples(order_src, gen.multi, 0)
        ind = build_triples(order_src, gen.multi, 100)
        triples.append(FuncTriples(fname, trip, ind, [(k, f"({t.no})") for k, t in enumerate(ind)]))
    return ICGResult(code, funcs, triples, build_blocks(code), _address_tree(decorated, gen.addr),
                     gen.notes, gen.total_temps, gen.multi, gen.types)


def generate_from(sem: SemanticResult) -> Optional[ICGResult]:
    if sem is None or sem.decorated is None:
        return None
    return generate(sem.decorated, sem.symbols)


# ===================================================================== expression lab
@dataclass
class DagNode:
    id: int
    op: str  # operator, or the name / constant for a leaf
    left: Optional[int]
    right: Optional[int]
    uses: int = 0
    leaf: bool = False


@dataclass
class ExprLab:
    ok: bool
    error: str = ""
    expr: str = ""
    postfix: str = ""
    tac: list[Instr] = field(default_factory=list)
    triples: Optional[FuncTriples] = None
    tree: Optional[DNode] = None
    dag: list[DagNode] = field(default_factory=list)
    dag_code: list[str] = field(default_factory=list)
    shared: int = 0
    result: Optional[ICGResult] = None
    parse_tree: list[str] = field(default_factory=list)  # the derivation tree of the lecture's grammar (E, T, F)
    syntax_tree: list[str] = field(default_factory=list)  # the same expression as a syntax tree
    dag_text: list[str] = field(default_factory=list)  # the DAG, one node per line
    parse_nodes: int = 0
    syntax_nodes: int = 0
    parse_note: str = ""  # why there is no parse tree (an operator outside the lecture's grammar)


# ---- parse tree of the lecture's grammar:  E -> E + T | E - T | T ,  T -> T * F | T / F | T % F | F ,
#      F -> ( E ) | - F | id | num | id [ E ]
def _parse_tree(toks: list) -> tuple[Optional[tuple], str]:
    pos = [0]

    def peek() -> str:
        return toks[pos[0]].lexeme if pos[0] < len(toks) else ""

    def take() -> str:
        pos[0] += 1
        return toks[pos[0] - 1].lexeme

    def E() -> tuple:
        node = ("E", [T()])
        while peek() in ("+", "-"):
            op = take()
            node = ("E", [node, (op, []), T()])
        return node

    def T() -> tuple:
        node = ("T", [F()])
        while peek() in ("*", "/", "%"):
            op = take()
            node = ("T", [node, (op, []), F()])
        return node

    def F() -> tuple:
        t = peek()
        if t == "(":
            take()
            inner = E()
            if peek() != ")":
                raise ValueError("missing )")
            take()
            return ("F", [("(", []), inner, (")", [])])
        if t == "-":
            take()
            return ("F", [("-", []), F()])
        if not t or not (t[0].isalnum() or t[0] == "_"):
            raise ValueError(f"unexpected '{t}'")
        take()
        leaf = (("id" if (t[0].isalpha() or t[0] == "_") else "num") + f" ({t})", [])
        if peek() == "[":
            take()
            idx = E()
            if peek() != "]":
                raise ValueError("missing ]")
            take()
            return ("F", [leaf, ("[", []), idx, ("]", [])])
        return ("F", [leaf])

    try:
        tree = E()
        if pos[0] != len(toks):
            return None, f"'{peek()}' is outside the lecture grammar"
        return tree, ""
    except ValueError as e:
        return None, str(e)


def _tree_lines(node: tuple, prefix: str = "", last: bool = True, root: bool = True, out: Optional[list] = None) -> list[str]:
    out = [] if out is None else out
    label, kids = node
    out.append(label if root else prefix + ("└─ " if last else "├─ ") + label)
    child_prefix = "" if root else prefix + ("   " if last else "│  ")
    for k, c in enumerate(kids):
        _tree_lines(c, child_prefix, k == len(kids) - 1, False, out)
    return out


def _count(node: tuple) -> int:
    return 1 + sum(_count(c) for c in node[1])


def _syntax_node(n: DNode) -> tuple:
    t = n.ast_type
    if t == "BinaryOp":
        return (n.label, [_syntax_node(n.children[0]), _syntax_node(n.children[1])])
    if t == "UnaryOp":
        return ("uminus" if n.label.endswith("-") else n.label.split()[-1], [_syntax_node(n.children[0])])
    if t == "Index":
        return ("[]", [_syntax_node(n.children[0]), _syntax_node(n.children[1])])
    return (n.label, [])


def _postfix(n: DNode) -> list[str]:
    t = n.ast_type
    if t == "BinaryOp":
        return _postfix(n.children[0]) + _postfix(n.children[1]) + [n.label]
    if t == "UnaryOp":
        return _postfix(n.children[0]) + ["uminus" if n.label.endswith("-") else n.label.split()[-1]]
    if t == "Index":
        return _postfix(n.children[0]) + _postfix(n.children[1]) + ["[]"]
    return [n.label]


def _build_dag(root: DNode) -> tuple[list[DagNode], int]:
    nodes: list[DagNode] = []
    table: dict[tuple, int] = {}

    def node(key: tuple, op: str, left: Optional[int], right: Optional[int], leaf: bool) -> int:
        if key in table:
            return table[key]
        nodes.append(DagNode(len(nodes) + 1, op, left, right, 0, leaf))
        table[key] = len(nodes)
        for ch in (left, right):
            if ch is not None:
                nodes[ch - 1].uses += 1
        return len(nodes)

    def walk(n: DNode) -> int:
        t = n.ast_type
        if t == "BinaryOp":
            l, r = walk(n.children[0]), walk(n.children[1])
            return node((n.label, l, r), n.label, l, r, False)
        if t == "UnaryOp" and not n.label.startswith("pre"):
            x = walk(n.children[0])
            word = n.label.split()[-1]
            return node((word, x, None), word, x, None, False)
        if t == "Index":
            l, r = walk(n.children[0]), walk(n.children[1])
            return node(("[]", l, r), "[]", l, r, False)
        return node(("leaf", n.label), n.label, None, None, True)

    top = walk(root)
    return nodes, top


def _find_rhs(decorated: DNode) -> Optional[DNode]:
    for f in decorated.children:
        if f.ast_type == "FunctionDef" and "main" in f.label:
            block = next((c for c in f.children if c.ast_type == "Block"), None)
            if block is None:
                return None
            for st in reversed(block.children):
                if st.ast_type == "Assign" and st.label == "=":
                    return st.children[1]
    return None


LAB_PRESETS: tuple[tuple[str, str], ...] = (
    ("Lecture examples ▾", ""),
    ("id + id * id  (slide 17)", "a + a * a"),
    ("b * -c + b * -c  (slide 11)", "b * -c + b * -c"),
    ("(a+b)*(c-d)+((e/f)*(a+b))  (example 2)", "(a+b)*(c-d)+((e/f)*(a+b))"),
    ("(a+b*c)-(d/(b*c))  (slide 21)", "(a+b*c)-(d/(b*c))"),
    ("a + b * c * d  (slide 20)", "b + c * d"),
    ("Task: (a+b)*c", "(a+b)*c"),
    ("Task: 2*7+3", "2*7+3"),
    ("Task: a*(b+c)-d/2", "a*(b+c)-d/2"),
    ("Task: (a+b*c)/(a-b*c)", "(a+b*c)/(a-b*c)"),
    ("Task: 4+2*10+3*(5+1)", "4+2*10+3*(5+1)"),
    ("Write quads: (x+y)*(y+z)+(x+y+z)", "(x+y)*(y+z)+(x+y+z)"),
    ("Write quads: (a+b)*(a+b+c)", "(a+b)*(a+b+c)"),
    ("Write quads: a+b*c/e^f+b*a  (^ as *)", "a+b*c/e*f+b*a"),
)


def run_expr_lab(text: str, var_type: str = "int") -> ExprLab:
    """One expression -> postfix, DAG, TAC (tree and DAG), quadruples, triples."""
    from .pipeline import compile_source  # local import: pipeline imports this module

    text = text.strip().rstrip(";")
    if not text:
        return ExprLab(False, "Type an expression, for example  a + a * (b - c) + (b - c) * d")
    lex = Lexer(text).tokenize()
    if lex.errors:
        return ExprLab(False, lex.errors[0].message)
    toks = [t for t in lex.tokens if t.type.name != "EOF"]
    names: dict[str, str] = {}
    in_index: set[str] = set()  # names used inside [ ]  must be integers
    depth = 0
    for k, t in enumerate(toks):
        if t.lexeme == "[":
            depth += 1
        elif t.lexeme == "]":
            depth -= 1
        if t.type.name == "IDENTIFIER":
            nxt = toks[k + 1].lexeme if k + 1 < len(toks) else ""
            if nxt == "(":
                return ExprLab(False, f"Function calls are not supported in the lab ('{t.lexeme}'); compile a program instead.")
            if depth > 0:
                in_index.add(t.lexeme)
            if t.lexeme not in names or nxt == "[":
                names[t.lexeme] = "array" if nxt == "[" else "var"
    names.pop("result", None)
    decls = [f"{var_type} result;"]
    for name, kind in names.items():
        ty = "int" if name in in_index else var_type
        decls.append(f"{ty} {name}[100];" if kind == "array" else f"{ty} {name} = 1;")
    src = "int main()\n{\n    " + "\n    ".join(decls) + f"\n    result = {text};\n}}\n"
    res = compile_source(src)
    if res.parse is None or res.parse.errors:
        err = res.parse.errors[0] if res.parse and res.parse.errors else None
        return ExprLab(False, (err.message if err else "The expression could not be read."))
    sem = res.semantic
    if sem is None or sem.errors:
        return ExprLab(False, sem.errors[0].message if sem and sem.errors else "Semantic error.")
    rhs = _find_rhs(sem.decorated)
    if rhs is None:
        return ExprLab(False, "Could not find the expression.")
    icg = generate(sem.decorated, sem.symbols)
    stmt_line = 3 + len(decls)  # the line of "result = ...;" in the wrapper program
    code = [i for i in icg.instrs if i.func == "main" and i.is_real and i.line == stmt_line]
    for k, ins in enumerate(code):
        ins.no = k
    nodes, top = _build_dag(rhs)
    shared = sum(1 for n in nodes if n.uses > 1 and not n.leaf)
    dag_code, temp_of, tn = [], {}, 0
    for n in nodes:
        if n.leaf:
            temp_of[n.id] = n.op
            continue
        tn += 1
        temp_of[n.id] = f"t{tn}"
        a = temp_of[n.left]
        if n.op == "[]":
            dag_code.append(f"t{tn} = {a}[{temp_of[n.right]}]")
        elif n.right is None:
            dag_code.append(f"t{tn} = {n.op} {a}")
        else:
            dag_code.append(f"t{tn} = {a} {n.op} {temp_of[n.right]}")
    dag_code.append(f"result = {temp_of[top]}")
    trip = build_triples(code, icg.multi_temps, 0)
    ft = FuncTriples("expression", trip, build_triples(code, icg.multi_temps, 100),
                     [(k, f"({t.no})") for k, t in enumerate(build_triples(code, icg.multi_temps, 100))])
    ptree, why = _parse_tree(toks)
    stree = _syntax_node(rhs)
    names_of = {n.id: (n.op if n.leaf else f"n{n.id}") for n in nodes}
    dag_text = []
    for n in nodes:
        if n.leaf:
            dag_text.append(f"n{n.id}  {n.op}   (leaf){'   used ' + str(n.uses) + 'x' if n.uses > 1 else ''}")
        else:
            kids = ", ".join(names_of[k] for k in (n.left, n.right) if k is not None)
            dag_text.append(f"n{n.id}  {n.op}  ({kids}){'   SHARED: used ' + str(n.uses) + 'x' if n.uses > 1 else ''}")
    return ExprLab(True, "", text, " ".join(_postfix(rhs)), code, ft, _address_tree(rhs, {}), nodes, dag_code,
                   shared, icg, _tree_lines(ptree) if ptree else [], _tree_lines(stree), dag_text,
                   _count(ptree) if ptree else 0, _count(stree), why)


# ====================================================================== teaching text
# (group, production, semantic rule / translation action)
SCHEME_ROWS: list[tuple[str, str, str]] = [
    ("expression", "E → E1 + E2", "E.addr = new Temp();  E.code = E1.code || E2.code || gen( E.addr '=' E1.addr '+' E2.addr )"),
    ("expression", "E → - E1", "E.addr = new Temp();  E.code = E1.code || gen( E.addr '=' 'minus' E1.addr )"),
    ("expression", "E → ( E1 )", "E.addr = E1.addr;  E.code = E1.code"),
    ("expression", "E → id", "E.addr = top.get( id.lexeme );  E.code = ''   (no code: the name is the address)"),
    ("expression", "E → num", "E.addr = num.lexval;  E.code = ''"),
    ("expression", "E → E1  (types differ)", "E.addr = new Temp();  gen( E.addr '=' '(' type ')' E1.addr )   (coercion from the semantic phase)"),
    ("statement", "S → id = E ;", "S.code = E.code || gen( top.get(id) '=' E.addr )"),
    ("statement", "S → id op= E ;", "S.code = E.code || gen( id.addr '=' id.addr op E.addr )"),
    ("array", "L → id [ E ]", "L.addr = new Temp();  gen( L.addr '=' E.addr '*' L.type.width )"),
    ("array", "E → L", "E.addr = new Temp();  gen( E.addr '=' L.array '[' L.addr ']' )"),
    ("array", "S → L = E ;", "gen( L.array '[' L.addr ']' '=' E.addr )"),
    ("call", "E → id ( E1 , ... , En )", "for each Ei:  gen( 'param' Ei.addr );   E.addr = new Temp();  gen( E.addr '=' 'call' id ',' n )"),
    ("boolean", "B → B1 || B2", "B1.true = B.true or newlabel();  B1.false = fall;  B2.true = B.true;  B2.false = B.false;  B.code = B1.code || B2.code (|| label)"),
    ("boolean", "B → B1 && B2", "B1.true = fall;  B1.false = B.false or newlabel();  B2.true = B.true;  B2.false = B.false"),
    ("boolean", "B → ! B1", "B1.true = B.false;  B1.false = B.true;  B.code = B1.code"),
    ("boolean", "B → E1 rel E2", "B.code = E1.code || E2.code || gen( 'if' E1.addr rel E2.addr 'goto' B.true ) || gen( 'goto' B.false )"),
    ("control", "S → if ( B ) S1", "B.true = fall;  B.false = S1.next = S.next;  S.code = B.code || S1.code"),
    ("control", "S → if ( B ) S1 else S2", "B.true = fall;  B.false = newlabel();  S1.next = S2.next = S.next;  S.code = B.code || S1.code || gen( 'goto' S.next ) || label( B.false ) || S2.code"),
    ("control", "S → while ( B ) S1", "begin = newlabel();  B.true = fall;  B.false = S.next;  S1.next = begin;  S.code = label( begin ) || B.code || S1.code || gen( 'goto' begin )"),
    ("control", "S → do S1 while ( B )", "begin = newlabel();  B.true = begin;  B.false = fall;  S.code = label( begin ) || S1.code || B.code"),
    ("control", "S → for ( S0 ; B ; S2 ) S1", "S.code = S0.code || label( cond ) || B.code || S1.code || label( update ) || S2.code || gen( 'goto' cond )"),
    ("control", "S → return E ;", "S.code = E.code || gen( 'return' E.addr )"),
    ("control", "S → break ;  |  continue ;", "gen( 'goto' enclosing-loop.next )  /  gen( 'goto' enclosing-loop.begin )"),
]

NOTATION = """\
Why intermediate code?  (from the lecture)
  Intermediate code is the interface between the front end and the back end:
  the details of the source language stay in the front end, the details of
  the target machine stay in the back end.
  Without it every new machine needs a full new compiler. With m languages
  and n machines you would write m front ends, m x n optimizers and
  m x n code generators, and the optimizer - one of the largest and hardest
  parts of a compiler - could not be reused.
  With an IR you write only m front ends, 1 machine-independent optimizer
  and n code generators. The analysis part stays the same for every
  machine; only the synthesis part changes. It is also easier to improve
  performance by optimizing the intermediate code.

Kinds of intermediate representation
  High-level IR  close to the source language: easy to generate, easy to
                 modify for performance, but less suited to machine-level
                 optimization.
  Low-level IR   close to the target machine: good for register and memory
                 allocation and instruction selection, i.e. machine-dependent
                 optimization. Three-address code is of this kind.
  Language specific (e.g. Java byte code) or language independent.
  A good IR is easy to produce, easy to translate to machine code, a sort of
  universal assembly language, and has NO machine-specific parameters
  (no registers, no addresses).
  By form:   graphical  - syntax tree, DAG, control-flow graph
             tuple      - three-address code (quadruples, triples, indirect triples)
             stack      - postfix notation / stack machine code
  Static Single Assignment (SSA) is a newer form in which every variable is
  assigned exactly once; it makes some optimizations more effective. This app
  does not build SSA.

Intermediate representations
  The front end (lexical + syntax + semantic) turns the source into an
  intermediate representation (IR). The IR does not depend on the machine,
  so one front end can feed many back ends.
  - Syntax tree: the AST. Compact, good for type checking.
  - DAG: a syntax tree where equal sub-expressions are shared.
  - Postfix: operators after operands, no brackets.  a + b * c  ->  a b c * +
  - Three-address code (TAC): at most one operator on the right side.
        a + b * c   becomes   t1 = b * c
                              t2 = a + t1

Kinds of three-address instructions
  x = y op z           binary operation
  x = op y             unary operation
  x = y                copy
  x = (type) y         conversion (coercion from the semantic phase)
  goto L               unconditional jump
  if x rel y goto L    conditional jump
  param x / call p, n / return x      procedure calls
  x = y[i]  /  x[i] = y               array access (i is a byte offset)

Instruction names: the lecture and this app
  func begin f / func end      func f(params) / endfunc
  param p                      param x                 value parameter
  refparam p                   param &x                the ADDRESS of x is passed
  call f, n                    t = call f, n
  return / return a            ret / ret x
  a = b[i]  /  a[i] = b        same (the index is a byte offset)
  a = &b                       &x  (only as an argument: references and arrays)
  *a = b  /  a = *b            a[0] = b  /  a = b[0]  (a reference parameter holds an address;
                               offset 0 reads or writes the variable it points to)
  Also in this app:  alloc (an array's size), print / read (cout, cin),
  x = (type) y (conversion).

Parse tree, syntax tree, DAG
  For  id + id * id  the parse tree has a node for every grammar symbol
  (E, T, F chains), the syntax tree keeps only the operators and operands,
  and the DAG additionally shares equal sub-expressions (the two ids become
  one node). The Expression Lab shows all three, with their node counts.

Addresses
  A source NAME, a CONSTANT, or a compiler-made TEMPORARY (t1, t2 ...).
  Temporaries are what make the code three-address: every intermediate
  result gets a name of its own.

Three ways to store the same TAC
  Quadruples        (op, arg1, arg2, result)
                    The result is a name, so an optimizer can move or delete
                    instructions without changing the others.
  Triples           (op, arg1, arg2)
                    A result is referred to by the NUMBER of the triple that
                    computed it, e.g. (3). Smaller, but moving a triple
                    breaks every number that points to it.
  Indirect triples  a list of pointers to triples.
                    The optimizer reorders the LIST only; the triples keep
                    their numbers, and equal triples can be shared.

Attributes used by the translation
  E.addr   where the value of E is kept                  (synthesized)
  S.code   the code generated for S                      (synthesized)
  S.next   label of the instruction after S              (inherited)
  B.true / B.false   where a condition jumps             (inherited)
  'fall' means no jump: control just continues to the next instruction.
  The scheme is L-attributed, so one left-to-right pass makes the code.

Boolean expressions: jumping code (short-circuit)
  a < b && c < d  is not computed as a value. It becomes jumps: if the
  first test fails the second one is skipped. That is why
  p != 0 && 10 / p > 1  is safe. If the true branch is the next
  instruction, only the failing jump is written:  if a >= b goto B.false
  Backpatching is the alternative: jump targets stay empty and are filled
  in as soon as the label is known.

Basic blocks and the flow graph
  A basic block is a run of instructions with one entry (its first
  instruction) and one exit (its last). Leaders start a block:
    1. the first instruction
    2. every instruction that is a jump target
    3. every instruction right after a jump
  A block runs from a leader up to the next leader. Edges of the flow graph
  connect a block to the blocks control can reach next; a loop is a back
  edge. The optimizer (next phase) works on this graph.
"""