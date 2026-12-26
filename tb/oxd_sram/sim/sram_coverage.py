"""Named coverage derived from directed pin records."""
from cover import Coverage


def required(depth, addr_w, mask_w):
    names = ["SRAM_WR.first_row", "SRAM_WR.last_row", "SRAM_WR.same_row",
             "SRAM_RD.write_then_read", "SRAM_RD.continuous_different",
             "SRAM_RD.partial_row", "SRAM_IDLE.ce_low_we_high"]
    names.extend(f"SRAM_WR.mask_{mask}" for mask in range(1 << mask_w))
    names.extend(f"SRAM_WR.addr_bit_{bit}" for bit in range(addr_w))
    return names


def build(records, depth, addr_w, mask_w, width):
    cover = Coverage(required(depth, addr_w, mask_w))
    mask_all = (1 << width) - 1
    for index, record in enumerate(records):
        inp = record["inputs"]
        if inp["ce_i"] and inp["we_i"]:
            addr = inp["addr_i"]
            cover.hit(f"SRAM_WR.mask_{inp['wmask_i']}")
            if addr == 0:
                cover.hit("SRAM_WR.first_row")
            if addr == depth - 1:
                cover.hit("SRAM_WR.last_row")
            for bit in range(addr_w):
                if addr == (1 << bit):
                    cover.hit(f"SRAM_WR.addr_bit_{bit}")
            if index and records[index - 1]["inputs"]["ce_i"] and records[index - 1]["inputs"]["we_i"] and records[index - 1]["inputs"]["addr_i"] == addr:
                cover.hit("SRAM_WR.same_row")
        if not inp["ce_i"] and inp["we_i"]:
            cover.hit("SRAM_IDLE.ce_low_we_high")
        if inp["ce_i"] and not inp["we_i"] and index + 1 < len(records):
            expected = records[index + 1]["expected"].get("rdata_o")
            if expected is None or not records[index + 1].get("compared"):
                continue
            if index and records[index - 1]["inputs"]["ce_i"] and records[index - 1]["inputs"]["we_i"] and records[index - 1]["inputs"]["addr_i"] == inp["addr_i"]:
                cover.hit("SRAM_RD.write_then_read")
            if expected[1] not in (0, mask_all):
                cover.hit("SRAM_RD.partial_row")
            if index and records[index - 1]["inputs"]["ce_i"] and not records[index - 1]["inputs"]["we_i"] and records[index - 1]["inputs"]["addr_i"] != inp["addr_i"]:
                cover.hit("SRAM_RD.continuous_different")
    return cover
