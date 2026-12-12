"""Run v0.4 black-box cases against python -m mhx."""

import argparse
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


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
    check_only: bool = False
    stats: tuple | None = None
    options: tuple = ()


def run(case, cwd=ROOT):
    command = [sys.executable, "-m", "mhx", f"--engine={case.engine}", *case.options]
    if case.profile is not None:
        command.append("--profile")
    if case.check_only:
        command.append("--check")
    if case.stats is not None:
        command.append("--stats")
    return subprocess.run([*command, case.script], cwd=cwd, input=case.stdin, encoding="utf-8",
                          capture_output=True, timeout=150, env=os.environ | case.env)


def check(case, cwd=ROOT):
    result = run(case, cwd)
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
        diagnostic_ok = lines == [
            f"stats {label} calls={calls} cpp_hits={hits} overflow_fallbacks={overflow} "
            f"unavailable_fallbacks={unavailable} cache_hit={cached} compiled={compiled}"
            for label, calls, hits, overflow, unavailable, cached, compiled in (case.stats or ())
        ]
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
                 "chain_comparison", "extra_end", "named_order", "named_builtin", "named_task",
                 "enum_empty", "enum_separator", "nullable_nested", "nullable_none", "nullable_element"),
    "E_UNDECLARED": ("scope", "unknown_callable", "named_unknown", "default_unknown",
                     "field_missing_read", "field_missing_write", "enum_unknown"),
    "E_REDECLARED": ("duplicate_binding", "duplicate_field", "named_duplicate", "named_overlap",
                     "enum_duplicate", "enum_name_conflict", "enum_shadow"),
    "E_TYPE_MISMATCH": ("annotated_bool", "when_type", "while_type", "none_binding", "array_condition",
                        "default_type", "constructor_type", "constructor_named_type",
                        "constructor_nested_type", "array_element_type", "array_index_type",
                        "array_field_push", "operation_type", "order_type", "negate_type", "compound_type",
                        "enum_mismatch", "enum_argument", "enum_default", "enum_array", "enum_equality",
                        "enum_arithmetic", "enum_order", "nullable_mismatch", "coalesce_nonnull",
                        "coalesce_mismatch"),
    "E_NULLABLE_USE": ("parse_nonnull", "default_dynamic", "read_line_nonnull", "nullable_argument",
                       "nullable_field", "nullable_push", "nullable_index", "nullable_builtin",
                       "nullable_var", "nullable_restore", "nullable_partial", "nullable_shadow"),
    "E_IMMUTABLE_VAR": ("let_write", "let_mut", "for_immutable", "enum_write", "enum_member_mut",
                        "nullable_readonly"),
    "E_READONLY_PARAM": ("readonly_field", "readonly_forward", "readonly_pop", "enum_readonly",
                         "nullable_param_write"),
    "E_MUT_MISMATCH": ("missing_mut", "unexpected_mut", "enum_param_mut", "nullable_mut"),
    "E_ARG_COUNT": ("arg_count", "named_missing", "named_excess", "read_line_args"),
    "E_GLOBAL_VAR": ("global_var", "default_var"),
    "E_CONTROL_FLOW": ("outside_return", "break_outside", "continue_outside"),
    "E_MISSING_RETURN": ("missing_result", "compute_fallthrough", "typed_forever"),
    "E_RETURN_TYPE": ("return_value_none_contract", "return_bare_concrete", "return_explicit_none",
                      "result_type", "result_array_type", "enum_return"),
    "E_COMPUTE_IMPURE": (
        "compute_external", "compute_global_write", "compute_io", "compute_other_task",
        "compute_param_write", "compute_bad_result", "compute_missing_annotation", "compute_mut",
        "compute_local_type", "compute_bool_condition", "compute_alias_write", "compute_untyped_array",
        "compute_missing_result_annotation", "compute_parse_int", "compute_trim", "compute_split",
        "compute_slice", "compute_contains", "compute_record", "compute_read_line",
        "compute_enum", "compute_enum_array", "compute_nullable_param", "compute_nullable_return",
        "compute_nullable_local", "compute_coalesce",
    ),
}
RUNTIME = {
    "E_STRICT_BOOL": ("not_type", "and_type", "or_type", "while_dynamic_type"),
    "E_RUNTIME_TYPE": ("annotated_update", "field_type", "constructor_dynamic", "result_dynamic",
                       "arg_type", "none_dynamic", "compute_array_type", "compute_array_late_change",
                       "parse_nonnull_dynamic", "default_nonnull_dynamic", "read_line_nonnull_dynamic",
                       "enum_dynamic_type", "nullable_dynamic"),
    "E_UNDECLARED": ("default_early",),
    "E_INDEX_OOB": ("index_negative", "index_end", "pop_empty"),
    "E_INVALID_ARG": ("index_bool", "string_write", "invalid_decimal", "parse_type",
                      "slice_bool", "contains_type", "field_missing_dynamic"),
    "E_INVALID_OP": ("invalid_equality", "operation_dynamic", "enum_dynamic_op"),
    "E_DIV_ZERO": ("divide_zero",),
    "E_READONLY_VIEW": ("readonly_alias", "readonly_return", "readonly_container",
                        "let_alias", "readonly_alias_mut", "slice_nested", "slice_existing",
                        "default_readonly", "enum_alias", "coalesce_alias"),
    "E_ARRAY_ELEM_TYPE": ("array_element_dynamic", "array_index_dynamic", "split_empty_type",
                          "slice_empty_type", "default_typed", "enum_dynamic_array", "nullable_typed"),
    "E_ASSERT_FAIL": ("clock_assert",),
}
SITES = {
    "unknown_escape": (1, 9), "let_write": (3, 1), "outside_return": (1, 1),
    "constructor_type": (2, 8), "result_type": (1, 20), "array_element_type": (2, 17),
    "field_missing_read": (4, 15), "operation_type": (3, 12), "read_line_args": (2, 1),
    "enum_separator": (1, 18), "enum_duplicate": (1, 26), "enum_unknown": (3, 12),
    "parse_nonnull": (1, 14), "default_dynamic": (1, 21), "read_line_nonnull": (1, 35),
}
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


