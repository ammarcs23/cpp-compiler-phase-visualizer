"""Phase 6: code generation.  Three-address code (usually the optimized one) -> assembly for the
register machine of `machine.py`.

What this module shows, step by step
------------------------------------
* instruction selection  - which machine instructions a TAC instruction becomes (immediates,
  CMP + conditional jump, SETcc for a comparison used as a value, ITOF / FTOI, LEA for addresses);
* register allocation    - the Dragon-book method for one basic block: a *register descriptor*
  (what each register holds) and an *address descriptor* (where each value can be found),
  `getReg` (use a free register, reuse one whose value is dead, or spill the value whose next use
  is farthest away) and *next-use* information from live-variable analysis;
* basic-block discipline - at the end of a block (and before a call) every value that is still
  needed is stored to memory, so a block always starts with empty registers;
* stack frames and the calling convention - arguments pushed left to right, the callee builds a
  frame (saved FP, locals, arrays, spilled temporaries), the result comes back in R0, the caller
  pops the arguments;
* peephole optimization  - small clean-ups on the finished assembly.

Every generated program can be run on the simulator, and its output must be the same as the output
of the three-address code (the tests check this for every register count).
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field
from typing import Optional

from .icg import Block, ICGResult, Instr, build_blocks
from .machine import WORD, Program, assemble, unescape
from .optimizer import def_of, liveness, uses_of

TEMP_RE = re.compile(r"^t\d+$")
NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z_0-9]*$")
INF = 10 ** 9
MIN_REGS, MAX_REGS = 3, 8

INT_OPS = {"+": "ADD", "-": "SUB", "*": "MUL", "/": "DIV", "%": "MOD"}
FLOAT_OPS = {"+": "FADD", "-": "FSUB", "*": "FMUL", "/": "FDIV"}
JCC = {"<": "JLT", ">": "JGT", "<=": "JLE", ">=": "JGE", "==": "JEQ", "!=": "JNE"}
SETCC = {"<": "SETLT", ">": "SETGT", "<=": "SETLE", ">=": "SETGE", "==": "SETEQ", "!=": "SETNE"}
MIRROR = {"<": ">", ">": "<", "<=": ">=", ">=": "<=", "==": "==", "!=": "!="}
INVERT = {"JEQ": "JNE", "JNE": "JEQ", "JLT": "JGE", "JGE": "JLT", "JGT": "JLE", "JLE": "JGT"}


class Unsupported(Exception):
    pass


# ---------------------------------------------------------------------------- result types
@dataclass
class CodegenOptions:
    registers: int = 4  # general registers R0 .. R(n-1), 3 to 8
    source: str = "optimized"  # "optimized" or "original" three-address code
    peephole: bool = True


@dataclass
class AsmLine:
    kind: str  # "label" | "ins" | "comment" | "blank" | "dir"
    text: str
    comment: str = ""
    src: int = -1  # index of the AllocStep that produced it (-1 = prologue / data)
    func: str = ""

    def render(self) -> str:
        if self.kind == "label":
            return self.text
        if self.kind == "ins":
            body = "    " + self.text
            return body.ljust(30) + "; " + self.comment if self.comment else body
        if self.kind == "comment":
            return "; " + self.text
        if self.kind == "dir":
            return self.text
        return ""


@dataclass
class AllocStep:
    """What happened for one three-address instruction (or at the start of a block)."""
    index: int
    func: str
    block: int
    tac: str
    asm: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    regs: dict[str, str] = field(default_factory=dict)  # register -> "x, t1*"   (* = memory is out of date)
    where: dict[str, str] = field(default_factory=dict)  # value -> "R1*" | "R1 + memory"
    kind: str = "ins"  # "ins" | "block"
    line: int = 0  # source line of the C++ statement
    col: int = 0
    length: int = 1


@dataclass
class FrameSlot:
    offset: int  # relative to FP
    name: str
    kind: str  # return address | saved FP | argument | local | array | spilled temporary
    size: int
    note: str = ""

    @property
    def where(self) -> str:
        return f"FP{self.offset:+d}" if self.offset else "FP"


@dataclass
class FrameInfo:
    func: str
    params: list[str]
    slots: list[FrameSlot]
    size: int  # bytes below FP (what the prologue subtracts from SP)


@dataclass
class PeepEvent:
    rule: str
    func: str
    before: list[str]
    after: list[str]
    why: str


@dataclass
class CodegenResult:
    options: CodegenOptions
    lines: list[AsmLine]
    text: str
    program: Optional[Program]
    steps: list[AllocStep]
    frames: list[FrameInfo]
    peeps: list[PeepEvent]
    stats: dict[str, int]
    notes: list[str]
    source_tac: list[Instr]
    func_lines: dict[str, tuple[int, int]] = field(default_factory=dict)  # function -> (first, last) index in lines
    data: list[tuple[str, str, str]] = field(default_factory=list)  # label, directive, meaning
    source_icg: Optional[ICGResult] = None  # the three-address code this assembly was made from

    @property
    def ok(self) -> bool:
        return self.program is not None and not self.notes


# ---------------------------------------------------------------------------- helpers
def cat_of_type(t: str) -> str:
    t = (t or "int").replace("[]", "").replace("&", "").replace("const", "").replace("*", "")
    words = t.split()
    if "double" in words or "float" in words:
        return "float"
    if "char" in words:
        return "char"
    if "string" in words:
        return "string"
    return "int"


def imm_value(x: str):
    """The number behind a constant operand (ints, floats, 'c' characters, true / false), or None."""
    if NUM_RE.match(x):
        return float(x) if "." in x else int(x)
    if x == "true":
        return 1
    if x == "false":
        return 0
    if len(x) >= 3 and x[0] == "'" and x[-1] == "'":
        s = unescape(x[1:-1])
        return ord(s[0]) if s else 0
    return None


def is_str_lit(x: str) -> bool:
    return len(x) >= 2 and x[0] == '"' and x[-1] == '"'


def imm_text(v) -> str:
    return "#" + (repr(v) if isinstance(v, float) else str(v))


def split_ins(text: str) -> tuple[str, list[str]]:
    op, _, rest = text.partition(" ")
    return op, [a.strip() for a in _split(rest)] if rest.strip() else []


def _split(rest: str) -> list[str]:
    out, cur, depth = [], "", 0
    for ch in rest:
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def var_fields(ins: Instr) -> list[str]:
    """Every operand of the instruction that names a variable, a temporary, an array or &x."""
    o = ins.op
    f = {"copy": ("a1", "res"), "bin": ("a1", "a2", "res"), "un": ("a1", "res"), "cast": ("a1", "res"),
         "load": ("a1", "a2", "res"), "store": ("a1", "a2", "res"), "if": ("a1", "a2"), "ifFalse": ("a1",),
         "param": ("a1",), "call": ("res",), "ret": ("a1",), "print": ("a1",), "read": ("res",),
         "alloc": ("res",)}.get(o, ())
    names: list[str] = []
    for fld in f:
        x = getattr(ins, fld)
        if not x:
            continue
        if x.startswith("&"):
            x = x[1:]
            if "[" in x:
                base, off = x[:-1].split("[")
                names += [base, off]
                continue
        if IDENT_RE.match(x) and x not in ("true", "false", "endl"):
            names.append(x)
    return names


# ---------------------------------------------------------------------------- one function
class _Fn:
    def __init__(self, g: "_Gen", name: str, instrs: list[Instr], header: str) -> None:
        self.g = g
        self.name = name
        self.k = g.opts.registers
        self.reg_names = [f"R{i}" for i in range(self.k)]
        self.params = [p.strip() for p in header.split(",") if p.strip()]
        self.instrs = instrs
        self.lines: list[AsmLine] = []
        self.slots: list[FrameSlot] = []
        self.offset: dict[str, int] = {}  # local scalar / temp -> FP offset
        self.arrays: dict[str, int] = {}  # local array -> FP offset of its first element
        self.used = 0
        self.tt: dict[str, str] = {}  # type category of the temporaries
        self.escaped: set[str] = set()
        self.step: Optional[AllocStep] = None
        # allocation state, reset at the start of every block
        self.regs: dict[str, list[str]] = {}
        self.loc: dict[str, set[str]] = {}
        self.live_after: list[set[str]] = []
        self.uses_pos: dict[str, list[int]] = {}
        self.cur = 0
        self.block_len = 0
        self.live_out: set[str] = set()
        self.always: set[str] = set()
        self.layout()

    # ---- frame
    def layout(self) -> None:
        n = len(self.params)
        for k, p in enumerate(self.params):
            kind = "argument"
            t = self.g.icg.types.get(f"{self.name}:{p}", "int")
            note = "address of the caller's variable (reference parameter)" if False else ""
            self.slots.append(FrameSlot(16 + WORD * (n - 1 - k), p, kind, WORD, note or f"parameter {k + 1} of {n}  ({t})"))
        order: list[str] = []
        for ins in self.instrs:
            if ins.op == "alloc" and self.name != "(globals)":
                size = int(ins.a2 or 0) if str(ins.a2).isdigit() else int(ins.a1) * 4
                size = max(WORD, (size + WORD - 1) // WORD * WORD)
                self.used += size
                self.arrays[ins.res] = -self.used
                self.slots.append(FrameSlot(-self.used, ins.res, "array", size, f"{ins.a1} × {ins.sym}"))
            for nm in var_fields(ins):
                if not (ins.op == "alloc") and not TEMP_RE.match(nm) and nm not in order:
                    order.append(nm)
            if ins.op in ("param",) and ins.a1.startswith("&"):
                inner = ins.a1[1:].split("[")[0]
                self.escaped.add(inner)
        for nm in order:
            if nm in self.params or nm in self.arrays or self.is_global(nm):
                continue
            self.new_slot(nm, "local", f"{self.g.icg.types.get(f'{self.name}:{nm}', 'int')}")
        self.always = {nm for nm in self.g.global_scalars} | self.escaped

    def new_slot(self, name: str, kind: str, note: str = "") -> int:
        self.used += WORD
        self.offset[name] = -self.used
        self.slots.append(FrameSlot(-self.used, name, kind, WORD, note))
        return -self.used

    def is_global(self, nm: str) -> bool:
        return nm in self.g.global_scalars or nm in self.g.global_arrays

    def home(self, nm: str) -> str:
        """The memory operand where the value of nm lives."""
        if nm in self.params:
            k = self.params.index(nm)
            return f"[FP+{16 + WORD * (len(self.params) - 1 - k)}]"
        if self.is_global(nm) and nm not in self.offset:
            return f"[_{nm}]"
        if nm not in self.offset:
            kind = "spilled temporary" if TEMP_RE.match(nm) else "local"
            self.new_slot(nm, kind, "kept here when its register was needed" if kind != "local" else "")
        return f"[FP{self.offset[nm]:+d}]"

    # ---- types
    def cat(self, x: str) -> str:
        v = imm_value(x)
        if v is not None:
            return "float" if isinstance(v, float) else ("char" if x.startswith("'") else "int")
        if is_str_lit(x):
            return "string"
        if TEMP_RE.match(x):
            return self.tt.get(x, "int")
        t = self.g.icg.types.get(f"{self.name}:{x}") or self.g.icg.types.get(f":{x}") or "int"
        return cat_of_type(t)

    def is_array_name(self, nm: str) -> bool:
        return nm in self.arrays or nm in self.g.global_arrays

    def is_pointer(self, nm: str) -> bool:
        """A parameter that holds an address: an array parameter or a reference parameter."""
        return nm in self.params

    # ---- emitting
    def emit(self, text: str, comment: str = "") -> None:
        self.lines.append(AsmLine("ins", text, comment, self.step.index if self.step else -1, self.name))
        if self.step is not None:
            self.step.asm.append(text)
        op = text.split(" ")[0]
        if op == "LD":
            self.g.stats["loads"] += 1
        elif op == "ST":
            self.g.stats["stores"] += 1

    def note(self, msg: str) -> None:
        if self.step is not None:
            self.step.notes.append(msg)

    # ---- liveness helpers
    def dead(self, nm: str) -> bool:
        return nm not in self.live_after[self.cur] and nm not in self.always

    def next_use(self, nm: str) -> int:
        pos = self.uses_pos.get(nm, [])
        k = bisect.bisect_right(pos, self.cur)
        if k < len(pos):
            return pos[k]
        return self.block_len + 1 if (nm in self.live_out or nm in self.always) else INF

    def where_of(self, nm: str) -> set[str]:
        return self.loc.get(nm, {"mem"})

    def reg_holding(self, nm: str) -> Optional[str]:
        for r, names in self.regs.items():
            if nm in names:
                return r
        return None

    def needs_store(self, nm: str) -> bool:
        return "mem" not in self.where_of(nm) and not self.dead(nm)

    # ---- registers
    def store_name(self, nm: str, r: str, why: str) -> None:
        self.emit(f"ST {self.home(nm)}, {r}", why)
        self.loc.setdefault(nm, set()).add("mem")

    def drop_dead(self, r: str) -> None:
        names = self.regs[r]
        if names and all(self.dead(n) for n in names):
            self.note(f"{r} held {', '.join(names)}, not needed any more: reused without a store")
            for n in names:
                self.loc.pop(n, None)
            self.regs[r] = []

    def free_reg(self, pinned: set[str]) -> str:
        """getReg: a free register; else one whose values are dead; else spill the best victim."""
        for r in self.reg_names:
            if r not in pinned and self.regs[r]:
                self.drop_dead(r)
        for r in self.reg_names:
            if r not in pinned and not self.regs[r]:
                return r
        cands = [r for r in self.reg_names if r not in pinned]
        if not cands:
            raise Unsupported("too few registers for this instruction")

        def score(r: str):
            stores = sum(1 for n in self.regs[r] if self.needs_store(n))
            far = min(self.next_use(n) for n in self.regs[r])
            return (stores, -far, r)

        victim = min(cands, key=score)
        names = list(self.regs[victim])
        far = min(self.next_use(n) for n in names)
        stored = [n for n in names if self.needs_store(n)]
        self.note(f"all registers are busy: spill {victim} ({', '.join(names)}"
                  f"{'; next use at #' + str(far) if far < INF else ''})")
        for n in stored:
            self.store_name(n, victim, f"spill {n}")
            self.g.stats["spills"] += 1
        for n in names:
            self.loc[n] = {"mem"} if "mem" in self.loc.get(n, set()) else self.loc.get(n, set()) - {victim}
            if not self.loc[n]:
                self.loc.pop(n)
        self.regs[victim] = []
        return victim

    def bind(self, nm: str, r: str) -> None:
        """nm now lives in r only (r was just computed): the memory copy is out of date."""
        for rr, names in self.regs.items():
            if nm in names and rr != r:
                names.remove(nm)
        if nm not in self.regs[r]:
            self.regs[r].append(nm)
        self.loc[nm] = {r}

    def into_reg(self, x: str, pinned: set[str]) -> str:
        """The register that holds operand x (loading it if necessary)."""
        v = imm_value(x)
        if v is not None:
            r = self.free_reg(pinned)
            self.emit(f"MOV {r}, {imm_text(v)}")
            pinned.add(r)
            return r
        if is_str_lit(x):
            r = self.free_reg(pinned)
            self.emit(f"LEA {r}, {self.g.string_label(x)}")
            pinned.add(r)
            return r
        if x.startswith("&"):
            return self.address_of(x[1:], pinned)
        if self.is_array_name(x):
            return self.address_of(x, pinned, whole=True)
        have = self.reg_holding(x)
        if have is not None:
            self.note(f"{x} is already in {have}: no load needed")
            pinned.add(have)
            return have
        r = self.free_reg(pinned)
        self.emit(f"LD {r}, {self.home(x)}")
        self.loc[x] = {"mem", r}
        self.regs[r] = [x]
        self.note(f"{x} was only in memory: LD {r}")
        pinned.add(r)
        return r

    def src(self, x: str, pinned: set[str]) -> str:
        """A register or #immediate for operand x."""
        v = imm_value(x)
        if v is not None:
            return imm_text(v)
        return self.into_reg(x, pinned)

    def present_pin(self, xs: list[str], pinned: set[str]) -> None:
        """Pin the registers that already hold operands, so loading another operand cannot evict them."""
        for x in xs:
            if x and imm_value(x) is None and not is_str_lit(x) and not x.startswith("&"):
                r = self.reg_holding(x)
                if r is not None:
                    pinned.add(r)

    def dest_reg(self, dest: str, operand_regs: set[str], pinned: set[str]) -> str:
        """getReg for the result: reuse the register of an operand that dies here, else a free one."""
        for r in sorted(operand_regs):
            if all(n == dest or self.dead(n) for n in self.regs[r]):
                if self.regs[r]:
                    self.note(f"{r} is reused for {dest}: {', '.join(n for n in self.regs[r] if n != dest) or dest}"
                              f" is not needed after this instruction")
                for n in list(self.regs[r]):
                    if n != dest:
                        self.loc.pop(n, None)
                self.regs[r] = []
                return r
        r = self.free_reg(pinned | operand_regs)
        self.note(f"{r} chosen for {dest}")
        return r

    # ---- addresses
    def mem_text(self, base: str, idx: str, pinned: set[str]) -> tuple[str, bool]:
        """Memory operand for  base[idx]  (idx is a byte offset).  The bool says: through a pointer."""
        v = imm_value(idx)
        if base in self.arrays:
            off = self.arrays[base]
            if v is not None:
                d = off + int(v)
                return f"[FP{d:+d}]", False
            r = self.into_reg(idx, pinned)
            return f"[FP{off:+d}+{r}]", False
        if base in self.g.global_arrays:
            if v is not None:
                return (f"[_{base}+{int(v)}]" if v else f"[_{base}]"), False
            r = self.into_reg(idx, pinned)
            return f"[_{base}+{r}]", False
        pr = self.into_reg(base, pinned)  # a pointer parameter: its value is an address
        if v is not None:
            return (f"[{pr}+{int(v)}]" if v else f"[{pr}]"), True
        r = self.into_reg(idx, pinned)
        return f"[{pr}+{r}]", True

    def address_of(self, x: str, pinned: set[str], whole: bool = False) -> str:
        """LEA into a new register:  &x, &a[i]  or an array name."""
        if "[" in x and not whole:
            base, off = x[:-1].split("[")
            self.present_pin([off], pinned)
            mem, _ = self.mem_text(base, off, pinned)
            r = self.free_reg(pinned)
            self.emit(f"LEA {r}, {mem}")
        elif whole:
            r = self.free_reg(pinned)
            if x in self.arrays:
                self.emit(f"LEA {r}, [FP{self.arrays[x]:+d}]")
            elif x in self.g.global_arrays:
                self.emit(f"LEA {r}, _{x}")
            else:
                raise Unsupported(f"{x} is not an array")
        else:
            held = self.reg_holding(x)
            if held is not None and "mem" not in self.where_of(x):
                self.store_name(x, held, f"{x} must be in memory: its address is passed")
            r = self.free_reg(pinned)
            if self.is_global(x):
                self.emit(f"LEA {r}, _{x}")
            else:
                self.emit(f"LEA {r}, {self.home(x)}")
        pinned.add(r)
        return r

    def sync_globals(self) -> None:
        """A pointer may point at a global: make memory current before and forget the registers after."""
        for r, names in self.regs.items():
            for n in names:
                if self.g.is_global_scalar(n) and "mem" not in self.where_of(n):
                    self.store_name(n, r, f"{n} is a global: memory must be current before the pointer access")

    def forget_globals(self) -> None:
        for r, names in self.regs.items():
            for n in list(names):
                if self.g.is_global_scalar(n):
                    names.remove(n)
                    self.loc.pop(n, None)

    # ---- flushing
    def flush(self, live: set[str], why: str, only_globals: bool = False) -> None:
        """Store every value that is still needed and whose memory copy is out of date."""
        for r in self.reg_names:
            for n in list(self.regs[r]):
                if "mem" in self.where_of(n):
                    continue
                needed = (n in live or n in self.always) if not only_globals else self.g.is_global_scalar(n)
                if needed:
                    self.store_name(n, r, why)

    def clear_regs(self) -> None:
        self.regs = {r: [] for r in self.reg_names}
        self.loc = {}

    # ---- the per-instruction generators
    def gen(self, ins: Instr, last: bool) -> None:
        h = getattr(self, "g_" + ins.op, None)
        if h is None:
            raise Unsupported(f"instruction '{ins.op}' is not translated")
        h(ins)

    def g_alloc(self, ins: Instr) -> None:
        if ins.res in self.arrays:
            self.note(f"the array {ins.res} lives in the frame at FP{self.arrays[ins.res]:+d} (no code needed)")
        else:
            self.note(f"the array {ins.res} lives in the data section (no code needed)")

    def g_copy(self, ins: Instr) -> None:
        pinned: set[str] = set()
        x = ins.a1
        v = imm_value(x)
        if v is not None or is_str_lit(x) or x.startswith("&") or self.is_array_name(x):
            r = self.into_reg(x, pinned)
            pinned.discard(r)
            # the register holds an unnamed value; give it to the destination
            self.regs[r] = []
            self.bind(ins.res, r)
            self.note(f"{ins.res} now lives in {r}")
        else:
            self.present_pin([x], pinned)
            r = self.into_reg(x, pinned)
            if ins.res != x:
                self.bind_extra(ins.res, r)
                self.note(f"{ins.res} shares {r} with {x}: a copy needs no instruction")
        if TEMP_RE.match(ins.res):
            self.tt[ins.res] = self.cat(x)

    def bind_extra(self, nm: str, r: str) -> None:
        for rr, names in self.regs.items():
            if nm in names and rr != r:
                names.remove(nm)
        if nm not in self.regs[r]:
            self.regs[r].append(nm)
        self.loc[nm] = {r}

    def g_bin(self, ins: Instr) -> None:
        a, b, op = ins.a1, ins.a2, ins.sym
        pinned: set[str] = set()
        self.present_pin([a, b], pinned)
        flt = "float" in (self.cat(a), self.cat(b))
        if op in JCC:  # a comparison used as a value
            self.compare(a, b, op, pinned, flt)
            used = set(pinned)
            r = self.dest_reg(ins.res, used, pinned)
            self.emit(f"{SETCC[self.cmp_op]} {r}")
            self.bind(ins.res, r)
            if TEMP_RE.match(ins.res):
                self.tt[ins.res] = "int"
            return
        if op == "%" and flt:
            raise Unsupported("% on floating-point values")
        if op not in INT_OPS:
            raise Unsupported(f"operator {op}")
        mnem = (FLOAT_OPS if flt else INT_OPS)[op]
        if imm_value(a) is not None and imm_value(b) is None and op in ("+", "*"):
            a, b = b, a  # constants go on the right
        ra = self.into_reg(a, pinned)
        sb = self.src(b, pinned)
        used = {ra} | ({sb} if not sb.startswith("#") else set())
        r = self.dest_reg(ins.res, used, pinned)
        self.emit(f"{mnem} {r}, {ra}, {sb}")
        self.bind(ins.res, r)
        if TEMP_RE.match(ins.res):
            self.tt[ins.res] = "float" if flt else "int"

    def compare(self, a: str, b: str, op: str, pinned: set[str], flt: bool) -> None:
        """Emit CMP / FCMP for  a op b  (constants are put on the right).  self.cmp_op = the relation used."""
        if imm_value(a) is not None and imm_value(b) is None:
            a, b, op = b, a, MIRROR[op]
        ra = self.into_reg(a, pinned)
        sb = self.src(b, pinned)
        self.emit(f"{'FCMP' if flt else 'CMP'} {ra}, {sb}")
        self.cmp_op = op

    def g_un(self, ins: Instr) -> None:
        pinned: set[str] = set()
        self.present_pin([ins.a1], pinned)
        flt = self.cat(ins.a1) == "float"
        s = self.src(ins.a1, pinned)
        used = {s} if not s.startswith("#") else set()
        r = self.dest_reg(ins.res, used, pinned)
        if ins.sym == "-":
            self.emit(f"{'FNEG' if flt else 'NEG'} {r}, {s}")
        else:
            self.emit(f"NOT {r}, {s}")
        self.bind(ins.res, r)
        if TEMP_RE.match(ins.res):
            self.tt[ins.res] = "float" if (flt and ins.sym == "-") else "int"

    def g_cast(self, ins: Instr) -> None:
        pinned: set[str] = set()
        self.present_pin([ins.a1], pinned)
        to = cat_of_type(ins.sym)
        frm = self.cat(ins.a1)
        s = self.src(ins.a1, pinned)
        used = {s} if not s.startswith("#") else set()
        if ins.sym == "bool":
            r = self.into_reg(ins.a1, pinned) if s.startswith("#") else s
            self.emit(f"{'FCMP' if frm == 'float' else 'CMP'} {r}, #0")
            d = self.dest_reg(ins.res, {r}, pinned)
            self.emit(f"SETNE {d}")
            self.bind(ins.res, d)
            self.tt[ins.res] = "int"
            return
        if to == "float" and frm != "float":
            r = self.dest_reg(ins.res, used, pinned)
            self.emit(f"ITOF {r}, {s}")
            self.bind(ins.res, r)
        elif to != "float" and frm == "float":
            r = self.dest_reg(ins.res, used, pinned)
            self.emit(f"FTOI {r}, {s}")
            self.bind(ins.res, r)
        else:  # same representation: share the register
            r = s if not s.startswith("#") else self.into_reg(ins.a1, pinned)
            if ins.res != ins.a1:
                self.bind_extra(ins.res, r)
                self.note(f"same representation: {ins.res} shares {r}")
        if TEMP_RE.match(ins.res):
            self.tt[ins.res] = "float" if to == "float" else ("char" if to == "char" else "int")

    def g_load(self, ins: Instr) -> None:
        pinned: set[str] = set()
        self.present_pin([ins.a1, ins.a2], pinned)
        if self.is_pointer(ins.a1):
            self.sync_globals()
        mem, ptr = self.mem_text(ins.a1, ins.a2, pinned)
        used = set(pinned)
        r = self.dest_reg(ins.res, used, pinned)
        self.emit(f"LD {r}, {mem}")
        self.bind(ins.res, r)
        if TEMP_RE.match(ins.res):
            self.tt[ins.res] = self.cat(ins.a1)

    def g_store(self, ins: Instr) -> None:
        pinned: set[str] = set()
        self.present_pin([ins.a1, ins.a2, ins.res], pinned)
        ptr = self.is_pointer(ins.a1)
        if ptr:
            self.sync_globals()
        s = self.src(ins.res, pinned)
        mem, _ = self.mem_text(ins.a1, ins.a2, pinned)
        self.emit(f"ST {mem}, {s}")
        if ptr:
            self.forget_globals()

    def g_if(self, ins: Instr) -> None:
        pinned: set[str] = set()
        if ins.sym:
            self.present_pin([ins.a1, ins.a2], pinned)
            flt = "float" in (self.cat(ins.a1), self.cat(ins.a2))
            self.compare(ins.a1, ins.a2, ins.sym, pinned, flt)
            jmp = JCC[self.cmp_op]
        else:
            self.present_pin([ins.a1], pinned)
            r = self.into_reg(ins.a1, pinned)
            self.emit(f"{'FCMP' if self.cat(ins.a1) == 'float' else 'CMP'} {r}, #0")
            jmp = "JNE"
        self.flush(self.live_after[self.cur], "end of the block: values still needed go to memory")
        self.emit(f"{jmp} {ins.res}")

    def g_ifFalse(self, ins: Instr) -> None:
        pinned: set[str] = set()
        self.present_pin([ins.a1], pinned)
        r = self.into_reg(ins.a1, pinned)
        self.emit(f"{'FCMP' if self.cat(ins.a1) == 'float' else 'CMP'} {r}, #0")
        self.flush(self.live_after[self.cur], "end of the block: values still needed go to memory")
        self.emit(f"JEQ {ins.res}")

    def g_goto(self, ins: Instr) -> None:
        self.flush(self.live_after[self.cur], "end of the block: values still needed go to memory")
        self.emit(f"JMP {ins.res}")

    def g_param(self, ins: Instr) -> None:
        pinned: set[str] = set()
        self.present_pin([ins.a1], pinned)
        s = self.src(ins.a1, pinned)
        self.emit(f"PUSH {s}")

    def g_call(self, ins: Instr) -> None:
        n = int(ins.a2 or 0)
        live = set(self.live_after[self.cur]) - {ins.res}
        self.flush(live, "before a call every value that is still needed must be in memory")
        self.emit(f"CALL {ins.a1}")
        if n:
            self.emit(f"ADD SP, SP, #{WORD * n}", "the caller removes the arguments")
        self.clear_regs()
        if ins.res:
            self.regs["R0"] = [ins.res]
            self.loc[ins.res] = {"R0"}
            self.note(f"the result of {ins.a1} comes back in R0: {ins.res} lives there")
            self.tt[ins.res] = cat_of_type(self.g.icg.types.get(f"ret:{ins.a1}", "int"))
        else:
            self.note("registers are empty after a call (the callee may have used them)")

    def g_ret(self, ins: Instr) -> None:
        pinned: set[str] = set()
        self.present_pin([ins.a1], pinned)
        self.flush(set(), "globals must be in memory when the function returns", only_globals=True)
        if ins.a1:
            v = imm_value(ins.a1)
            if v is not None:
                self.emit(f"MOV R0, {imm_text(v)}", "return value goes in R0")
            else:
                r = self.reg_holding(ins.a1)
                if r is None:
                    self.emit(f"LD R0, {self.home(ins.a1)}", "return value goes in R0")
                elif r != "R0":
                    self.emit(f"MOV R0, {r}", "return value goes in R0")
        self.epilogue()

    def epilogue(self) -> None:
        self.emit("MOV SP, FP", "drop the frame")
        self.emit("POP FP", "restore the caller's FP")
        self.emit("RET")

    def g_print(self, ins: Instr) -> None:
        x = ins.a1
        if x == "endl":
            self.emit("OUTNL")
            return
        if is_str_lit(x):
            self.emit(f"OUTS {self.g.string_label(x)}")
            return
        c = self.cat(x)
        mnem = {"float": "OUTF", "char": "OUTC", "string": "OUTS"}.get(c, "OUT")
        pinned: set[str] = set()
        self.present_pin([x], pinned)
        s = self.src(x, pinned)
        self.emit(f"{mnem} {s}")

    def g_read(self, ins: Instr) -> None:
        c = self.cat(ins.res)
        r = self.dest_reg(ins.res, set(), set())
        self.emit(f"{ {'float': 'INF', 'char': 'INC', 'string': 'INS'}.get(c, 'IN') } {r}")
        self.bind(ins.res, r)

    # ---- the whole function
    def generate(self, blocks: list[Block], live_out: dict[int, set[str]]) -> None:
        g = self.g
        for blk in blocks:
            self.clear_regs()
            self.cur = 0
            n = len(blk.instrs)
            self.block_len = n
            self.live_out = set(live_out.get(blk.id, set()))
            live = set(self.live_out)
            after: list[set[str]] = [set()] * n
            self.uses_pos = {}
            for i in range(n - 1, -1, -1):
                ins = blk.instrs[i]
                after[i] = set(live)
                d = def_of(ins)
                if d:
                    live.discard(d)
                live |= set(uses_of(ins))
            for i, ins in enumerate(blk.instrs):
                for nm in set(uses_of(ins)) | ({ins.a1} if ins.op in ("load", "store") and ins.a1 in self.params else set()):
                    self.uses_pos.setdefault(nm, []).append(i)
            self.live_after = after
            for lab in blk.labels:
                self.lines.append(AsmLine("label", lab + ":", func=self.name))
            self.step = g.new_step(self.name, blk.id, f"── block B{blk.id} " + (f"({', '.join(blk.labels)}) " if blk.labels else "") + "──", "block")
            self.step.notes.append("registers start empty; every value still needed was stored at the end of the previous block")
            self.snapshot()
            for i, ins in enumerate(blk.instrs):
                self.cur = i
                self.step = g.new_step(self.name, blk.id, ins.text(), "ins", ins.line, ins.col, ins.length)
                self.cmp_op = ""
                try:
                    self.gen(ins, i == n - 1)
                    if i == n - 1 and ins.op not in ("if", "ifFalse", "goto", "ret"):
                        before = len(self.step.asm)
                        self.flush(self.live_after[i], "end of the block: values still needed go to memory")
                        if len(self.step.asm) != before:
                            self.note("end of the block: dirty values were stored")
                except Unsupported as e:
                    g.notes.append(f"{self.name}: {ins.text()} - {e}")
                    self.lines.append(AsmLine("comment", f"not translated: {ins.text()} ({e})", func=self.name))
                    self.note(f"not translated: {e}")
                self.snapshot()
                if ins.op == "ret":
                    pass

    def snapshot(self) -> None:
        st = self.step
        if st is None:
            return
        for r in self.reg_names:
            names = self.regs.get(r, [])
            st.regs[r] = ", ".join(n + ("*" if "mem" not in self.where_of(n) else "") for n in names)
        for r, names in self.regs.items():
            for n in names:
                st.where[n] = r + ("*" if "mem" not in self.where_of(n) else " + memory")

    def finish(self) -> list[AsmLine]:
        """Prologue + body (+ a final epilogue when the function can fall off its end)."""
        body = self.lines
        last = next((ln for ln in reversed(body) if ln.kind == "ins"), None)
        if last is None or last.text.split(" ")[0] not in ("RET", "JMP"):
            self.step = self.g.new_step(self.name, 0, f"end {self.name}", "block")
            self.step.notes.append("the function can end without 'return': flush globals and leave")
            if self.name == "main":
                self.emit("MOV R0, #0", "main returns 0 by default")
            self.flush(set(), "globals must be in memory when the function returns", only_globals=True)
            self.epilogue()
            body = self.lines
        head = [AsmLine("comment", f"function {self.label()}({', '.join(self.params)})", func=self.name),
                AsmLine("label", self.label() + ":", func=self.name)]
        pro = [AsmLine("ins", "PUSH FP", "save the caller's FP", -1, self.name),
               AsmLine("ins", "MOV FP, SP", "FP points at the saved FP", -1, self.name)]
        if self.used:
            pro.append(AsmLine("ins", f"SUB SP, SP, #{self.used}", "room for locals, arrays and spills", -1, self.name))
        return head + pro + body

    def label(self) -> str:
        return "__globals" if self.name == "(globals)" else self.name

    def frame_info(self) -> FrameInfo:
        slots = [FrameSlot(8, "return address", "return address", WORD, "pushed by CALL"),
                 FrameSlot(0, "saved FP", "saved FP", WORD, "pushed by the prologue")]
        slots += self.slots
        slots.sort(key=lambda s: -s.offset)
        return FrameInfo(self.name if self.name != "(globals)" else "__globals", list(self.params), slots, self.used)


