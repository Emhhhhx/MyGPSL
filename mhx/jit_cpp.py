"""Lower checked compute ASTs to C++ and call cached libraries through ctypes."""

import ctypes as c
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import shutil
from stat import S_ISREG
import subprocess
import sys
from tempfile import TemporaryDirectory

from . import syntax as s
from .checker import is_array, result_of, type_of
from .runtime import RETRY, UNAVAILABLE, TypedArray, unwrap


ROOT = Path(__file__).resolve().parents[1]
SUPPORT = ROOT / "native" / "jit_runtime.hpp"
CACHE = ROOT / "build" / "jit"
I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1
TYPES = {"int": "Int", "bool": "bool", "none": "None",
         "int[]": "Array<Int>", "bool[]": "Array<bool>"}
ARITHMETIC = {"+": "add", "-": "sub", "*": "mul"}
NATIVE_ERRORS = {
    2: ("E_DIV_ZERO", "division by zero"),
    4: ("E_INVALID_ARG", "invalid native argument, allocation size, or recursion depth"),
    5: ("E_READONLY_VIEW", "cannot write through a read-only view"),
    6: ("E_INVALID_ARG", "negative buffer length"),
    7: ("E_INVALID_ARG", "cannot allocate buffer"),
}


def fits(value):
    return I64_MIN <= value <= I64_MAX


def site(node):
    return f"Site{{{node.site.line}, {node.site.column}}}"


def sequence(expressions, body):
    """Give C++ operands and arguments MHX's left-to-right evaluation order."""
    names = [f"a{index}" for index in range(len(expressions))]
    initializers = " ".join(f"const auto {name} = {expr};"
                            for name, expr in zip(names, expressions))
    return f"([&] {{ {initializers} return {body(names)}; }}())"


def walk(body):
    """Visit a task's AST in source order, including nested branch tuples."""
    nodes = [body]
    while nodes:
        node = nodes.pop()
        if isinstance(node, s.Node):
            yield node
            nodes.extend(reversed(vars(node).values()))
        elif isinstance(node, tuple):
            nodes.extend(reversed(node))


