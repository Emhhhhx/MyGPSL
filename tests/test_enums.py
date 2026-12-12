"""Nominal enum values, contracts, permissions and compute isolation."""

from dataclasses import FrozenInstanceError
from io import StringIO
import unittest

from mhx.checker import Checker
from mhx.runtime import EnumValue, Interpreter, TypedArray, clone, display, value_type, view
from mhx.syntax import Error, Parser, Site


TYPES = "enum A { X, Y }\nenum B { X }\n"


def check(source):
    return Checker(Parser(source).program())


def execute(source):
    out = StringIO()
    Interpreter(check(source), StringIO(), out).run()
    return out.getvalue()


class Enums(unittest.TestCase):
    def reject(self, source, code="E_TYPE_MISMATCH"):
        with self.subTest(source=source):
            with self.assertRaises(Error) as raised:
                check(source)
            self.assertTrue(raised.exception.static)
            self.assertEqual(raised.exception.code, code)

    def test_separators_and_member_sites(self):
        for members in ("Red, Green, Blue", "Red, Green, Blue,", "Red; Green; Blue",
                        "Red\nGreen\nBlue", "Red, # comment\nGreen\nBlue,"):
            with self.subTest(members=members):
                self.assertEqual(execute(f"enum Color {{ {members} }}\nprint(Color.Green)"), "Color.Green\n")
        node, = Parser("enum Color {\n Red\n Green\n}").program()
        self.assertEqual([t.site for t in node.members], [Site(2, 2), Site(3, 2)])
        for bad in ("", "X Y", "X,,Y", "X = 1", ",X", "1"):
            self.reject(f"enum E {{ {bad} }}", "E_SYNTAX")
        self.reject("task f() do enum E { X } end", "E_SYNTAX")

    def test_names_and_forward_references(self):
        for item in ("enum A { Z }", "record A {}", "task A() do end",
                     "compute task A() -> int do return 1 end", "let A = 1", "var A = A.X",
                     "task f(A) do return end", "when true do var A = 2 end",
                     "for A in [1] do print(A) end", "enum E { X, X }"):
            self.reject(TYPES + item, "E_REDECLARED")
        for name in ("int", "str", "bool", "any", "print"):
            self.reject(f"enum {name} {{ X }}", "E_REDECLARED")
        for expr in ("A.Z", "A.X.Y", "A", "X"):
            self.reject(TYPES + f"print({expr})", "E_UNDECLARED")
        self.reject(TYPES + "A.Z = A.X", "E_UNDECLARED")
        self.assertEqual(execute("""
            record R { A: A = A.X }
            task select() -> A do return R().A end
            print(select())
            enum A { X }
        """), "A.X\n")

    def test_immutable_scalar(self):
        item = EnumValue("A", "X")
        with self.assertRaises(FrozenInstanceError):
            item.member = "Y"
        self.assertIs(view(item), item)
        self.assertEqual((value_type(item), display(item)), ("A", "A.X"))
        self.assertNotEqual(item, EnumValue("B", "X"))
        original = TypedArray([item], "A")
        copy = clone(original, {})
        self.assertIsNot(copy, original)
        self.assertEqual((value_type(copy), copy.items), ("A[]", [item]))

    def test_typed_boundaries(self):
        for stmt in ("let a: A = B.X", "var a: A = A.X; a = B.X",
                     "var a: A = A.X; a = 1", "var n: int = 1; n = A.X",
                     "record R { a: A }; R(B.X)", "record R { a: A = B.X }",
                     "record R { a: A }; var r: R = R(A.X); r.a = B.X",
                     "task f(a: A) do end; f(B.X)", "task f(x: str) do end; f(A.X)",
                     "let xs: A[] = [B.X]", "let xs: int[] = [A.X]",
                     "var xs: A[] = [A.X]; xs[0] = B.X", "var xs: A[] = []; push(mut xs, 1)",
                     "task f(xs: A[]) do end; f([B.X])",
                     "task f(xs: A[]) do end; var xs: B[] = []; f(xs)"):
            self.reject(TYPES + stmt)
        for typ, lit in (("int", "1"), ("str", '"X"'), ("bool", "true")):
            self.reject(TYPES + f"let v: {typ} = A.X")
            self.reject(TYPES + f"let v: A = {lit}")
        for typ, expr in (("A", "B.X"), ("bool", "A.X"), ("A[]", "[A.X, B.X]")):
            self.reject(TYPES + f"task f() -> {typ} do return {expr} end", "E_RETURN_TYPE")

    def test_operations(self):
        for expr in ("A.X == B.X", "A.X == 1", '"X" != A.X', "true == A.X", "A.X < A.Y",
                     "A.X >= A.X", "A.X + 1", "1 - A.X", "A.X * A.X", "-A.X", "not A.X",
                     "var x: A = A.X; x += 1", "when A.X do end", "true and A.X", "false or A.X"):
            self.reject(TYPES + expr)
        self.assertEqual(execute(TYPES + """
            assert(A.X != A.Y and A.X == A.X, "identity")
            assert(A.X != none and none != A.X, "none")
            assert(true or A.X, "short circuit")
            print(false and A.X)
        """), "false\n")

    def test_permissions(self):
        for stmt in ("A.X = A.Y", "A.X += 1", "task f(mut x) do end; f(mut A.X)",
                     "let xs: A[] = []; push(mut xs, A.X)"):
            self.reject(TYPES + stmt, "E_IMMUTABLE_VAR")
        self.reject(TYPES + "task f(mut a: A) do end", "E_MUT_MISMATCH")
        self.reject(TYPES + "task f(xs: A[]) do xs[0] = A.Y end", "E_READONLY_PARAM")
        self.assertEqual(execute(TYPES + """
            task update(mut xs: A[], a: A) -> A do
                push(mut xs, a)
                return xs[0]
            end
            var xs: A[] = []
            print(update(mut xs, A.Y))
        """), "A.Y\n")

    def test_default_copy_and_membership(self):
        out = execute(TYPES + """
            record R { state: A = A.X, log: A[] = [A.Y] }
            var r: R = R()
            let frozen = r
            var copy: R = clone(frozen)
            copy.state = A.Y
            copy.log[0] = A.X
            assert(contains(copy.log, A.X) and not contains(copy.log, B.X), "contains")
            assert(not contains([B.X, "X", 1, true, none, r], A.X), "cross types")
            assert(contains(buffer(2, A.X), A.X), "buffer")
            assert(contains(slice(frozen.log, 0, 1), A.Y), "slice")
            r.log[0] = A.X
            print(R())
            print(copy)
        """)
        self.assertEqual(out, "R{state: A.X, log: [A.Y]}\nR{state: A.Y, log: [A.X]}\n")

    def test_dynamic_errors(self):
        for stmt, code in (
            ("var v = A.X; v == B.X", "E_INVALID_OP"),
            ("var v = A.X; v == 1", "E_INVALID_OP"),
            ("var v = A.X; v < A.Y", "E_INVALID_OP"),
            ("var v = A.X; v += 1", "E_INVALID_OP"),
            ("var v = A.X; -v", "E_INVALID_OP"),
            ("var v = A.X; when v do end", "E_STRICT_BOOL"),
            ("var v = B.X; let a: A = v", "E_RUNTIME_TYPE"),
            ("var v = B.X; task f(a: A) do end; f(v)", "E_RUNTIME_TYPE"),
            ("task f(v) -> A do return v end; f(B.X)", "E_RUNTIME_TYPE"),
            ("var v = B.X; record R { a: A }; R(v)", "E_RUNTIME_TYPE"),
            ("var v = B.X; var xs: A[] = []; push(mut xs, v)", "E_ARRAY_ELEM_TYPE"),
            ("let xs: A[] = [A.X]; var alias = xs; alias[0] = A.Y", "E_READONLY_VIEW"),
            ("record R { a: A }; let r = R(A.X); var alias = r; alias.a = A.Y", "E_READONLY_VIEW"),
            ("task f(mut x) do end; var x = A.X; f(mut x)", "E_MUT_MISMATCH"),
            ("clone(A.X)", "E_INVALID_ARG"),
        ):
            with self.subTest(stmt=stmt):
                vm = Interpreter(check(TYPES + stmt), StringIO(), StringIO())
                with self.assertRaises(Error) as raised:
                    vm.run()
                self.assertFalse(raised.exception.static)
                self.assertEqual(raised.exception.code, code)

    def test_compute_rejections(self):
        for task in ("f(a: A) -> int do return 1 end", "f(xs: A[]) -> int do return len(xs) end",
                     "f() -> A do return A.X end", "f() -> A[] do return [] end",
                     "f() -> none do var xs: A[] = [] end", "f() -> none do let x = A.X end",
                     "f() -> bool do return A.X == none end", "f() -> none do A.X = A.Y end"):
            self.reject(TYPES + "compute task " + task, "E_COMPUTE_IMPURE")


if __name__ == "__main__":
    unittest.main()
