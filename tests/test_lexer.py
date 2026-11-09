import unittest

from compiler.lexer import Lexer
from compiler.tokens import TokenType as T

PROGRAM = """#include <iostream>
using namespace std;
int main()
{
    int a = 5, b = 10;
    cout << a + b << endl;
    return 0;
}
"""


def lex(src):
    return Lexer(src).tokenize()


def types(src):
    return [t.type for t in lex(src).tokens]


class LexerTests(unittest.TestCase):
    def test_empty_input_gives_only_eof(self):
        self.assertEqual(types(""), [T.EOF])
        self.assertEqual(types("  \n\t "), [T.EOF])

    def test_include_directive(self):
        res = lex("#include <iostream>")
        self.assertEqual([t.type for t in res.tokens], [T.PREPROCESSOR, T.HEADER_NAME, T.EOF])
        self.assertEqual(res.tokens[1].value, "iostream")
        self.assertFalse(res.diagnostics)

    def test_include_without_space_and_quotes(self):
        self.assertEqual(types("#include<vector>")[:2], [T.PREPROCESSOR, T.HEADER_NAME])
        res = lex('#include "my.h"')
        self.assertEqual(res.tokens[1].value, "my.h")
        self.assertFalse(res.diagnostics)  # user headers are not checked

    def test_unknown_header_is_only_a_warning_with_suggestion(self):
        res = lex("#include<isotream>\nint x;")
        self.assertFalse(res.errors)
        self.assertEqual(len(res.warnings), 1)
        self.assertIn("iostream", res.warnings[0].message)
        self.assertEqual((res.warnings[0].line, res.warnings[0].col), (1, 9))

    def test_header_suggestions(self):
        from compiler.lexer import suggest_header

        self.assertEqual(suggest_header("isotream"), "iostream")
        self.assertEqual(suggest_header("iostrem"), "iostream")
        self.assertEqual(suggest_header("vectr"), "vector")
        self.assertEqual(suggest_header("totally_unrelated_name"), None)

    def test_bad_directives(self):
        self.assertIn("Unsupported", lex("#define X 1\nint a;").errors[0].message)
        self.assertEqual(sum(t.type == T.KEYWORD for t in lex("#define X 1\nint a;").tokens), 1)
        self.assertIn("Unterminated header", lex("#include <iostream\n").errors[0].message)
        self.assertIn("Expected <header>", lex("#include\n").errors[0].message)
        self.assertTrue(lex("int a; #include <x>").errors)  # not at line start

    def test_keywords_vs_identifiers(self):
        res = lex("int count while whilex _x1")
        self.assertEqual(
            [t.type for t in res.tokens],
            [T.KEYWORD, T.IDENTIFIER, T.KEYWORD, T.IDENTIFIER, T.IDENTIFIER, T.EOF],
        )

    def test_operators_longest_match(self):
        self.assertEqual(
            types("<< >> <= >= == != && || ++ -- += :: ->"),
            [T.LSHIFT, T.RSHIFT, T.LE, T.GE, T.EQ, T.NEQ, T.AND, T.OR, T.INC, T.DEC,
             T.PLUS_ASSIGN, T.SCOPE, T.ARROW, T.EOF],
        )
        self.assertEqual(types("a<b"), [T.IDENTIFIER, T.LT, T.IDENTIFIER, T.EOF])

    def test_number_values(self):
        toks = lex("42 3.14 .5 10. 1e3 2E-2 0x1F 017 7u 9L 2.5f").tokens[:-1]
        self.assertEqual(
            [t.type for t in toks], [T.INT_LITERAL] + [T.FLOAT_LITERAL] * 5 + [T.INT_LITERAL] * 4 + [T.FLOAT_LITERAL]
        )
        self.assertEqual([t.value for t in toks], [42, 3.14, 0.5, 10.0, 1000.0, 0.02, 31, 15, 7, 9, 2.5])

    def test_string_and_char_literals(self):
        res = lex(r'''"Hello, World!\n" "a \"q\" b" 'x' '\n' ''')
        self.assertFalse(res.errors)
        kinds = [t.type for t in res.tokens]
        self.assertEqual(kinds, [T.STRING_LITERAL, T.STRING_LITERAL, T.CHAR_LITERAL, T.CHAR_LITERAL, T.EOF])
        self.assertEqual(res.tokens[0].value, r"Hello, World!\n")

    def test_string_with_comment_markers_inside(self):
        res = lex('"// not a comment /* nor this */"')
        self.assertEqual([t.type for t in res.tokens], [T.STRING_LITERAL, T.EOF])
        self.assertEqual(res.comments_skipped, 0)

    def test_literal_errors(self):
        self.assertIn("Unterminated string", lex('cout << "oops;\nint a;').errors[0].message)
        self.assertIn("Unterminated character", lex("char c = 'a").errors[0].message)
        self.assertIn("Empty character", lex("char c = '';").errors[0].message)
        self.assertIn("Invalid character literal", lex("char c = 'ab';").errors[0].message)

    def test_positions_across_lines(self):
        toks = lex("int a;\n  a = 2;").tokens
        a2 = [t for t in toks if t.lexeme == "a"][1]
        self.assertEqual((a2.line, a2.col), (2, 3))

    def test_comments_are_skipped_and_counted(self):
        res = lex("int /* a\nb */ x; // tail\n")
        self.assertEqual([t.type for t in res.tokens], [T.KEYWORD, T.IDENTIFIER, T.SEMICOLON, T.EOF])
        self.assertEqual(res.comments_skipped, 2)

    def test_division_is_not_a_comment(self):
        self.assertEqual(types("6/3"), [T.INT_LITERAL, T.SLASH, T.INT_LITERAL, T.EOF])

    def test_unexpected_character_and_recovery(self):
        res = lex("int a @ b # c $;")
        self.assertEqual(len(res.errors), 3)
        self.assertEqual(sum(t.type == T.IDENTIFIER for t in res.tokens), 3)

    def test_malformed_numbers(self):
        for src in ("1.2.3", "12abc", "5.e", "1..2", "0xZ", "089", "1f"):
            res = lex(src)
            self.assertEqual(len(res.errors), 1, src)

    def test_unterminated_block_comment(self):
        self.assertIn("Unterminated block", lex("int /* oops").errors[0].message)

    def test_huge_integer_does_not_crash(self):
        self.assertEqual(len(lex("9" * 5000).errors), 1)

    def test_stats(self):
        res = lex("a\nb\nc")
        self.assertEqual((res.line_count, res.char_count), (3, 5))


