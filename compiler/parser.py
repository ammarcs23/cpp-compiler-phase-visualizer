"""Phase 2 - Syntax analysis (recursive-descent parser) for a C++ subset.

One method per grammar rule. While parsing, the parser builds

* a parse tree (every grammar symbol and token that was used),
* an AST (only what the program *means*), and
* a trace: every rule entered, production chosen and token matched, together
  with the rule stack and the input position at that moment. The GUI replays
  the trace step by step.

Expressions use one loop per precedence level (lowest first). A level that
sees no operator returns its operand unchanged, so the parse tree does not
contain long single-child chains such as `expr -> term -> factor -> NUMBER`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .ast_nodes import TreeNode
from .errors import CompileError
from .tokens import KEYWORDS, TYPE_KEYWORDS, Token, TokenType as T

GRAMMAR = """\
PROGRAM
  translation_unit     →  external_declaration* EOF
  external_declaration →  include_directive
                       |  using_directive
                       |  function
                       |  declaration
  include_directive    →  '#include' HEADER_NAME
  using_directive      →  'using' 'namespace' IDENTIFIER ';'

DECLARATIONS
  function             →  type IDENTIFIER '(' parameter_list? ')' ( block | ';' )
  parameter_list       →  'void' | parameter ( ',' parameter )*
  parameter            →  type '&'? IDENTIFIER? ( '[' ']' )?
  declaration          →  type declarator ( ',' declarator )* ';'
  declarator           →  IDENTIFIER ( '[' expression? ']' )? ( '=' initializer )?
  initializer          →  assignment_expr
                       |  '{' assignment_expr ( ',' assignment_expr )* '}'
  type                 →  'const'? ( basic_type+ | 'string' | 'std' '::' 'string' )
  basic_type           →  int | float | double | char | bool | void
                          | long | short | signed | unsigned

STATEMENTS
  block                →  '{' statement* '}'
  statement            →  block | declaration | ';'
                       |  'return' expression? ';'
                       |  'if' '(' expression ')' statement ( 'else' statement )?
                       |  'while' '(' expression ')' statement
                       |  'do' statement 'while' '(' expression ')' ';'
                       |  'for' '(' ( declaration | expression? ';' )
                                    expression? ';' expression? ')' statement
                       |  'break' ';'  |  'continue' ';'
                       |  expression ';'

EXPRESSIONS (lowest precedence first)
  expression           →  assignment_expr
  assignment_expr      →  logical_or_expr ( ('=' | '+=' | '-=' | '*=' | '/=' | '%=') assignment_expr )?
  logical_or_expr      →  logical_and_expr ( '||' logical_and_expr )*
  logical_and_expr     →  equality_expr ( '&&' equality_expr )*
  equality_expr        →  relational_expr ( ('==' | '!=') relational_expr )*
  relational_expr      →  shift_expr ( ('<' | '>' | '<=' | '>=') shift_expr )*
  shift_expr           →  additive_expr ( ('<<' | '>>') additive_expr )*
  additive_expr        →  multiplicative_expr ( ('+' | '-') multiplicative_expr )*
  multiplicative_expr  →  unary_expr ( ('*' | '/' | '%') unary_expr )*
  unary_expr           →  ('+' | '-' | '!' | '++' | '--') unary_expr | postfix_expr
  postfix_expr         →  primary ( '(' arguments? ')' | '[' expression ']' | '++' | '--' )*
  primary              →  INT | FLOAT | STRING | CHAR | 'true' | 'false'
                       |  IDENTIFIER ( '::' IDENTIFIER )*
                       |  '(' expression ')'
"""

GRAMMAR_NOTES = """\

HOW TO READ THIS
  • Recursive descent: there is one parser function per rule above.
  • Precedence comes from the order of the expression rules: a rule lower in
    the list binds tighter, so  a + b * c  groups as  a + (b * c).
  • Associativity: the ( ... )* loops build trees to the left, so
    10 - 4 - 3  means  (10 - 4) - 3. Assignment is right-associative.
  • '<<' and '>>' are ordinary operators, so  cout << x << endl  is a
    shift_expr inside a shift_expr.
  • The parse tree keeps every grammar symbol and token. Levels that only pass
    their operand upwards are skipped to keep the tree readable. The AST drops
    the grammar scaffolding, ';', '{', '}' and parentheses and keeps the meaning.

NOT SUPPORTED YET
  pointers, references (except in parameters), classes/structs, templates,
  switch, ternary '?:', bitwise operators, member access ('.', '->'),
  '#define' and other directives.
