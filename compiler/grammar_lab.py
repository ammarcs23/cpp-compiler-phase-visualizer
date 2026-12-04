"""Grammar Lab: the parsing theory of Lectures 5-9 for ANY grammar you type.

Given a context-free grammar it can

* remove left recursion and left-factor the grammar          (Lecture 8)
* compute FIRST and FOLLOW sets, step by step                 (Lecture 9)
* build the LL(1) parsing table and run the predictive parser (Lecture 8/9)
* run a bottom-up shift-reduce (SLR(1)) parser                (Lecture 6)
* run a top-down parser WITH backtracking                     (Lecture 8)
* find every parse tree of a string, i.e. test ambiguity      (Lecture 5/7)
* write the leftmost and rightmost derivation of a string     (Lecture 5)

Grammar notation:   A -> alpha | beta      (`->`, `→` or `::=`)
Upper-case names are non-terminals, everything else is a terminal. The empty
string is written  ε  (or eps / epsilon / ∈). The first rule's left side is the
start symbol.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterator, Optional

from .ast_nodes import TreeNode
from .derivation import derive

EPS = "ε"
END = "$"
_EPS_WORDS = {"ε", "ϵ", "∈", "eps", "epsilon", "Є", "λ", "lambda"}
_ARROWS = ("::=", ":=", "->", "→")
MAX_STEPS = 3000
MAX_STATES = 250


class GrammarError(Exception):
    pass


# ============================================================================ grammar
@dataclass
class Grammar:
    start: str
    rules: dict[str, list[tuple[str, ...]]]  # insertion order = order of the rules

    @property
    def nonterminals(self) -> list[str]:
        return list(self.rules)

    @property
    def terminals(self) -> list[str]:
        seen: list[str] = []
        for alts in self.rules.values():
            for alt in alts:
                for sym in alt:
                    if sym not in self.rules and sym not in seen:
                        seen.append(sym)
        return seen

    def is_nt(self, sym: str) -> bool:
        return sym in self.rules

    def productions(self) -> list[tuple[str, tuple[str, ...]]]:
        return [(a, alt) for a, alts in self.rules.items() for alt in alts]

    def copy(self) -> "Grammar":
        return Grammar(self.start, {a: list(alts) for a, alts in self.rules.items()})

    def text(self) -> str:
        lines = []
        for a, alts in self.rules.items():
            rhs = " | ".join(" ".join(alt) if alt else EPS for alt in alts)
            lines.append(f"{a} → {rhs}")
        return "\n".join(lines)


def fmt_prod(lhs: str, rhs: tuple[str, ...]) -> str:
    return f"{lhs} → {' '.join(rhs) if rhs else EPS}"


_NT_CHARS = re.compile(r"[A-Z]\d*'*")
_NT_WORD = re.compile(r"^[A-Z][A-Za-z0-9_]*'*$")


def _split_alternatives(rhs: str, mode: str = "chars") -> list[str]:
    """Split on '|'. In letter mode ' / ' also separates alternatives (the lecture slides write
    A -> abc / def); in word mode a '/' is an ordinary terminal (division)."""
    pattern = r"\||｜|\s/\s" if mode == "chars" else r"\||｜"
    return [p.strip() for p in re.split(pattern, rhs)]


def _detect_mode(rhs_alts: list[str]) -> str:
    """'chars' when symbols are written without blanks (aBDh, T+E, BD), else 'words'."""
    for alt in rhs_alts:
        for word in alt.split():
            if word in _EPS_WORDS or (len(word) > 1 and word[0] in "'\"" and word[-1] == word[0]):
                continue
            core = word.rstrip("'")
            if re.fullmatch(r"[A-Z]\d*", core) or re.fullmatch(r"[A-Z][a-z0-9_]+", core):
                continue  # E, E', T1, Expr: one non-terminal
            if any(c.isupper() for c in word):
                return "chars"  # aBDh, T+E, BD
    return "words"


def _symbols(alt: str, mode: str) -> tuple[str, ...]:
    alt = alt.strip()
    if alt in _EPS_WORDS or alt == "":
        return ()
    out: list[str] = []
    if mode == "words":
        for word in alt.split():
            if word in _EPS_WORDS:
                continue
            if len(word) > 2 and word[0] in "'\"" and word[-1] == word[0]:
                word = word[1:-1]
            out.append(word)
        return tuple(out)
    i = 0
    while i < len(alt):
        ch = alt[i]
        if ch.isspace():
            i += 1
        elif ch in _EPS_WORDS:
            i += 1
        elif ch in "'\"" and alt.find(ch, i + 1) > i:
            j = alt.find(ch, i + 1)
            out.append(alt[i + 1 : j])
            i = j + 1
        elif ch.isupper():
            m = _NT_CHARS.match(alt, i)
            out.append(m.group(0))
            i = m.end()
        else:
            out.append(ch)
            i += 1
    return tuple(out)


def resolve_mode(text: str, mode: str = "auto") -> str:
    if mode in ("words", "chars"):
        return mode
    alts: list[str] = []
    for raw in text.splitlines():
        arrow = next((a for a in _ARROWS if a in raw), None)
        if arrow:
            alts += _split_alternatives(raw.split(arrow, 1)[1], "chars")
    return _detect_mode(alts)


def parse_grammar(text: str, mode: str = "auto") -> tuple[Grammar, str]:
    """Parse grammar text. Returns (grammar, symbol mode that was used)."""
    used = resolve_mode(text, mode)
    rules: dict[str, list[tuple[str, ...]]] = {}
    current: Optional[str] = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        arrow = next((a for a in _ARROWS if a in line), None)
        if line.startswith("|") and current is not None:
            rhs = line[1:]
        elif arrow is None:
            raise GrammarError(f"Line {lineno}: expected a rule like  A -> a B | c   (found: {line!r})")
        else:
            lhs, rhs = (x.strip() for x in line.split(arrow, 1))
            if not re.fullmatch(r"[A-Z][A-Za-z0-9_]*'*", lhs):
                raise GrammarError(
                    f"Line {lineno}: the left side {lhs!r} must be a non-terminal (start with a capital letter)")
            current = lhs
            rules.setdefault(lhs, [])
        for alt in _split_alternatives(rhs, used):
            prod = _symbols(alt, used)
            if prod not in rules[current]:
                rules[current].append(prod)
    if not rules:
        raise GrammarError("The grammar is empty. Write rules like:  E -> E + T | T")
    start = next(iter(rules))
    # in 'words' mode a capitalised word that has no rule of its own is still a terminal
    g = Grammar(start, rules)
    return g, used


def tokenize_input(text: str, mode: str) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if mode == "chars":
        return [c for c in text if not c.isspace()]
    return re.findall(r"[A-Za-z_]\w*|\d+(?:\.\d+)?|\S", text) if " " not in text.strip() \
        else text.split()


# ============================================================ left recursion / factoring
def _fresh(g: Grammar, base: str) -> str:
    name = base + "'"
    while name in g.rules:
        name += "'"
    return name


def has_left_recursion(g: Grammar) -> bool:
    """True if some non-terminal can derive itself as the leftmost symbol (direct or indirect)."""
    nullable = _nullable(g)
    edges: dict[str, set[str]] = {a: set() for a in g.rules}
    for a, alts in g.rules.items():
        for alt in alts:
            for sym in alt:
                if g.is_nt(sym):
                    edges[a].add(sym)
                if sym not in nullable:
                    break
    for start in g.rules:
        seen, stack = set(), list(edges[start])
        while stack:
            cur = stack.pop()
            if cur == start:
                return True
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(edges[cur])
    return False


def eliminate_left_recursion(g: Grammar) -> tuple[Grammar, list[str]]:
    """Immediate and indirect left recursion (the textbook ordering algorithm)."""
    log: list[str] = []
    rules = {a: list(alts) for a, alts in g.rules.items()}
    order = list(rules)
    out_order: list[str] = []
    new = Grammar(g.start, rules)
    for i, ai in enumerate(order):
        for aj in order[:i]:
            replaced = False
            alts: list[tuple[str, ...]] = []
            for alt in rules[ai]:
                if alt and alt[0] == aj:
                    replaced = True
                    for beta in rules[aj]:
                        alts.append(beta + alt[1:])
                else:
                    alts.append(alt)
            if replaced:
                log.append(f"Indirect recursion: in {ai}, replace the leading {aj} by its alternatives.")
                log.append(f"    {ai} → " + " | ".join(" ".join(a) if a else EPS for a in alts))
                rules[ai] = alts
        recursive = [alt[1:] for alt in rules[ai] if alt and alt[0] == ai]
        others = [alt for alt in rules[ai] if not (alt and alt[0] == ai)]
        out_order.append(ai)
        if not recursive:
            log.append(f"{ai}: no left recursion - unchanged.")
            continue
        prime = _fresh(new, ai)
        if not others:
            log.append(f"{ai}: every alternative starts with {ai}, so it derives no string at all.")
            continue
        alpha = " | ".join(" ".join(a) if a else EPS for a in recursive)
        beta = " | ".join(" ".join(a) if a else EPS for a in others)
        log.append(f"{ai}: left recursive.   A → A α | β   with   α = {alpha}   β = {beta}")
        log.append("    rewrite as   A → β A'   and   A' → α A' | ε")
        rules[ai] = [alt + (prime,) for alt in others]
        rules[prime] = [alt + (prime,) for alt in recursive] + [()]
        out_order.append(prime)
        log.append(f"    {ai} → " + " | ".join(" ".join(a) for a in rules[ai]))
        log.append(f"    {prime} → " + " | ".join(" ".join(a) if a else EPS for a in rules[prime]))
    new.rules = {a: rules[a] for a in out_order}
    if not any("left recursive" in line or "Indirect" in line for line in log):
        log.append("Nothing to do: the grammar has no left recursion.")
    return new, log


def _common_prefix(alts: list[tuple[str, ...]]) -> tuple[str, ...]:
    prefix = alts[0]
    for alt in alts[1:]:
        n = 0
        while n < len(prefix) and n < len(alt) and prefix[n] == alt[n]:
            n += 1
        prefix = prefix[:n]
    return prefix


def left_factor(g: Grammar) -> tuple[Grammar, list[str]]:
    log: list[str] = []
    rules = {a: list(alts) for a, alts in g.rules.items()}
    new = Grammar(g.start, rules)
    changed = True
    rounds = 0
    while changed and rounds < 40:
        changed = False
        rounds += 1
        for a in list(rules):
            groups: dict[str, list[tuple[str, ...]]] = {}
            for alt in rules[a]:
                if alt:
                    groups.setdefault(alt[0], []).append(alt)
            for first, group in groups.items():
                if len(group) < 2:
                    continue
                prefix = _common_prefix(group)
                prime = _fresh(new, a)
                tails = [alt[len(prefix):] for alt in group]
                log.append(f"{a}: the alternatives " + ", ".join(" ".join(x) for x in group)
                           + f" all start with '{' '.join(prefix)}'.")
                log.append(f"    factor it out:  {a} → {' '.join(prefix)} {prime}  and  {prime} → "
                           + " | ".join(" ".join(t) if t else EPS for t in tails))
                rules[a] = [alt for alt in rules[a] if alt not in group] + [prefix + (prime,)]
                rules[prime] = tails
                new.rules = rules
                changed = True
                break
            if changed:
                break
    if not log:
        log.append("Nothing to do: no two alternatives of a rule start with the same symbol.")
    # keep the primes right after their parents
    ordered: dict[str, list[tuple[str, ...]]] = {}
    for a in rules:
        if a.endswith("'") and a.rstrip("'") in rules:
            continue
        ordered[a] = rules[a]
        child = a + "'"
        while child in rules:
            ordered[child] = rules[child]
            child += "'"
    for a in rules:
        ordered.setdefault(a, rules[a])
    new.rules = ordered
    return new, log


# ========================================================================= FIRST / FOLLOW
def _nullable(g: Grammar) -> set[str]:
    nullable: set[str] = set()
    changed = True
    while changed:
        changed = False
        for a, alts in g.rules.items():
            if a not in nullable and any(all(s in nullable for s in alt) for alt in alts):
                nullable.add(a)
                changed = True
    return nullable


def first_of_seq(seq: tuple[str, ...], first: dict[str, set[str]], g: Grammar) -> set[str]:
    out: set[str] = set()
    for sym in seq:
        if not g.is_nt(sym):
            out.add(sym)
            return out
        out |= first[sym] - {EPS}
        if EPS not in first[sym]:
            return out
    out.add(EPS)
    return out


@dataclass
class FirstFollow:
    first: dict[str, set[str]]
    follow: dict[str, set[str]]
    log: list[str]


def first_follow(g: Grammar) -> FirstFollow:
    log: list[str] = []
    first: dict[str, set[str]] = {a: set() for a in g.rules}
    log.append("FIRST(a) = {a} for every terminal a.  FIRST(A) is built from the rules, repeated until nothing changes.")
    changed, rnd = True, 0
    while changed:
        changed, rnd = False, rnd + 1
        for a, alts in g.rules.items():
            for alt in alts:
                add = first_of_seq(alt, first, g)
                fresh = add - first[a]
                if fresh:
                    first[a] |= fresh
                    changed = True
                    why = "ε production" if not alt else f"{fmt_prod(a, alt)}"
                    log.append(f"  pass {rnd}: FIRST({a}) gains {{{', '.join(sorted(fresh))}}}   from {why}")
    follow: dict[str, set[str]] = {a: set() for a in g.rules}
    follow[g.start].add(END)
    log.append("")
    log.append(f"FOLLOW({g.start}) starts as {{$}} (rule 1). For every  A → α B β :")
    log.append("  FOLLOW(B) gets FIRST(β) - ε   (rule 3);  if β can vanish, also FOLLOW(A)   (rule 2).")
    changed, rnd = True, 0
    while changed:
        changed, rnd = False, rnd + 1
        for a, alts in g.rules.items():
            for alt in alts:
                for i, sym in enumerate(alt):
                    if not g.is_nt(sym):
                        continue
                    beta = alt[i + 1:]
                    fb = first_of_seq(beta, first, g)
                    add = fb - {EPS}
                    reason = f"FIRST({' '.join(beta) or EPS}) in {fmt_prod(a, alt)}"
                    if EPS in fb:
                        add = add | follow[a]
                        reason = f"FOLLOW({a}) in {fmt_prod(a, alt)}" if not (fb - {EPS}) else \
                            f"FIRST({' '.join(beta)}) and FOLLOW({a}) in {fmt_prod(a, alt)}"
                    fresh = add - follow[sym]
                    if fresh:
                        follow[sym] |= fresh
                        changed = True
                        log.append(f"  pass {rnd}: FOLLOW({sym}) gains {{{', '.join(sorted(fresh))}}}   from {reason}")
    return FirstFollow(first, follow, log)


# ======================================================================= LL(1) table
@dataclass
class LL1Table:
    table: dict[tuple[str, str], list[tuple[str, ...]]]
    columns: list[str]
    conflicts: list[tuple[str, str, list[tuple[str, ...]]]]

    @property
    def is_ll1(self) -> bool:
        return not self.conflicts


def build_ll1(g: Grammar, ff: FirstFollow) -> LL1Table:
    table: dict[tuple[str, str], list[tuple[str, ...]]] = {}
    for a, alts in g.rules.items():
        for alt in alts:
            f = first_of_seq(alt, ff.first, g)
            for t in sorted(f - {EPS}):
                table.setdefault((a, t), []).append(alt)
            if EPS in f:
                for t in sorted(ff.follow[a]):
                    cell = table.setdefault((a, t), [])
                    if alt not in cell:
                        cell.append(alt)
    cols = [t for t in g.terminals if t != EPS] + [END]
    conflicts = [(a, t, cell) for (a, t), cell in table.items() if len(cell) > 1]
    return LL1Table(table, cols, conflicts)


def ll1_conditions(g: Grammar, table_after_cleanup: LL1Table, original: Grammar) -> list[str]:
    lines = []
    lines.append(f"{'✔' if not has_left_recursion(original) else '✖'}  No left recursion"
                 + ("" if not has_left_recursion(original) else "   (removed in the cleaned grammar)"))
    needs_factor = any(
        len({alt[0] for alt in alts if alt}) < len([alt for alt in alts if alt])
        for alts in original.rules.values()
    )
    lines.append(f"{'✔' if not needs_factor else '✖'}  Left factored"
                 + ("" if not needs_factor else "   (fixed in the cleaned grammar)"))
    lines.append(f"{'✔' if table_after_cleanup.is_ll1 else '✖'}  Every table cell holds at most one production"
                 + ("" if table_after_cleanup.is_ll1 else "   → the grammar is NOT LL(1)"))
    return lines


@dataclass
class ParseRow:
    step: int
    stack: str
    input: str
    action: str


@dataclass
class ParseOutcome:
    rows: list[ParseRow]
    accepted: bool
    message: str
    tree: Optional[TreeNode] = None
    notes: list[str] = field(default_factory=list)


def _leaf(sym: str) -> TreeNode:
    return TreeNode(sym, "terminal")


def predictive_parse(g: Grammar, tbl: LL1Table, tokens: list[str]) -> ParseOutcome:
    root = TreeNode(g.start, "nonterminal")
    stack: list[tuple[str, TreeNode]] = [(END, _leaf(END)), (g.start, root)]  # top = last
    data = tokens + [END]
    pos = 0
    rows: list[ParseRow] = []
    step = 0
    while True:
        step += 1
        top, node = stack[-1]
        shown_stack = " ".join(s for s, _ in reversed(stack))
        shown_input = " ".join(data[pos:])
        a = data[pos]
        if step > MAX_STEPS:
            return ParseOutcome(rows, False, f"Stopped after {MAX_STEPS} steps.")
        if top == END:
            ok = a == END
            rows.append(ParseRow(step, shown_stack, shown_input, "ACCEPT" if ok else f"ERROR: input left over at '{a}'"))
            return ParseOutcome(rows, ok, "Accepted: the input is in the language." if ok else
                                f"Rejected: unexpected '{a}' after the parser finished.", root if ok else None)
        if not g.is_nt(top):
            if top == a:
                rows.append(ParseRow(step, shown_stack, shown_input, f"match '{a}'"))
                stack.pop()
                pos += 1
                continue
            rows.append(ParseRow(step, shown_stack, shown_input, f"ERROR: expected '{top}' but found '{a}'"))
            return ParseOutcome(rows, False, f"Rejected: expected '{top}' but found '{a}'.")
        cell = tbl.table.get((top, a))
        if not cell:
            rows.append(ParseRow(step, shown_stack, shown_input, f"ERROR: M[{top}, {a}] is empty"))
            return ParseOutcome(rows, False, f"Rejected: the table has no entry M[{top}, {a}].")
        prod = cell[0]
        note = f"output {fmt_prod(top, prod)}" + (f"    (conflict: {len(cell)} choices, took the first)" if len(cell) > 1 else "")
        rows.append(ParseRow(step, shown_stack, shown_input, note))
        stack.pop()
        if prod:
            kids = [TreeNode(s, "nonterminal" if g.is_nt(s) else "terminal") for s in prod]
            node.children = kids
            for s, kid in reversed(list(zip(prod, kids))):
                stack.append((s, kid))
        else:
            node.children = [TreeNode(EPS, "terminal")]


# ============================================================================ SLR(1)
@dataclass
class SLRTables:
    aug_start: str
    prods: list[tuple[str, tuple[str, ...]]]  # index 0 = augmented production
    states: list[list[tuple[int, int]]]  # items as (production index, dot)
    action: dict[tuple[int, str], list[str]]
    goto: dict[tuple[int, str], int]
    conflicts: list[str]
    columns: list[str]
    nt_columns: list[str]
    truncated: bool = False

    def item_text(self, item: tuple[int, int]) -> str:
        lhs, rhs = self.prods[item[0]]
        syms = list(rhs)
        syms.insert(item[1], "•")
        return f"{lhs} → {' '.join(syms) if syms != ['•'] else '•'}"


def build_slr(g: Grammar, ff: FirstFollow) -> SLRTables:
    aug = g.start + "'"
    while aug in g.rules:
        aug += "'"
    prods: list[tuple[str, tuple[str, ...]]] = [(aug, (g.start,))] + g.productions()
    by_lhs: dict[str, list[int]] = {}
    for i, (lhs, _) in enumerate(prods):
        by_lhs.setdefault(lhs, []).append(i)
    nts = set(g.rules) | {aug}

    def closure(items: set[tuple[int, int]]) -> frozenset[tuple[int, int]]:
        result = set(items)
        stack = list(items)
        while stack:
            p, dot = stack.pop()
            rhs = prods[p][1]
            if dot < len(rhs) and rhs[dot] in nts:
                for q in by_lhs.get(rhs[dot], []):
                    item = (q, 0)
                    if item not in result:
                        result.add(item)
                        stack.append(item)
        return frozenset(result)

    start = closure({(0, 0)})
    states: list[frozenset[tuple[int, int]]] = [start]
    index = {start: 0}
    trans: dict[tuple[int, str], int] = {}
    truncated = False
    i = 0
    while i < len(states):
        moves: dict[str, set[tuple[int, int]]] = {}
        for p, dot in sorted(states[i]):
            rhs = prods[p][1]
            if dot < len(rhs):
                moves.setdefault(rhs[dot], set()).add((p, dot + 1))
        for sym, kernel in moves.items():
            target = closure(kernel)
            if target not in index:
                if len(states) >= MAX_STATES:
                    truncated = True
                    continue
                index[target] = len(states)
                states.append(target)
            trans[(i, sym)] = index[target]
        i += 1

    action: dict[tuple[int, str], list[str]] = {}
    goto: dict[tuple[int, str], int] = {}

    def put(state: int, sym: str, act: str) -> None:
        cell = action.setdefault((state, sym), [])
        if act not in cell:
            cell.append(act)

    for (s, sym), t in trans.items():
        if sym in nts:
            goto[(s, sym)] = t
        else:
            put(s, sym, f"s{t}")
    for s, items in enumerate(states):
        for p, dot in items:
            lhs, rhs = prods[p]
            if dot == len(rhs):
                if p == 0:
                    put(s, END, "acc")
                else:
                    for t in sorted(ff.follow[lhs]):
                        put(s, t, f"r{p}")
    conflicts = []
    for (s, sym), cell in sorted(action.items()):
        if len(cell) > 1:
            kind = "shift/reduce" if any(c.startswith("s") for c in cell) else "reduce/reduce"
            conflicts.append(f"state {s}, on '{sym}': {kind} conflict  {' / '.join(cell)}")
    cols = [t for t in g.terminals if t != EPS] + [END]
    return SLRTables(aug, prods, [sorted(x) for x in states], action, goto, conflicts, cols,
                     [a for a in g.rules], truncated)


def slr_parse(g: Grammar, tbl: SLRTables, tokens: list[str]) -> ParseOutcome:
    data = tokens + [END]
    pos = 0
    states = [0]
    symbols: list[str] = []
    nodes: list[TreeNode] = []
    rows: list[ParseRow] = []
    notes: list[str] = []
    step = 0
    while True:
        step += 1
        if step > MAX_STEPS:
            return ParseOutcome(rows, False, f"Stopped after {MAX_STEPS} steps.", notes=notes)
        s, a = states[-1], data[pos]
        stack_txt = " ".join([str(states[0])] + [f"{sym} {st}" for sym, st in zip(symbols, states[1:])])
        cell = tbl.action.get((s, a))
        shown_input = " ".join(data[pos:])
        if not cell:
            rows.append(ParseRow(step, stack_txt, shown_input, f"ERROR: no action for state {s} on '{a}'"))
            return ParseOutcome(rows, False, f"Rejected: no action in state {s} on '{a}'.", notes=notes)
        choice = next((c for c in cell if c.startswith("s")), cell[0])  # prefer shift
        if len(cell) > 1:
            notes.append(f"step {step}: conflict {' / '.join(cell)} in state {s} on '{a}' - chose {choice}")
        if choice == "acc":
            rows.append(ParseRow(step, stack_txt, shown_input, "ACCEPT"))
            return ParseOutcome(rows, True, "Accepted: the input is in the language.",
                                nodes[0] if nodes else None, notes)
        if choice[0] == "s":
            t = int(choice[1:])
            rows.append(ParseRow(step, stack_txt, shown_input, f"shift '{a}', go to state {t}"))
            symbols.append(a)
            nodes.append(_leaf(a))
            states.append(t)
            pos += 1
            continue
        p = int(choice[1:])
        lhs, rhs = tbl.prods[p]
        n = len(rhs)
        kids = nodes[len(nodes) - n:] if n else []
        node = TreeNode(lhs, "nonterminal", kids if n else [TreeNode(EPS, "terminal")])
        if n:
            del symbols[-n:], nodes[-n:], states[-n:]
        goto_state = tbl.goto.get((states[-1], lhs))
        rows.append(ParseRow(step, stack_txt, shown_input,
                             f"reduce by {fmt_prod(lhs, rhs)}   (handle = {' '.join(rhs) or EPS})"))
        if goto_state is None:
            return ParseOutcome(rows, False, f"Rejected: no goto for state {states[-1]} on {lhs}.", notes=notes)
        symbols.append(lhs)
        nodes.append(node)
        states.append(goto_state)


# ====================================================================== backtracking
@dataclass
class BacktrackOutcome:
    rows: list[tuple[int, str, str, str]]  # step, production / symbol, remaining input, action and result
    accepted: bool
    message: str
    tree: Optional[TreeNode]
    backtracks: int


class _StepLimit(Exception):
    pass


def backtrack_parse(g: Grammar, tokens: list[str]) -> BacktrackOutcome:
    rows: list[tuple[int, str, str, str]] = []
    n = len(tokens)
    counters = {"back": 0}
    active: set[tuple[str, int]] = set()

    def remaining(pos: int) -> str:
        return " ".join(tokens[pos:]) if pos < n else "(empty)"

    def log(what: str, pos: int, result: str) -> None:
        if len(rows) >= MAX_STEPS:
            raise _StepLimit
        rows.append((len(rows) + 1, what, remaining(pos), result))

    def parse_sym(sym: str, pos: int) -> Iterator[tuple[int, TreeNode]]:
        if not g.is_nt(sym):
            if pos < n and tokens[pos] == sym:
                log(f"match '{sym}'", pos, f"Match '{sym}' with the input. Advance the pointer.")
                yield pos + 1, _leaf(sym)
            else:
                found = tokens[pos] if pos < n else "end of input"
                log(f"expect '{sym}'", pos, f"Mismatch! '{sym}' does not match '{found}'. Dead end.")
            return
        key = (sym, pos)
        if key in active:
            log(f"expand {sym}", pos, f"LEFT RECURSION: {sym} is called again at the same input position - "
                                       "this would loop forever. Branch abandoned.")
            return
        active.add(key)
        try:
            alts = g.rules[sym]
            for k, alt in enumerate(alts):
                log(f"try {fmt_prod(sym, alt)}", pos, f"Try alternative {k + 1} of {len(alts)} for {sym}.")
                for end, kids in parse_seq(alt, 0, pos):
                    yield end, TreeNode(sym, "nonterminal", kids or [TreeNode(EPS, "terminal")])
                counters["back"] += 1
                if k + 1 < len(alts):
                    log(f"BACKTRACK to {sym}", pos, f"Reset the input pointer. Try the next alternative of {sym}.")
                else:
                    log(f"BACKTRACK from {sym}", pos, f"No alternative of {sym} fits here. Go back further.")
        finally:
            active.discard(key)

    def parse_seq(alt: tuple[str, ...], i: int, pos: int) -> Iterator[tuple[int, list[TreeNode]]]:
        if i == len(alt):
            yield pos, []
            return
        for p1, node in parse_sym(alt[i], pos):
            for p2, rest in parse_seq(alt, i + 1, p1):
                yield p2, [node] + rest

    try:
        for end, tree in parse_sym(g.start, 0):
            if end == n:
                log("SUCCESS", end, "The entire input is matched. A valid parse tree was found.")
                return BacktrackOutcome(rows, True, "Accepted.", tree, counters["back"])
            log(f"{g.start} matched a prefix", end, "Input is left over - not a complete parse. Backtrack.")
        return BacktrackOutcome(rows, False, "Rejected: every choice was tried and none matches the input.",
                                None, counters["back"])
    except _StepLimit:
        return BacktrackOutcome(rows, False, f"Stopped after {MAX_STEPS} steps (the search is too long - "
                                             "this is the cost of backtracking).", None, counters["back"])
    except RecursionError:
        return BacktrackOutcome(rows, False, "Stopped: recursion too deep (left recursion?).", None, counters["back"])


# ========================================================================== ambiguity
def all_parse_trees(g: Grammar, tokens: list[str], limit: int = 6) -> tuple[list[TreeNode], bool]:
    """Every parse tree of `tokens` (at most `limit`). Second value: True if the search was cut short."""
    n = len(tokens)
    memo: dict[tuple[str, int, int], list[TreeNode]] = {}
    active: set[tuple[str, int, int]] = set()
    work = {"ops": 0}
    cut = {"hit": False}

    def trees(sym: str, i: int, j: int) -> list[TreeNode]:
        key = (sym, i, j)
        if key in memo:
            return memo[key]
        if key in active:
            return []
        active.add(key)
        found: list[TreeNode] = []
        for alt in g.rules[sym]:
            for kids in seq(alt, 0, i, j):
                found.append(TreeNode(sym, "nonterminal", kids or [TreeNode(EPS, "terminal")]))
                if len(found) >= limit:
                    break
            if len(found) >= limit:
                break
        active.discard(key)
        memo[key] = found
        return found

    def seq(alt: tuple[str, ...], k: int, i: int, j: int) -> Iterator[list[TreeNode]]:
        work["ops"] += 1
        if work["ops"] > 120_000:
            cut["hit"] = True
            return
        if k == len(alt):
            if i == j:
                yield []
            return
        sym = alt[k]
        if not g.is_nt(sym):
            if i < j and tokens[i] == sym:
                for rest in seq(alt, k + 1, i + 1, j):
                    yield [_leaf(sym)] + rest
            return
        for m in range(i, j + 1):
            for t in trees(sym, i, m):
                for rest in seq(alt, k + 1, m, j):
                    yield [t] + rest

    result = trees(g.start, 0, n)
    return result, cut["hit"] or len(result) >= limit


def tree_text(node: TreeNode) -> str:
    lines = [node.label]

    def walk(cur: TreeNode, prefix: str) -> None:
        for i, kid in enumerate(cur.children):
            last = i == len(cur.children) - 1
            lines.append(prefix + ("└── " if last else "├── ") + kid.label)
            walk(kid, prefix + ("    " if last else "│   "))

    walk(node, "")
    return "\n".join(lines)


def _yield_count(node: TreeNode) -> int:
    if not node.children:
        return 0 if node.label == EPS else 1
    return sum(_yield_count(k) for k in node.children)


def grouping(node: TreeNode) -> str:
    """Show how a tree groups an expression:  (x - (2 * y))."""
    kids = [k for k in node.children if k.label != EPS]
    if not kids:
        return node.label if node.kind == "terminal" else ""
    parts = [grouping(k) for k in kids]
    if len(kids) == 1:
        return parts[0]
    if len(kids) == 3 and kids[0].label == "(" and kids[2].label == ")":
        return parts[1]
    middle_is_operator = kids[1].kind == "terminal" or (
        kids[1].kind == "nonterminal" and _yield_count(kids[1]) == 1)
    if len(kids) == 3 and kids[0].kind == "nonterminal" and kids[2].kind == "nonterminal" \
            and middle_is_operator and kids[1].label not in ("(", ")"):
        return f"({parts[0]} {parts[1]} {parts[2]})"
    return " ".join(p for p in parts if p)


# ============================================================================ rendering
def render_table(headers: list[str], rows: list[list[str]], max_col: int = 44) -> str:
    def clip(s: str) -> str:
        return s if len(s) <= max_col else s[: max_col - 1] + "…"

    cells = [[clip(str(c)) for c in r] for r in rows]
    widths = [len(h) for h in headers]
    for r in cells:
        for i, c in enumerate(r):
            widths[i] = max(widths[i], len(c))
    line = "─┼─".join("─" * w for w in widths)
    out = [" │ ".join(h.ljust(w) for h, w in zip(headers, widths)), line]
    out += [" │ ".join(c.ljust(w) for c, w in zip(r, widths)) for r in cells]
    return "\n".join(out)


def _set(s: set[str]) -> str:
    order = sorted(s, key=lambda x: (x in (EPS, END), x))
    return "{ " + ", ".join(order) + " }" if order else "{ }"


@dataclass
class LabResult:
    grammar: Grammar
    mode: str
    cleaned: Grammar
    tokens: list[str]
    sections: dict[str, str]
    summary: list[str]


SECTION_ORDER = (
    "Cleanup", "First & Follow", "LL(1) Table", "Predictive Parse", "Derivations",
    "Shift-Reduce", "Backtracking", "Ambiguity",
)


def analyze(text: str, sentence: str = "", mode: str = "auto") -> LabResult:
    g, used = parse_grammar(text, mode)
    toks = tokenize_input(sentence, used)
    sections: dict[str, str] = {}
    summary: list[str] = []
    shown_input = " ".join(toks) if toks else "(empty string)"

    # ---- cleanup -----------------------------------------------------------------
    recursive = has_left_recursion(g)
    g1, log1 = eliminate_left_recursion(g)
    g2, log2 = left_factor(g1)
    sections["Cleanup"] = "\n".join([
        f"GRAMMAR YOU TYPED   (start symbol: {g.start}, symbols read as {'single letters' if used == 'chars' else 'words'})",
        g.text(), "",
        "STEP 1 - REMOVE LEFT RECURSION   (a top-down parser would loop forever on it)",
        *log1, "",
        "STEP 2 - LEFT FACTORING   (so one token of lookahead is enough to choose a rule)",
        *log2, "",
        "CLEANED GRAMMAR   (used by the LL(1) table and the predictive parser)",
        g2.text(),
    ])
    summary.append(f"Left recursion: {'yes - removed' if recursive else 'none'}")

    # ---- first & follow ---------------------------------------------------------
    ff = first_follow(g2)
    rows = [[a, _set(ff.first[a]), _set(ff.follow[a])] for a in g2.rules]
    terms_first = "FIRST(terminal) = the terminal itself."
    nullable = sorted(a for a in g2.rules if EPS in ff.first[a])
    sections["First & Follow"] = "\n".join([
        "Computed on the CLEANED grammar (Lecture 9: remove left recursion first).",
        "", g2.text(), "",
        render_table(["Non-terminal", "FIRST", "FOLLOW"], rows, 60), "",
        terms_first,
        f"Non-terminals that can vanish (ε in FIRST): {', '.join(nullable) if nullable else 'none'}", "",
        "HOW THEY WERE FOUND", *ff.log,
    ])

    # ---- LL(1) table -------------------------------------------------------------
    ll = build_ll1(g2, ff)
    trows = []
    for a in g2.rules:
        row = [a]
        for t in ll.columns:
            cell = ll.table.get((a, t), [])
            row.append(" ; ".join(fmt_prod(a, p) for p in cell))
        trows.append(row)
    conds = ll1_conditions(g2, ll, g)
    ll_text = [
        "CONDITIONS FOR LL(1)   (Lecture 9)", *conds, "",
        render_table(["M[A, a]"] + ll.columns, trows, 30), "",
        "Rule: for every  A → α :  put it under each terminal of FIRST(α);",
        "      if ε is in FIRST(α), put it under every terminal of FOLLOW(A) (including $).",
    ]
    if ll.conflicts:
        ll_text += ["", "CONFLICTS - this grammar is not LL(1):"]
        ll_text += [f"  M[{a}, {t}] has {len(c)} productions: " + "  |  ".join(fmt_prod(a, p) for p in c)
                    for a, t, c in ll.conflicts]
    sections["LL(1) Table"] = "\n".join(ll_text)
    summary.append("LL(1): yes" if ll.is_ll1 else f"LL(1): NO ({len(ll.conflicts)} conflict(s))")

    # ---- predictive parse -----------------------------------------------------------
    if not toks and sentence.strip() == "":
        pred_text = "Type a sentence in the Input box (for example  id + id * id ) to run the predictive parser."
        pred: Optional[ParseOutcome] = None
    else:
        pred = predictive_parse(g2, ll, toks)
        pred_text = "\n".join([
            f"Input: {shown_input}", "Stack is written with its TOP on the left; $ marks the bottom / end of input.", "",
            render_table(["Step", "Stack", "Input", "Action"],
                         [[str(r.step), r.stack, r.input, r.action] for r in pred.rows], 52), "",
            ("✔ " if pred.accepted else "✖ ") + pred.message,
        ])
        summary.append("Predictive parse: " + ("accepted" if pred.accepted else "rejected"))
    sections["Predictive Parse"] = pred_text

    # ---- derivations & ambiguity (any grammar) ------------------------------------------
    trees: list[TreeNode] = []
    cut = False
    if toks or sentence.strip():
        trees, cut = all_parse_trees(g, toks, 6)
    if not trees:
        sections["Derivations"] = ("Type a sentence of the grammar in the Input box to see its derivations."
                                   if not sentence.strip() else "The sentence is not in the language of the grammar, so it has no derivation.")
        sections["Ambiguity"] = ("Type a sentence in the Input box. A grammar is ambiguous if some sentence has more than one parse tree."
                                 if not sentence.strip() else "No parse tree: the sentence is not in the language.")
    else:
        first = trees[0]
        dl, dr = derive(first, "left"), derive(first, "right")
        sections["Derivations"] = "\n".join([
            f"Sentence: {shown_input}", "(Both derivations build the SAME parse tree - Lecture 5.)", "",
            "LEFTMOST DERIVATION  (always rewrites the leftmost non-terminal)",
            *[f"  {s.form}" + (f"        [{s.rule}]" if s.rule else "") for s in dl.steps], "",
            "RIGHTMOST DERIVATION  (always rewrites the rightmost non-terminal)",
            *[f"  {s.form}" + (f"        [{s.rule}]" if s.rule else "") for s in dr.steps], "",
            "PARSE TREE", tree_text(first),
        ])
        count = f"{len(trees)}{'+' if cut else ''}"
        head = (f"✖ AMBIGUOUS: this sentence has {count} different parse trees."
                if len(trees) > 1 else "✔ This sentence has exactly one parse tree.")
        parts = [f"Sentence: {shown_input}", head, ""]
        if len(trees) > 1:
            parts.append("Different trees give different meanings - the grouping shows how each one reads the sentence.")
            parts.append("Fix: write one non-terminal per precedence level (Lecture 7).")
            parts.append("")
        for i, t in enumerate(trees, 1):
            parts += [f"TREE {i}     grouping: {grouping(t)}", tree_text(t), ""]
        sections["Ambiguity"] = "\n".join(parts)
        summary.append("Ambiguity: " + ("AMBIGUOUS for this sentence" if len(trees) > 1 else "one tree for this sentence"))

    # ---- shift-reduce ---------------------------------------------------------------------
    try:
        ffo = first_follow(g)
        slr = build_slr(g, ffo)
        st_text = ["SLR(1) shift-reduce parser (a bottom-up LR parser, Lecture 6).",
                   "It SHIFTs input symbols onto a stack and REDUCEs a handle (the right side of a rule) to its left side.",
                   "", "AUGMENTED GRAMMAR"]
        st_text += [f"  ({i}) {fmt_prod(l, r)}" for i, (l, r) in enumerate(slr.prods)]
        st_text += ["", "STATES (LR(0) item sets)"]
        for i, items in enumerate(slr.states):
            st_text.append(f"  I{i}: " + "   ".join(slr.item_text(it) for it in items))
        acols = slr.columns
        arows = []
        for i in range(len(slr.states)):
            row = [str(i)]
            for t in acols:
                row.append("/".join(slr.action.get((i, t), [])))
            for a in slr.nt_columns:
                row.append(str(slr.goto[(i, a)]) if (i, a) in slr.goto else "")
            arows.append(row)
        st_text += ["", "ACTION / GOTO TABLE   (sN = shift to state N, rN = reduce by rule N, acc = accept)",
                    render_table(["state"] + acols + [f"goto {a}" for a in slr.nt_columns], arows, 18)]
        if slr.truncated:
            st_text.append(f"(only the first {MAX_STATES} states are built)")
        if slr.conflicts:
            st_text += ["", "CONFLICTS - this grammar is not SLR(1) (the parser prefers SHIFT):", *["  " + c for c in slr.conflicts]]
        if toks or sentence.strip():
            res = slr_parse(g, slr, toks)
            st_text += ["", f"PARSING  {shown_input}", "(stack = state numbers with the grammar symbols between them)", "",
                        render_table(["Step", "Stack", "Input", "Action"],
                                     [[str(r.step), r.stack, r.input, r.action] for r in res.rows], 52), ""]
            st_text += res.notes
            st_text.append(("✔ " if res.accepted else "✖ ") + res.message)
            if res.accepted and res.tree is not None:
                dr2 = derive(res.tree, "right")
                st_text += ["", "The reductions, read backwards, are the RIGHTMOST derivation:"]
                st_text += [f"  {s.form}" for s in dr2.steps]
            summary.append("Shift-reduce: " + ("accepted" if res.accepted else "rejected"))
        else:
            st_text += ["", "Type a sentence in the Input box to watch the parser shift and reduce."]
        sections["Shift-Reduce"] = "\n".join(st_text)
        summary.append("SLR(1): " + ("yes" if not slr.conflicts else f"NO ({len(slr.conflicts)} conflict(s))"))
    except Exception as exc:  # a lab must never crash the app
        sections["Shift-Reduce"] = f"Could not build the LR tables: {exc}"

    # ---- backtracking ------------------------------------------------------------------------
    if toks or sentence.strip():
        bt = backtrack_parse(g, toks)
        sections["Backtracking"] = "\n".join([
            "Top-down parser WITH backtracking (Lecture 8): it tries each production in order and, when a choice leads to a",
            "mismatch, rewinds the input pointer and tries the next one. It uses the grammar EXACTLY as typed.", "",
            f"Input: {shown_input}", "",
            render_table(["Step", "Active production", "Remaining input", "Action & result"],
                         [[str(a), b, c, d] for a, b, c, d in bt.rows], 70), "",
            ("✔ " if bt.accepted else "✖ ") + bt.message + f"   ({len(bt.rows)} steps, {bt.backtracks} backtracks)", "",
            "Why modern compilers avoid this: it can take exponential time and it loops on left recursion.",
            "They use left factoring and one token of lookahead instead (the LL(1) table).",
        ])
        summary.append(f"Backtracking: {'accepted' if bt.accepted else 'rejected'} after {bt.backtracks} backtracks")
    else:
        sections["Backtracking"] = "Type a sentence in the Input box to watch the backtracking parser try and undo choices."

    return LabResult(g, used, g2, toks, sections, summary)


# ============================================================================ examples
from .mylang import GRAMMAR as _AJ_GRAMMAR, GRAMMAR_SENTENCE as _AJ_SENTENCE  # noqa: E402

PRESETS: dict[str, tuple[str, str, str]] = {
    "L9  LL(1) table:  E → TE'": (
        "E -> T E'\nE' -> + T E' | ε\nT -> F T'\nT' -> * F T' | ε\nF -> id | ( E )", "id + id * id", "auto"),
    "L9  FIRST/FOLLOW:  S → aBDh": (
        "S -> a B D h\nB -> c C\nC -> b C | ε\nD -> E F\nE -> g | ε\nF -> f | ε", "a c b g f h", "auto"),
    "L9  Left recursion + FIRST:  A → aB | Ad": (
        "S -> A\nA -> a B | A d\nB -> b\nC -> g", "a b d d", "auto"),
    "L8  Left recursion:  A → ABd | Aa | a": (
        "A -> A B d | A a | a\nB -> B e | b", "a b e d a", "auto"),
    "L8  Left recursion:  E → E+E | E×E | a": (
        "E -> E + E | E * E | a", "a + a * a", "auto"),
    "L8  Backtracking:  S → bab | bA": (
        "S -> b a b | b A\nA -> d | c A", "b c d", "auto"),
    "L8  Backtracking:  E → T+E | T": (
        "E -> T + E | T\nT -> int | int * T | ( E )", "int * int", "auto"),
    "L8  LL(1) trace:  expression with ( )": (
        "E -> T X\nX -> A T X | ε\nT -> F N\nN -> M F N | ε\nA -> + | -\nM -> *\nF -> ( E ) | n",
        "( n + ( n ) ) * n", "auto"),
    "L6  Shift-reduce:  S → aABe": (
        "S -> a A B e\nA -> A b c | b\nB -> d", "a b b c d e", "auto"),
    "L6  Shift-reduce:  S → (L) | a": (
        "S -> ( L ) | a\nL -> L , S | S", "( a , ( a , a ) )", "auto"),
    "L7  Precedence grammar:  x − 2 × y": (
        "E -> E + T | E - T | T\nT -> T * F | T / F | F\nF -> num | id", "id - num * id", "auto"),
    "L5  Ambiguous grammar:  id + id × id": (
        "E -> E Op E | ( E ) | - E | id\nOp -> + | - | * | /", "id + id * id", "auto"),
    "L8  Left factoring:  A → abc | abd | e": (
        "S -> A\nA -> a b c | a b d | e", "a b d", "auto"),
    "Own language:  AJLang (6 rules, LL(1))": (_AJ_GRAMMAR, _AJ_SENTENCE, "words"),
}