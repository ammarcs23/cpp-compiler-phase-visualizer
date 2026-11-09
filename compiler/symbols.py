"""Symbol table, built by the lexer.

Every time the scanner finds an identifier it "installs" it here. The first
sighting creates an entry; later sightings only record one more occurrence.
The token then carries the entry number instead of a copy of the name -
exactly the <id, entry-number> pairs from the textbooks.

Type, scope and similar attributes are not known yet. A later phase
(semantic analysis) will fill `type` and `scope`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator, Optional

# Names that come from the C++ standard library, not from the user's program.
LIBRARY_NAMES = frozenset(
    {"std", "cout", "cin", "cerr", "endl", "string", "getline", "vector", "printf", "scanf"}
)


@dataclass
class Symbol:
    index: int  # 1-based entry number
    name: str
    first_line: int
    first_col: int
    occurrences: list[tuple[int, int]] = field(default_factory=list)  # (line, col)
    library: bool = False
    # filled by later phases
    type: Optional[str] = None
    scope: Optional[str] = None

    @property
    def category(self) -> str:
        return "std library name" if self.library else "identifier"

    @property
    def lines(self) -> list[int]:
        seen: list[int] = []
        for line, _col in self.occurrences:
            if line not in seen:
                seen.append(line)
        return seen


class SymbolTable:
    def __init__(self) -> None:
        self._by_name: dict[str, Symbol] = {}

    def install(self, name: str, line: int, col: int) -> Symbol:
        sym = self._by_name.get(name)
        if sym is None:
            sym = Symbol(
                index=len(self._by_name) + 1, name=name, first_line=line, first_col=col,
                library=name in LIBRARY_NAMES,
            )
            self._by_name[name] = sym
        sym.occurrences.append((line, col))
        return sym

    def get(self, name: str) -> Optional[Symbol]:
        return self._by_name.get(name)

    def __iter__(self) -> Iterator[Symbol]:
        return iter(self._by_name.values())

    def __len__(self) -> int:
        return len(self._by_name)
