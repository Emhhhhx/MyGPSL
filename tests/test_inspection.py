"""Read-only compute inspection and JIT cache compatibility."""

import ctypes
import hashlib
from io import BytesIO, TextIOWrapper
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mhx import __main__ as cli
from mhx import jit_cpp as jit
from mhx.checker import Checker
from mhx.syntax import Parser


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tests/inspect_compute.mhx"


def generator(path):
    return jit.Generator(Checker(Parser(path.read_text(encoding="utf-8")).program()))


class Inspection(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "build" / "jit"
        self.enterContext(patch.object(jit, "CACHE", self.cache))
        # Only the path and file metadata are needed. Never invoke this stand-in.
        self.enterContext(patch.dict(os.environ, {"CXX": sys.executable}))
        self.gen = generator(SCRIPT)
        self.task = self.gen.checked.tasks["twice"]

    def inspect(self, *args, script=SCRIPT):
        argv = ["mhx", "--engine=native", "--profile", "--stats", *args, str(script)]
        with (patch.object(sys, "argv", argv), patch.object(sys, "set_int_max_str_digits"),
              patch.object(sys, "stdin") as stdin, patch.object(sys, "stderr") as stderr,
              patch.object(sys, "stdout", TextIOWrapper(BytesIO(), encoding="utf-8")) as stdout,
              patch.object(cli, "Backend") as backend, patch.object(cli, "Interpreter") as interpreter,
              patch.object(jit.subprocess, "Popen") as spawn, patch.object(jit.c, "CDLL") as load,
              patch.object(Path, "mkdir") as mkdir):
            self.assertEqual(cli.main(), 0)
            for operation in (stdin.reconfigure, stdin.read, stdin.readline, stdin.readlines, stderr.write,
                              backend, interpreter, spawn, load, mkdir):
                operation.assert_not_called()
            stdout.flush()
            return stdout.buffer.getvalue()

    def test_emit_exact_units_without_toolchain(self):
        with patch.object(jit.shutil, "which") as lookup:
            output = self.inspect("--emit-cpp")
            lookup.assert_not_called()
        units = []
        for name in ("idle", "inc", "twice", "unused"):
            task = self.gen.checked.tasks[name]
            source = jit.SUPPORT.read_bytes() + b"\n" + self.gen.translate(task).encode("utf-8")
            units.append(f"// ===== BEGIN MHX ENTRY: {name} =====\n".encode() + source
                         + f"// ===== END MHX ENTRY: {name} =====\n".encode())
        self.assertEqual(output, b"\n".join(units))
        self.assertFalse(self.cache.exists())

    def test_recursive_dependencies(self):
        gen = generator(ROOT / "tests/arrays_return.mhx")
        for name in ("even", "odd"):
            task = gen.checked.tasks[name]
            self.assertEqual([dep.name for dep in gen.dependencies(task)], ["even", "odd"])
            source = gen.source(task)
            for peer in ("even", "odd"):
                self.assertEqual(source.count(f"bool task_{peer}(".encode()), 2)  # prototype and body
            self.assertEqual(source.count(b"MHX_EXPORT int mhx_run("), 1)

    def test_explain_nested_declarations(self):
        output = self.inspect("--explain").decode().splitlines()
        self.assertEqual([line for line in output if line.startswith("Compute task:")],
                         ["Compute task: " + name for name in ("idle", "inc", "twice", "unused")])
        self.assertIn("Parameter types: (none)", output)
        self.assertIn("Parameter types: xs: int[], enabled: bool", output)
        self.assertIn("Return type: bool[]", output)
        self.assertEqual(output.count("Local arrays: (none)"), 3)
        self.assertIn("Local arrays: flags: bool[], sample: int[], empty: bool[], work: int[]", output)
        self.assertEqual(output.count("Cache: miss"), 4)
        self.assertFalse(self.cache.exists())

    def test_check_precedes_inspection(self):
        with patch.object(cli, "Generator") as generate:
            for option in ("--emit-cpp", "--explain"):
                self.assertEqual(self.inspect("--check", option), b"")
            generate.assert_not_called()

    def test_explain_missing_metadata(self):
        with patch.dict(os.environ, {"CXX": ""}), patch.object(jit.shutil, "which", return_value=None):
            result = self.inspect("--explain", script=ROOT / "benchmarks/sieve.mhx").decode().splitlines()
            self.assertIn("Eligible for native execution: yes", result)
            self.assertIn("Cache: unknown", result)
        with patch.object(jit, "SUPPORT", self.cache / "missing.hpp"):
            self.assertEqual(jit.cache_status(self.gen, self.task), "unknown")
        self.assertFalse(self.cache.exists())

    def test_disk_presence_without_loading_or_modifying(self):
        plan = jit.build_plan(self.gen, self.task)
        self.assertFalse(self.cache.exists())
        self.cache.mkdir(parents=True)
        plan.path.write_bytes(b"not a library")
        before = plan.path.stat().st_mtime_ns
        output = self.inspect("--explain").decode().splitlines()
        self.assertEqual(output.count("Cache: hit"), 1)
        self.assertEqual(output.count("Cache: miss"), 3)
        self.assertEqual(list(self.cache.iterdir()), [plan.path])
        self.assertEqual(plan.path.stat().st_mtime_ns, before)
        self.assertEqual(plan.path.read_bytes(), b"not a library")

    def test_preexisting_key_format(self):
        # Independently reconstruct the key used before inspection was added.
        compiler = shutil.which(sys.executable) or sys.executable
        stat = Path(compiler).stat()
        flags = ["-std=c++17", "-O3"]
        if os.name == "nt":
            flags += ["-shared", "-static-libgcc", "-static-libstdc++"]
            suffix = ".dll"
        elif sys.platform == "darwin":
            flags += ["-dynamiclib", "-fPIC"]
            suffix = ".dylib"
        else:
            flags += ["-shared", "-fPIC"]
            suffix = ".so"
        identity = (sys.platform, ctypes.sizeof(ctypes.c_void_p), compiler,
                    stat.st_size, stat.st_mtime_ns, flags)
        source = jit.SUPPORT.read_bytes() + b"\n" + self.gen.translate(self.task).encode("utf-8")
        key = hashlib.sha256(repr(identity).encode() + b"\0" + source).hexdigest()
        plan = jit.build_plan(self.gen, self.task)
        self.assertEqual((plan.path, plan.source, plan.flags, plan.compiler),
                         (self.cache / (key + suffix), source, flags, compiler))


if __name__ == "__main__":
    unittest.main()
