"""Unit checks for v0.3 contracts that cross parser, evaluator and CLI boundaries."""

from io import StringIO
import sys
import unittest
from unittest.mock import Mock, patch

from mhx import __main__ as cli
from mhx.checker import Checker
from mhx.runtime import (RETRY, UNAVAILABLE, Interpreter, ReadOnlyView, RecordValue,
                         TypedArray, view)
from mhx.syntax import Error, Parser, Site


def check(source):
    return Checker(Parser(source).program())


def machine(source="", **options):
    return Interpreter(check(source), StringIO(), StringIO(), **options)


class Builtins(unittest.TestCase):
    def setUp(self):
        self.interpreter = machine()

    def call(self, name, *values):
        return self.interpreter.builtin(name, values, Site(1, 1))

    def test_decimal_grammar(self):
        for text, value in ((" +00 ", 0), ("\n-12\t", -12), ("9" * 100, 10**100 - 1)):
            for name in ("int", "parse_int"):
                self.assertEqual(self.call(name, text), value)
        for text in ("", "  ", "+", "-", "1.2", "3_0", "１２", "1 +", "++1"):
            with self.subTest(text=text):
                self.assertIsNone(self.call("parse_int", text))
                with self.assertRaises(Error) as error:
                    self.call("int", text)
                self.assertEqual(error.exception.code, "E_INVALID_ARG")

    def test_strict_arguments(self):
        for args in (("parse_int", None), ("trim", 1), ("split", False, ""), ("split", "", 1),
                     ("slice", "", 0, True), ("slice", 1, 0, 1), ("contains", 1, 1),
                     ("contains", "", None)):
            with self.subTest(args=args), self.assertRaises(Error) as error:
                self.call(*args)
            self.assertEqual(error.exception.code, "E_INVALID_ARG")

    def test_beyond_host_digit_limit(self):
        digits = max(5000, sys.get_int_max_str_digits() + 1)
        for name in ("int", "parse_int"):
            self.assertEqual(self.call(name, "-" + "9" * digits), 1 - 10**digits)

    def test_whitespace_and_empty_fields(self):
        self.assertEqual(self.call("trim", "\r\t \n\u2003x\u2003 \r"), "\u2003x\u2003")
        empty = self.call("split", "\n\u2003", "")
        self.assertEqual((empty.items, empty.element), ([], "str"))
        self.assertEqual(self.call("split", "", ",").items, [""])
        self.assertEqual(self.call("split", "..a....", "..").items, ["", "a", "", ""])

    def test_readonly_slice_is_shallow(self):
        item = RecordValue("R", {})
        src = TypedArray([item, view(item)], "R")
        copy = self.call("slice", view(src), -4, 8)
        self.assertEqual(copy.element, "R")
        self.assertIsInstance(copy.items[0], ReadOnlyView)
        self.assertIs(copy.items[0].value, item)
        self.assertIs(copy.items[1], src.items[1])
        self.assertIs(self.call("slice", src, 0, 1).items[0], item)
        self.assertEqual(self.call("slice", src, 2, 1).element, "R")
        self.assertFalse(self.call("contains", view(src), item))
        self.assertFalse(self.call("contains", view(src), view(item)))


class Constructors(unittest.TestCase):
    def test_nested_default_field_checks(self):
        for expr, code in (('Part(value: "x").value', "E_TYPE_MISMATCH"),
                           ("Part(1).missing", "E_UNDECLARED")):
            with self.subTest(expr=expr), self.assertRaises(Error) as error:
                check(f"record Part {{ value: int }}\nrecord R {{ x: int = {expr} }}")
            self.assertEqual(error.exception.code, code)

    def test_unused_and_overridden_defaults(self):
        for expression, code in (("unknown", "E_UNDECLARED"), ("false", "E_TYPE_MISMATCH"),
                                 ("none", "E_TYPE_MISMATCH"), ("s", "E_TYPE_MISMATCH"),
                                 ('trim("")', "E_TYPE_MISMATCH"), ("n", "E_UNDECLARED")):
            for usage in ("", "R(n: 1)"):
                with self.subTest(expression=expression, usage=usage), self.assertRaises(Error) as error:
                    check(f'let s = "bad"\nrecord R {{ n: int = {expression} }}\n{usage}')
                self.assertTrue(error.exception.static)
                self.assertEqual(error.exception.code, code)

    def test_required_after_optional_and_skipped_default(self):
        vm = machine('record R { a: int = int("bad"), b: str }\nprint(R(b: "ok", a: 8))')
        vm.run()
        self.assertEqual(vm.stdout.getvalue(), "R{a: 8, b: ok}\n")

    def test_shared_result_is_copied_before_conformance(self):
        vm = machine("""
            task source() -> any[] do return [] end
            record R { ids: int[] = source() }
            var a = R()
            var b = R()
            push(mut a.ids, 1)
            print(b.ids)
        """)
        shared = TypedArray([])
        with patch.object(vm, "invoke", return_value=shared) as invoke:
            vm.run()
        self.assertEqual(invoke.call_count, 2)
        self.assertEqual((shared.items, shared.element), ([], "any"))
        self.assertEqual(vm.stdout.getvalue(), "[]\n")

    def test_nested_aliases_and_cycles(self):
        vm = machine("""
            task source() -> any[] do return [] end
            record R { data: any[] = source() }
            var a = R()
        """)
        shared = TypedArray([])
        shared.items.extend([shared, view(shared)])
        with patch.object(vm, "invoke", return_value=shared):
            vm.run()
        result = next(iter(vm.globals.values())).fields["data"]
        self.assertIsNot(result, shared)
        self.assertIs(result.items[0], result)
        self.assertIs(result.items[1].value, result)


class Dispatch(unittest.TestCase):
    def test_check_stops_before_runtime(self):
        with (patch.object(sys, "argv", ["mhx", "--check", "--stats", "tests/stats.mhx"]),
              patch.object(sys, "set_int_max_str_digits"),
              patch.object(sys, "stdin") as stdin, patch.object(sys, "stdout"),
              patch.object(sys, "stderr") as stderr, patch.object(cli, "Backend") as backend,
              patch.object(cli, "Interpreter") as interpreter):
            self.assertEqual(cli.main(), 0)
            stdin.readline.assert_not_called()
            interpreter.assert_not_called()
            backend.assert_not_called()
            stderr.write.assert_not_called()

    def test_replay_and_auto_fallback(self):
        backend = Mock()
        backend.run.side_effect = [RETRY, UNAVAILABLE, 9]
        vm = machine("""
            compute task inner() -> int do return 9 end
            compute task outer() -> int do return inner() end
            print(outer())
            print(outer())
        """, backend=backend, stats=True)
        vm.run()
        self.assertEqual(vm.stdout.getvalue(), "9\n9\n")
        self.assertEqual(backend.run.call_count, 3)
        self.assertEqual(vm.stats["inner"].calls, 1)
        self.assertEqual(vm.stats["inner"].cpp_hits, 1)
        self.assertEqual(vm.stats["outer"].calls, 2)
        self.assertEqual(vm.stats["outer"].overflow_fallbacks, 1)
        self.assertEqual(vm.stats["outer"].unavailable_fallbacks, 1)


if __name__ == "__main__":
    unittest.main()
