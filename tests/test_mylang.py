"""AJLang: its own compiler (scanner, parser, trees, checks, three-address code) and the shared back end."""
import unittest

from compiler.grammar_lab import PRESETS, analyze
from compiler.machine import simulate
from compiler.mylang import (EXAMPLES, GRAMMAR, GRAMMAR_SENTENCE, RULES, compile_aj, scan, to_cpp)
from compiler.pipeline import compile_source
from tests.tac_vm import run


def build(src):
    r = compile_aj(src)
    assert r.ok, [str(p) for p in r.problems]
    return r


def output(src, inputs=()):
    return "".join(run(build(src).icg, list(inputs))).split()


def cpp_output(src, inputs=()):
    """Oracle: the same program as C++, through the C++ compiler."""
    c = compile_source(to_cpp(build(src).ast))
    assert c.ok, [str(e) for e in c.errors]
    return "".join(run(c.icg, list(inputs))).split()


PROGRAMS = [("Hello: show a sum", []), ("Countdown (while)", []), ("Bigger of two (if / else, ask)", [3, 9]),
            ("Bigger of two (if / else, ask)", [8, 2]), ("Sum of 1 to n", [10]), ("Factorial", [5]),
            ("Optimizer demo (folding, dead code)", [7])]


class AJLangTests(unittest.TestCase):
    def test_six_rules(self):
        self.assertEqual(len(RULES), 6)

    def test_grammar_is_ll1_and_accepts_the_sentence(self):
        r = analyze(GRAMMAR, GRAMMAR_SENTENCE, "words")
        self.assertIn("LL(1): yes", r.summary)
        self.assertIn("Predictive parse: accepted", r.summary)
        self.assertTrue(any(n.startswith("Own language") for n in PRESETS))

    def test_programs_run(self):
        self.assertEqual(output(EXAMPLES["Hello: show a sum"]), ["16"])
        self.assertEqual(output(EXAMPLES["Countdown (while)"]), ["5", "4", "3", "2", "1"])
        self.assertEqual(output(EXAMPLES["Bigger of two (if / else, ask)"], [3, 9]), ["9"])
        self.assertEqual(output(EXAMPLES["Bigger of two (if / else, ask)"], [8, 2]), ["8"])
        self.assertEqual(output(EXAMPLES["Sum of 1 to n"], [10]), ["55"])
        self.assertEqual(output(EXAMPLES["Factorial"], [5]), ["120"])

    def test_own_compiler_matches_the_cpp_route(self):
        for name, ins in PROGRAMS:
            self.assertEqual(output(EXAMPLES[name], ins), cpp_output(EXAMPLES[name], ins), name)

    def test_optimized_code_and_assembly_give_the_same_output(self):
        for name, ins in PROGRAMS:
            r = build(EXAMPLES[name])
            want = run(r.icg, list(ins))
            self.assertEqual(run(r.opt.after, list(ins)), want, name)
            self.assertIsNotNone(r.codegen, name)
            self.assertEqual(simulate(r.codegen.program, list(ins)).output, want, name)

    def test_optimizer_really_works_on_ajlang_code(self):
        r = build(EXAMPLES["Optimizer demo (folding, dead code)"])
        self.assertLess(len(r.opt.after.instrs), len(r.icg.instrs))

    def test_dead_code_option(self):
        src = EXAMPLES["Dead code: unused variables"]
        on, off, none = compile_aj(src), compile_aj(src, dead_code=False), compile_aj(src, optimize_on=False)
        self.assertLess(len(on.opt.after.instrs), len(off.opt.after.instrs))
        self.assertEqual(len(none.opt.after.instrs), len(none.icg.instrs))
        for r in (on, off, none):
            self.assertEqual(run(r.opt.after, []), ["5", "\n"])

    def test_text_with_show(self):
        src = 'let a = 4;\nif (a > 2) {\n    show "a is greater";\n}\nshow a;\n'
        r = build(src)
        self.assertEqual(run(r.icg, []), ["a is greater", "\n", "4", "\n"])
        self.assertEqual(simulate(r.codegen.program, []).output, run(r.icg, []))
        self.assertEqual(output(src), cpp_output(src))
        self.assertIn("not closed", compile_aj('show "abc;').errors[0].message)
        self.assertEqual(compile_aj('show 1 + "x";').errors[0].phase, "syntax")

    def test_brackets_around_a_condition(self):
        self.assertEqual(output("let a = 4;\nif(a>2)\n{\n show a;\n}"), ["4"])
        self.assertEqual(output("let a = 1;\nwhile (a < 3) { a = a + 1; }\nshow a;"), ["3"])
        self.assertEqual(output("let a = 1;\nif (a + 1) > 1 { show 7; }"), ["7"])

    def test_do_while_and_for(self):
        self.assertEqual(output(EXAMPLES["Do-while loop"]), ["1", "2", "4", "8", "16", "32", "64"])
        self.assertEqual(output("do { show 1; } while 0 > 1;"), ["1"])          # runs once, then tests
        self.assertEqual(output(EXAMPLES["For loop: table of 7"]), [str(7 * i) for i in range(1, 11)])
        self.assertEqual(output("for (let i = 0; i < 3; i = i + 1) { show i; }"), ["0", "1", "2"])
        self.assertEqual(output("for let i = 0; i < 2; i = i + 1 { for let j = 0; j < 2; j = j + 1 { show i * 10 + j; } }"),
                         ["0", "1", "10", "11"])
        self.assertEqual(output("let i = 0;\nfor i = 3; i < 5; i = i + 1 { show i; }\nshow i;"), ["3", "4", "5"])
        self.assertIn("not visible", compile_aj("for let i = 0; i < 2; i = i + 1 { }\nshow i;").errors[0].message)
        for src in (EXAMPLES["Do-while loop"], EXAMPLES["For loop: table of 7"]):
            self.assertEqual(output(src), cpp_output(src))

    def test_text_variables(self):
        src = 'let s = "a";\nlet t = s;\nshow t;\ns = "b";\nshow s;\nshow t;'
        self.assertEqual(output(src), ["a", "b", "a"])
        self.assertEqual(output(src), cpp_output(src))
        r = build(src)
        self.assertEqual({x.name: x.type for x in r.symbols}, {"s": "text", "t": "text"})
        self.assertEqual(r.icg.types["main:s"], "string")
        self.assertEqual(simulate(r.codegen.program, []).output, run(r.icg, []))
        self.assertEqual(output(EXAMPLES["Text variables"]), ["hello", "Ammar", "Dr.", "Shafina"])

    def test_type_errors(self):
        for src, word in (('let s = "a";\ns = 5;', "holds text"), ('let n = 1;\nn = "a";', "holds int"),
                          ('let s = "a";\nshow s + 1;', "numbers only"), ('let s = "a";\nif s > 1 { show 1; }', "compare"),
                          ('let s = "a";\nask s;', "reads a number"),
                          ('let s = "a";\nif 1 < 2 { let s = 5; }', "already declared")):
            r = compile_aj(src)
            self.assertTrue(r.errors and word in r.errors[0].message, (src, [str(e) for e in r.errors]))

    def test_let_without_value_then_ask(self):
        src = "let a;\nask a;\nlet b = 6;\nshow a + b * 2;\n"
        self.assertEqual(output(src, [4]), ["16"])
        self.assertEqual(output(src, [4]), cpp_output(src, [4]))
        self.assertEqual(output("let a;\nshow a;"), ["0"])
        self.assertIn("already declared", compile_aj("let a;\nlet a = 2;").errors[0].message)

    def test_no_cpp_text_in_the_result(self):
        r = build(EXAMPLES["Sum of 1 to n"])
        self.assertFalse(hasattr(r, "cpp"))
        self.assertEqual(r.icg.instrs[0].op, "func")

    def test_precedence_and_brackets(self):
        self.assertEqual(output("show 2 + 3 * 4;"), ["14"])
        self.assertEqual(output("show (2 + 3) * 4;"), ["20"])
        self.assertEqual(output("show 7 % 4 + 10 / 2;"), ["8"])
        self.assertEqual(output("show 10 - 4 - 3;"), ["3"])

    def test_trees_and_symbols(self):
        r = build("let a = 1;\nask b;\nif a < b { show a; }\n")
        self.assertEqual(r.parse_tree.label, "Program")
        self.assertEqual(r.ast.label, "Program")
        self.assertEqual([c.type for c in r.ast.children], ["Let", "Ask", "If"])
        syms = {s.name: s for s in r.symbols}
        self.assertEqual(syms["a"].how, "let")
        self.assertEqual(syms["b"].how, "ask")
        self.assertEqual(syms["a"].uses, 2)

    def test_block_scope(self):
        self.assertEqual(output("let a = 1;\nif a > 0 { let t = 5; show t; }\nif a > 0 { let t = 6; show t; }"), ["5", "6"])
        r = compile_aj(EXAMPLES["Error: name used outside its block"])
        self.assertIn("inside a block", r.errors[0].message)

    def test_every_example_is_checked_the_expected_way(self):
        for name, src in EXAMPLES.items():
            self.assertEqual(compile_aj(src).ok, not name.startswith("Error"), name)

    def test_errors(self):
        r = compile_aj("let a = 1;\nshow a + b;\n")
        self.assertEqual(r.errors[0].phase, "semantic")
        self.assertEqual((r.errors[0].line, r.errors[0].col), (2, 10))
        self.assertEqual(r.status["icg"], "skipped")
        r = compile_aj("let a = 1\nshow a;\n")
        self.assertEqual(r.errors[0].phase, "syntax")
        self.assertEqual(r.errors[0].line, 1)
        r = compile_aj("let a = 1;\nlet a = 2;\n")
        self.assertIn("already declared", r.errors[0].message)
        r = compile_aj("let a = 5 $ 2;")
        self.assertEqual(r.errors[0].phase, "lexical")
        r = compile_aj("while 1 { show 1; }")
        self.assertIn("comparison", r.errors[0].message)
        r = compile_aj("if 1 < 2 { show 1;")
        self.assertIn("'}'", r.errors[0].message)
        r = compile_aj("show 1; }")
        self.assertIn("matching", r.errors[0].message)
        r = compile_aj("let a = a + 1;")
        self.assertIn("before it is declared", r.errors[0].message)
        r = compile_aj("show 4 / 0;")
        self.assertIn("division by zero", r.errors[0].message)

    def test_did_you_mean_and_case(self):
        r = compile_aj("let a = 1;\nshow A;\n")
        self.assertIn("Did you mean 'a'", r.errors[0].message)
        r = compile_aj("let total = 1;\nshow totl;\n")
        self.assertIn("Did you mean 'total'", r.errors[0].message)

    def test_syntax_error_recovery_reports_several(self):
        r = compile_aj("let a = ;\nshow ;\nshow 1;\n")
        self.assertGreaterEqual(len(r.errors), 2)

    def test_unused_variable_is_only_a_warning(self):
        r = compile_aj("let a = 1;\n")
        self.assertTrue(r.ok)
        self.assertEqual(len(r.warnings), 1)

    def test_comments_and_c_plus_plus_names(self):
        self.assertEqual(output("# note\nlet int = 3; # trailing\nshow int;"), ["3"])

    def test_scan_positions(self):
        toks, errs = scan("let x = 12;")
        self.assertEqual([t.text for t in toks[:-1]], ["let", "x", "=", "12", ";"])
        self.assertEqual(toks[3].col, 9)
        self.assertFalse(errs)


if __name__ == "__main__":
    unittest.main()