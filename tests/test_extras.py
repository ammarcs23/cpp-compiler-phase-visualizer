"""Symbol-table operations, scoped table, macros, error recovery, derivations, patterns."""
import unittest

from compiler import compile_source
from compiler.derivation import derive, derivation_roots
from compiler.lexer import Lexer
from compiler.patterns import pattern_rows
from compiler.precedence import precedence_demo, precedence_rows
from compiler.scopes import build_scope_table


class SymbolOpsTests(unittest.TestCase):
    def test_lookup_then_insert_then_found(self):
        ops = Lexer("int x; x = x + 1;").tokenize().symbols.ops
        self.assertEqual([(o.op, o.name, o.found) for o in ops][:4],
                         [("lookup", "int", True), ("lookup", "x", False), ("insert", "x", False),
                          ("lookup", "x", True)])
        self.assertTrue(ops[0].keyword)

    def test_keyword_does_not_enter_table(self):
        self.assertEqual(len(Lexer("int return while").tokenize().symbols), 0)


class MacroTests(unittest.TestCase):
    def test_object_like_macro(self):
        res = Lexer("#define N 10\nint a = N;").tokenize()
        self.assertEqual([t.lexeme for t in res.tokens if t.type.name == "INT_LITERAL"], ["10"])
        self.assertEqual(res.expansions[0].result, "10")

    def test_function_like_macro_and_nesting(self):
        res = Lexer("#define SQ(x) ((x)*(x))\n#define TWICE(y) SQ(y)+SQ(y)\nint a = TWICE(b+1);").tokenize()
        lex = [t.lexeme for t in res.tokens]
        self.assertEqual(lex.count("b"), 4)
        self.assertFalse(res.errors if hasattr(res, "errors") else [])

    def test_macro_program_compiles(self):
        res = compile_source("#define MAX 5\nint main() { int a = MAX; return a; }")
        self.assertTrue(res.ok, [str(e) for e in res.errors])

    def test_undef_and_wrong_argument_count(self):
        res = Lexer("#define F(a,b) a+b\nint x = F(1);").tokenize()
        self.assertTrue(res.errors)
        res = Lexer("#define A 1\n#undef A\nint x = A;").tokenize()
        self.assertFalse(res.errors)
        self.assertEqual([t.lexeme for t in res.tokens if t.type.name == "IDENTIFIER"], ["x", "A"])


class RecoveryTests(unittest.TestCase):
    def test_lexical_recovery_is_recorded(self):
        res = Lexer("int a = 5 @ 3;").tokenize()
        self.assertEqual(len(res.recoveries), 1)
        self.assertIn("Panic mode", res.recoveries[0].action)

    def test_misspelt_keyword_hint(self):
        res = Lexer("int main() { int a = 1; fi (a == 1) a = 2; }").tokenize()
        self.assertTrue(any("did you mean the keyword 'if'" in w.message for w in res.warnings))

    def test_parser_reports_several_errors(self):
        res = compile_source("int main()\n{\n    int a = 5\n    int b = ;\n    return 0;\n}\n")
        self.assertGreaterEqual(len(res.parse.errors), 2)
        self.assertIsNone(res.parse.parse_tree)
        self.assertTrue(any(e.kind == "recover" for e in res.parse.trace))

    def test_missing_semicolon_does_not_swallow_next_line(self):
        res = compile_source("int main()\n{\n    int a = 5\n    int b = ;\n}\n")
        lines = [e.line for e in res.parse.errors]
        self.assertIn(4, lines)


SCOPES_SRC = """int g = 1;
int add(int a, float b[]);
float fa[2];
int main()
{
    int x, y;
    {
        int z = x + 1;
        double arr[10];
    }
    for (int i = 0; i < 3; i++) { y = i; }
    return add(x, fa);
}
"""


class ScopeTests(unittest.TestCase):
    def setUp(self):
        res = compile_source(SCOPES_SRC)
        self.assertTrue(res.ok, [str(e) for e in res.errors])
        self.table = res.scopes
        self.by_name = {e.name: e for e in self.table.entries}

    def test_levels_and_kinds(self):
        self.assertEqual(self.by_name["g"].level, 1)
        self.assertEqual(self.by_name["x"].level, 2)
        self.assertEqual(self.by_name["z"].level, 3)
        self.assertEqual(self.by_name["add"].kind, "prototype")
        self.assertEqual(self.by_name["add"].params, ["int a", "float b[]"])

    def test_array_bounds_size_and_address(self):
        arr = self.by_name["arr"]
        self.assertEqual((arr.lower, arr.upper, arr.size), (0, 9, 80))
        self.assertEqual((self.by_name["x"].address, self.by_name["y"].address), (0, 4))

    def test_lookup_walks_to_parent_scope(self):
        op = next(o for o in self.table.ops if o.op == "lookup" and o.name == "x" and len(o.searched) > 1)
        self.assertEqual(op.searched[-1], "main()")
        self.assertTrue(op.found)

    def test_undeclared_name_is_reported_as_not_found(self):
        res = compile_source("int main() { zzz = 1; return 0; }")
        op = next(o for o in res.scopes.ops if o.name == "zzz")
        self.assertFalse(op.found)


class DerivationTests(unittest.TestCase):
    def test_left_and_right_end_in_same_string(self):
        res = compile_source("int main() { int a = 1 + 2 * 3; }")
        _, node = derivation_roots(res.parse.parse_tree)[0]
        left, right = derive(node, "left"), derive(node, "right")
        self.assertEqual(left.steps[-1].form, right.steps[-1].form)
        self.assertEqual(len(left.steps), len(right.steps))
        self.assertNotEqual([s.rule for s in left.steps], [s.rule for s in right.steps])


class PatternAndPrecedenceTests(unittest.TestCase):
    def test_pattern_rows_show_seen_lexemes(self):
        rows = {r.token: r for r in pattern_rows(Lexer("int a = 3 >= 2;").tokenize().tokens)}
        self.assertEqual(rows["RELATIONAL"].seen, [">="])
        self.assertEqual(rows["INT_LITERAL"].count, 2)

    def test_precedence_table_comes_from_the_parser(self):
        rows = precedence_rows()
        self.assertEqual(rows[-4].operators.split()[0], "+")
        self.assertEqual(rows[0].associativity, "right to left")

    def test_precedence_demo(self):
        text = precedence_demo("x - 2 * y")
        self.assertIn("2 different parse trees", text)
        self.assertIn("(id - (num * id))", text)


if __name__ == "__main__":
    unittest.main()
