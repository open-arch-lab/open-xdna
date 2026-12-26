"""Faulty versions of oxd_sram, see scripts/mutate.py for the format and the usage."""

from mutate import main

MASK = "assign bit_mask[g*GROUP_W +: GROUP_W] = {GROUP_W{wmask_i[g]}};"
P1024 = "DEPTH=1024 ADDR_W=10"


def macro(width, port, old, new, before=""):
    """Edit one port connection of the instance with the given data width."""
    name = {64: "fakeram45_512x64", 32: "fakeram45_1024x32"}[width]
    lines = [f"            {name} u_mem (", "                .clk,", "                .ce_in(ce_i),",
             "                .we_in(we_i),", "                .addr_in(addr_i),",
             f"                .w_mask_in(bit_mask[m*{width} +: {width}]),",
             f"                .wd_in(wdata_i[m*{width} +: {width}]),",
             f"                .rd_out(rdata_o[m*{width} +: {width}])"]
    text = "\n".join(lines)
    line = next(item for item in lines if f".{port}(" in item)
    return text, before + text.replace(line, line.replace(f"({old})", f"({new})"))


HISTORY = """            logic last_wr;
            logic [ADDR_W-1:0] last_addr;
            always_ff @(posedge clk) begin
                last_wr   <= ce_i && we_i;
                last_addr <= addr_i;
            end
"""
LATE = """            logic [63:0] rd;
            always_ff @(posedge clk) rdata_o[m*64 +: 64] <= rd;
"""

MUTANTS = {
    "mask_groups_reversed": ("SRAM_WR", [(MASK, MASK.replace("wmask_i[g]", "wmask_i[MASK_W-1-g]"))]),
    "mask_shared_by_two_groups": ("SRAM_WR", [(MASK, MASK.replace("wmask_i[g]", "wmask_i[g] | wmask_i[g^1]"))]),
    "one_mask_pattern_writes_all": ("SRAM_WR", [(MASK, MASK.replace("wmask_i[g]", "wmask_i[g] | (wmask_i == 4'b1010)"))]),
    "one_mask_pattern_writes_all_1024": ("SRAM_WR", [
        (MASK, MASK.replace("wmask_i[g]", "wmask_i[g] | (wmask_i == 4'b0110)"))], P1024),
    "one_bit_never_written": ("SRAM_WR", [macro(64, "w_mask_in", "bit_mask[m*64 +: 64]", "bit_mask[m*64 +: 64] & ~(64'(m) << 41)")]),
    "last_row_aliases_first": ("SRAM_WR", [macro(64, "addr_in", "addr_i", "(m == 1 && (&addr_i)) ? '0 : addr_i")]),
    "last_row_aliases_first_1024": ("SRAM_WR", [
        macro(32, "addr_in", "addr_i", "(m == 3 && (&addr_i)) ? '0 : addr_i")], P1024),
    "address_bit_lost": ("SRAM_RD", [macro(64, "addr_in", "addr_i", "addr_i & ~9'h020")]),
    "top_address_bit_lost_1024": ("SRAM_RD", [macro(32, "addr_in", "addr_i", "{1'b0, addr_i[8:0]}")], P1024),
    "second_write_to_row_lost": ("SRAM_WR", [
        macro(64, "ce_in", "ce_i", "ce_i && !(we_i && last_wr && addr_i == last_addr)", HISTORY)]),
    "write_data_halves_swapped": ("SRAM_WR", [macro(64, "wd_in", "wdata_i[m*64 +: 64]", "wdata_i[(1-m)*64 +: 64]")]),
    "read_data_groups_swapped_1024": ("SRAM_RD", [
        macro(32, "rd_out", "rdata_o[m*32 +: 32]", "rdata_o[(m^1)*32 +: 32]")], P1024),
    "read_after_write_lost": ("SRAM_RD", [
        macro(64, "ce_in", "ce_i", "ce_i && !(!we_i && last_wr && addr_i == last_addr)", HISTORY)]),
    "read_data_one_cycle_late": ("SRAM_RD", [macro(64, "rd_out", "rdata_o[m*64 +: 64]", "rd", LATE)]),
    "read_ignores_we": ("SRAM_RD", [macro(64, "we_in", "we_i", "we_i || (wmask_i == '1)")]),
    "write_without_ce": ("SRAM_IDLE", [macro(64, "ce_in", "ce_i", "ce_i || we_i")]),
    "write_without_ce_1024": ("SRAM_IDLE", [macro(32, "ce_in", "ce_i", "ce_i || (we_i && m == 2)")], P1024),
}

# The default tasks prove 8 of the 128 bits. one_bit_never_written needs the task of its bit.
STAGES = {"formal": [{}, {"TASKS": "bit105"}]}

if __name__ == "__main__":
    main(MUTANTS, STAGES)
