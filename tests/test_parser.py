import unittest

from compiler import compile_source
from compiler.ast_nodes import count_nodes, iter_nodes, sexpr

MINIMAL = """#include <iostream>
using namespace std;
int main()
{
    return 0;
}
"""

FULL = """#include <iostream>
#include <string>
using namespace std;

int square(int n);
const int LIMIT = 3;

int add(int a, int b) { return a + b; }

int main()
{
    int x = 5, y;
    double pi = 3.14;
    string name = "Ali";
    int arr[3] = {1, 2, 3};
    cin >> y;
    for (int i = 0; i < LIMIT; i++) {
        if (i % 2 == 0 && i != 2) cout << i << endl;
        else if (i > 1) { x += i; }
        else x = add(x, y) * 2;
    }
    while (x > 0) x--;
    do { x++; } while (x < 3);
    arr[1] = -x;
    std::cout << "name: " << name << ' ' << (x + y) / 2 << endl;
    return 0;
}
"""


def ok(src):
    res = compile_source(src)
    assert res.syntax_ok, [str(e) for e in res.errors]  # these tests are about syntax only
    return res


def body(src):
    """AST of the statements inside main()."""
    prog = ok(src).parse.ast
    fn = [c for c in prog.children if c.type == "FunctionDef"][0]
    return fn.children[-1].children  # Block -> statements


def expr(text):
    """S-expression of a single expression statement."""
    return sexpr(body(f"int main() {{ {text}; }}")[0])


def first_error(src):
    res = compile_source(src)
    assert res.errors, f"expected an error for {src!r}"
    return res.errors[0]


def in_main(code):
    return first_error(f"int main()\n{{\n{code}\n}}\n")


class ProgramTests(unittest.TestCase):
    def test_minimal_program_structure(self):
        res = ok(MINIMAL)
        ast = res.parse.ast
        self.assertEqual(
            [c.label for c in ast.children],
            ["#include <iostream>", "using namespace std", "function main : int"],
        )
        self.assertEqual(sexpr(ast.children[2]), "(function main : int (Block (return 0)))")
        self.assertEqual(res.parse.parse_tree.label, "translation_unit")

    def test_user_program_with_typo_header_still_compiles(self):
        src = "#include<isotream>\nusing namespace std;\nint main()\n{\nreturn 0;\n}\n"
        res = ok(src)
        self.assertEqual(res.status["lexical"], "warning")
        self.assertEqual(res.status["syntax"], "ok")
        self.assertEqual(len(res.warnings), 1)

    def test_full_program(self):
        res = ok(FULL)
        labels = [c.label for c in res.parse.ast.children]
        self.assertIn("prototype square : int", labels)
        self.assertIn("function add : int", labels)
        self.assertIn("declare const int", labels)

    def test_empty_file_is_a_valid_translation_unit(self):
        self.assertTrue(compile_source("").syntax_ok)

    def test_parse_tree_leaves_are_the_tokens_in_order(self):
        res = ok(FULL)
        leaves = [n.token.lexeme for n in iter_nodes(res.parse.parse_tree) if n.token is not None]
        self.assertEqual(leaves, [t.lexeme for t in res.lex.tokens])

    def test_parse_tree_is_not_bloated(self):
        res = ok(MINIMAL)
        self.assertLess(count_nodes(res.parse.parse_tree), 30)

    def test_function_prototype_and_void_params(self):
        ast = ok("int f(void);\nvoid g(int a, double& b, char c[]) { }\n").parse.ast
        self.assertEqual(ast.children[0].label, "prototype f : int")
        g = ast.children[1]
        self.assertEqual([c.label for c in g.children[:-1]], ["param int a", "param double& b", "param char c[]"])


