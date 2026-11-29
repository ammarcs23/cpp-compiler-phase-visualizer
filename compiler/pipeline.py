"""Glue that runs the compiler phases in order.

Adding a phase later = add it to PHASES (implemented=True), run it in
`compile_source`, and give the GUI a view for it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .codegen import CodegenResult, generate_code
from .errors import CompileError
from .icg import ICGResult, generate_from
from .optimizer import OptResult, optimize
from .lexer import LexResult, Lexer
from .parser import ParseResult, Parser
from .scopes import ScopeTable, build_scope_table
from .semantic import SemanticResult, analyze


@dataclass(frozen=True)
class PhaseInfo:
    key: str
    title: str
    implemented: bool


PHASES = (
    PhaseInfo("lexical", "Lexical Analysis", True),
    PhaseInfo("syntax", "Syntax Analysis", True),
    PhaseInfo("semantic", "Semantic Analysis", True),
    PhaseInfo("icg", "Intermediate Code", True),
    PhaseInfo("optimize", "Optimization", True),
    PhaseInfo("codegen", "Code Generation", True),
)


@dataclass
class CompilationResult:
    source: str
    lex: LexResult
    parse: Optional[ParseResult]  # None when lexical analysis failed
    status: dict[str, str]  # phase key -> "ok" | "warning" | "error" | "skipped" | "locked"
    scopes: Optional[ScopeTable] = None  # scoped symbol table; built when the parse succeeded
    semantic: Optional[SemanticResult] = None  # Phase 3; runs only when the parse succeeded
    icg: Optional[ICGResult] = None  # Phase 4; runs only when there are no semantic errors
    opt: Optional[OptResult] = None  # Phase 5; runs on the three-address code
    codegen: Optional[CodegenResult] = None  # Phase 6; assembly for the register machine
    codegen_error: str = ""  # set when the code generator itself failed

    @property
    def diagnostics(self) -> list[CompileError]:
        """Everything worth showing in the editor: errors and warnings."""
        items = list(self.lex.diagnostics)
        if self.parse is not None:
            items += self.parse.errors
        if self.semantic is not None:
            items += self.semantic.diagnostics
        return items

    @property
    def errors(self) -> list[CompileError]:
        return [d for d in self.diagnostics if d.is_error]

    @property
    def warnings(self) -> list[CompileError]:
        return [d for d in self.diagnostics if not d.is_error]

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def syntax_ok(self) -> bool:
        """True when the lexer and parser found no errors (semantic errors are not counted)."""
        return not any(d.is_error for d in self.lex.diagnostics) and (
            self.parse is not None and not self.parse.errors)


def compile_source(source: str) -> CompilationResult:
    status = {p.key: ("locked" if not p.implemented else "pending") for p in PHASES}

    lex = Lexer(source).tokenize()
    if lex.errors:
        status["lexical"] = "error"
        status["syntax"] = "skipped"
        return CompilationResult(source, lex, None, status)
    status["lexical"] = "warning" if lex.warnings else "ok"

    parse = Parser(lex.tokens).parse()
    status["syntax"] = "error" if parse.errors else "ok"
    scopes = build_scope_table(parse.ast) if parse.ast is not None else None
    semantic = None
    if parse.ast is not None and not parse.errors:
        semantic = analyze(parse.ast, scopes)
        status["semantic"] = "error" if semantic.errors else ("warning" if semantic.warnings else "ok")
    else:
        status["semantic"] = "skipped"
    icg = None
    if semantic is not None and not semantic.errors:
        icg = generate_from(semantic)
        status["icg"] = "warning" if icg is not None and icg.notes else "ok"
    else:
        status["icg"] = "skipped"
    opt = None
    if icg is not None and semantic is not None:
        opt = optimize(icg, semantic.symbols)
        status["optimize"] = "ok"
    else:
        status["optimize"] = "skipped"
    cg = None
    cg_error = ""
    if icg is not None:
        try:
            cg = generate_code(opt.after if opt is not None else icg)
            status["codegen"] = "warning" if cg.notes else "ok"
        except Exception as e:  # never let a generator bug break the other phases
            cg_error = f"{type(e).__name__}: {e}"
            status["codegen"] = "error"
    else:
        status["codegen"] = "skipped"
    return CompilationResult(source, lex, parse, status, scopes, semantic, icg, opt, cg, cg_error)