"""Phase 5: optimization of the three-address code.

`optimize(icg, symbols, enabled)` improves the code of every function without changing what the
program does, and records every single change in a log (`OptStep`), so the GUI can replay it.

Passes (each can be switched off):
  constprop    constant propagation          x = 3; y = x + 1        ->  y = 3 + 1
  copyprop     copy propagation              t1 = a; b = t1 * 2      ->  b = a * 2
  fold         constant folding              y = 3 + 1               ->  y = 4   (also constant branches)
  algebra      algebraic identities          x + 0, x * 1, x * 0     ->  x, x, 0
  strength     strength reduction            x * 2                   ->  x + x
  cse          common sub-expressions        t1 = b - c ... t4 = b - c  ->  t4 = t1
  jumps        jump optimization             goto to a goto, goto next line, branch over a jump
  unreachable  unreachable code              code that no path can reach
  licm         loop-invariant code motion    computed again and again in a loop -> computed once before it
  dce          dead code elimination         assignments whose value is never used (liveness analysis)

The passes run in rounds until nothing changes, because one pass creates work for another.
Everything here is conservative: globals, variables that may be changed by a call (reference
parameters) and temporaries with more than one definition are never touched.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Callable, Iterable, Optional

from .icg import (NEGATE, NUM_RE, TEMP_RE, Block, FuncTriples, ICGResult, Instr, _number, _prune_labels,
                  build_blocks, build_triples)
from .semantic import SemSymbol

MAX_ROUNDS = 12
IDENT_RE = re.compile(r"^[A-Za-z_]\w*$")
NOT_VARS = {"true", "false", "endl"}
INT_MIN, INT_MAX = -(2 ** 31), 2 ** 31 - 1
COMMUTATIVE = {"+", "*", "==", "!="}
VALUE_FIELDS = {
    "copy": ("a1",), "bin": ("a1", "a2"), "un": ("a1",), "cast": ("a1",), "load": ("a2",),
    "store": ("a2", "res"), "if": ("a1", "a2"), "ifFalse": ("a1",), "param": ("a1",), "ret": ("a1",),
    "print": ("a1",),
}

# key, title, what it does, before, after
PASSES: list[tuple[str, str, str, str, str]] = [
    ("constprop", "Constant propagation", "A variable that always holds a known constant is replaced by it.",
     "x = 3\ny = x + 1", "x = 3\ny = 3 + 1"),
    ("copyprop", "Copy propagation", "After  a = b  uses of a can use b directly, which often makes the copy dead.",
     "t1 = a\nb = t1 * 2", "t1 = a\nb = a * 2"),
    ("fold", "Constant folding", "An operation on constants is done by the compiler. Branches on constants too.",
     "y = 3 + 4 * 2", "y = 11"),
    ("algebra", "Algebraic simplification", "Identities:  x + 0, x - 0, x * 1, x / 1  are x;  x * 0 is 0.",
     "y = x * 1", "y = x"),
    ("strength", "Strength reduction", "Replace an expensive operation by a cheaper one:  x * 2  becomes  x + x.",
     "y = x * 2", "y = x + x"),
    ("cse", "Common sub-expressions", "The same expression with unchanged operands is computed once, then reused.",
     "t1 = b - c\n...\nt4 = b - c", "t1 = b - c\n...\nt4 = t1"),
    ("jumps", "Jump optimization", "Jump to a jump, jump to the next line, and a branch around a jump are simplified.",
     "if a < b goto L1\ngoto L2\nL1:", "if a >= b goto L2\nL1:"),
    ("unreachable", "Unreachable code", "Code that no path from the function's start can reach is deleted.",
     "goto L3\nx = 5\nL3:", "goto L3\nL3:"),
    ("licm", "Loop-invariant code motion", "A computation whose operands do not change in a loop is moved before it.",
     "L1: t1 = n * 4 ...", "t1 = n * 4\nL1: ..."),
    ("dce", "Dead code elimination", "A value that is never used is not computed (found with liveness analysis).",
     "t1 = a + b   (t1 never used)", "(removed)"),
]
PASS_TITLES = {k: t for k, t, *_ in PASSES}


# ------------------------------------------------------------------------------ data
@dataclass
class OptStep:
    no: int
    round: int
    func: str
    key: str  # one of PASSES
    before: str
    after: str  # "(removed)" when the instruction is deleted
    why: str
    line: int = 0
    col: int = 0
    length: int = 1

    @property
    def title(self) -> str:
        return PASS_TITLES.get(self.key, self.key)


@dataclass
class LiveRow:
    func: str
    block: int
    labels: str
    use: str
    defs: str
    live_in: str
    live_out: str


@dataclass
class OptResult:
    before: ICGResult
    after: ICGResult
    steps: list[OptStep]
    counts: dict[str, int]  # pass key -> number of changes
    rounds: int
    enabled: set[str]
    liveness: list[LiveRow]
    liveness_rounds: dict[str, int]  # function -> iterations until the sets stopped changing
    by_function: list[tuple[str, int, int]]  # (function, instructions before, after)
    notes: list[str] = field(default_factory=list)

    @property
    def removed(self) -> int:
        return len(self.before.real) - len(self.after.real)


# -------------------------------------------------------------------------- literals
def _num(x: str) -> Optional[float | int]:
    if not x or not NUM_RE.match(x):
        return None
    return float(x) if "." in x else int(x)


def _fmt(v: float | int) -> Optional[str]:
    if isinstance(v, int):
        return str(v) if INT_MIN <= v <= INT_MAX else None
    s = format(v, ".10g")
    if "e" in s or "inf" in s or "nan" in s:
        return None
    return s if "." in s else s + ".0"


def _trunc_div(l: int, r: int) -> int:
    q = abs(l) // abs(r)
    return -q if (l < 0) != (r < 0) else q


def fold_bin(op: str, a: str, b: str) -> Optional[str]:
    l, r = _num(a), _num(b)
    if l is None or r is None:
        return None
    if op in ("<", ">", "<=", ">=", "==", "!="):
        res = {"<": l < r, ">": l > r, "<=": l <= r, ">=": l >= r, "==": l == r, "!=": l != r}[op]
        return "1" if res else "0"
    isf = isinstance(l, float) or isinstance(r, float)
    if op == "+":
        return _fmt(l + r)
    if op == "-":
        return _fmt(l - r)
    if op == "*":
        return _fmt(l * r)
    if op == "/":
        if r == 0:
            return None
        return _fmt(l / r if isf else _trunc_div(l, r))
    if op == "%":
        if isf or r == 0:
            return None
        return _fmt(l - r * _trunc_div(l, r))
    return None


def fold_un(op: str, a: str) -> Optional[str]:
    v = _num(a)
    if v is None:
        return None
    if op == "-":
        return _fmt(-v)
    if op == "!":
        return "1" if v == 0 else "0"
    return None


def fold_cast(typ: str, a: str) -> Optional[str]:
    v = _num(a)
    if v is None:
        return None
    if typ in ("int", "long", "short"):
        return _fmt(int(v))
    if typ == "bool":
        return "1" if v != 0 else "0"
    if typ in ("float", "double"):
        return _fmt(float(v))
    return None


def truth(x: str) -> Optional[bool]:
    if x == "true":
        return True
    if x == "false":
        return False
    v = _num(x)
    return None if v is None else v != 0


def _is_var(x: str) -> bool:
    return bool(x) and bool(IDENT_RE.match(x)) and x not in NOT_VARS


def simplify(op: str, a: str, b: str, en: set[str]) -> Optional[tuple]:
    """Identities for  a op b  where at most one side is a constant. -> ("copy", x) | ("lit", s) | ("bin", op, x, y)"""
    la, lb = _num(a), _num(b)
    if la is not None and lb is not None:
        return None
    zero = lambda v: v is not None and v == 0  # noqa: E731
    one = lambda v: v is not None and v == 1  # noqa: E731
    two = lambda v: v is not None and v == 2  # noqa: E731
    if "algebra" in en:
        if op == "+":
            if zero(lb):
                return ("copy", a)
            if zero(la):
                return ("copy", b)
        if op == "-" and zero(lb):
            return ("copy", a)
        if op == "*":
            if one(lb):
                return ("copy", a)
            if one(la):
                return ("copy", b)
            if zero(lb):
                return ("lit", b)
            if zero(la):
                return ("lit", a)
        if op == "/" and one(lb):
            return ("copy", a)
    if "strength" in en and op == "*":
        if two(lb) and la is None:
            return ("bin", "+", a, a)
        if two(la) and lb is None:
            return ("bin", "+", b, b)
    return None


# ------------------------------------------------------------------- instruction facts
def operand_vars(x: str) -> list[str]:
    """Variables read by one operand.  &a[t3] reads t3 (the address of a itself is not a read of a's value)."""
    if x.startswith("&"):
        inner = x[1:]
        if "[" in inner:
            off = inner[inner.index("[") + 1:-1]
            return [off] if _is_var(off) else []
        return []
    return [x] if _is_var(x) else []


def uses_of(ins: Instr) -> list[str]:
    return [v for f in VALUE_FIELDS.get(ins.op, ()) for v in operand_vars(getattr(ins, f))]


def def_of(ins: Instr) -> Optional[str]:
    if ins.op in ("copy", "bin", "un", "cast", "load", "read", "call") and ins.res:
        return ins.res
    return None


@dataclass
class _Ctx:
    func: str
    enabled: set[str]
    unsafe: set[str]  # globals, reference parameters, variables passed by reference, multi-def temps
    params: set[str]
    multi: set[str]

    def tracked(self, name: str) -> bool:
        return _is_var(name) and name not in self.unsafe and name not in self.multi


class _Rec:
    def __init__(self, steps: list[OptStep], counts: Counter) -> None:
        self.steps, self.counts, self.func, self.round = steps, counts, "", 1

    def log(self, key: str, before: str, after: str, why: str, ins: Instr) -> None:
        self.steps.append(OptStep(len(self.steps) + 1, self.round, self.func, key, before, after, why,
                                  ins.line, ins.col, ins.length))
        self.counts[key] += 1


def _labelpos(code: list[Instr]) -> dict[str, int]:
    pos: dict[str, int] = {}
    for k, ins in enumerate(code):
        if ins.op == "label" and ins.res not in pos:
            pos[ins.res] = k
    return pos


# ------------------------------------------------------------------ pass: constants (global)
def global_constprop(code: list[Instr], ctx: _Ctx, rec: _Rec) -> tuple[list[Instr], bool]:
    """A local variable that is assigned exactly once, with a constant, is that constant everywhere."""
    if "constprop" not in ctx.enabled:
        return code, False
    defs: dict[str, list[int]] = {}
    for k, ins in enumerate(code):
        d = def_of(ins)
        if d:
            defs.setdefault(d, []).append(k)
    const: dict[str, str] = {}
    for name, where in defs.items():
        if len(where) != 1 or not ctx.tracked(name) or name in ctx.params or TEMP_RE.match(name):
            continue
        ins = code[where[0]]
        if ins.op == "copy" and _num(ins.a1) is not None:
            # every use must come after the one assignment, otherwise an earlier use sees another value
            if all(j > where[0] for j, u in enumerate(code) if name in uses_of(u)):
                const[name] = ins.a1
    if not const:
        return code, False
    changed = False
    for ins in code:
        for f in VALUE_FIELDS.get(ins.op, ()):
            v = getattr(ins, f)
            if v in const and ins is not code[defs[v][0]]:
                before = ins.text()
                setattr(ins, f, const[v])
                rec.log("constprop", before, ins.text(), f"{v} is assigned only once, the constant {const[v]}", ins)
                changed = True
    return code, changed


# ------------------------------------------------------- pass: local value propagation / folding / CSE
def local_opt(code: list[Instr], ctx: _Ctx, rec: _Rec) -> tuple[list[Instr], bool]:
    en = ctx.enabled
    out: list[Instr] = []
    changed = False
    const: dict[str, str] = {}
    copy: dict[str, str] = {}
    avail: dict[tuple, str] = {}

    def kill(v: str) -> None:
        const.pop(v, None)
        copy.pop(v, None)
        for k in [k for k, c in copy.items() if c == v]:
            del copy[k]
        for k in [k for k, h in avail.items() if h == v or v in k[1:]]:
            del avail[k]

    for ins in code:
        if ins.op == "label":
            const.clear(); copy.clear(); avail.clear()
            out.append(ins)
            continue
        if not ins.is_real:
            out.append(ins)
            continue

        # 1. propagate constants and copies into the operands
        for f in VALUE_FIELDS.get(ins.op, ()):
            v = getattr(ins, f)
            if not v:
                continue
            if v in const and "constprop" in en:
                before = ins.text()
                setattr(ins, f, const[v])
                rec.log("constprop", before, ins.text(), f"{v} is the constant {const[v]} at this point", ins)
                changed = True
            elif v in copy and "copyprop" in en:
                before = ins.text()
                setattr(ins, f, copy[v])
                rec.log("copyprop", before, ins.text(), f"{v} is a copy of {copy[v]} at this point", ins)
                changed = True

        # 2. fold, simplify
        before = ins.text()
        if ins.op == "bin":
            lit = fold_bin(ins.sym, ins.a1, ins.a2) if "fold" in en else None
            if lit is not None:
                ins = replace(ins, op="copy", a1=lit, a2="", sym="")
                rec.log("fold", before, ins.text(), "both operands are constants, so it is computed now", ins)
                changed = True
            else:
                s = simplify(ins.sym, ins.a1, ins.a2, en)
                if s is not None:
                    if s[0] == "copy":
                        ins = replace(ins, op="copy", a1=s[1], a2="", sym="")
                        key, why = "algebra", "x+0, x-0, x*1 and x/1 are just x"
                    elif s[0] == "lit":
                        ins = replace(ins, op="copy", a1=s[1], a2="", sym="")
                        key, why = "algebra", "anything times 0 is 0"
                    else:
                        ins = replace(ins, sym=s[1], a1=s[2], a2=s[3])
                        key, why = "strength", "an addition is cheaper than a multiplication by 2"
                    rec.log(key, before, ins.text(), why, ins)
                    changed = True
        elif ins.op == "un" and "fold" in en:
            lit = fold_un(ins.sym, ins.a1)
            if lit is not None:
                ins = replace(ins, op="copy", a1=lit, a2="", sym="")
                rec.log("fold", before, ins.text(), "the operand is a constant", ins)
                changed = True
        elif ins.op == "cast" and "fold" in en:
            lit = fold_cast(ins.sym, ins.a1)
            if lit is not None:
                ins = replace(ins, op="copy", a1=lit, a2="", sym="")
                rec.log("fold", before, ins.text(), "the conversion of a constant is done now", ins)
                changed = True
        elif ins.op in ("if", "ifFalse") and "fold" in en:
            if ins.op == "if" and ins.sym:
                l, r = _num(ins.a1), _num(ins.a2)
                taken = None if (l is None or r is None) else fold_bin(ins.sym, ins.a1, ins.a2) == "1"
            elif ins.op == "if":
                taken = truth(ins.a1)
            else:
                t = truth(ins.a1)
                taken = None if t is None else (not t)
            if taken is not None:
                if taken:
                    ins = replace(ins, op="goto", a1="", a2="", sym="")
                    rec.log("fold", before, ins.text(), "the condition is always true, so it is a plain jump", ins)
                else:
                    rec.log("fold", before, "(removed)", "the condition is always false, so the jump is never taken", ins)
                    changed = True
                    continue
                changed = True
        if ins.op == "copy" and ins.a1 == ins.res and "copyprop" in en:
            rec.log("copyprop", ins.text(), "(removed)", "a variable copied to itself", ins)
            changed = True
            continue

        # 3. common sub-expressions
        key: Optional[tuple] = None
        if ins.op == "bin":
            a, b = ins.a1, ins.a2
            if ins.sym in COMMUTATIVE and a > b:
                a, b = b, a
            key = ("bin", ins.sym, a, b)
        elif ins.op == "un":
            key = ("un", ins.sym, ins.a1)
        elif ins.op == "cast":
            key = ("cast", ins.sym, ins.a1)
        elif ins.op == "load":
            key = ("load", ins.a1, ins.a2)
        if key is not None and "cse" in en and key in avail and avail[key] != ins.res and ctx.tracked(ins.res):
            holder = avail[key]
            before = ins.text()
            ins = replace(ins, op="copy", a1=holder, a2="", sym="")
            rec.log("cse", before, ins.text(), f"the same value was already computed into {holder}", ins)
            changed = True
            key = None

        # 4. what does this instruction change?
        if ins.op in ("store", "call", "alloc"):
            for k in [k for k in avail if k[0] == "load"]:
                del avail[k]
        if ins.op == "call":  # the callee may change a global or a variable passed by reference
            for k in [k for k in avail if any(x in ctx.unsafe for x in k[1:])]:
                del avail[k]
        d = def_of(ins)
        if d:
            kill(d)
            if ctx.tracked(d):
                if ins.op == "copy":
                    if _num(ins.a1) is not None or ins.a1 in ("true", "false"):
                        const[d] = ins.a1
                    elif ctx.tracked(ins.a1) and ins.a1 != d:
                        copy[d] = ins.a1
                elif key is not None and d not in key[1:]:
                    avail[key] = d
        out.append(ins)
    return out, changed


# --------------------------------------------------------------------------- pass: jumps
def jumps(code: list[Instr], ctx: _Ctx, rec: _Rec) -> tuple[list[Instr], bool]:
    if "jumps" not in ctx.enabled:
        return code, False
    changed = False
    pos = _labelpos(code)
    # 1. jump to a jump:  goto L1 ... L1: goto L2   becomes   goto L2
    for ins in code:
        if ins.op not in ("goto", "if", "ifFalse"):
            continue
        target, seen = ins.res, {ins.res}
        while target in pos:
            k = pos[target]
            while k < len(code) and code[k].op == "label":
                k += 1
            if k < len(code) and code[k].op == "goto" and code[k].res not in seen:
                target = code[k].res
                seen.add(target)
            else:
                break
        if target != ins.res:
            before = ins.text()
            old = ins.res
            ins.res = target
            rec.log("jumps", before, ins.text(), f"{old} only leads to another jump, so go to {target} directly", ins)
            changed = True
    # 2. branch around a jump / jump to the next instruction
    out: list[Instr] = []
    i = 0
    while i < len(code):
        ins = code[i]
        if ins.op in ("if", "ifFalse") and i + 1 < len(code) and code[i + 1].op == "goto":
            k, labels = i + 2, set()
            while k < len(code) and code[k].op == "label":
                labels.add(code[k].res)
                k += 1
            if ins.res in labels:
                before = ins.text() + "  ;  " + code[i + 1].text()
                new_target = code[i + 1].res
                if ins.op == "ifFalse":
                    new = replace(ins, op="if", res=new_target)
                elif ins.sym:
                    new = replace(ins, sym=NEGATE[ins.sym], res=new_target)
                else:
                    new = replace(ins, op="ifFalse", res=new_target)
                rec.log("jumps", before, new.text(), "the conditional jump skips over a jump: invert the test and drop the goto", ins)
                out.append(new)
                changed = True
                i += 2
                continue
        if ins.op == "goto":
            k = i + 1
            while k < len(code) and code[k].op == "label":
                if code[k].res == ins.res:
                    break
                k += 1
            else:
                k = -1
            if 0 < k < len(code) and code[k].op == "label" and code[k].res == ins.res:
                rec.log("jumps", ins.text(), "(removed)", "it jumps to the very next instruction", ins)
                changed = True
                i += 1
                continue
        out.append(ins)
        i += 1
    return _prune_labels(out), changed


# ---------------------------------------------------------------------- pass: unreachable
def unreachable(code: list[Instr], ctx: _Ctx, rec: _Rec) -> tuple[list[Instr], bool]:
    if "unreachable" not in ctx.enabled or not code:
        return code, False
    pos = _labelpos(code)
    seen: set[int] = set()
    stack = [0]
    while stack:
        i = stack.pop()
        if i in seen or i >= len(code):
            continue
        seen.add(i)
        ins = code[i]
        if ins.op == "goto":
            stack.append(pos.get(ins.res, len(code)))
        elif ins.op in ("if", "ifFalse"):
            stack += [i + 1, pos.get(ins.res, len(code))]
        elif ins.op in ("ret", "endfunc"):
            continue
        else:
            stack.append(i + 1)
    out: list[Instr] = []
    changed = False
    for k, ins in enumerate(code):
        if k in seen or ins.op in ("func", "endfunc"):
            out.append(ins)
        elif ins.is_real:
            rec.log("unreachable", ins.text(), "(removed)", "no path from the start of the function reaches it", ins)
            changed = True
        else:
            changed = True  # an unreachable label
    return out, changed


# ----------------------------------------------------------------------- pass: loops (LICM)
def licm(code: list[Instr], ctx: _Ctx, rec: _Rec) -> tuple[list[Instr], bool]:
    if "licm" not in ctx.enabled:
        return code, False
    pos = _labelpos(code)
    loops = sorted(
        ((pos[ins.res], j) for j, ins in enumerate(code)
         if ins.op in ("goto", "if", "ifFalse") and ins.res in pos and pos[ins.res] < j),
        key=lambda ij: ij[1] - ij[0])
    defcount = Counter(d for ins in code if (d := def_of(ins)))
    for head, tail in loops:
        # labels that sit together at the loop head: all of them must only be entered from inside the loop
        start = head
        while start > 0 and code[start - 1].op == "label":
            start -= 1
        end = head
        while end + 1 < len(code) and code[end + 1].op == "label":
            end += 1
        group = {code[k].res for k in range(start, end + 1)}
        outside_entry = any(
            ins.op in ("goto", "if", "ifFalse") and ins.res in group and not (start <= k <= tail)
            for k, ins in enumerate(code))
        if outside_entry or (start > 0 and code[start - 1].op in ("goto", "ret")):
            continue
        body = code[end + 1:tail + 1]
        written = {d for ins in body if (d := def_of(ins))}
        has_call = any(ins.op == "call" for ins in body)
        invariant: set[str] = set()
        hoisted: list[Instr] = []
        split: dict[int, Instr] = {}  # a named variable's assignment: the computation moves, the copy stays
        top = max((int(m) for i in code for m in (x[1:] for x in (i.res, i.a1, i.a2) if TEMP_RE.match(x or ""))), default=0)
        moved = True
        while moved:
            moved = False
            for ins in body:
                if ins in hoisted or id(ins) in split or ins.op not in ("bin", "un", "cast"):
                    continue
                named = not TEMP_RE.match(ins.res)
                if named:
                    # x = y + z  with a plain local variable x: compute y + z into a new temporary before the loop
                    if (ins.res in ctx.unsafe or not _is_var(ins.res) or ins.res in (ins.a1, ins.a2)
                            or ins.res in ctx.params):
                        continue
                elif ins.res in ctx.multi or defcount[ins.res] != 1:
                    continue
                if ins.op == "bin" and ins.sym in ("/", "%"):
                    continue  # might trap, so it must not run when the loop would not
                ok = True
                for v in (ins.a1, ins.a2):
                    if not v or _num(v) is not None or v in NOT_VARS or v in invariant:
                        continue
                    if v in written and v not in invariant:
                        ok = False
                    elif has_call and not TEMP_RE.match(v):
                        ok = False
                    elif not _is_var(v):
                        ok = False
                if ok and named:
                    top += 1
                    tmp = f"t{top}"
                    hoisted.append(replace(ins, res=tmp))
                    split[id(ins)] = replace(ins, op="copy", a1=tmp, a2="", sym="")
                    invariant.add(tmp)
                    moved = True
                elif ok:
                    hoisted.append(ins)
                    invariant.add(ins.res)
                    moved = True
        if hoisted:
            for ins in hoisted:
                rec.log("licm", ins.text(), "(moved before the loop)",
                        "its operands do not change inside the loop, so it is computed once", ins)
            ids = {id(h) for h in hoisted}
            new_body = [split.get(id(i), i) for i in body if id(i) not in ids]
            new_code = code[:start] + hoisted + code[start:end + 1] + new_body + code[tail + 1:]
            code[:] = new_code
            return code, True  # positions changed: let the next round continue
    return code, False


# ----------------------------------------------------------------------- liveness / DCE
def liveness(blocks: list[Block]) -> tuple[dict[int, set[str]], dict[int, set[str]], dict[int, set[str]],
                                            dict[int, set[str]], int]:
    use: dict[int, set[str]] = {}
    defs: dict[int, set[str]] = {}
    for b in blocks:
        u: set[str] = set()
        d: set[str] = set()
        for ins in b.instrs:
            for v in uses_of(ins):
                if v not in d:
                    u.add(v)
            x = def_of(ins)
            if x:
                d.add(x)
        use[b.id], defs[b.id] = u, d
    live_in = {b.id: set() for b in blocks}
    live_out = {b.id: set() for b in blocks}
    rounds = 0
    changed = True
    while changed:
        changed = False
        rounds += 1
        for b in reversed(blocks):
            out: set[str] = set()
            for s in b.succ:
                out |= live_in.get(s, set())
            new_in = use[b.id] | (out - defs[b.id])
            if out != live_out[b.id] or new_in != live_in[b.id]:
                live_out[b.id], live_in[b.id] = out, new_in
                changed = True
    return use, defs, live_in, live_out, rounds


def dce(code: list[Instr], ctx: _Ctx, rec: _Rec) -> tuple[list[Instr], bool]:
    if "dce" not in ctx.enabled:
        return code, False
    blocks = build_blocks(code)
    if not blocks:
        return code, False
    _use, _defs, _in, live_out, _ = liveness(blocks)
    dead: set[int] = set()
    dropped: set[int] = set()
    for b in blocks:
        live = set(live_out[b.id])
        for ins in reversed(b.instrs):
            d = def_of(ins)
            if d and d not in live and ctx.tracked(d):
                if ins.op in ("copy", "bin", "un", "cast", "load"):
                    dead.add(id(ins))
                    rec.log("dce", ins.text(), "(removed)", f"{d} is never used afterwards", ins)
                    continue
                if ins.op == "call":
                    dropped.add(id(ins))
                    before = ins.text()
                    ins.res = ""
                    rec.log("dce", before, ins.text(), f"the result {d} is never used", ins)
                    d = None
            if d:
                live.discard(d)
            live.update(uses_of(ins))
    out = [i for i in code if id(i) not in dead]
    return out, bool(dead or dropped)


# ---------------------------------------------------------------------------- driver
def _ctx_for(func: str, code: list[Instr], symbols: list[SemSymbol], globals_: set[str], multi: set[str],
             enabled: set[str]) -> _Ctx:
    ref_of: dict[str, tuple[bool, ...]] = {}
    for s in symbols:
        if s.kind == "function":
            ref_of[s.name] = tuple(bool(p[2]) for p in s.params)
    unsafe = set(globals_)
    header = next((i for i in code if i.op == "func"), None)
    params = {p.strip() for p in header.a1.split(",") if p.strip()} if header else set()
    mine = ref_of.get(func, ())
    plist = [p.strip() for p in header.a1.split(",") if p.strip()] if header else []
    for k, name in enumerate(plist):
        if k < len(mine) and mine[k]:
            unsafe.add(name)  # a reference parameter is visible to the caller
    for k, ins in enumerate(code):
        if ins.op == "call":
            n = int(ins.a2 or 0)
            args = [p for p in code[max(0, k - n):k] if p.op == "param"]
            flags = ref_of.get(ins.a1, ())
            for j, p in enumerate(args):
                name = p.a1[1:].split("[")[0] if p.a1.startswith("&") else p.a1
                if (j < len(flags) and flags[j] or p.a1.startswith("&")) and _is_var(name):
                    unsafe.add(name)
    return _Ctx(func, enabled, unsafe, params, multi)


def _count_temps(code: Iterable[Instr]) -> int:
    seen = set()
    for ins in code:
        d = def_of(ins)
        if d and TEMP_RE.match(d):
            seen.add((ins.func, d))
    return len(seen)


def optimize(icg: ICGResult, symbols: list[SemSymbol], enabled: Optional[set[str]] = None) -> OptResult:
    en = set(enabled) if enabled is not None else {k for k, *_ in PASSES}
    steps: list[OptStep] = []
    counts: Counter = Counter()
    rec = _Rec(steps, counts)
    globals_ = {s.name for s in symbols if s.level <= 1 and s.kind != "function"}
    segments: dict[str, list[Instr]] = {}
    order: list[str] = []
    for ins in icg.instrs:
        if ins.func not in segments:
            segments[ins.func] = []
            order.append(ins.func)
        segments[ins.func].append(replace(ins))
    before_n = {f: sum(1 for i in segments[f] if i.is_real) for f in order}
    total_rounds = 0
    for fname in order:
        code = segments[fname]
        if fname == "(globals)":
            continue
        rec.func = fname
        ctx = _ctx_for(fname, code, symbols, globals_, icg.multi_temps, en)
        passes: list[Callable] = [global_constprop, local_opt, jumps, unreachable, licm, dce]
        for rnd in range(1, MAX_ROUNDS + 1):
            rec.round = rnd
            changed = False
            for p in passes:
                code, ch = p(code, ctx, rec)
                changed = changed or ch
            total_rounds = max(total_rounds, rnd)
            if not changed:
                break
        segments[fname] = _prune_labels(code)
    final: list[Instr] = []
    for f in order:
        final.extend(segments[f])
    _number(final)
    funcs = [f for f in order if f]
    triples = []
    for f in funcs:
        mine = [i for i in final if i.func == f]
        t0, t1 = build_triples(mine, icg.multi_temps, 0), build_triples(mine, icg.multi_temps, 100)
        triples.append(FuncTriples(f, t0, t1, [(k, f"({t.no})") for k, t in enumerate(t1)]))
    after = ICGResult(final, funcs, triples, build_blocks(final), icg.tree, [], _count_temps(final), icg.multi_temps,
                      icg.types)

    # liveness of the ORIGINAL code, to show the data-flow analysis
    rows: list[LiveRow] = []
    live_rounds: dict[str, int] = {}
    for f in icg.functions:
        if f == "(globals)":
            continue
        blocks = [b for b in icg.blocks if b.func == f]
        if not blocks:
            continue
        use, defs, lin, lout, n = liveness(blocks)
        live_rounds[f] = n
        for b in blocks:
            # temporaries are left out: they only live inside one expression and would hide the real variables
            fmt = lambda s: ("{ " + ", ".join(sorted(x for x in s if not TEMP_RE.match(x))) + " }") if any(  # noqa: E731
                not TEMP_RE.match(x) for x in s) else "{ }"
            rows.append(LiveRow(f, b.id, ", ".join(b.labels), fmt(use[b.id]), fmt(defs[b.id]), fmt(lin[b.id]), fmt(lout[b.id])))
    by_func = [(f, before_n[f], sum(1 for i in segments[f] if i.is_real)) for f in order if f]
    return OptResult(icg, after, steps, dict(counts), total_rounds, en, rows, live_rounds, by_func)


NOTATION = """\
Why optimize?
  The code from the previous phase is correct but wasteful: it computes the
  same thing twice, adds zero, keeps variables nobody reads. An optimizer
  rewrites it into code that does the same job with fewer or cheaper steps.
  Rule number one: the program must do EXACTLY the same as before. When a
  change is not provably safe, the optimizer leaves the code alone.
  Code from the straightforward algorithms can often run faster, take less
  space, or both. The improvement comes from program transformations called
  optimizations. The process eliminates unwanted code lines and rearranges
  the statements of the code.
  Advantages of optimized code:
    - it executes faster
    - it uses memory efficiently
    - it gives better performance

The techniques of the lecture and the passes that do them
  1. Compile-time evaluation   constant folding        pass "fold"
                               constant propagation    pass "constprop" (+ "copyprop")
  2. Common sub-expression elimination                 pass "cse"
  3. Code movement (out of a loop)                     pass "licm"
  4. Dead code elimination     never executed, unreachable, or output never used
                                                       passes "unreachable", "jumps", "dce"
  5. Strength reduction        A * 2  ->  A + A        pass "strength"
  The "Lecture Examples" tab loads the lecture's own examples so you can watch each technique work.

Machine-independent optimization
  These passes work on the three-address code, before any machine is known.
  Code generation (next phase) then adds the machine-dependent part.

Local optimization (inside one basic block)
  Constant folding        3 + 4 * 2  ->  11              done at compile time
  Constant propagation    x = 3; y = x + 1  ->  y = 3 + 1
  Copy propagation        t1 = a; b = t1 * 2  ->  b = a * 2
  Algebraic identities    x + 0, x * 1  ->  x           x * 0  ->  0
  Strength reduction      x * 2  ->  x + x               cheaper operation
  Common sub-expression   the same (op, operand, operand) is computed once.
                          Needs "value numbering" or a DAG for the block.
  The facts known at one point are thrown away at a label, because another
  path may arrive there with different values.

Global optimization (over the whole flow graph) - data-flow analysis
  Liveness: a variable is LIVE at a point if its current value may be read
  later. A definition of a variable that is not live afterwards is DEAD.
      USE[B]  variables read in B before being written in B
      DEF[B]  variables written in B
      OUT[B] = union of IN[S]  for every successor S of B
      IN[B]  = USE[B]  union  ( OUT[B] - DEF[B] )
  Iterate over the blocks, backwards, until no set changes (a fixed point).
  Dead code elimination then deletes the dead assignments.
  Other analyses use the same idea: reaching definitions (forward, for
  constant propagation) and available expressions (forward, for CSE).

Loop optimization
  Programs spend most of their time in loops, so loops matter most.
  Loop-invariant code motion: a computation whose operands do not change in
  the loop is moved to just before it, so it runs once instead of n times.
  (Induction-variable strength reduction is the next step: i * 4 inside a
  loop where i grows by 1 becomes an addition of 4.)

Control-flow optimization
  Jump to a jump        goto L1 ... L1: goto L2   ->  goto L2
  Jump to next          goto L  followed by  L:    ->  nothing
  Branch around a jump  if x goto L1; goto L2; L1:  ->  ifFalse x goto L2
  Unreachable code      no path reaches it, so it is deleted
  Constant condition    if 1 goto L  ->  goto L        if 0 goto L  ->  nothing

Phase ordering
  Each pass can enable the next: propagation makes folding possible, folding
  makes a branch constant, that makes code unreachable, deleting it makes
  variables dead. So the passes run in rounds until a round changes nothing.

Why some things are NOT optimized here
  Globals, variables passed by reference and temporaries with two definitions
  (the result of && and ||) might change where the optimizer cannot see it,
  so they are left alone. Divisions are never moved out of a loop: they could
  trap when the loop would not have run.
"""


# ====================================================================== the lecture's examples
# (title, technique, program, pass that must fire, what to look for, input values for a test run)
LECTURE_EXAMPLES: list[tuple[str, str, str, str, str, list]] = [
    ("Circumference of a circle  (22/7) x Diameter", "Constant folding",
     "#include <iostream>\nusing namespace std;\nint main() {\n    double diameter;\n    cin >> diameter;\n"
     "    double circumference = (22.0 / 7.0) * diameter;\n    cout << circumference << endl;\n    return 0;\n}\n",
     "fold", "22.0 / 7.0 is computed by the compiler; only one multiplication is left", [7.0]),
    ("a = 3.14157 / 2", "Constant folding",
     "#include <iostream>\nusing namespace std;\nint main() {\n    double a = 3.14157 / 2;\n    cout << a << endl;\n"
     "    return 0;\n}\n",
     "fold", "the division is gone: a is the constant 1.570785", []),
    ("Area of a circle  pi x radius x radius", "Constant propagation",
     "#include <iostream>\nusing namespace std;\nint main() {\n    double pi = 3.14;\n    int radius = 10;\n"
     "    double area = pi * radius * radius;\n    cout << area << endl;\n    return 0;\n}\n",
     "constprop", "pi and radius are replaced by their values, then 3.14 x 10 x 10 is folded to 314", []),
    ("S1 = 4*i ... S4 = 4*i  (array indexes)", "Common sub-expression elimination",
     "#include <iostream>\nusing namespace std;\nint main() {\n    int a[10] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10};\n"
     "    int b[10] = {1, 1, 1, 1, 1, 1, 1, 1, 1, 1};\n    int i, n;\n    cin >> i >> n;\n    int x = a[i];\n"
     "    int y = b[i] + n;\n    cout << x << y << endl;\n    return 0;\n}\n",
     "cse", "the byte offset i * 4 is computed once and used for both a[i] and b[i]", [2, 5]),
    ("x = y + z inside a loop", "Code movement",
     "#include <iostream>\nusing namespace std;\nint main() {\n    int n, y, z, x = 0;\n    int a[50];\n"
     "    cin >> n >> y >> z;\n    for (int j = 0; j < n; j++) {\n        x = y + z;\n        a[j] = 6 * x * j;\n    }\n"
     "    cout << x << a[n - 1] << endl;\n    return 0;\n}\n",
     "licm", "x = y + z does not change in the loop, so it is moved in front of the loop", [5, 2, 3]),
    ("i = 0; if (i == 1) { a = x + 5; }", "Dead code elimination",
     "#include <iostream>\nusing namespace std;\nint main() {\n    int i = 0;\n    int a = 0;\n    int x = 7;\n"
     "    if (i == 1) {\n        a = x + 5;\n    }\n    cout << i << endl;\n    return 0;\n}\n",
     "unreachable", "the condition is always false, so the block is never executed and is deleted", []),
    ("B = A x 2", "Strength reduction",
     "#include <iostream>\nusing namespace std;\nint main() {\n    int A;\n    cin >> A;\n    int B = A * 2;\n"
     "    cout << B << endl;\n    return 0;\n}\n",
     "strength", "the multiplication by 2 becomes the cheaper A + A", [21]),
]