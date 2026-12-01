"""ctypes bridge for the native compute instruction executor."""

import ctypes as c
from pathlib import Path
import sys

from .compute import within_i64
from .runtime import Ref
from .syntax import Error


LIBRARY = {"win32": "mhx_native.dll", "darwin": "libmhx_native.dylib"}.get(
    sys.platform, "libmhx_native.so"
)
LIBRARY_PATH = Path(__file__).resolve().parents[1] / "build" / LIBRARY
I64 = c.c_int64


class Instruction(c.Structure):
    _fields_ = [("op", I64), ("operand", I64)]


class Argument(c.Structure):
    _fields_ = [("array", c.POINTER(I64)), ("length", c.c_size_t), ("scalar", I64)]


class Result(c.Structure):
    _fields_ = [("value", I64), ("ip", c.c_size_t), ("index", I64), ("length", c.c_size_t)]


class Backend:
    def __init__(self, path=LIBRARY_PATH):
        self.library = c.CDLL(str(path))
        version = self.library.mhx_abi_version
        version.argtypes = []
        version.restype = c.c_int
        if version() != 1:
            raise OSError("MHX native backend ABI mismatch")
        self.execute = self.library.mhx_execute
        self.execute.argtypes = [
            c.POINTER(Instruction), c.c_size_t, c.POINTER(Argument),
            c.c_size_t, c.c_size_t, c.POINTER(Result),
        ]
        self.execute.restype = c.c_int
        self.assembled = {}

    def assemble(self, code):
        if code not in self.assembled:
            self.assembled[code] = (Instruction * len(code.instructions))(
                *(Instruction(inst.op, inst.operand) for inst in code.instructions)
            )
        return self.assembled[code]

    def run(self, code, values, call_site):
        keepalive = []
        arguments = (Argument * len(values))()
        for index, value in enumerate(values):
            if isinstance(value, Ref):
                items = value.value
                if any(not within_i64(item) for item in items):
                    return None
                array = (I64 * len(items))(*items)
                keepalive.append(array)
                arguments[index] = Argument(array, len(items), 0)
            else:
                if not within_i64(value):
                    return None
                arguments[index].scalar = value
        instructions = self.assemble(code)
        result = Result()
        status = self.execute(
            instructions, len(instructions), arguments, len(arguments), code.slots, c.byref(result)
        )
        if status == 0:
            return result.value
        if status == 1:
            return None
        if status == 6:
            raise Error(call_site, "expected int, got none")
        messages = {
            2: "division by zero",
            3: f"index {result.index} out of bounds for length {result.length}",
            4: "negative buffer length",
            5: "cannot allocate buffer",
        }
        raise Error(code.instructions[result.ip].site, messages.get(status, "invalid native instruction"))
