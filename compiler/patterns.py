"""Token classes with their patterns (Lecture 3: token, pattern, lexeme).

A *token* is a class of words, a *pattern* is the rule (a regular expression)
that describes every lexeme of that class, and a *lexeme* is one actual piece
of source text that matched. `pattern_rows` joins this table with the lexemes
that really appeared in the program.
"""
from __future__ import annotations

from dataclasses import dataclass

from .tokens import Token, TokenType as T


@dataclass(frozen=True)
class PatternRow:
    token: str
    pattern: str
    description: str
    seen: list[str]  # distinct lexemes found in the program (empty = none)
    count: int


# (display name, token types, regular expression, plain-English description)
_CLASSES: tuple[tuple[str, tuple[T, ...], str, str], ...] = (
    ("KEYWORD", (T.KEYWORD,), "int | float | return | if | while | for | ...",
     "A reserved word. Found by looking the word up in the keyword table."),
    ("IDENTIFIER", (T.IDENTIFIER,), "letter (letter | digit)*",
     "A letter or '_' followed by letters, digits or '_' (and not a keyword)."),
    ("INT_LITERAL", (T.INT_LITERAL,), "digit+ | 0[xX] hexdigit+",
     "A whole number: decimal, octal (leading 0) or hexadecimal."),
    ("FLOAT_LITERAL", (T.FLOAT_LITERAL,), "digit+ . digit* ( [eE] [+-]? digit+ )?",
     "A number with a fraction and/or an exponent, e.g. 3.14, .5, 1e3."),
    ("STRING_LITERAL", (T.STRING_LITERAL,), '" ( any char except " and newline )* "',
     "Text between double quotes."),
    ("CHAR_LITERAL", (T.CHAR_LITERAL,), "' ( one char | escape ) '",
     "One character between single quotes."),
    ("PREPROCESSOR", (T.PREPROCESSOR,), "# include",
     "A directive that starts a line."),
    ("HEADER_NAME", (T.HEADER_NAME,), "< name > | \" name \"",
     "The file named after #include."),
    ("ARITHMETIC", (T.PLUS, T.MINUS, T.STAR, T.SLASH, T.PERCENT), "+ | - | * | / | %",
     "Arithmetic operators."),
    ("ASSIGNMENT", (T.ASSIGN, T.PLUS_ASSIGN, T.MINUS_ASSIGN, T.STAR_ASSIGN, T.SLASH_ASSIGN,
                    T.PERCENT_ASSIGN), "= | += | -= | *= | /= | %=", "Assignment operators."),
    ("RELATIONAL", (T.EQ, T.NEQ, T.LT, T.GT, T.LE, T.GE), "== | != | < | <= | > | >=",
     "Comparison operators. Needs one character of lookahead (< or <=?)."),
    ("LOGICAL", (T.AND, T.OR, T.NOT), "&& | || | !", "Logical operators."),
    ("STREAM / SHIFT", (T.LSHIFT, T.RSHIFT), "<< | >>", "Shift operators; also cout << and cin >>."),
    ("INC / DEC", (T.INC, T.DEC), "++ | --", "Increment and decrement."),
    ("SCOPE / MEMBER", (T.SCOPE, T.DOT, T.ARROW, T.QUESTION, T.COLON), ":: | . | -> | ? | :",
     "Scope resolution and other operators."),
    ("BITWISE", (T.AMP, T.PIPE, T.CARET, T.TILDE), "& | | | ^ | ~", "Bitwise operators."),
    ("PUNCTUATION", (T.COMMA, T.SEMICOLON, T.LPAREN, T.RPAREN, T.LBRACE, T.RBRACE,
                     T.LBRACKET, T.RBRACKET), ", | ; | ( | ) | { | } | [ | ]", "Separators and brackets."),
)

EXTRA_NOTES = (
    "WHITESPACE      ( blank | tab | newline )+      removed, never reaches the parser",
    "COMMENT          // ... end of line   |   /* ... */      removed, never reaches the parser",
)


def pattern_rows(tokens: list[Token]) -> list[PatternRow]:
    rows: list[PatternRow] = []
    for name, types, regex, desc in _CLASSES:
        seen: list[str] = []
        count = 0
        for tok in tokens:
            if tok.type in types:
                count += 1
                if tok.lexeme not in seen:
                    seen.append(tok.lexeme)
        rows.append(PatternRow(name, regex, desc, seen, count))
    return rows


# --- Lecture 5: "Recognition of relational operators" as a transition table -------------
# state, input, next state, what the scanner does
RELOP_DFA: tuple[tuple[str, str, str, str], ...] = (
    ("0 (start)", "<", "1", "read '<', look at the next character"),
    ("0 (start)", ">", "2", "read '>', look at the next character"),
    ("0 (start)", "=", "3", "read '=', look at the next character"),
    ("0 (start)", "!", "4", "read '!', look at the next character"),
    ("1", "=", "5", "accept LE  '<='"),
    ("1", "<", "6", "accept LSHIFT  '<<'"),
    ("1", "other", "7", "accept LT  '<'   and RETRACT one character (push it back)"),
    ("2", "=", "8", "accept GE  '>='"),
    ("2", ">", "9", "accept RSHIFT  '>>'"),
    ("2", "other", "10", "accept GT  '>'   and RETRACT one character"),
    ("3", "=", "11", "accept EQ  '=='"),
    ("3", "other", "12", "accept ASSIGN  '='   and RETRACT one character"),
    ("4", "=", "13", "accept NEQ  '!='"),
    ("4", "other", "14", "accept NOT  '!'   and RETRACT one character"),
)