# ---------------------------------------------------------------------------- whole program
class _Gen:
    def __init__(self, icg: ICGResult, opts: CodegenOptions) -> None:
        self.icg = icg
        self.opts = opts
        self.stats = {"loads": 0, "stores": 0, "spills": 0}
        self.notes: list[str] = []
        self.steps: list[AllocStep] = []
        self.strings: dict[str, str] = {}
        self.global_scalars: dict[str, str] = {}  # name -> type
        self.global_arrays: dict[str, tuple[int, str, int]] = {}  # name -> (count, type, bytes)
        for ins in icg.instrs:
            if ins.func == "(globals)" and ins.op == "alloc":
                self.global_arrays[ins.res] = (int(ins.a1 or 0), ins.sym, int(ins.a2 or 0))
        for key, t in icg.types.items():
            if key.startswith(":"):
                nm = key[1:]
                if nm not in self.global_arrays and not t.endswith("[]"):
                    self.global_scalars[nm] = t
                elif nm not in self.global_arrays and t.endswith("[]"):
                    self.global_arrays[nm] = (0, t[:-2], 0)

    def is_global_scalar(self, nm: str) -> bool:
        return nm in self.global_scalars

    def string_label(self, lit: str) -> str:
        if lit not in self.strings:
            self.strings[lit] = f".S{len(self.strings) + 1}"
        return self.strings[lit]

    def new_step(self, func: str, block: int, tac: str, kind: str, line: int = 0, col: int = 0, length: int = 1) -> AllocStep:
        st = AllocStep(len(self.steps), func, block, tac, kind=kind, line=line, col=col, length=length)
        self.steps.append(st)
        return st


