"""Exercise MHX programs through the public command line."""

import argparse
from dataclasses import dataclass
from pathlib import Path
import re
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
    profile: tuple = ()


def error(name, diagnostic):
    return Case(f"tests/{name}.mhx", stderr=diagnostic, code=1)


CASES = [
    Case("examples/hello.mhx", "Hello, MHX!\n"),
    Case("examples/player.mhx", "小明 HP=60\n", stdin="小明\n"),
    Case("examples/player.mhx", " HP=60\n", stdin="\n"),
    Case("examples/player.mhx", "Lin HP=60\n", stdin="Lin"),
    Case("tests/empty.mhx"),
    Case("tests/no_final_newline.mhx", "42\n"),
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

SOKOBAN = Case(
    "apps/sokoban/main.mhx",
    stdout=(ROOT / "tests/sokoban-demo.out").read_text(encoding="utf-8"),
    stdin=(ROOT / "tests/sokoban-demo.in").read_text(encoding="utf-8"),
)

WIDE_OUTPUT = """30
9223372036854775808
-9223372036854775809
9223372036854775820
-9223372036854775809
9223372036854775808
-9223372036854775808
9223372036854775808
18446744073709551614
9223372037000250000
9223372036854775808
-2
0
9223372036854775806
9223372036854775808
9223372036854775808
99999999999999999999999999
9223372036854775812
"""
WIDE_PROFILE = (
    ("add", 4, 1, 3), ("div", 2, 1, 1), ("head", 1, 0, 1),
    ("local_retry", 1, 0, 1), ("mul", 4, 1, 3), ("neg", 1, 0, 1),
    ("rem", 2, 2, 0), ("sub", 2, 0, 2), ("wide_literal", 1, 0, 1),
)
COMPUTE_ERRORS = [
    ("compute_index", "index 1 out of bounds for length 1", "f"),
    ("compute_write_index", ":3:13: runtime error: index -1 out of bounds", "f"),
    ("compute_negative", ":2:16: runtime error: negative buffer length", "f"),
    ("compute_zero", "division by zero", "divide"),
    ("compute_fallthrough", "expected int, got none", "f"),
    ("compute_fallback_error", "index 9223372036854775808 out of bounds for length 0", "f"),
]
COMPUTE_REJECTIONS = [
    ("compute_array_type", "expected int[] element at index 1, got bool"),
    ("compute_array_late_change", "expected int[] element at index 0, got bool"),
    ("compute_external", "cannot access external or undefined variable 'total'"),
    ("compute_global_write", "cannot access external or undefined variable 'x'"),
    ("compute_io", "call to 'print' is not allowed"),
    ("compute_other_task", "call to 'value' is not allowed"),
    ("compute_param_write", "cannot modify a read-only compute array parameter"),
    ("compute_bad_result", "must declare an int result"),
    ("compute_missing_annotation", "must be read-only and annotated"),
    ("compute_mut", "must be read-only and annotated"),
    ("compute_local_type", "expected int, got bool"),
    ("compute_bool_condition", "expected bool, got int"),
    ("compute_array_alias", "arrays may only be indexed or passed to len"),
]


def compute_cases(engine, native):
    flags = (f"--engine={engine}", "--profile")
    yield Case("tests/compute_ok.mhx", "25\n[-6, 8, 3]\n-3\n", flags=flags,
               profile=(("calculate", 2, 2 if native else 0, 0),))
    profile = WIDE_PROFILE if native else tuple((name, calls, 0, 0) for name, calls, _, _ in WIDE_PROFILE)
    yield Case("tests/compute_wide.mhx", WIDE_OUTPUT, flags=flags, profile=profile)
    for name, diagnostic, func in COMPUTE_ERRORS:
        fallback = int(native and name == "compute_fallback_error")
        yield Case(f"tests/{name}.mhx", stderr=diagnostic, code=1, flags=flags,
                   profile=((func, 1, 0, fallback),))
    for name, diagnostic in COMPUTE_REJECTIONS:
        yield Case(f"tests/{name}.mhx", stderr=diagnostic, code=1, flags=flags[:1])


def run(case):
    return subprocess.run(
        [sys.executable, "-m", "mhx", *case.flags, case.script], cwd=ROOT,
        input=case.stdin, encoding="utf-8", capture_output=True, timeout=20,
    )


def check(case):
    result = run(case)
    profile = []
    diagnostic = []
    for line in result.stderr.splitlines():
        match = re.fullmatch(r"profile (\w+) calls=(\d+) time_ms=\d+\.\d+ native=(\d+) fallback=(\d+)", line)
        if match:
            name, *values = match.groups()
            profile.append((name, *map(int, values)))
        else:
            diagnostic.append(line)
    diagnostic_ok = any(case.stderr in line for line in diagnostic) if case.stderr else not diagnostic
    if ((result.returncode, result.stdout) == (case.code, case.stdout) and diagnostic_ok
            and tuple(profile) == case.profile):
        return True
    print(f"FAIL {case.script} {case.flags}: exit {result.returncode}, "
          f"stdout={result.stdout!r}, stderr={result.stderr!r}", file=sys.stderr)
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-native", action="store_true")
    args = parser.parse_args()
    probe = run(Case("examples/hello.mhx", flags=("--engine=native",)))
    native = probe.returncode == 0
    if not native:
        print(f"Native execution unavailable: {probe.stderr.strip()}", file=sys.stderr)
        if args.require_native or probe.returncode != 2:
            return 1
    cases = [*CASES, SOKOBAN, *compute_cases("interp", False), *compute_cases("auto", native)]
    if native:
        cases.extend(compute_cases("native", True))
    else:
        cases.append(Case("examples/hello.mhx", stderr="native backend unavailable", code=2,
                          flags=("--engine=native",)))
    results = [check(case) for case in cases]
    print(f"{sum(results)}/{len(results)} black-box cases passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
