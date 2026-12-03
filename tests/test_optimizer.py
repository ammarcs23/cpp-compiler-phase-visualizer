"""Phase 5: optimization. Every program is also RUN (a tiny three-address-code interpreter) before and
after optimization: the output must be identical, whichever passes are switched on."""
import unittest

from compiler import compile_source
from compiler.optimizer import PASSES, fold_bin, fold_cast, optimize
from tests.tac_vm import run

HEAD = "#include <iostream>\nusing namespace std;\n"
ALL = {k for k, *_ in PASSES}


def build(body: str):
    res = compile_source(HEAD + body)
    assert res.icg is not None, [str(e) for e in res.errors]
    return res


def main(body: str) -> str:
    return "int main()\n{\n" + body + "\n    return 0;\n}\n"


def opt(body: str, enabled=None, whole: bool = False):
    res = build(body if whole else main(body))
    return res, optimize(res.icg, res.semantic.symbols, enabled)


def texts(o, func: str = "main") -> list[str]:
    return [i.text() for i in o.after.instrs if i.func == func and i.op not in ("func", "endfunc")]


class FoldTests(unittest.TestCase):
    def test_arithmetic(self):
        self.assertEqual(fold_bin("+", "3", "4"), "7")
        self.assertEqual(fold_bin("/", "7", "2"), "3")
        self.assertEqual(fold_bin("/", "-7", "2"), "-3")
        self.assertEqual(fold_bin("%", "-7", "3"), "-1")
        self.assertEqual(fold_bin("/", "7.0", "2.0"), "3.5")
        self.assertEqual(fold_bin("<", "1", "2"), "1")

    def test_never_folds_unsafe_things(self):
        self.assertIsNone(fold_bin("/", "1", "0"))
        self.assertIsNone(fold_bin("%", "5", "0"))
        self.assertIsNone(fold_bin("*", "100000", "100000"))  # does not fit in an int
        self.assertIsNone(fold_bin("+", "a", "1"))

    def test_cast(self):
        self.assertEqual(fold_cast("int", "2.9"), "2")
        self.assertEqual(fold_cast("int", "-2.9"), "-2")
        self.assertEqual(fold_cast("double", "3"), "3.0")
        self.assertEqual(fold_cast("bool", "5"), "1")