class StatementTests(unittest.TestCase):
    def test_declarations(self):
        stmts = body("int main() { int a = 1, b, c[4]; const double d = 2.5; string s = \"hi\"; }")
        self.assertEqual(sexpr(stmts[0]), "(declare int (var a 1) var b (var c[ ] (size 4)))")
        self.assertEqual(sexpr(stmts[1]), "(declare const double (var d 2.5))")
        self.assertEqual(sexpr(stmts[2]), '(declare string (var s "hi"))')

    def test_std_string_type_and_array_init(self):
        stmts = body("int main() { std::string s; int a[] = {1, 2}; }")
        self.assertEqual(sexpr(stmts[0]), "(declare string var s)")
        self.assertEqual(sexpr(stmts[1]), "(declare int (var a[ ] ({ } 1 2)))")

    def test_if_else_chain(self):
        s = body("int main() { if (a) x = 1; else if (b) x = 2; else x = 3; }")[0]
        self.assertEqual(
            sexpr(s),
            "(if (condition a) (then (= x 1)) (else (if (condition b) (then (= x 2)) (else (= x 3)))))",
        )

    def test_loops(self):
        stmts = body("int main() { while (i < 3) i++; do { i--; } while (i); for (;;) break; "
                     "for (int j = 0; j < 2; j++) { continue; } }")
        self.assertEqual(sexpr(stmts[0]), "(while (condition (< i 3)) (body (post ++ i)))")
        self.assertEqual(sexpr(stmts[1]), "(do-while (body (Block (post -- i))) (condition i))")
        self.assertEqual(sexpr(stmts[2]), "(for init condition update (body break))")
        self.assertEqual(
            sexpr(stmts[3]),
            "(for (init (declare int (var j 0))) (condition (< j 2)) (update (post ++ j)) "
            "(body (Block continue)))",
        )

    def test_return_forms(self):
        self.assertEqual(sexpr(body("int main() { return 1 + 2; }")[0]), "(return (+ 1 2))")
        self.assertEqual(sexpr(body("void main() { return; }")[0]), "return")

    def test_empty_statement_and_nested_block(self):
        stmts = body("int main() { ; { int a; } }")
        self.assertEqual(len(stmts), 1)
        self.assertEqual(stmts[0].label, "Block")


class ExpressionTests(unittest.TestCase):
    def test_precedence(self):
        self.assertEqual(expr("2 + 3 * 4"), "(+ 2 (* 3 4))")
        self.assertEqual(expr("a || b && c == d < e << f + g * h"),
                         "(|| a (&& b (== c (< d (<< e (+ f (* g h)))))))")

    def test_left_associativity(self):
        self.assertEqual(expr("10 - 4 - 3"), "(- (- 10 4) 3)")
        self.assertEqual(expr("8 / 4 % 3"), "(% (/ 8 4) 3)")

    def test_assignment_is_right_associative(self):
        self.assertEqual(expr("a = b = 3"), "(= a (= b 3))")
        self.assertEqual(expr("a += b * 2"), "(+= a (* b 2))")

    def test_stream_chains(self):
        self.assertEqual(expr('cout << "x" << y << endl'), '(<< (<< (<< cout "x") y) endl)')
        self.assertEqual(expr("cin >> a >> b"), "(>> (>> cin a) b)")
        self.assertEqual(expr("std::cout << 1"), "(<< std::cout 1)")

    def test_unary_and_postfix(self):
        self.assertEqual(expr("-a * +b"), "(* (unary - a) (unary + b))")
        self.assertEqual(expr("!a && --b"), "(&& (unary ! a) (pre -- b))")
        self.assertEqual(expr("i++ + ++j"), "(+ (post ++ i) (pre ++ j))")

    def test_calls_and_indexing(self):
        self.assertEqual(expr("f()"), "(call f)")
        self.assertEqual(expr("f(1, g(2), x + 1)"), "(call f 1 (call g 2) (+ x 1))")
        self.assertEqual(expr("a[i + 1] = b[0]"), "(= ([ ] a (+ i 1)) ([ ] b 0))")
        self.assertEqual(expr("std::max(a, b)"), "(call std::max a b)")

    def test_literals(self):
        self.assertEqual(expr("true && false"), "(&& true false)")
        self.assertEqual(expr("'a' + 2.5f"), "(+ 'a' 2.5f)")

    def test_parentheses_disappear_from_the_ast(self):
        self.assertEqual(expr("(2 + 3) * 4"), "(* (+ 2 3) 4)")
        self.assertEqual(expr("((7))"), "7")


