"""Phase 4: three-address code, quadruples / triples, basic blocks, expression lab."""
import unittest

from compiler import compile_source
from compiler.icg import run_expr_lab


def gen(body: str, head: str = "int main()\n{\n", tail: str = "\n}\n"):
    res = compile_source(head + body + tail)
    assert res.icg is not None, [str(e) for e in res.errors]
    return res.icg


def code(body: str, **kw) -> list[str]:
    """Instruction texts of main, without the func / end lines."""
    return [i.text() for i in gen(body, **kw).instrs if i.func == "main" and i.op not in ("func", "endfunc")]


class ExpressionTests(unittest.TestCase):
    def test_precedence_becomes_temporaries(self):
        self.assertEqual(code("int a=1,b=2,c=3,r; r = a + b * c; return r;")[3:5], ["t1 = b * c", "r = a + t1"])

    def test_assignment_goes_straight_into_the_variable(self):
        self.assertIn("x = a + b", code("int a=1,b=2,x; x = a + b;"))

    def test_unary_minus_and_copy(self):
        c = code("int a=1,b; b = -a;")
        self.assertIn("b = - a", c)

    def test_conversion_is_explicit(self):
        c = code("int a=3; double d = a / 2.0; d++;")
        self.assertIn("t1 = (double) a", c)
        self.assertIn("d = t1 / 2.0", c)

    def test_constant_is_converted_without_a_cast(self):
        self.assertIn("d = 3.0", code("double d = 3; d++;"))

    def test_compound_assignment(self):
        self.assertIn("a = a + 5", code("int a = 1; a += 5;"))

    def test_post_increment_value_and_statement(self):
        c = code("int a = 1, b; b = a++; a++;")
        self.assertIn("t1 = a", c)
        self.assertEqual(c.count("a = a + 1"), 2)
        self.assertIn("b = t1", c)

    def test_pre_increment(self):
        self.assertNotIn("t1 = a", code("int a = 1; ++a;"))


class ArrayTests(unittest.TestCase):
    def test_alloc_and_initializer(self):
        c = code("int a[3] = {5, 6};")
        self.assertEqual(c[0], "alloc a : 3 × int  (12 bytes)")
        self.assertEqual(c[1:4], ["a[0] = 5", "a[4] = 6", "a[8] = 0"])

    def test_index_uses_element_width(self):
        c = code("double v[4]; int i = 2; v[i] = 1.5;")
        self.assertIn("t1 = i * 8", c)
        self.assertIn("v[t1] = 1.5", c)

    def test_array_read_and_compound_write(self):
        c = code("int a[4]; int i = 1; a[i] += 2;")
        self.assertIn("t2 = a[t1]", c)
        self.assertIn("a[t1] = t3", c)


class ControlFlowTests(unittest.TestCase):
    def test_if_without_else_uses_fall_through(self):
        c = code("int a = 1, b = 2; if (a < b) a = 3;")
        self.assertIn("if a >= b goto L1", c)
        self.assertEqual(c[-3:-1], ["a = 3", "L1:"])
        self.assertIn("L1:", c)

    def test_if_else_has_a_jump_over_else(self):
        c = code("int a = 1; if (a) a = 2; else a = 3;")
        self.assertIn("ifFalse a goto L1", c)
        self.assertIn("goto L2", c)

    def test_short_circuit_and(self):
        c = code("int a = 1, b = 2; if (a < 1 && b < 2) a = 3;")
        self.assertEqual(sum(1 for x in c if x.startswith("if ")), 2)
        self.assertTrue(all("t1" not in x for x in c))  # no temporaries: jumping code

    def test_logical_or_and_not(self):
        c = code("int a = 1, b = 2; if (a < 1 || !b) a = 3;")
        self.assertTrue(any(x.startswith("if b goto") for x in c))

    def test_boolean_as_value(self):
        c = code("int a = 1, b = 2; bool r = a < 1 && b > 0; return r;")
        self.assertIn("r = 1", c)
        self.assertIn("r = 0", c)

    def test_while_has_back_jump(self):
        c = code("int i = 0; while (i < 3) i++;")
        self.assertEqual(c.count("goto L1"), 1)
        self.assertIn("L1:", c)

    def test_for_loop_and_continue_break(self):
        c = code("for (int i = 0; i < 4; i++) { if (i == 1) continue; if (i == 2) break; }")
        self.assertIn("i = i + 1", c)
        self.assertGreaterEqual(sum(1 for x in c if x.startswith("goto")), 3)

    def test_do_while(self):
        c = code("int i = 0; do { i++; } while (i < 3);")
        self.assertTrue(any(x.startswith("if i < 3 goto") for x in c))

    def test_unused_labels_are_removed(self):
        c = code("int i = 0; do { i++; } while (i < 3);")
        self.assertEqual(sum(1 for x in c if x.endswith(":")), 1)


