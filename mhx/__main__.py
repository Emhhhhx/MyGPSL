"""Public MHX command line."""

import argparse
from pathlib import Path
import sys

from .checker import Checker
from .jit_cpp import Backend, NativeUnavailable
from .runtime import Interpreter
from .syntax import Error, Parser, Site


def diagnostic(path, error):
    stage = "StaticError" if error.static else "RuntimeError"
    message = str(error).replace("\r", "\\r").replace("\n", "\\n")
    print(f"[{stage}] {path}:{error.site.line}:{error.site.column} ({error.code}) {message}",
          file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(prog="python -m mhx")
    parser.add_argument("--engine", choices=("auto", "interp", "native"), default="auto")
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("script", type=Path)
    args = parser.parse_args()
    sys.set_int_max_str_digits(0)
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")

    machine = None
    try:
        source = args.script.read_text(encoding="utf-8")
        checked = Checker(Parser(source).program())
        backend = None if args.engine == "interp" else Backend(checked, required=args.engine == "native")
        machine = Interpreter(checked, sys.stdin, sys.stdout, backend=backend, profile=args.profile)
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
