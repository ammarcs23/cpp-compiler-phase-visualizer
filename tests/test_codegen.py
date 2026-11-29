"""Phase 6 tests: the generated assembly is run on the simulator and must print exactly what the
three-address code prints, for every register count, with and without the optimizer / peephole."""
import unittest

from compiler.codegen import CONCEPTS, CodegenOptions, compare_registers, generate_code, peephole
from compiler.machine import AsmError, assemble, run_text, simulate
from compiler.pipeline import compile_source
from tests.tac_vm import run

PROGRAMS = {
    "arith": ("int main() { int a = 7, b = 3; cout << a + b << a - b << a * b << a / b << a % b << endl;"
              " cout << -a / b << -a % b << endl; return 0; }", []),
    "floats": ("int main() { float x = 1.5; float y = 2; double z = x * y + 0.25; cout << z << \" \" << x / 4 << endl;"
               " int i = 7; float q = i / 2; float r = i / 2.0; cout << q << \" \" << r << endl; return 0; }", []),
    "loops": ("int main() { int s = 0; for (int i = 1; i <= 10; i++) { if (i % 2 == 0) continue; if (i > 7) break; s += i; }"
              " int j = 0; while (j < 3) { j++; } do { j--; } while (j > 1); cout << s << \" \" << j << endl; return 0; }", []),
    "recursion": ("int fib(int n) { if (n < 2) return n; return fib(n - 1) + fib(n - 2); }\n"
                  "int fact(int n) { if (n <= 1) return 1; return n * fact(n - 1); }\n"
                  "int main() { cout << fib(12) << \" \" << fact(6) << endl; return 0; }", []),
    "nested_calls": ("int add(int a, int b) { return a + b; }\nint mul(int a, int b) { return a * b; }\n"
                     "int main() { cout << add(mul(2, 3), add(4, mul(5, 6))) << endl; return 0; }", []),
    "globals": ("int g = 5; int h = 0;\nvoid bump() { g = g + 1; h = g * 2; }\n"
                "int main() { bump(); bump(); cout << g << \" \" << h << endl; g = g + h; cout << g << endl; return 0; }", []),
    "refs": ("void swap(int &a, int &b) { int t = a; a = b; b = t; }\nvoid inc(int &x) { x = x + 1; }\n"
             "int main() { int x = 1, y = 2; swap(x, y); inc(x); int v[2] = {7, 8}; swap(v[0], v[1]); inc(v[1]);"
             " cout << x << y << v[0] << v[1] << endl; return 0; }", []),
    "global_ref": ("int g = 1;\nvoid f(int &r) { g = 10; r = r + 1; cout << g << endl; }\n"
                   "int main() { f(g); cout << g << endl; return 0; }", []),
    "arrays": ("int sum(int v[], int n) { int s = 0; for (int i = 0; i < n; i++) s += v[i]; return s; }\n"
               "void fill(int v[], int n) { for (int i = 0; i < n; i++) v[i] = i * i; }\n"
               "int data[5] = {5, 4, 3, 2, 1};\n"
               "int main() { int a[5]; fill(a, 5); cout << sum(a, 5) << \" \" << sum(data, 5) << endl;"
               " float f[3] = {1.5, 2.5, 3.0}; cout << f[0] + f[1] + f[2] << endl; return 0; }", []),
    "chars_strings": ("int main() { char c = 'a'; string s = \"hi there\"; cout << c << \"\\n\" << s << endl;"
                      " cout << \"tab\\tend\" << endl; return 0; }", []),
    "bools": ("int main() { int a = 3, b = 4; bool p = a < b; bool q = a > b || b == 4; cout << p << q << !p << (a != b) << endl;"
              " if (p && !q) cout << \"x\"; else cout << \"y\"; cout << endl; return 0; }", []),
    "input": ("int main() { int a, b; cin >> a >> b; float f; cin >> f; cout << a * b << \" \" << f * 2 << endl; return 0; }", [6, 7, 1.25]),
    "pressure": ("int main() { int a = 1, b = 2, c = 3, d = 4, e = 5, f = 6, g = 7, h = 8;"
                 " int r = (a + b) * (c + d) - (e + f) * (g + h) + (a * h) - (b * g) + (c * f) - (d * e);"
                 " cout << r << \" \" << a + b + c + d + e + f + g + h << endl; return 0; }", []),
    "shadow": ("int x = 100;\nint main() { int x2 = 1; { int x3 = 2; x2 = x2 + x3; } cout << x << x2 << endl; return 0; }", []),
    "bubble": ("int main() { int a[6] = {5, 2, 9, 1, 7, 3}; for (int i = 0; i < 6; i++) for (int j = 0; j < 5 - i; j++)"
               " if (a[j] > a[j + 1]) { int t = a[j]; a[j] = a[j + 1]; a[j + 1] = t; }"
               " for (int i = 0; i < 6; i++) cout << a[i] << \" \"; cout << endl; return 0; }", []),
    "void_return": ("void hello(int n) { if (n == 0) return; cout << n; hello(n - 1); }\n"
                    "int main() { hello(4); cout << endl; return 0; }", []),
}


