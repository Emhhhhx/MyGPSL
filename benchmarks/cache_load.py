"""Measure only planning and first library loads from an already warm cache."""

import json
from pathlib import Path
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path.cwd()))
from mhx.checker import Checker
from mhx.jit_cpp import Generator, Library, build_plan
from mhx.syntax import Parser


def main(script, *names):
    checked = Checker(Parser(Path(script).read_text(encoding="utf-8")).program())
    generator = Generator(checked)
    libraries = []
    measurements = {}
    for name in names:
        start = perf_counter_ns()
        plan = build_plan(generator, checked.tasks[name])
        if not plan.path.is_file():
            raise RuntimeError(f"missing warm artifact for {name}")
        ready = perf_counter_ns()
        libraries.append(Library(plan.path))
        end = perf_counter_ns()
        measurements[name] = dict(plan_ms=(ready-start)/1e6, load_ms=(end-ready)/1e6)
    print(json.dumps(measurements))


if __name__ == "__main__":
    main(*sys.argv[1:])
