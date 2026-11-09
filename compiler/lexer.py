"""Phase 1 - Lexical analysis (scanner) for a C++ subset.

A hand-written, single-pass scanner. It groups characters into lexemes and
emits a `Token` for each one:

* keywords (`int`, `return`, `using` ...) and identifiers (names)
* integer / floating literals, string and character literals
* `#include <header>` lines
* operators and punctuation (longest match first: `<<` before `<`)

Whitespace and comments are discarded. Every identifier is installed into the
symbol table. Errors do not stop the scan, so one run finds all lexical errors.
"""
from __future__ import annotations

from dataclasses import dataclass

from .errors import CompileError
from .symbols import SymbolTable
from .tokens import KEYWORDS, ONE_CHAR_TOKENS, TWO_CHAR_OPERATORS, Token, TokenType as T

# Most popular first: when two headers are equally close to a typo, the earlier one is suggested.
_HEADER_LIST = """
    iostream string vector cmath algorithm fstream sstream iomanip map set cstdlib cstdio
    cstring ctime cctype climits cfloat cassert cstdint functional memory utility tuple
    iterator limits bitset random chrono thread mutex exception stdexcept unordered_map
    unordered_set queue stack deque list array numeric istream ostream iosfwd
    math.h stdio.h stdlib.h string.h ctype.h time.h limits.h assert.h stdint.h
    bits/stdc++.h conio.h
""".split()
STANDARD_HEADERS = frozenset(_HEADER_LIST)


def _edit_distance(a: str, b: str) -> int:
    """Levenshtein distance where swapping two neighbouring letters costs 1."""
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        prev2, prev = prev, cur
    return prev[len(b)]