class Generator:
    def __init__(self, checker):
        self.checked = checker

    def variable(self, node):
        return f"v{self.checked.symbols[node].key}"

    def signature(self, task):
        params = ", ".join(f"{TYPES[type_of(param.annotation)]} {self.variable(param)}"
                           for param in task.params)
        return f"{TYPES[result_of(task)]} task_{task.name}({params})"

    def dependencies(self, task):
        pending = [task]
        found = {}
        while pending:
            current = pending.pop()
            if current.name in found:
                continue
            found[current.name] = current
            for node in walk(current.body):
                if isinstance(node, s.Call) and node.callee.name in self.checked.tasks:
                    pending.append(self.checked.tasks[node.callee.name])
        return [found[name] for name in sorted(found)]

    def local_arrays(self, task):
        for node in walk(task.body):
            if isinstance(node, s.Declaration):
                typ = self.checked.symbols[node].type
                if is_array(typ):
                    yield node.name, typ

    def source(self, entry):
        return SUPPORT.read_bytes() + b"\n" + self.translate(entry).encode("utf-8")

    def translate(self, entry):
        tasks = self.dependencies(entry)
        lines = ["namespace {", "using namespace mhx;"]
        lines.extend(self.signature(task) + ";" for task in tasks)
        for task in tasks:
            lines += ["", self.signature(task) + " {", f"    Frame frame({site(task)});"]
            for param in task.params:
                if is_array(type_of(param.annotation)):
                    name = self.variable(param)
                    lines.append(f"    {name} = readonly({name});")
            lines.extend(self.block(task.body, "    ", result_of(task)))
            if result_of(task) == "none":
                lines.append("    return None{};")
            else:
                lines.append(f"    throw Failure{{invalid_arg, {site(task)}}};")
            lines.append("}")
        lines += ["}", "", "using namespace mhx;",
                  "MHX_EXPORT int mhx_run(const Argument* args, Result* out) {",
                  "    try {"]
        args = []
        for index, param in enumerate(entry.params):
            typ = type_of(param.annotation)
            expr = f"args[{index}].scalar"
            if is_array(typ):
                expr = f"load<{TYPES[typ[:-2]]}>(args[{index}])"
            elif typ == "bool":
                expr += " != 0"
            args.append(expr)
        lines += [
            f"        deliver(task_{entry.name}({', '.join(args)}), *out);",
            "        return success;",
            "    } catch (const Failure& error) {",
            "        out->line = error.site.line;",
            "        out->column = error.site.column;",
            "        out->scalar = error.index;",
            "        out->size = error.length;",
            "        return error.status;",
            "    } catch (const std::exception&) {",
            f"        const auto where = {site(entry)};",
            "        out->line = where.line;",
            "        out->column = where.column;",
            "        return invalid_arg;",
            "    }",
            "}",
        ]
        return "\n".join(lines) + "\n"

    def block(self, body, indent, result):
        for node in body:
            yield from self.statement(node, indent, result)

    def statement(self, node, indent, result):
        inside = indent + "    "
        match node:
            case s.Declaration():
                value = self.expression(node.value)
                typ = self.checked.symbols[node].type
                if not node.mutable and is_array(typ):
                    value = f"readonly({value})"
                yield indent + f"{TYPES[typ]} {self.variable(node)} = {value};"
            case s.Assign():
                yield from self.assignment(node, indent)
            case s.Expression():
                yield indent + f"(void)({self.expression(node.value)});"
            case s.Return():
                value = self.expression(node.value) if node.value is not None else "None{}"
                if is_array(result):
                    value = f"snapshot({value})"
                yield indent + f"return {value};"
            case s.When():
                for index, (test, body) in enumerate(node.branches):
                    prefix = "if" if index == 0 else "else if"
                    yield indent + f"{prefix} ({self.expression(test)}) {{"
                    yield from self.block(body, inside, result)
                    yield indent + "}"
                if node.otherwise is not None:
                    yield indent + "else {"
                    yield from self.block(node.otherwise, inside, result)
                    yield indent + "}"
            case s.While():
                yield indent + f"while ({self.expression(node.test)}) {{"
                yield from self.block(node.body, inside, result)
                yield indent + "}"
            case s.For():
                name = self.variable(node)
                sequence_name = f"seq_{name}"
                yield indent + f"const auto {sequence_name} = {self.expression(node.sequence)};"
                if self.checked.types[node.sequence] == "<range>":
                    yield indent + (f"for (Int i = {sequence_name}.first; "
                                    f"i < {sequence_name}.last; ++i) {{")
                    yield inside + f"const Int {name} = i;"
                else:
                    typ = TYPES[self.checked.symbols[node].type]
                    yield indent + f"for (auto item : *{sequence_name}.items) {{"
                    yield inside + f"const {typ} {name} = item;"
                yield from self.block(node.body, inside, result)
                yield indent + "}"
            case s.Break():
                yield indent + "break;"
            case s.Continue():
                yield indent + "continue;"

    def assignment(self, node, indent):
        target = node.target
        value = self.expression(node.value)
        if isinstance(target, s.Name):
            name = self.variable(target)
            if node.op != "=":
                operation = ARITHMETIC[node.op[0]]
                value = sequence([name, value], lambda a: f"{operation}({a[0]}, {a[1]})")
            yield indent + f"{name} = {value};"
            return
        yield indent + "{"
        inside = indent + "    "
        yield inside + f"const auto base = {self.expression(target.base)};"
        yield inside + f"const auto index = {self.expression(target.index)};"
        yield inside + f"const auto i = address(base, index, {site(target)});"
        if node.op != "=":
            operation = ARITHMETIC[node.op[0]]
            value = sequence(["(*base.items)[i]", value], lambda a: f"{operation}({a[0]}, {a[1]})")
        yield inside + f"(*base.items)[i] = {value};"
        yield indent + "}"

    def expression(self, node):
        match node:
            case s.Literal():
                if node.value is None:
                    return "None{}"
                if type(node.value) is bool:
                    return "true" if node.value else "false"
                return f"Int{{{node.value}LL}}" if fits(node.value) else "wide()"
            case s.Name():
                return self.variable(node)
            case s.Array():
                typ = TYPES[self.checked.compute_arrays[node]]
                return f"literal<{typ}>({{{', '.join(map(self.expression, node.items))}}})"
            case s.Unary():
                value = self.expression(node.value)
                return f"!({value})" if node.op == "not" else f"sub(0, {value})"
            case s.Binary():
                return self.binary(node)
            case s.Index():
                return sequence([self.expression(node.base), self.expression(node.index)],
                                lambda a: f"at({a[0]}, {a[1]}, {site(node)})")
            case s.Call():
                return self.call(node)

    def binary(self, node):
        left, right = self.expression(node.left), self.expression(node.right)
        op = node.op
        if op in ("and", "or"):
            operator = "&&" if op == "and" else "||"
            return f"(({left}) {operator} ({right}))"
        if op in ARITHMETIC:
            return sequence([left, right], lambda a: f"{ARITHMETIC[op]}({a[0]}, {a[1]})")
        if op in ("//", "%"):
            function = "divide" if op == "//" else "remainder"
            return sequence([left, right], lambda a: f"{function}({a[0]}, {a[1]}, {site(node)})")
        types = self.checked.types[node.left], self.checked.types[node.right]
        if "none" in types:
            equal = types == ("none", "none")
            answer = "true" if equal == (op == "==") else "false"
            return sequence([left, right], lambda a: answer)
        return sequence([left, right], lambda a: f"{a[0]} {op} {a[1]}")

    def call(self, node):
        name = node.callee.name
        args = [self.expression(arg.value) for arg in node.args]
        if name == "range":
            return sequence(args, lambda a: "Range{" + ", ".join(["0", *a] if len(a) == 1 else a) + "}")
        if name == "len":
            return f"length({args[0]})"
        if name == "buffer":
            return sequence(args, lambda a: f"buffer({a[0]}, {a[1]}, {site(node)})")
        return sequence(args, lambda a: f"task_{name}({', '.join(a)})")


