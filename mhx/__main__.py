"""Public MHX command line."""

import argparse
from pathlib import Path
import sys

from .checker import Checker, result_of, type_of
from .jit_cpp import Backend, Generator, NativeUnavailable, cache_status
from .runtime import Interpreter
from .syntax import Error, Parser, Site


def diagnostic(path, error):
    stage = "StaticError" if error.static else "RuntimeError"
    message = str(error).replace("\r", "\\r").replace("\n", "\\n")
    print(f"[{stage}] {path}:{error.site.line}:{error.site.column} ({error.code}) {message}",
          file=sys.stderr)


def bindings(items):
    return ", ".join(f"{name}: {typ}" for name, typ in items) or "(none)"


def inspect_compute(checked, emit_cpp):
    tasks = sorted((task for task in checked.tasks.values() if task.compute), key=lambda t: t.name)
    if not tasks:
        print("No compute tasks found.")
        return
    generator = Generator(checked)
    for index, task in enumerate(tasks):
        if index:
            print()
        if emit_cpp:
            source = generator.source(task)
            print(f"// ===== BEGIN MHX ENTRY: {task.name} =====")
            sys.stdout.write(source.decode("utf-8"))
            print(f"// ===== END MHX ENTRY: {task.name} =====")
        else:
            params = ((p.name, type_of(p.annotation)) for p in task.params)
            print(f"Compute task: {task.name}")
            print("Eligible for native execution: yes")
            print(f"Parameter types: {bindings(params)}")
            print(f"Return type: {result_of(task)}")
            print(f"Local arrays: {bindings(generator.local_arrays(task))}")
            print("Integer policy: checked int64")
            print("Overflow policy: exact interpreter replay")
            print(f"Cache: {cache_status(generator, task)}")


def main():
    parser = argparse.ArgumentParser(
        prog="python -m mhx",
        epilog='read_line() returns str? and parse_int() returns int?. Use ?? for a fallback. '
               'At EOF read_line() returns none and read() returns "". Both return "" for an empty line.',
    )
    parser.add_argument("--engine", choices=("auto", "interp", "native"), default="auto")
    parser.add_argument("--profile", action="store_true", help="report task timings and native calls")
    parser.add_argument("--check", action="store_true",
                        help="check syntax, permissions, types and enum members only, overriding inspection")
    inspect = parser.add_mutually_exclusive_group()
    inspect.add_argument("--emit-cpp", action="store_true",
                         help="show independent C++ units for all compute tasks without compiling or running")
    inspect.add_argument("--explain", action="store_true",
                         help="show compute types, execution policies and disk cache status without running")
    parser.add_argument("--stats", action="store_true",
                        help="report compute calls, fallbacks and cache activity on success")
    parser.add_argument("script", type=Path)
    args = parser.parse_args()
    sys.set_int_max_str_digits(0)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")

    machine = None
    try:
        source = args.script.read_text(encoding="utf-8")
        checked = Checker(Parser(source).program())
        if args.check:
            return 0
        if args.emit_cpp or args.explain:
            if args.emit_cpp:
                # Preserve the JIT source's original line endings on Windows too.
                sys.stdout.reconfigure(newline="\n")
            inspect_compute(checked, args.emit_cpp)
            return 0
        # Keep Windows universal line boundaries for read(), but preserve the
        # original terminators so read_line() can distinguish a lone CR from CRLF.
        sys.stdin.reconfigure(encoding="utf-8", newline="" if sys.platform == "win32" else "\n")
        backend = None if args.engine == "interp" else Backend(checked, required=args.engine == "native")
        machine = Interpreter(checked, sys.stdin, sys.stdout, backend=backend,
                              profile=args.profile, stats=args.stats)
        machine.run()
    except NativeUnavailable as error:
        print(f"MHX native backend unavailable: {error}", file=sys.stderr)
        return 2
    except Error as error:
        diagnostic(args.script, error)
        return 1
    except (OSError, UnicodeError, RecursionError, MemoryError) as error:
        diagnostic(args.script, Error(Site(1, 1), "E_INVALID_ARG", str(error)))
        return 1
    finally:
        if machine is not None:
            machine.report_profile(sys.stderr)
    if args.stats:
        machine.report_stats(sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
