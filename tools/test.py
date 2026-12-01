"""Run v0.3 black-box cases against python -m mhx."""

import argparse
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
DIAGNOSTIC = re.compile(r"\[(StaticError|RuntimeError)\] (.+):([1-9]\d*):([1-9]\d*) "
                        r"\((E_[A-Z_]+)\) (.+)")
PROFILE = re.compile(r"profile (\w+) calls=(\d+) time_ms=\d+\.\d+ native=(\d+) fallback=(\d+)")


@dataclass(frozen=True)
class Case:
    script: str
    stdout: str = ""
    stdin: str = ""
    error: tuple | None = None
    site: tuple | None = None
    engine: str = "interp"
    profile: dict | None = None
    env: dict = field(default_factory=dict)
    unavailable: bool = False


def run(case):
    command = [sys.executable, "-m", "mhx", f"--engine={case.engine}"]
    if case.profile is not None:
        command.append("--profile")
    return subprocess.run([*command, case.script], cwd=ROOT, input=case.stdin, encoding="utf-8",
                          capture_output=True, timeout=150, env=os.environ | case.env)


def check(case):
    result = run(case)
    lines = []
    metrics = {}
    for line in result.stderr.splitlines():
        if match := PROFILE.fullmatch(line):
            name, *counts = match.groups()
            metrics[name] = tuple(map(int, counts))
        else:
            lines.append(line)
    expected_exit = 2 if case.unavailable else int(case.error is not None)
    if case.unavailable:
        diagnostic_ok = bool(lines) and lines[0].startswith("MHX native backend unavailable:")
    elif case.error:
        match = DIAGNOSTIC.fullmatch(lines[0]) if len(lines) == 1 else None
        diagnostic_ok = bool(match and (match[1], match[5]) == case.error
                             and Path(match[2]).as_posix() == Path(case.script).as_posix()
                             and (case.site is None or (int(match[3]), int(match[4])) == case.site))
    else:
        diagnostic_ok = not lines
    if (result.returncode == expected_exit and result.stdout == case.stdout
            and diagnostic_ok and metrics == (case.profile or {})):
        return True
    print(f"FAIL {case.script} [{case.engine}]: exit={result.returncode}, "
          f"stdout={result.stdout!r}, stderr={result.stderr!r}", file=sys.stderr)
    return False


def fixture(name, **settings):
    return Case(f"tests/{name}.mhx", **settings)


STATIC = {
    "E_SYNTAX": ("no_separator", "invalid_target", "unknown_escape", "eof_syntax",
                 "chain_comparison", "extra_end"),
    "E_UNDECLARED": ("scope", "unknown_callable"),
    "E_REDECLARED": ("duplicate_binding", "duplicate_field"),
    "E_TYPE_MISMATCH": ("annotated_bool", "when_type", "while_type", "none_binding", "array_condition"),
    "E_IMMUTABLE_VAR": ("let_write", "let_mut", "for_immutable"),
    "E_READONLY_PARAM": ("readonly_field", "readonly_forward", "readonly_pop"),
    "E_MUT_MISMATCH": ("missing_mut", "unexpected_mut"),
    "E_ARG_COUNT": ("arg_count",),
    "E_GLOBAL_VAR": ("global_var",),
    "E_CONTROL_FLOW": ("outside_return", "break_outside", "continue_outside"),
    "E_MISSING_RETURN": ("missing_result", "compute_fallthrough", "typed_forever"),
    "E_RETURN_TYPE": ("return_value_none_contract", "return_bare_concrete", "return_explicit_none"),
    "E_COMPUTE_IMPURE": (
        "compute_external", "compute_global_write", "compute_io", "compute_other_task",
        "compute_param_write", "compute_bad_result", "compute_missing_annotation", "compute_mut",
        "compute_local_type", "compute_bool_condition", "compute_alias_write", "compute_untyped_array",
        "compute_missing_result_annotation",
    ),
}
RUNTIME = {
    "E_STRICT_BOOL": ("not_type", "and_type", "or_type", "while_dynamic_type"),
    "E_RUNTIME_TYPE": ("annotated_update", "field_type", "constructor_type", "result_type",
                       "arg_type", "none_dynamic", "compute_array_type", "compute_array_late_change"),
    "E_INDEX_OOB": ("index_negative", "index_end", "pop_empty"),
    "E_INVALID_ARG": ("index_bool", "string_write", "invalid_decimal"),
    "E_INVALID_OP": ("invalid_equality",),
    "E_DIV_ZERO": ("divide_zero",),
    "E_READONLY_VIEW": ("readonly_alias", "readonly_return", "readonly_container",
                        "let_alias", "readonly_alias_mut"),
    "E_ARRAY_ELEM_TYPE": ("array_element_type",),
    "E_ASSERT_FAIL": ("clock_assert",),
}
SITES = {"unknown_escape": (1, 9), "let_write": (3, 1), "outside_return": (1, 1)}
WIDE_OUTPUT = (
    "30\n9223372036854775808\n-9223372036854775809\n9223372036854775820\n"
    "-9223372036854775809\n9223372036854775808\n-9223372036854775808\n9223372036854775808\n"
    "18446744073709551614\n9223372037000250000\n9223372036854775808\n-1\n0\n"
    "-1\n9223372036854775808\n9223372036854775808\n"
    "99999999999999999999999999\n9223372036854775812\n"
)
WIDE_METRICS = {
    "add": (4, 1, 3), "div": (2, 1, 1), "head": (1, 0, 1), "local_retry": (1, 0, 1),
    "mul": (4, 1, 3), "neg": (1, 0, 1), "rem": (2, 1, 1), "sub": (2, 0, 2),
    "wide_literal": (1, 0, 1),
}
ARRAY_METRICS = {
    "echo": (1, 1, 0), "empty_ints": (1, 1, 0), "make_flags": (3, 3, 0),
    "use_flags": (1, 1, 0), "pipeline": (2, 1, 1), "even": (1, 1, 0),
    "no_output": (1, 1, 0),
}
COMPUTE_SUCCESS = [
    ("compute_ok", "26\n[-6, 8, 3]\n-2\n", {"calculate": (2, 2, 0)}),
    ("compute_wide", WIDE_OUTPUT, WIDE_METRICS),
    ("compute_array_alias", "2\n", {"f": (1, 1, 0)}),
    ("compute_alias_reset", "9\n", {"change": (1, 1, 0)}),
    ("arrays_return", "arrays ok\n", ARRAY_METRICS),
    ("native_bool_result", "bool ok\n", {"check": (2, 2, 0)}),
]
COMPUTE_ERRORS = [
    ("compute_index", "E_INDEX_OOB", (1, 46), "f", 0),
    ("compute_write_index", "E_INDEX_OOB", (3, 9), "f", 0),
    ("compute_negative", "E_INVALID_ARG", (2, 16), "f", 0),
    ("compute_zero", "E_DIV_ZERO", (1, 48), "divide", 0),
    ("compute_fallback_error", "E_INDEX_OOB", (4, 16), "f", 1),
    ("compute_nested_error", "E_INDEX_OOB", (2, 14), "outer", 0),
    ("compute_native_order", "E_DIV_ZERO", (2, 15), "check", 0),
    ("array_result_type", "E_ARRAY_ELEM_TYPE", (5, 1), "make", 0),
]