class FunctionAndIoTests(unittest.TestCase):
    HEAD = "int sq(int x) { return x * x; }\nint main()\n{\n"

    def test_call_params_and_result(self):
        c = code("int a = 2; int r = sq(a); return r;", head=self.HEAD)
        self.assertEqual(c[1:3], ["param a", "r = call sq, 1"])

    def test_void_call_has_no_result(self):
        c = code("p(1);", head="void p(int x) { }\nint main()\n{\n")
        self.assertIn("call p, 1", c)

    def test_cout_and_cin(self):
        c = code("int a; cin >> a; cout << a << endl;")
        self.assertEqual(c[:3], ["read a", "print a", "print endl"])

    def test_main_returns_zero_implicitly(self):
        self.assertEqual(code("int a = 1; a++;")[-1], "return 0")

    def test_shadowed_names_are_renamed(self):
        c = code("int x = 1; { int x = 2; x++; } x++;")
        self.assertIn("x_2 = 2", c)

    def test_globals_section(self):
        icg = gen("return g;", head="int g = 5;\nint main()\n{\n")
        self.assertEqual(icg.instrs[0].text(), "globals:")
        self.assertIn("g = 5", [i.text() for i in icg.instrs])


class RepresentationTests(unittest.TestCase):
    def test_quads(self):
        icg = gen("int a=1,b=2,c; c = a + b;")
        q = [i.quad() for i in icg.instrs if i.is_real]
        self.assertIn(("+", "a", "b", "c"), q)

    def test_triples_refer_by_number(self):
        icg = gen("int a=1,b=2,c=3,r; r = a + b * c;")
        rows = icg.triples[0].triples
        mul = next(t for t in rows if t.op == "*")
        add = next(t for t in rows if t.op == "+")
        self.assertEqual(add.a2, f"({mul.no})")
        assign = next(t for t in rows if t.op == "=" and t.a1 == "r")
        self.assertEqual(assign.a2, f"({add.no})")

    def test_triples_jump_targets_are_numbers(self):
        icg = gen("int i = 0; while (i < 3) i++;")
        jumps = [t for t in icg.triples[0].triples if t.op in ("goto", "if")]
        self.assertTrue(jumps)
        self.assertTrue(all(t.a1.startswith("(") or t.a2.startswith("(") for t in jumps))

    def test_indirect_triples_are_numbered_from_100(self):
        icg = gen("int a = 1; a++;")
        ft = icg.triples[0]
        self.assertEqual(ft.indirect_triples[0].no, 100)
        self.assertEqual(ft.order[0], (0, "(100)"))


class BlockTests(unittest.TestCase):
    def test_leaders_split_the_blocks(self):
        icg = gen("int i = 0; while (i < 3) i++; return i;")
        blocks = [b for b in icg.blocks if b.func == "main"]
        self.assertEqual(len(blocks), 4)
        self.assertEqual(blocks[0].kind, "entry")
        self.assertEqual(blocks[-1].kind, "exit")

    def test_loop_has_a_back_edge(self):
        icg = gen("int i = 0; while (i < 3) i++;")
        blocks = [b for b in icg.blocks if b.func == "main"]
        self.assertTrue(any(s <= b.id for b in blocks for s in b.succ))

    def test_labels_belong_to_one_block(self):
        icg = gen("int i = 0; while (i < 3) i++;")
        seen = [lab for b in icg.blocks for lab in b.labels]
        self.assertEqual(len(seen), len(set(seen)))


