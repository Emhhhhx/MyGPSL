"""Single-threaded array ABI probe. Build private libraries in the runner's temporary cwd."""

import ctypes as c
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter_ns as now

sys.path.insert(0, str(Path.cwd()))
from mhx import jit_cpp as jit
from mhx.checker import Checker, type_of
from mhx.runtime import TypedArray, conform, unwrap, view
from mhx.syntax import Parser
from baseline import make_array, sum_array


# The generated tasks, buffer ownership and release function remain unchanged.
# One extra export retrieves counters *after* the timed call.
PROBE = r"""
#include <chrono>
#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#endif
namespace {
#if defined(_WIN32)
// Older MinGW steady_clock implementations quantize sub-millisecond spans.
// Use the same counter as Python perf_counter_ns for individual ABI stages.
struct Clock {
    using time_point = long long;
    static time_point now() {
        LARGE_INTEGER value;
        QueryPerformanceCounter(&value);
        return value.QuadPart;
    }
};
double ns(Clock::time_point start, Clock::time_point end) {
    static const double scale = [] {
        LARGE_INTEGER frequency;
        QueryPerformanceFrequency(&frequency);
        return 1e9 / frequency.QuadPart;
    }();
    return (end - start) * scale;
}
#else
using Clock = std::chrono::steady_clock;
double ns(Clock::time_point start, Clock::time_point end) {
    return std::chrono::duration<double, std::nano>(end - start).count();
}
#endif
double phases[4];
template<class T> auto timed_snapshot(const mhx::Array<T>& value) {
    auto start = Clock::now();
    auto copy = mhx::snapshot(value);
    phases[2] = ns(start, Clock::now());
    return copy;
}
}
MHX_EXPORT void mhx_phases(double* out) {
    for (int i = 0; i < 4; ++i) out[i] = phases[i];
}
"""


def instrument(source, name, array):
    arg = "load<Int>(args[0])" if array else "args[0].scalar"
    line = f"deliver(task_{name}({arg}), *out);"
    if source.count(line) != 1:
        raise RuntimeError("JIT entry layout changed, update boundary probe")
    call = f"""
        phases[2] = 0;
        auto t0 = Clock::now();
        auto input = {arg};
        auto t1 = Clock::now();
        auto value = task_{name}(input);
        auto t2 = Clock::now();
        deliver(value, *out);
        auto t3 = Clock::now();
        phases[0] = ns(t0, t1);
        phases[1] = ns(t1, t2) - phases[2];
        phases[3] = ns(t2, t3);
    """
    return source.replace("return snapshot(", "return timed_snapshot(").replace(line, call)


class Probe:
    def __init__(self, generator, task):
        self.typ = type_of(task.params[0].annotation)
        self.array = self.typ == "int[]"
        self.site = task.site
        plan = jit.build_plan(generator, task)
        source = instrument(generator.translate(task), task.name, self.array)
        cpp = Path.cwd() / (task.name + ".cpp")
        image = cpp.with_suffix(plan.path.suffix)
        cpp.write_bytes(jit.SUPPORT.read_bytes() + PROBE.encode() + source.encode())
        subprocess.run([plan.compiler, *plan.flags, cpp, "-o", image], check=True, timeout=120)
        self.lib = jit.Library(image)
        self.read = self.lib.library.mhx_phases
        self.read.argtypes = [c.POINTER(c.c_double)]
        self.read.restype = None

    def once(self, value, expected):
        start = now()
        arg = conform(value, self.typ, self.site, copy_dynamic=True)
        if self.array:
            items = unwrap(arg).items
            if not all(map(jit.fits, items)):
                raise ValueError("unexpected wide array")
        elif not jit.fits(arg):
            raise ValueError("unexpected wide integer")
        checked = now()
        args = (jit.Argument * 1)()
        if self.array:
            data = (c.c_int64 * len(items))(*items)
            args[0] = jit.Argument(c.cast(data, c.c_void_p), len(items), 0)
        else:
            args[0].scalar = arg
        out = jit.Result()
        packed = now()
        try:
            status = self.lib.run(args, c.byref(out))
            returned = now()
            if status:
                raise RuntimeError(f"native probe failed with status {status}")
            if out.kind == 3:
                pointer = c.cast(out.data, c.POINTER(c.c_int64))
                result = TypedArray(pointer[:out.size] if out.size else [], "int")
            elif out.kind == 1:
                result = out.scalar
            else:
                raise ValueError(f"unexpected result kind {out.kind}")
            copied = now()
        finally:
            self.lib.release(c.byref(out))
        end = now()
        phases = (c.c_double * 4)()
        self.read(phases)
        if (result.items if isinstance(result, TypedArray) else result) != expected:
            raise ValueError("boundary probe result mismatch")
        load, core, snapshot, deliver = phases
        return dict(check=checked-start, ctypes=packed-checked, load=load, core=core,
                    snapshot=snapshot, deliver=deliver, copy=copied-returned, release=end-copied,
                    residual=returned-packed-sum(phases), total=end-start)


def sample(probe, arg, expected, target):
    probe.once(arg, expected)
    totals = {}
    count = 0
    while totals.get("total", 0) < target * 1e6:
        for key, value in probe.once(arg, expected).items():
            totals[key] = totals.get(key, 0) + value
        count += 1
    return {"reps": count, "elapsed_ns": totals, "us": {k: v/count/1000 for k, v in totals.items()},
            "boundary_pct": 100 * (1 - totals["core"]/totals["total"])}


def main(rounds, target):
    source = Path(__file__).with_name("sum.mhx").read_text(encoding="utf-8")
    checked = Checker(Parser(source).program())
    generator = jit.Generator(checked)
    probes = {name: Probe(generator, task) for name, task in checked.tasks.items()}
    sizes = [0, 256] if target < 200 else [0, 1000, 10000, 100000]
    rows = []
    for size in sizes:
        values = make_array(size)
        array = view(TypedArray(values, "int"))
        inputs = {"sum_array": (array, sum_array(values)), "make_array": (size, values),
                  "copy_array": (array, values)}
        times = {name: [] for name in inputs}
        names = list(inputs)
        for turn in range(rounds):
            offset = turn % len(names)
            for name in names[offset:] + names[:offset]:
                times[name].append(sample(probes[name], *inputs[name], target))
        for name, samples in times.items():
            medians = {k: median(s["us"][k] for s in samples) for k in samples[0]["us"]}
            rows.append(dict(name=name, size=size, samples=samples, median_us=medians,
                             boundary_pct=median(s["boundary_pct"] for s in samples)))
    print(json.dumps(dict(scope="conform through mhx_release, instrumented ABI, verified every call",
                          native_clock="QueryPerformanceCounter" if sys.platform == "win32" else "steady_clock",
                          warmups_per_sample=1, rows=rows)))


if __name__ == "__main__":
    if not Path("mhx").is_dir() or (Path.cwd() / "benchmarks").exists():
        sys.exit("Use tools/benchmark.py --only sum to run in an isolated directory")
    main(*map(int, sys.argv[1:]))
