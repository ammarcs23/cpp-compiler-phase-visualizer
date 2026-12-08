"""AJLang page: our own language with its OWN compiler, shown phase by phase like the C++ compiler.

Left: examples and the AJLang program. Right: the six rules, the grammar, and the six phases. Each phase has its
own tabs. Phases 1-3 are AJLang's own pages. Phases 4-6 (intermediate code, optimization, code generation) use the
same rich views as the C++ side, fed with the code AJLang generated itself. All the work is done by
`compiler.mylang`; this file only displays it.
"""
from __future__ import annotations

from typing import Callable, Optional, Sequence

import customtkinter as ctk

from compiler.grammar_lab import analyze
from compiler.mylang import EXAMPLES, GRAMMAR, KEYWORDS, NAME, RULES, AJCompilation, compile_aj

from .codegen_view import CodegenView
from .icg_view import IcgView
from .optimize_view import OptimizeView
from .theme import C, MONO, P
from .tree_panel import TreePanel
from .widgets import Banner, DataTable, TabRows, make_box, set_text

TOP = (("The 6 Rules", "Grammar"),
       ("1 · Lexical", "2 · Syntax", "3 · Semantic"),
       ("4 · Intermediate Code", "5 · Optimization", "6 · Code Generation"))
PHASE_KEYS = {"1 · Lexical": "lexical", "2 · Syntax": "syntax", "3 · Semantic": "semantic",
              "4 · Intermediate Code": "icg", "5 · Optimization": "optimize", "6 · Code Generation": "codegen"}
MARK = {"ok": "✓", "warning": "!", "error": "✗", "skipped": "–", "pending": "·"}

PATTERNS = (
    ("keyword", "let | show | ask | if | else | while | do | for", "reserved words of AJLang"),
    ("str", '"' + '[^"\\n]*' + '"', "a text in double quotes, on one line (only allowed after show)"),
    ("id", "[A-Za-z_][A-Za-z0-9_]*", "a name (case-sensitive: a and A are different)"),
    ("num", "[0-9]+", "a whole number; letters right after digits are an error (12ab)"),
    ("op", "<= >= == !=  + - * / %  < > =  ( ) { } ;", "operators and punctuation (longest match first)"),
    ("comment", "# up to the end of the line", "ignored, produces no token"),
    ("space", "blank, tab, newline", "ignored, only used to count lines and columns"),
)

SEMANTIC_RULES = (
    "Types    a variable is a number (int) or a text; the type comes from its first value (let s = \"hi\";).",
    "Types    a number variable cannot get text and a text variable cannot get a number.",
    "Types    + - * / % and comparisons work on numbers only; ask reads a number; show prints either.",
    "Types    one name has one type in the whole program (the back end keeps one type per name).",
    "Rule 6   a name made in the header of a for loop is visible only inside that loop.",
    "Rule 2   a name must be declared (let, or ask the first time) before it is used.",
    "Rule 2   a name cannot be declared twice while the first one is still visible.",
    "Rule 2   a name declared inside { } is visible only until the closing } (block scope).",
    "Rule 3   the value of  let a = ...  is checked BEFORE a is declared, so  let a = a + 1;  is an error.",
    "Rule 3   an assignment  a = ...;  needs a to be declared already.",
    "Extra    dividing or taking the remainder by the literal 0 is an error.",
    "Extra    a variable that is never read gets a warning (the program still compiles).",
    "Extra    for an unknown name, AJLang suggests the closest declared name (also when only the case differs).",
)


class _Sem:  # what the shared views expect to find in result.semantic
    symbols: list = []
    errors: list = []
    diagnostics: list = []


class _Adapter:
    """Lets the C++ phase views show an AJLang compilation (they only read these fields)."""

    def __init__(self, res: AJCompilation) -> None:
        self.icg, self.opt, self.codegen, self.codegen_error = res.icg, res.opt, res.codegen, res.codegen_error
        sem = _Sem()
        sem.errors = [p for p in res.errors if p.phase == "semantic"]
        self.semantic = sem if res.status.get("semantic") != "pending" and res.parse_tree is not None else None
        self.status = res.status