class PipelineTests(unittest.TestCase):
    def test_skipped_when_semantic_errors(self):
        res = compile_source("int main() { int a = b; }")
        self.assertIsNone(res.icg)
        self.assertEqual(res.status["icg"], "skipped")

    def test_status_ok(self):
        self.assertEqual(compile_source("int main() { return 0; }").status["icg"], "ok")

    def test_address_tree_has_addr(self):
        icg = gen("int a=1,b=2; int c = a + b; return c;")
        found = []
        stack = [icg.tree]
        while stack:
            n = stack.pop()
            found.append(n.attrs.get("addr"))
            stack.extend(n.children)
        self.assertIn("c", found)


class ExprLabTests(unittest.TestCase):
    def test_dag_shares_common_subexpression(self):
        lab = run_expr_lab("a + a * (b - c) + (b - c) * d")
        self.assertTrue(lab.ok, lab.error)
        self.assertEqual(lab.postfix, "a a b c - * + b c - d * +")
        self.assertEqual(lab.shared, 1)
        self.assertEqual(len(lab.tac), 6)
        self.assertEqual(len(lab.dag_code) - 1, 5)

    def test_no_sharing(self):
        lab = run_expr_lab("a + b * c")
        self.assertEqual(lab.shared, 0)
        self.assertEqual([i.text() for i in lab.tac], ["t1 = b * c", "result = a + t1"])

    def test_array_names_in_index_are_ints(self):
        lab = run_expr_lab("x[i] * 2 + -y", "double")
        self.assertTrue(lab.ok, lab.error)

    def test_errors(self):
        for bad in ("", "a +", "f(1)", "a $ b"):
            self.assertFalse(run_expr_lab(bad).ok, bad)


if __name__ == "__main__":
    unittest.main()


class ReferenceTests(unittest.TestCase):
    SRC = ("void swap(int &a, int &b) { int t = a; a = b; b = t; }\n"
           "int main() { int x = 1, y = 2; swap(x, y); return x; }\n")

    def test_reference_parameters_are_read_and_written_through_the_address(self):
        icg = compile_source(self.SRC).icg
        swap = [i.text() for i in icg.instrs if i.func == "swap"]
        self.assertIn("t = a[0]", swap)
        self.assertIn("a[0] = t1", swap)

    def test_the_caller_passes_addresses(self):
        icg = compile_source(self.SRC).icg
        main = [i.text() for i in icg.instrs if i.func == "main"]
        self.assertEqual(main.count("param &x"), 1)
        self.assertIn("param &y", main)

    def test_types_are_recorded_for_the_code_generator(self):
        icg = compile_source(self.SRC).icg
        self.assertEqual(icg.types["main:x"], "int")
        self.assertEqual(icg.types["ret:swap"], "void")


class LectureLabTests(unittest.TestCase):
    def test_three_tree_forms_for_id_plus_id_times_id(self):
        from compiler.icg import run_expr_lab
        lab = run_expr_lab("a + a * a")
        self.assertTrue(lab.ok)
        self.assertEqual(lab.syntax_nodes, 5)
        self.assertEqual(len(lab.dag), 3)
        self.assertGreater(lab.parse_nodes, lab.syntax_nodes)
        self.assertTrue(lab.parse_tree[0] == "E" and any("id (a)" in ln for ln in lab.parse_tree))

    def test_parse_tree_only_for_the_lecture_grammar(self):
        from compiler.icg import run_expr_lab
        lab = run_expr_lab("a + b < c")
        self.assertTrue(lab.ok)
        self.assertEqual(lab.parse_tree, [])
        self.assertIn("outside", lab.parse_note)

    def test_the_slide_expressions_work(self):
        from compiler.icg import run_expr_lab
        from compiler.icg import LAB_PRESETS
        for _name, expr in LAB_PRESETS[1:]:
            self.assertTrue(run_expr_lab(expr).ok, expr)

    def test_indirect_triples_are_numbered_from_100(self):
        from compiler.icg import run_expr_lab
        lab = run_expr_lab("(x+y)*(y+z)+(x+y+z)")
        self.assertEqual(lab.triples.order[0], (0, "(100)"))