"""Symbol table, built by the lexer.

Every time the scanner finds a word it first does a LOOKUP:

* the word is a reserved word  -> it is a keyword token, the table is untouched
* the word is already in the table -> only one more occurrence is recorded
* the word is new -> it is INSERTed and gets the next entry number

The token then carries the entry number instead of a copy of the name -
exactly the <id, entry-number> pairs from the textbooks. Every lookup and
insert is written to `ops`, so the GUI can replay the table operations.

Type, scope and address are not known to the scanner. They live in the
scoped symbol table (`compiler/scopes.py`), which is built after parsing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator, Optional

# Names that come from the C++ standard library, not from the user's program.
LIBRARY_NAMES = frozenset(
    {"std", "cout", "cin", "cerr", "endl", "string", "getline", "vector", "printf", "scanf"}
)

MAX_OPS = 3000  # the operations log stops growing here (huge programs)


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


@dataclass(frozen=True)
class SymbolOp:
    """One table operation, e.g. `lookup(rate) -> not found`, then `insert(rate) -> #3`."""

    step: int
    op: str  # "lookup" | "insert"
    name: str
    found: bool  # lookup: was it there? (insert: always False)
    result: str  # human-readable outcome
    line: int
    col: int
    index: int = 0  # entry number involved (0 = none)
    keyword: bool = False


class SymbolTable:
    def __init__(self) -> None:
        self._by_name: dict[str, Symbol] = {}
        self.ops: list[SymbolOp] = []
        self.ops_truncated = False

    # ------------------------------------------------------------ operations
    def _log(self, op: str, name: str, found: bool, result: str, line: int, col: int,
             index: int = 0, keyword: bool = False) -> None:
        if len(self.ops) >= MAX_OPS:
            self.ops_truncated = True
            return
        self.ops.append(SymbolOp(len(self.ops) + 1, op, name, found, result, line, col, index, keyword))

    def note_keyword(self, name: str, line: int, col: int) -> None:
        """lookup(word) hit a reserved word: no table entry is created."""
        self._log("lookup", name, True, "found: reserved word (keyword)", line, col, keyword=True)

    def lookup(self, name: str) -> Optional[Symbol]:
        return self._by_name.get(name)

    def install(self, name: str, line: int, col: int) -> Symbol:
        """lookup(name); if missing, insert(name). Records the occurrence."""
        sym = self._by_name.get(name)
        if sym is None:
            self._log("lookup", name, False, "not found", line, col)
            sym = Symbol(
                index=len(self._by_name) + 1, name=name, first_line=line, first_col=col,
                library=name in LIBRARY_NAMES,
            )
            self._by_name[name] = sym
            self._log("insert", name, False, f"inserted as entry #{sym.index}", line, col, sym.index)
        else:
            self._log("lookup", name, True, f"found: entry #{sym.index}", line, col, sym.index)
        sym.occurrences.append((line, col))
        return sym

    def get(self, name: str) -> Optional[Symbol]:
        return self._by_name.get(name)

    def __iter__(self) -> Iterator[Symbol]:
        return iter(self._by_name.values())

    def __len__(self) -> int:
        return len(self._by_name)