def generate_code(icg: ICGResult, options: Optional[CodegenOptions] = None) -> CodegenResult:
    opts = options or CodegenOptions()
    opts = CodegenOptions(max(MIN_REGS, min(MAX_REGS, int(opts.registers))), opts.source, opts.peephole)
    g = _Gen(icg, opts)
    blocks = icg.blocks or build_blocks(icg.instrs)
    _use, _defs, _in, live_out, _ = liveness(blocks)
    per_instrs: dict[str, list[Instr]] = {}
    for ins in icg.instrs:
        per_instrs.setdefault(ins.func, []).append(ins)
    fn_lines: dict[str, list[AsmLine]] = {}
    frames: list[FrameInfo] = []
    order = [f for f in icg.functions if f != "(globals)"]
    has_globals = "(globals)" in per_instrs and any(i.is_real and i.op != "alloc" for i in per_instrs["(globals)"])
    funcs = (["(globals)"] if has_globals else []) + order
    max_reg = 0
    for fname in funcs:
        code = per_instrs.get(fname, [])
        header = next((i.a1 for i in code if i.op == "func"), "")
        fn = _Fn(g, fname, code, header if fname != "(globals)" else "")
        fn.generate([b for b in blocks if b.func == fname], live_out)
        fn_lines[fname] = fn.finish()
        frames.append(fn.frame_info())
    # ---- peephole
    peeps: list[PeepEvent] = []
    before_count = sum(1 for f in funcs for ln in fn_lines[f] if ln.kind == "ins")
    if opts.peephole:
        for f in funcs:
            fn_lines[f] = peephole(fn_lines[f], f if f != "(globals)" else "__globals", peeps)
    # ---- data section, start code
    data_lines, data_info = _data_section(g, icg)
    start = [AsmLine("comment", "program entry: initialise the globals, run main, stop"),
             AsmLine("label", "_start:")]
    if has_globals:
        start.append(AsmLine("ins", "CALL __globals", "initialise the global variables"))
    start += [AsmLine("ins", "CALL main", "run the program"), AsmLine("ins", "HALT")]
    lines: list[AsmLine] = [AsmLine("comment", "Generated by the Compiler Visualizer: register machine code"),
                            AsmLine("blank", "")]
    lines += data_lines
    lines += [AsmLine("dir", ".text"), AsmLine("blank", "")]
    lines += start
    func_lines: dict[str, tuple[int, int]] = {}
    for f in funcs:
        lines.append(AsmLine("blank", ""))
        first = len(lines)
        lines += fn_lines[f]
        func_lines[f if f != "(globals)" else "__globals"] = (first, len(lines) - 1)
    text = "\n".join(ln.render() for ln in lines) + "\n"
    program: Optional[Program] = None
    try:
        program = assemble(text)
        max_reg = program.num_regs
    except Exception as e:  # a bug in the generator would show up here
        g.notes.append(f"the assembler rejected the generated code: {e}")
    ins_count = sum(1 for ln in lines if ln.kind == "ins")
    tac_real = [i for i in icg.instrs if i.is_real]
    stats = {"tac": len(tac_real), "asm": ins_count, "asm_before_peephole": before_count + 3 + (1 if has_globals else 0),
             "loads": sum(1 for ln in lines if ln.kind == "ins" and ln.text.startswith("LD ")),
             "stores": sum(1 for ln in lines if ln.kind == "ins" and ln.text.startswith("ST ")),
             "spills": g.stats["spills"], "functions": len(funcs),
             "registers": opts.registers, "peephole": len(peeps),
             "frame_bytes": sum(f.size for f in frames), "strings": len(g.strings)}
    return CodegenResult(opts, lines, text, program, g.steps, frames, peeps, stats, g.notes, tac_real,
                         func_lines, data_info, icg)


