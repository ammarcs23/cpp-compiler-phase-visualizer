"""Phase 3: semantic analysis, attribute evaluation, SDD / SDT."""
import unittest

from compiler import compile_source
from compiler.sdt import run_decl, run_sdt
from compiler.semantic import iter_dnodes


def sem(body: str, head: str = "int main()\n{\n", tail: str = "\n}\n"):
    res = compile_source(head + body + tail)
    assert res.parse is not None and not res.parse.errors, [str(e) for e in res.errors]
    return res.semantic


def msgs(body: str, **kw):
    return [d.message for d in sem(body, **kw).diagnostics]


def has(body: str, text: str, **kw) -> bool:
    return any(text in m for m in msgs(body, **kw))


class ErrorTests(unittest.TestCase):
    def test_clean_program(self):
        s = sem("int a = 1; double b = a * 2.5; return 0;")
        self.assertEqual([d for d in s.diagnostics if d.is_error], [])

    def test_undeclared(self):
        self.assertTrue(has("b = 1;", "not declared"))

    def test_redeclaration(self):
        self.assertTrue(has("int a; int a;", "Redeclaration"))

    def test_shadowing_in_inner_scope_is_fine(self):
        self.assertFalse(has("int a = 1; { int a = 2; a++; } a++;", "Redeclaration"))

    def test_const_assignment(self):
        self.assertTrue(has("const int k = 1; k = 2;", "const"))

    def test_type_mismatch(self):
        self.assertTrue(has("int a = 1; string s = a;", "string"))

    def test_narrowing_warning(self):
        s = sem("int a = 3.7; a++;")
        self.assertTrue(any(not d.is_error and "loss" in d.message.lower() for d in s.diagnostics)
                        or len(s.conversions) == 1)
        self.assertEqual(s.conversions[0].kind, "narrowing")

    def test_widening_conversion(self):
        s = sem("int a = 1; double d = a; d++;")
        self.assertTrue(any(c.kind == "widening" for c in s.conversions))

    def test_wrong_argument_count(self):
        self.assertTrue(has("return f(1, 2);", "argument", head="int f(int x) { return x; }\nint main()\n{\n"))

    def test_return_type(self):
        self.assertTrue(has("return;", "return", head="int g() {\n", tail="\n}\nint main() { return 0; }\n"))

    def test_break_outside_loop(self):
        self.assertTrue(has("break;", "loop"))

    def test_division_by_zero(self):
        self.assertTrue(has("int a = 4 / 0; a++;", "zero"))

    def test_array_bounds_and_size(self):
        self.assertTrue(has("int a[3]; a[5] = 1;", "bound"))

    def test_unused_and_uninitialised(self):
        self.assertTrue(has("int a; int b = a; b++;", "given a value"))

    def test_unreachable_code_has_position(self):
        s = sem("return 0; int x;")
        d = [d for d in s.diagnostics if "nreachable" in d.message]
        self.assertTrue(d)
        self.assertGreater(d[0].line, 1)

    def test_missing_main(self):
        res = compile_source("int f() { return 1; }")
        self.assertTrue(any("main" in d.message for d in res.semantic.diagnostics))

    def test_semantic_skipped_after_syntax_error(self):
        res = compile_source("int main( { int a }")
        self.assertIsNone(res.semantic)
        self.assertEqual(res.status["semantic"], "skipped")


class DecoratedTreeTests(unittest.TestCase):
    def test_every_expression_has_a_type(self):
        s = sem("int a = 1; double d = a + 2.5; d++;")
        nodes = list(iter_dnodes(s.decorated))
        self.assertTrue(any(n.type == "double" for n in nodes))
        self.assertTrue(all(n.type is not None for n in nodes))

    def test_constant_folded_value(self):
        s = sem("int a = 2 + 3 * 4; a++;")
        self.assertTrue(any(n.attrs.get("val") == "14" for n in iter_dnodes(s.decorated)))

    def test_steps_cover_all_kinds(self):
        s = sem("int a = 1; double d = a; d++;")
        self.assertEqual({st.kind for st in s.steps} >= {"synthesized", "inherited", "check"}, True)

    def test_symbols_record_usage(self):
        s = sem("int a = 1; int b = a; b++;")
        a = next(x for x in s.symbols if x.name == "a")
        self.assertGreaterEqual(a.reads, 1)


class SdtTests(unittest.TestCase):
    def test_value_and_postfix(self):
        r = run_sdt("3 + 4 * (2 - 1) / 2")
        self.assertTrue(r.ok)
        self.assertEqual(str(r.value), "5")
        self.assertEqual(r.postfix, "3 4 2 1 - * 2 / +")

    def test_double_type(self):
        r = run_sdt("1 + 2.5")
        self.assertEqual(r.type, "double")

    def test_both_schemes_agree(self):
        r = run_sdt("2 * 3 + 4")
        self.assertTrue(r.topdown and r.bottomup)
        self.assertIn("2 3 * 4 +", r.postfix)

    def test_errors(self):
        for bad in ("3 +", "4 $ 3", "1/0", "(1+2", ""):
            r = run_sdt(bad)
            self.assertFalse(r.ok, bad)
            self.assertTrue(r.error)

    def test_inherited_declaration(self):
        r = run_decl("int a, b, c")
        self.assertTrue(r.ok)
        self.assertEqual({t for _n, t in r.table}, {"int"})
        self.assertEqual(len(r.table), 3)

    def test_bad_declaration(self):
        self.assertFalse(run_decl("int , a").ok)


if __name__ == "__main__":
    unittest.main()


class LectureMaterialTests(unittest.TestCase):
    def test_every_lecture_error_is_really_reported(self):
        from compiler.sdt import ERROR_EXAMPLES
        for name, code in ERROR_EXAMPLES:
            res = compile_source(code)
            self.assertTrue([e for e in res.errors if e.phase == "semantic"], name)

    def test_lecture_texts_exist(self):
        from compiler.sdt import LECTURE, NOTATION, QUESTIONS
        self.assertGreaterEqual(len(LECTURE), 5)
        self.assertGreaterEqual(len(QUESTIONS), 8)
        self.assertIn("never takes a value from its parent", NOTATION)