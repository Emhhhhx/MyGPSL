"""Lexically scoped tree interpreter and runtime values."""

from dataclasses import dataclass
import operator
from time import perf_counter_ns

from . import syntax as s
from .compute import Compiler


@dataclass(eq=False)
class RecordValue:
    declaration: s.Record
    fields: dict


@dataclass(frozen=True, eq=False)
class Ref:
    value: list | RecordValue
    writable: bool = True


@dataclass
class Binding:
    value: object
    annotation: s.Token | None


class Scope:
    def __init__(self, parent=None):
        self.parent = parent
        self.names = {}

    def resolve(self, node):
        scope = self
        while scope is not None:
            if node.name in scope.names:
                return scope.names[node.name]
            scope = scope.parent
        raise s.Error(node.site, f"undefined variable {node.name!r}")

    def declare(self, node, value):
        if node.name in self.names:
            raise s.Error(node.site, f"duplicate variable {node.name!r}")
        self.names[node.name] = Binding(value, node.annotation)


class Returned(Exception):
    def __init__(self, value, site):
        self.value = value
        self.site = site


@dataclass
class Stats:
    calls: int = 0
    time_ns: int = 0
    native: int = 0
    fallback: int = 0


BUILTINS = {
    "read": (), "print": (False,), "text": (False,), "len": (False,),
    "push": (True, False), "pop": (True,), "buffer": (False, False),
}
SCALARS = {"int": int, "bool": bool, "str": str}
COMPARE = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
ARITHMETIC = {"+": operator.add, "-": operator.sub, "*": operator.mul,
              "/": operator.floordiv, "%": operator.mod}


def type_name(value):
    if isinstance(value, Ref):
        return "array" if isinstance(value.value, list) else value.value.declaration.name
    if value is None:
        return "none"
    return type(value).__name__


def check_type(value, annotation, site):
    if annotation is None:
        return
    name = annotation.value
    if name == "int[]":
        if isinstance(value, Ref) and isinstance(value.value, list):
            for index, item in enumerate(value.value):
                if type(item) is not int:
                    raise s.Error(site, f"expected int[] element at index {index}, got {type_name(item)}")
            return
    elif type_name(value) == name:
        return
    raise s.Error(site, f"expected {name}, got {type_name(value)}")


def require(value, expected, site):
    if type(value) is not expected:
        raise s.Error(site, f"expected {expected.__name__}, got {type_name(value)}")
    return value


def readonly(value):
    return Ref(value.value, False) if isinstance(value, Ref) and value.writable else value


def writable(value, site):
    if not isinstance(value, Ref):
        raise s.Error(site, "mut requires an array or record")
    if not value.writable:
        raise s.Error(site, "cannot modify a read-only object")
    return value


def display(value, active=None):
    if value is None:
        return "none"
    if type(value) is bool:
        return "true" if value else "false"
    if not isinstance(value, Ref):
        return str(value)
    active = set() if active is None else active
    identity = id(value.value)
    if identity in active:
        return "..."
    active.add(identity)
    try:
        if isinstance(value.value, list):
            return "[" + ", ".join(display(item, active) for item in value.value) + "]"
        fields = (f"{key}: {display(item, active)}" for key, item in value.value.fields.items())
        return value.value.declaration.name + "{" + ", ".join(fields) + "}"
    finally:
        active.remove(identity)


def binary(node, left, right):
    op = node.op
    if op in {"==", "!="}:
        if isinstance(left, Ref) and isinstance(right, Ref):
            equal = left.value is right.value
        else:
            equal = type(left) is type(right) and left == right
        return equal if op == "==" else not equal
    if op in COMPARE:
        if type(left) is type(right) and type(left) in (int, str):
            return COMPARE[op](left, right)
        raise s.Error(node.site, f"{op} expects two integers or two strings")
    if op == "+" and type(left) is str and type(right) is str:
        return left + right
    require(left, int, node.site)
    require(right, int, node.site)
    if op in {"/", "%"} and right == 0:
        raise s.Error(node.site, "division by zero")
    return ARITHMETIC[op](left, right)


def check_index(sequence, index, site):
    if not 0 <= index < len(sequence):
        raise s.Error(site, f"index {index} out of bounds for length {len(sequence)}")


