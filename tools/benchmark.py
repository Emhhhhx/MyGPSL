"""Validate equal sieve outputs and measure the public CLI workloads."""

import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import statistics
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
PRIME_COUNTS = {1000: 168, 100000: 9592, 1000000: 78498}
PROFILE = re.compile(r"profile sieve calls=1 time_ms=\d+\.\d+ native=(\d+) fallback=0\n?")


def execute(command, limit, expected, native=False):
    start = time.perf_counter_ns()
    run = subprocess.run(command, cwd=ROOT, input=f"{limit}\n", encoding="utf-8",
                         capture_output=True, timeout=180)
    elapsed = time.perf_counter_ns() - start
    profile = PROFILE.fullmatch(run.stderr) if native else None
    if (run.returncode or run.stdout != f"{expected}\n"
            or (native and (profile is None or profile[1] != "1"))
            or (not native and run.stderr)):
        raise RuntimeError(f"{command} with {limit} exited {run.returncode}: "
                           f"stdout={run.stdout!r}, stderr={run.stderr!r}")
    return elapsed / 1_000_000


def compiler_version():
    compiler = os.environ.get("CXX") or next(
        (path for name in ("g++", "clang++", "c++") if (path := shutil.which(name))), None
    )
    if compiler:
        try:
            run = subprocess.run([compiler, "--version"], encoding="utf-8", errors="replace",
                                 capture_output=True, timeout=10)
            if run.returncode == 0 and run.stdout:
                return run.stdout.splitlines()[0]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return "unavailable"


def processor():
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    return platform.processor() or platform.machine()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--limits", type=int, nargs="+", choices=PRIME_COUNTS, default=list(PRIME_COUNTS))
    parser.add_argument("--interp-only", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    python = sys.executable
    commands = {
        "python": [python, "-X", "utf8", "benchmarks/sieve.py"],
        "interp": [python, "-m", "mhx", "--engine=interp", "benchmarks/sieve.mhx"],
    }
    if not args.interp_only:
        commands["native"] = [python, "-m", "mhx", "--engine=native", "--profile", "benchmarks/sieve.mhx"]
    results = []
    try:
        for limit in args.limits:
            for mode, command in commands.items():
                execute(command, limit, PRIME_COUNTS[limit], native=mode == "native")
        print("All sieve counts and requested native hits verified.", flush=True)
        order = list(commands)
        for limit in args.limits:
            samples = {mode: [] for mode in order}
            for turn in range(args.rounds):
                offset = turn % len(order)
                for mode in order[offset:] + order[:offset]:
                    elapsed = execute(commands[mode], limit, PRIME_COUNTS[limit], native=mode == "native")
                    samples[mode].append(round(elapsed, 3))
            medians = {mode: statistics.median(times) for mode, times in samples.items()}
            print(f"{limit}: " + ", ".join(f"{mode}={elapsed:.3f} ms"
                                            for mode, elapsed in medians.items()), flush=True)
            results.append({"limit": limit, "count": PRIME_COUNTS[limit],
                            "samples_ms": samples, "median_ms": medians})
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        print(error, file=sys.stderr)
        return 1

    if args.output:
        data = {
            "os": platform.platform(), "cpu": processor(), "logical_cpus": os.cpu_count(),
            "python": platform.python_version(),
            "compiler": compiler_version() if "native" in commands else None,
            "scope": "Public CLI process wall time with a warm disk cache, including output and stderr collection.",
            "rounds": args.rounds, "results": results,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