class SymbolTableTests(unittest.TestCase):
    def test_identifiers_are_installed_once(self):
        res = lex(PROGRAM)
        names = [s.name for s in res.symbols]
        self.assertEqual(names, ["std", "main", "a", "b", "cout", "endl"])
        a = res.symbols.get("a")
        self.assertEqual(a.index, 3)
        self.assertEqual(a.first_line, 5)
        self.assertEqual(len(a.occurrences), 2)  # declared once, used once
        self.assertEqual(a.lines, [5, 6])

    def test_tokens_point_to_their_symbol(self):
        res = lex(PROGRAM)
        ids = [t for t in res.tokens if t.type == T.IDENTIFIER]
        self.assertTrue(all(t.symbol is not None for t in ids))
        for t in ids:
            self.assertEqual(res.symbols.get(t.lexeme).index, t.symbol)

    def test_keywords_are_not_in_the_table(self):
        res = lex(PROGRAM)
        self.assertIsNone(res.symbols.get("int"))
        self.assertIsNone(res.symbols.get("return"))

    def test_library_names_are_flagged(self):
        res = lex(PROGRAM)
        self.assertTrue(res.symbols.get("cout").library)
        self.assertFalse(res.symbols.get("main").library)
        self.assertEqual(res.symbols.get("cout").category, "std library name")


if __name__ == "__main__":
    unittest.main()
