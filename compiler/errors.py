"""Diagnostics shared by all phases."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CompileError:
    """A problem found while compiling.

    `line` and `col` are 1-based; `length` is the number of source characters
    the problem covers (the GUI highlights that range). `severity` is
    "error" (stops the next phase) or "warning" (informational).
    """

    phase: str  # "lexical", "syntax", ...
    message: str
    line: int
    col: int
    length: int = 1
    severity: str = "error"

    @property
    def is_error(self) -> bool:
        return self.severity == "error"

    def __str__(self) -> str:
        return f"[{self.phase} {self.severity}] line {self.line}, col {self.col}: {self.message}"