class Interpreter:
    def __init__(self, program, stdin, stdout, *, backend=None, profile=False):
        self.stdin = stdin
        self.stdout = stdout
        self.globals = Scope()
        self.functions = {}
        self.records = {}
        self.backend = backend
        self.stats = {} if profile else None
        self.compute = {}
        self.statements = []
        reserved = set(BUILTINS) | set(SCALARS) | {"none", "array"}
        for item in program:
            if isinstance(item, (s.Function, s.Record)):
                if item.name in reserved:
                    raise s.Error(item.site, f"duplicate or reserved declaration {item.name!r}", "declaration error")
                reserved.add(item.name)
                declarations = self.functions if isinstance(item, s.Function) else self.records
                declarations[item.name] = item
            else:
                self.statements.append(item)
        for record in self.records.values():
            self.check_parameters(record.fields)
        for func in self.functions.values():
            self.check_parameters(func.params, compute=func.compute)
            self.check_annotation(func.result)
            self.check_block(func.body, in_function=True)
            if func.compute:
                self.compute[func.name] = Compiler(func).compile()
        self.check_block(self.statements, in_function=False)

    def check_annotation(self, annotation, compute=False):
        if annotation is None:
            return
        name = annotation.value
        if name not in SCALARS and name not in self.records and not (compute and name == "int[]"):
            raise s.Error(annotation.site, f"unknown or unsupported type {name!r}", "declaration error")

    def check_parameters(self, params, compute=False):
        names = set()
        for param in params:
            if param.name in names:
                raise s.Error(param.site, f"duplicate parameter or field {param.name!r}", "declaration error")
            names.add(param.name)
            self.check_annotation(param.annotation, compute)

    def check_block(self, body, in_function):
        for stmt in body:
            if isinstance(stmt, s.Let):
                self.check_annotation(stmt.annotation)
            elif isinstance(stmt, s.Return) and not in_function:
                raise s.Error(stmt.site, "return outside a task", "declaration error")
            elif isinstance(stmt, s.When):
                self.check_block(stmt.yes, in_function)
                self.check_block(stmt.no, in_function)
            elif isinstance(stmt, s.While):
                self.check_block(stmt.body, in_function)

    def run(self):
        for stmt in self.statements:
            self.execute(stmt, self.globals)

    def block(self, body, scope):
        local = Scope(scope)
        for stmt in body:
            self.execute(stmt, local)

    def execute(self, stmt, scope):
        match stmt:
            case s.Let():
                value = self.evaluate(stmt.value, scope)
                check_type(value, stmt.annotation, stmt.site)
                scope.declare(stmt, value)
            case s.Set():
                store = self.store(stmt.target, scope)
                store(self.evaluate(stmt.value, scope))
            case s.When():
                test = self.evaluate(stmt.test, scope)
                self.block(stmt.yes if require(test, bool, stmt.test.site) else stmt.no, scope)
            case s.While():
                while require(self.evaluate(stmt.test, scope), bool, stmt.test.site):
                    self.block(stmt.body, scope)
            case s.Return():
                raise Returned(self.evaluate(stmt.value, scope) if stmt.value is not None else None, stmt.site)
            case s.Expression():
                self.evaluate(stmt.value, scope)

    def store(self, target, scope):
        if isinstance(target, s.Name):
            binding = scope.resolve(target)

            def put(value):
                check_type(value, binding.annotation, target.site)
                binding.value = value
        elif isinstance(target, s.Index):
            ref, index = self.index(target, scope)
            if type(ref) is str:
                raise s.Error(target.site, "cannot assign to a string index")
            array = writable(ref, target.site).value

            def put(value):
                check_index(array, index, target.site)
                array[index] = value
        else:
            ref = writable(self.field(target, scope), target.site)
            record = ref.value
            field = next(field for field in record.declaration.fields if field.name == target.name)

            def put(value):
                check_type(value, field.annotation, target.site)
                record.fields[target.name] = value
        return put

    def index(self, node, scope):
        base = self.evaluate(node.base, scope)
        index = require(self.evaluate(node.index, scope), int, node.index.site)
        if isinstance(base, Ref) and isinstance(base.value, list):
            sequence = base.value
        elif type(base) is str:
            sequence = base
        else:
            raise s.Error(node.site, "indexing requires an array or string")
        check_index(sequence, index, node.site)
        return base, index

    def field(self, node, scope):
        ref = self.evaluate(node.base, scope)
        if not isinstance(ref, Ref) or not isinstance(ref.value, RecordValue):
            raise s.Error(node.site, "field access requires a record")
        if node.name not in ref.value.fields:
            raise s.Error(node.site, f"unknown field {node.name!r} on {ref.value.declaration.name}")
        return ref

    def evaluate(self, node, scope):
        match node:
            case s.Literal():
                return node.value
            case s.Name():
                return scope.resolve(node).value
            case s.Array():
                return Ref([self.evaluate(item, scope) for item in node.items])
            case s.Field():
                ref = self.field(node, scope)
                item = ref.value.fields[node.name]
                return item if ref.writable else readonly(item)
            case s.Index():
                ref, index = self.index(node, scope)
                if type(ref) is str:
                    return ref[index]
                item = ref.value[index]
                return item if ref.writable else readonly(item)
            case s.Unary():
                value = self.evaluate(node.value, scope)
                if node.op == "not":
                    return not require(value, bool, node.site)
                require(value, int, node.site)
                return value if node.op == "+" else -value
            case s.Binary():
                left = self.evaluate(node.left, scope)
                if node.op in {"and", "or"}:
                    require(left, bool, node.left.site)
                    if (node.op == "and" and not left) or (node.op == "or" and left):
                        return left
                    return require(self.evaluate(node.right, scope), bool, node.right.site)
                return binary(node, left, self.evaluate(node.right, scope))
            case s.Call():
                return self.call(node, scope)

    def call(self, node, scope):
        func = self.functions.get(node.name)
        record = self.records.get(node.name)
        if func:
            params = func.params
        elif record:
            params = record.fields
        elif node.name in BUILTINS:
            params = tuple(s.Parameter(node.site, "", None, mode) for mode in BUILTINS[node.name])
        else:
            raise s.Error(node.site, f"unknown callable {node.name!r}")
        if len(params) != len(node.args):
            raise s.Error(node.site, f"{node.name} expects {len(params)} arguments, got {len(node.args)}")
        values = []
        for param, arg in zip(params, node.args):
            value = self.evaluate(arg.value, scope)
            if param.mutable != arg.mutable:
                message = "argument requires mut" if param.mutable else "unexpected mut argument"
                raise s.Error(arg.site, message)
            if arg.mutable:
                writable(value, arg.site)
            if param.annotation is None or param.annotation.value != "int[]":
                check_type(value, param.annotation, arg.site)
            values.append(value)
        if func:
            # A later argument expression can mutate a previously evaluated array.
            if func.compute:
                for param, arg, value in zip(params, node.args, values):
                    if param.annotation.value == "int[]":
                        check_type(value, param.annotation, arg.site)
            return self.invoke(func, values, node.site)
        if record:
            return Ref(RecordValue(record, dict(zip((field.name for field in params), values))))
        return self.builtin(node.name, values, node.site)

    def invoke(self, func, values, site):
        stats = self.stats.setdefault(func.name, Stats()) if self.stats is not None else None
        if stats is not None:
            stats.calls += 1
            start = perf_counter_ns()
        try:
            if func.compute and self.backend is not None:
                result = self.backend.run(self.compute[func.name], values, site)
                if result is not None:
                    if stats is not None:
                        stats.native += 1
                    return result
                if stats is not None:
                    stats.fallback += 1
            return self.invoke_tree(func, values, site)
        finally:
            if stats is not None:
                stats.time_ns += perf_counter_ns() - start

    def invoke_tree(self, func, values, site):
        local = Scope(self.globals)
        for param, value in zip(func.params, values):
            local.declare(param, value if param.mutable else readonly(value))
        try:
            for stmt in func.body:
                self.execute(stmt, local)
        except Returned as returned:
            check_type(returned.value, func.result, returned.site)
            return returned.value
        check_type(None, func.result, site)
        return None

    def report_profile(self, out):
        if self.stats is None:
            return
        for name, stats in sorted(self.stats.items()):
            print(f"profile {name} calls={stats.calls} time_ms={stats.time_ns / 1_000_000:.3f} "
                  f"native={stats.native} fallback={stats.fallback}", file=out)

    def builtin(self, name, values, site):
        match name:
            case "read":
                line = self.stdin.readline()
                if line == "":
                    raise s.Error(site, "end of input")
                return line.removesuffix("\n").removesuffix("\r") if line.endswith("\n") else line
            case "print":
                print(display(values[0]), file=self.stdout)
            case "text":
                return display(values[0])
            case "len":
                value = values[0]
                if type(value) is str:
                    return len(value)
                return len(self.array(value, site))
            case "push":
                self.array(values[0], site).append(values[1])
            case "pop":
                array = self.array(values[0], site)
                if not array:
                    raise s.Error(site, "cannot pop from an empty array")
                return array.pop()
            case "buffer":
                size, fill = (require(value, int, site) for value in values)
                if size < 0:
                    raise s.Error(site, "negative buffer length")
                try:
                    return Ref([fill] * size)
                except (MemoryError, OverflowError) as exc:
                    raise s.Error(site, "cannot allocate buffer") from exc
        return None

    @staticmethod
    def array(value, site):
        if isinstance(value, Ref) and isinstance(value.value, list):
            return value.value
        raise s.Error(site, f"expected array, got {type_name(value)}")
