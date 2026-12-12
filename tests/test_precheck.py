"""Ordinary-code type boundaries and line-oriented input."""

from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import unittest

from mhx.checker import Checker
from mhx.runtime import Interpreter
from mhx.syntax import Error, Parser, Site


def check(source):
    return Checker(Parser(source).program())


class LineInput(unittest.TestCase):
    def test_endings_and_eof(self):
        for name, eof in (("read_line", None), ("read", "")):
            with self.subTest(name=name):
                stream = StringIO(" \tx\t \r\n\r\n\n末行")
                vm = Interpreter(check(""), stream, StringIO())
                results = [vm.builtin(name, [], Site(1, 1)) for _ in range(6)]
                self.assertEqual(results, [" \tx\t ", "", "", "末行", eof, eof])

    def test_final_carriage_return_is_data(self):
        vm = Interpreter(check(""), StringIO("last\r"), StringIO())
        self.assertEqual(vm.builtin("read_line", [], Site(1, 1)), "last\r")

    def assert_cli(self, script, data, expected):
        result = subprocess.run(
            [sys.executable, "-m", "mhx", script], cwd=Path(__file__).resolve().parents[1],
            capture_output=True, timeout=10, input=data.encode("utf-8"),
        )
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertEqual(result.stdout.decode("utf-8"), expected.replace("\n", os.linesep))

    def test_cli_mixed_line_endings(self):
        self.assert_cli("tests/read_line.mhx", "\n\r\n \t文本\t \r\nlast", "input ok\n")

    def test_cli_bare_carriage_returns(self):
        self.assert_cli("examples/read_lines.mhx", "one\rtwo\r\nlast\r", "one\rtwo\nlast\r\nEOF\n")
        self.assert_cli("tests/eof_input.mhx", "one\rtwo\r\n",
                        "one\n" if sys.platform == "win32" else "one\rtwo\n")

    def test_nullable_results_are_distinct_from_unknown_and_none(self):
        checked = check('let a = read_line(); let b = parse_int("1"); let c = none; let d = read(); var e = a')
        self.assertEqual([checked.symbols[n].type for n in checked.statements],
                         ["str?", "int?", "none", "str", None])