class PassTests(unittest.TestCase):
    def test_constant_chain_collapses(self):
        _r, o = opt("int a = 2; int b = a * 3 + 1; cout << b << endl;")
        self.assertEqual(texts(o)[:2], ["print 7", "print endl"])

    def test_algebra(self):
        _r, o = opt("int a; cin >> a; int b = a * 1 + 0; cout << b;", ALL)
        self.assertIn("print a", texts(o))

    def test_strength_reduction(self):
        _r, o = opt("int a; cin >> a; int b = a * 2; cout << b;")
        self.assertIn("b = a + a", texts(o))

    def test_common_subexpression(self):
        _r, o = opt("int a, b, c; cin >> a >> b >> c; int x = (a - b) * c + (a - b) * 3; cout << x;")
        self.assertEqual(sum(1 for t in texts(o) if "a - b" in t), 1)
        self.assertEqual(o.counts.get("cse"), 1)

    def test_cse_is_dropped_when_an_operand_changes(self):
        _r, o = opt("int a, b; cin >> a >> b; int x = a + b; a = 5; int y = a + b; cout << x << y;")
        self.assertEqual(o.counts.get("cse", 0), 0)

    def test_cse_not_used_across_a_call_for_globals(self):
        src = "int g = 5;\nint bump() { g = g + 1; return g; }\n" + main("int x = g * 3; int y = bump(); int z = g * 3; cout << x << y << z;")
        res, o = opt(src, whole=True)
        self.assertEqual(run(res.icg), run(o.after))

    def test_dead_code(self):
        _r, o = opt("int unused = 99; int a; cin >> a; cout << a;")
        self.assertNotIn("unused = 99", texts(o))

    def test_constant_branch_removes_the_other_side(self):
        _r, o = opt('if (1 < 2) cout << 1; else cout << "never";')
        self.assertNotIn('print "never"', texts(o))
        self.assertTrue(o.counts.get("unreachable"))

    def test_jump_to_next_is_removed(self):
        _r, o = opt("int a; cin >> a; if (a > 1) cout << 1; else cout << 2; cout << 3;")
        for k, t in enumerate(texts(o)):
            if t.startswith("goto "):
                self.assertNotEqual(texts(o)[k + 1], t.split()[1] + ":")

    def test_loop_invariant_is_moved_out(self):
        _r, o = opt("int a, b, n; cin >> a >> b >> n; int s = 0; for (int i = 0; i < n; i++) s += i * (a + b); cout << s;")
        code = texts(o)
        first_label = next(k for k, t in enumerate(code) if t.endswith(":"))
        self.assertTrue(any(t.endswith("a + b") for t in code[:first_label]))
        self.assertTrue(o.counts.get("licm"))

    def test_division_is_never_hoisted(self):
        _r, o = opt("int a, b, n; cin >> a >> b >> n; int s = 0; for (int i = 0; i < n; i++) s += a / b; cout << s;")
        code = texts(o)
        first_label = next(k for k, t in enumerate(code) if t.endswith(":"))
        self.assertFalse(any("/" in t for t in code[:first_label]))

    def test_globals_and_reference_parameters_are_left_alone(self):
        src = "void inc(int &x) { x = x + 1; }\n" + main("int a = 1; inc(a); inc(a); cout << a;")
        res, o = opt(src, whole=True)
        code = texts(o)
        self.assertEqual(code.count("param &a"), 2)  # the address is passed, so inc() can change a
        self.assertIn("a = 1", code)
        self.assertEqual(run(res.icg), ["3"])        # a really is changed by the two calls
        self.assertEqual(run(o.after), ["3"])

    def test_pass_switch(self):
        _r, o = opt("int a = 2 + 3; cout << a;", ALL - {"fold"})
        self.assertEqual(o.counts.get("fold", 0), 0)
        _r, o = opt("int a = 2 + 3; cout << a;", set())
        self.assertEqual(len(o.steps), 0)
        self.assertEqual(len(o.before.real), len(o.after.real))

    def test_log_is_consistent(self):
        _r, o = opt("int a = 3; int b = a * 4; cout << b;")
        self.assertEqual(sum(o.counts.values()), len(o.steps))
        self.assertEqual([s.no for s in o.steps], list(range(1, len(o.steps) + 1)))

    def test_liveness_rows(self):
        _r, o = opt("int a; cin >> a; cout << a;")
        row = next(r for r in o.liveness if r.func == "main")
        self.assertEqual(row.live_in, "{ }")
        self.assertIn("a", row.defs)

    def test_optimized_code_is_numbered_and_has_blocks(self):
        _r, o = opt("int s = 0; for (int i = 0; i < 3; i++) s += i; cout << s;")
        nos = [i.no for i in o.after.instrs if i.func == "main" and i.is_real]
        self.assertEqual(nos, list(range(len(nos))))
        self.assertTrue(o.after.blocks)


PROGRAMS = {
    "licm": "int work(int n, int k) { int s = 0; for (int i = 0; i < n; i++) { s += i * (n + k) + k * 3; } return s; }\n"
            "int main() { cout << work(6, 2) << endl; return 0; }",
    "nested": "int main() { int t = 0; for (int i = 0; i < 4; i++) for (int j = 0; j < 3; j++) { if (j == 1) continue; "
              "if (i == 3) break; t += i * j + 7 * 2; } cout << t << endl; return 0; }",
    "shortcircuit": "int main() { int a = 3, b = 0; bool r = a > 1 && b == 0 || a < 0; if (r && !b) cout << 1; else cout << 2; "
                    "if (b != 0 && 10 / b > 1) cout << 9; cout << r << endl; return 0; }",
    "arrays": "int main() { int a[5] = {1,2,3}; int s = 0; for (int i = 0; i < 5; i++) { a[i] = a[i] * 2 + 1; s += a[i] + a[i]; } "
              "cout << s << a[2] << endl; return 0; }",
    "globals": "int g = 5; int bump() { g = g + 1; return g; }\n"
               "int main() { int x = g * 2; int y = bump(); int z = g * 2; cout << x << y << z << endl; return 0; }",
    "recursion": "int fact(int n) { if (n <= 1) return 1; return n * fact(n - 1); }\n"
                 "int fib(int n) { if (n < 2) return n; return fib(n-1) + fib(n-2); }\n"
                 "int main() { cout << fact(6) << fib(10) << endl; return 0; }",
    "dowhile": "int main() { int i = 0, s = 0; do { s += i * 2; i++; } while (i < 5); cout << s << endl; return 0; }",
    "cse": "int main() { int a = 7, b = 3, c = 2; int x = (a - b) * c + (a - b) * c; a = 1; int y = (a - b) * c; "
           "cout << x << y << endl; return 0; }",
    "floats": "int main() { double d = 1.5; int n = 4; double t = d * 2 + n / 3 + n / 3.0; cout << t << endl; return 0; }",
    "redefine": "int main() { int a = 1; a = a + 1; int b = a * 2; a = 10; cout << b << a << endl; return 0; }",
    "negative": "int main() { int a = -7; int b = a / 2; int c = a % 3; int d = -a * 0 + 1; cout << b << c << d << endl; return 0; }",
    "refparam": "void inc(int &x) { x = x + 1; }\nint main() { int a = 1; inc(a); inc(a); cout << a << endl; return 0; }",
    "swap": "void swap(int &a, int &b) { int t = a; a = b; b = t; }\n"
            "int main() { int x = 1, y = 2; swap(x, y); int v[2] = {7, 8}; swap(v[0], v[1]); cout << x << y << v[0] << v[1] << endl; return 0; }",
    "arrayparam": "int sum(int v[], int n) { int s = 0; for (int i = 0; i < n; i++) s += v[i]; return s; }\n"
                  "int main() { int a[3] = {1, 2, 3}; cout << sum(a, 3) << endl; return 0; }",
    "ifelse": "int main() { int x = 4; if (x > 3) { if (x < 10) cout << 1; else cout << 2; } else cout << 3; "
              "while (x > 0) { x--; if (x == 2) break; } cout << x << endl; return 0; }",
    "input": "int main() { int a, b, c, n; cin >> a >> b >> c >> n; int x = (a - b) * c + (a - b) * 2; int s = 0; "
             "for (int i = 0; i < n; i++) { s += i * (a + b) + c * 4; } cout << x << s << endl; return 0; }",
}


