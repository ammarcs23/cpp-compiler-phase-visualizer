<p align="center"><img src="assets/logo_horizontal.png" alt="Compiler Visualizer" width="420"></p>

# Compiler Visualizer

A desktop app that shows what every phase of a compiler does to your C++ code, step by step.
Write (or paste) a C++ program, press **Compile**, and inspect each phase.
The project also contains **AJLang**, a small language of our own (6 rules, its own grammar and its **own compiler**, not a C++ translator).

**Developed by** Ammar Jahangir  
**Supervised by** Dr. Shafina Bibi  
**University of Kotli, AJ&K**

Version 0.8.0. Built with Python and CustomTkinter. The compiler itself (`compiler/`) contains no GUI code,
so each phase can be tested and extended on its own.

## Features

| Phase | Status | What you see |
|-------|--------|--------------|
| 1. Lexical analysis | Done | Token table, symbol table, token stream, diagnostics |
| 2. Syntax analysis | Done | Step-by-step parsing trace, parse tree, AST, grammar |
| 3. Semantic analysis | Done | Decorated AST, attribute evaluation, types, conversions, SDD / SDT lab |
| 4. Intermediate code | Done | Three-address code, quadruples / triples, basic blocks, flow graph |
| 5. Optimization | Done | Constant folding / propagation, CSE, loop-invariant code, dead code, jump optimization |
| 6. Code generation | Done | Assembly for a register machine: register allocation, stack frames, peephole, and a simulator that runs it |

### Lexical analysis
Tabs: **Tokens, Symbol Table, Operations, Scopes, Patterns, Preprocessor, Recovery, Token Stream.**
- Splits the source into tokens: keywords, identifiers, literals, operators, punctuation and directives.
- **Symbol table**: every identifier is stored once, with its category, first position, number of uses and the lines it appears on. Names from the standard library (`cout`, `endl`, ...) are flagged separately.
- **Operations**: the `lookup` / `insert` log of the symbol table, word by word ("found", "not found, inserted"), with reserved words looked up first (Lecture 4).
- **Scopes**: the scoped symbol table built from the program: type, kind, scope level, address (byte offset), size, array bounds, function parameters, plus the search from the current scope up to the global scope.
- **Patterns**: token / pattern (regular expression) / lexeme table, and the relational-operator state machine that explains the lookahead for `<` vs `<=` (Lecture 3 and 5).
- **Preprocessor**: `#define` (object-like and function-like macros) and `#undef`, with every expansion shown ("written as" and "becomes").
- **Recovery**: what the scanner did after each lexical error (panic mode: skip characters, skip the rest of the line, and so on).
- Selecting a token or symbol highlights it in the editor.
- Warns about misspelled headers (for example `<isotream>`) and misspelled keywords (`fi (a == 1)` gives "did you mean `if`?").
- Reports invalid characters and malformed literals with line and column.

### Syntax analysis
- Recursive-descent parser, one function per grammar rule.
- **Parsing steps**: every ENTER / CHOOSE / MATCH / EXIT / ERROR step, with Play, Back and Next controls.
- **Parse tree**: grows step by step, with a diagram view and an outline view.
- **AST**: only what the program means, without grammar scaffolding, `;`, braces or parentheses.
- **Derivations**: leftmost and rightmost derivation of any statement (or the whole program), one rewrite per step.
- **Precedence**: operator precedence and associativity table generated from the parser itself, and an ambiguity demo: the same expression parsed with an ambiguous grammar (several trees) and with the layered grammar (one tree).
- **Error recovery**: after a syntax error the parser recovers in panic mode (skips to the next `;` or `}`) and keeps checking, so one run reports every error.
- Syntax errors are reported with their position (for example a missing `;`) and marked in the editor.

### Semantic analysis
Tabs: **Decorated AST, Evaluation Steps, Symbols & Types, Conversions, Attribute Grammar, SDT Lab, SDT Notation, Why Semantics, Semantic Errors.**
- **Semantic errors**: undeclared names (with "did you mean"), redeclaration, type mismatch, invalid operands, wrong argument count or type, bad `return`, assignment to `const` or a non-lvalue, array size / index / bounds, `break` outside a loop, division by zero, bad conditions.
- **Warnings**: narrowing conversions, use before a value is given, unused variables, unreachable code, missing `main`, missing `return`.
- **Decorated (annotated) AST**: the AST with `type`, `val` and other attributes on every node, as a table or a diagram. Selecting a node highlights it in the editor.
- **Evaluation Steps**: every semantic rule that ran (synthesized, inherited or check), with Play / Back / Next.
- **Symbols & Types**, **Conversions** (widening / narrowing coercions).
- **Attribute Grammar**: the SDD (production + semantic rule) the analyzer implements; S-attributed vs L-attributed.
- **SDT Lab**: type an expression: annotated parse tree, evaluation order, dependency graph, top-down (L-attributed) and bottom-up (postfix, value stack) translation, and the inherited attribute `L.inh` for declarations such as `int a, b, c;`.
- **SDT Notation**: SDD vs SDT, `{ action }` syntax, synthesized and inherited attributes.
- **Why Semantics**: what semantic analysis adds beyond syntax (lecture 10 theory).
- **Semantic Errors**: a catalogue of typical errors; **Load this example** puts the example in the editor and compiles it.

