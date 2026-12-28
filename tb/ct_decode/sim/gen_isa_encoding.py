#!/usr/bin/env python3
"""Generate the checked-in Python ISA encoding catalog.

The source is selected at generation time with ISA_SPEC_DIR.  Runtime code
imports isa_encoding_data.py and never reads the C++ source table.
"""
from pathlib import Path
import hashlib
import os
import pprint
import re

EXPECTED_SHA256 = "0e0cb4ca54a19ffe58386e1315c663b5a8682e6cab751e24cf8842190e4f31fa"
FALLBACK_ISA_SPEC_DIR = "../docs/aie2-isa-spec"
OUT = Path(__file__).with_name("isa_encoding_data.py")


def section(src: str, name: str) -> str:
    start = src.index(name)
    start = src.index("{{", start)
    end = src.index("}};", start)
    return src[start:end]


def number(value: str) -> int:
    return int(value, 0)


def parse(source: Path):
    raw = source.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != EXPECTED_SHA256:
        raise RuntimeError(f"encoding table SHA256 mismatch: {digest} != {EXPECTED_SHA256}")
    text = raw.decode()
    slots = []
    for row in re.findall(r'\{"([^"\\]+)",\s*Slot::(\w+),\s*(0x[0-9a-fA-F]+|\d+),\s*(0x[0-9a-fA-F]+|\d+),\s*(\d+),\s*(\d+)\}', section(text, "slot_encodings")):
        slots.append((row[0], row[1], number(row[2]), number(row[3]), int(row[4]), int(row[5])))
    operands = []
    for row in re.findall(r'\{"([^"\\]+)",\s*(\d+),\s*(\d+),\s*(\d+)\}', section(text, "operand_fields")):
        operands.append((row[0], int(row[1]), int(row[2]), int(row[3])))
    packets = []
    for line in section(text, "packet_encodings").splitlines():
        match = re.search(r'\{"([^"\\]+)",\s*(\d+),\s*\{([^}]+)\},\s*\{([^}]+)\},\s*(\d+),\s*\{\{(.*)\}\}\}', line)
        if not match:
            continue
        def nums(value):
            return tuple(number(item.strip()) for item in value.split(','))
        packet_slots = tuple((a, int(b), int(c)) for a, b, c in re.findall(r'Slot::(\w+),\s*(\d+),\s*(\d+)', match.group(6)))
        packets.append((match.group(1), int(match.group(2)), nums(match.group(3)), nums(match.group(4)), packet_slots))
    counts = (len(slots), len(operands), len(packets))
    if counts != (608, 1880, 78):
        raise RuntimeError(f"encoding table parse count mismatch {counts}")
    return digest, tuple(slots), tuple(operands), tuple(packets)


def emit(digest, slots, operands, packets):
    output = '''"""Local, versioned snapshot of raw AIE2 slot, operand and packet encodings.

SOURCE_SHA256 identifies the original imported table, not the ISA manual or
the effective decoder. No external checkout is used. Apply ISA §8.3 through
isa_encoding.load_tables and the remaining legality rules in dec_model.
"""
SOURCE_SHA256 = %r
SLOT_ENCODINGS = %s
OPERAND_FIELDS = %s
PACKET_ENCODINGS = %s
''' % (digest, pprint.pformat(slots, width=120, sort_dicts=False),
       pprint.pformat(operands, width=120, sort_dicts=False),
       pprint.pformat(packets, width=120, sort_dicts=False))
    OUT.write_text(output)


def main():
    spec_dir = Path(os.environ.get("ISA_SPEC_DIR", FALLBACK_ISA_SPEC_DIR))
    source = spec_dir / "model/include/aie2/encoding_tables.hpp"
    digest, slots, operands, packets = parse(source)
    emit(digest, slots, operands, packets)
    print(f"wrote {OUT} from {source} sha256={digest} counts=608/1880/78")


if __name__ == "__main__":
    main()