def _data_section(g: _Gen, icg: ICGResult) -> tuple[list[AsmLine], list[tuple[str, str, str]]]:
    lines = [AsmLine("dir", ".data")]
    info: list[tuple[str, str, str]] = []
    for nm, t in g.global_scalars.items():
        directive = ".float 0.0" if cat_of_type(t) == "float" else ".word 0"
        lines.append(AsmLine("label", f"_{nm}: {directive}", ""))
        info.append((f"_{nm}", directive, f"global variable {nm} ({t}); set by __globals"))
    for nm, (count, t, size) in g.global_arrays.items():
        size = max(WORD, (size + WORD - 1) // WORD * WORD) if size else WORD
        lines.append(AsmLine("label", f"_{nm}: .space {size}"))
        info.append((f"_{nm}", f".space {size}", f"global array {nm}: {count} × {t}"))
    for lit, lab in g.strings.items():
        lines.append(AsmLine("label", f'{lab}: .asciz "{lit[1:-1]}"'))
        info.append((lab, ".asciz", f"text constant {lit}"))
    return lines, info


# ---------------------------------------------------------------------------- peephole
def peephole(lines: list[AsmLine], func: str, events: list[PeepEvent]) -> list[AsmLine]:
    """Small local clean-ups on the finished assembly.  Labels stop every pattern (a jump may arrive there)."""
    cur = list(lines)

    def ev(rule: str, before: list[AsmLine], after: list[AsmLine], why: str) -> None:
        events.append(PeepEvent(rule, func, [b.text for b in before], [a.text for a in after], why))

    changed = True
    guard = 0
    while changed and guard < 50:
        changed = False
        guard += 1
        out: list[AsmLine] = []
        i = 0
        # label -> the instruction that follows it (for jump threading)
        follow: dict[str, str] = {}
        for k, ln in enumerate(cur):
            if ln.kind == "label":
                j = k + 1
                while j < len(cur) and cur[j].kind == "label":
                    j += 1
                if j < len(cur) and cur[j].kind == "ins":
                    follow[ln.text[:-1]] = cur[j].text
        while i < len(cur):
            a = cur[i]
            b = cur[i + 1] if i + 1 < len(cur) else None
            c = cur[i + 2] if i + 2 < len(cur) else None
            if a.kind != "ins":
                out.append(a)
                i += 1
                continue
            op, args = split_ins(a.text)
            # 1. MOV Ra, Ra
            if op == "MOV" and len(args) == 2 and args[0] == args[1]:
                ev("redundant move", [a], [], "copying a register onto itself does nothing")
                i += 1
                changed = True
                continue
            # 2. identities
            if op in ("ADD", "SUB") and len(args) == 3 and args[2] in ("#0", "#0.0") or \
                    op in ("MUL", "DIV", "FMUL", "FDIV") and len(args) == 3 and args[2] in ("#1", "#1.0"):
                new = AsmLine("ins", f"MOV {args[0]}, {args[1]}", a.comment, a.src, a.func)
                ev("algebraic identity", [a], [new], f"{op} with {args[2]} leaves the value unchanged")
                cur[i] = new
                changed = True
                continue
            if op == "MUL" and len(args) == 3 and args[2] == "#0":
                new = AsmLine("ins", f"MOV {args[0]}, #0", a.comment, a.src, a.func)
                ev("algebraic identity", [a], [new], "x * 0 is 0")
                cur[i] = new
                changed = True
                continue
            if b is not None and b.kind == "ins":
                op2, args2 = split_ins(b.text)
                # 3. ST [m], Ra ; LD Rb, [m]
                if op == "ST" and op2 == "LD" and len(args) == 2 and len(args2) == 2 and args[0] == args2[1] \
                        and args[1].startswith("R") and args[0].startswith("[") and "R" not in args[0].replace("FP", ""):
                    if args2[0] == args[1]:
                        ev("store then load", [a, b], [a], f"{args[1]} already holds the value just stored")
                        out.append(a)
                        i += 2
                    else:
                        new = AsmLine("ins", f"MOV {args2[0]}, {args[1]}", b.comment, b.src, b.func)
                        ev("store then load", [a, b], [a, new], "take the value from the register instead of memory")
                        out += [a, new]
                        i += 2
                    changed = True
                    continue
                # 4. MOV Ra, Rb ; MOV Rb, Ra
                if op == "MOV" and op2 == "MOV" and len(args) == 2 and len(args2) == 2 \
                        and args[0] == args2[1] and args[1] == args2[0]:
                    ev("redundant move", [a, b], [a], "the second move undoes nothing: both registers are equal")
                    out.append(a)
                    i += 2
                    changed = True
                    continue
                # 5. Jcc L1 ; JMP L2 ; L1:
                if op in INVERT and op2 == "JMP" and c is not None and c.kind == "label" and c.text[:-1] == args[0]:
                    new = AsmLine("ins", f"{INVERT[op]} {args2[0]}", a.comment, a.src, a.func)
                    ev("branch over a jump", [a, b], [new], "invert the condition and jump straight to the target")
                    out.append(new)
                    i += 2
                    changed = True
                    continue
            # 6. jump to the next instruction
            if op == "JMP":
                j = i + 1
                names = []
                while j < len(cur) and cur[j].kind == "label":
                    names.append(cur[j].text[:-1])
                    j += 1
                if args[0] in names:
                    ev("jump to the next line", [a], [], f"{args[0]} is the very next label")
                    i += 1
                    changed = True
                    continue
            # 7. jump threading:  J L1  where  L1: JMP L2
            if (op == "JMP" or op in INVERT) and args and args[0] in follow:
                t = follow[args[0]]
                if t.startswith("JMP ") and t.split(" ", 1)[1] != args[0]:
                    new = AsmLine("ins", f"{op} {t.split(' ', 1)[1]}", a.comment, a.src, a.func)
                    ev("jump to a jump", [a], [new], f"{args[0]} only jumps on to {t.split(' ', 1)[1]}")
                    cur[i] = new
                    changed = True
                    continue
            out.append(a)
            # 8. unreachable code after JMP / RET
            if op in ("JMP", "RET", "HALT"):
                j = i + 1
                dead: list[AsmLine] = []
                while j < len(cur) and cur[j].kind == "ins":
                    dead.append(cur[j])
                    j += 1
                if dead:
                    ev("unreachable code", dead, [], f"nothing can reach these instructions after {op}")
                    i = j
                    changed = True
                    continue
            i += 1
        cur = out
    return cur


PEEPHOLE_RULES: list[tuple[str, str, str]] = [
    ("redundant move", "MOV R1, R1", "(removed)"),
    ("algebraic identity", "ADD R2, R3, #0   /   MUL R4, R4, #1", "MOV R2, R3   /   (removed)"),
    ("store then load", "ST [FP-8], R1 ; LD R2, [FP-8]", "ST [FP-8], R1 ; MOV R2, R1"),
    ("jump to the next line", "JMP L1 ; L1:", "L1:"),
    ("branch over a jump", "JLT L1 ; JMP L2 ; L1:", "JGE L2 ; L1:"),
    ("jump to a jump", "JMP L1  where  L1: JMP L2", "JMP L2"),
    ("unreachable code", "JMP L9 ; MOV R1, #0 ; L5:", "JMP L9 ; L5:"),
]


# ---------------------------------------------------------------------------- comparing register counts
def compare_registers(icg: ICGResult, counts: tuple[int, ...] = (3, 4, 5, 6, 8), peephole_on: bool = True) -> list[dict[str, int]]:
    rows = []
    for k in counts:
        r = generate_code(icg, CodegenOptions(k, "optimized", peephole_on))
        rows.append({"registers": k, "asm": r.stats["asm"], "loads": r.stats["loads"], "stores": r.stats["stores"],
                     "spills": r.stats["spills"], "frame_bytes": r.stats["frame_bytes"]})
    return rows


# ---------------------------------------------------------------------------- explanations for the GUI
CONCEPTS: list[tuple[str, str]] = [
    ("What code generation is",
     "Code generation is the final phase of compilation. It receives an intermediate representation (with the "
     "supplementary information of the symbol table) and produces the target program. Two requirements: the target "
     "program must preserve the semantics of the source program, and it must be of high quality, i.e. make effective "
     "use of the resources of the target machine. (Here the semantics requirement is tested: every generated "
     "program must print what the three-address code prints.)"),
    ("Input to the code generator",
     "The front end has scanned, parsed and translated the source into a reasonably detailed intermediate "
     "representation, checked types, converted types and found the obvious semantic errors. The symbol table gives "
     "the run-time addresses of the data objects. The IR may be postfix notation, three-address code, stack machine "
     "code, a syntax tree or a DAG. This code generator reads three-address code (the optimized or the original one) "
     "plus the types and the symbol information of the semantic phase."),
    ("Kinds of target program",
     "Absolute machine language: placed at a fixed location of memory and executed at once.  Relocatable machine "
     "language: sub-programs are compiled separately and a linker joins the object modules before loading.  Assembly "
     "language: easy to read and debug; an assembler turns it into machine code. This phase produces ASSEMBLY for the "
     "register machine; the assembler of machine.py turns it into instructions and the simulator runs them."),
    ("The four tasks of a code generator",
     "1. Memory management: map the names of the program to data objects in the run-time system (globals in the data "
     "section, locals / arrays / spilled temporaries in the stack frame, arguments above FP) - see Stack Frames.\n"
     "2. Instruction selection: choose the machine instructions that encode each intermediate statement - see "
     "Assembly and Allocation Trace.\n"
     "3. Instruction scheduling: order the chosen instructions so the CPU is used well and hardware stalls are "
     "avoided - NOT done here (the simulated machine has no pipeline).\n"
     "4. Register allocation: operands must be in registers before ADD, MUL ...; a processor has only a few "
     "registers, so they must be used efficiently - see Allocation Trace and Registers."),
    ("Target machine",
     "The compiler does not produce x86 here. It produces code for a small register machine (MiniASM) that the "
     "program simulates, so the generated code can really be run and its output compared with the three-address "
     "code. Registers R0..R7, SP, FP; every stack slot is one 8-byte word; arrays use their element size."),
    ("Instruction selection",
     "Each three-address instruction becomes one or a few machine instructions.  x = y + z  becomes  ADD Rx, Ry, Rz "
     "(or  ADD Rx, Ry, #5  when z is a constant).  A comparison that decides a jump becomes  CMP a, b  followed by "
     "the matching conditional jump; a comparison used as a value becomes  CMP  +  SETcc.  int -> float uses ITOF, "
     "float -> int uses FTOI.  Addresses of variables and arrays are loaded with LEA."),
    ("Register descriptor / address descriptor",
     "Two tables are kept while a block is translated.  The register descriptor says which values each register "
     "holds now.  The address descriptor says where each value can be found: in a register, in memory, or both.  "
     "A value that is only in a register is 'dirty' (shown with a star): memory is out of date."),
    ("getReg",
     "To get a register for the result the generator (1) reuses the register of an operand that is dead after this "
     "instruction, else (2) takes an empty register, else (3) spills: it picks the register whose values are "
     "cheapest to give up (already in memory) and whose next use is farthest away, stores its dirty values and "
     "uses it."),
    ("Next-use information",
     "Live-variable analysis (the same analysis the optimizer uses for dead-code elimination) tells which values "
     "are still needed after an instruction.  A value that is dead is never stored and its register is free at "
     "once; for the others the position of the next use decides who is spilled."),
    ("Basic blocks",
     "Registers are allocated inside one basic block.  At the end of a block (before the jump) every value that "
     "is live is stored to memory, and the next block starts with empty registers.  That is simple and always "
     "correct, but it costs loads and stores - global register allocation (graph colouring) would avoid some."),
    ("Calling convention",
     "The caller pushes the arguments left to right (PUSH), then CALL pushes the return address.  The callee "
     "saves FP, sets FP = SP and subtracts the frame size from SP.  Arguments are at FP+16, FP+24 ...; locals, "
     "arrays and spilled temporaries are below FP.  The result comes back in R0, the callee leaves with "
     "MOV SP,FP / POP FP / RET and the caller removes the arguments.  Registers are not saved: before a call "
     "everything that is still needed is stored to memory (caller-saves)."),
    ("Reference parameters and arrays",
     "A reference parameter (int &x) receives the address of the caller's variable: the caller computes it with "
     "LEA, the callee reads and writes through it with  LD Rd, [Rp]  and  ST [Rp], Rs.  An array argument is "
     "passed as the address of its first element.  Because a pointer may point at a global, global values in "
     "registers are written back before and forgotten after such an access."),
    ("Peephole optimization",
     "After the code is generated a small window slides over it and replaces wasteful patterns: a move of a "
     "register onto itself, a store followed by a load of the same place, x + 0, a jump to the next line, a "
     "branch over a jump, a jump to a jump, and code after an unconditional jump."),
    ("What is not covered",
     "No x86/ARM emitter, no floating-point registers, no register allocation across blocks (graph colouring), "
     "no instruction scheduling (task 3 above).  Strings are only printed, not concatenated or compared."),
]