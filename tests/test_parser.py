import unittest

from compiler import compile_source
from compiler.ast_nodes import iter_nodes


def sexpr(src):
    res = compile_source(src)
    assert res.ok, [str(e) for e in res.errors]
    return res.parse.ast.sexpr()


def first_error(src):
    res = compile_source(src)
    assert res.errors, f"expected an error for {src!r}"
    return res.errors[0]


class ParserTests(unittest.TestCase):
    def test_precedence(self):
        self.assertEqual(sexpr("2+3*4"), "(+ 2 (* 3 4))")
        self.assertEqual(sexpr("2*3+4"), "(+ (* 2 3) 4)")

    def test_left_associativity(self):
        self.assertEqual(sexpr("10-4-3"), "(- (- 10 4) 3)")
        self.assertEqual(sexpr("8/4/2"), "(/ (/ 8 4) 2)")

    def test_parentheses(self):
        self.assertEqual(sexpr("(2+3)*4"), "(* (+ 2 3) 4)")
        self.assertEqual(sexpr("((7))"), "7")

    def test_unary_operators(self):
        self.assertEqual(sexpr("-3 * +2"), "(* (neg 3) (pos 2))")
        self.assertEqual(sexpr("--3"), "(neg (neg 3))")
        self.assertEqual(sexpr("2 - -3"), "(- 2 (neg 3))")

    def test_optional_semicolon(self):
        self.assertEqual(sexpr("1 + 2;"), "(+ 1 2)")

    def test_parse_tree_leaves_match_tokens(self):
        res = compile_source("10 / 2 - 3 * (4 + 1);")
        leaves = [
            n.token.lexeme
            for n in iter_nodes(res.parse.parse_tree)
            if getattr(n, "token", None) is not None
        ]
        expected = [t.lexeme for t in res.lex.tokens]  # includes the EOF lexeme ''
        self.assertEqual(leaves, expected)
        self.assertEqual(res.parse.parse_tree.label, "program")

    def test_trace_is_recorded(self):
        res = compile_source("1+2")
        kinds = {e.kind for e in res.parse.trace}
        self.assertTrue({"enter", "rule", "match", "exit"} <= kinds)
        self.assertEqual(res.parse.trace[0].text.split()[0], "program")

    # ------------------------------------------------------------- errors
    def test_missing_close_paren(self):
        self.assertIn("')'", first_error("(2 + 3 * 4").message)

    def test_unmatched_close_paren(self):
        self.assertIn("Unmatched", first_error("2 + 3)").message)

    def test_missing_operator(self):
        self.assertIn("Missing operator", first_error("2 3 + 4").message)

    def test_dangling_operator(self):
        err = first_error("5 + * 3")
        self.assertIn("'*'", err.message)
        self.assertEqual((err.line, err.col), (1, 5))

    def test_unexpected_end(self):
        self.assertIn("end of input", first_error("5 +").message)
        self.assertIn("end of input", first_error("").message)

    def test_second_expression_rejected(self):
        self.assertIn("Only one expression", first_error("1; 2").message)

    def test_lexical_error_skips_parsing(self):
        res = compile_source("3 + $")
        self.assertIsNone(res.parse)
        self.assertEqual(res.status["lexical"], "error")
        self.assertEqual(res.status["syntax"], "skipped")

    def test_phase_status_on_success(self):
        res = compile_source("1+1")
        self.assertEqual(res.status["lexical"], "ok")
        self.assertEqual(res.status["syntax"], "ok")
        self.assertEqual(res.status["semantic"], "locked")

    def test_deep_nesting_is_an_error_not_a_crash(self):
        res = compile_source("(" * 500 + "1" + ")" * 500)
        self.assertTrue(res.errors)
        self.assertIn("nested too deeply", res.errors[0].message)

    def test_long_flat_expression(self):
        src = " + ".join(["1"] * 2000)
        self.assertTrue(compile_source(src).ok)


if __name__ == "__main__":
    unittest.main()