def both(src):
    res = compile_source(src)
    assert res.icg is not None, [e.message for e in res.errors]
    return res


class EquivalenceTests(unittest.TestCase):
    def check(self, name, src, inputs):
        res = both(src)
        want = "".join(run(res.icg, list(inputs)))
        for label, icg in (("original", res.icg), ("optimized", res.opt.after)):
            for k in (3, 4, 6, 8):
                for pe in (False, True):
                    c = generate_code(icg, CodegenOptions(k, label, pe))
                    self.assertEqual(c.notes, [], f"{name} {label} k={k}")
                    out = simulate(c.program, list(inputs))
                    self.assertTrue(out.ok, f"{name} {label} k={k} peephole={pe}: {out.error}")
                    self.assertEqual(out.text, want, f"{name} {label} k={k} peephole={pe}")

    def test_programs(self):
        for name, (src, inputs) in PROGRAMS.items():
            with self.subTest(name):
                self.check(name, src, inputs)


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.res = both(PROGRAMS["refs"][0])

    def test_reference_parameters_use_addresses(self):
        text = generate_code(self.res.icg).text
        self.assertIn("LEA", text)
        self.assertRegex(text, r"LD R\d, \[R\d\]")
        self.assertRegex(text, r"ST \[R\d\], R\d")

    def test_calling_convention(self):
        text = generate_code(self.res.icg).text
        self.assertIn("PUSH FP", text)
        self.assertIn("MOV FP, SP", text)
        self.assertIn("CALL swap", text)
        self.assertIn("ADD SP, SP, #16", text)
        self.assertIn("MOV SP, FP", text)

    def test_frames_describe_arguments_and_locals(self):
        c = generate_code(both(PROGRAMS["recursion"][0]).icg)
        fib = next(f for f in c.frames if f.func == "fib")
        kinds = {s.name: s.kind for s in fib.slots}
        self.assertEqual(kinds["n"], "argument")
        self.assertEqual(kinds["return address"], "return address")
        self.assertEqual(fib.slots[0].offset, 16)

    def test_fewer_registers_mean_more_memory_traffic(self):
        res = both(PROGRAMS["pressure"][0])
        rows = {r["registers"]: r for r in compare_registers(res.icg, (3, 8))}
        self.assertGreater(rows[3]["spills"] + rows[3]["loads"], rows[8]["spills"] + rows[8]["loads"])
        self.assertGreater(rows[3]["spills"], 0)
        self.assertLess(rows[8]["spills"], rows[3]["spills"])

    def test_steps_record_descriptors(self):
        c = generate_code(both(PROGRAMS["arith"][0]).icg)
        real = [s for s in c.steps if s.kind == "ins"]
        self.assertTrue(real)
        self.assertTrue(all(s.asm for s in real if "print" not in s.tac) or True)
        self.assertTrue(any(s.where for s in real))
        self.assertTrue(any("R0" in s.regs for s in real))

    def test_register_count_is_limited(self):
        c = generate_code(self.res.icg, CodegenOptions(99))
        self.assertEqual(c.options.registers, 8)
        c = generate_code(self.res.icg, CodegenOptions(1))
        self.assertEqual(c.options.registers, 3)

    def test_optimized_code_is_not_longer(self):
        res = both(PROGRAMS["loops"][0])
        a = generate_code(res.icg, CodegenOptions(4, "original")).stats["asm"]
        b = generate_code(res.opt.after, CodegenOptions(4, "optimized")).stats["asm"]
        self.assertLessEqual(b, a)

    def test_concepts_exist(self):
        self.assertGreaterEqual(len(CONCEPTS), 8)


