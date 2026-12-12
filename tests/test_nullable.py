"""Nullable contracts, lazy coalescing and symbol-local non-null facts."""

from io import StringIO
import unittest

from mhx import syntax as s
from mhx.checker import Checker, is_assignable, is_nullable, non_nullable
from mhx.runtime import Interpreter, ReadOnlyView, TypedArray, conform, view


def check(source):
    return Checker(s.Parser(source).program())


def execute(source, text=""):
    out = StringIO()
    Interpreter(check(source), StringIO(text), out).run()
    return out.getvalue()


class Nullable(unittest.TestCase):
    def reject(self, source, code="E_NULLABLE_USE"):
        with self.subTest(source=source):
            with self.assertRaises(s.Error) as error:
                check(source)
            self.assertTrue(error.exception.static)
            self.assertEqual(error.exception.code, code)

    def test_grammar(self):
        tokens = list(s.lex("x: int[]? = a ?? b"))
        self.assertEqual([t.kind for t in tokens], ["name", ":", "name", "[", "]", "?", "=", "name", "??", "name", "EOF"])
        for typ in ("none?", "int??", "int? ?", "int?[]", "bool[]??", "int?[]?"):
            self.reject(f"var x: {typ} = none", "E_SYNTAX")
        self.reject("var x: Missing? = none", "E_UNDECLARED")
        for typ in ("int?", "P?", "int[]?", "Color?"):
            self.reject(f"record P {{}}; enum Color {{ Red }}; task f(mut x: {typ}) do end", "E_MUT_MISMATCH")

    def test_type_distinctions(self):
        self.assertFalse(is_nullable(None))
        self.assertFalse(is_nullable("none"))
        self.assertTrue(is_nullable("int[]?"))
        self.assertEqual(non_nullable("int[]?"), "int[]")
        self.assertIsNone(non_nullable(None))
        for typ in ("int", "bool", "str", "P", "Color", "int[]", "bool[]", "P[]", "Color[]"):
            with self.subTest(typ=typ):
                for actual in (typ, "none", typ + "?", None):
                    self.assertTrue(is_assignable(actual, typ + "?"))
                self.assertFalse(is_assignable(typ + "?", typ))
                self.assertFalse(is_assignable("Other?", typ + "?"))
                self.assertFalse(is_assignable("none", typ))

    def test_scalar_and_composite_widening(self):
        self.assertEqual(execute("""
            enum Result { Won, Menu }
            record P { value: int }
            record R { p: P? = none, result: Result? = Result.Menu, data: bool[]? = [] }
            task find(n: int?) -> P? do
                when n == none do return none end
                return P(n)
            end
            var r: R = R()
            r.p = find(none)
            assert(r.p == none, "missing")
            r.p = find(4)
            let p = r.p
            when p != none do print(p.value) end
            let same: Result? = r.result
            assert(same == r.result and Result.Menu == same and same != Result.Won, "enum")
            var optional: int? = 0
            optional = none
            optional = 7
            let xs: P[]? = [P(3)]
            let ys: Result[]? = [Result.Won]
            let flags: bool[]? = [false]
            print((xs ?? [])[0].value + (optional ?? 0))
        """), "4\n10\n")

    def test_nullable_arrays_and_zero_boxing(self):
        site = s.Site(1, 1)
        self.assertIsNone(conform(None, "int[]?", site))
        items = TypedArray([1])
        ref = view(items)
        self.assertIs(conform(ref, "int[]?", site), ref)
        self.assertIsInstance(ref, ReadOnlyView)
        self.assertEqual(items.element, "int")
        self.assertIs(conform(False, "bool?", site), False)
        self.assertEqual(execute("""
            record R { xs: int[]? = [] }
            var data = []
            var r: R = R(data)
            var alias = r.xs ?? []
            push(mut alias, 1)
            var first: R = R()
            var second: R = R()
            var a = first.xs ?? []
            push(mut a, 2)
            print(data)
            print(first.xs)
            print(second.xs)
        """), "[1]\n[2]\n[]\n")

    def test_invalid_boundaries(self):
        prefix = "let n: int? = 1; "
        for stmt in ("var x: int = n", "var x: int = 1; x = n",
                     "task f(x: int) do end; f(n)", "task f() -> int do return n end",
                     "record R { x: int }; R(n)", "record R { x: int = n }",
                     "record R { x: int }; var r: R = R(1); r.x = n",
                     "var xs: int[] = [n]", "var xs: int[]? = [n]",
                     "var xs: int[] = [1]; xs[0] = n", "var xs: int[] = []; push(mut xs, n)",
                     "task f(xs: int[]) do end; f([n])", "task f() do return read_line() end"):
            self.reject(prefix + stmt)
        for stmt in ('var x: int? = "x"', "var x: int? = true", "let b: bool? = n",
                     "var xs: int[]? = [false]", "var xs: int[]? = []; let ys: bool[]? = xs",
                     "record R { x: bool? = 1 }", "task f(x: bool?) do end; f(n)"):
            self.reject(prefix + stmt, "E_TYPE_MISMATCH")
        self.reject("task f() -> int? do return end", "E_RETURN_TYPE")
        self.reject("task f() -> int? do return false end", "E_RETURN_TYPE")
        self.reject("task f(x: bool) -> int? do when x do return 1 end end", "E_MISSING_RETURN")

    def test_unwrapped_operations_and_builtins(self):
        prefix = """
            record P { x: int }
            let p: P? = none
            let xs: int[]? = []
            let n: int? = 1
            let b: bool? = false
            let text: str? = read_line()
        """
        for expr in ("n + 1", "1 - n", "n * 3", "n // 2", "n % 2", "-n", "n < 2",
                     "p.x", "xs[0]", "[1][n]", "text[0]", "when b do end", "while b do end",
                     "not b", "b and true", "false or b", "assert(b, text)", "for i in xs do end",
                     "len(xs)", "trim(text)", "int(text)", "parse_int(text)", "split(text, \"\")",
                     "slice(xs, 0, 1)", "slice([], n, 1)", 'contains("hello", text)',
                     "contains(xs, n)", "clone(p)", "buffer(1, n)", "buffer(n, 0)", "rand(0, n)",
                     "for i in range(n) do end", "var v: int? = 1; v += 2", "var v = 1; v -= n",
                     "var items: int[]? = []; push(mut items, 2)"):
            self.reject(prefix + expr)
        self.assertEqual(execute(prefix + 'print(text); print(str(n)); print(contains([none], text))'),
                         "none\n1\ntrue\n")

    def test_equality(self):
        prefix = """
            enum A { X }
            enum B { X }
            record R {}
            let a: A? = A.X
            let n: int? = 2
            let b: bool? = false
            let t: str? = none
            let r: R? = none
            let xs: int[]? = none
        """
        for expr in ("a == B.X", "a == 0", "n == b", 'n == "2"', "r == r", "r != R()",
                     "xs == xs", "[] != xs", "b == 0"):
            self.reject(prefix + expr, "E_TYPE_MISMATCH")
        self.assertEqual(execute(prefix + """
            print(n == 2 and 2 == n and n == n and b == false)
            print(t != "" and none == t and a == A.X)
            print(xs == none and none == r)
        """), "true\ntrue\ntrue\n")

    def test_precedence_and_right_associativity(self):
        expr = s.Parser("a ?? b ?? c + 1 >= 60").program()[0].value
        self.assertEqual((expr.op, expr.left.op, expr.left.right.op, expr.left.right.right.op),
                         (">=", "??", "??", "+"))
        self.assertEqual(execute('let n: int? = 4; print(n ?? 2 + 1); print(n ?? 0 >= 4)'), "4\ntrue\n")

    def test_coalescing_types(self):
        prefix = "let a: int? = none; let b: int? = 2; var d = 3; "
        for expr, expected in (("a ?? 1", "int"), ("a ?? b", "int?"), ("a ?? none", "int?"),
                               ("none ?? 2", "int"), ("none ?? b", "int?"), ("none ?? none", "none"),
                               ("a ?? b ?? 10", "int"), ("d ?? 1", None), ("a ?? d", None)):
            with self.subTest(expr=expr):
                checked = check(prefix + "let result = " + expr)
                self.assertEqual(checked.symbols[checked.statements[-1]].type, expected)
        for expr in ("1 ?? 2", '"" ?? d', "false ?? true", "a ?? true", "a ?? read_line()",
                     'a ?? "0"', 'read_line() ?? parse_int("1")'):
            self.reject(prefix + expr, "E_TYPE_MISMATCH")

    def test_lazy_single_evaluation(self):
        self.assertEqual(execute("""
            task left(x: int?) -> int? do print("left"); return x end
            task fallback() -> int do print("right"); return 7 end
            print(left(0) ?? fallback())
            print(left(none) ?? fallback())
            let flag: bool? = false
            let text: str? = ""
            print(flag ?? (1 // 0 == 1))
            print(text ?? read())
            print(read())
        """, "still here\n"), "left\n0\nleft\nright\n7\nfalse\n\nstill here\n")

    def test_guards_and_symbols(self):
        source = """
            let n: int? = 3
            when none != n do
                when true do let n: str? = "inner"; print(n ?? "") end
                print(n + 1)
            end
            task f(n: int?) -> int do
                when n == none do return 0 end
                return n + 1
            end
            task g(n: int?) -> int do
                when none == n do return 0 else return n + 2 end
            end
            print(f(n))
            print(g(n))
            print(n ?? 0)
        """
        checked = check(source)
        param = checked.tasks["f"].params[0]
        ref = checked.tasks["f"].body[-1].value.left
        self.assertIs(checked.symbols[param], checked.symbols[ref])
        self.assertEqual(checked.symbols[param].type, "int?")
        self.assertEqual(checked.types[ref], "int")
        self.assertEqual(execute(source), "inner\n4\n4\n5\n3\n")

    def test_guard_exits_and_no_leaks(self):
        self.assertEqual(execute("""
            task f(n: int?, early: bool) -> int do
                when n == none do
                    when early do return 0 else return 1 end
                end
                return n + 1
            end
            for i in range(3) do
                let n = parse_int(read())
                when n == none do continue end
                print(n + 1)
            end
            while true do
                let line = read_line()
                when none == line do break end
                print(len(line))
            end
            print(f(4, false))
        """, "0\nbad\n1\nabc\n"), "1\n2\n3\n5\n")
        for source in (
            "var n: int? = 1; when n != none do print(n + 1) end",
            "let n: int? = 1; when n != none do print(n + 1) end; print(n + 1)",
            "let n: int? = 1; when n != none do let n: int? = none; print(n + 1) end",
            "record R { x: int? }; let r = R(1); when r.x != none do print(r.x + 1) end",
            'when read_line() != none do print(len(read_line())) end',
            "let n: int? = 1; when n != none and true do print(n + 1) end",
            "task f(n: int?, b: bool) -> int do when n == none do when b do return 0 end end; return n + 1 end",
            "task f(n: int?, b: bool) -> int do when b do print(1) elif n == none do return 0 end; return n + 1 end",
            "let n: int? = 1; task f() do when n == none do return end; print(n + 1) end; task g() do print(n + 1) end",
            "task f(n: int?) do while true do when n == none do break end; print(n + 1); break end; print(n + 1) end",
        ):
            self.reject(source)

    def test_permissions(self):
        self.reject("let xs: int[]? = [1]; when xs != none do xs[0] = 2 end", "E_IMMUTABLE_VAR")
        self.reject("record R { n: int }; task f(r: R?) do when r == none do return end; r.n = 1 end",
                    "E_READONLY_PARAM")
        for source in (
            "let xs: int[]? = [1]; var ys = xs ?? []; ys[0] = 2",
            "let xs: int[] = []; let missing: int[]? = none; var ys = missing ?? xs; push(mut ys, 2)",
            "record P { x: int }; let p: P? = P(1); var q = p ?? P(2); q.x = 4",
            "task f(xs: int[]?) do when xs == none do return end; var alias = xs; push(mut alias, 2) end; f([])",
        ):
            self.runtime_error(source, "E_READONLY_VIEW")

    def runtime_error(self, source, code):
        with self.subTest(source=source):
            vm = Interpreter(check(source), StringIO(), StringIO())
            with self.assertRaises(s.Error) as raised:
                vm.run()
            self.assertFalse(raised.exception.static)
            self.assertEqual(raised.exception.code, code)

    def test_dynamic_contracts(self):
        for source in (
            "var d = false; let n: int? = d",
            'var d = "no"; task f(x: int?) do end; f(d)',
            'task f(x) -> int? do return x end; f("bad")',
            "record R { n: int? }; var d = false; R(d)",
            "var d = [true]; var xs: int[]? = d",
            "enum A { X }; enum B { X }; var d = B.X; var x: A? = d",
            "var d = parse_int(read()); var n: int = d",
            "var d = read_line(); let s: str = d",
        ):
            self.runtime_error(source, "E_RUNTIME_TYPE")
        self.runtime_error("var d = []; let xs: int[]? = d; push(mut d, true)", "E_ARRAY_ELEM_TYPE")
        self.runtime_error("let xs: int[]? = none; var ys = xs ?? []; push(mut ys, true)", "E_ARRAY_ELEM_TYPE")
        self.runtime_error('let n: int? = none; var d = "bad"; print(n ?? d)', "E_RUNTIME_TYPE")
        self.assertEqual(execute('let n: int? = 0; var d = "bad"; print(n ?? d)'), "0\n")
        self.assertEqual(execute("""
            var d = none
            var x: int? = d
            print(x)
            d = 9
            x = d
            print(x)
            d = "dynamic"
            print(d)
        """), "none\n9\ndynamic\n")

    def test_compute_restrictions(self):
        for task in ("f(x: int?) -> int do return 0 end", "f() -> bool? do return none end",
                     "f() -> none do var v: bool[]? = none end", "f() -> int do return 1 ?? 2 end",
                     "f() -> int do return parse_int(read()) ?? 1 end"):
            self.reject("compute task " + task, "E_COMPUTE_IMPURE")


if __name__ == "__main__":
    unittest.main()