STATS_OUTPUT = "input\n2\n3\n9223372036854775808\n9223372036854775809\n9223372036854775808\n"


def explanation(name, cache, params="n: int", result="int", arrays="(none)"):
    return (f"Compute task: {name}\nEligible for native execution: yes\n"
            f"Parameter types: {params}\nReturn type: {result}\nLocal arrays: {arrays}\n"
            f"Integer policy: checked int64\nOverflow policy: exact interpreter replay\nCache: {cache}\n")


def emitted_units(case, expected, cwd=ROOT):
    result = run(case, cwd)
    header = (ROOT / "native/jit_runtime.hpp").read_text(encoding="utf-8")
    units = re.findall(r"// ===== BEGIN MHX ENTRY: (\w+) =====\n(.*?)"
                       r"// ===== END MHX ENTRY: \1 =====\n", result.stdout, re.S)
    rebuilt = "\n".join(f"// ===== BEGIN MHX ENTRY: {name} =====\n{body}"
                        f"// ===== END MHX ENTRY: {name} =====\n" for name, body in units)
    if (result.returncode or result.stderr or rebuilt != result.stdout
            or [name for name, _ in units] != sorted(expected)):
        print(f"FAIL C++ boundaries for {case.script}: exit={result.returncode}, "
              f"entries={[name for name, _ in units]}, stderr={result.stderr!r}", file=sys.stderr)
        return False
    for name, body in units:
        definitions = re.findall(r"^\S+ task_(\w+)\(.*\) \{$", body, re.M)
        if (not body.startswith(header + "\n") or definitions != expected[name]
                or body.count("MHX_EXPORT int mhx_run(") != 1
                or f"deliver(task_{name}(" not in body):
            print(f"FAIL C++ entry {name}: definitions={definitions}", file=sys.stderr)
            return False
    return True


