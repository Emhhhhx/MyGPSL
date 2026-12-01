"""Build the optional C++17 compute backend and verify that ctypes can load it."""

import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mhx.native import LIBRARY_PATH


def command(compiler, output):
    flags = ["-std=c++17", "-O3", "-DNDEBUG", "-Wall", "-Wextra"]
    if sys.platform == "win32":
        flags += ["-shared", "-static-libgcc", "-static-libstdc++"]
    elif sys.platform == "darwin":
        flags += ["-dynamiclib", "-fPIC"]
    else:
        flags += ["-shared", "-fPIC"]
    return [compiler, *flags, str(ROOT / "native" / "compute.cpp"), "-o", str(output)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default=os.environ.get("CXX"),
                        help="GNU-style C++ compiler executable (g++ or clang++)")
    args = parser.parse_args()
    compiler = args.compiler or next(
        (found for name in ("g++", "clang++", "c++") if (found := shutil.which(name))), None
    )
    if compiler is None:
        print("No C++ compiler found. Set CXX or pass --compiler.", file=sys.stderr)
        return 1
    LIBRARY_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=LIBRARY_PATH.parent) as temp:
            output = Path(temp) / LIBRARY_PATH.name
            build = command(compiler, output)
            print(subprocess.list2cmdline(build) if os.name == "nt" else shlex.join(build), flush=True)
            subprocess.run(build, cwd=ROOT, check=True)
            smoke = (
                "import sys; from mhx.native import Backend; "
                "from mhx.compute import Code, Instruction, Op; from mhx.syntax import Site; "
                "site = Site(1, 1); code = Code((Instruction(Op.CONST, 42, site), "
                "Instruction(Op.RETURN, 0, site)), 0); "
                "assert Backend(sys.argv[1]).run(code, [], site) == 42"
            )
            subprocess.run([sys.executable, "-c", smoke, str(output)], cwd=ROOT, check=True)
            output.replace(LIBRARY_PATH)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Native build failed: {exc}", file=sys.stderr)
        return 1
    print(f"Built and verified {LIBRARY_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