class SameBehaviourTests(unittest.TestCase):
    """The optimizer must never change what a program prints."""

    def test_all_passes(self):
        for name, body in PROGRAMS.items():
            with self.subTest(name):
                res = build(body)
                o = optimize(res.icg, res.semantic.symbols)
                self.assertEqual(run(res.icg, [7, 3, 2, 5]), run(o.after, [7, 3, 2, 5]))

    def test_each_pass_alone_and_each_pass_off(self):
        for name, body in PROGRAMS.items():
            res = build(body)
            want = run(res.icg, [7, 3, 2, 5])
            for k in ALL:
                for enabled in ({k}, ALL - {k}):
                    with self.subTest(name=name, passes=sorted(enabled)[:2]):
                        o = optimize(res.icg, res.semantic.symbols, enabled)
                        self.assertEqual(run(o.after, [7, 3, 2, 5]), want)

    def test_never_more_instructions(self):
        for name, body in PROGRAMS.items():
            with self.subTest(name):
                res = build(body)
                o = optimize(res.icg, res.semantic.symbols)
                self.assertLessEqual(len(o.after.real), len(o.before.real))


class PipelineTests(unittest.TestCase):
    def test_status_and_result(self):
        res = compile_source("int main() { return 0; }")
        self.assertEqual(res.status["optimize"], "ok")
        self.assertIsNotNone(res.opt)

    def test_skipped_without_three_address_code(self):
        res = compile_source("int main() { int a = b; }")
        self.assertIsNone(res.opt)
        self.assertEqual(res.status["optimize"], "skipped")


if __name__ == "__main__":
    unittest.main()


class LectureExampleTests(unittest.TestCase):
    def test_every_lecture_example_shows_its_technique_and_keeps_the_output(self):
        from compiler.optimizer import LECTURE_EXAMPLES
        for title, tech, code, key, look, inputs in LECTURE_EXAMPLES:
            res = compile_source(code)
            self.assertTrue(res.opt is not None, title)
            self.assertGreater(res.opt.counts.get(key, 0), 0, f"{title}: pass {key} did not fire")
            self.assertEqual(run(res.icg, list(inputs)), run(res.opt.after, list(inputs)), title)

    def test_a_loop_invariant_assignment_to_a_variable_is_hoisted(self):
        src = ("int main() { int n, y, z, x = 0; int a[20]; cin >> n >> y >> z;"
               " for (int j = 0; j < n; j++) { x = y + z; a[j] = 6 * x * j; } cout << x << a[n - 1] << endl; return 0; }")
        res = compile_source(src)
        self.assertGreater(res.opt.counts.get("licm", 0), 0)
        for inputs in ([5, 2, 3], [0, 2, 3], [1, 4, 4]):
            self.assertEqual(run(res.icg, list(inputs)), run(res.opt.after, list(inputs)))