def inspection_checks(missing):
    for mode in ("--emit-cpp", "--explain"):
        options = (mode,)
        yield check(Case("examples/hello.mhx", "No compute tasks found.\n", options=options))
        yield check(fixture("inspect_compute", options=options, engine="native", env=missing,
                            check_only=True, stats=(), profile={}))
        yield check(fixture("compute_read_line", options=options, site=(2, 5),
                            error=("StaticError", "E_COMPUTE_IMPURE")))
        yield check(fixture("eof_syntax", options=options, error=("StaticError", "E_SYNTAX")))
    result = run(fixture("inspect_compute", options=("--emit-cpp", "--explain")))
    if (result.returncode == 2 and not result.stdout and "error:" in result.stderr
            and "--emit-cpp" in result.stderr and "--explain" in result.stderr):
        yield True
    else:
        print(f"FAIL mutually exclusive flags: {result}", file=sys.stderr)
        yield False
    yield emitted_units(Case("benchmarks/sieve.mhx", options=("--emit-cpp",)), {"sieve": ["sieve"]})
    yield emitted_units(fixture("inspect_compute", options=("--emit-cpp",), env=missing,
                                engine="native", stats=(), profile={}),
                        {"idle": ["idle"], "inc": ["inc"], "twice": ["inc", "twice"], "unused": ["unused"]})
    expected = "\n".join([
        explanation("idle", "unknown", "(none)", "none"),
        explanation("inc", "unknown"),
        explanation("twice", "unknown"),
        explanation("unused", "unknown", "xs: int[], enabled: bool", "bool[]",
                    "flags: bool[], sample: int[], empty: bool[], work: int[]"),
    ])
    yield check(fixture("inspect_compute", options=("--explain",), env=missing,
                        engine="native", stats=(), profile={}, stdout=expected))


def cache_checks():
    # Inspect and build the same entries in a private build/jit.
    with TemporaryDirectory() as directory:
        root = Path(directory)
        shutil.copytree(ROOT / "mhx", root / "mhx", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "native", root / "native")
        script = str(ROOT / "tests/stats.mhx")
        cache = root / "build/jit"
        yield emitted_units(Case(script, options=("--emit-cpp",), engine="native"),
                            {"alpha": ["alpha"], "inc": ["inc"], "total": ["inc", "total"]}, root)
        for cached, compiled in ((0, 1), (1, 0)):
            before = {p: p.stat().st_mtime_ns for p in cache.glob("*")}
            expected = "\n".join([explanation("alpha", "miss"), explanation("inc", "miss"),
                                  explanation("total", "hit" if cached else "miss")])
            yield check(Case(script, stdout=expected, options=("--explain",), engine="native",
                             stats=(), profile={}), root)
            after = {p: p.stat().st_mtime_ns for p in cache.glob("*")}
            unchanged = cache.exists() == bool(cached) and before == after
            if not unchanged:
                print("FAIL inspection modified the isolated cache", file=sys.stderr)
            yield unchanged
            case = Case(script, STATS_OUTPUT, "input\n", engine="native",
                        profile={"run": (1, 0, 0), "alpha": (1, 0, 1), "total": (4, 2, 2)},
                        stats=(("task alpha", 1, 0, 1, 0, 0, 0),
                               ("task total", 4, 2, 2, 0, cached, compiled),
                               ("total", 5, 2, 3, 0, cached, compiled)))
            yield check(case, root)


