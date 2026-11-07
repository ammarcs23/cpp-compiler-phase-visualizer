import unittest

from compiler.lexer import Lexer
from compiler.tokens import TokenType as T


def lex(src):
    return Lexer(src).tokenize()


def types(src):
    return [t.type for t in lex(src).tokens]


class LexerTests(unittest.TestCase):
    def test_empty_input_gives_only_eof(self):
        self.assertEqual(types(""), [T.EOF])
        self.assertEqual(types("  \n\t "), [T.EOF])

    def test_four_operators_and_parens(self):
        self.assertEqual(
            types("+ - * / ( )"),
            [T.PLUS, T.MINUS, T.STAR, T.SLASH, T.LPAREN, T.RPAREN, T.EOF],
        )

    def test_simple_expression(self):
        self.assertEqual(
            types("2+3*4"), [T.INT, T.PLUS, T.INT, T.STAR, T.INT, T.EOF]
        )

    def test_number_values(self):
        toks = lex("42 3.14 .5 10. 1e3 2E-2").tokens
        self.assertEqual([t.type for t in toks[:-1]], [T.INT] + [T.FLOAT] * 5)
        self.assertEqual(
            [t.value for t in toks[:-1]], [42, 3.14, 0.5, 10.0, 1000.0, 0.02]
        )

    def test_positions_across_lines(self):
        toks = lex("1 +\n  2").tokens
        self.assertEqual((toks[0].line, toks[0].col), (1, 1))
        self.assertEqual((toks[1].line, toks[1].col), (1, 3))
        self.assertEqual((toks[2].line, toks[2].col), (2, 3))

    def test_comments_are_skipped_and_counted(self):
        res = lex("1 /* a\nb */ + 2 // tail\n")
        self.assertEqual([t.type for t in res.tokens], [T.INT, T.PLUS, T.INT, T.EOF])
        self.assertEqual(res.comments_skipped, 2)
        self.assertFalse(res.errors)

    def test_division_is_not_a_comment(self):
        self.assertEqual(types("6/3"), [T.INT, T.SLASH, T.INT, T.EOF])

    def test_unexpected_character(self):
        res = lex("3 $ 4")
        self.assertEqual(len(res.errors), 1)
        self.assertEqual((res.errors[0].line, res.errors[0].col), (1, 3))
        self.assertIn(T.ERROR, [t.type for t in res.tokens])

    def test_scanning_continues_after_error(self):
        res = lex("1 @ 2 # 3")
        self.assertEqual(len(res.errors), 2)
        self.assertEqual(sum(t.type == T.INT for t in res.tokens), 3)

    def test_malformed_numbers(self):
        for src in ("1.2.3", "12abc", "5.e", "1..2"):
            res = lex(src)
            self.assertEqual(len(res.errors), 1, src)
            self.assertIn("Malformed", res.errors[0].message)

    def test_unterminated_block_comment(self):
        res = lex("1 + /* oops")
        self.assertEqual(len(res.errors), 1)
        self.assertIn("Unterminated", res.errors[0].message)

    def test_huge_integer_does_not_crash(self):
        res = lex("9" * 5000)
        self.assertEqual(len(res.errors), 1)

    def test_stats(self):
        res = lex("1\n2\n3")
        self.assertEqual(res.line_count, 3)
        self.assertEqual(res.char_count, 5)


if __name__ == "__main__":
    unittest.main()
