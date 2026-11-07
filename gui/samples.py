"""Example programs offered in the "Samples" menu (kept in code so the
packaged .exe needs no extra data files)."""

SAMPLES = {
    "Precedence: 2 + 3 * 4": "2 + 3 * 4",
    "Parentheses: (2 + 3) * 4": "(2 + 3) * 4",
    "Mixed: 10 / 2 - 3 * (4 + 1)": "10 / 2 - 3 * (4 + 1);",
    "Unary & floats": "-3.5 * +(2 - .5) / 1e2",
    "Comments": "/* total */ 8 / 4 + 1   // trailing comment",
    "Lexical error: bad character": "3 + 4 $ 5",
    "Lexical error: malformed number": "1.2.3 + 4",
    "Syntax error: missing ')'": "(2 + 3 * 4",
    "Syntax error: missing operator": "2 3 + 4",
    "Syntax error: dangling operator": "5 + * 3",
}
