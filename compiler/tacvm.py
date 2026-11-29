"""A small interpreter for three-address code.  The tests and the Code Generation view use it to check that
optimized code and the generated assembly print exactly what the original code prints."""
from __future__ import annotations

import re

from compiler.icg import ICGResult, Instr
from compiler.machine import unescape

NUM = re.compile(r"^-?\d+(\.\d+)?$")


class VMError(Exception):
    pass


class Ref:
    """The address of a variable or of an array element (what 'param &x' passes)."""

    def __init__(self, store: dict, key) -> None:
        self.store, self.key = store, key

    def get(self):
        return self.store.get(self.key, 0)

    def set(self, v) -> None:
        self.store[self.key] = v


def _lit(x: str):
    if NUM.match(x):
        return float(x) if "." in x else int(x)
    if x in ("true", "false"):
        return 1 if x == "true" else 0
    if len(x) >= 2 and x[0] == x[-1] == '"':
        return unescape(x[1:-1])
    if len(x) >= 3 and x[0] == "'" and x[-1] == "'":
        return unescape(x[1:-1])
    raise KeyError(x)


def _trunc(l: int, r: int) -> int:
    q = abs(l) // abs(r)
    return -q if (l < 0) != (r < 0) else q


def _bin(op: str, l, r):
    if op == "+":
        return l + r
    if op == "-":
        return l - r
    if op == "*":
        return l * r
    if op == "/":
        if r == 0:
            raise VMError("division by zero")
        return l / r if isinstance(l, float) or isinstance(r, float) else _trunc(l, r)
    if op == "%":
        if r == 0:
            raise VMError("division by zero")
        return l - r * _trunc(l, r)
    return int({"<": l < r, ">": l > r, "<=": l <= r, ">=": l >= r, "==": l == r, "!=": l != r}[op])


def run(icg: ICGResult, inputs: list | None = None, limit: int = 200_000) -> list[str]:
    funcs: dict[str, list[Instr]] = {}
    for ins in icg.instrs:
        funcs.setdefault(ins.func, []).append(ins)
    out: list[str] = []
    glob: dict = {}
    steps = [0]
    feed = list(inputs or [])

    def exec_func(name: str, args: list):
        code = funcs[name]
        header = code[0]
        params = [p.strip() for p in header.a1.split(",") if p.strip()]
        env: dict = dict(zip(params, args))
        labels = {ins.res: k for k, ins in enumerate(code) if ins.op == "label"}
        pending: list = []
        arrays: dict[str, dict] = {}

        def val(x: str):
            if x.startswith("&"):  # address of a variable or of an element
                inner = x[1:]
                if "[" in inner:
                    base, off = inner[:-1].split("[")
                    return Ref(find_array(base), val(off))
                return Ref(env if inner in env or inner not in glob else glob, inner)
            if x in env:
                return env[x]
            if x in arrays or "__arr_" + x in glob:  # an array passed as an argument
                return find_array(x)
            if x in glob:
                return glob[x]
            try:
                return _lit(x)
            except KeyError:
                raise VMError(f"{name}: '{x}' has no value")

        def find_array(a: str):
            """The dict behind an array name: a local array, a global one, or an array parameter."""
            if a in env and isinstance(env[a], dict):
                return env[a]
            if a in arrays:
                return arrays[a]
            return glob["__arr_" + a]

        def setv(x: str, v) -> None:
            if x in glob and x not in env and name != "(globals)":
                glob[x] = v
            elif name == "(globals)":
                glob[x] = v
            else:
                env[x] = v

        pc = 0
        while pc < len(code):
            steps[0] += 1
            if steps[0] > limit:
                raise VMError("too many steps")
            ins = code[pc]
            pc += 1
            o = ins.op
            if o in ("label", "func", "endfunc"):
                continue
            if o == "copy":
                setv(ins.res, val(ins.a1))
            elif o == "bin":
                setv(ins.res, _bin(ins.sym, val(ins.a1), val(ins.a2)))
            elif o == "un":
                v = val(ins.a1)
                setv(ins.res, -v if ins.sym == "-" else int(v == 0))
            elif o == "cast":
                v = val(ins.a1)
                t = ins.sym
                setv(ins.res, float(v) if t in ("float", "double") else (int(v != 0) if t == "bool" else int(v)))
            elif o == "alloc":
                arrays[ins.res] = {}
                if name == "(globals)":
                    glob["__arr_" + ins.res] = arrays[ins.res]
            elif o == "load":
                base = env.get(ins.a1)
                if isinstance(base, Ref):
                    setv(ins.res, base.get())
                else:
                    setv(ins.res, find_array(ins.a1).get(val(ins.a2), 0))
            elif o == "store":
                base = env.get(ins.a1)
                if isinstance(base, Ref):
                    base.set(val(ins.res))
                else:
                    find_array(ins.a1)[val(ins.a2)] = val(ins.res)
            elif o == "goto":
                pc = labels[ins.res]
            elif o == "if":
                taken = bool(_bin(ins.sym, val(ins.a1), val(ins.a2))) if ins.sym else bool(val(ins.a1))
                if taken:
                    pc = labels[ins.res]
            elif o == "ifFalse":
                if not val(ins.a1):
                    pc = labels[ins.res]
            elif o == "param":
                pending.append(val(ins.a1))
            elif o == "call":
                n = int(ins.a2)
                a, pending[:] = pending[-n:] if n else [], pending[:-n] if n else pending
                if ins.a1 not in funcs:
                    raise VMError(f"unknown function {ins.a1}")
                r = exec_func(ins.a1, a)
                if ins.res:
                    setv(ins.res, r)
            elif o == "ret":
                return val(ins.a1) if ins.a1 else None
            elif o == "print":
                v = val(ins.a1) if ins.a1 != "endl" else "\n"
                out.append(v if isinstance(v, str) else (f"{v:g}" if isinstance(v, float) else str(v)))
            elif o == "read":
                setv(ins.res, feed.pop(0) if feed else 0)
        return None

    if "(globals)" in funcs:
        exec_func("(globals)", [])
    exec_func("main", [])
    return out