"""Phase 2 - Syntax analysis (recursive-descent parser).

Grammar (left recursion removed, written as EBNF loops):

    program -> expr ';'? EOF
    expr    -> term   ( ('+' | '-') term   )*
    term    -> factor ( ('*' | '/') factor )*
    factor  -> ('+' | '-') factor
             | NUMBER
             | '(' expr ')'

One function per non-terminal. Precedence comes from the grammar levels
(term binds tighter than expr) and left-associativity from the loops.
While parsing, the parser builds BOTH a parse tree and an AST, and records a
trace of every rule it enters, every production it picks and every token it
matches, so the GUI can replay what happened.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .ast_nodes import ASTNode, BinaryOp, NumberLit, ParseNode, UnaryOp
from .errors import CompileError
from .tokens import Token, TokenType

GRAMMAR = """\
program  →  expr ';'? EOF
expr     →  term   ( ('+' | '-') term   )*
term     →  factor ( ('*' | '/') factor )*
factor   →  ('+' | '-') factor
         |  NUMBER
         |  '(' expr ')'
"""

MAX_DEPTH = 400  # rule-nesting limit; protects against Python recursion errors

_ADDITIVE = (TokenType.PLUS, TokenType.MINUS)
_MULTIPLICATIVE = (TokenType.STAR, TokenType.SLASH)
_NUMBERS = (TokenType.INT, TokenType.FLOAT)


class ParseError(Exception):
    def __init__(self, error: CompileError) -> None:
        super().__init__(error.message)
        self.error = error


@dataclass
class TraceEvent:
    depth: int
    kind: str  # "enter" | "rule" | "match" | "exit" | "error"
    text: str


@dataclass
class ParseResult:
    parse_tree: Optional[ParseNode]
    ast: Optional[ASTNode]
    trace: list[TraceEvent]
    errors: list[CompileError]

    @property
    def ok(self) -> bool:
        return not self.errors


def _terminal(tok: Token) -> ParseNode:
    if tok.type == TokenType.INT:
        label = f"INT({tok.lexeme})"
    elif tok.type == TokenType.FLOAT:
        label = f"FLOAT({tok.lexeme})"
    elif tok.type == TokenType.EOF:
        label = "EOF"
    else:
        label = tok.lexeme
    return ParseNode(label, token=tok)


class Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.pos = 0
        self.depth = 0
        self.trace: list[TraceEvent] = []

    # ------------------------------------------------------------ public API
    def parse(self) -> ParseResult:
        try:
            tree, ast = self._program()
        except ParseError as exc:
            self._log("error", exc.error.message)
            return ParseResult(None, None, self.trace, [exc.error])
        except RecursionError:
            tok = self._peek()
            err = CompileError("syntax", "Expression is nested too deeply", tok.line, tok.col)
            self._log("error", err.message)
            return ParseResult(None, None, self.trace, [err])
        return ParseResult(tree, ast, self.trace, [])

    # --------------------------------------------------------------- helpers
    def _peek(self) -> Token:
        return self.tokens[min(self.pos, len(self.tokens) - 1)]

    def _advance(self) -> Token:
        tok = self._peek()
        if tok.type != TokenType.EOF:
            self.pos += 1
        return tok

    def _take(self) -> tuple[Token, ParseNode]:
        """Consume the lookahead token and return it with its tree leaf."""
        tok = self._advance()
        self._log("match", tok.short())
        return tok, _terminal(tok)

    def _log(self, kind: str, text: str) -> None:
        self.trace.append(TraceEvent(self.depth, kind, text))

    def _enter(self, rule: str) -> None:
        if self.depth >= MAX_DEPTH:
            raise self._error("Expression is nested too deeply", self._peek())
        self._log("enter", f"{rule}   (lookahead: {self._peek().short()})")
        self.depth += 1

    def _leave(self, rule: str) -> None:
        self.depth -= 1
        self._log("exit", rule)

    @staticmethod
    def _desc(tok: Token) -> str:
        return "end of input" if tok.type == TokenType.EOF else f"'{tok.lexeme}'"

    def _error(self, message: str, tok: Token) -> ParseError:
        return ParseError(
            CompileError("syntax", message, tok.line, tok.col, max(1, len(tok.lexeme)))
        )

    # --------------------------------------------------------------- grammar
    def _program(self) -> tuple[ParseNode, ASTNode]:
        self._enter("program")
        node = ParseNode("program")
        expr_tree, ast = self._expr()
        node.kids.append(expr_tree)

        had_semicolon = False
        if self._peek().type == TokenType.SEMICOLON:
            _, leaf = self._take()
            node.kids.append(leaf)
            had_semicolon = True

        tok = self._peek()
        if tok.type != TokenType.EOF:
            raise self._leftover_error(tok, had_semicolon)
        _, eof_leaf = self._take()
        node.kids.append(eof_leaf)
        self._leave("program")
        return node, ast

    def _leftover_error(self, tok: Token, had_semicolon: bool) -> ParseError:
        d = self._desc(tok)
        if had_semicolon:
            msg = f"Only one expression is supported for now; unexpected {d} after ';'"
        elif tok.type == TokenType.RPAREN:
            msg = "Unmatched ')': there is no '(' to close"
        elif tok.type in _NUMBERS or tok.type == TokenType.LPAREN:
            msg = f"Missing operator before {d}: two operands cannot be adjacent"
        else:
            msg = f"Unexpected {d} after the end of the expression"
        return self._error(msg, tok)

    def _binary(
        self,
        rule: str,
        operand: Callable[[], tuple[ParseNode, ASTNode]],
        op_types: tuple[TokenType, ...],
    ) -> tuple[ParseNode, ASTNode]:
        """Shared shape of `expr` and `term`:  rule -> operand (op operand)*"""
        self._enter(rule)
        node = ParseNode(rule)
        tree, left = operand()
        node.kids.append(tree)
        while self._peek().type in op_types:
            op_tok, op_leaf = self._take()
            node.kids.append(op_leaf)
            right_tree, right = operand()
            node.kids.append(right_tree)
            left = BinaryOp(op_tok.lexeme, left, right, op_tok)  # left-associative
        self._leave(rule)
        return node, left

    def _expr(self) -> tuple[ParseNode, ASTNode]:
        return self._binary("expr", self._term, _ADDITIVE)

    def _term(self) -> tuple[ParseNode, ASTNode]:
        return self._binary("term", self._factor, _MULTIPLICATIVE)

    def _factor(self) -> tuple[ParseNode, ASTNode]:
        self._enter("factor")
        node = ParseNode("factor")
        tok = self._peek()

        if tok.type in _ADDITIVE:  # unary + / -
            self._log("rule", f"factor → '{tok.lexeme}' factor")
            op_tok, leaf = self._take()
            inner_tree, operand = self._factor()
            node.kids += [leaf, inner_tree]
            ast: ASTNode = UnaryOp(op_tok.lexeme, operand, op_tok)

        elif tok.type in _NUMBERS:
            self._log("rule", "factor → NUMBER")
            num_tok, leaf = self._take()
            node.kids.append(leaf)
            ast = NumberLit(num_tok)

        elif tok.type == TokenType.LPAREN:
            self._log("rule", "factor → '(' expr ')'")
            open_tok, open_leaf = self._take()
            inner_tree, ast = self._expr()
            nxt = self._peek()
            if nxt.type != TokenType.RPAREN:
                raise self._error(
                    f"Expected ')' to close '(' opened at {open_tok.position}, "
                    f"but found {self._desc(nxt)}",
                    nxt,
                )
            _, close_leaf = self._take()
            node.kids += [open_leaf, inner_tree, close_leaf]  # parens vanish in the AST

        else:
            raise self._error(
                f"Unexpected {self._desc(tok)}: expected a number, '(' or a unary +/-", tok
            )

        self._leave("factor")
        return node, ast
