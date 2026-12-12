"""Pre-execution name, permission, control-flow and compute type checking."""

from dataclasses import dataclass

from . import syntax as s


BUILTINS = {
    "print": ((False,),), "read": ((),), "read_line": ((),), "len": ((False,),),
    "buffer": ((False, False),), "range": ((False,), (False, False)),
    "push": ((True, False),), "pop": ((True,),), "clone": ((False,),),
    "str": ((False,),), "int": ((False,),), "assert": ((False, False),),
    "parse_int": ((False,),), "trim": ((False,),), "split": ((False, False),),
    "slice": ((False, False, False),), "contains": ((False, False),),
    "clock_ms": ((),), "rand": ((False, False),),
}
BUILTIN_RESULTS = {
    "print": "none", "read": "str", "len": "int", "range": "<range>",
    "push": "none", "str": "str", "int": "int", "assert": "none",
    "clock_ms": "int", "rand": "int",
    "trim": "str", "split": "str[]", "contains": "bool",
    "parse_int": "int?", "read_line": "str?",
}
COMPUTE_TYPES = {"int", "bool", "int[]", "bool[]"}
COMPUTE_BUILTINS = {"len", "range", "buffer"}
SCALARS = {int: "int", bool: "bool", str: "str", type(None): "none"}


def fail(site, code, message):
    raise s.Error(site, code, message, static=True)


def type_of(annotation):
    return annotation.value if annotation else None


def result_of(function):
    return type_of(function.result) or "none"


def is_nullable(typ):
    return typ is not None and typ.endswith("?")


def non_nullable(typ):
    return typ[:-1] if is_nullable(typ) else typ


def require_unwrapped(node, typ):
    if is_nullable(typ):
        fail(node.site, "E_NULLABLE_USE", f"unwrap {typ} with ?? or a non-null guard before use")


def is_array(typ):
    return typ is not None and typ.endswith("[]")


def element_type(typ):
    return typ[:-2] if is_array(typ) and typ != "any[]" else None


def is_assignable(actual, expected):
    if actual is None or expected is None or actual == expected:
        return True
    if is_nullable(expected):
        if actual == "none":
            return True
        expected = non_nullable(expected)
    return actual == expected or (is_array(actual) and is_array(expected) and "any[]" in (actual, expected))


@dataclass
class Symbol:
    key: int
    type: str | None
    permission: str | None
    global_binding: bool = False


class Scope:
    def __init__(self, parent=None):
        self.parent = parent
        self.names = {}

    def find(self, name):
        scope = self
        while scope is not None:
            if name in scope.names:
                return scope.names[name]
            scope = scope.parent
        return None


