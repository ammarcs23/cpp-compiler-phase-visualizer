"""A tiny interpreter for three-address code. Used by the tests to check that optimized code
produces exactly the same output as the original."""
from __future__ import annotations

import re

from compiler.icg import ICGResult, Instr

NUM = re.compile(r"^-?\d+(\.\d+)?$")


class VMError(Exception):
    pass


def _lit(x: str):
    if NUM.match(x):
        return float(x) if "." in x else int(x)
    if x in ("true", "false"):
        return 1 if x == "true" else 0
    if len(x) >= 2 and x[0] == x[-1] == '"':
        return x[1:-1]
    if len(x) >= 3 and x[0] == "'" and x[-1] == "'":
        return x[1:-1]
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
            if x in env:
                return env[x]
            if x in glob:
                return glob[x]
            try:
                return _lit(x)
            except KeyError:
                raise VMError(f"{name}: '{x}' has no value")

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
                arr = arrays.get(ins.a1, glob.get("__arr_" + ins.a1))
                if arr is None:
                    raise VMError("array not allocated")
                setv(ins.res, arr.get(val(ins.a2), 0))
            elif o == "store":
                arr = arrays.get(ins.a1, glob.get("__arr_" + ins.a1))
                if arr is None:
                    raise VMError("array not allocated")
                arr[val(ins.a2)] = val(ins.res)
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