class SyntaxErrorTests(unittest.TestCase):
    def test_missing_semicolon_points_at_end_of_previous_line(self):
        err = in_main("int x = 5\nreturn 0;")
        self.assertIn("Expected ';'", err.message)
        self.assertEqual((err.line, err.col), (3, 10))

    def test_missing_semicolon_same_line(self):
        err = in_main("x = 5 y = 3;")
        self.assertIn("but found 'y'", err.message)

    def test_missing_close_paren(self):
        self.assertIn("')'", in_main("x = (2 + 3 * 4;").message)

    def test_missing_condition_paren(self):
        self.assertIn("'('", in_main("if x > 1) x = 2;").message)

    def test_unmatched_close_paren(self):
        self.assertIn("Unmatched", in_main("x = 2 + 3);").message)

    def test_dangling_operator(self):
        err = in_main("x = 5 + * 3;")
        self.assertIn("'*'", err.message)

    def test_missing_expression_at_semicolon(self):
        self.assertIn("Expected an expression", in_main("x = ;").message)

    def test_missing_closing_brace_reports_the_open_brace(self):
        err = first_error("int main()\n{\n    return 0;\n")
        self.assertIn("never closed", err.message)
        self.assertEqual((err.line, err.col), (2, 1))

    def test_missing_return_type(self):
        self.assertIn("no return type", first_error("main() { }").message)

    def test_missing_variable_name(self):
        self.assertIn("variable name", in_main("int = 5;").message)

    def test_else_without_if(self):
        self.assertIn("'else' without", in_main("else x = 1;").message)

    def test_cannot_assign_to_expression(self):
        self.assertIn("left side", in_main("a + b = 3;").message)
        self.assertIn("left side", in_main("5 = x;").message)

    def test_statement_outside_function(self):
        self.assertIn("Expected a declaration", first_error("int x;\ncout << x;\n").message)

    def test_unsupported_features_are_named(self):
        self.assertIn("'class' is valid C++ but is not supported", first_error("class A { };").message)
        self.assertIn("'switch' is valid C++ but is not supported", in_main("switch (x) { }").message)
        self.assertIn("Pointers", in_main("int* p;").message)
        self.assertIn("Member access '.' is not supported", in_main("s.size();").message)

    def test_using_without_namespace(self):
        self.assertIn("'namespace'", first_error("using std;").message)

    def test_lexical_error_skips_parsing(self):
        res = compile_source("int main() { int a = 3 $ 4; }")
        self.assertIsNone(res.parse)
        self.assertEqual(res.status["lexical"], "error")
        self.assertEqual(res.status["syntax"], "skipped")

    def test_phase_status_on_success(self):
        res = ok(MINIMAL)
        self.assertEqual(res.status["lexical"], "ok")
        self.assertEqual(res.status["syntax"], "ok")
        self.assertEqual(res.status["semantic"], "ok")

    def test_deep_nesting_is_an_error_not_a_crash(self):
        for src in ("int main() { x = " + "(" * 500 + "1" + ")" * 500 + "; }",
                    "int main() " + "{" * 500 + "}" * 500,
                    "int main() { x = " + "-" * 500 + "1; }"):
            res = compile_source(src)
            self.assertTrue(res.errors)
            self.assertIn("nested too deeply", res.errors[0].message)

    def test_long_flat_expression(self):
        src = "int main() { x = " + " + ".join(["1"] * 2000) + "; }"
        self.assertTrue(compile_source(src).syntax_ok)


class TraceTests(unittest.TestCase):
    def test_trace_contains_every_kind_of_step(self):
        trace = ok(MINIMAL).parse.trace
        self.assertEqual({e.kind for e in trace}, {"enter", "rule", "match", "exit"})
        self.assertEqual(trace[0].text, "translation_unit")
        self.assertEqual(trace[0].stack, ("translation_unit",))

    def test_enter_and_exit_are_balanced(self):
        trace = ok(FULL).parse.trace
        self.assertEqual(sum(e.kind == "enter" for e in trace), sum(e.kind == "exit" for e in trace))
        self.assertEqual(trace[-1].kind, "exit")
        self.assertEqual(trace[-1].stack, ("translation_unit",))

    def test_every_token_is_matched_exactly_once_in_order(self):
        res = ok(FULL)
        matched = [res.lex.tokens[e.pos] for e in res.parse.trace if e.kind == "match"]
        self.assertEqual([t.lexeme for t in matched], [t.lexeme for t in res.lex.tokens])

    def test_position_never_goes_backwards(self):
        pos = [e.pos for e in ok(FULL).parse.trace]
        self.assertEqual(pos, sorted(pos))

    def test_error_step_is_logged_then_parser_recovers(self):
        res = compile_source("int main() { x = ; }")
        kinds = [e.kind for e in res.parse.trace]
        self.assertIn("error", kinds)
        self.assertEqual(kinds[kinds.index("error") + 1], "recover")


if __name__ == "__main__":
    unittest.main()
