"""Python access to the AIE2 reference model in ISA_SPEC_DIR (model/include/aie2).

A vector is an int with lane 0 in the low bits. golden.cc holds the C interface; the shared library
is built once per version of its sources.
"""

import ctypes
import hashlib
import os
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
_library = None


def library():
    """Build the shared library if needed and load it."""
    global _library
    if _library is None:
        include = ROOT / os.environ.get("ISA_SPEC_DIR", "../docs/aie2-isa-spec") / "model/include"
        sources = [HERE / "golden.cc", *sorted(include.glob("aie2/*.hpp"))]
        version = hashlib.sha256(b"".join(path.read_bytes() for path in sources)).hexdigest()[:16]
        output = ROOT / "build" / f"golden-{version}.so"
        if not output.exists():
            output.parent.mkdir(exist_ok=True)
            part = output.with_suffix(f".{os.getpid()}")
            subprocess.run(["g++", "-std=c++20", "-O2", "-shared", "-fPIC", "-I", include, HERE / "golden.cc", "-o", part],
                           check=True)
            part.rename(output)
        _library = ctypes.CDLL(str(output))
        _library.golden_vector.restype = ctypes.c_uint64
        _library.golden_to_bf16.restype = _library.golden_floor.restype = ctypes.c_uint
        _library.golden_stream_new.restype = ctypes.c_void_p
    return _library


def _in(value, size):
    return int(value).to_bytes(size, "little")


def _out(size):
    return ctypes.create_string_buffer(size)


def _int(buffer):
    return int.from_bytes(buffer.raw, "little")


def ups(mode, sign, saturation, shift, source):
    """mode: 0 8->32, 1 16->64, 2 16->32, 3 32->64. Returns (result, overflow)."""
    result = _out(128)
    flag = library().golden_ups(mode, sign, saturation, shift, _in(source, 64), result)
    return _int(result), flag


def srs(mode, sign, saturation, rounding, shift, source):
    """mode: 0 32->8, 1 64->16, 2 32->16, 3 64->32. Returns (result, overflow)."""
    result = _out(64)
    flag = library().golden_srs(mode, sign, saturation, rounding, shift, _in(source, 128), result)
    return _int(result), flag


def unpack(wide, sign, source):
    result = _out(64)
    library().golden_unpack(wide, sign, _in(source, 32), result)
    return _int(result)


def pack(wide, sign, saturation, source):
    result = _out(32)
    library().golden_pack(wide, sign, saturation, _in(source, 64), result)
    return _int(result)


def to_bf16(rounding, source):
    """Returns (result, flags before masking)."""
    result = _out(32)
    flags = library().golden_to_bf16(rounding, _in(source, 64), result)
    return _int(result), flags


def floor(shift, source):
    """Returns (result, flags before masking)."""
    result = _out(64)
    flags = library().golden_floor(shift, _in(source, 32), result)
    return _int(result), flags


def vector(op, size, sign, first, second, select=0):
    """Returns (result, comparison mask)."""
    result = _out(64)
    mask = library().golden_vector(op, size, sign, _in(first, 64), _in(second, 64), ctypes.c_uint64(select), result)
    return _int(result), mask


def shuffle(mode, first, second):
    result = _out(64)
    library().golden_shuffle(mode, _in(first, 64), _in(second, 64), result)
    return _int(result)


def shift(alignment, amount, first, second):
    """alignment 0 is plain vshift."""
    result = _out(64)
    library().golden_shift(alignment, ctypes.c_uint32(amount), _in(first, 64), _in(second, 64), result)
    return _int(result)


LANE = ("bcst", "extbcst", "insert", "push_lo", "push_hi", "extract", "bcstshfl")


def lane(op, size, source=0, scalar=0, index=0):
    """op is a name in LANE, size 0 to 3 means 8 to 64 bits."""
    result = _out(64)
    library().golden_lane(LANE.index(op), size, ctypes.c_uint(index & 0xffffffff),
                          ctypes.c_uint64(scalar), _in(source, 64), result)
    return _int(result)


def matrix(conf, x, y, q, first=0, second=None, product=True, negate=0):
    """Integer forms. negate: bit 0 product, bit 1 first, bit 2 second accumulator. None for an illegal mode."""
    result = _out(128)
    has = product | (second is not None) << 1
    legal = library().golden_matrix(ctypes.c_uint32(conf), has, negate, _in(x, 128), _in(y, 64), _in(q, 16),
                                    _in(first, 128), _in(second or 0, 128), result)
    return _int(result) if legal else None


def matrix_float(conf, x, y, q, first=0, second=None, product=True, negate=0):
    """Floating-point forms. Returns (result, flags before masking), or None for an illegal mode."""
    result = _out(64)
    has = product | (second is not None) << 1
    flags = library().golden_matrix_float(ctypes.c_uint32(conf), has, negate, _in(x, 128), _in(y, 64), _in(q, 16),
                                          _in(first, 64), _in(second or 0, 64), result)
    return None if flags < 0 else (_int(result), flags)


def gather(size, high, source, memory):
    result = _out(32)
    library().golden_gather(size, high, _in(source, 32), bytes(memory), result)
    return _int(result)


class Stream:
    """The compressed and sparse loads, one instruction at a time."""

    def __init__(self, memory):
        self.handle = ctypes.c_void_p(library().golden_stream_new(bytes(memory)))
        self.pointer = self.dp = self.underflow = self.overflow = 0

    def __del__(self):
        library().golden_stream_free(self.handle)

    def run(self, element, op):
        """element: 0 compressed, 1 to 3 sparse .4 .8 .16. op: 0 fill, 1 pop, 2 reset, 3 peek.
        Returns (data, mask), or None when the result is undefined."""
        state = (ctypes.c_uint32 * 4)(self.pointer, self.dp, self.underflow, self.overflow)
        result = _out(40)
        valid = library().golden_stream(self.handle, element, op, state, result)
        self.pointer, self.dp, self.underflow, self.overflow = state
        value = _int(result)
        return (value & (1 << 256) - 1, value >> 256) if valid else None