### Intermediate code generation
Tabs: **Three-Address Code, Quadruples, Triples, Indirect Triples, Basic Blocks, Flow Graph, Generation Steps, Address Tree, Expression Lab, Translation Scheme, Notation.**
- Runs only when the program has no semantic errors. Temporaries (`t1`, `t2` ...) hold intermediate results, labels (`L1` ...) mark jump targets.
- Conditions become **jumping code** with short-circuit `&&` / `||` / `!`; `if`, `while`, `do-while`, `for`, `break`, `continue`, arrays, function calls, `cin` / `cout` and implicit conversions are translated.
- The same code shown as **quadruples**, **triples** (results referred to by number) and **indirect triples** (a pointer list in front of the triples).
- **Basic blocks** (leaders) and a drawn **control-flow graph** with back edges for loops.
- **Generation Steps**: for every instruction, the grammar rule and the `gen()` action that produced it.
- **Address Tree**: the AST with the `addr` attribute of every expression.
- **Expression Lab**: one expression as postfix, DAG (shared sub-expressions), **Tree Forms** (parse tree, syntax tree and DAG side by side), TAC from the tree versus the DAG, and quadruples, triples and indirect triples. A **Presets** menu loads the practice expressions from the lecture.
- **Notation**: why an intermediate representation (m + n instead of m × n translators), kinds of IR (high-level / low-level, graphical / tuple / stack, SSA mentioned), and the TAC instruction names.

### Optimization
Tabs: **Before / After, Optimized Code, Pass Log, Passes, Data Flow, Flow Graph, Quadruples, Techniques, Lecture Examples.**
- Ten passes: constant propagation, copy propagation, constant folding, algebraic simplification, strength reduction, common sub-expressions, jump optimization, unreachable code, loop-invariant code motion and dead code elimination. They run in rounds until nothing changes.
- **Before / After**: the two versions side by side (red = removed, orange = changed, green = new or moved).
- **Pass Log**: every single change with the reason ("`b` is the constant 4 at this point"); filter by pass.
- **Passes**: switch passes on or off and optimize again, to see what each one contributes.
- **Data Flow**: liveness analysis (USE, DEF, IN, OUT per basic block) that finds the dead code.
- **Flow Graph**: the control-flow graph before or after optimization.
- **Techniques**: the definition and advantages of optimization, and a map from every lecture technique to the pass that does it.
- **Lecture Examples**: seven examples from the slides (constant folding and propagation, common sub-expression, code movement, dead code, strength reduction); one click loads the program into the editor and compiles it.
- Safe by design: globals, reference parameters and the results of `&&` / `||` are never touched, and divisions are never moved out of a loop. The tests run the three-address code before and after optimization in a small interpreter and compare the output.

### Code generation
Tabs: **Assembly, Allocation Trace, Stack Frames, Peephole, Execution, Registers, Machine, Techniques.** The bar above lets you choose the number of registers (3 to 8), whether to start from the optimized or the original three-address code, and whether the peephole optimizer runs.
- Target: a small register machine (MiniASM) with R0-R7, SP, FP, a downward-growing stack and about 50 instructions. It is not x86: a simple machine shows the ideas clearly, and the generated code can really be **run**.
- **Assembly**: the whole program (data section, `_start`, every function); select a line to find the C++ statement; copy it with one click.
- **Allocation Trace**: for every three-address instruction the code it became, the reasoning of `getReg` (free register, reuse of a dead value, spill of the value used farthest away), the register descriptor and the address descriptor (`*` = only in the register).
- **Stack Frames**: arguments, return address, saved FP, locals, arrays and spilled temporaries, as a table and a diagram.
- **Peephole**: every rewrite (self-move, store then load, `x + 0`, jump to the next line, branch over a jump, jump to a jump, unreachable code) and the list of rules.
- **Execution**: runs the machine code with your input values, step by step with registers and stack, and checks that the output equals the output of the three-address code.
- **Registers**: the same program with 3 to 8 registers: more registers, fewer spills, loads and stores.
- Reference parameters (`int &x`) and array parameters are passed as addresses (`LEA`) and used with `LD` / `ST` through a pointer.
- The tests compile many programs (recursion, references, arrays, floats, globals, spilling) with 3, 4, 6 and 8 registers, with and without the optimizer and peephole, run them on the simulator and compare the output with the three-address code.
- **Techniques** tab: what a code generator is, its input, the kinds of target program (absolute, relocatable, assembly) and its four tasks (memory management, instruction selection, instruction scheduling, register allocation).
- Not covered: a real x86/ARM emitter, graph-colouring allocation across blocks, instruction scheduling (theory only), string concatenation.

