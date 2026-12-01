"""Exercise MHX programs through the public command line."""

import argparse
from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Case:
    script: str
    stdout: str = ""
    stderr: str = ""
    stdin: str = ""
    code: int = 0
    flags: tuple = ()


def error(name, diagnostic):
    return Case(f"tests/{name}.mhx", stderr=diagnostic, code=1)


CASES = [
    Case("examples/hello.mhx", "Hello, MHX!\n"),
    Case("examples/player.mhx", "小明 HP=60\n", stdin="小明\n"),
    Case("examples/player.mhx", " HP=60\n", stdin="\n"),
    Case("examples/player.mhx", "Lin HP=60\n", stdin="Lin"),
    Case("tests/empty.mhx"),
    Case("tests/basics.mhx", '14\n-3\n2\n-3\n-2\n999999999999999999990\nfalse\n2\n子\n'
         'ok\t!\ntrue\ntrue\nfalse\n2\nx\n"\\\n'),
    Case("tests/control.mhx", "2\n7\n6\n720\n-5\n[4, 9]\n9\n4\nnone\n"),
    Case("tests/records.mhx", "9\ntrue\nok\ntrue\nfalse\n"),
    error("missing_mut", "argument requires mut"),
    error("unexpected_mut", "unexpected mut argument"),
    *[error(name, "read-only object") for name in
      ("readonly_field", "readonly_alias", "readonly_forward", "readonly_return",
       "readonly_pop", "readonly_container")],
    *[error(name, "expected bool, got int") for name in
      ("when_type", "while_type", "not_type", "and_type", "or_type")],
    *[error(name, "expected int, got bool") for name in
      ("annotated_bool", "field_type", "constructor_type", "result_type", "index_bool")],
    error("annotated_update", "expected int, got str"),
    error("arg_type", "expected str, got int"),
    error("missing_result", "expected int, got none"),
    error("index_negative", "index -1 out of bounds for length 1"),
    error("index_end", "index 1 out of bounds for length 1"),
    error("eof_input", ":1:7: runtime error: end of input"),
    error("eof_syntax", "found 'EOF'"),
    error("no_separator", "expected statement separator"),
    error("invalid_target", "invalid assignment target"),
    error("outside_return", "return outside a task"),
    error("scope", "undefined variable 'hidden'"),
    error("divide_zero", "division by zero"),
    error("string_write", "cannot assign to a string index"),
    error("pop_empty", "cannot pop from an empty array"),
    error("unknown_escape", ":1:9: lexical error: unknown string escape"),
    error("duplicate_binding", "duplicate variable 'x'"),
    error("unknown_callable", "unknown callable 'missing'"),
    error("duplicate_field", "duplicate parameter or field 'a'"),
]


def run(case):
    return subprocess.run(
        [sys.executable, "-m", "mhx", *case.flags, case.script], cwd=ROOT,
        input=case.stdin, encoding="utf-8", capture_output=True, timeout=20,
    )


def check(case):
    result = run(case)
    diagnostic_ok = case.stderr in result.stderr if case.stderr else not result.stderr
    if (result.returncode, result.stdout) == (case.code, case.stdout) and diagnostic_ok:
        return True
    print(f"FAIL {case.script} {case.flags}: exit {result.returncode}, "
          f"stdout={result.stdout!r}, stderr={result.stderr!r}", file=sys.stderr)
    return False


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    results = [check(case) for case in CASES]
    print(f"{sum(results)}/{len(results)} black-box cases passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
