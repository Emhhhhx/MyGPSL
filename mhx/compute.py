"""Statically check a compute task while lowering it to reusable instructions."""

from dataclasses import dataclass
from enum import IntEnum, auto

from . import syntax as s


MIN_I64 = -(1 << 63)
MAX_I64 = (1 << 63) - 1


class Op(IntEnum):
    CONST = 0
    WIDE = auto()
    LOAD = auto()
    SAVE = auto()
    DROP = auto()
    NEG = auto()
    NOT = auto()
    ADD = auto()
    SUB = auto()
    MUL = auto()
    DIV = auto()
    MOD = auto()
    EQ = auto()
    NE = auto()
    LT = auto()
    LE = auto()
    GT = auto()
    GE = auto()
    JUMP = auto()
    JFALSE = auto()
    JTRUE = auto()
    LENGTH = auto()
    BUFFER = auto()
    GET = auto()
    CHECK_INDEX = auto()
    PUT = auto()
    RETURN = auto()
    MISSING_RETURN = auto()


BINARY = {
    "+": Op.ADD, "-": Op.SUB, "*": Op.MUL, "/": Op.DIV, "%": Op.MOD,
    "==": Op.EQ, "!=": Op.NE, "<": Op.LT, "<=": Op.LE, ">": Op.GT, ">=": Op.GE,
}
ARRAYS = {"int[]", "buffer"}


@dataclass(frozen=True)
class Instruction:
    op: Op
    operand: int
    site: s.Site


@dataclass(frozen=True, eq=False)
class Code:
    instructions: tuple
    slots: int


@dataclass(frozen=True)
class Local:
    kind: str
    slot: int


def within_i64(number):
    return MIN_I64 <= number <= MAX_I64


