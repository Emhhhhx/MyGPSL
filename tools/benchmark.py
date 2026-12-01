"""Validate and time equivalent Python and MHX Eratosthenes sieves."""

import argparse
from datetime import datetime
from io import StringIO
import json
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from time import perf_counter_ns


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.sieve import sieve
from mhx.native import Backend
from mhx.runtime import Interpreter
from mhx.syntax import Argument, Call, Literal, Parser, Site


LIMITS = {1000: 168, 3000: 430, 10000: 1229, 30000: 3245, 100000: 9592, 300000: 25997}
SMALL = {0: 0, 2: 1, 5: 3, 10: 4, 30: 10, 100: 25, 300: 62}
CROSSOVER = {100: 25, 150: 35, 200: 46, 250: 53, 300: 62}
COMMANDS = {
    "python": ["benchmarks/sieve.py"],
    "interp": ["-m", "mhx", "--engine=interp", "benchmarks/sieve.mhx"],
    "native": ["-m", "mhx", "--engine=native", "benchmarks/sieve.mhx"],
}


def cli(mode, limit):
    result = subprocess.run(
        [sys.executable, *COMMANDS[mode]], input=f"{limit}\n", cwd=ROOT, timeout=120,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", check=True,
    )
    if result.stderr:
        raise ValueError(f"{mode}: {result.stderr}")
    return int(result.stdout)


def in_process_functions(backend):
    program = Parser((ROOT / "benchmarks" / "sieve.mhx").read_text(encoding="utf-8")).program()
    functions = {"python": sieve}
    site = Site(1, 1)
    for mode in ("interp", "native") if backend else ("interp",):
        machine = Interpreter(program, StringIO(), StringIO(), backend=backend if mode == "native" else None)

        def call(limit, interpreter=machine):
            expr = Call(site, "sieve", (Argument(site, Literal(site, limit), False),))
            return interpreter.call(expr, interpreter.globals)

        functions[mode] = call
    return functions


def measure(functions, limits, rounds):
    results = {}
    names = list(functions)
    for limit, expected in limits.items():
        samples = {name: [] for name in names}
        for name, fn in functions.items():
            if fn(limit) != expected:
                raise ValueError(f"{name} n={limit}: expected {expected} during preflight")
        for index in range(rounds):
            start_at = index % len(names)
            for name in names[start_at:] + names[:start_at]:
                start = perf_counter_ns()
                value = functions[name](limit)
                elapsed = perf_counter_ns() - start
                if value != expected:
                    raise ValueError(f"{name} n={limit}: expected {expected}, got {value}")
                samples[name].append(elapsed)
        totals = {
            name: {"samples_ns": times, "min_ns": min(times), "median_ns": median(times),
                   "max_ns": max(times)}
            for name, times in samples.items()
        }
        for stats in totals.values():
            midpoint = stats["median_ns"]
            stats["vs_python"] = totals["python"]["median_ns"] / midpoint
            stats["vs_interp"] = totals["interp"]["median_ns"] / midpoint
        results[limit] = {"prime_count": expected, "modes": totals}
        formatted = "  ".join(
            f"{name}={stats['median_ns'] / 1e6:.3f} ms"
            for name, stats in totals.items()
        )
        print(f"n={limit:<6} primes={expected:<5} {formatted}", flush=True)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "benchmark.json")
    parser.add_argument("--require-native", action="store_true")
    parser.add_argument("--supplement", action="store_true",
                        help="append focused remeasurements to an existing result file")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    backend = None
    unavailable = None
    try:
        backend = Backend()
    except (OSError, AttributeError) as exc:
        unavailable = str(exc)
        print(f"Native mode unavailable: {exc}", file=sys.stderr)
        if args.require_native:
            return 1
    functions = in_process_functions(backend)
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        commands = {name: (lambda limit, mode=name: cli(mode, limit)) for name in functions}
        if args.supplement:
            output = json.loads(args.output.read_text(encoding="utf-8"))
            print("End-to-end repeat at n=1000", flush=True)
            end_to_end = measure(commands, {1000: LIMITS[1000]}, args.rounds)
            print("In-process crossover repeat", flush=True)
            in_process = measure(functions, CROSSOVER, args.rounds)
            output["supplement"] = {
                "started": started, "rounds": args.rounds, "native_unavailable": unavailable,
                "end_to_end": end_to_end, "in_process": in_process,
            }
        else:
            print("End-to-end (includes process startup)", flush=True)
            end_to_end = measure(commands, LIMITS, args.rounds)
            print("In-process (includes MHX argument preparation and ctypes call)", flush=True)
            in_process = measure(functions, SMALL | LIMITS, args.rounds)
            output = {
                "started": started, "platform": platform.platform(), "python": platform.python_version(),
                "rounds": args.rounds, "native_unavailable": unavailable,
                "end_to_end": end_to_end, "in_process": in_process,
            }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Benchmark failed: {exc}", file=sys.stderr)
        return 1
    print(f"Raw results: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
