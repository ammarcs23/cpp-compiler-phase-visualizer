"""The target machine of Phase 6: a small register machine ("MiniASM"), its assembler and a simulator.

Why a made-up machine and not x86?  x86 has hundreds of instructions, partial registers and odd
rules.  A tiny machine shows exactly the ideas of code generation (instruction selection, registers,
spilling, the stack frame, the calling convention) and, best of all, the generated assembly can be
*run*.  So the output of the generated code can be compared with the output of the three-address
code: that is how the code generator is tested.

The machine
-----------
* registers R0 .. R7 (general purpose), SP (stack pointer), FP (frame pointer);
* memory is a map  address -> value  (an `int`, a `float` or a text);  a machine word is 8 bytes;
* the stack grows downwards;  CALL pushes the return address, PUSH pushes one word;
* only CMP / FCMP change the condition flags, so a store can sit between a CMP and its jump.

Instruction set (d = destination register, s = register or #immediate, m = memory operand)::

    MOV d, s            LD d, [m]           ST [m], s           LEA d, [m] | label
    ADD SUB MUL DIV MOD d, a, s             (integer, DIV truncates towards zero)
    FADD FSUB FMUL FDIV d, a, s             (floating point)
    NEG d, s   FNEG d, s   NOT d, s         ITOF d, s   FTOI d, s
    CMP a, s   FCMP a, s                    JMP JEQ JNE JLT JGT JLE JGE label
    SETEQ SETNE SETLT SETGT SETLE SETGE d   (d = 1 or 0 from the last CMP)
    PUSH s   POP d   CALL label   RET
    OUT s   OUTF s   OUTC s   OUTS s   OUTNL        (print int / float / char / text / newline)
    IN d   INF d   INC d   INS d                     (read int / float / char / text)
    HALT   NOP

A memory operand is  [base + disp + index]  where base is FP, SP, a register or a data label,
disp is a number and index is a register:  [FP-16]  [FP+24]  [R2]  [_arr+R1]  [FP-40+R3].

Data section:  `_g: .word 5`,  `_pi: .float 3.14`,  `_arr: .space 16`,  `.S1: .asciz "hi"`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

WORD = 8
DATA_BASE = 0x1000
HEAP_BASE = 0x8000
STACK_TOP = 0x100000
STACK_LIMIT = 0x20000

REG_RE = re.compile(r"^R(\d+)$")
IDENT = r"[A-Za-z_.][A-Za-z_.0-9]*"
NUM_RE = re.compile(r"^-?\d+(\.\d+)?([eE][-+]?\d+)?$")

JUMPS = {"JMP": None, "JEQ": "==", "JNE": "!=", "JLT": "<", "JGT": ">", "JLE": "<=", "JGE": ">="}
SETS = {"SETEQ": "==", "SETNE": "!=", "SETLT": "<", "SETGT": ">", "SETLE": "<=", "SETGE": ">="}
ALU = {"ADD", "SUB", "MUL", "DIV", "MOD", "FADD", "FSUB", "FMUL", "FDIV"}

# op -> (number of operands, what each operand may be)   r = register, s = reg or #imm, m = [mem], l = label,
# a = [mem] or label (LEA), x = reg or #imm or label (OUTS)
SHAPES: dict[str, str] = {
    "MOV": "rs", "LD": "rm", "ST": "ms", "LEA": "ra",
    "ADD": "rrs", "SUB": "rrs", "MUL": "rrs", "DIV": "rrs", "MOD": "rrs",
    "FADD": "rrs", "FSUB": "rrs", "FMUL": "rrs", "FDIV": "rrs",
    "NEG": "rs", "FNEG": "rs", "NOT": "rs", "ITOF": "rs", "FTOI": "rs",
    "CMP": "rs", "FCMP": "rs",
    "JMP": "l", "JEQ": "l", "JNE": "l", "JLT": "l", "JGT": "l", "JLE": "l", "JGE": "l",
    "SETEQ": "r", "SETNE": "r", "SETLT": "r", "SETGT": "r", "SETLE": "r", "SETGE": "r",
    "PUSH": "s", "POP": "r", "CALL": "l", "RET": "",
    "OUT": "s", "OUTF": "s", "OUTC": "s", "OUTS": "x", "OUTNL": "",
    "IN": "r", "INF": "r", "INC": "r", "INS": "r", "HALT": "", "NOP": "",
}

# the one-line explanation used by the GUI's instruction reference
REFERENCE: list[tuple[str, str, str]] = [
    ("MOV d, s", "copy a register or an immediate into d", "MOV R1, R2    MOV R0, #5"),
    ("LD d, [m]", "load a word from memory", "LD R1, [FP-8]"),
    ("ST [m], s", "store a word to memory", "ST [_g], R1"),
    ("LEA d, [m]", "load an address (nothing is read from memory)", "LEA R2, [FP-40]    LEA R1, .S1"),
    ("ADD/SUB/MUL/DIV/MOD d, a, s", "integer arithmetic, d = a op s (DIV truncates towards zero)", "ADD R1, R1, #1"),
    ("FADD/FSUB/FMUL/FDIV d, a, s", "floating-point arithmetic", "FMUL R2, R2, R3"),
    ("NEG / FNEG / NOT d, s", "negate (int / float) or logical not", "NEG R1, R1"),
    ("ITOF / FTOI d, s", "convert int to float / float to int (truncates)", "ITOF R2, R1"),
    ("CMP a, s / FCMP a, s", "compare and remember the result (the flags)", "CMP R1, #10"),
    ("JMP / JEQ JNE JLT JGT JLE JGE label", "jump, or jump when the last compare says so", "JGE L4"),
    ("SETcc d", "d = 1 if the last compare satisfies cc, else 0", "SETLT R3"),
    ("PUSH s / POP d", "push or pop one 8-byte word on the stack", "PUSH R1"),
    ("CALL label / RET", "call a function (pushes the return address) / return", "CALL fact"),
    ("OUT / OUTF / OUTC / OUTS / OUTNL", "print an int / float / character / text / newline", "OUTS .S1"),
    ("IN / INF / INC / INS d", "read an int / float / character / text", "IN R1"),
    ("HALT", "stop the machine", "HALT"),
]


class AsmError(Exception):
    """A mistake in the assembly text (found by the assembler)."""


class MachineError(Exception):
    """A run-time error of the running program (division by zero, stack overflow, ...)."""


def fmt(v: Any) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v)


def unescape(s: str) -> str:
    out, i = [], 0
    table = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "\\": "\\", '"': '"', "'": "'", "a": "\a"}
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            out.append(table.get(s[i + 1], s[i + 1]))
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def escape(s: str) -> str:
    return (s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")
            .replace("\r", "\\r").replace("\0", "\\0"))


# ---------------------------------------------------------------------------- program
@dataclass
class Operand:
    kind: str  # reg | imm | mem | label
    text: str
    reg: str = ""  # register name (kind reg)
    value: Any = 0  # immediate value, or the resolved address of a label
    base: str = ""  # mem: register used as the base ("" when the base is a label or a number)
    disp: int = 0  # mem: constant part (numbers and the address of a label)
    index: str = ""  # mem: index register


@dataclass
class Ins:
    op: str
    args: list[Operand]
    text: str  # normalised text  "ADD R1, R1, #1"
    line: int  # line number in the assembly text (1-based)
    pc: int = 0


@dataclass
class Program:
    code: list[Ins]
    labels: dict[str, int]  # code label -> index of the instruction
    symbols: dict[str, int]  # data label -> address
    memory: dict[int, Any]  # initial contents of the data section
    data_end: int
    text: str
    num_regs: int = 4
    entry: int = 0
    label_at: dict[int, list[str]] = field(default_factory=dict)  # index -> labels placed before it


def _split_args(s: str) -> list[str]:
    """Split an operand list at commas that are not inside [ ] or quotes."""
    out, cur, depth, quote, esc = [], "", 0, False, False
    for ch in s:
        if esc:
            esc = False
        elif ch == "\\" and quote:
            esc = True
        elif ch == '"':
            quote = not quote
        if not quote:
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
            elif ch == "," and depth == 0:
                out.append(cur.strip())
                cur = ""
                continue
        cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def _strip_comment(line: str) -> str:
    quote = False
    esc = False
    for i, ch in enumerate(line):
        if esc:
            esc = False
        elif ch == "\\" and quote:
            esc = True
        elif ch == '"':
            quote = not quote
        elif ch == ";" and not quote:
            return line[:i]
    return line


def _number(s: str) -> Any:
    return float(s) if ("." in s or "e" in s.lower()) else int(s)


def is_reg(s: str) -> bool:
    return s in ("SP", "FP") or bool(REG_RE.match(s))


def assemble(text: str) -> Program:
    """Text -> Program.  Raises AsmError (with the line number) for a mistake."""
    code: list[Ins] = []
    labels: dict[str, int] = {}
    label_at: dict[int, list[str]] = {}
    symbols: dict[str, int] = {}
    memory: dict[int, Any] = {}
    raw: list[tuple[str, list[str], int]] = []
    section = "text"
    addr = DATA_BASE
    max_reg = 3
    for no, line in enumerate(text.splitlines(), 1):
        s = _strip_comment(line).strip()
        if not s:
            continue
        if s == ".data" or s == ".text":
            section = s[1:]
            continue
        while True:  # one or more labels in front of the line
            m = re.match(rf"^({IDENT}):\s*(.*)$", s)
            if not m:
                break
            name, s = m.group(1), m.group(2).strip()
            if name in labels or name in symbols:
                raise AsmError(f"line {no}: label '{name}' is defined twice")
            if section == "data":
                symbols[name] = addr
            else:
                labels[name] = len(raw)
                label_at.setdefault(len(raw), []).append(name)
        if not s:
            continue
        if s.startswith("."):  # data directive
            word, _, rest = s.partition(" ")
            rest = rest.strip()
            if word in (".word", ".float"):
                memory[addr] = _number(rest) if rest else 0
                addr += WORD
            elif word == ".space":
                n = int(rest)
                addr += (n + WORD - 1) // WORD * WORD
            elif word == ".asciz":
                if len(rest) < 2 or rest[0] != '"' or rest[-1] != '"':
                    raise AsmError(f"line {no}: .asciz needs a text in quotes")
                body = unescape(rest[1:-1])
                memory[addr] = body
                addr += (len(body) + 1 + WORD - 1) // WORD * WORD
            else:
                raise AsmError(f"line {no}: unknown directive {word}")
            continue
        mnem, _, rest = s.partition(" ")
        mnem = mnem.upper()
        if mnem not in SHAPES:
            raise AsmError(f"line {no}: unknown instruction '{mnem}'")
        args = _split_args(rest)
        if len(args) != len(SHAPES[mnem]):
            raise AsmError(f"line {no}: {mnem} needs {len(SHAPES[mnem])} operand(s), found {len(args)}")
        raw.append((mnem, args, no))
        for a in args:
            m = REG_RE.match(a)
            if m:
                max_reg = max(max_reg, int(m.group(1)))
    for pc, (mnem, args, no) in enumerate(raw):
        ops = [_operand(a, SHAPES[mnem][k], mnem, labels, symbols, no) for k, a in enumerate(args)]
        norm = mnem + (" " + ", ".join(o.text for o in ops) if ops else "")
        code.append(Ins(mnem, ops, norm, no, pc))
    return Program(code, labels, symbols, memory, addr, text, max_reg + 1,
                   labels.get("_start", 0), label_at)


def _operand(a: str, shape: str, mnem: str, labels: dict[str, int], symbols: dict[str, int], no: int) -> Operand:
    def bad(what: str) -> AsmError:
        return AsmError(f"line {no}: {mnem} expects {what}, found '{a}'")

    if a.startswith("["):
        if shape not in ("m", "a"):
            raise bad("a register or a number" if shape in "rs" else "a label")
        return _mem(a, symbols, no)
    if is_reg(a):
        if shape in ("l", "m"):
            raise bad("a label" if shape == "l" else "a memory operand [..]")
        return Operand("reg", a, reg=a)
    if a.startswith("#"):
        if shape not in ("s", "x"):
            raise bad("a register")
        body = a[1:]
        if not NUM_RE.match(body):
            raise bad("a number after #")
        return Operand("imm", "#" + body, value=_number(body))
    if re.match(rf"^{IDENT}$", a):
        if shape == "l":
            if a not in labels:
                raise AsmError(f"line {no}: unknown label '{a}'")
            return Operand("label", a, value=labels[a])
        if shape in ("a", "x"):
            if a in symbols:
                return Operand("label", a, value=symbols[a])
            raise AsmError(f"line {no}: unknown data label '{a}'")
    raise bad({"r": "a register", "s": "a register or #number", "m": "[memory]", "l": "a label",
               "a": "[memory] or a data label", "x": "a register, #number or a data label"}[shape])


def _mem(a: str, symbols: dict[str, int], no: int) -> Operand:
    if not a.endswith("]"):
        raise AsmError(f"line {no}: missing ']' in '{a}'")
    body = a[1:-1].replace(" ", "")
    toks = re.findall(r"([+-]?)(\w[\w.]*)", body)
    if not toks or "".join(s + t for s, t in toks) != body:
        raise AsmError(f"line {no}: cannot read the memory operand '{a}'")
    base, disp, index = "", 0, ""
    for k, (sign, t) in enumerate(toks):
        neg = sign == "-"
        if is_reg(t):
            if neg:
                raise AsmError(f"line {no}: a register cannot be subtracted in '{a}'")
            if not base:
                base = t
            elif not index:
                index = t
            else:
                raise AsmError(f"line {no}: too many registers in '{a}'")
        elif NUM_RE.match(t):
            disp += -int(t) if neg else int(t)
        elif t in symbols:
            disp += -symbols[t] if neg else symbols[t]
        else:
            raise AsmError(f"line {no}: unknown name '{t}' in '{a}'")
    return Operand("mem", "[" + body + "]", base=base, disp=disp, index=index)


# ---------------------------------------------------------------------------- simulator
@dataclass
class Step:
    n: int  # step number (1-based)
    pc: int
    text: str
    regs: tuple  # R0..R(k-1), SP, FP after the step
    changed: list[str]  # registers that changed
    writes: list[tuple[int, Any]]  # memory words written
    out: str  # text printed by this step
    note: str  # "taken" / "not taken" for jumps, the call target, ...


@dataclass
class RunResult:
    ok: bool
    output: list[str]
    steps: int
    error: str = ""
    trace: list[Step] = field(default_factory=list)
    truncated: bool = False  # the trace was cut at `record` steps
    counts: dict[str, int] = field(default_factory=dict)  # executed instructions per mnemonic
    loads: int = 0
    stores: int = 0
    max_stack: int = 0  # deepest stack use in bytes
    regs: dict[str, Any] = field(default_factory=dict)
    memory: dict[int, Any] = field(default_factory=dict)
    reg_names: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "".join(self.output)


def _trunc(l: int, r: int) -> int:
    q = abs(l) // abs(r)
    return -q if (l < 0) != (r < 0) else q


def _cond(op: str, l: Any, r: Any) -> bool:
    return {"==": l == r, "!=": l != r, "<": l < r, ">": l > r, "<=": l <= r, ">=": l >= r}[op]


def simulate(prog: Program, inputs: Optional[list] = None, max_steps: int = 300_000, record: int = 4000) -> RunResult:
    names = [f"R{k}" for k in range(prog.num_regs)] + ["SP", "FP"]
    regs: dict[str, Any] = {n: 0 for n in names}
    regs["SP"] = regs["FP"] = STACK_TOP
    mem: dict[int, Any] = dict(prog.memory)
    feed = list(inputs or [])
    out: list[str] = []
    trace: list[Step] = []
    counts: dict[str, int] = {}
    heap = [HEAP_BASE]
    flags = [0, 0]
    stats = {"ld": 0, "st": 0, "low": STACK_TOP}
    pc = prog.entry
    steps = 0
    error = ""
    code = prog.code

    def ea(o: Operand) -> int:
        a = o.disp
        if o.base:
            a += regs[o.base]
        if o.index:
            a += regs[o.index]
        return int(a)

    def get(o: Operand) -> Any:
        if o.kind == "reg":
            return regs[o.reg]
        return o.value  # imm and label

    writes: list[tuple[int, Any]] = []

    def put(addr: int, v: Any) -> None:
        mem[addr] = v
        writes.append((addr, v))
        stats["st"] += 1

    def new_text(s: str) -> int:
        a = heap[0]
        mem[a] = s
        heap[0] += (len(s) + 1 + WORD - 1) // WORD * WORD
        return a

    try:
        while True:
            if pc < 0 or pc >= len(code):
                raise MachineError("the program ran past its last instruction (no HALT)")
            steps += 1
            if steps > max_steps:
                raise MachineError(f"too many steps (more than {max_steps}); infinite loop?")
            ins = code[pc]
            op, a = ins.op, ins.args
            before = tuple(regs[n] for n in names) if steps <= record else ()
            writes.clear()
            piece = ""
            note = ""
            nxt = pc + 1
            counts[op] = counts.get(op, 0) + 1
            if op == "MOV":
                regs[a[0].reg] = get(a[1])
            elif op == "LD":
                regs[a[0].reg] = mem.get(ea(a[1]), 0)
                stats["ld"] += 1
            elif op == "ST":
                put(ea(a[0]), get(a[1]))
            elif op == "LEA":
                regs[a[0].reg] = ea(a[1]) if a[1].kind == "mem" else a[1].value
            elif op in ALU:
                l, r = get(a[1]), get(a[2])
                if op in ("ADD", "FADD"):
                    v = l + r
                elif op in ("SUB", "FSUB"):
                    v = l - r
                elif op in ("MUL", "FMUL"):
                    v = l * r
                elif op == "FDIV":
                    if r == 0:
                        raise MachineError("division by zero")
                    v = l / r
                elif op == "DIV":
                    if r == 0:
                        raise MachineError("division by zero")
                    v = l / r if isinstance(l, float) or isinstance(r, float) else _trunc(l, r)
                else:  # MOD
                    if r == 0:
                        raise MachineError("division by zero")
                    v = l - r * _trunc(l, r)
                regs[a[0].reg] = v
            elif op in ("NEG", "FNEG"):
                regs[a[0].reg] = -get(a[1])
            elif op == "NOT":
                regs[a[0].reg] = int(get(a[1]) == 0)
            elif op == "ITOF":
                regs[a[0].reg] = float(get(a[1]))
            elif op == "FTOI":
                regs[a[0].reg] = int(get(a[1]))
            elif op in ("CMP", "FCMP"):
                flags[0], flags[1] = get(a[0]), get(a[1])
            elif op in JUMPS:
                taken = JUMPS[op] is None or _cond(JUMPS[op], flags[0], flags[1])
                if taken:
                    nxt = a[0].value
                note = "jump taken" if taken and JUMPS[op] else ("jump not taken" if not taken else "")
            elif op in SETS:
                regs[a[0].reg] = int(_cond(SETS[op], flags[0], flags[1]))
            elif op == "PUSH":
                regs["SP"] -= WORD
                put(regs["SP"], get(a[0]))
            elif op == "POP":
                regs[a[0].reg] = mem.get(regs["SP"], 0)
                stats["ld"] += 1
                regs["SP"] += WORD
            elif op == "CALL":
                regs["SP"] -= WORD
                put(regs["SP"], pc + 1)
                nxt = a[0].value
                note = "call " + a[0].text
            elif op == "RET":
                nxt = mem.get(regs["SP"], -1)
                stats["ld"] += 1
                regs["SP"] += WORD
                note = "return"
            elif op in ("OUT", "OUTF"):
                piece = fmt(get(a[0]))
            elif op == "OUTC":
                v = get(a[0])
                piece = v if isinstance(v, str) else chr(int(v))
            elif op == "OUTS":
                v = get(a[0])
                piece = v if isinstance(v, str) else str(mem.get(int(v), ""))
            elif op == "OUTNL":
                piece = "\n"
            elif op in ("IN", "INF", "INC", "INS"):
                raw = feed.pop(0) if feed else 0
                if op == "IN":
                    v = int(raw) if not isinstance(raw, str) or raw.lstrip("-").isdigit() else 0
                elif op == "INF":
                    v = float(raw)
                elif op == "INC":
                    v = ord(raw[0]) if isinstance(raw, str) and raw else int(raw)
                else:
                    v = new_text(str(raw))
                regs[a[0].reg] = v
            elif op == "HALT":
                pass
            if regs["SP"] < stats["low"]:
                stats["low"] = regs["SP"]
                if regs["SP"] < STACK_LIMIT:
                    raise MachineError("stack overflow (too deep a recursion?)")
            if piece:
                out.append(piece)
            if steps <= record:
                after = tuple(regs[n] for n in names)
                trace.append(Step(steps, pc, ins.text, after,
                                  [names[k] for k in range(len(names)) if before[k] != after[k]],
                                  list(writes), piece, note))
            if op == "HALT":
                break
            pc = nxt
    except MachineError as e:
        error = str(e)
    return RunResult(not error, out, steps, error, trace, steps > record, counts, stats["ld"], stats["st"],
                     STACK_TOP - stats["low"], dict(regs), mem, names)


def run_text(asm: str, inputs: Optional[list] = None, **kw: Any) -> RunResult:
    """Assemble and run in one go."""
    return simulate(assemble(asm), inputs, **kw)