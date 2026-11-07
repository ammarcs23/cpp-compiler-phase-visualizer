"""Diagnostics shared by all phases."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CompileError:
    """A single problem found while compiling.

    `line` is 1-based, `col` is 1-based, `length` is the number of source
    characters the problem covers (used by the GUI to highlight it).
    """

    phase: str  # "lexical", "syntax", ... (one per compiler phase)
    message: str
    line: int
    col: int
    length: int = 1

    def __str__(self) -> str:
        return f"[{self.phase}] line {self.line}, col {self.col}: {self.message}"
