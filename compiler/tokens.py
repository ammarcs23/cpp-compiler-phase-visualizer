"""Token definitions shared by every phase of the compiler."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Union


class TokenType(Enum):
    INT = "INT_LITERAL"
    FLOAT = "FLOAT_LITERAL"
    PLUS = "PLUS"
    MINUS = "MINUS"
    STAR = "STAR"
    SLASH = "SLASH"
    LPAREN = "LPAREN"
    RPAREN = "RPAREN"
    SEMICOLON = "SEMICOLON"
    EOF = "EOF"
    ERROR = "ERROR"


# One-character lexemes. Later phases of the project (keywords, identifiers,
# '==', '<=', braces ...) will extend the lexer, not this table alone.
SINGLE_CHAR_TOKENS = {
    "+": TokenType.PLUS,
    "-": TokenType.MINUS,
    "*": TokenType.STAR,
    "/": TokenType.SLASH,
    "(": TokenType.LPAREN,
    ")": TokenType.RPAREN,
    ";": TokenType.SEMICOLON,
}

OPERATORS = frozenset({TokenType.PLUS, TokenType.MINUS, TokenType.STAR, TokenType.SLASH})
LITERALS = frozenset({TokenType.INT, TokenType.FLOAT})


@dataclass(frozen=True)
class Token:
    type: TokenType
    lexeme: str
    line: int  # 1-based
    col: int  # 1-based
    value: Optional[Union[int, float]] = None

    @property
    def category(self) -> str:
        """Coarse class used by the GUI for colouring."""
        if self.type in LITERALS:
            return "literal"
        if self.type in OPERATORS:
            return "operator"
        if self.type == TokenType.ERROR:
            return "error"
        if self.type == TokenType.EOF:
            return "special"
        return "punctuation"

    @property
    def position(self) -> str:
        return f"{self.line}:{self.col}"

    def short(self) -> str:
        """Compact description used in parser traces and messages."""
        if self.type == TokenType.EOF:
            return "EOF"
        return f"{self.type.value} '{self.lexeme}'"

    def as_pair(self) -> str:
        """Textbook notation: <TOKEN_NAME, lexeme>."""
        if self.type == TokenType.EOF:
            return "<EOF>"
        return f"<{self.type.value}, {self.lexeme}>"