class Checker:
    def __init__(self, program):
        self.tasks = {}
        self.records = {}
        self.enums = {}
        self.enum_refs = {}
        self.fields = {}
        self.constructor_args = {}
        self.in_default = False
        self.statements = []
        self.types = {}
        self.compute_arrays = {}
        self.symbols = {}
        self.narrowed = frozenset()
        self.next_key = 0
        self.scope = self.globals = Scope()
        self.function = None
        self.loop_depth = 0
        names = set(BUILTINS) | {"bool", "any"}
        for item in program:
            if isinstance(item, (s.Record, s.Function, s.Enum)):
                if item.name in names:
                    fail(item.site, "E_REDECLARED", f"duplicate or reserved name {item.name!r}")
                names.add(item.name)
                if isinstance(item, s.Enum):
                    members = self.enums[item.name] = set()
                    for member in item.members:
                        if member.value in members:
                            fail(member.site, "E_REDECLARED", f"duplicate member {item.name}.{member.value}")
                        members.add(member.value)
                elif isinstance(item, s.Record):
                    self.records[item.name] = item
                else:
                    self.tasks[item.name] = item
            else:
                self.statements.append(item)
        for record in self.records.values():
            self.signature(record.fields)
            self.fields[record.name] = {field.name: type_of(field.annotation) for field in record.fields}
        for task in self.tasks.values():
            self.function = task
            if self.compute and (not task.result or result_of(task) not in COMPUTE_TYPES | {"none"}):
                self.impure(task.site, "compute tasks require an explicit supported result type")
            self.annotation(task.result)
            self.signature(task.params)
        self.function = None
        self.sequence(self.statements)
        self.in_default = True
        for record in self.records.values():
            for field in record.fields:
                if field.default is not None:
                    expected = type_of(field.annotation)
                    self.expression(field.default, expected)
                    self.check_type(field.default, expected)
        self.in_default = False
        for task in self.tasks.values():
            self.function = task
            self.scope = Scope(self.globals)
            for param in task.params:
                self.declare(param, type_of(param.annotation), None if param.mutable else "E_READONLY_PARAM")
            exits = self.sequence(task.body)
            if result_of(task) != "none" and ("next" in exits or "return" not in exits):
                fail(task.site, "E_MISSING_RETURN", f"task {task.name!r} may reach end without returning")
            if task.compute:
                inputs = {self.symbols[param].key for param in task.params
                          if is_array(type_of(param.annotation))}
                self.check_input_writes(task.body, inputs)
        self.function = None

    @property
    def compute(self):
        return self.function is not None and self.function.compute

    def impure(self, site, message):
        fail(site, "E_COMPUTE_IMPURE", message)

    def annotation(self, token):
        if token is None:
            return
        name = non_nullable(token.value)
        base = name.removesuffix("[]")
        if (base in {"int", "str", "bool", "none"} or base in self.records
                or base in self.enums or name == "any[]"):
            return
        fail(token.site, "E_UNDECLARED", f"unknown or invalid type {name!r}")

    def signature(self, params):
        names = set()
        for param in params:
            if param.name in names:
                fail(param.site, "E_REDECLARED", f"duplicate parameter or field {param.name!r}")
            names.add(param.name)
            if self.compute and (param.mutable or type_of(param.annotation) not in COMPUTE_TYPES):
                self.impure(param.site, "compute parameters must be non-mut and explicitly typed")
            if param.mutable and is_nullable(type_of(param.annotation)):
                fail(param.site, "E_MUT_MISMATCH", "nullable parameters cannot be mut")
            if param.mutable and type_of(param.annotation) in self.enums:
                fail(param.site, "E_MUT_MISMATCH", "enum scalar parameters cannot be mut")
            self.annotation(param.annotation)

    def declare(self, node, typ, permission):
        if node.name in self.scope.names or node.name in self.enums:
            fail(node.site, "E_REDECLARED", f"duplicate binding {node.name!r}")
        symbol = Symbol(self.next_key, typ, permission, self.scope is self.globals)
        self.next_key += 1
        self.scope.names[node.name] = self.symbols[node] = symbol

    def resolve(self, node):
        symbol = self.scope.find(node.name)
        if symbol is None:
            if self.compute:
                self.impure(node.site, f"external or unknown variable {node.name!r}")
            fail(node.site, "E_UNDECLARED", f"unknown variable {node.name!r}")
        if symbol.global_binding and (self.function or self.in_default):
            if self.compute:
                self.impure(node.site, f"cannot access external variable {node.name!r}")
            if symbol.permission is None:
                fail(node.site, "E_GLOBAL_VAR", f"cannot access top-level var {node.name!r}")
        self.symbols[node] = symbol
        return symbol

    def writing(self, node):
        root = s.root_name(node)
        if root is None:
            return
        if root.name in self.enums:
            self.expression(node)  # Diagnose missing members and compute violations first.
            fail(root.site, "E_IMMUTABLE_VAR", f"cannot write through enum {root.name!r}")
        symbol = self.resolve(root)
        if symbol.permission:
            if self.compute and symbol.permission == "E_READONLY_PARAM":
                self.impure(root.site, f"cannot modify compute parameter {root.name!r}")
            fail(root.site, symbol.permission, f"cannot write through read-only binding {root.name!r}")

    def input_alias(self, node, aliases):
        return isinstance(node, s.Name) and self.symbols[node].key in aliases

    def check_input_writes(self, body, inputs):
        """Track aliases of borrowed arrays across local bindings and control flow."""
        exits = {"next": set(inputs)}
        for node in body:
            if "next" not in exits:
                break
            current = exits.pop("next")
            match node:
                case s.Declaration() | s.Assign():
                    target = node.target if isinstance(node, s.Assign) else node
                    if isinstance(target, s.Index):
                        if self.input_alias(target.base, current):
                            self.impure(target.site, "cannot modify an alias of a compute array parameter")
                    else:
                        key = self.symbols[target].key
                        if self.input_alias(node.value, current):
                            current.add(key)
                        else:
                            current.discard(key)
                    paths = {"next": current}
                case s.When():
                    paths = {}
                    for test, branch in node.branches:
                        if not self.is_bool(test, False):
                            self.join_paths(paths, self.check_input_writes(branch, current))
                        if self.is_bool(test, True):
                            break
                    else:
                        self.join_paths(paths, self.check_input_writes(node.otherwise or (), current))
                case s.While() | s.For():
                    carried = current.copy()
                    while True:
                        paths = self.check_input_writes(node.body, carried)
                        updated = carried | paths.get("next", set()) | paths.get("continue", set())
                        if updated == carried:
                            break
                        carried = updated
                    if isinstance(node, s.For) or not self.is_bool(node.test, True):
                        paths.setdefault("break", set()).update(carried)
                    after = paths.pop("break", None)
                    paths = {"next": after} if after is not None else {}
                case s.Break():
                    paths = {"break": current}
                case s.Continue():
                    paths = {"continue": current}
                case s.Return():
                    paths = {}
                case _:
                    paths = {"next": current}
            self.join_paths(exits, paths)
        return exits

    @staticmethod
    def join_paths(paths, other):
        for kind, aliases in other.items():
            paths.setdefault(kind, set()).update(aliases)

    def sequence(self, body):
        incoming = self.narrowed
        exits = {"next"}
        for statement in body:
            following = self.statement(statement)
            if "next" in exits:
                exits = (exits - {"next"}) | following
        self.narrowed = incoming
        return exits

    def nonnull_paths(self, test):
        """Return the non-null facts on the true and false edges of a simple test."""
        facts = self.narrowed
        if not isinstance(test, s.Binary) or test.op not in ("==", "!="):
            return facts, facts
        name, other = test.left, test.right
        if isinstance(other, s.Name):
            name, other = other, name
        if not isinstance(name, s.Name) or not isinstance(other, s.Literal) or other.value is not None:
            return facts, facts
        symbol = self.symbols[name]
        if not symbol.permission or not is_nullable(symbol.type):
            return facts, facts
        narrowed = facts | {symbol.key}
        return (narrowed, facts) if test.op == "!=" else (facts, narrowed)

    def when(self, node):
        incoming = self.narrowed
        exits = set()
        continuing = []
        reachable = True
        for test, body in node.branches:
            self.condition(test)
            yes, no = self.nonnull_paths(test)
            self.narrowed = yes
            branch = self.block(body)
            if reachable and not self.is_bool(test, False):
                exits |= branch
                if "next" in branch or not branch:
                    continuing.append(yes)
            if self.is_bool(test, True):
                reachable = False
            self.narrowed = no
        otherwise = self.block(node.otherwise) if node.otherwise is not None else {"next"}
        if reachable:
            exits |= otherwise
            if "next" in otherwise or not otherwise:
                continuing.append(self.narrowed)
        # A guard survives only if every path reaching the next statement agrees.
        self.narrowed = frozenset.intersection(*continuing) if continuing else incoming
        return exits

    def block(self, body, iteration=None, typ=None):
        previous = self.scope
        self.scope = Scope(previous)
        if iteration is not None:
            self.declare(iteration, typ, "E_IMMUTABLE_VAR")
        result = self.sequence(body)
        self.scope = previous
        return result

    def condition(self, node):
        typ = self.expression(node)
        require_unwrapped(node, typ)
        if self.compute:
            self.require(node, typ, "bool")
        elif typ in self.enums or self.literal_type(node) not in (None, "bool"):
            fail(node.site, "E_TYPE_MISMATCH", "condition must be bool")

    def require(self, node, actual, expected):
        if actual != expected:
            self.impure(node.site, f"expected {expected}, got {actual or 'unknown type'}")

    def statement(self, node):
        match node:
            case s.Declaration():
                annotation = type_of(node.annotation)
                if self.compute and annotation and annotation not in COMPUTE_TYPES:
                    self.impure(node.site, "unsupported compute local type")
                self.annotation(node.annotation)
                actual = self.expression(node.value, annotation)
                if self.compute:
                    if actual not in COMPUTE_TYPES:
                        self.impure(node.value.site, "unsupported or ambiguous compute local type")
                    if annotation:
                        self.require(node.value, actual, annotation)
                elif annotation:
                    self.check_boundary(node.value, annotation)
                    if not is_nullable(annotation) and self.literal_conflict(node.value, actual, annotation):
                        fail(node.value.site, "E_TYPE_MISMATCH", f"expected {annotation}, got {actual}")
                typ = annotation or (actual if self.compute or not node.mutable else None)
                self.declare(node, typ, None if node.mutable else "E_IMMUTABLE_VAR")
            case s.Assign():
                self.writing(node.target)
                typ = self.expression(node.target)
                actual = self.expression(node.value, typ)
                if self.compute:
                    self.require(node.value, actual, "int" if node.op != "=" else typ)
                    if node.op != "=":
                        self.require(node.target, typ, "int")
                elif node.op != "=":
                    require_unwrapped(node.target, typ)
                    require_unwrapped(node.value, actual)
                    self.check_operation(node, typ, actual)
                elif isinstance(node.target, s.Index):
                    self.check_type(node.value, element_type(self.types[node.target.base]))
                elif typ:
                    self.check_boundary(node.value, typ)
            case s.Expression():
                self.expression(node.value)
            case s.When():
                return self.when(node)
            case s.While() | s.For():
                if isinstance(node, s.For):
                    sequence = self.expression(node.sequence, allow_range=True)
                    require_unwrapped(node.sequence, sequence)
                    if self.compute and not (sequence == "<range>" or sequence in {"int[]", "bool[]"}):
                        self.impure(node.sequence.site, "compute for expects range or typed array")
                    item = ("int" if sequence == "<range>" else
                            "str" if sequence == "str" else element_type(sequence))
                else:
                    self.condition(node.test)
                self.loop_depth += 1
                body = (self.block(node.body, node, item) if isinstance(node, s.For)
                        else self.block(node.body))
                self.loop_depth -= 1
                if isinstance(node, s.While) and self.is_bool(node.test, True):
                    return (body & {"return"}) | ({"next"} if "break" in body else set())
                return {"next"} | (body & {"return"})
            case s.Break() | s.Continue():
                if not self.loop_depth:
                    fail(node.site, "E_CONTROL_FLOW", "loop control outside a loop")
                return {"break" if isinstance(node, s.Break) else "continue"}
            case s.Return():
                if self.function is None:
                    fail(node.site, "E_CONTROL_FLOW", "return outside a task")
                expected = result_of(self.function)
                actual = self.expression(node.value, expected) if node.value is not None else "none"
                if node.value is None and expected != "none":
                    fail(node.site, "E_RETURN_TYPE", f"task returning {expected} requires a return value")
                if self.compute:
                    if actual != expected and "none" in (expected, actual):
                        fail(node.site, "E_RETURN_TYPE", f"task returning {expected} cannot return {actual}")
                    self.require(node, actual, expected)
                elif node.value is not None:
                    self.check_type(node.value, expected, "E_RETURN_TYPE", node.site)
                return {"return"}
        return {"next"}

    @staticmethod
    def is_bool(node, value):
        return isinstance(node, s.Literal) and node.value is value

    @staticmethod
    def literal_type(node):
        if isinstance(node, s.Literal):
            return SCALARS[type(node.value)]
        if isinstance(node, s.Unary) and node.op == "-" and isinstance(node.value, s.Literal):
            if type(node.value.value) is int:
                return "int"
        if isinstance(node, s.Array):
            return "any[]"
        return None

    def literal_conflict(self, node, actual, expected):
        if isinstance(node, s.Array):
            if not is_array(expected):
                return True
            return expected != "any[]" and any(
                self.literal_type(item) not in (None, expected[:-2]) for item in node.items
            )
        return self.literal_type(node) is not None and actual != expected

    def expression(self, node, expected=None, *, allow_range=False):
        typ = self.infer(node, expected)
        if typ == "<range>" and not allow_range:
            if self.compute:
                self.impure(node.site, "range is only available as a for sequence")
            fail(node.site, "E_TYPE_MISMATCH", "range is only available as a for sequence")
        self.types[node] = typ
        return typ

    def infer(self, node, expected):
        match node:
            case s.Literal():
                typ = SCALARS[type(node.value)]
                if self.compute and typ == "str":
                    self.impure(node.site, "strings are not allowed in compute tasks")
                return typ
            case s.Name():
                symbol = self.resolve(node)
                return non_nullable(symbol.type) if symbol.key in self.narrowed else symbol.type
            case s.Array():
                expected = non_nullable(expected)
                element = element_type(expected)
                items = [self.expression(item) for item in node.items]
                if self.compute:
                    if element is None or element not in {"int", "bool"}:
                        self.impure(node.site, "compute array literals require a typed context")
                    for item, typ in zip(node.items, items):
                        self.require(item, typ, element)
                    self.compute_arrays[node] = element
                return expected if is_array(expected) else "any[]"
            case s.Field():
                if self.compute:
                    self.impure(node.site, "record fields and enums are not allowed in compute tasks")
                if isinstance(node.base, s.Name) and node.base.name in self.enums:
                    name = node.base.name
                    if node.name not in self.enums[name]:
                        fail(node.site, "E_UNDECLARED", f"unknown enum member {name}.{node.name}")
                    self.enum_refs[node] = name
                    return name
                base = self.expression(node.base)
                require_unwrapped(node.base, base)
                if base in self.enums or (base in self.fields and node.name not in self.fields[base]):
                    fail(node.site, "E_UNDECLARED", f"unknown field {node.name!r} of {base}")
                return self.fields.get(base, {}).get(node.name)
            case s.Index():
                base = self.expression(node.base)
                index = self.expression(node.index)
                require_unwrapped(node.base, base)
                require_unwrapped(node.index, index)
                if self.compute:
                    if base not in {"int[]", "bool[]"}:
                        self.impure(node.site, "compute indexing requires a typed array")
                    self.require(node.index, index, "int")
                return "str" if base == "str" else element_type(base)
            case s.Unary():
                expected = "bool" if node.op == "not" else "int"
                actual = self.expression(node.value)
                require_unwrapped(node.value, actual)
                if self.compute:
                    self.require(node.value, actual, expected)
                elif node.op == "-" or actual in self.enums:
                    self.check_type(node.value, expected, site=node.site)
                return expected
            case s.Binary():
                if node.op == "??":
                    return self.coalesce(node, expected)
                left = self.expression(node.left)
                right = self.expression(node.right)
                if node.op not in ("==", "!="):
                    require_unwrapped(node.left, left)
                    if not (node.op in ("and", "or") and self.is_bool(node.left, node.op == "or")):
                        require_unwrapped(node.right, right)
                if node.op in ("and", "or"):
                    if self.compute:
                        self.require(node.left, left, "bool")
                        self.require(node.right, right, "bool")
                    elif left in self.enums or (right in self.enums and self.is_bool(node.left, node.op == "and")):
                        fail(node.site, "E_TYPE_MISMATCH", "logical operand must be bool")
                    return "bool"
                if node.op in ("==", "!="):
                    if left not in (None, "none") and right not in (None, "none") and (
                        is_nullable(left) or is_nullable(right) or left in self.enums or right in self.enums
                    ):
                        base = non_nullable(left)
                        scalar = base in {"int", "bool", "str"} or base in self.enums
                        if not scalar or base != non_nullable(right):
                            fail(node.site, "E_TYPE_MISMATCH", f"cannot compare {left} and {right}")
                    if self.compute and "none" not in (left, right) and (
                        left != right or left not in {"int", "bool"}
                    ):
                        self.impure(node.site, "equality requires matching scalar types or none")
                    return "bool"
                if self.compute:
                    self.require(node.left, left, "int")
                    self.require(node.right, right, "int")
                else:
                    self.check_operation(node, left, right)
                if node.op in s.COMPARISONS:
                    return "bool"
                return left if node.op == "+" and left == right else (
                    "int" if node.op != "+" else None
                )
            case s.Call():
                return self.call(node)

    def coalesce(self, node, expected):
        if self.compute:
            self.impure(node.site, "?? is not allowed in compute tasks")
        left = self.expression(node.left)
        if left not in (None, "none") and not is_nullable(left):
            fail(node.site, "E_TYPE_MISMATCH", f"left operand of ?? cannot be non-null {left}")
        base = non_nullable(left) if is_nullable(left) else non_nullable(expected)
        right = self.expression(node.right, base)
        if isinstance(node.right, s.Array) and is_array(base):
            self.check_type(node.right, base)
        if left == "none":
            return right
        if left is None or right is None:
            return None
        if right == "none" or right == left:
            return left
        if not is_assignable(right, base):
            fail(node.site, "E_TYPE_MISMATCH", f"incompatible operands of ??: {left} and {right}")
        return base

    def check_boundary(self, node, expected):
        """Enforce enum and nullable contracts without tightening unrelated boundaries."""
        actual = self.types[node]
        if (is_nullable(expected) or is_nullable(actual) or expected.removesuffix("[]") in self.enums
                or actual is not None and actual.removesuffix("[]") in self.enums):
            self.check_type(node, expected)
        elif isinstance(node, s.Array) and (element := element_type(expected)):
            for item in node.items:
                self.check_boundary(item, element)

    def check_type(self, node, expected, code="E_TYPE_MISMATCH", site=None):
        """Check a previously visited expression without narrowing dynamic values."""
        actual = self.types[node]
        if expected is None or actual is None:
            return
        # A literal inherits its contextual array type even before checking its items.
        element = element_type(non_nullable(expected))
        if isinstance(node, s.Array) and element is not None:
            for item in node.items:
                self.check_type(item, element, code)
        if is_assignable(actual, expected):
            return
        if not is_nullable(expected):
            require_unwrapped(node, actual)
        fail(site or node.site, code, f"expected {expected}, got {actual}")

    @staticmethod
    def check_operation(node, left, right):
        if left is None or right is None or left == right == "int":
            return
        if left == right == "str" and (node.op in ("+", "+=") or node.op in s.COMPARISONS):
            return
        fail(node.site, "E_TYPE_MISMATCH", f"cannot apply {node.op} to {left} and {right}")

    def constructor(self, node, record):
        # Store source indices so argument evaluation never follows field order.
        indices = {}
        named = False
        for index, arg in enumerate(node.args):
            if arg.name is not None:
                named = True
                field = arg.name
                if field not in self.fields[record.name]:
                    fail(arg.site, "E_UNDECLARED", f"unknown field {field!r} of {record.name}")
            else:
                if named:
                    fail(arg.site, "E_SYNTAX", "positional argument after named argument")
                if index >= len(record.fields):
                    fail(node.site, "E_ARG_COUNT", f"too many arguments for {record.name}")
                field = record.fields[index].name
            if field in indices:
                fail(arg.site, "E_REDECLARED", f"duplicate argument for field {field!r}")
            if arg.mutable:
                fail(arg.site, "E_MUT_MISMATCH", "unexpected mut argument")
            indices[field] = index
            expected = self.fields[record.name][field]
            self.expression(arg.value, expected)
            self.check_type(arg.value, expected)
        for field in record.fields:
            if field.name not in indices and field.default is None:
                fail(node.site, "E_ARG_COUNT", f"missing required field {field.name!r} of {record.name}")
        self.constructor_args[node] = indices
        return record.name

    def call(self, node):
        name = node.callee.name if isinstance(node.callee, s.Name) else None
        params = None
        if name in self.tasks:
            target = self.tasks[name]
            params = target.params
            result = result_of(target)
            if self.compute and not target.compute:
                self.impure(node.site, f"cannot call ordinary task {name!r}")
        elif name in self.records:
            if self.compute:
                self.impure(node.site, "record construction is not allowed in compute tasks")
            return self.constructor(node, self.records[name])
        elif name in BUILTINS:
            if self.compute and name not in COMPUTE_BUILTINS:
                self.impure(node.site, f"cannot call {name!r}")
            modes = BUILTINS[name]
            result = BUILTIN_RESULTS.get(name)
        else:
            if self.compute:
                self.impure(node.site, f"unknown or unsupported callable {name!r}")
            fail(node.site, "E_UNDECLARED", f"unknown callable {name!r}")

        for arg in node.args:
            if arg.name is not None:
                fail(arg.site, "E_SYNTAX", "named arguments are only allowed in record constructors")
        if params is not None:
            modes = (tuple(param.mutable for param in params),)
        try:
            selected = next(mode for mode in modes if len(mode) == len(node.args))
        except StopIteration:
            counts = " or ".join(str(len(mode)) for mode in modes)
            fail(node.site, "E_ARG_COUNT", f"{name} expects {counts} argument(s), got {len(node.args)}")
        actuals = []
        for index, (arg, mutable) in enumerate(zip(node.args, selected)):
            if arg.mutable != mutable:
                fail(arg.site, "E_MUT_MISMATCH", "argument requires mut" if mutable else "unexpected mut argument")
            if mutable:
                self.writing(arg.value)
            annotation = type_of(params[index].annotation) if params is not None else None
            actual = self.expression(arg.value, annotation)
            if mutable and actual in self.enums:
                fail(arg.site, "E_MUT_MISMATCH", "enum scalars cannot be passed as mut")
            if self.compute and annotation:
                self.require(arg.value, actual, annotation)
            elif annotation:
                self.check_boundary(arg.value, annotation)
            elif params is None:
                # These positions accept arbitrary values, including none.
                accepts_any = (name in {"print", "str"} or index == 1 and (
                    name in {"push", "assert"} or name == "contains" and actuals[0] != "str"
                ))
                if not accepts_any:
                    require_unwrapped(arg.value, actual)
            actuals.append(actual)

        if name == "push":
            self.check_type(node.args[1].value, element_type(actuals[0]))
        if name == "slice" or (self.in_default and name == "clone"):
            return actuals[0]
        if name == "buffer":
            if self.compute:
                self.require(node.args[0], actuals[0], "int")
                if actuals[1] not in {"int", "bool"}:
                    self.impure(node.args[1].site, "compute buffer initial value must be int or bool")
            return actuals[1] + "[]" if actuals[1] else None
        if self.compute and name == "range":
            for arg, typ in zip(node.args, actuals):
                self.require(arg, typ, "int")
        if self.compute and name == "len" and actuals[0] not in {"int[]", "bool[]"}:
            self.impure(node.args[0].site, "compute len requires a typed array")
        return result
