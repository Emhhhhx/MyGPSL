"""The general evaluator, with exact integers and transitive read-only views."""

from dataclasses import dataclass
import operator
import random
import re
from time import monotonic_ns, perf_counter_ns

from . import syntax as s
from .checker import SCALARS, is_array, result_of, type_of


@dataclass(eq=False)
class TypedArray:
    items: list
    element: str = "any"


@dataclass(eq=False)
class RecordValue:
    name: str
    fields: dict


@dataclass(frozen=True)
class ReadOnlyView:
    value: TypedArray | RecordValue


COMPOSITES = (TypedArray, RecordValue)
RETRY = object()
UNAVAILABLE = object()
COMPARE = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
ARITHMETIC = {"+": operator.add, "-": operator.sub, "*": operator.mul}


def view(value):
    return ReadOnlyView(value) if isinstance(value, COMPOSITES) else value


def unwrap(value):
    return value.value if isinstance(value, ReadOnlyView) else value


def writable(value, site):
    if isinstance(value, ReadOnlyView):
        raise s.Error(site, "E_READONLY_VIEW", "cannot write through a read-only view")
    return value


def value_type(value):
    value = unwrap(value)
    if isinstance(value, TypedArray):
        return value.element + "[]"
    if isinstance(value, RecordValue):
        return value.name
    return SCALARS[type(value)]


def require(value, expected, site, code="E_INVALID_ARG"):
    if type(value) is not expected:
        raise s.Error(site, code, f"expected {SCALARS[expected]}, got {value_type(value)}")
    return value


def conform(value, annotation, site, *, copy_dynamic=False):
    if annotation is None or value_type(value) == annotation:
        return value
    array = unwrap(value)
    if isinstance(array, TypedArray) and is_array(annotation):
        if annotation == "any[]":
            return value
        if array.element == "any" and all(value_type(item) == annotation[:-2] for item in array.items):
            if copy_dynamic:
                return TypedArray(array.items.copy(), annotation[:-2])
            array.element = annotation[:-2]
            return value
    raise s.Error(site, "E_RUNTIME_TYPE", f"expected {annotation}, got {value_type(value)}")


def element_check(array, value, site):
    if array.element != "any" and value_type(value) != array.element:
        raise s.Error(site, "E_ARRAY_ELEM_TYPE",
                      f"expected {array.element} element, got {value_type(value)}")


def get_array(value, site):
    array = unwrap(value)
    if not isinstance(array, TypedArray):
        raise s.Error(site, "E_INVALID_ARG", f"expected array, got {value_type(value)}")
    return array


def check_index(items, index, site):
    if not 0 <= index < len(items):
        raise s.Error(site, "E_INDEX_OOB", f"index {index} out of bounds for length {len(items)}")


def clone(value, seen):
    value = unwrap(value)
    if not isinstance(value, COMPOSITES):
        return value
    if value not in seen:
        if isinstance(value, TypedArray):
            copy = seen[value] = TypedArray([], value.element)
            copy.items.extend(clone(item, seen) for item in value.items)
        else:
            copy = seen[value] = RecordValue(value.name, {})
            copy.fields.update((key, clone(item, seen)) for key, item in value.fields.items())
    return seen[value]


def display(value, active=None):
    value = unwrap(value)
    if value is None:
        return "none"
    if type(value) is bool:
        return "true" if value else "false"
    if not isinstance(value, COMPOSITES):
        return str(value)
    active = set() if active is None else active
    if value in active:
        return "..."
    active.add(value)
    try:
        if isinstance(value, TypedArray):
            return "[" + ", ".join(display(item, active) for item in value.items) + "]"
        fields = (f"{key}: {display(item, active)}" for key, item in value.fields.items())
        return value.name + "{" + ", ".join(fields) + "}"
    finally:
        active.remove(value)


def binary(op, left, right, site):
    if op in ("==", "!="):
        if left is None or right is None:
            equal = left is right
        elif type(left) is type(right) and type(left) in (int, bool, str):
            equal = left == right
        else:
            raise s.Error(site, "E_INVALID_OP", "equality requires matching scalar types or none")
        return equal if op == "==" else not equal
    if op in COMPARE:
        if type(left) is type(right) and type(left) in (int, str):
            return COMPARE[op](left, right)
        raise s.Error(site, "E_INVALID_OP", f"{op} expects two integers or two strings")
    if op == "+" and type(left) is str and type(right) is str:
        return left + right
    if type(left) is not int or type(right) is not int:
        raise s.Error(site, "E_INVALID_OP", f"{op} expects two integers")
    if op in ARITHMETIC:
        return ARITHMETIC[op](left, right)
    if right == 0:
        raise s.Error(site, "E_DIV_ZERO", "division by zero")
    quotient = abs(left) // abs(right)
    if (left < 0) != (right < 0):
        quotient = -quotient
    return quotient if op == "//" else left - quotient * right


class Returned(Exception):
    def __init__(self, value, site):
        self.value = value
        self.site = site


class BreakLoop(Exception):
    pass


