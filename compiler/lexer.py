"""Phase 1 - Lexical analysis (scanner) for a C++ subset.

A hand-written, single-pass scanner. It groups characters into lexemes and
emits a `Token` for each one:

* keywords (`int`, `return`, `using` ...) and identifiers (names)
* integer / floating literals, string and character literals
* `#include <header>` lines, and `#define` / `#undef` macros (expanded here)
* operators and punctuation (longest match first: `<<` before `<`)

Whitespace and comments are discarded. Every identifier is installed into the
symbol table. Errors do not stop the scan, so one run finds all lexical errors.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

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
class Recovery:
    """What the scanner did after a lexical error so that it could carry on."""

    line: int
    col: int
    text: str  # the offending source text
    problem: str
    action: str


@dataclass
class Macro:
    name: str
    params: list[str] | None  # None = object-like macro, [] = function-like with no parameters
    body: str
    line: int
    uses: int = 0

    @property
    def signature(self) -> str:
        if self.params is None:
            return self.name
        return f"{self.name}({', '.join(self.params)})"


@dataclass
class MacroExpansion:
    line: int
    col: int
    name: str
    invocation: str  # exactly what was written, e.g. SQUARE(x+1)
    result: str  # what it was replaced by


@dataclass
class LexResult:
    tokens: list[Token]
    diagnostics: list[CompileError]
    symbols: SymbolTable
    comments_skipped: int
    line_count: int
    char_count: int
    recoveries: list[Recovery] = field(default_factory=list)
    macros: list[Macro] = field(default_factory=list)
    expansions: list[MacroExpansion] = field(default_factory=list)

    @property
    def errors(self) -> list[CompileError]:
        return [d for d in self.diagnostics if d.is_error]

    @property
    def warnings(self) -> list[CompileError]:
        return [d for d in self.diagnostics if not d.is_error]


_MAX_EXPANSION_DEPTH = 8
# control-flow words that are normally followed by '(' - used to spot a misspelt keyword
_PAREN_KEYWORDS = ("if", "while", "for", "return", "switch")


def _keyword_typo(word: str) -> str | None:
    """The keyword `word` was probably meant to be (`fi` -> `if`), or None."""
    for kw in _PAREN_KEYWORDS:
        if word == kw:
            return None
        if len(word) == len(kw):
            diff = [i for i in range(len(kw)) if word[i] != kw[i]]
            if len(diff) == 2 and diff[1] == diff[0] + 1 and word[diff[0]] == kw[diff[1]] \
                    and word[diff[1]] == kw[diff[0]]:
                return kw  # two neighbouring letters swapped
            if len(kw) >= 5 and len(diff) == 1:
                return kw  # one wrong letter in a long keyword
        elif len(kw) >= 5 and len(word) == len(kw) - 1:
            if any(kw[:i] + kw[i + 1:] == word for i in range(len(kw))):
                return kw  # one letter missing
    return None


class Lexer:
    def __init__(self, source: str, macros: dict[str, Macro] | None = None,
                 expanding: frozenset[str] = frozenset()) -> None:
        self.src = source
        self.pos = 0
        self.line = 1
        self.col = 1
        self.line_start = 0  # index of the first character of the current line
        self.tokens: list[Token] = []
        self.diagnostics: list[CompileError] = []
        self.symbols = SymbolTable()
        self.comments = 0
        self.recoveries: list[Recovery] = []
        self.macros: dict[str, Macro] = macros if macros is not None else {}
        self.macro_list: list[Macro] = []  # every #define seen, in order
        self.expansions: list[MacroExpansion] = []
        self.expanding = expanding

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
            recoveries=self.recoveries,
            macros=self.macro_list,
            expansions=self.expansions,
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

    def _error(self, message: str, line: int, col: int, text: str, recovery: str = "") -> None:
        self.diagnostics.append(CompileError("lexical", message, line, col, max(1, len(text))))
        self.recoveries.append(Recovery(
            line, col, text, message,
            recovery or "Reported the error and went on scanning after it.",
        ))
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
            self._error(
                f"Unexpected character {ch!r}", line, col, ch,
                "Panic mode: deleted this character and continued with the next one.",
            )

    def _scan_word(self) -> None:
        line, col, start = self.line, self.col, self.pos
        while _is_ident_char(self._peek()):
            self._advance()
        text = self.src[start : self.pos]
        if text in KEYWORDS:
            self.symbols.note_keyword(text, line, col)
            self._emit(T.KEYWORD, line, col, start)
            return
        macro = self.macros.get(text)
        if macro is not None and text not in self.expanding and len(self.expanding) < _MAX_EXPANSION_DEPTH:
            if self._expand_macro(macro, line, col, start):
                return
        self._warn_keyword_typo(text, line, col)
        sym = self.symbols.install(text, line, col)
        self._emit(T.IDENTIFIER, line, col, start, symbol=sym.index)

    def _warn_keyword_typo(self, text: str, line: int, col: int) -> None:
        """`fi (x)` : a scanner cannot know it is a typo, but it can point it out."""
        if self._peek_nonblank() != "(":
            return
        prev = self.tokens[-1] if self.tokens else None
        starts_statement = prev is None or prev.type in (T.SEMICOLON, T.LBRACE, T.RBRACE, T.RPAREN) \
            or (prev.type == T.KEYWORD and prev.lexeme == "else")
        guess = _keyword_typo(text) if starts_statement else None
        if guess:
            self._warn(
                f"'{text}' is a valid identifier, so the scanner returns it as one - "
                f"but did you mean the keyword '{guess}'?", line, col, text,
            )

    def _peek_nonblank(self) -> str:
        i = self.pos
        while i < len(self.src) and self.src[i] in " \t":
            i += 1
        return self.src[i] if i < len(self.src) else _EOF_CHAR

    # ----------------------------------------------------------------- macros
    def _expand_macro(self, macro: Macro, line: int, col: int, start: int) -> bool:
        """Replace a macro use by the tokens of its body. False = not a macro use here."""
        args: list[str] = []
        if macro.params is not None:
            i = self.pos
            while i < len(self.src) and self.src[i] in " \t\n":
                i += 1
            if i >= len(self.src) or self.src[i] != "(":
                return False  # a function-like macro name without '(' is an ordinary name
            depth, j, cur, quote = 0, i, [], ""
            while j < len(self.src):
                ch = self.src[j]
                if quote:
                    cur.append(ch)
                    if ch == "\\" and j + 1 < len(self.src):
                        cur.append(self.src[j + 1])
                        j += 1
                    elif ch == quote:
                        quote = ""
                elif ch in "\"'":
                    quote = ch
                    cur.append(ch)
                elif ch == "(":
                    depth += 1
                    if depth > 1:
                        cur.append(ch)
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        break
                    cur.append(ch)
                elif ch == "," and depth == 1:
                    args.append("".join(cur).strip())
                    cur = []
                else:
                    cur.append(ch)
                j += 1
            if depth != 0:
                while self.pos < len(self.src) and self.src[self.pos] != "\n":
                    self._advance()
                self._error(f"Unterminated call of macro '{macro.name}': missing ')'", line, col,
                            macro.name, "Skipped the rest of the line.")
                return True
            args.append("".join(cur).strip())
            if args == [""] and not macro.params:
                args = []
            while self.pos <= j:  # consume through the ')'
                self._advance()
            if len(args) != len(macro.params):
                self._error(
                    f"Macro '{macro.name}' takes {len(macro.params)} argument(s) but {len(args)} given",
                    line, col, macro.name, "The call was dropped; scanning continues after it.",
                )
                return True

        invocation = self.src[start : self.pos]
        body = macro.body
        if macro.params:
            table = dict(zip(macro.params, args))
            body = re.sub(r"[A-Za-z_]\w*", lambda m: table.get(m.group(0), m.group(0)), body)
        macro.uses += 1
        child = Lexer(body, self.macros, self.expanding | {macro.name}).tokenize()
        span = len(invocation) if "\n" not in invocation else len(macro.name)
        first = True
        for tok in child.tokens:
            if tok.type == T.EOF:
                continue
            sym = None
            if tok.type == T.IDENTIFIER:
                sym = self.symbols.install(tok.lexeme, line, col).index
            self.tokens.append(replace(tok, line=line, col=col, symbol=sym,
                                       src_len=span if first else -1))
            first = False
        for d in child.diagnostics:
            self.diagnostics.append(CompileError(
                "lexical", f"In the expansion of macro '{macro.name}': {d.message}",
                line, col, len(macro.name), d.severity,
            ))
        self.expansions.append(MacroExpansion(line, col, macro.name, " ".join(invocation.split()), body.strip()))
        return True

    def _scan_define(self, line: int, col: int) -> None:
        self._skip_blanks()
        nline, ncol, nstart = self.line, self.col, self.pos
        while _is_ident_char(self._peek()):
            self._advance()
        name = self.src[nstart : self.pos]
        rest_skip = "Panic mode: skipped the rest of this line."
        if not name or not _is_ident_start(name[0]):
            self._skip_to_eol()
            self._error("Expected a macro name after #define", nline, ncol, name or "#define", rest_skip)
            return
        params: list[str] | None = None
        if self._peek() == "(":
            self._advance()
            raw = []
            while not self._at_end() and self._peek() not in ")\n":
                raw.append(self._advance())
            if self._peek() != ")":
                self._skip_to_eol()
                self._error(f"Missing ')' in the parameter list of macro '{name}'", nline, ncol, name, rest_skip)
                return
            self._advance()
            params = [p.strip() for p in "".join(raw).split(",") if p.strip()]
        body_parts = []
        while not self._at_end():
            ch = self._peek()
            if ch == "\\" and self._peek(1) == "\n":
                self._advance()
                self._advance()
                body_parts.append(" ")
            elif ch == "\n":
                break
            else:
                body_parts.append(self._advance())
        body = re.sub(r"//.*$|/\*.*?\*/", "", "".join(body_parts)).strip()
        if name in KEYWORDS:
            self._error(f"Cannot define a macro named '{name}': it is a keyword", nline, ncol, name,
                        "Ignored this #define.")
            return
        old = self.macros.get(name)
        macro = Macro(name, params, body, line)
        if old is not None and (old.body != body or old.params != params):
            self._warn(f"Macro '{name}' is redefined with a different body", nline, ncol, name)
        self.macros[name] = macro
        self.macro_list.append(macro)

    def _scan_undef(self) -> None:
        self._skip_blanks()
        nline, ncol, nstart = self.line, self.col, self.pos
        while _is_ident_char(self._peek()):
            self._advance()
        name = self.src[nstart : self.pos]
        self._skip_to_eol()
        if not name:
            self._error("Expected a macro name after #undef", nline, ncol, "#undef",
                        "Panic mode: skipped the rest of this line.")
        else:
            self.macros.pop(name, None)

    def _skip_blanks(self) -> None:
        while self._peek() in " \t":
            self._advance()

    def _skip_to_eol(self) -> None:
        while not self._at_end() and self._peek() != "\n":
            self._advance()

    # ---------------------------------------------------------- preprocessor
    def _scan_directive(self) -> None:
        line, col, start = self.line, self.col, self.pos
        if self.src[self.line_start : self.pos].strip():
            self._advance()
            self._error("Unexpected character '#' (a directive must start its own line)", line, col, "#",
                        "Deleted the '#' and continued scanning.")
            return

        self._advance()  # '#'
        while self._peek() in " \t":
            self._advance()
        name_start = self.pos
        while _is_ident_char(self._peek()):
            self._advance()
        name = self.src[name_start : self.pos]

        if name == "define":
            self._scan_define(line, col)
            return
        if name == "undef":
            self._scan_undef()
            return
        if name != "include":
            text = self.src[start : self.pos]
            while not self._at_end() and self._peek() != "\n":
                self._advance()  # ignore the rest of the line to avoid follow-up errors
            skip = "Panic mode: skipped the rest of this line to avoid follow-up errors."
            if name:
                self._error(
                    f"Unsupported preprocessor directive '#{name}' "
                    "(supported: #include, #define, #undef)", line, col, text, skip,
                )
            else:
                self._error("Expected a directive name after '#'", line, col, text, skip)
            return

        self._emit(T.PREPROCESSOR, line, col, start)
        while self._peek() in " \t":
            self._advance()

        hline, hcol, hstart = self.line, self.col, self.pos
        opener = self._peek()
        if opener not in ('<', '"'):
            self._error('Expected <header> or "header" after #include', hline, hcol, "",
                        "Insert a header name (for example <iostream>) here; scanning continues.")
            return
        closer = ">" if opener == "<" else '"'
        self._advance()
        while not self._at_end() and self._peek() not in ("\n", closer):
            self._advance()
        if self._peek() != closer:
            text = self.src[hstart : self.pos]
            self._error(f"Unterminated header name: missing closing '{closer}'", hline, hcol, text,
                        f"Insert the missing '{closer}'. The rest of the line was skipped.")
            return
        self._advance()
        text = self.src[hstart : self.pos]
        header = text[1:-1]
        if not header:
            self._error("Empty header name", hline, hcol, text, "Deleted the empty header and went on.")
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
            self._error(f"Malformed numeric literal '{text}'", line, col, text,
                        "Swallowed the whole malformed literal as one error token, so no follow-up errors.")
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
                self._error(f"Invalid digit in octal literal '{text}'", line, col, text,
                            "Replace the bad digit (octal uses 0-7); the literal was skipped as one error token.")
            else:
                self._error("Numeric literal is too large", line, col, text,
                            "Skipped the literal as one error token.")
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
            self._error("Unterminated string literal (missing closing '\"')", line, col, self.src[start : self.pos],
                        "Insert the missing closing '\"'. The string was cut at the end of the line.")
            return
        self._emit(T.STRING_LITERAL, line, col, start, value=self.src[start + 1 : self.pos - 1])

    def _scan_char(self) -> None:
        line, col, start = self.line, self.col, self.pos
        if not self._scan_quoted("'"):
            self._error("Unterminated character literal (missing closing \"'\")", line, col, self.src[start : self.pos],
                        "Insert the missing closing \"'\". The literal was cut at the end of the line.")
            return
        inner = self.src[start + 1 : self.pos - 1]
        if not inner:
            self._error("Empty character literal", line, col, "''", "Put one character between the quotes.")
        elif len(inner) == 1 and inner not in "\\'" or (
            inner.startswith("\\") and (inner[1:] in _SIMPLE_ESCAPES or inner[1:2] in "xX01234567")
        ):
            self._emit(T.CHAR_LITERAL, line, col, start, value=inner)
        else:
            self._error(
                f"Invalid character literal '{inner}' (a char holds one character; use \"...\" for text)",
                line, col, self.src[start : self.pos],
                "Replace the quotes by double quotes if you meant a string. Literal skipped as one error token.",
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
        self._error("Unterminated block comment", line, col, "/*",
                    "Insert the missing '*/'. Everything up to the end of the file was treated as comment.")
