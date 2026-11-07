"""Phase 1 - Lexical analysis (scanner).

A hand-written, single-pass scanner. It walks the source one character at a
time, groups characters into lexemes and emits a `Token` for each one.
Whitespace and comments are discarded. Unknown characters and malformed
literals are reported and scanning continues, so every lexical error is found
in a single run.
"""
from __future__ import annotations

from dataclasses import dataclass

from .errors import CompileError
from .tokens import SINGLE_CHAR_TOKENS, Token, TokenType

DIGITS = "0123456789"
_EOF_CHAR = "\0"  # sentinel returned by _peek() past the end of the input


def _is_digit(ch: str) -> bool:
    return ch in DIGITS


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


@dataclass
class LexResult:
    tokens: list[Token]
    errors: list[CompileError]
    comments_skipped: int
    line_count: int
    char_count: int


class Lexer:
    def __init__(self, source: str) -> None:
        self.src = source
        self.pos = 0
        self.line = 1
        self.col = 1
        self.tokens: list[Token] = []
        self.errors: list[CompileError] = []
        self.comments = 0

    # ------------------------------------------------------------ public API
    def tokenize(self) -> LexResult:
        while not self._at_end():
            self._scan_token()
        self.tokens.append(Token(TokenType.EOF, "", self.line, self.col))
        return LexResult(
            tokens=self.tokens,
            errors=self.errors,
            comments_skipped=self.comments,
            line_count=self.line,
            char_count=len(self.src),
        )

    # --------------------------------------------------------------- helpers
    def _at_end(self) -> bool:
        return self.pos >= len(self.src)

    def _peek(self, ahead: int = 0) -> str:
        i = self.pos + ahead
        return self.src[i] if i < len(self.src) else _EOF_CHAR

    def _advance(self) -> str:
        ch = self.src[self.pos]
        self.pos += 1
        if ch == "\n":
            self.line += 1
            self.col = 1
        else:
            self.col += 1
        return ch

    def _error(self, message: str, line: int, col: int, text: str) -> None:
        self.errors.append(CompileError("lexical", message, line, col, max(1, len(text))))
        self.tokens.append(Token(TokenType.ERROR, text, line, col))

    # -------------------------------------------------------------- scanning
    def _scan_token(self) -> None:
        ch = self._peek()

        if ch in " \t\r\n\f\v":
            self._advance()
            return
        if _is_digit(ch) or (ch == "." and _is_digit(self._peek(1))):
            self._scan_number()
            return
        if ch == "/" and self._peek(1) == "/":
            self._skip_line_comment()
            return
        if ch == "/" and self._peek(1) == "*":
            self._skip_block_comment()
            return

        line, col = self.line, self.col
        self._advance()
        kind = SINGLE_CHAR_TOKENS.get(ch)
        if kind is not None:
            self.tokens.append(Token(kind, ch, line, col))
        else:
            self._error(f"Unexpected character {ch!r}", line, col, ch)

    def _scan_number(self) -> None:
        """INT: digits.  FLOAT: digits '.' digits, or with exponent (1e3)."""
        line, col, start = self.line, self.col, self.pos
        is_float = False

        while _is_digit(self._peek()):
            self._advance()
        if self._peek() == ".":
            is_float = True
            self._advance()
            while _is_digit(self._peek()):
                self._advance()
        if self._peek() in "eE":
            nxt = self._peek(1)
            if _is_digit(nxt) or (nxt in "+-" and _is_digit(self._peek(2))):
                is_float = True
                self._advance()  # the 'e'
                if self._peek() in "+-":
                    self._advance()
                while _is_digit(self._peek()):
                    self._advance()

        # A number glued to letters or a second '.' (1.2.3, 12abc) is one
        # malformed lexeme - swallow the whole run so we report it once.
        nxt = self._peek()
        if nxt == "." or _is_word_char(nxt):
            while self._peek() == "." or _is_word_char(self._peek()):
                self._advance()
            text = self.src[start : self.pos]
            self._error(f"Malformed numeric literal '{text}'", line, col, text)
            return

        text = self.src[start : self.pos]
        try:
            value = float(text) if is_float else int(text)
        except ValueError:
            self._error("Numeric literal is too large", line, col, text)
            return
        self.tokens.append(
            Token(TokenType.FLOAT if is_float else TokenType.INT, text, line, col, value)
        )

    def _skip_line_comment(self) -> None:
        while not self._at_end() and self._peek() != "\n":
            self._advance()
        self.comments += 1

    def _skip_block_comment(self) -> None:
        line, col = self.line, self.col
        self._advance()
        self._advance()  # consume '/*'
        while not self._at_end():
            if self._peek() == "*" and self._peek(1) == "/":
                self._advance()
                self._advance()
                self.comments += 1
                return
            self._advance()
        self._error("Unterminated block comment", line, col, "/*")
