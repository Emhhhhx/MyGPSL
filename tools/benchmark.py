"""Check equivalent workloads, then measure cold JIT, warm processes, hot calls and array transfers."""

import argparse
from datetime import datetime
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import indent
import time


ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "benchmarks"
PRIME_COUNTS = {1000: 168, 100000: 9592, 1000000: 78498, 5000000: 348513}
SIZES = {"sieve": [1000, 100000, 1000000], "matrix": [48], "merge": [8191],
         "gcd": [20000], "bfs": [96], "sum": [100000], "bigint": [20, 100]}
QUICK = {"sieve": [1000], "matrix": [7], "merge": [63], "gcd": [100],
         "bfs": [12], "sum": [256], "bigint": [20, 30]}
FULL = {"matrix": ("product", 5), "merge": ("sorted_values", 31), "sum": ("make_array", 17)}
ENTRIES = {"gcd": "batch_gcd", "bigint": "factorial", "sum": "sum_array"}
FIELDS = ("calls", "cpp_hits", "overflow_fallbacks", "unavailable_fallbacks", "cache_hit", "compiled")
FLAGS = ["-std=c++17", "-O3"] + (["-static-libgcc", "-static-libstdc++"] if os.name == "nt" else [])


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="small inputs, one round and 10 ms batches")
    parser.add_argument("--only", nargs="+", choices=SIZES, default=list(SIZES),
                        help="space-separated workloads (default: all seven)")
    parser.add_argument("--rounds", type=int, help="samples per measurement (default 3, quick 1)")
    parser.add_argument("--limits", type=int, nargs="+", choices=PRIME_COUNTS, help="override sieve sizes")
    parser.add_argument("--interp-only", action="store_true", help="only Python and MHX interpreter, no compiler")
    parser.add_argument("--output", type=Path, help="save verified samples and environment to JSON")
    args = parser.parse_args(argv)
    if args.rounds is None:
        args.rounds = 1 if args.quick else 3
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    if args.limits and "sieve" not in args.only:
        parser.error("--limits requires sieve")
    return args


def cases(args):
    for name in dict.fromkeys(args.only):
        sizes = (QUICK if args.quick else SIZES)[name]
        for size in dict.fromkeys(args.limits if name == "sieve" and args.limits else sizes):
            yield name, size


def isolated(root):
    for package in ("mhx", "native"):
        shutil.copytree(ROOT / package, root / package, ignore=shutil.ignore_patterns("__pycache__"))
    return root


def execute(command, cwd, stdin=""):
    start = time.perf_counter_ns()
    run = subprocess.run(command, cwd=cwd, input=stdin, encoding="utf-8", errors="replace",
                         capture_output=True, timeout=900)
    ms = (time.perf_counter_ns() - start) / 1e6
    if run.returncode:
        raise RuntimeError(f"{command} input={stdin!r} exited {run.returncode}: {run.stderr} {run.stdout}")
    return run, ms


def parse_stats(text):
    rows = {}
    for line in text.splitlines():
        match = re.fullmatch(r"stats (?:task (\w+)|(total))" + "".join(
            f" {key}=([0-9]+)" for key in FIELDS), line)
        if not match or (name := match[1] or match[2]) in rows:
            raise ValueError(f"invalid --stats: {text!r}")
        rows[name] = dict(zip(FIELDS, map(int, match.groups()[2:])))
    total = rows.pop("total", None)
    if not rows or total != {k: sum(row[k] for row in rows.values()) for k in FIELDS}:
        raise ValueError(f"inconsistent --stats: {text!r}")
    return rows


def check_stats(rows, entries, cold, replay=False):
    expected = {}
    for entry, count in entries.items():
        retry = count if replay else 0
        expected[entry] = dict(zip(FIELDS, (count, count-retry, retry, 0, int(not cold), int(cold))))
    if rows != expected:
        raise ValueError(f"expected stats {expected}, got {rows}")


def verify(label, actual, expected):
    if actual != expected:
        raise ValueError(f"{label}: expected {expected!r}, got {actual!r}")


def summary(samples):
    return {"samples": samples, "median_ms": median(s["ms"] for s in samples)}


def batch(lines, target):
    batches = []
    for line in lines:
        count, elapsed = line.split()
        reps, ms = int(count), float(elapsed)
        if reps < 1 or ms < 0 or not math.isfinite(ms):
            raise ValueError(f"invalid timing: {line}")
        batches.append({"reps": reps, "elapsed_ms": ms})
    if not batches or batches[-1]["elapsed_ms"] < target:
        raise ValueError(f"incomplete batch: {lines!r}")
    final = batches.pop()
    return dict(final, ms=final["elapsed_ms"] / final["reps"], pilots=batches)