### Grammar Lab (sidebar, under TOOLS)
Type any context-free grammar and an input sentence; choose a ready-made example from the lectures. It shows:
- **Cleanup**: left recursion removal and left factoring, step by step.
- **First & Follow**: the sets and how they were found.
- **LL(1) Table**: the conditions for LL(1), the table, and any conflicts.
- **Predictive Parse**: the stack / input / action table.
- **Derivations**: leftmost and rightmost derivation and the parse tree.
- **Shift-Reduce**: SLR(1) item sets, ACTION/GOTO table and the shift / reduce trace.
- **Backtracking**: the top-down parser that tries productions and undoes them.
- **Ambiguity**: every parse tree of the sentence, with the grouping each one implies.

### AJLang: our own language (sidebar, under TOOLS)
A tiny language with six rules, designed for this project:

1. Every statement ends with `;`; `{ }` groups statements; `#` starts a comment.
2. `let x = 5;` declares a number variable (`let x;` alone gives 0), `let s = "hi";` a text variable (declare before use; a name declared inside `{ }` lives until the closing `}`).
3. `x = x + 1;` assigns (a number variable keeps numbers, a text variable keeps text); expressions use `+ - * / %` and brackets.
4. `show expr;` prints a number, `show "text";` prints a text, `ask x;` reads a number (and declares `x` if it is new).
5. `if a < b { ... } else { ... }` (the condition may also be in brackets: `if (a < b)`)
6. `while a < b { ... }`, `do { ... } while a < b;` and `for let i = 0; i < 5; i = i + 1 { ... }` (the for header may also be in brackets)

```
Program  -> StmtList
StmtList -> Stmt StmtList | ε
Stmt     -> let id = Expr ; | id = Expr ; | show Expr ; | ask id ; | if Cond Block ElsePart | while Cond Block
ElsePart -> else Block | ε
Block    -> { StmtList }
Cond     -> Expr Rel Expr
Expr     -> Term Expr'      Expr' -> + Term Expr' | - Term Expr' | ε
Term     -> Factor Term'    Term' -> * Factor Term' | / Factor Term' | % Factor Term' | ε
Factor   -> ( Expr ) | num | id
```
The grammar is LL(1) (checked by the Grammar Lab, which has it as a preset).

**AJLang has its own compiler.** It is not converted to C++:

| Phase | What AJLang does itself |
|---|---|
| 1 Lexical | own scanner: tokens with line and column |
| 2 Syntax | LL(1) recursive-descent parser: **parse tree** and **AST**, recovers after an error and reports several |
| 3 Semantic | **symbol table** with block scopes, declare-before-use, no double declaration, division by zero, unused-variable warning, "did you mean ...?" hints (also for `a` vs `A`) |
| 4 Intermediate code | own **three-address code**, made from the AJLang AST |
| 5 Optimization | the shared optimizer (same one the C++ side uses) |
| 6 Code generation | the shared code generator (MiniASM) and simulator |

Tabs: **The 6 Rules, Grammar, Tokens, Symbols, Parse Tree, AST, Three-Address Code, Optimized Code, Assembly, Output** (type the numbers for `ask`, press Run).
- The tests compile every example with AJLang and, as a check, also as C++, and require identical output.
- Seventeen examples (factorial, sum, countdown, optimizer demo, ...) including four with errors. Limits: numbers and text variables (no text arithmetic, no text comparison, no reading text), no functions, no arrays.

### Other
- After **Compile**, a dialog asks which phase you want to look at (lexical, syntax, semantic, intermediate code, optimization or code generation) and shows a pass / warning / error summary for each.
- Code editor with line numbers, live token colouring, auto-indent and error markers.
- Dark and light themes.
- Shortcuts: `Ctrl+Enter` or `F5` to compile.

## Supported C++ subset

- `#include <header>`, `#define` / `#undef` macros and `using namespace std;`
- Functions and parameters, blocks, `return`
- Declarations with initializers: `int`, `float`, `double`, `char`, `bool`, `string`, `long`, `short`, `signed`, `unsigned`, `const`, arrays
- `if` / `else`, `while`, `do ... while`, `for`, `break`, `continue`
- Expressions: arithmetic, comparison, logical, assignment (`= += -= *= /= %=`), `++` / `--`, function calls, array indexing, `cout << ... << endl`
- `//` and `/* */` comments