"""

MAX_ERRORS = 15  # stop reporting after this many (the rest is usually noise)
MAX_NEST = 60  # nesting limit for parentheses, blocks and prefix operators

BINARY_LEVELS: tuple[tuple[str, tuple[T, ...]], ...] = (
    ("logical_or_expr", (T.OR,)),
    ("logical_and_expr", (T.AND,)),
    ("equality_expr", (T.EQ, T.NEQ)),
    ("relational_expr", (T.LT, T.GT, T.LE, T.GE)),
    ("shift_expr", (T.LSHIFT, T.RSHIFT)),
    ("additive_expr", (T.PLUS, T.MINUS)),
    ("multiplicative_expr", (T.STAR, T.SLASH, T.PERCENT)),
)
_NEXT_LEVEL_NAME = [name for name, _ in BINARY_LEVELS[1:]] + ["unary_expr"]

ASSIGN_OPS = (T.ASSIGN, T.PLUS_ASSIGN, T.MINUS_ASSIGN, T.STAR_ASSIGN, T.SLASH_ASSIGN, T.PERCENT_ASSIGN)

HANDLED_KEYWORDS = TYPE_KEYWORDS | {
    "const", "return", "if", "else", "while", "for", "do", "break", "continue",
    "using", "namespace", "true", "false",
}
UNSUPPORTED_KEYWORDS = KEYWORDS - HANDLED_KEYWORDS

_LITERAL_NODE = {
    T.INT_LITERAL: "IntLit", T.FLOAT_LITERAL: "FloatLit",
    T.STRING_LITERAL: "StringLit", T.CHAR_LITERAL: "CharLit",
}


class ParseError(Exception):
    def __init__(self, error: CompileError) -> None:
        super().__init__(error.message)
        self.error = error


@dataclass
class TraceEvent:
    kind: str  # "enter" | "rule" | "match" | "exit" | "error"
    text: str
    depth: int
    stack: tuple[str, ...]  # rules currently open, outermost first
    pos: int  # index of the lookahead token when this step happened


@dataclass
class ParseResult:
    parse_tree: Optional[TreeNode]
    ast: Optional[TreeNode]
    trace: list[TraceEvent]
    errors: list[CompileError]

    @property
    def ok(self) -> bool:
        return not self.errors


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def _leaf_label(tok: Token) -> str:
    t = tok.type
    if t == T.IDENTIFIER:
        return f"ID({tok.lexeme})"
    if t == T.INT_LITERAL:
        return f"INT({tok.lexeme})"
    if t == T.FLOAT_LITERAL:
        return f"FLOAT({tok.lexeme})"
    if t == T.STRING_LITERAL:
        return f"STR({_clip(tok.lexeme, 18)})"
    if t == T.CHAR_LITERAL:
        return f"CHAR({tok.lexeme})"
    if t == T.EOF:
        return "EOF"
    return tok.lexeme


def _pt(symbol: str, children: Optional[list[TreeNode]] = None) -> TreeNode:
    return TreeNode(symbol, "nonterminal", children or [])


def _ast(type_: str, label: str, kind: str, children=None, token: Optional[Token] = None) -> TreeNode:
    return TreeNode(label, kind, children or [], token, type_)


def _group(label: str, children: list[TreeNode]) -> TreeNode:
    return _ast("Group", label, "stmt", children)


R = tuple[TreeNode, Optional[TreeNode]]  # (parse tree node, AST node)


class Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.pos = 0
        self.nest = 0
        self.stack: list[str] = []
        self.trace: list[TraceEvent] = []
        self.errors: list[CompileError] = []
        self.recovered = 0  # tokens skipped while recovering
        self._eof_reported = False
        self._last_restart = -1

    # ------------------------------------------------------------ public API
    def parse(self) -> ParseResult:
        try:
            tree, ast = self._translation_unit()
        except ParseError as exc:
            self._report(exc.error)
            return ParseResult(None, None, self.trace, self.errors)
        except RecursionError:
            tok = self._peek()
            err = CompileError("syntax", "Code is nested too deeply", tok.line, tok.col)
            self._log("error", err.message)
            return ParseResult(None, None, self.trace, self.errors + [err])
        if self.errors:
            return ParseResult(None, None, self.trace, self.errors)
        return ParseResult(tree, ast, self.trace, [])

    # ------------------------------------------------- error recovery (panic mode)
    def _report(self, error: CompileError) -> bool:
        """Record an error. False if it only repeats the previous one (a follow-up error)."""
        last = self.errors[-1] if self.errors else None
        if last is not None and (last.line, last.col) == (error.line, error.col):
            return False
        if "never closed" in error.message:
            if self._eof_reported:
                return False
            self._eof_reported = True
        self._log("error", error.message)
        self.errors.append(error)
        return True

    def _recover(self, stack_len: int, nest: int, in_block: bool) -> None:
        """Panic mode: drop tokens until a safe place to restart.

        Inside a block we stop after the next ';' or just before the '}' that
        closes the block. At the top level we also stop after a whole '{ ... }'.
        A *missing* ';' at the end of a line is the easy case: the next line
        already starts a new statement, so nothing is skipped at all.
        """
        del self.stack[stack_len:]
        self.nest = nest
        start = self.pos
        last = self.errors[-1] if self.errors else None
        tok = self._peek()
        missing_at_line_end = (
            last is not None and last.message.startswith("Expected ';'") and tok.line > last.line
            and not self._is(T.EOF) and start != self._last_restart
        )
        self._last_restart = start
        if missing_at_line_end:
            self._log("recover", f"Panic mode: nothing to skip - the next statement starts at line {tok.line}")
            return
        depth = 0
        while not self._is(T.EOF):
            t = self._peek().type
            if t == T.LBRACE:
                depth += 1
            elif t == T.RBRACE:
                if depth == 0:
                    if in_block:
                        break  # belongs to the enclosing block
                else:
                    depth -= 1
                    if depth == 0:
                        self.pos += 1  # a whole { ... } was skipped: the statement is over
                        break
            elif t == T.SEMICOLON and depth == 0:
                self.pos += 1
                break
            self.pos += 1
        if self.pos == start and not self._is(T.EOF) and not (in_block and self._is(T.RBRACE)):
            self.pos += 1  # always make progress
        skipped = self.pos - start
        self.recovered += skipped
        where = f"line {self._peek().line}" if not self._is(T.EOF) else "the end of the file"
        self._log("recover", f"Panic mode: skipped {skipped} token(s), continuing at {where}")

    # --------------------------------------------------------- infrastructure
    def _peek(self, ahead: int = 0) -> Token:
        return self.tokens[min(self.pos + ahead, len(self.tokens) - 1)]

    def _is(self, ttype: T, ahead: int = 0) -> bool:
        return self._peek(ahead).type == ttype

    def _is_kw(self, word: str, ahead: int = 0) -> bool:
        tok = self._peek(ahead)
        return tok.type == T.KEYWORD and tok.lexeme == word

    def _log(self, kind: str, text: str) -> None:
        self.trace.append(
            TraceEvent(kind, text, len(self.stack), tuple(self.stack), min(self.pos, len(self.tokens) - 1))
        )

    def _enter(self, rule: str) -> None:
        self.stack.append(rule)
        self._log("enter", rule)

    def _leave(self) -> None:
        rule = self.stack[-1]
        self._log("exit", rule)
        self.stack.pop()

    def _descend(self) -> None:
        self.nest += 1
        if self.nest > MAX_NEST:
            raise self._err(f"Code is nested too deeply (limit is {MAX_NEST} levels)", self._peek())

    def _ascend(self) -> None:
        self.nest -= 1

    def _take(self) -> tuple[Token, TreeNode]:
        """Consume the lookahead token; returns it with its parse-tree leaf."""
        tok = self._peek()
        self._log("match", tok.short())
        if tok.type != T.EOF:
            self.pos += 1
        return tok, TreeNode(_leaf_label(tok), "terminal", token=tok)

    def _expect(self, ttype: T, what: str, context: str = "") -> tuple[Token, TreeNode]:
        if self._peek().type == ttype:
            return self._take()
        raise self._expected(what, context)

    # ---------------------------------------------------------------- errors
    @staticmethod
    def _desc(tok: Token) -> str:
        if tok.type == T.EOF:
            return "end of input"
        if tok.type == T.KEYWORD:
            return f"keyword '{tok.lexeme}'"
        return f"'{tok.lexeme}'"

    def _err(self, message: str, tok: Token) -> ParseError:
        return ParseError(CompileError("syntax", message, tok.line, tok.col, max(1, tok.length)))

    def _expected(self, what: str, context: str = "") -> ParseError:
        tok = self._peek()
        ctx = f" {context}" if context else ""
        if tok.type == T.KEYWORD and tok.lexeme in UNSUPPORTED_KEYWORDS:
            return self._err(f"'{tok.lexeme}' is valid C++ but is not supported by this compiler yet", tok)
        if tok.type == T.RPAREN and context.startswith("after"):
            return self._err("Unmatched ')': there is no '(' to close", tok)
        prev = self.tokens[self.pos - 1] if self.pos > 0 else None
        if prev is not None and tok.line > prev.line:
            # The thing is missing at the END of the previous line, so point there.
            return ParseError(
                CompileError("syntax", f"Expected {what}{ctx}", prev.line, prev.col + prev.length, 1)
            )
        return self._err(f"Expected {what}{ctx}, but found {self._desc(tok)}", tok)

    # ============================================================== program
    def _translation_unit(self) -> R:
        self._enter("translation_unit")
        node = _pt("translation_unit")
        items: list[TreeNode] = []
        while not self._is(T.EOF):
            mark = (len(self.stack), self.nest)
            try:
                tree, ast = self._external_declaration()
            except ParseError as exc:
                self._report(exc.error)
                if len(self.errors) >= MAX_ERRORS:
                    break
                self._recover(*mark, in_block=False)
                continue
            node.children.append(tree)
            if ast is not None:
                items.append(ast)
        _, eof = self._take()
        node.children.append(eof)
        self._leave()
        return node, _ast("Program", "Program", "stmt", items)

    def _external_declaration(self) -> R:
        tok = self._peek()
        if tok.type == T.PREPROCESSOR:
            return self._include()
        if self._is_kw("using"):
            return self._using()
        if self._at_type():
            return self._function_or_global()
        if tok.type == T.IDENTIFIER and self._is(T.LPAREN, 1):
            raise self._err(
                f"'{tok.lexeme}' has no return type (write it like: int {tok.lexeme}(...))", tok
            )
        raise self._expected("a declaration, a function or '#include'")

    def _include(self) -> R:
        self._enter("include_directive")
        self._log("rule", "include_directive → '#include' HEADER_NAME")
        _, d_leaf = self._take()
        if not self._is(T.HEADER_NAME):
            raise self._expected("a header name like <iostream>", "after #include")
        h_tok, h_leaf = self._take()
        self._leave()
        return (
            _pt("include_directive", [d_leaf, h_leaf]),
            _ast("Include", f"#include {h_tok.lexeme}", "stmt", token=h_tok),
        )

    def _using(self) -> R:
        self._enter("using_directive")
        self._log("rule", "using_directive → 'using' 'namespace' IDENTIFIER ';'")
        _, u_leaf = self._take()
        if not self._is_kw("namespace"):
            raise self._expected("'namespace'", "after 'using'")
        _, ns_leaf = self._take()
        name_tok, name_leaf = self._expect(T.IDENTIFIER, "a namespace name", "after 'using namespace'")
        _, semi = self._expect(T.SEMICOLON, "';'", "after the using directive")
        self._leave()
        return (
            _pt("using_directive", [u_leaf, ns_leaf, name_leaf, semi]),
            _ast("UsingNamespace", f"using namespace {name_tok.lexeme}", "stmt", token=name_tok),
        )

    # ============================================================ declarations
    def _at_string_type(self) -> bool:
        t = self._peek()
        if t.type != T.IDENTIFIER:
            return False
        if t.lexeme == "string" and self._is(T.IDENTIFIER, 1):
            return True
        return (
            t.lexeme == "std" and self._is(T.SCOPE, 1)
            and self._peek(2).type == T.IDENTIFIER and self._peek(2).lexeme == "string"
        )

    def _at_type(self) -> bool:
        t = self._peek()
        if t.type == T.KEYWORD and (t.lexeme in TYPE_KEYWORDS or t.lexeme == "const"):
            return True
        return self._at_string_type()

    def _type(self) -> tuple[TreeNode, str]:
        kids: list[TreeNode] = []
        names: list[str] = []
        while self._is_kw("const"):
            tok, leaf = self._take()
            kids.append(leaf)
            names.append(tok.lexeme)
        if self._at_string_type():
            if self._peek().lexeme == "std":
                _, leaf = self._take()
                kids.append(leaf)
                _, leaf = self._take()
                kids.append(leaf)
            _, leaf = self._take()
            kids.append(leaf)
            names.append("string")
        else:
            count = 0
            while self._peek().type == T.KEYWORD and self._peek().lexeme in TYPE_KEYWORDS:
                tok, leaf = self._take()
                kids.append(leaf)
                names.append(tok.lexeme)
                count += 1
            if count == 0:
                raise self._expected("a type name", "after 'const'" if names else "")
        return _pt("type", kids), " ".join(names)

    def _function_or_global(self) -> R:
        self._enter("external_declaration")
        type_tree, type_name = self._type()
        if not self._is(T.IDENTIFIER):
            raise self._expected("a name", f"after type '{type_name}'")
        if self._is(T.LPAREN, 1):
            self._log("rule", "external_declaration → function")
            result = self._function_rest(type_tree, type_name)
        else:
            self._log("rule", "external_declaration → declaration")
            result = self._declaration_rest(type_tree, type_name)
        self._leave()
        return result

    def _function_rest(self, type_tree: TreeNode, type_name: str) -> R:
        name_tok, name_leaf = self._take()
        _, lp = self._take()
        params_tree, params = self._parameters()
        _, rp = self._expect(T.RPAREN, "')'", "to close the parameter list")
        kids = [type_tree, name_leaf, lp, params_tree, rp]

        if self._is(T.SEMICOLON):
            self._log("rule", "function → type IDENTIFIER '(' parameter_list ')' ';'   (prototype)")
            _, semi = self._take()
            kids.append(semi)
            return (
                _pt("function_declaration", kids),
                _ast("FunctionDecl", f"prototype {name_tok.lexeme} : {type_name}", "stmt", params, name_tok),
            )
        if self._is(T.LBRACE):
            self._log("rule", "function → type IDENTIFIER '(' parameter_list ')' block")
            body_tree, body = self._block()
            kids.append(body_tree)
            return (
                _pt("function_definition", kids),
                _ast("FunctionDef", f"function {name_tok.lexeme} : {type_name}", "stmt",
                     params + [body], name_tok),
            )
        raise self._expected("'{' or ';'", f"after the parameter list of '{name_tok.lexeme}'")

    def _parameters(self) -> tuple[TreeNode, list[TreeNode]]:
        self._enter("parameter_list")
        node = _pt("parameter_list")
        params: list[TreeNode] = []
        if self._is_kw("void") and self._is(T.RPAREN, 1):
            _, leaf = self._take()
            node.children.append(leaf)
        elif not self._is(T.RPAREN):
            while True:
                tree, ast = self._parameter()
                node.children.append(tree)
                params.append(ast)
                if self._is(T.COMMA):
                    _, comma = self._take()
                    node.children.append(comma)
                    continue
                break
        self._leave()
        return node, params

    def _parameter(self) -> tuple[TreeNode, TreeNode]:
        self._enter("parameter")
        type_tree, type_name = self._type()
        node = _pt("parameter", [type_tree])
        ref = ""
        if self._is(T.STAR):
            raise self._err("Pointers are not supported yet", self._peek())
        if self._is(T.AMP):
            _, leaf = self._take()
            node.children.append(leaf)
            ref = "&"
        name = ""
        name_tok: Optional[Token] = None
        if self._is(T.IDENTIFIER):
            tok, leaf = self._take()
            node.children.append(leaf)
            name = tok.lexeme
            name_tok = tok
        if self._is(T.LBRACKET):
            _, lb = self._take()
            _, rb = self._expect(T.RBRACKET, "']'", "in the array parameter")
            node.children += [lb, rb]
            name += "[]"
        self._leave()
        label = f"param {type_name}{ref} {name}".rstrip()
        return node, _ast("Param", label, "ident", token=name_tok)

    def _declaration(self) -> R:
        self._enter("declaration")
        type_tree, type_name = self._type()
        result = self._declaration_rest(type_tree, type_name)
        self._leave()
        return result

    def _declaration_rest(self, type_tree: TreeNode, type_name: str) -> R:
        self._log("rule", "declaration → type declarator ( ',' declarator )* ';'")
        node = _pt("declaration", [type_tree])
        declarators: list[TreeNode] = []
        first = True
        while True:
            if self._peek().type in (T.STAR, T.AMP):
                raise self._err("Pointers and references are not supported yet", self._peek())
            if not self._is(T.IDENTIFIER):
                raise self._expected(
                    "a variable name", f"after type '{type_name}'" if first else "after ','"
                )
            tree, ast = self._declarator()
            node.children.append(tree)
            declarators.append(ast)
            first = False
            if self._is(T.COMMA):
                _, comma = self._take()
                node.children.append(comma)
                continue
            break
        _, semi = self._expect(T.SEMICOLON, "';'", "after the declaration")
        node.children.append(semi)
        return node, _ast("VarDecl", f"declare {type_name}", "stmt", declarators)

    def _declarator(self) -> tuple[TreeNode, TreeNode]:
        self._log("rule", "declarator → IDENTIFIER ( '[' expression? ']' )? ( '=' initializer )?")
        name_tok, name_leaf = self._take()
        kids = [name_leaf]
        ast_kids: list[TreeNode] = []
        label = f"var {name_tok.lexeme}"
        if self._is(T.LBRACKET):
            _, lb = self._take()
            kids.append(lb)
            label += "[ ]"
            if not self._is(T.RBRACKET):
                size_tree, size = self._expression()
                kids.append(size_tree)
                ast_kids.append(_group("size", [size]))
            _, rb = self._expect(T.RBRACKET, "']'", "to close the array size")
            kids.append(rb)
        if self._is(T.ASSIGN):
            _, eq = self._take()
            kids.append(eq)
            init_tree, init = self._initializer()
            kids.append(init_tree)
            ast_kids.append(init)
        return _pt("declarator", kids), _ast("Declarator", label, "ident", ast_kids, name_tok)

    def _initializer(self) -> tuple[TreeNode, TreeNode]:
        if not self._is(T.LBRACE):
            return self._assignment()
        self._log("rule", "initializer → '{' assignment_expr ( ',' assignment_expr )* '}'")
        _, lb = self._take()
        kids = [lb]
        items: list[TreeNode] = []
        while not self._is(T.RBRACE):
            tree, ast = self._assignment()
            kids.append(tree)
            items.append(ast)
            if self._is(T.COMMA):
                _, comma = self._take()
                kids.append(comma)
            else:
                break
        _, rb = self._expect(T.RBRACE, "'}'", "to close the initializer list")
        kids.append(rb)
        return _pt("init_list", kids), _ast("InitList", "{ }", "stmt", items)

    # ============================================================= statements
    def _block(self) -> tuple[TreeNode, TreeNode]:
        self._enter("block")
        self._descend()
        open_tok, lb = self._expect(T.LBRACE, "'{'")
        node = _pt("block", [lb])
        stmts: list[TreeNode] = []
        while not self._is(T.RBRACE):
            if self._is(T.EOF):
                raise ParseError(CompileError(
                    "syntax", "This '{' is never closed: expected '}' before the end of the file",
                    open_tok.line, open_tok.col, 1,
                ))
            mark = (len(self.stack), self.nest)
            try:
                tree, ast = self._statement()
            except ParseError as exc:
                self._report(exc.error)
                if len(self.errors) >= MAX_ERRORS:
                    raise ParseError(exc.error)
                self._recover(*mark, in_block=True)
                continue
            node.children.append(tree)
            if ast is not None:
                stmts.append(ast)
        _, rb = self._take()
        node.children.append(rb)
        self._ascend()
        self._leave()
        return node, _ast("Block", "Block", "stmt", stmts)

    def _statement(self) -> R:
        tok = self._peek()
        if tok.type == T.LBRACE:
            return self._block()
        if tok.type == T.SEMICOLON:
            _, semi = self._take()
            return _pt("empty_statement", [semi]), None
        if self._at_type():
            return self._declaration()
        if tok.type == T.KEYWORD:
            handler = {
                "return": self._return, "if": self._if, "while": self._while,
                "do": self._do_while, "for": self._for,
                "break": self._jump, "continue": self._jump,
            }.get(tok.lexeme)
            if handler is not None:
                self._descend()
                result = handler()
                self._ascend()
                return result
            if tok.lexeme == "else":
                raise self._err("'else' without a matching 'if'", tok)
        return self._expression_statement()

    def _expression_statement(self) -> R:
        self._enter("expression_statement")
        self._log("rule", "statement → expression ';'")
        etree, expr = self._expression()
        _, semi = self._expect(T.SEMICOLON, "';'", "after the expression")
        self._leave()
        return _pt("expression_statement", [etree, semi]), expr

    def _return(self) -> R:
        self._enter("return_statement")
        self._log("rule", "statement → 'return' expression? ';'")
        kw_tok, kw = self._take()
        kids = [kw]
        children: list[TreeNode] = []
        if not self._is(T.SEMICOLON):
            etree, expr = self._expression()
            kids.append(etree)
            children.append(expr)
        _, semi = self._expect(T.SEMICOLON, "';'", "after the return statement")
        kids.append(semi)
        self._leave()
        return _pt("return_statement", kids), _ast("Return", "return", "stmt", children, token=kw_tok)

    def _jump(self) -> R:
        word = self._peek().lexeme
        self._enter(f"{word}_statement")
        kw_tok, kw = self._take()
        _, semi = self._expect(T.SEMICOLON, "';'", f"after '{word}'")
        self._leave()
        return _pt(f"{word}_statement", [kw, semi]), _ast("Jump", word, "stmt", token=kw_tok)

    def _paren_condition(self, keyword: str) -> tuple[list[TreeNode], TreeNode]:
        _, lp = self._expect(T.LPAREN, "'('", f"after '{keyword}'")
        ctree, cond = self._expression()
        _, rp = self._expect(T.RPAREN, "')'", f"to close the {keyword} condition")
        return [lp, ctree, rp], cond

    def _if(self) -> R:
        self._enter("if_statement")
        self._log("rule", "statement → 'if' '(' expression ')' statement ( 'else' statement )?")
        _, kw = self._take()
        cond_kids, cond = self._paren_condition("if")
        then_tree, then = self._statement()
        kids = [kw] + cond_kids + [then_tree]
        ast_kids = [_group("condition", [cond]), _group("then", [then] if then else [])]
        if self._is_kw("else"):
            _, else_kw = self._take()
            else_tree, other = self._statement()
            kids += [else_kw, else_tree]
            ast_kids.append(_group("else", [other] if other else []))
        self._leave()
        return _pt("if_statement", kids), _ast("If", "if", "stmt", ast_kids)

    def _while(self) -> R:
        self._enter("while_statement")
        self._log("rule", "statement → 'while' '(' expression ')' statement")
        _, kw = self._take()
        cond_kids, cond = self._paren_condition("while")
        body_tree, body = self._statement()
        self._leave()
        return (
            _pt("while_statement", [kw] + cond_kids + [body_tree]),
            _ast("While", "while", "stmt",
                 [_group("condition", [cond]), _group("body", [body] if body else [])]),
        )

    def _do_while(self) -> R:
        self._enter("do_while_statement")
        self._log("rule", "statement → 'do' statement 'while' '(' expression ')' ';'")
        _, kw = self._take()
        body_tree, body = self._statement()
        if not self._is_kw("while"):
            raise self._expected("'while'", "after the body of 'do'")
        _, w_kw = self._take()
        cond_kids, cond = self._paren_condition("while")
        _, semi = self._expect(T.SEMICOLON, "';'", "after 'do ... while (...)'")
        self._leave()
        return (
            _pt("do_while_statement", [kw, body_tree, w_kw] + cond_kids + [semi]),
            _ast("DoWhile", "do-while", "stmt",
                 [_group("body", [body] if body else []), _group("condition", [cond])]),
        )

    def _for(self) -> R:
        self._enter("for_statement")
        self._log("rule", "statement → 'for' '(' init cond ';' update ')' statement")
        _, kw = self._take()
        _, lp = self._expect(T.LPAREN, "'('", "after 'for'")
        kids = [kw, lp]

        init: list[TreeNode] = []
        if self._is(T.SEMICOLON):
            _, semi = self._take()
            kids.append(semi)
        elif self._at_type():
            tree, decl = self._declaration()
            kids.append(tree)
            init.append(decl)
        else:
            tree, expr = self._expression()
            _, semi = self._expect(T.SEMICOLON, "';'", "after the for-loop initialiser")
            kids += [tree, semi]
            init.append(expr)

        cond: list[TreeNode] = []
        if not self._is(T.SEMICOLON):
            tree, expr = self._expression()
            kids.append(tree)
            cond.append(expr)
        _, semi = self._expect(T.SEMICOLON, "';'", "after the for-loop condition")
        kids.append(semi)

        update: list[TreeNode] = []
        if not self._is(T.RPAREN):
            tree, expr = self._expression()
            kids.append(tree)
            update.append(expr)
        _, rp = self._expect(T.RPAREN, "')'", "to close the for header")
        kids.append(rp)

        body_tree, body = self._statement()
        kids.append(body_tree)
        self._leave()
        return _pt("for_statement", kids), _ast(
            "For", "for", "stmt",
            [_group("init", init), _group("condition", cond), _group("update", update),
             _group("body", [body] if body else [])],
        )

    # ============================================================ expressions
    def _expression(self) -> tuple[TreeNode, TreeNode]:
        self._enter("expression")
        result = self._assignment()
        self._leave()
        return result

    def _assignment(self) -> tuple[TreeNode, TreeNode]:
        ltree, left = self._binary(0)
        tok = self._peek()
        if tok.type not in ASSIGN_OPS:
            return ltree, left
        if left.type not in ("Identifier", "Index"):
            raise self._err(f"Cannot assign to this: the left side of '{tok.lexeme}' must be a variable", tok)
        self._log("rule", f"assignment_expr → target '{tok.lexeme}' assignment_expr")
        self._descend()
        op, leaf = self._take()
        rtree, right = self._assignment()
        self._ascend()
        return (
            _pt("assignment_expr", [ltree, leaf, rtree]),
            _ast("Assign", op.lexeme, "operator", [left, right], op),
        )

    def _binary(self, level: int) -> tuple[TreeNode, TreeNode]:
        if level == len(BINARY_LEVELS):
            return self._unary()
        name, ops = BINARY_LEVELS[level]
        tree, left = self._binary(level + 1)
        while self._peek().type in ops:
            tok = self._peek()
            self._log("rule", f"{name} → {name} '{tok.lexeme}' {_NEXT_LEVEL_NAME[level]}")
            op, leaf = self._take()
            rtree, right = self._binary(level + 1)
            tree = _pt(name, [tree, leaf, rtree])  # left-associative
            left = _ast("BinaryOp", op.lexeme, "operator", [left, right], op)
        return tree, left

    def _unary(self) -> tuple[TreeNode, TreeNode]:
        tok = self._peek()
        if tok.type in (T.PLUS, T.MINUS, T.NOT, T.INC, T.DEC):
            self._descend()
            self._log("rule", f"unary_expr → '{tok.lexeme}' unary_expr")
            op, leaf = self._take()
            itree, inner = self._unary()
            self._ascend()
            word = "pre" if op.type in (T.INC, T.DEC) else "unary"
            return (
                _pt("unary_expr", [leaf, itree]),
                _ast("UnaryOp", f"{word} {op.lexeme}", "operator", [inner], op),
            )
        if tok.type in (T.AMP, T.STAR, T.TILDE):
            raise self._err(f"Operator '{tok.lexeme}' (address-of, dereference, bitwise) is not supported yet", tok)
        return self._postfix()

    def _postfix(self) -> tuple[TreeNode, TreeNode]:
        tree, node = self._primary()
        while True:
            tok = self._peek()
            if tok.type == T.LPAREN:
                if node.type != "Identifier":
                    raise self._err("Only a function name can be called", tok)
                self._log("rule", "postfix_expr → postfix_expr '(' arguments? ')'")
                _, lp = self._take()
                kids = [tree, lp]
                args: list[TreeNode] = []
                if not self._is(T.RPAREN):
                    while True:
                        atree, arg = self._assignment()
                        kids.append(atree)
                        args.append(arg)
                        if self._is(T.COMMA):
                            _, comma = self._take()
                            kids.append(comma)
                            continue
                        break
                _, rp = self._expect(T.RPAREN, "')'", "to close the function call")
                kids.append(rp)
                tree = _pt("call_expr", kids)
                node = _ast("Call", "call", "operator", [node] + args, tok)
            elif tok.type == T.LBRACKET:
                self._log("rule", "postfix_expr → postfix_expr '[' expression ']'")
                _, lb = self._take()
                itree, index = self._expression()
                _, rb = self._expect(T.RBRACKET, "']'", "to close the index")
                tree = _pt("index_expr", [tree, lb, itree, rb])
                node = _ast("Index", "[ ]", "operator", [node, index], tok)
            elif tok.type in (T.INC, T.DEC):
                self._log("rule", f"postfix_expr → postfix_expr '{tok.lexeme}'")
                op, leaf = self._take()
                tree = _pt("postfix_expr", [tree, leaf])
                node = _ast("PostfixOp", f"post {op.lexeme}", "operator", [node], op)
            elif tok.type in (T.DOT, T.ARROW):
                raise self._err(f"Member access '{tok.lexeme}' is not supported yet", tok)
            else:
                return tree, node

    def _primary(self) -> tuple[TreeNode, TreeNode]:
        tok = self._peek()
        t = tok.type
        if t in _LITERAL_NODE:
            self._log("rule", "primary → literal")
            _, leaf = self._take()
            return leaf, _ast(_LITERAL_NODE[t], _clip(tok.lexeme, 22), "literal", token=tok)
        if t == T.KEYWORD and tok.lexeme in ("true", "false"):
            self._log("rule", "primary → 'true' | 'false'")
            _, leaf = self._take()
            return leaf, _ast("BoolLit", tok.lexeme, "literal", token=tok)
        if t == T.IDENTIFIER:
            self._log("rule", "primary → IDENTIFIER ( '::' IDENTIFIER )*")
            _, leaf = self._take()
            kids = [leaf]
            name = tok.lexeme
            while self._is(T.SCOPE):
                _, scope = self._take()
                kids.append(scope)
                if not self._is(T.IDENTIFIER):
                    raise self._expected("a name", "after '::'")
                part, pleaf = self._take()
                kids.append(pleaf)
                name += "::" + part.lexeme
            tree = leaf if len(kids) == 1 else _pt("qualified_id", kids)
            return tree, _ast("Identifier", name, "ident", token=tok)
        if t == T.LPAREN:
            self._descend()
            self._log("rule", "primary → '(' expression ')'")
            _, lp = self._take()
            etree, expr = self._expression()
            _, rp = self._expect(T.RPAREN, "')'", f"to close the '(' opened at {tok.line}:{tok.col}")
            self._ascend()
            return _pt("paren_expr", [lp, etree, rp]), expr  # parentheses vanish in the AST
        if t == T.KEYWORD and tok.lexeme == "else":
            raise self._err("'else' without a matching 'if'", tok)
        raise self._expected("an expression")
