"""Runtime view of the local AIE2 catalog, normalized per ISA §§4.1, 8.3."""
from dataclasses import dataclass, replace

from isa_encoding_data import (
    OPERAND_FIELDS as _OPERAND_ROWS,
    PACKET_ENCODINGS as _PACKET_ROWS,
    SLOT_ENCODINGS as _SLOT_ROWS,
    SOURCE_SHA256,
)

TABLE_SHA256 = SOURCE_SHA256


@dataclass(frozen=True)
class SlotEncoding:
    name: str
    slot: str
    mask: int
    value: int
    operand_begin: int
    operand_count: int


@dataclass(frozen=True)
class OperandField:
    name: str
    lsb: int
    width: int
    operand_lsb: int


@dataclass(frozen=True)
class PacketSlot:
    slot: str
    lsb: int
    width: int


@dataclass(frozen=True)
class PacketEncoding:
    name: str
    bytes: int
    mask: tuple[int, int]
    value: tuple[int, int]
    slots: tuple[PacketSlot, ...]


def load_tables():
    """Materialize the local Python catalog and validate its cardinality."""
    slots = tuple(SlotEncoding(*row) for row in _SLOT_ROWS)
    operands = tuple(OperandField(*row) for row in _OPERAND_ROWS)
    packets = tuple(
        PacketEncoding(name, size, mask, value,
                       tuple(PacketSlot(*item) for item in packet_slots))
        for name, size, mask, value, packet_slots in _PACKET_ROWS
    )
    counts = (len(slots), len(operands), len(packets))
    if counts != (608, 1880, 78):
        raise RuntimeError(f"encoding table count mismatch {counts}")
    # §8.3.1–2. For TLAST from r28 the bit marked x is still part of
    # ms.last. Preserve the three dst bits as an operand of all MS forms.
    normalized = []
    for row in slots:
        if row.slot == "st" and "2ms" in row.name:
            start = row.operand_begin
            members = operands[start:start + row.operand_count]
            mask = row.mask & ~(1 << 18) if row.name.endswith("_doTlast_reg") else row.mask
            row = replace(row, mask=mask, operand_begin=len(operands),
                          operand_count=len(members) + 1)
            operands += members + (OperandField("ms_dst", 18, 3, 0),)
        normalized.append(row)
    return tuple(normalized), operands, packets


SLOT_ENCODINGS, OPERAND_FIELDS, PACKET_ENCODINGS = load_tables()

# §4.1.2 MOV_OR is the assembly alias OR rD,rS,rS. Index the remaining
# masks by low opcode bits without imposing a priority on the candidates.
_BY_OPCODE = {}
for _row in SLOT_ENCODINGS:
    if _row.name != "MOV_OR":
        for _opcode in range(64):
            if (_opcode & _row.mask) == (_row.value & 63):
                _BY_OPCODE.setdefault((_row.slot, _opcode), []).append(_row)


def slot_matches(slot: str, raw: int):
    """Fixed-bit matches only. Operand checks decide ownership."""
    for row in _BY_OPCODE.get((slot, raw & 63), ()):
        if raw & row.mask == row.value:
            yield row


def catalog_owner(slot: str, raw: int):
    from dec_model import _catalog_row
    return _catalog_row(slot, raw)


def catalog_audit():
    from dec_sweep import audit
    return audit()