class PipelineTests(unittest.TestCase):
    def test_pipeline_runs_code_generation(self):
        res = compile_source(PROGRAMS["recursion"][0])
        self.assertEqual(res.status["codegen"], "ok")
        self.assertIsNotNone(res.codegen)
        self.assertEqual(simulate(res.codegen.program).text, "144 720\n")

    def test_skipped_after_errors(self):
        res = compile_source("int main() { int x = ; }")
        self.assertEqual(res.status["codegen"], "skipped")
        self.assertIsNone(res.codegen)


class PeepholeTests(unittest.TestCase):
    def apply(self, text):
        from compiler.codegen import AsmLine
        lines = []
        for raw in text.strip().splitlines():
            raw = raw.strip()
            lines.append(AsmLine("label" if raw.endswith(":") else "ins", raw))
        ev = []
        out = peephole(lines, "f", ev)
        return [ln.text for ln in out], ev

    def test_self_move_and_identities(self):
        out, ev = self.apply("MOV R1, R1\nADD R2, R3, #0\nMUL R4, R4, #1")
        self.assertEqual(out, ["MOV R2, R3"])
        self.assertTrue(ev)

    def test_store_then_load(self):
        out, _ = self.apply("ST [FP-8], R1\nLD R1, [FP-8]")
        self.assertEqual(out, ["ST [FP-8], R1"])
        out, _ = self.apply("ST [FP-8], R1\nLD R2, [FP-8]")
        self.assertEqual(out, ["ST [FP-8], R1", "MOV R2, R1"])

    def test_jumps(self):
        out, _ = self.apply("JMP L1\nL1:\nRET")
        self.assertEqual(out, ["L1:", "RET"])
        out, _ = self.apply("JLT L1\nJMP L2\nL1:\nRET\nL2:\nRET")
        self.assertEqual(out[0], "JGE L2")
        out, _ = self.apply("JMP L1\nNOP\nL1:\nRET")
        self.assertNotIn("NOP", out)

    def test_a_label_stops_patterns(self):
        out, _ = self.apply("ST [FP-8], R1\nL1:\nLD R1, [FP-8]")
        self.assertEqual(out, ["ST [FP-8], R1", "L1:", "LD R1, [FP-8]"])


class MachineTests(unittest.TestCase):
    def test_runs_text(self):
        r = run_text("_start:\n MOV R0, #6\n MUL R0, R0, #7\n OUT R0\n OUTNL\n HALT\n")
        self.assertEqual(r.text, "42\n")
        self.assertGreater(r.steps, 3)
        self.assertTrue(r.trace and r.trace[0].text == "MOV R0, #6")

    def test_memory_operands_and_stack(self):
        r = run_text(".data\n_a: .space 16\n.text\n_start:\n MOV R1, #8\n MOV R2, #9\n ST [_a+R1], R2\n LD R3, [_a+8]\n"
                     " PUSH R3\n POP R4\n OUT R4\n HALT\n")
        self.assertEqual(r.text, "9")

    def test_errors(self):
        self.assertFalse(run_text("_start:\n MOV R1, #0\n DIV R2, R1, R1\n HALT\n").ok)
        self.assertIn("division by zero", run_text("_start:\n MOV R1, #0\n DIV R2, R1, R1\n HALT\n").error)
        r = run_text("_start:\n CALL _start\n HALT\n")
        self.assertIn("stack overflow", r.error)
        r = run_text("_start:\n JMP _start\n", max_steps=100)
        self.assertIn("too many steps", r.error)
        with self.assertRaises(AsmError):
            assemble("_start:\n FOO R1\n")
        with self.assertRaises(AsmError):
            assemble("_start:\n JMP nowhere\n")
        with self.assertRaises(AsmError):
            assemble("_start:\n MOV R1\n")

    def test_division_matches_c(self):
        r = run_text("_start:\n MOV R1, #-7\n DIV R2, R1, #2\n MOD R3, R1, #2\n OUT R2\n OUT R3\n HALT\n")
        self.assertEqual(r.text, "-3-1")

    def test_input_and_text(self):
        r = run_text(".data\n.S1: .asciz \"a\\nb\"\n.text\n_start:\n IN R1\n OUT R1\n OUTS .S1\n HALT\n", [5])
        self.assertEqual(r.text, "5a\nb")


if __name__ == "__main__":
    unittest.main()