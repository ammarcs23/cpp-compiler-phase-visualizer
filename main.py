"""Compiler Visualizer - entry point.

    python main.py                       start the GUI
    python main.py --cli file.cpp        run the compiler core in the terminal
    python main.py --cli "int x = 1;"    (a literal source string also works)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.setrecursionlimit(6000)  # deep (but legal) trees are drawn recursively


def run_cli(arg: str) -> int:
    from compiler import compile_source
    from compiler.ast_nodes import count_nodes, format_tree

    path = Path(arg)
    source = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else arg
    result = compile_source(source)

    print("== Phase 1: Lexical analysis ==")
    for tok in result.lex.tokens:
        extra = f"  -> symbol #{tok.symbol}" if tok.symbol else ""
        print(f"  {tok.position:>7}  {tok.type.name:<15} {tok.lexeme!r}{extra}")
    print("\nSymbol table:")
    for sym in result.lex.symbols:
        print(f"  #{sym.index:<3} {sym.name:<14} {sym.category:<17} first {sym.first_line}:{sym.first_col}"
              f"  uses={len(sym.occurrences)}")
    for d in result.lex.diagnostics:
        print(f"  ! {d}")

    print("\n== Phase 2: Syntax analysis ==")
    if result.parse is None:
        print("  skipped (lexical errors)")
        return 1
    print(f"  {len(result.parse.trace)} parsing steps")
    for err in result.parse.errors:
        print(f"  ! {err}")
    if result.parse.ok:
        print(f"\nParse tree ({count_nodes(result.parse.parse_tree)} nodes) - AST ({count_nodes(result.parse.ast)} nodes):")
        print(format_tree(result.parse.ast))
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