class Argument(c.Structure):
    _fields_ = [("data", c.c_void_p), ("size", c.c_size_t), ("scalar", c.c_int64)]


class Result(c.Structure):
    _fields_ = [
        ("data", c.c_void_p), ("size", c.c_size_t), ("scalar", c.c_int64),
        ("kind", c.c_int), ("line", c.c_int), ("column", c.c_int),
    ]


class NativeUnavailable(Exception):
    pass


class Library:
    def __init__(self, path):
        self.library = c.CDLL(str(path))
        self.run = self.library.mhx_run
        self.run.argtypes = [c.POINTER(Argument), c.POINTER(Result)]
        self.run.restype = c.c_int
        self.release = self.library.mhx_release
        self.release.argtypes = [c.POINTER(Result)]
        self.release.restype = None

    def execute(self, args):
        result = Result()
        try:
            status = self.run(args, c.byref(result))
            if status == 1:
                return RETRY
            if status:
                if status == 3:
                    code = "E_INDEX_OOB"
                    message = f"index {result.scalar} out of bounds for length {result.size}"
                else:
                    code, message = NATIVE_ERRORS[status]
                raise s.Error(s.Site(result.line, result.column), code, message)
            if result.kind == 0:
                return None
            if result.kind == 1:
                return result.scalar
            if result.kind == 2:
                return bool(result.scalar)
            element, item_type = ("int", c.c_int64) if result.kind == 3 else ("bool", c.c_bool)
            data = c.cast(result.data, c.POINTER(item_type))
            return TypedArray(data[:result.size] if result.size else [], element)
        finally:
            self.release(c.byref(result))


@dataclass
class BuildPlan:
    compiler: str
    flags: list[str]
    source: bytes
    path: Path


def build_plan(generator, task):
    """Compute the exact build inputs and artifact path without touching the cache."""
    compiler = os.environ.get("CXX") or next(
        (path for name in ("g++", "clang++", "c++") if (path := shutil.which(name))), None
    )
    if compiler is None:
        raise NativeUnavailable("GNU-style C++17 compiler not found. Set CXX to its executable.")
    compiler = shutil.which(compiler) or compiler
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

    source = generator.source(task)
    stat = Path(compiler).stat()
    if not S_ISREG(stat.st_mode):
        raise NativeUnavailable(f"not a compiler file: {compiler}")
    identity = (sys.platform, c.sizeof(c.c_void_p), compiler, stat.st_size, stat.st_mtime_ns, flags)
    key = hashlib.sha256(repr(identity).encode() + b"\0" + source).hexdigest()
    return BuildPlan(compiler, flags, source, CACHE / (key + suffix))


def cache_status(generator, task):
    try:
        path = build_plan(generator, task).path
        return "hit" if path.is_file() else "miss"
    except (NativeUnavailable, OSError):
        return "unknown"


class Backend:
    def __init__(self, checker, *, required=False):
        self.generator = Generator(checker)
        self.required = required
        self.libraries = {}
        self.failures = {}

    def build(self, task, stats=None):
        plan = build_plan(self.generator, task)
        path = plan.path
        CACHE.mkdir(parents=True, exist_ok=True)
        cached = path.is_file()
        if not cached:
            with TemporaryDirectory(dir=CACHE) as directory:
                cpp = Path(directory) / "entry.cpp"
                image = Path(directory) / path.name
                cpp.write_bytes(plan.source)
                compilation = subprocess.run([plan.compiler, *plan.flags, str(cpp), "-o", str(image)],
                                             capture_output=True, timeout=120)
                if compilation.returncode:
                    message = compilation.stderr.decode("utf-8", errors="replace").strip()
                    raise NativeUnavailable(message or f"compiler exited with {compilation.returncode}")
                if stats is not None:
                    stats.compiled += 1
                try:
                    os.link(image, path)
                except FileExistsError:
                    pass
                except OSError:
                    try:
                        image.replace(path)
                    except PermissionError:
                        if not path.is_file():
                            raise
        library = Library(path)
        if cached and stats is not None:
            stats.cache_hit += 1
        return library

    def run(self, task, values, stats=None):
        args = (Argument * len(values))()
        storage = []
        for index, (value, param) in enumerate(zip(values, task.params)):
            typ = type_of(param.annotation)
            if is_array(typ):
                items = unwrap(value).items
                if typ == "int[]" and not all(map(fits, items)):
                    return RETRY
                kind = c.c_int64 if typ == "int[]" else c.c_uint8
                data = (kind * len(items))(*items)
                storage.append(data)
                args[index] = Argument(c.cast(data, c.c_void_p), len(items), 0)
            elif typ == "int" and not fits(value):
                return RETRY
            else:
                args[index].scalar = value
        if task.name not in self.libraries and task.name not in self.failures:
            try:
                self.libraries[task.name] = self.build(task, stats)
            except (NativeUnavailable, OSError, AttributeError, subprocess.TimeoutExpired) as error:
                self.failures[task.name] = error
        if task.name in self.libraries:
            return self.libraries[task.name].execute(args)
        if self.required:
            raise NativeUnavailable(str(self.failures[task.name]))
        return UNAVAILABLE