def script(root, name, option):
    """Keep task definitions identical in all modes, including their source positions."""
    path = BENCH / f"{name}.mhx"
    if not option:
        return path
    temp = root / f"{name}-{option}.mhx"
    if temp.exists():
        return temp
    prefix, last = path.read_text(encoding="utf-8").rstrip().rsplit("\n", 1)
    if option == "full":
        prefix = prefix.split("let size =")[0]
        body = f"let size = int(read())\nprint({FULL[name][0]}(size))\n"
    else:
        call = re.fullmatch(r"print\((.+)\)", last)[1]
        body = f"""
var result = {call}
var reps = 1
while true do
    let start = clock_ms()
    for rep in range(reps) do
        result = {call}
    end
    let elapsed = clock_ms() - start
    print(str(reps) + " " + str(elapsed))
    when elapsed >= {option} do break end
    var factor = 16
    when elapsed > 0 do
        let next_factor = {option} // elapsed + 1
        when next_factor < factor do factor = next_factor end
    end
    reps = reps * factor
end
print(result)
"""
        # Top-level declarations change JIT symbol numbers. Place the timer
        # after all compute definitions so validation primes the same keys.
        body = "task timed() do\n" + indent(body, "    ") + "end\ntimed()\n"
    temp.write_text(prefix + "\n" + body, encoding="utf-8")
    return temp


def measure(root, mode, name, size, expected=None, *, target=0, full=False, cold=False):
    option = "full" if full else target
    if mode in ("interp", "native"):
        command = [sys.executable, "-m", "mhx", f"--engine={mode}"]
        if mode == "native":
            command.append("--stats")
        command.append(script(root, name, option))
    else:
        command = ([sys.executable, "-X", "utf8", BENCH / "baseline.py"] if mode == "python"
                   else [root / "baseline.exe"])
        command += [name, str(option)]
    run, wall = execute(command, root, f"{size}\n")
    lines = run.stdout.splitlines()
    label = f"{mode} {name}({size})"
    if not lines or (not target and len(lines) != 1):
        raise ValueError(f"{label}: invalid output {run.stdout!r}")
    result = lines.pop()
    if expected is not None:
        verify(label, result, expected)
    sample = batch(lines, target) if target else {"ms": wall, "reps": 1}
    calls = 1
    if target:
        calls += sample["reps"] + sum(p["reps"] for p in sample["pilots"])
    if mode == "native":
        entries = {FULL[name][0] if full else ENTRIES.get(name, name): calls}
        if name == "sum" and not full:
            entries["make_array"] = 1
        sample["stats"] = parse_stats(run.stderr)
        check_stats(sample["stats"], entries, cold, name == "bigint" and size > 20)
    elif run.stderr:
        raise ValueError(f"{label}: {run.stderr}")
    return result, sample


def processor():
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    if sys.platform.startswith("linux"):
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor() or platform.machine()


def compile_baseline(root, rounds):
    sys.path.insert(0, str(ROOT))
    from mhx.jit_cpp import build_plan, Generator, NativeUnavailable
    from mhx.checker import Checker
    from mhx.syntax import Parser
    checked = Checker(Parser((BENCH / "sieve.mhx").read_text(encoding="utf-8")).program())
    try:
        plan = build_plan(Generator(checked), checked.tasks["sieve"])
    except NativeUnavailable as error:
        raise RuntimeError(str(error)) from error
    version, _ = execute([plan.compiler, "--version"], root)
    samples = []
    for _ in range(rounds):
        _, ms = execute([plan.compiler, *FLAGS, BENCH / "baseline.cpp", "-o", root / "baseline.exe"], root)
        samples.append({"ms": ms})
    return {"version": version.stdout.splitlines()[0], "cpp_flags": FLAGS, "jit_flags": plan.flags,
            "compile": summary(samples)}


def merge_reference(size):
    # Independent histogram oracle, only used for validation.
    counts = [0] * 10007
    seed = 17
    for _ in range(size):
        seed = seed * 48271 % 2147483647
        counts[seed % 10007] += 1
    index = total = 0
    for value, count in enumerate(counts):
        for _ in range(count):
            index += 1
            total += index * value
    return total


