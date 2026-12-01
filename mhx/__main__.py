"""Command-line entry point."""

import argparse
from pathlib import Path
import sys

from .runtime import Interpreter
from .native import Backend
from .syntax import Error, Parser


def main():
    parser = argparse.ArgumentParser(prog="python -m mhx")
    parser.add_argument("--engine", choices=("auto", "interp", "native"), default="auto")
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("script", type=Path)
    args = parser.parse_args()
    sys.set_int_max_str_digits(0)
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    backend = None
    if args.engine != "interp":
        try:
            backend = Backend()
        except (OSError, AttributeError) as exc:
            if args.engine == "native":
                print(f"MHX native backend unavailable: {exc}", file=sys.stderr)
                return 2
    machine = None
    try:
        with args.script.open(encoding="utf-8") as script:
            source = script.read()
        program = Parser(source).program()
        machine = Interpreter(program, sys.stdin, sys.stdout, backend=backend, profile=args.profile)
        machine.run()
    except Error as exc:
        print(f"{args.script}:{exc.site.line}:{exc.site.column}: {exc.category}: {exc}", file=sys.stderr)
        return 1
    except (OSError, UnicodeError, RecursionError, MemoryError) as exc:
        print(f"{args.script}:1:1: execution error: {exc}", file=sys.stderr)
        return 1
    finally:
        if machine is not None:
            machine.report_profile(sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
