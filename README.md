# Compiler Visualizer

A desktop app that shows what every phase of a compiler does to your C++ code, step by step.
Write (or paste) a C++ program, press **Compile**, and inspect each phase.

Built with Python and CustomTkinter. The compiler itself (`compiler/`) contains no GUI code,
so each phase can be tested and extended on its own.

## Features

| Phase | Status | What you see |
|-------|--------|--------------|
| 1. Lexical analysis | Done | Token table, symbol table, token stream, diagnostics |
| 2. Syntax analysis | Done | Step-by-step parsing trace, parse tree, AST, grammar |
| 3. Semantic analysis | Planned | Type and scope checking |
| 4. Intermediate code | Planned | Three-address code |
| 5. Optimization | Planned | Constant folding, dead-code removal |
| 6. Code generation | Planned | Target code |

### Lexical analysis
- Splits the source into tokens: keywords, identifiers, literals, operators, punctuation and `#include` directives.
- **Symbol table**: every identifier is stored once, with its category, first position, number of uses and the lines it appears on. Names from the standard library (`cout`, `endl`, ...) are flagged separately.
- Selecting a token or symbol highlights it in the editor.
- Warns about misspelled headers (for example `<isotream>`) and suggests the correct name.
- Reports invalid characters and malformed literals with line and column.

### Syntax analysis
- Recursive-descent parser, one function per grammar rule.
- **Parsing steps**: every ENTER / CHOOSE / MATCH / EXIT / ERROR step, with Play, Back and Next controls.
- **Parse tree**: grows step by step, with a diagram view and an outline view.
- **AST**: only what the program means, without grammar scaffolding, `;`, braces or parentheses.
- Syntax errors are reported with their position (for example a missing `;`) and marked in the editor.

### Other
- After **Compile**, a dialog asks which phase you want to look at (lexical or syntax) and shows a pass / warning / error summary for each.
- Code editor with line numbers, live token colouring, auto-indent and error markers.
- Dark and light themes.
- Shortcuts: `Ctrl+Enter` or `F5` to compile.

## Supported C++ subset

- `#include <header>` and `using namespace std;`
- Functions and parameters, blocks, `return`
- Declarations with initializers: `int`, `float`, `double`, `char`, `bool`, `string`, `long`, `short`, `signed`, `unsigned`, `const`, arrays
- `if` / `else`, `while`, `do ... while`, `for`, `break`, `continue`
- Expressions: arithmetic, comparison, logical, assignment (`= += -= *= /= %=`), `++` / `--`, function calls, array indexing, `cout << ... << endl`
- `//` and `/* */` comments

Not supported yet: pointers, classes and structs, templates, `switch`, the ternary operator `?:`,
bitwise operators, member access (`.`, `->`) and directives other than `#include`.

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
├── compiler/               the compiler, no GUI imports
│   ├── tokens.py           TokenType, Token, keyword tables
│   ├── errors.py           CompileError (phase, message, line, col)
│   ├── symbols.py          symbol table
│   ├── lexer.py            Phase 1: scanner
│   ├── ast_nodes.py        parse-tree and AST nodes
│   ├── parser.py           Phase 2: recursive-descent parser, trace, grammar
│   └── pipeline.py         PHASES list and compile_source()
├── gui/
│   ├── app.py              main window, sidebar, toolbar
│   ├── editor.py           code editor with line numbers and overlays
│   ├── chooser.py          "which phase?" dialog after Compile
│   ├── lexical_view.py     tokens, symbol table, token stream
│   ├── syntax_view.py      parsing steps, parse tree, AST
│   ├── tree_panel.py       tree viewer (diagram / outline)
│   ├── tree_canvas.py      zoomable tree drawing
│   ├── widgets.py          shared table, banner and message widgets
│   └── theme.py            dark and light palettes
└── tests/
    ├── test_lexer.py
    └── test_parser.py
```

## Adding the next phase

1. Write `compiler/<phase>.py`. It takes the previous phase's output and returns a result object plus a list of `CompileError`s.
2. Call it from `compile_source` in `compiler/pipeline.py` and set its entry in `PHASES` to `implemented=True`.
3. Add a view in `gui/` and register it in `App.views` (`gui/app.py`). The sidebar button already exists.

## Roadmap

- Semantic analysis: symbol table with types and scopes, type checking
- Intermediate code generation (three-address code)
- Optimization
- Code generation
- Standalone Windows installer (PyInstaller and Inno Setup), planned once all phases are done
