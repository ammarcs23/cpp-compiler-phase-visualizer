"""Compiler Visualizer - entry point.

    python main.py                      start the GUI
    python main.py --cli "2 + 3 * 4"    run the compiler core in the terminal
"""
from __future__ import annotations

import sys


def run_cli(source: str) -> int:
    from compiler import compile_source
    from compiler.ast_nodes import format_tree

    result = compile_source(source)

    print("== Phase 1: Lexical analysis ==")
    for tok in result.lex.tokens:
        print(f"  {tok.position:>6}  {tok.type.value:<14} {tok.lexeme!r}")
    for err in result.lex.errors:
        print(f"  ! {err}")

    print("\n== Phase 2: Syntax analysis ==")
    if result.parse is None:
        print("  skipped (lexical errors)")
        return 1
    for err in result.parse.errors:
        print(f"  ! {err}")
    if result.parse.parse_tree is not None and result.parse.ast is not None:
        print("\nParse tree:")
        print(format_tree(result.parse.parse_tree))
        print("\nAST:")
        print(format_tree(result.parse.ast))
        print(f"\nS-expression: {result.parse.ast.sexpr()}")
    return 0 if result.ok else 1


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--cli":
        return run_cli(" ".join(argv[1:]))

    try:
        from gui.app import run
    except ModuleNotFoundError as exc:
        if exc.name == "customtkinter":
            print("customtkinter is not installed. Run:  pip install -r requirements.txt")
            return 1
        raise
    run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
