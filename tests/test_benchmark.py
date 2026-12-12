"""Benchmark contracts. The compiler-dependent CLI checks live in tools/test.py."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from math import factorial
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
import unittest

from mhx.checker import Checker
from mhx.jit_cpp import Generator
from mhx.syntax import Parser
from tools import benchmark as b


class DriverTests(unittest.TestCase):
    def test_selection(self):
        args = b.parse_args("--quick --only sieve gcd bfs gcd".split())
        self.assertEqual(list(b.cases(args)), [("sieve", 1000), ("gcd", 100), ("bfs", 12)])
        self.assertEqual(args.rounds, 1)
        args = b.parse_args("--only sieve --limits 5000000 100000 --rounds 4".split())
        self.assertEqual(list(b.cases(args)), [("sieve", 5000000), ("sieve", 100000)])
        self.assertEqual(args.rounds, 4)
        for bad in ("--rounds 0", "--only bad", "--only gcd --limits 1000"):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                b.parse_args(bad.split())

    def test_reject_incorrect_result(self):
        with self.assertRaisesRegex(ValueError, "expected '168'"):
            b.verify("sieve", "169", "168")
        with self.assertRaisesRegex(ValueError, "python sieve"):
            b.measure(b.ROOT, "python", "sieve", 1000, "169")
        self.assertEqual(b.merge_reference(63), 12840812)

    def test_median_and_normalization(self):
        samples = [b.batch(["1 0", f"10 {elapsed}"], 200) for elapsed in (210, 520, 200)]
        self.assertEqual(b.summary(samples)["median_ms"], 21)
        self.assertEqual(samples[0]["pilots"], [{"reps": 1, "elapsed_ms": 0}])
        for invalid in ("10 0", "0 200", "3 199", "3 nan"):
            with self.assertRaises(ValueError):
                b.batch([invalid], 200)

    def test_stats_and_fallback(self):
        counts = " calls=1 cpp_hits=0 overflow_fallbacks=1 unavailable_fallbacks=0 cache_hit=1 compiled=0"
        text = f"stats task factorial{counts}\nstats total{counts}\n"
        rows = b.parse_stats(text)
        b.check_stats(rows, {"factorial": 1}, cold=False, replay=True)
        for cold, replay in ((True, True), (False, False)):
            with self.assertRaises(ValueError):
                b.check_stats(rows, {"factorial": 1}, cold, replay)
        for invalid in ("", text * 2, text.replace("calls=1", "calls=2", 1), text + "warning"):
            with self.assertRaises(ValueError):
                b.parse_stats(invalid)

    def test_reject_recompiled_or_double_counted_entries(self):
        cold = dict(zip(b.FIELDS, (1, 1, 0, 0, 0, 1)))
        warm = dict(zip(b.FIELDS, (1, 1, 0, 0, 1, 0)))
        entries = {"batch_gcd": 1}
        b.check_stats({"batch_gcd": cold}, entries, cold=True)
        b.check_stats({"batch_gcd": warm}, entries, cold=False)
        for invalid in ({"batch_gcd": cold}, {"batch_gcd": warm, "gcd": warm},
                        {"batch_gcd": dict(warm, cpp_hits=0, unavailable_fallbacks=1)}):
            with self.assertRaises(ValueError):
                b.check_stats(invalid, entries, cold=False)

    def test_separate_cache_roots(self):
        with TemporaryDirectory() as tmp:
            warm, cold = (b.isolated(Path(tmp) / name) for name in ("warm", "cold"))
            cache = warm / "build/jit"
            cache.mkdir(parents=True)
            (cache / "artifact").write_bytes(b"warm")
            self.assertFalse((cold / "build/jit").exists())
            self.assertEqual((cache / "artifact").read_bytes(), b"warm")

    def test_timing_harness_preserves_sources(self):
        def sources(path):
            checked = Checker(Parser(path.read_text(encoding="utf-8")).program())
            gen = Generator(checked)
            return {name: gen.source(task) for name, task in checked.tasks.items() if task.compute}

        with TemporaryDirectory() as tmp:
            for name in b.SIZES:
                with self.subTest(name=name):
                    self.assertEqual(sources(b.BENCH / f"{name}.mhx"), sources(b.script(Path(tmp), name, 200)))

    def test_small_workloads_and_json_without_compiler(self):
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            path = Path(tmp) / "results.json"
            self.assertEqual(b.main(["--quick", "--interp-only", "--output", str(path)]), 0)
            data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["modes"], ["python", "interp"])
        self.assertNotIn("compiler", data)
        self.assertNotIn("boundary", data)
        results = data["results"]
        self.assertEqual([int(row["result"]) for row in results],
                         [168, 2277412, 12840812, 1476, 136, 122787, factorial(20), factorial(30)])
        for row in results:
            self.assertNotIn("cold", row)
            self.assertEqual(row["verified"], data["modes"])
            for mode in data["modes"]:
                self.assertGreater(row["compute"][mode]["median_ms"], 0)
                self.assertEqual(len(row["warm"][mode]["samples"]), 1)
            if row["name"] in b.FULL:
                self.assertIn("full_check", row)


class PublishedMeasurements(unittest.TestCase):
    def test_native_samples_and_exact_replay(self):
        data = json.loads((b.ROOT / "docs/benchmark-results.json").read_text(encoding="utf-8"))
        self.assertFalse(data["quick"])
        self.assertGreaterEqual(data["rounds"], 3)
        self.assertEqual(data["modes"], ["python", "interp", "native", "cpp"])
        self.assertEqual(len(data["compiler"]["compile"]["samples"]), data["rounds"])
        self.assertEqual(len(data["controls"]["empty_cli"]["samples"]), data["rounds"])
        self.assertEqual({row["name"] for row in data["results"]}, set(b.SIZES))
        for row in data["results"]:
            name, size = row["name"], row["size"]
            self.assertEqual(row["verified"], data["modes"])
            for key in ("warm", "compute"):
                self.assertEqual(set(row[key]), set(data["modes"]))
            replay = name == "bigint" and size > 20
            if name == "bigint":
                self.assertEqual(int(row["result"]), factorial(size))
            for scope in ("cold", "warm", "compute"):
                groups = {"native": row[scope]} if scope == "cold" else row[scope]
                for mode, group in groups.items():
                    samples = group["samples"]
                    self.assertEqual(len(samples), data["rounds"])
                    self.assertEqual(median(s["ms"] for s in samples), group["median_ms"])
                    for sample in samples:
                        calls = 1
                        if scope == "compute":
                            self.assertGreaterEqual(sample["elapsed_ms"], 200)
                            self.assertAlmostEqual(sample["ms"], sample["elapsed_ms"] / sample["reps"])
                            calls += sample["reps"] + sum(p["reps"] for p in sample["pilots"])
                        if mode == "native":
                            entries = {b.ENTRIES.get(name, name): calls}
                            if name == "sum":
                                entries["make_array"] = 1
                            b.check_stats(sample["stats"], entries, scope == "cold", replay)
        rows = data["boundary"]["rows"]
        self.assertEqual({row["name"] for row in rows}, {"sum_array", "make_array", "copy_array"})
        self.assertGreaterEqual(len({row["size"] for row in rows}), 3)
        for row in rows:
            self.assertEqual(len(row["samples"]), data["rounds"])
            self.assertEqual(row["boundary_pct"], median(s["boundary_pct"] for s in row["samples"]))
            for key, value in row["median_us"].items():
                self.assertEqual(value, median(s["us"][key] for s in row["samples"]))
            for sample in row["samples"]:
                raw = sample["elapsed_ns"]
                self.assertAlmostEqual(sum(v for k, v in raw.items() if k != "total"), raw["total"])
                self.assertAlmostEqual(sample["us"]["total"], raw["total"] / sample["reps"] / 1000)
                self.assertAlmostEqual(sample["boundary_pct"], 100 * (1 - raw["core"]/raw["total"]))


if __name__ == "__main__":
    unittest.main()