class Precheck(unittest.TestCase):
    def reject(self, source, code="E_TYPE_MISMATCH"):
        with self.subTest(source=source):
            with self.assertRaises(Error) as raised:
                check(source)
            self.assertTrue(raised.exception.static)
            self.assertEqual(raised.exception.code, code)

    def test_input_contracts(self):
        self.reject("read_line(1)", "E_ARG_COUNT")
        self.reject("compute task f() -> none do read_line() end", "E_COMPUTE_IMPURE")

    def test_record_arguments(self):
        prefix = """
            record P { hp: int, flags: bool[] = [] }
            record Team { member: P }
            task label() -> str do return "hp" end
            let bad = false
            var n: int = 1
        """
        for expr in ("P(bad)", "P(hp: label())", "P(hp: 1 < 2)", "P(1, flags: [true, n])",
                     'P(flags: split("", ""), hp: 1)',
                     "Team(P(false))", "Team(member: 1)", "P(none)", "P([1])"):
            self.reject(prefix + expr)

    def test_return_contracts(self):
        for typ, expr in (("int", '"错误"'), ("bool", "1"), ("none", "false"),
                          ("int[]", "[1, false]"), ("bool[]", 'split("", "")'),
                          ("int", "none"), ("int", ""), ("str", "1 + 1")):
            self.reject(f"task f() -> {typ} do return {expr} end", "E_RETURN_TYPE")
        self.reject("task f() do return 1 end", "E_RETURN_TYPE")
        self.reject("task f(x: bool) -> int do when x do return 1 end end", "E_MISSING_RETURN")
        self.reject("compute task f() -> int do return false end", "E_COMPUTE_IMPURE")

    def test_array_writes_and_permissions(self):
        for stmt in ("xs[0] = false", "push(mut xs, true)", "xs[0] = 1 < 2", "xs[0] += false"):
            self.reject(f"task f(mut xs: int[]) do {stmt} end")
        self.reject("record R { xs: int[] }; var r: R = R([1]); r.xs[0] = false")
        self.reject("record R { xs: int[] }; var r: R = R([]); push(mut r.xs, false)")
        self.reject("task f(xs: int[]) do push(mut xs, false) end", "E_READONLY_PARAM")
        self.reject("let xs: int[] = [1]; xs[0] = false", "E_IMMUTABLE_VAR")
        self.reject("var xs: int[] = []; push(xs, false)", "E_MUT_MISMATCH")

    def test_known_fields(self):
        prefix = """
            record P { hp: int }
            record Team { p: P }
            task make() -> P do return P(1) end
            let player = make()
            var team: Team = Team(P(1))
            var group: P[] = []
        """
        for stmt in ("player.bad", "make().bad", "team.p.bad", "team.p.bad = 2", "group[0].bad"):
            self.reject(prefix + stmt, "E_UNDECLARED")

    def test_operations(self):
        for expr in ("true + 1", "false - 1", "true * 2", "1 // true", "false % 2",
                     "true < false", '"abc" + 1', '"abc" - "def"', "1 >= false", "none <= 1",
                     "[] > []", "-true", '-"x"', "var x: bool = true; x += 1",
                     'var x: str = ""; x -= "a"'):
            self.reject(expr)
        self.reject("compute task f() -> int do return true + 1 end", "E_COMPUTE_IMPURE")

    def test_dynamic_failures(self):
        for code, source in (
            ("E_RUNTIME_TYPE", "record P { hp: int }; var x = false; P(x)"),
            ("E_RUNTIME_TYPE", "task f(x) -> int do return x end; f(false)"),
            ("E_RUNTIME_TYPE", "task f() do var v = read_line(); return v end; f()"),
            ("E_RUNTIME_TYPE", 'record R { n: int }; var v = parse_int("bad"); R(v)'),
            ("E_ARRAY_ELEM_TYPE", 'var v = "x"; var xs: int[] = []; push(mut xs, v)'),
            ("E_ARRAY_ELEM_TYPE", "var xs: int[] = [1]; var v = read_line(); xs[0] = v"),
            ("E_INVALID_ARG", "record P { hp: int }; var p = P(1); p.bad = 0"),
            ("E_INVALID_OP", "var flag = true; flag += 1"),
            ("E_INVALID_OP", "var flag = true; -flag"),
            ("E_INVALID_OP", "var flag = false; flag < 1"),
            ("E_READONLY_VIEW", "let xs: int[] = [1]; var alias = xs; alias[0] = 2"),
        ):
            with self.subTest(source=source):
                vm = Interpreter(check(source), StringIO("text\n"), StringIO())
                with self.assertRaises(Error) as raised:
                    vm.run()
                self.assertFalse(raised.exception.static)
                self.assertEqual(raised.exception.code, code)

    def test_valid_boundaries_and_short_circuit(self):
        vm = Interpreter(check("""
            record R { xs: int[] }
            task values(xs: any[]) -> int[] do return xs end
            var x = 1
            x = "hello"
            x = true
            var mixed: any[] = [1]
            push(mut mixed, x)
            mixed[0] = "text"
            let r = R(values([parse_int("2")]))
            assert(r.xs[0] == 2 and r != none, "array contract")
            assert(true or read(), "short circuit")
            assert((false and 99) == false, "short circuit")
            print("abc" + "def")
            print("abc" < "def")
            print(1 + 2)
            print(read_line())
        """), StringIO("unread\n"), StringIO())
        vm.run()
        self.assertEqual(vm.stdout.getvalue(), "abcdef\ntrue\n3\nunread\n")


if __name__ == "__main__":
    unittest.main()
