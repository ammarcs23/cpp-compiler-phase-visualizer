"""Glue that runs the compiler phases in order.

Adding a phase later = add it to PHASES (implemented=True), run it in
`compile_source`, and give the GUI a view for it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .errors import CompileError
from .lexer import LexResult, Lexer
from .parser import ParseResult, Parser


@dataclass(frozen=True)
class PhaseInfo:
    key: str
    title: str
    implemented: bool


PHASES = (
    PhaseInfo("lexical", "Lexical Analysis", True),
    PhaseInfo("syntax", "Syntax Analysis", True),
    PhaseInfo("semantic", "Semantic Analysis", False),
    PhaseInfo("icg", "Intermediate Code", False),
    PhaseInfo("optimize", "Optimization", False),
    PhaseInfo("codegen", "Code Generation", False),
)


@dataclass
class CompilationResult:
    source: str
    lex: LexResult
    parse: Optional[ParseResult]  # None when lexical analysis failed
    status: dict[str, str]  # phase key -> "ok" | "error" | "skipped" | "locked"

    @property
    def errors(self) -> list[CompileError]:
        errs = list(self.lex.errors)
        if self.parse is not None:
            errs += self.parse.errors
        return errs

    @property
    def ok(self) -> bool:
        return not self.errors


def compile_source(source: str) -> CompilationResult:
    status = {p.key: ("locked" if not p.implemented else "pending") for p in PHASES}

    lex = Lexer(source).tokenize()
    if lex.errors:
        status["lexical"] = "error"
        status["syntax"] = "skipped"
        return CompilationResult(source, lex, None, status)
    status["lexical"] = "ok"

    parse = Parser(lex.tokens).parse()
    status["syntax"] = "error" if parse.errors else "ok"
    return CompilationResult(source, lex, parse, status)