def compute_cases(engine):
    native = engine != "interp"
    for name, stdout, metrics in COMPUTE_SUCCESS:
        yield fixture(name, stdout=stdout, engine=engine, profile=metrics if native else None)
    for name, code, site, task, retries in COMPUTE_ERRORS:
        hits = int(name == "array_result_type")
        yield fixture(name, error=("RuntimeError", code), site=site, engine=engine,
                      profile={task: (1, hits, retries)} if native else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-native", action="store_true")
    args = parser.parse_args()
    missing = {"CXX": str(ROOT / "build" / "missing-mhx-compiler")}
    cases = [
        Case("examples/hello.mhx", "Hello, MHX!\n"),
        Case("examples/player.mhx", "小明 HP=60\n", "小明\n"),
        Case("examples/player.mhx", " HP=60\n", "\n"),
        Case("examples/player.mhx", "Lin HP=60\n", "Lin"),
        fixture("empty"), fixture("no_final_newline", stdout="42\n"),
        fixture("eof_input", stdout="\n"),
        fixture("basics", stdout='14\n-2\n-1\n-2\n1\n999999999999999999990\nfalse\n2\n子\n'
                'ok\t!\ntrue\ntrue\nfalse\n2\nx\n"\\\n'),
        fixture("control", stdout="2\n7\n6\n720\n-5\n[4, 9]\n9\n4\nnone\n"),
        fixture("records", stdout="9\ntrue\nok\ntrue\nfalse\n"),
        fixture("contracts", stdout="contracts ok\n"),
        fixture("compute_array_alias", engine="auto", env=missing, stdout="2\n",
                profile={"f": (1, 0, 0)}),
        fixture("compute_array_alias", engine="native", env=missing, unavailable=True),
        Case("apps/sokoban/main.mhx", stdin=(ROOT / "tests/sokoban-demo.in").read_text(encoding="utf-8"),
             stdout=(ROOT / "tests/sokoban-demo.out").read_text(encoding="utf-8")),
    ]
    for phase, mapping in (("StaticError", STATIC), ("RuntimeError", RUNTIME)):
        for code, names in mapping.items():
            cases.extend(fixture(name, error=(phase, code), site=SITES.get(name)) for name in names)
    cases.extend(compute_cases("interp"))
    probe = run(fixture("compute_array_alias", engine="native"))
    native = probe.returncode == 0 and probe.stdout == "2\n"
    if native:
        cases.extend(compute_cases("auto"))
        cases.extend(compute_cases("native"))
    else:
        print(f"Native validation unavailable: {probe.stderr.strip()}", file=sys.stderr)
    results = [check(case) for case in cases]
    print(f"{sum(results)}/{len(results)} black-box cases passed"
          + ("" if native else " (native cases skipped)"))
    return int(not all(results) or (args.require_native and not native)
               or (not native and probe.returncode != 2))


if __name__ == "__main__":
    raise SystemExit(main())
