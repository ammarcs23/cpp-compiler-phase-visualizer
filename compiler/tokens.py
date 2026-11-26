"""Token definitions shared by every phase of the compiler."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Optional, Union


class TokenType(Enum):
    # names and literals
    KEYWORD = auto()
    IDENTIFIER = auto()
    INT_LITERAL = auto()
    FLOAT_LITERAL = auto()
    STRING_LITERAL = auto()
    CHAR_LITERAL = auto()
    # preprocessor
    PREPROCESSOR = auto()
    HEADER_NAME = auto()
    # arithmetic
    PLUS = auto()
    MINUS = auto()
    STAR = auto()
    SLASH = auto()
    PERCENT = auto()
    # assignment
    ASSIGN = auto()
    PLUS_ASSIGN = auto()
    MINUS_ASSIGN = auto()
    STAR_ASSIGN = auto()
    SLASH_ASSIGN = auto()
    PERCENT_ASSIGN = auto()
    # comparison / logical
    EQ = auto()
    NEQ = auto()
    LT = auto()
    GT = auto()
    LE = auto()
    GE = auto()
    AND = auto()
    OR = auto()
    NOT = auto()
    # bitwise / stream / misc operators
    AMP = auto()
    PIPE = auto()
    CARET = auto()
    TILDE = auto()
    LSHIFT = auto()
    RSHIFT = auto()
    INC = auto()
    DEC = auto()
    ARROW = auto()
    DOT = auto()
    QUESTION = auto()
    COLON = auto()
    SCOPE = auto()
    # punctuation
    COMMA = auto()
    SEMICOLON = auto()
    LPAREN = auto()
    RPAREN = auto()
    LBRACE = auto()
    RBRACE = auto()
    LBRACKET = auto()
    RBRACKET = auto()
    # special
    EOF = auto()
    ERROR = auto()


T = TokenType

KEYWORDS = frozenset(
    """
    alignas alignof auto bool break case catch char class const constexpr continue
    default delete do double else enum explicit extern false float for friend goto if
    inline int long namespace new nullptr operator private protected public return
    short signed sizeof static struct switch template this throw true try typedef
    typename union unsigned using virtual void volatile while
    """.split()
)

TYPE_KEYWORDS = frozenset(
    {"int", "float", "double", "char", "bool", "void", "long", "short", "signed", "unsigned"}
)

TWO_CHAR_OPERATORS = {
    "==": T.EQ, "!=": T.NEQ, "<=": T.LE, ">=": T.GE, "&&": T.AND, "||": T.OR,
    "<<": T.LSHIFT, ">>": T.RSHIFT, "++": T.INC, "--": T.DEC,
    "+=": T.PLUS_ASSIGN, "-=": T.MINUS_ASSIGN, "*=": T.STAR_ASSIGN,
    "/=": T.SLASH_ASSIGN, "%=": T.PERCENT_ASSIGN, "->": T.ARROW, "::": T.SCOPE,
}

ONE_CHAR_TOKENS = {
    "+": T.PLUS, "-": T.MINUS, "*": T.STAR, "/": T.SLASH, "%": T.PERCENT,
    "=": T.ASSIGN, "<": T.LT, ">": T.GT, "!": T.NOT, "&": T.AMP, "|": T.PIPE,
    "^": T.CARET, "~": T.TILDE, ".": T.DOT, "?": T.QUESTION, ":": T.COLON,
    ",": T.COMMA, ";": T.SEMICOLON, "(": T.LPAREN, ")": T.RPAREN,
    "{": T.LBRACE, "}": T.RBRACE, "[": T.LBRACKET, "]": T.RBRACKET,
}

PUNCTUATION = frozenset(
    {T.COMMA, T.SEMICOLON, T.LPAREN, T.RPAREN, T.LBRACE, T.RBRACE, T.LBRACKET, T.RBRACKET}
)
_NON_OPERATORS = PUNCTUATION | {
    T.KEYWORD, T.IDENTIFIER, T.INT_LITERAL, T.FLOAT_LITERAL, T.STRING_LITERAL,
    T.CHAR_LITERAL, T.PREPROCESSOR, T.HEADER_NAME, T.EOF, T.ERROR,
}
OPERATORS = frozenset(set(TokenType) - _NON_OPERATORS)


@dataclass(frozen=True)
class Token:
    type: TokenType
    lexeme: str
    line: int  # 1-based
    col: int  # 1-based
    value: Optional[Union[int, float, str]] = None
    symbol: Optional[int] = None  # symbol-table number (identifiers only)
    src_len: int = 0  # characters covered in the source (0 = len(lexeme)); differs for macro expansions

    @property
    def category(self) -> str:
        """Coarse class used by the GUI for colouring."""
        t = self.type
        if t == T.KEYWORD:
            return "keyword"
        if t == T.IDENTIFIER:
            return "identifier"
        if t in (T.INT_LITERAL, T.FLOAT_LITERAL):
            return "literal"
        if t in (T.STRING_LITERAL, T.CHAR_LITERAL):
            return "string"
        if t in (T.PREPROCESSOR, T.HEADER_NAME):
            return "preprocessor"
        if t in OPERATORS:
            return "operator"
        if t == T.ERROR:
            return "error"
        if t == T.EOF:
            return "special"
        return "punct"

    @property
    def length(self) -> int:
        """How many source characters this token covers (used for highlighting)."""
        return len(self.lexeme) if self.src_len == 0 else max(0, self.src_len)

    @property
    def position(self) -> str:
        return f"{self.line}:{self.col}"

    def short(self) -> str:
        """Compact description used in parser traces."""
        if self.type == T.EOF:
            return "EOF"
        return f"{self.type.name} '{self.lexeme}'"

    def as_pair(self) -> str:
        """Textbook notation: <TOKEN_NAME, lexeme>."""
        if self.type == T.EOF:
            return "<EOF>"
        return f"<{self.type.name}, {self.lexeme}>"