def suggest_header(name: str) -> str | None:
    """The standard header closest to a misspelt `name`, or None if nothing is close."""
    best: tuple[int, int, str] | None = None
    for rank, candidate in enumerate(_HEADER_LIST):
        dist = _edit_distance(name.lower(), candidate)
        if dist <= max(1, min(3, len(candidate) // 3)) and (best is None or (dist, rank) < best[:2]):
            best = (dist, rank, candidate)
    return best[2] if best else None

_EOF_CHAR = "\0"  # returned by _peek() past the end of the input
_SIMPLE_ESCAPES = set("ntr0\\'\"abfv?")
_INT_SUFFIXES = {"", "u", "l", "ul", "lu", "ll", "ull", "llu"}
_FLOAT_SUFFIXES = {"", "f", "l"}


def _is_digit(ch: str) -> bool:
    return "0" <= ch <= "9"


def _is_hex(ch: str) -> bool:
    return _is_digit(ch) or "a" <= ch <= "f" or "A" <= ch <= "F"


def _is_ident_start(ch: str) -> bool:
    return ch == "_" or "a" <= ch <= "z" or "A" <= ch <= "Z"


def _is_ident_char(ch: str) -> bool:
    return _is_ident_start(ch) or _is_digit(ch)


@dataclass
class LexResult:
    tokens: list[Token]
    diagnostics: list[CompileError]
    symbols: SymbolTable
    comments_skipped: int
    line_count: int
    char_count: int

    @property
    def errors(self) -> list[CompileError]:
        return [d for d in self.diagnostics if d.is_error]

    @property
    def warnings(self) -> list[CompileError]:
        return [d for d in self.diagnostics if not d.is_error]


class Lexer:
    def __init__(self, source: str) -> None:
        self.src = source
        self.pos = 0
        self.line = 1
        self.col = 1
        self.line_start = 0  # index of the first character of the current line
        self.tokens: list[Token] = []
        self.diagnostics: list[CompileError] = []
        self.symbols = SymbolTable()
        self.comments = 0

    # ------------------------------------------------------------ public API
    def tokenize(self) -> LexResult:
        while not self._at_end():
            self._scan_token()
        self.tokens.append(Token(T.EOF, "", self.line, self.col))
        return LexResult(
            tokens=self.tokens,
            diagnostics=self.diagnostics,
            symbols=self.symbols,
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
            self.line_start = self.pos
        else:
            self.col += 1
        return ch

    def _emit(self, kind: T, line: int, col: int, start: int, value=None, symbol=None) -> None:
        self.tokens.append(Token(kind, self.src[start : self.pos], line, col, value, symbol))

    def _error(self, message: str, line: int, col: int, text: str) -> None:
        self.diagnostics.append(CompileError("lexical", message, line, col, max(1, len(text))))
        if text:
            self.tokens.append(Token(T.ERROR, text, line, col))

    def _warn(self, message: str, line: int, col: int, text: str) -> None:
        self.diagnostics.append(
            CompileError("lexical", message, line, col, max(1, len(text)), "warning")
        )

    # -------------------------------------------------------------- scanning
    def _scan_token(self) -> None:
        ch = self._peek()

        if ch in " \t\r\n\f\v":
            self._advance()
        elif ch == "#":
            self._scan_directive()
        elif _is_digit(ch) or (ch == "." and _is_digit(self._peek(1))):
            self._scan_number()
        elif ch == "/" and self._peek(1) == "/":
            self._skip_line_comment()
        elif ch == "/" and self._peek(1) == "*":
            self._skip_block_comment()
        elif _is_ident_start(ch):
            self._scan_word()
        elif ch == '"':
            self._scan_string()
        elif ch == "'":
            self._scan_char()
        else:
            self._scan_operator(ch)

    def _scan_operator(self, ch: str) -> None:
        line, col, start = self.line, self.col, self.pos
        kind = TWO_CHAR_OPERATORS.get(ch + self._peek(1))
        if kind is not None:
            self._advance()
            self._advance()
            self._emit(kind, line, col, start)
            return
        self._advance()
        kind = ONE_CHAR_TOKENS.get(ch)
        if kind is not None:
            self._emit(kind, line, col, start)
        else:
            self._error(f"Unexpected character {ch!r}", line, col, ch)

    def _scan_word(self) -> None:
        line, col, start = self.line, self.col, self.pos
        while _is_ident_char(self._peek()):
            self._advance()
        text = self.src[start : self.pos]
        if text in KEYWORDS:
            self._emit(T.KEYWORD, line, col, start)
        else:
            sym = self.symbols.install(text, line, col)
            self._emit(T.IDENTIFIER, line, col, start, symbol=sym.index)

    # ---------------------------------------------------------- preprocessor
    def _scan_directive(self) -> None:
        line, col, start = self.line, self.col, self.pos
        if self.src[self.line_start : self.pos].strip():
            self._advance()
            self._error("Unexpected character '#' (a directive must start its own line)", line, col, "#")
            return

        self._advance()  # '#'
        while self._peek() in " \t":
            self._advance()
        name_start = self.pos
        while _is_ident_char(self._peek()):
            self._advance()
        name = self.src[name_start : self.pos]

        if name != "include":
            text = self.src[start : self.pos]
            while not self._at_end() and self._peek() != "\n":
                self._advance()  # ignore the rest of the line to avoid follow-up errors
            if name:
                self._error(
                    f"Unsupported preprocessor directive '#{name}' (only #include is supported for now)",
                    line, col, text,
                )
            else:
                self._error("Expected a directive name after '#'", line, col, text)
            return

        self._emit(T.PREPROCESSOR, line, col, start)
        while self._peek() in " \t":
            self._advance()

        hline, hcol, hstart = self.line, self.col, self.pos
        opener = self._peek()
        if opener not in ('<', '"'):
            self._error('Expected <header> or "header" after #include', hline, hcol, "")
            return
        closer = ">" if opener == "<" else '"'
        self._advance()
        while not self._at_end() and self._peek() not in ("\n", closer):
            self._advance()
        if self._peek() != closer:
            text = self.src[hstart : self.pos]
            self._error(f"Unterminated header name: missing closing '{closer}'", hline, hcol, text)
            return
        self._advance()
        text = self.src[hstart : self.pos]
        header = text[1:-1]
        if not header:
            self._error("Empty header name", hline, hcol, text)
            return
        self._emit(T.HEADER_NAME, hline, hcol, hstart, value=header)
        if opener == "<" and header not in STANDARD_HEADERS:
            guess = suggest_header(header)
            hint = f" - did you mean <{guess}>?" if guess else ""
            self._warn(f"Unknown standard header <{header}>{hint}", hline, hcol, text)

    # --------------------------------------------------------------- numbers
    def _scan_number(self) -> None:
        """INT (42, 0x1F, 017, 10u), FLOAT (3.14, .5, 1e3, 2.5f)."""
        line, col, start = self.line, self.col, self.pos
        is_float = False
        is_hex = False

        if self._peek() == "0" and self._peek(1) in "xX" and _is_hex(self._peek(2)):
            is_hex = True
            self._advance()
            self._advance()
            while _is_hex(self._peek()):
                self._advance()
        else:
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

        body_end = self.pos
        # Swallow any glued letters / extra dots so a malformed literal is reported once.
        while self._peek() == "." or _is_ident_char(self._peek()):
            self._advance()
        text = self.src[start : self.pos]
        body = self.src[start:body_end]
        suffix = self.src[body_end : self.pos].lower()

        valid_suffixes = _FLOAT_SUFFIXES if is_float else _INT_SUFFIXES
        if suffix not in valid_suffixes:
            self._error(f"Malformed numeric literal '{text}'", line, col, text)
            return

        try:
            if is_hex:
                value: int | float = int(body, 16)
            elif is_float:
                value = float(body)
            elif len(body) > 1 and body.startswith("0"):
                value = int(body, 8)  # C++ octal
            else:
                value = int(body)
        except ValueError:
            if len(body) > 1 and body.startswith("0") and not is_float and not is_hex and body.isdigit():
                self._error(f"Invalid digit in octal literal '{text}'", line, col, text)
            else:
                self._error("Numeric literal is too large", line, col, text)
            return
        self._emit(T.FLOAT_LITERAL if is_float else T.INT_LITERAL, line, col, start, value)

    # ---------------------------------------------------- strings and chars
    def _scan_quoted(self, quote: str) -> bool:
        """Consume a quoted literal. Returns False if it is not terminated."""
        self._advance()  # opening quote
        while True:
            if self._at_end() or self._peek() == "\n":
                return False
            ch = self._advance()
            if ch == "\\":
                if not self._at_end() and self._peek() != "\n":
                    self._advance()  # the escaped character
            elif ch == quote:
                return True

    def _scan_string(self) -> None:
        line, col, start = self.line, self.col, self.pos
        if not self._scan_quoted('"'):
            self._error("Unterminated string literal (missing closing '\"')", line, col, self.src[start : self.pos])
            return
        self._emit(T.STRING_LITERAL, line, col, start, value=self.src[start + 1 : self.pos - 1])

    def _scan_char(self) -> None:
        line, col, start = self.line, self.col, self.pos
        if not self._scan_quoted("'"):
            self._error("Unterminated character literal (missing closing \"'\")", line, col, self.src[start : self.pos])
            return
        inner = self.src[start + 1 : self.pos - 1]
        if not inner:
            self._error("Empty character literal", line, col, "''")
        elif len(inner) == 1 and inner not in "\\'" or (
            inner.startswith("\\") and (inner[1:] in _SIMPLE_ESCAPES or inner[1:2] in "xX01234567")
        ):
            self._emit(T.CHAR_LITERAL, line, col, start, value=inner)
        else:
            self._error(
                f"Invalid character literal '{inner}' (a char holds one character; use \"...\" for text)",
                line, col, self.src[start : self.pos],
            )

    # -------------------------------------------------------------- comments
    def _skip_line_comment(self) -> None:
        while not self._at_end() and self._peek() != "\n":
            self._advance()
        self.comments += 1

    def _skip_block_comment(self) -> None:
        line, col = self.line, self.col
        self._advance()
        self._advance()  # '/*'
        while not self._at_end():
            if self._peek() == "*" and self._peek(1) == "/":
                self._advance()
                self._advance()
                self.comments += 1
                return
            self._advance()
        self._error("Unterminated block comment", line, col, "/*")