class ContinueLoop(Exception):
    pass


@dataclass
class Stats:
    calls: int = 0
    time_ns: int = 0
    native: int = 0
    fallback: int = 0


class Interpreter:
    def __init__(self, checker, stdin, stdout, *, backend=None, profile=False):
        self.checker = checker
        self.stdin = stdin
        self.stdout = stdout
        self.globals = {}
        self.backend = backend
        self.stats = {} if profile else None
        self.replaying = False

    def run(self):
        self.block(self.checker.statements, self.globals)

    def block(self, body, local):
        for stmt in body:
            self.execute(stmt, local)

    def slot(self, node, local):
        symbol = self.checker.symbols[node]
        slots = self.globals if symbol.global_binding else local
        return slots, symbol

    def execute(self, node, local):
        match node:
            case s.Declaration():
                slots, symbol = self.slot(node, local)
                value = self.evaluate(node.value, local)
                value = conform(value, type_of(node.annotation), node.site)
                slots[symbol.key] = value if node.mutable else view(value)
            case s.Assign():
                get, put = self.address(node.target, local)
                if node.op == "=":
                    value = self.evaluate(node.value, local)
                else:
                    original = get()
                    value = binary(node.op[0], original, self.evaluate(node.value, local), node.site)
                put(value)
            case s.When():
                for test, body in node.branches:
                    if self.condition(test, local):
                        self.block(body, local)
                        break
                else:
                    if node.otherwise is not None:
                        self.block(node.otherwise, local)
            case s.While():
                while self.condition(node.test, local):
                    if not self.iteration(node.body, local):
                        break
            case s.For():
                sequence = self.evaluate(node.sequence, local)
                raw = unwrap(sequence)
                if isinstance(raw, TypedArray):
                    raw = raw.items
                elif not isinstance(raw, (str, range)):
                    raise s.Error(node.sequence.site, "E_INVALID_ARG", "for expects an array, string or range")
                slots, symbol = self.slot(node, local)
                for item in raw:
                    slots[symbol.key] = view(item)
                    if not self.iteration(node.body, local):
                        break
            case s.Break():
                raise BreakLoop
            case s.Continue():
                raise ContinueLoop
            case s.Return():
                value = self.evaluate(node.value, local) if node.value is not None else None
                raise Returned(value, node.site)
            case s.Expression():
                self.evaluate(node.value, local)

    def iteration(self, body, local):
        try:
            self.block(body, local)
        except BreakLoop:
            return False
        except ContinueLoop:
            pass
        return True

    def condition(self, node, local):
        return require(self.evaluate(node, local), bool, node.site, "E_STRICT_BOOL")

    def lookup(self, node, slots, symbol):
        try:
            return slots[symbol.key]
        except KeyError:
            raise s.Error(node.site, "E_UNDECLARED", f"binding {node.name!r} has not initialized") from None

    def address(self, node, local):
        match node:
            case s.Name():
                slots, symbol = self.slot(node, local)
                self.lookup(node, slots, symbol)

                def put(value):
                    slots[symbol.key] = conform(value, symbol.type, node.site)

                return lambda: self.lookup(node, slots, symbol), put
            case s.Index():
                base, index = self.index(node, local, write=True)

                def put(value):
                    check_index(base.items, index, node.site)
                    element_check(base, value, node.site)
                    base.items[index] = value

                return lambda: base.items[index], put
            case s.Field():
                base = self.record(node, local, write=True)
                expected = self.checker.fields[base.name][node.name]

                def put(value):
                    base.fields[node.name] = conform(value, expected, node.site)

                return lambda: base.fields[node.name], put

    def index(self, node, local, *, write=False):
        value = self.evaluate(node.base, local)
        index = require(self.evaluate(node.index, local), int, node.index.site)
        if write:
            writable(value, node.site)
        base = unwrap(value)
        if isinstance(base, TypedArray):
            items = base.items
        elif type(base) is str and not write:
            items = base
        else:
            raise s.Error(node.site, "E_INVALID_ARG", "invalid indexing target")
        check_index(items, index, node.site)
        return (base if write else value), index

    def record(self, node, local, *, write=False):
        value = self.evaluate(node.base, local)
        if write:
            writable(value, node.site)
        base = unwrap(value)
        if not isinstance(base, RecordValue) or node.name not in base.fields:
            raise s.Error(node.site, "E_INVALID_ARG", f"invalid field {node.name!r}")
        return base if write else value

    def evaluate(self, node, local):
        match node:
            case s.Literal():
                return node.value
            case s.Name():
                return self.lookup(node, *self.slot(node, local))
            case s.Array():
                items = [self.evaluate(item, local) for item in node.items]
                # Compute array types are proven statically, including temporary literals.
                element = self.checker.compute_arrays.get(node, "any")
                return TypedArray(items, element)
            case s.Field():
                value = self.record(node, local)
                item = unwrap(value).fields[node.name]
                return view(item) if isinstance(value, ReadOnlyView) else item
            case s.Index():
                value, index = self.index(node, local)
                base = unwrap(value)
                if type(base) is str:
                    return base[index]
                item = base.items[index]
                return view(item) if isinstance(value, ReadOnlyView) else item
            case s.Unary():
                if node.op == "not":
                    return not self.condition(node.value, local)
                return -require(self.evaluate(node.value, local), int, node.site, "E_INVALID_OP")
            case s.Binary():
                if node.op == "and":
                    return self.condition(node.left, local) and self.condition(node.right, local)
                if node.op == "or":
                    return self.condition(node.left, local) or self.condition(node.right, local)
                return binary(node.op, self.evaluate(node.left, local),
                              self.evaluate(node.right, local), node.site)
            case s.Call():
                return self.call(node, local)

    def call(self, node, local):
        name = node.callee.name
        values = []
        for arg in node.args:
            value = self.evaluate(arg.value, local)
            values.append(writable(value, arg.site) if arg.mutable else value)
        task = self.checker.tasks.get(name)
        record = self.checker.records.get(name)
        if task is not None or record is not None:
            params = task.params if task else record.fields
            for index, (param, arg) in enumerate(zip(params, node.args)):
                values[index] = conform(values[index], type_of(param.annotation), arg.site,
                                        copy_dynamic=bool(task and task.compute))
            if task:
                return self.invoke(task, values)
            return RecordValue(name, dict(zip((field.name for field in params), values)))
        return self.builtin(name, values, node.site)

    def invoke(self, task, values):
        if self.replaying:
            return self.invoke_tree(task, values)
        stats = self.stats.setdefault(task.name, Stats()) if self.stats is not None else None
        if stats is not None:
            stats.calls += 1
            start = perf_counter_ns()
        try:
            if task.compute and self.backend is not None:
                result = self.backend.run(task, values)
                if result is UNAVAILABLE:
                    return self.invoke_tree(task, values)
                if result is not RETRY:
                    if stats is not None:
                        stats.native += 1
                    return result
                if stats is not None:
                    stats.fallback += 1
                self.replaying = True
                try:
                    return self.invoke_tree(task, values)
                finally:
                    self.replaying = False
            return self.invoke_tree(task, values)
        finally:
            if stats is not None:
                stats.time_ns += perf_counter_ns() - start

    def invoke_tree(self, task, values):
        local = {
            self.checker.symbols[param].key: value if param.mutable else view(value)
            for param, value in zip(task.params, values)
        }
        try:
            self.block(task.body, local)
        except Returned as signal:
            result = conform(signal.value, result_of(task), signal.site)
            if task.compute and is_array(result_of(task)):
                original = unwrap(result)
                return TypedArray(original.items.copy(), original.element)
            return result
        return None

    def report_profile(self, out):
        if self.stats is not None:
            for name, stats in sorted(self.stats.items()):
                print(f"profile {name} calls={stats.calls} time_ms={stats.time_ns / 1_000_000:.3f} "
                      f"native={stats.native} fallback={stats.fallback}", file=out)

    def builtin(self, name, values, site):
        match name:
            case "read":
                return self.stdin.readline().removesuffix("\n").removesuffix("\r")
            case "print":
                print(display(values[0]), file=self.stdout)
            case "str":
                return display(values[0])
            case "int":
                text = require(values[0], str, site).strip()
                if not re.fullmatch(r"[+-]?[0-9]+", text):
                    raise s.Error(site, "E_INVALID_ARG", "invalid decimal integer")
                return int(text)
            case "len":
                value = values[0]
                return len(value) if type(value) is str else len(get_array(value, site).items)
            case "range":
                return range(*(require(value, int, site) for value in values))
            case "push":
                array = get_array(values[0], site)
                element_check(array, values[1], site)
                array.items.append(values[1])
            case "pop":
                array = get_array(values[0], site)
                if not array.items:
                    raise s.Error(site, "E_INDEX_OOB", "cannot pop from an empty array")
                return array.items.pop()
            case "buffer":
                size = require(values[0], int, site)
                fill = values[1]
                element = value_type(fill)
                if size < 0:
                    raise s.Error(site, "E_INVALID_ARG", "negative buffer length")
                try:
                    return TypedArray([fill] * size, element)
                except (MemoryError, OverflowError):
                    raise s.Error(site, "E_INVALID_ARG", "cannot allocate buffer") from None
            case "clone":
                if not isinstance(unwrap(values[0]), COMPOSITES):
                    raise s.Error(site, "E_INVALID_ARG", "clone expects an array or record")
                return clone(values[0], {})
            case "assert":
                if not require(values[0], bool, site, "E_STRICT_BOOL"):
                    raise s.Error(site, "E_ASSERT_FAIL", display(values[1]))
            case "clock_ms":
                return monotonic_ns() // 1_000_000
            case "rand":
                low, high = (require(value, int, site) for value in values)
                if low > high:
                    raise s.Error(site, "E_INVALID_ARG", "rand lower bound exceeds upper bound")
                return random.randint(low, high)
        return None
