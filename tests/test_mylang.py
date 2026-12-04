"""AJLang: the scanner, parser, checks and the translation to C++ (and that the result really runs)."""
import unittest

from compiler.grammar_lab import PRESETS, analyze
from compiler.mylang import EXAMPLES, GRAMMAR, GRAMMAR_SENTENCE, RULES, scan, translate
from compiler.pipeline import compile_source
from tests.tac_vm import run


def output(src, inputs=()):
    r = translate(src)
    assert r.ok, [str(p) for p in r.problems]
    c = compile_source(r.cpp)
    assert c.ok, [str(e) for e in c.errors]
    return "".join(run(c.icg, list(inputs))).split()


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

    def test_precedence_and_brackets(self):
        self.assertEqual(output("show 2 + 3 * 4;"), ["14"])
        self.assertEqual(output("show (2 + 3) * 4;"), ["20"])
        self.assertEqual(output("show 7 % 4 + 10 / 2;"), ["8"])

    def test_every_example_is_checked_the_expected_way(self):
        for name, src in EXAMPLES.items():
            res = translate(src)
            self.assertEqual(res.ok, not name.startswith("Error"), name)

    def test_errors(self):
        r = translate("let a = 1;\nshow a + b;\n")
        self.assertEqual(r.problems[0].phase, "semantic")
        self.assertEqual((r.problems[0].line, r.problems[0].col), (2, 10))
        r = translate("let a = 1\nshow a;\n")
        self.assertEqual(r.problems[0].phase, "syntax")
        self.assertEqual(r.problems[0].line, 1)
        r = translate("let a = 1;\nlet a = 2;\n")
        self.assertIn("already declared", r.problems[0].message)
        r = translate("let a = 5 $ 2;")
        self.assertEqual(r.problems[0].phase, "lexical")
        r = translate("while 1 { show 1; }")
        self.assertIn("comparison", r.problems[0].message)
        r = translate("if 1 < 2 { show 1;")
        self.assertIn("'}'", r.problems[0].message)
        r = translate("show 1; }")
        self.assertIn("matching", r.problems[0].message)

    def test_comments_and_c_plus_plus_names(self):
        self.assertEqual(output("# note\nlet int = 3; # trailing\nshow int;"), ["3"])

    def test_scan_positions(self):
        toks, errs = scan("let x = 12;")
        self.assertEqual([t.text for t in toks[:-1]], ["let", "x", "=", "12", ";"])
        self.assertEqual(toks[3].col, 9)
        self.assertFalse(errs)


if __name__ == "__main__":
    unittest.main()