def validate(root, args, modes):
    checked = []
    seen = set()
    for name, size in cases(args):
        first = name not in seen
        if first and name in FULL:
            _, small = FULL[name]
            array, _ = measure(root, "python", name, small, full=True)
            for mode in modes[1:]:
                if mode == "native":
                    with TemporaryDirectory() as tmp:
                        measure(isolated(Path(tmp)), mode, name, small, array, full=True, cold=True)
                else:
                    measure(root, mode, name, small, array, full=True)
        expected = None
        if name == "sieve":
            expected = str(PRIME_COUNTS[size])
        elif name == "bigint":
            expected = str(math.factorial(size))
        elif name == "merge":
            expected = str(merge_reference(size))
        result, _ = measure(root, "python", name, size, expected)
        row = {"name": name, "size": size, "result": result, "verified": modes}
        if first and name in FULL:
            row["full_check"] = {"size": small, "array": json.loads(array)}
        for mode in modes[1:]:
            _, sample = measure(root, mode, name, size, result, cold=first)
            if mode == "native":
                row["validation_stats"] = sample["stats"]
        seen.add(name)
        checked.append(row)
        print(f"Verified {name} {size}: {result}", flush=True)
    return checked


def controls(root, args):
    startup = []
    loads = {}
    for _ in range(args.rounds):
        run, ms = execute([sys.executable, "-m", "mhx", "--engine=native", "--stats",
                           ROOT / "tests/empty.mhx"], root)
        verify("empty CLI", run.stdout + run.stderr, "stats total" + "".join(f" {k}=0" for k in FIELDS) + "\n")
        startup.append({"ms": ms})
        for name in dict.fromkeys(args.only):
            entries = ["make_array", "sum_array"] if name == "sum" else [ENTRIES.get(name, name)]
            run, _ = execute([sys.executable, BENCH / "cache_load.py", BENCH / f"{name}.mhx", *entries], root)
            if run.stderr:
                raise ValueError(run.stderr)
            for entry, times in json.loads(run.stdout).items():
                loads.setdefault(entry, []).append(times)
    return {"empty_cli": summary(startup), "warm_artifacts": {
        entry: dict(samples=times, median_ms={key: median(t[key] for t in times) for key in times[0]})
        for entry, times in loads.items()}}


def benchmark(root, args):
    modes = ["python", "interp"] if args.interp_only else ["python", "interp", "native", "cpp"]
    target = 10 if args.quick else 200
    data = {
        "date": datetime.now().astimezone().isoformat(timespec="seconds"),
        "os": platform.platform(), "cpu": processor(), "logical_cpus": os.cpu_count(),
        "python": platform.python_version(), "rounds": args.rounds, "quick": args.quick,
        "modes": modes, "target_ms": target,
        "scope": {"cold": "native fresh process and empty JIT cache, including compilation",
                  "warm": "new process through stdout/stderr collection, JIT cache primed by validation",
                  "compute": "one warmup plus recorded pilots, last batch elapsed_ms/reps, includes dispatch and ABI",
                  "unit": "ms per call or process", "e2e_warmups": 0, "compute_warmups": 1},
    }
    if not args.interp_only:
        data["compiler"] = compile_baseline(root, args.rounds)
    data["results"] = validate(root, args, modes)
    if not args.interp_only:
        data["controls"] = controls(root, args)
    for index, row in enumerate(data["results"]):
        name, size, expected = row["name"], row["size"], row["result"]
        if not args.interp_only:
            samples = []
            for _ in range(args.rounds):
                with TemporaryDirectory() as tmp:
                    _, sample = measure(isolated(Path(tmp)), "native", name, size, expected, cold=True)
                    samples.append(sample)
            row["cold"] = summary(samples)
        for scope, budget in (("warm", 0), ("compute", target)):
            times = {mode: [] for mode in modes}
            for turn in range(args.rounds):
                offset = (index + turn) % len(modes)
                for mode in modes[offset:] + modes[:offset]:
                    _, sample = measure(root, mode, name, size, expected, target=budget)
                    times[mode].append(sample)
            row[scope] = {mode: summary(values) for mode, values in times.items()}
            print(f"{name} {size} {scope} ms: " + ", ".join(
                f"{mode}={v['median_ms']:.6g}" for mode, v in row[scope].items()), flush=True)
    if not args.interp_only and "sum" in args.only:
        probe, _ = execute([sys.executable, BENCH / "boundary.py", str(args.rounds), str(target)], root)
        if probe.stderr:
            raise ValueError(probe.stderr)
        data["boundary"] = json.loads(probe.stdout)
        print("Array transfers verified.", flush=True)
    return data


def main(argv=None):
    args = parse_args(argv)
    try:
        with TemporaryDirectory() as tmp:
            data = benchmark(isolated(Path(tmp)), args)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as error:
        print(f"Benchmark failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
