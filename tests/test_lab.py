"""Grammar Lab: FIRST/FOLLOW, LL(1), shift-reduce, backtracking and ambiguity checked against
the worked examples in the lecture slides."""
import unittest

from compiler.grammar_lab import (
    PRESETS, all_parse_trees, analyze, backtrack_parse, build_ll1, build_slr, eliminate_left_recursion,
    first_follow, has_left_recursion, left_factor, parse_grammar, predictive_parse, slr_parse,
    tokenize_input,
)


def ff(text, mode="auto", clean=True):
    g, _ = parse_grammar(text, mode)
    if clean:
        g, _ = eliminate_left_recursion(g)
        g, _ = left_factor(g)
    return g, first_follow(g)


class FirstFollowTests(unittest.TestCase):
    def test_lecture9_slide13_and_19(self):
        g, f = ff("S -> a B D h\nB -> c C\nC -> b C | ε\nD -> E F\nE -> g | ε\nF -> f | ε")
        self.assertEqual(f.first["S"], {"a"})
        self.assertEqual(f.first["C"], {"b", "ε"})
        self.assertEqual(f.first["D"], {"g", "f", "ε"})
        self.assertEqual(f.follow["S"], {"$"})
        self.assertEqual(f.follow["B"], {"g", "f", "h"})
        self.assertEqual(f.follow["C"], {"g", "f", "h"})
        self.assertEqual(f.follow["D"], {"h"})
        self.assertEqual(f.follow["E"], {"f", "h"})
        self.assertEqual(f.follow["F"], {"h"})

    def test_letters_mode_gives_same_answer(self):
        g, f = ff("S → aBDh\nB → cC\nC → bC / ∈\nD → EF\nE → g / ∈\nF → f / ∈")
        self.assertEqual(f.follow["B"], {"g", "f", "h"})

    def test_lecture9_slide20_left_recursion_first(self):
        g, f = ff("S -> A\nA -> a B | A d\nB -> b\nC -> g")
        self.assertEqual(f.first["A'"], {"d", "ε"})
        self.assertEqual(f.follow["B"], {"d", "$"})
        self.assertEqual(f.follow["A'"], {"$"})

    def test_lecture9_slide24_table(self):
        g, f = ff("E -> T E'\nE' -> + T E' | ε\nT -> F T'\nT' -> * F T' | ε\nF -> id | ( E )")
        self.assertEqual(f.first["E"], {"id", "("})
        self.assertEqual(f.follow["E"], {"$", ")"})
        self.assertEqual(f.follow["T"], {"+", "$", ")"})
        self.assertEqual(f.follow["F"], {"*", "+", "$", ")"})


class TransformTests(unittest.TestCase):
    def test_immediate_left_recursion(self):
        g, _ = parse_grammar("E -> E + T | T\nT -> id")
        self.assertTrue(has_left_recursion(g))
        new, _ = eliminate_left_recursion(g)
        self.assertEqual(new.rules["E"], [("T", "E'")])
        self.assertEqual(new.rules["E'"], [("+", "T", "E'"), ()])
        self.assertFalse(has_left_recursion(new))

    def test_indirect_left_recursion(self):
        g, _ = parse_grammar("S -> A a | b\nA -> S c | d")
        self.assertTrue(has_left_recursion(g))
        new, _ = eliminate_left_recursion(g)
        self.assertFalse(has_left_recursion(new))

    def test_left_factoring(self):
        g, _ = parse_grammar("A -> a b c | a b d | e")
        new, _ = left_factor(g)
        self.assertIn(("a", "b", "A'"), new.rules["A"])
        self.assertEqual(sorted(new.rules["A'"]), [("c",), ("d",)])

    def test_slash_is_division_in_word_mode(self):
        g, mode = parse_grammar("T -> T * F | T / F | F\nF -> id")
        self.assertEqual(mode, "words")
        self.assertIn(("T", "/", "F"), g.rules["T"])


class ParserTests(unittest.TestCase):
    def test_predictive_accepts_and_rejects(self):
        g, f = ff("E -> T E'\nE' -> + T E' | ε\nT -> F T'\nT' -> * F T' | ε\nF -> id | ( E )")
        tbl = build_ll1(g, f)
        self.assertTrue(tbl.is_ll1)
        ok = predictive_parse(g, tbl, "id + id * id".split())
        self.assertTrue(ok.accepted)
        self.assertEqual(ok.rows[0].stack, "E $")
        self.assertFalse(predictive_parse(g, tbl, "id + + id".split()).accepted)

    def test_ambiguous_grammar_is_not_ll1_or_slr(self):
        g, f = ff("E -> E + E | E * E | a")
        self.assertFalse(build_ll1(g, f).is_ll1)
        g2, _ = parse_grammar("E -> E + E | E * E | a")
        self.assertTrue(build_slr(g2, first_follow(g2)).conflicts)

    def test_slr_shift_reduce_lecture6(self):
        g, _ = parse_grammar("S -> ( L ) | a\nL -> L , S | S")
        slr = build_slr(g, first_follow(g))
        self.assertFalse(slr.conflicts)
        res = slr_parse(g, slr, "( a , ( a , a ) )".split())
        self.assertTrue(res.accepted)
        self.assertEqual(res.rows[0].action, "shift '(', go to state 2")
        self.assertFalse(slr_parse(g, slr, "( a , a".split()).accepted)

    def test_backtracking_lecture8_table(self):
        g, _ = parse_grammar("S -> b a b | b A\nA -> d | c A")
        res = backtrack_parse(g, ["b", "c", "d"])
        self.assertTrue(res.accepted)
        self.assertEqual(res.backtracks, 2)
        self.assertEqual(len(res.rows), 14)
        self.assertTrue(res.rows[2][3].startswith("Mismatch"))

    def test_backtracking_survives_left_recursion(self):
        g, _ = parse_grammar("E -> E + T | T\nT -> id")
        res = backtrack_parse(g, ["id"])
        self.assertTrue(any("LEFT RECURSION" in r[3] for r in res.rows))

    def test_ambiguity_counts_trees(self):
        g, _ = parse_grammar("E -> E + E | E * E | id")
        trees, _ = all_parse_trees(g, "id + id * id".split())
        self.assertEqual(len(trees), 2)
        g2, _ = parse_grammar("E -> E + T | T\nT -> T * F | F\nF -> id")
        trees2, _ = all_parse_trees(g2, "id + id * id".split())
        self.assertEqual(len(trees2), 1)


class AnalyzeTests(unittest.TestCase):
    def test_every_preset_runs(self):
        for name, (text, sentence, mode) in PRESETS.items():
            res = analyze(text, sentence, mode)
            self.assertEqual(len(res.sections), 8, name)

    def test_input_tokenizer(self):
        self.assertEqual(tokenize_input("(id+id)", "words"), ["(", "id", "+", "id", ")"])
        self.assertEqual(tokenize_input("a b c", "chars"), ["a", "b", "c"])


if __name__ == "__main__":
    unittest.main()