Not supported yet: pointers, classes and structs, templates, `switch`, the ternary operator `?:`,
bitwise operators, member access (`.`, `->`) and directives other than `#include`, `#define` and `#undef`.

## Run it

Requires Python 3.10 or newer (developed on 3.12).

```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Terminal mode (no GUI):

```bash
python main.py --cli file.cpp
python main.py --cli "int x = 1;"
```

Run the tests:

```bash
python -m unittest discover -s tests -t .
```

## Project layout

```
Compiler Construction Semester Project/
├── main.py                 entry point
├── requirements.txt
├── assets/                 logo (png, svg, ico)
├── compiler/               the compiler, no GUI imports
│   ├── tokens.py           TokenType, Token, keyword tables
│   ├── errors.py           CompileError (phase, message, line, col)
│   ├── symbols.py          symbol table and its lookup / insert log
│   ├── scopes.py           scoped symbol table (types, levels, addresses)
│   ├── patterns.py         token patterns and the relational-operator DFA
│   ├── lexer.py            Phase 1: scanner, macros, error recovery
│   ├── ast_nodes.py        parse-tree and AST nodes
│   ├── parser.py           Phase 2: recursive-descent parser, trace, error recovery
│   ├── derivation.py       leftmost / rightmost derivations
│   ├── precedence.py       precedence table and ambiguity demo
│   ├── semantic.py         Phase 3: type checking, decorated AST, attribute steps
│   ├── sdt.py              SDD / SDT engine for the SDT Lab
│   ├── icg.py              Phase 4: three-address code, quads / triples, blocks
│   ├── optimizer.py        Phase 5: optimization passes, liveness, change log
│   ├── codegen.py          Phase 6: instruction selection, register allocation, frames, peephole
│   ├── machine.py          Phase 6: the target machine, assembler and simulator
│   ├── tacvm.py            interpreter for three-address code (checks)
│   ├── grammar_lab.py      FIRST/FOLLOW, LL(1), SLR(1), backtracking, ambiguity
│   ├── mylang.py           AJLang: rules, grammar, scanner, parser, trees, checks, own three-address code
│   └── pipeline.py         PHASES list and compile_source()
├── gui/
│   ├── app.py              main window, sidebar, toolbar
│   ├── editor.py           code editor with line numbers and overlays
│   ├── chooser.py          "which phase?" dialog after Compile
│   ├── lexical_view.py     tokens, symbol table, scopes, patterns, macros, recovery
│   ├── syntax_view.py      parsing steps, parse tree, AST, derivations, precedence
│   ├── semantic_view.py    decorated AST, steps, symbols, SDD, SDT Lab
│   ├── icg_view.py         TAC, quads / triples, blocks, flow graph, Expression Lab
│   ├── optimize_view.py    before / after, pass log, pass switches, data flow
│   ├── codegen_view.py     assembly, allocation trace, frames, peephole, execution
│   ├── lab_view.py         Grammar Lab
│   ├── mylang_view.py      AJLang page
│   ├── tree_panel.py       tree viewer (diagram / outline)
│   ├── tree_canvas.py      zoomable tree drawing
│   ├── widgets.py          shared table, banner and message widgets
│   └── theme.py            dark and light palettes
└── tests/
    ├── test_lexer.py
    ├── test_parser.py
    ├── test_extras.py      symbol table log, scopes, macros, derivations, precedence
    ├── test_lab.py         Grammar Lab
    ├── test_semantic.py    semantic errors, decorated tree, SDT
    ├── test_icg.py         three-address code, quads / triples, blocks
    ├── test_optimizer.py   optimization passes + same-output checks
    ├── test_codegen.py     machine code run on the simulator == three-address code output
    ├── test_mylang.py      AJLang: grammar is LL(1), own compiler, matches C++ route, errors
    └── tac_vm.py           imports the interpreter from compiler/tacvm.py
```

## Adding the next phase

1. Write `compiler/<phase>.py`. It takes the previous phase's output and returns a result object plus a list of `CompileError`s.
2. Call it from `compile_source` in `compiler/pipeline.py` and set its entry in `PHASES` to `implemented=True`.
3. Add a view in `gui/` and register it in `App.views` (`gui/app.py`). The sidebar button already exists.

## Roadmap

- Real-target back end (x86-64 or ARM) and graph-colouring register allocation
- Standalone Windows installer (PyInstaller and Inno Setup), planned once all phases are done