class Compiler:
    def __init__(self, func):
        self.func = func
        self.instructions = []
        self.scopes = [{}]
        self.slots = 0

    def fail(self, node, message):
        raise s.Error(node.site, f"{self.func.name}: {message}", "compute error")

    def compile(self):
        if self.func.result is None or self.func.result.value != "int":
            self.fail(self.func, "compute task must declare an int result")
        for param in self.func.params:
            if param.mutable or param.annotation is None or param.annotation.value not in {"int", "bool", "int[]"}:
                self.fail(param, "compute parameter must be read-only and annotated int, bool or int[]")
            self.declare(param, param.annotation.value)
        for stmt in self.func.body:
            self.statement(stmt)
        self.emit(Op.MISSING_RETURN, self.func)
        return Code(tuple(self.instructions), self.slots)

    def emit(self, op, node, operand=0):
        index = len(self.instructions)
        self.instructions.append(Instruction(op, operand, node.site))
        return index

    def patch(self, index):
        inst = self.instructions[index]
        self.instructions[index] = Instruction(inst.op, len(self.instructions), inst.site)

    def declare(self, node, kind):
        if node.name in self.scopes[-1]:
            self.fail(node, f"duplicate variable {node.name!r}")
        local = Local(kind, self.slots)
        self.scopes[-1][node.name] = local
        self.slots += 1
        return local.slot

    def lookup(self, node):
        for scope in reversed(self.scopes):
            if node.name in scope:
                return scope[node.name]
        self.fail(node, f"cannot access external or undefined variable {node.name!r}")

    def array(self, node):
        if isinstance(node, s.Name):
            local = self.lookup(node)
            if local.kind in ARRAYS:
                return local
        self.fail(node, "expected an int[] parameter or local buffer")

    def require(self, node, kind):
        actual = self.expression(node)
        if actual != kind:
            self.fail(node, f"expected {kind}, got {actual}")

    def args(self, call, count):
        if len(call.args) != count or any(arg.mutable for arg in call.args):
            self.fail(call, f"{call.name} requires {count} arguments without mut")
        return tuple(arg.value for arg in call.args)

    def block(self, statements):
        self.scopes.append({})
        for stmt in statements:
            self.statement(stmt)
        self.scopes.pop()

    def statement(self, stmt):
        match stmt:
            case s.Let():
                if isinstance(stmt.value, s.Call) and stmt.value.name == "buffer":
                    if stmt.annotation is not None:
                        self.fail(stmt.annotation, "local buffers use an unannotated binding")
                    size, fill = self.args(stmt.value, 2)
                    self.require(size, "int")
                    self.require(fill, "int")
                    self.emit(Op.BUFFER, stmt.value, self.declare(stmt, "buffer"))
                else:
                    kind = self.expression(stmt.value)
                    if stmt.annotation is not None and stmt.annotation.value != kind:
                        self.fail(stmt.annotation, f"expected {stmt.annotation.value}, got {kind}")
                    self.emit(Op.SAVE, stmt, self.declare(stmt, kind))
            case s.Set(target=s.Name() as target):
                local = self.lookup(target)
                if local.kind in ARRAYS:
                    self.fail(target, "cannot reassign an array binding")
                self.require(stmt.value, local.kind)
                self.emit(Op.SAVE, target, local.slot)
            case s.Set(target=s.Index() as target):
                local = self.array(target.base)
                if local.kind != "buffer":
                    self.fail(target, "cannot modify a read-only compute array parameter")
                self.require(target.index, "int")
                self.emit(Op.CHECK_INDEX, target, local.slot)
                self.require(stmt.value, "int")
                self.emit(Op.PUT, target, local.slot)
            case s.Set():
                self.fail(stmt.target, "compute assignment requires a local or a buffer index")
            case s.When():
                self.require(stmt.test, "bool")
                skip_yes = self.emit(Op.JFALSE, stmt)
                self.block(stmt.yes)
                if stmt.no:
                    skip_no = self.emit(Op.JUMP, stmt)
                    self.patch(skip_yes)
                    self.block(stmt.no)
                    self.patch(skip_no)
                else:
                    self.patch(skip_yes)
            case s.While():
                start = len(self.instructions)
                self.require(stmt.test, "bool")
                done = self.emit(Op.JFALSE, stmt)
                self.block(stmt.body)
                self.emit(Op.JUMP, stmt, start)
                self.patch(done)
            case s.Return():
                if stmt.value is None:
                    self.fail(stmt, "compute task must return an integer")
                self.require(stmt.value, "int")
                self.emit(Op.RETURN, stmt)
            case s.Expression():
                self.expression(stmt.value)
                self.emit(Op.DROP, stmt)

    def expression(self, node):
        match node:
            case s.Literal(value=value) if type(value) is bool:
                self.emit(Op.CONST, node, int(value))
                return "bool"
            case s.Literal(value=value) if type(value) is int:
                if within_i64(value):
                    self.emit(Op.CONST, node, value)
                else:
                    self.emit(Op.WIDE, node)
                return "int"
            case s.Name():
                local = self.lookup(node)
                if local.kind in ARRAYS:
                    self.fail(node, "arrays may only be indexed or passed to len")
                self.emit(Op.LOAD, node, local.slot)
                return local.kind
            case s.Index():
                local = self.array(node.base)
                self.require(node.index, "int")
                self.emit(Op.GET, node, local.slot)
                return "int"
            case s.Unary():
                if node.op == "not":
                    self.require(node.value, "bool")
                    self.emit(Op.NOT, node)
                    return "bool"
                self.require(node.value, "int")
                if node.op == "-":
                    self.emit(Op.NEG, node)
                return "int"
            case s.Binary(op="and" | "or"):
                is_or = node.op == "or"
                self.require(node.left, "bool")
                short = self.emit(Op.JTRUE if is_or else Op.JFALSE, node)
                self.require(node.right, "bool")
                done = self.emit(Op.JUMP, node)
                self.patch(short)
                self.emit(Op.CONST, node, int(is_or))
                self.patch(done)
                return "bool"
            case s.Binary(op="==" | "!="):
                kind = self.expression(node.left)
                self.require(node.right, kind)
                self.emit(BINARY[node.op], node)
                return "bool"
            case s.Binary():
                self.require(node.left, "int")
                self.require(node.right, "int")
                self.emit(BINARY[node.op], node)
                return "bool" if node.op in {"<", "<=", ">", ">="} else "int"
            case s.Call(name="len"):
                (arg,) = self.args(node, 1)
                self.emit(Op.LENGTH, node, self.array(arg).slot)
                return "int"
            case s.Call():
                self.fail(node, f"call to {node.name!r} is not allowed here")
            case _:
                self.fail(node, "expression is outside the compute subset")