def benchmark_checks(native):
    # Keep these CLI expectations independent of the measurement driver.
    cases = [
        ("sieve", 1000, 168, ["sieve"]),
        ("matrix", 7, 2277412, ["matrix"]),
        ("merge", 63, 12840812, ["merge"]),
        ("gcd", 100, 1476, ["batch_gcd"]),
        ("bfs", 12, 136, ["bfs"]),
        ("sum", 256, 122787, ["make_array", "sum_array"]),
        ("bigint", 20, 2432902008176640000, ["factorial"]),
        ("bigint", 30, 265252859812191058636308480000000, ["factorial"]),
    ]
    with TemporaryDirectory() as directory:
        root = Path(directory)
        shutil.copytree(ROOT / "mhx", root / "mhx", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "native", root / "native")
        warmed = set()
        for name, size, answer, entries in cases:
            script = str(ROOT / "benchmarks" / f"{name}.mhx")
            yield check(Case(script, f"{answer}\n", f"{size}\n"), root)
            if native:
                replay = int(name == "bigint" and size == 30)
                cached = int(name in warmed)
                counts = (1, 1 - replay, replay, 0, cached, 1 - cached)
                stats = tuple(("task " + entry, *counts) for entry in entries)
                stats += (("total", *(x * len(entries) for x in counts)),)
                yield check(Case(script, f"{answer}\n", f"{size}\n", engine="native", stats=stats), root)
                warmed.add(name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-native", action="store_true")
    args = parser.parse_args()
    missing = {"CXX": str(ROOT / "build" / "missing-mhx-compiler")}
    cases = [
        Case("examples/hello.mhx", "Hello, MHX!\n"),
        Case("examples/game_result.mhx", "GameResult.Menu\n[GameResult.Restart, GameResult.Won]\ntrue\n"),
        fixture("enums", stdout="Color.Red\nPaint{color: Color.Red, history: [Color.Red, Color.Blue]}\n"
                "[Color.Green, Color.Blue]\n"),
        Case("examples/read_lines.mhx", "first\nEmpty\nlast\nEOF\n", "first\n\nlast"),
        Case("examples/read_lines.mhx", "EOF\n"),
        fixture("read_line", stdout="input ok\n", stdin="\n\n \t文本\t \nlast"),
        fixture("read_line_nonnull_dynamic", stdout="ok\n", stdin="ok\n"),
        fixture("read_line_nonnull", stdin="ok\n", error=("StaticError", "E_NULLABLE_USE"), site=(1, 35)),
        fixture("nullable", stdout="[1, 2]\nResult.Won\n10\n"),
        fixture("nullable_guards", stdin="3\nbad\n\n-1\n5", stdout="4\n6\n7\n"),
        fixture("coalesce", stdout="left\n0\nleft\nright\n9\n7\n1\n"),
        Case("examples/nullable.mhx", "Ada 60\ntrue\n", "Ada\n60\n"),
        Case("examples/nullable.mhx", "anonymous 0\nfalse\n"),
        Case("examples/nullable.mhx", " 0\nfalse\n", "\ninvalid\n"),
        fixture("read_line", check_only=True),
        fixture("known_types", stdout="[true, ab]\n"),
        fixture("operation_type", check_only=True, error=("StaticError", "E_TYPE_MISMATCH"),
                site=SITES["operation_type"]),
        Case("examples/commands.mhx", "move 3 -4\n", "  move   +3 -4\n"),
        Case("examples/commands.mhx", "invalid coordinates\n", "jump 1 ?\n"),
        Case("examples/commands.mhx", "invalid coordinates\n", "jump ? 1\n"),
        fixture("text_arrays", stdout="text and arrays ok\n"),
        fixture("defaults", stdout="1\n2\n3\n4\nOrder{a: 3, b: 2, c: 4, d: 1}\ndefaults ok\n"),
        fixture("stats", engine="native", env=missing, check_only=True, stats=(), profile={}),
        fixture("default_type", check_only=True, error=("StaticError", "E_TYPE_MISMATCH")),
        fixture("eof_syntax", check_only=True, error=("StaticError", "E_SYNTAX")),
        fixture("missing_file", check_only=True, error=("RuntimeError", "E_INVALID_ARG"), site=(1, 1)),
        fixture("stats", stdout=STATS_OUTPUT, stdin="input\n",
                stats=(("task alpha", 1, 0, 0, 0, 0, 0), ("task inc", 4, 0, 0, 0, 0, 0),
                       ("task total", 4, 0, 0, 0, 0, 0), ("total", 9, 0, 0, 0, 0, 0))),
        fixture("empty", stats=(("total", 0, 0, 0, 0, 0, 0),)),
        fixture("compute_zero", stats=(), error=("RuntimeError", "E_DIV_ZERO")),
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
                profile={"f": (1, 0, 0)},
                stats=(("task f", 1, 0, 0, 1, 0, 0), ("total", 1, 0, 0, 1, 0, 0))),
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
    results.extend(inspection_checks(missing))
    results.extend(benchmark_checks(native))
    if native:
        results.extend(cache_checks())
    print(f"{sum(results)}/{len(results)} black-box cases passed"
          + ("" if native else " (native cases skipped)"))
    return int(not all(results) or (args.require_native and not native)
               or (not native and probe.returncode != 2))


if __name__ == "__main__":
    raise SystemExit(main())
