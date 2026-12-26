"""Functional coverage derived from directed pin records."""

from align_model import PREFIX_LENGTH
from cover import Coverage


def build(records):
    required = []
    for prefix in range(16):
        for offset in range(8):
            required.append(f"ALIGN_LEN.prefix{prefix}_offset{offset}")
    for length in sorted(set(PREFIX_LENGTH)):
        for offset in range(8):
            for valid in range(4):
                required.append(f"ALIGN_OK.length{length}_offset{offset}_vld{valid}")
    required.extend(("ALIGN_OK.end_block0", "ALIGN_OK.over_2b",
                     "ALIGN_INVALID.block0_ones", "ALIGN_INVALID.block0_random",
                     "ALIGN_INVALID.block1_ones", "ALIGN_INVALID.block1_random",
                     "ALIGN_INVALID.block1_valid_changed"))
    for length in sorted(set(PREFIX_LENGTH)):
        required.append(f"ALIGN_PKT.length{length}.complete")
        if 2 * 7 + length > 16:
            required.append(f"ALIGN_PKT.length{length}.crossing")
        required.append(f"ALIGN_PKT.length{length}.after_nonzero")
    cover = Coverage(required)
    directed = [r for r in records if not r.get("label", "").startswith("random")]
    pairs = {}
    for record in directed:
        values = record["inputs"]
        win = int(values["win_i"])
        valid = int(values["vld_i"])
        offset = int(values["ofs_i"])
        prefix = (win >> (16 * offset)) & 0xf
        length = PREFIX_LENGTH[prefix]
        expected = record["expected"]
        if expected.get("ok_o"):
            cover.hit(f"ALIGN_LEN.prefix{prefix}_offset{offset}")
        cover.hit(f"ALIGN_OK.length{length}_offset{offset}_vld{valid}")
        end = 2 * offset + length
        cover.hit("ALIGN_OK.end_block0", expected.get("ok_o") and end == 16)
        cover.hit("ALIGN_OK.over_2b", expected.get("ok_o") and end == 18)

        packet_end = 16 * offset + 8 * length
        if expected.get("ok_o") and packet_end < 256:
            cover.hit(f"ALIGN_PKT.length{length}.after_nonzero",
                      ((win >> packet_end) & 0xffff) != 0)
        if expected.get("ok_o"):
            cover.hit(f"ALIGN_PKT.length{length}.complete", end <= 16)
            if 2 * 7 + length > 16:
                cover.hit(f"ALIGN_PKT.length{length}.crossing", end > 16)

        block0 = win & ((1 << 128) - 1)
        block1 = win >> 128
        if not valid & 1:
            cover.hit("ALIGN_INVALID.block0_ones",
                      block0 == (1 << 128) - 1)
            cover.hit("ALIGN_INVALID.block0_random",
                      block0 not in (0, (1 << 128) - 1))
        if not valid & 2:
            cover.hit("ALIGN_INVALID.block1_ones",
                      block1 == (1 << 128) - 1)
            cover.hit("ALIGN_INVALID.block1_random",
                      block1 not in (0, (1 << 128) - 1))
        if valid & 1 and end <= 16:
            key = (offset, block0)
            outputs = (expected.get("ok_o"), expected.get("len_o"),
                       expected.get("pkt_o"))
            pairs.setdefault(key, []).append((block1, valid >> 1, outputs))

    for values in pairs.values():
        for first, second in zip(values, values[1:]):
            changed_upper = first[0] != second[0] or first[1] != second[1]
            if changed_upper and first[2] == second[2]:
                cover.hit("ALIGN_INVALID.block1_valid_changed")
                return cover
    return cover