class AJLangView(ctk.CTkFrame):
    def __init__(self, master, on_grammar: Callable[[], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_grammar = on_grammar
        self.result: Optional[AJCompilation] = None
        self.grid_columnconfigure(0, weight=0, minsize=380)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_left()
        self._build_right()
        self._fill_static()
        self.refresh_theme()
        self._load_example(next(iter(EXAMPLES)))

    # ------------------------------------------------------------------ layout
    def _build_left(self) -> None:
        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(3, weight=1)
        self._label(left, f"{NAME.upper()} EXAMPLES").grid(row=0, column=0, sticky="w", pady=(0, 3))
        self.menu = ctk.CTkOptionMenu(left, values=list(EXAMPLES), command=self._load_example,
                                      dynamic_resizing=False, anchor="w", height=32)
        self.menu.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self._label(left, f"{NAME.upper()} PROGRAM").grid(row=2, column=0, sticky="w")
        self.editor = ctk.CTkTextbox(left, font=(MONO, 14), wrap="none", fg_color=C("panel"), text_color=C("text"),
                                     corner_radius=8, border_width=1, border_color=C("border"), undo=True)
        self.editor.grid(row=3, column=0, sticky="nsew", pady=(3, 10))
        self.editor.bind("<Control-Return>", lambda _e: (self.compile(), "break")[1])
        ctk.CTkButton(left, text="▶  Compile with the AJLang compiler", height=38,
                      font=ctk.CTkFont(size=14, weight="bold"), command=self.compile
                      ).grid(row=4, column=0, sticky="ew")
        opts = ctk.CTkFrame(left, fg_color="transparent")
        opts.grid(row=5, column=0, sticky="w", pady=(8, 0))
        self.opt_on = ctk.BooleanVar(value=True)
        self.dce_on = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(opts, text="Optimize", variable=self.opt_on, width=20, command=self._opt_toggled
                        ).pack(side="left")
        self.dce_box = ctk.CTkCheckBox(opts, text="Dead code elimination", variable=self.dce_on, width=20,
                                       command=self.compile)
        self.dce_box.pack(side="left", padx=(14, 0))
        self.phase_line = ctk.CTkLabel(left, text="", anchor="w", justify="left", text_color=C("muted"),
                                       font=ctk.CTkFont(size=12), wraplength=370)
        self.phase_line.grid(row=6, column=0, sticky="w", pady=(8, 0))
        ctk.CTkLabel(left, text="Ctrl+Enter in the program box also compiles", text_color=C("muted"),
                     font=ctk.CTkFont(size=11)).grid(row=7, column=0, sticky="w", pady=(4, 0))

    def _opt_toggled(self) -> None:
        self.dce_box.configure(state="normal" if self.opt_on.get() else "disabled")
        self.compile()

    def _build_right(self) -> None:
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        self.tabs = TabRows(right, TOP, self._switch)
        self.tabs.grid(row=0, column=0, sticky="w", pady=(0, 8))
        host = ctk.CTkFrame(right, fg_color="transparent")
        host.grid(row=1, column=0, sticky="nsew")
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)

        def put(w):
            w.grid(row=0, column=0, sticky="nsew")
            return w

        self.rules_box = put(make_box(host, font_size=13))
        gram = put(ctk.CTkFrame(host, fg_color="transparent"))
        gram.grid_columnconfigure(0, weight=1)
        gram.grid_rowconfigure(0, weight=1)
        self.grammar_box = make_box(gram, font_size=13, wrap="none")
        self.grammar_box.grid(row=0, column=0, sticky="nsew")
        ctk.CTkButton(gram, text="Open this grammar in the Grammar Lab  →", height=34,
                      command=self.on_grammar).grid(row=1, column=0, sticky="w", pady=(8, 0))

        self.lex = put(_SubView(host, (("Tokens", "Patterns"),)))
        self.tokens = DataTable(self.lex.host, [("no", "#", 40, "center"), ("kind", "Class", 90, "w"),
                                                ("lexeme", "Lexeme", 150, "w"), ("line", "Line", 56, "center"),
                                                ("col", "Column", 66, "center"), ("pat", "Pattern", 240, "w")],
                                stretch="pat", rows=14, on_select=self._token_picked)
        self.patterns_box = make_box(self.lex.host, font_size=13, wrap="none")
        self.lex.add({"Tokens": self.tokens, "Patterns": self.patterns_box})

        self.syn = put(_SubView(host, (("Parse Tree", "AST", "Parse Steps"), ("First & Follow", "LL(1) Table", "Derivations"))))
        self.ptree, self.atree = TreePanel(self.syn.host), TreePanel(self.syn.host)
        self.steps_box = make_box(self.syn.host, font_size=12, wrap="none")
        self.ff_box = make_box(self.syn.host, font_size=12, wrap="none")
        self.ll1_box = make_box(self.syn.host, font_size=12, wrap="none")
        self.der_box = make_box(self.syn.host, font_size=12, wrap="none")
        self.syn.add({"Parse Tree": self.ptree, "AST": self.atree, "Parse Steps": self.steps_box,
                      "First & Follow": self.ff_box, "LL(1) Table": self.ll1_box, "Derivations": self.der_box})

        self.sem = put(_SubView(host, (("Symbols", "Scopes", "Messages", "Checks"),)))
        self.symbols = DataTable(self.sem.host, [("no", "#", 36, "center"), ("name", "Name", 110, "w"),
                                                 ("type", "Type", 60, "center"), ("how", "Declared by", 90, "center"),
                                                 ("level", "Block level", 80, "center"), ("where", "Line:Col", 76, "center"),
                                                 ("uses", "Read", 50, "center"), ("assigns", "Write", 50, "center"),
                                                 ("note", "Notes", 160, "w")], stretch="note", rows=14,
                                 on_select=self._symbol_picked)
        self.symbols.set_row_colors({"unused": "warn", "normal": "text"})
        self.scopes_box = make_box(self.sem.host, font_size=13, wrap="none")
        self.msgs = DataTable(self.sem.host, [("kind", "Kind", 80, "w"), ("phase", "Phase", 80, "w"),
                                              ("where", "Line:Col", 76, "center"), ("msg", "Message", 460, "w")],
                              stretch="msg", rows=14, on_select=self._msg_picked)
        self.msgs.set_row_colors({"error": "err", "warning": "warn"})
        self.checks_box = make_box(self.sem.host, font_size=13)
        self.sem.add({"Symbols": self.symbols, "Scopes": self.scopes_box, "Messages": self.msgs, "Checks": self.checks_box})

        self.icg_view = put(IcgView(host, self._highlight))
        self.opt_view = put(OptimizeView(host, self._highlight, None))
        self.cg_view = put(CodegenView(host, self._highlight))

        self.pages = {"The 6 Rules": self.rules_box, "Grammar": gram, "1 · Lexical": self.lex, "2 · Syntax": self.syn,
                      "3 · Semantic": self.sem, "4 · Intermediate Code": self.icg_view,
                      "5 · Optimization": self.opt_view, "6 · Code Generation": self.cg_view}
        self.tabs.set("The 6 Rules")
        self._switch("The 6 Rules")

    @staticmethod
    def _label(master, text: str) -> ctk.CTkLabel:
        return ctk.CTkLabel(master, text=text, text_color=C("muted"), font=ctk.CTkFont(size=11, weight="bold"))

    def _fill_static(self) -> None:
        chunks: list[tuple[str, Optional[str]]] = [
            (f"{NAME}: a small language with six rules and its own compiler\n\n", "head"),
            ("Designed by Ammar Jahangir. AJLang is NOT translated to C++. It has its own scanner, LL(1) parser,\n"
             "parse tree, abstract syntax tree, symbol table, semantic checks and three-address code. Then it uses\n"
             "the shared optimizer and code generator (like GCC or LLVM) and runs on the MiniASM machine.\n\n", None)]
        for num, title, text in RULES:
            chunks.append((f"Rule {num}.  {title}\n", "head"))
            chunks.append((f"    {text}\n\n", None))
        set_text(self.rules_box, chunks)
        set_text(self.grammar_box, [("Context-free grammar of AJLang (LL(1), no left recursion, left factored)\n\n", "head"),
                                    (GRAMMAR + "\n\n", None),
                                    ("Terminals: let show ask if else while  id num str  = ; { } ( ) + - * / %  < > <= >= == !=\n"
                                     "ε means empty. Expr' and Term' remove the left recursion of  Expr -> Expr + Term.\n", None)])
        set_text(self.patterns_box, [("Token classes and the pattern (regular expression) of each\n\n", "head")]
                 + [(f"{k:<9}{p:<44}{d}\n", None) for k, p, d in PATTERNS]
                 + [("\nThe scanner reads left to right, takes the longest match, and checks a name against the\n"
                     "keyword list: " + ", ".join(sorted(KEYWORDS)) + ".\n", None)])
        set_text(self.checks_box, [("What the semantic phase checks\n\n", "head")]
                 + [(f"•  {t}\n\n", None) for t in SEMANTIC_RULES])

    def refresh_theme(self) -> None:
        self.editor.configure(fg_color=C("panel"), text_color=C("text"), border_color=C("border"))
        tb = self.editor._textbox
        tb.tag_config("hl", background=P("accent"), foreground="#000000")
        tb.tag_config("diag", underline=True, foreground=P("err"))
        for w in (self.ptree, self.atree, self.icg_view, self.opt_view, self.cg_view, self.tokens, self.symbols, self.msgs):
            w.refresh_theme()
        for box in (self.rules_box, self.grammar_box, self.patterns_box, self.scopes_box, self.checks_box,
                    self.steps_box, self.ff_box, self.ll1_box, self.der_box):
            box.tag_config("head", foreground=P("accent"))
            box.tag_config("err", foreground=P("err"))

    def _switch(self, name: str) -> None:
        self.pages[name].tkraise()

    def _show(self, name: str) -> None:
        self.tabs.set(name)
        self._switch(name)

    # --------------------------------------------------------------- highlight / clicks
    def _highlight(self, ranges: Sequence[tuple[int, int, int]]) -> None:
        tb = self.editor._textbox
        tb.tag_remove("hl", "1.0", "end")
        for line, col, ln in ranges:
            tb.tag_add("hl", f"{line}.{max(0, col - 1)}", f"{line}.{max(0, col - 1) + max(1, ln)}")
        if ranges:
            tb.see(f"{ranges[0][0]}.{max(0, ranges[0][1] - 1)}")

    def _token_picked(self, iid: str) -> None:
        if self.result:
            t = self.result.tokens[int(iid)]
            if t.kind != "eof":
                self._highlight([(t.line, t.col, len(t.text))])

    def _symbol_picked(self, iid: str) -> None:
        if self.result:
            s = self.result.symbols[int(iid)]
            self._highlight([(s.line, s.col, len(s.name))])

    def _msg_picked(self, iid: str) -> None:
        if self.result:
            p = self.result.problems[int(iid)]
            self._highlight([(p.line, p.col, p.length)])

    # ------------------------------------------------------------------- logic
    def _load_example(self, name: str) -> None:
        self.menu.set(name)
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", EXAMPLES[name])
        self.compile()

    def compile(self) -> None:
        res = self.result = compile_aj(self.editor.get("1.0", "end-1c"), self.opt_on.get(), self.dce_on.get())
        self._highlight([])
        tb = self.editor._textbox
        tb.tag_remove("diag", "1.0", "end")
        for p in res.errors:
            tb.tag_add("diag", f"{p.line}.{max(0, p.col - 1)}", f"{p.line}.{max(0, p.col - 1) + max(1, p.length)}")

        # phase 1
        self.tokens.clear()
        pat = {"keyword": PATTERNS[0][1], "id": PATTERNS[2][1], "num": PATTERNS[3][1], "str": PATTERNS[1][1], "op": "operator / punctuation", "eof": "end of input"}
        for i, t in enumerate(res.tokens):
            self.tokens.add(str(i), (i + 1, t.kind, t.text, t.line, t.col, pat.get(t.kind, "")))
        # phase 2
        if res.parse_tree is not None and res.status["syntax"] == "ok":
            self.ptree.set_tree(res.parse_tree)
            self.atree.set_tree(res.ast)
        else:
            msg = "No tree: the program has a lexical or syntax error."
            self.ptree.show_message(msg)
            self.atree.show_message(msg)
        self._fill_parse_info(res)
        # phase 3
        self.symbols.clear()
        for i, s in enumerate(res.symbols):
            unused = s.uses == 0
            self.symbols.add(str(i), (i + 1, s.name, s.type, s.how, s.level, f"{s.line}:{s.col}", s.uses, s.assigns,
                                      "never read" if unused else ""), tag="unused" if unused else "normal")
        self._fill_scopes(res)
        self.msgs.clear()
        for i, p in enumerate(res.problems):
            self.msgs.add(str(i), ("warning" if p.warning else "error", p.phase, f"{p.line}:{p.col}", p.message),
                          tag="warning" if p.warning else "error")
        # phases 4-6 reuse the C++ views
        ad = _Adapter(res)
        self.icg_view.show(ad)
        self.opt_view.show(ad)
        self.cg_view.show(ad)

        self._update_status(res)
        if res.errors:
            first = next(k for k, v in res.status.items() if v == "error")
            self._show({v: k for k, v in PHASE_KEYS.items()}[first])
            (self.lex if first == "lexical" else self.syn if first == "syntax" else self.sem).set(
                "Tokens" if first == "lexical" else "Parse Tree" if first == "syntax" else "Messages")
        else:
            self._show("4 · Intermediate Code")

    def _fill_parse_info(self, res: AJCompilation) -> None:
        words = " ".join((t.kind if t.kind in ("id", "num", "str") else t.text)
                         for t in res.tokens if t.kind != "eof")
        try:
            lab = analyze(GRAMMAR, words, "words")
            sec = lab.sections
            for box, key in ((self.steps_box, "Predictive Parse"), (self.ff_box, "First & Follow"),
                             (self.ll1_box, "LL(1) Table"), (self.der_box, "Derivations")):
                text = sec.get(key, "(not available)")
                if key in ("Predictive Parse", "Derivations") and res.status["lexical"] != "ok":
                    text = "Not run: the scanner found an error, so there is no token list to parse."
                set_text(box, [(f"{key}  (AJLang grammar, your program's tokens: id / num stand for any name / number)\n\n", "head"),
                               (text + "\n", None)])
        except Exception as e:  # the lab must never break the compiler page
            for box in (self.steps_box, self.ff_box, self.ll1_box, self.der_box):
                set_text(box, [(f"Could not build this table: {e}\n", "err")])

    def _fill_scopes(self, res: AJCompilation) -> None:
        if not res.symbols:
            set_text(self.scopes_box, [("No names were declared (or the check did not run).\n", None)])
            return
        chunks = [("Names by block level (level 1 = outside every { } ; each { } goes one level deeper)\n\n", "head")]
        for lvl in sorted({s.level for s in res.symbols}):
            chunks.append((f"level {lvl}   " + ("global part of the program" if lvl == 1 else f"inside {lvl - 1} nested block(s)") + "\n", "head"))
            for s in res.symbols:
                if s.level == lvl:
                    chunks.append((f"    {s.name:<12} int   declared by {s.how} at {s.line}:{s.col}   read {s.uses}x, written {s.assigns}x\n", None))
            chunks.append(("\n", None))
        set_text(self.scopes_box, chunks)

    def _update_status(self, res: AJCompilation) -> None:
        names = (("lexical", "1 Lexical"), ("syntax", "2 Syntax"), ("semantic", "3 Semantic"), ("icg", "4 ICG"),
                 ("optimize", "5 Optimize"), ("codegen", "6 Codegen"))
        self.phase_line.configure(text="   ".join(f"{n} {MARK.get(res.status.get(k, 'pending'), '·')}" for k, n in names)
                                  + ("\n" + str(res.errors[0]) if res.errors else
                                     ("\n" + str(res.warnings[0]) if res.warnings else "\nAll phases passed.")),
                                  text_color=P("err") if res.errors else (P("warn") if res.warnings else P("ok")))


class _SubView(ctk.CTkFrame):
    """A phase page: tab buttons on top, the pages below (same look as the C++ phase views)."""

    def __init__(self, master, rows) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.tabs = TabRows(self, rows, self._switch)
        self.tabs.grid(row=0, column=0, sticky="w", pady=(0, 8))
        self.host = ctk.CTkFrame(self, fg_color="transparent")
        self.host.grid(row=1, column=0, sticky="nsew")
        self.host.grid_columnconfigure(0, weight=1)
        self.host.grid_rowconfigure(0, weight=1)
        self.pages: dict = {}

    def add(self, pages: dict) -> None:
        self.pages = pages
        for w in pages.values():
            w.grid(row=0, column=0, sticky="nsew")
        first = next(iter(pages))
        self.tabs.set(first)
        self._switch(first)

    def _switch(self, name: str) -> None:
        self.pages[name].tkraise()

    def set(self, name: str) -> None:
        self.tabs.set(name)
        self._switch(name)