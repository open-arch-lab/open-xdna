"""Faulty versions of ct_csr, see scripts/mutate.py for the format and the usage."""

from mutate import main

PORTS = "for (int p = 1; p >= 0; p--) begin"
CR_SELECT = "if (wr_i[p].we && wr_i[p].dst.cls == CT_RC_CR) begin"
CR_INDEX = "case (wr_i[p].dst.idx)"
CR_RESET = "\x27{scd_en: 1\x27b1, mcd_en: 1\x27b1, default: \x270}"
FLAGS = "assign flag_set = flag_i[0] | flag_i[1] | flag_i[2];"
SR_SELECT = "assign sr_we   = wr_i[1].we && wr_i[1].dst.cls == CT_RC_SR;"
SR_INDEX = "case (wr_i[1].dst.idx)"
SR_DATA = "assign sr_data = wr_i[1].data[4:0];"
CARRY_WRITE = "if (!carry_i.we)\n                        sr_d.carry = sr_data[0];"
MS0_WRITE = "if (!ms0_i.we || wr_i[1].stg < MS0_STAGE)"
SS0_WRITE = "sr_d.ss0_ok   = sr_data[1];\n                    sr_d.ss0_last = sr_data[0];"
SS0_UPDATE = "sr_d.ss0_ok   = ss0_i.ok;\n            sr_d.ss0_last = ss0_i.last;"
RESET = "if (!rst_n) begin"
ADVANCE = "end else if (pipe_i.step) begin"
SR_LOAD = "            sr_q <= sr_d;"
CR_LOAD = "            cr_q <= cr_d;"


def cr_data(field, text):
    """Replace the data that a write to one control register stores."""
    width = {"f2f_mask": "4:0", "f2i_mask": "4:0", "fp_mask": "4:0", "rnd": "3:0", "sat": "1:0"}
    old = f"= wr_i[p].data[{width.get(field, 0)}];"
    pad = " " * (12 - len(field))
    return f"cr_d.{field}{pad}{old}", f"cr_d.{field}{pad}= {text};"


MUTANTS = {
    # Reset
    "mcd_en_resets_to_0": ("CSR_RST", [(CR_RESET, "\x27{scd_en: 1\x27b1, default: \x270}")]),
    "scd_en_resets_to_0": ("CSR_RST", [(CR_RESET, "\x27{mcd_en: 1\x27b1, default: \x270}")]),
    "status_not_reset": ("CSR_RST", [("            sr_q <= \x270;\n", "")]),
    "ss0_kept_in_reset": ("CSR_RST", [("            sr_q <= \x270;", "            sr_q <= \x27{ss0_ok: sr_q.ss0_ok, ss0_last: sr_q.ss0_last, default: \x270};")]),
    "reset_only_when_advancing": ("PIPE_RST", [(RESET, "if (!rst_n && pipe_i.step) begin")]),
    # Advancing
    "status_written_in_stall": ("CSR_STEP", [(ADVANCE + "\n" + CR_LOAD + "\n" + SR_LOAD, "end else begin\n            if (pipe_i.step)\n                cr_q <= cr_d;\n" + SR_LOAD)]),
    "control_written_in_stall": ("CSR_STEP", [(ADVANCE + "\n" + CR_LOAD + "\n" + SR_LOAD, "end else begin\n            if (pipe_i.step)\n                sr_q <= sr_d;\n" + CR_LOAD)]),
    "flags_kept_from_stall": ("CSR_STEP", [(ADVANCE, "end else if (!pipe_i.step) begin\n            sr_q.srs_of <= sr_q.srs_of | flag_set.srs_of;\n        end else begin")]),
    "written_only_with_issue": ("CSR_STEP", [(ADVANCE, "end else if (pipe_i.iss) begin")]),
    # Selection of the register
    "control_index_4_bits": ("CSR_WR", [(CR_INDEX, "case ({1\x27b0, wr_i[p].dst.idx[3:0]})")]),
    "status_index_4_bits": ("CSR_WR", [(SR_INDEX, "case ({1\x27b0, wr_i[1].dst.idx[3:0]})")]),
    "class_0_taken_as_control": ("CSR_WR", [(CR_SELECT, "if (wr_i[p].we && wr_i[p].dst.cls[2:0] == 3\x27d0) begin")]),
    "class_above_9_taken_as_status": ("CSR_WR", [(SR_SELECT, "assign sr_we   = wr_i[1].we && wr_i[1].dst.cls >= CT_RC_SR;")]),
    "write_without_enable": ("CSR_WR", [(CR_SELECT, "if ((wr_i[p].we || p == 1 && wr_i[p].stg == 4\x27d15) && wr_i[p].dst.cls == CT_RC_CR) begin")]),
    "rnd_loses_bit_3": ("CSR_WR", [cr_data("rnd", "{1\x27b0, wr_i[p].data[2:0]}")]),
    "reserved_rnd_forced_to_0": ("CSR_WR", [cr_data("rnd", "wr_i[p].data[3:0] == 4\x27d10 ? 4\x27d0 : wr_i[p].data[3:0]")]),
    "reserved_sat_forced_to_3": ("CSR_WR", [cr_data("sat", "wr_i[p].data[1:0] == 2\x27d2 ? 2\x27d3 : wr_i[p].data[1:0]")]),
    "one_bit_register_takes_any_bit": ("CSR_WR", [cr_data("vadd_sign", "|wr_i[p].data")]),
    "sign_registers_swapped_on_port_1": ("CSR_WR", [("cr_d.srs_sign    = wr_i[p].data[0];", "begin if (p == 0) cr_d.srs_sign = wr_i[p].data[0]; else cr_d.ups_sign = wr_i[p].data[0]; end")]),
    "all_ones_in_f2i_mask_sets_f2f_mask": ("CSR_WR", [("cr_d.f2i_mask    = wr_i[p].data[4:0];", "begin cr_d.f2i_mask = wr_i[p].data[4:0]; if (wr_i[p].data[4:0] == '1) cr_d.f2f_mask = '1; end")]),
    "status_data_loses_bit_4": ("CSR_WR", [(SR_DATA, "assign sr_data = {wr_i[1].data[4] && wr_i[1].dst.idx != SR_FP, wr_i[1].data[3:0]};")]),
    "ss0_write_swaps_its_bits": ("CSR_WR", [(SS0_WRITE, "sr_d.ss0_ok   = sr_data[0];\n                    sr_d.ss0_last = sr_data[1];")]),
    # Two writes
    "port_1_wins": ("CSR_CONFLICT", [(PORTS, "for (int p = 0; p < 2; p++) begin")]),
    "port_1_wins_from_stage_7": ("CSR_CONFLICT", [(CR_SELECT, "if (wr_i[p].we && wr_i[p].dst.cls == CT_RC_CR\n                    && !(p == 0 && wr_i[1].we && wr_i[1].dst == wr_i[0].dst && wr_i[1].stg == 4\x27d7)) begin")]),
    "port_1_ignored_when_port_0_writes": ("CSR_CONFLICT", [(CR_SELECT, "if (wr_i[p].we && wr_i[p].dst.cls == CT_RC_CR\n                    && !(p == 1 && wr_i[0].we && wr_i[0].dst.cls == CT_RC_CR)) begin")]),
    # Updates
    "ss0_update_swaps_its_bits": ("CSR_UPD", [(SS0_UPDATE, "sr_d.ss0_ok   = ss0_i.last;\n            sr_d.ss0_last = ss0_i.ok;")]),
    "last_kept_when_read_fails": ("CSR_UPD", [(SS0_UPDATE, "sr_d.ss0_ok   = ss0_i.ok;\n            if (ss0_i.ok) sr_d.ss0_last = ss0_i.last;")]),
    "carry_is_sticky": ("CSR_UPD", [("sr_d.carry = carry_i.val;", "sr_d.carry = sr_q.carry | carry_i.val;")]),
    "ms0_lost_with_carry_update": ("CSR_UPD", [("        if (ms0_i.we)\n", "        if (ms0_i.we && !carry_i.we)\n")]),
    # Fields that have no meaning because the enable is 0
    "status_write_blocked_by_idle_port_0": ("CSR_WR", [(SR_SELECT, SR_SELECT.replace(";", " && wr_i[0].dst.cls != CT_RC_SR;"))]),
    "idle_port_0_writes_unless_stage_1": ("CSR_WR", [(CR_SELECT, "if ((wr_i[p].we || p == 0 && wr_i[p].stg != 4'd1) && wr_i[p].dst.cls == CT_RC_CR) begin")]),
    "status_written_by_idle_port_1_of_stage_0": ("CSR_WR", [(SR_SELECT, "assign sr_we   = (wr_i[1].we || wr_i[1].stg == 4'd0) && wr_i[1].dst.cls == CT_RC_SR;")]),
    "ms0_set_without_update": ("CSR_UPD", [("sr_d.ms0 = ms0_i.val;", "sr_d.ms0 = ms0_i.val;\n        else if (ms0_i.val)\n            sr_d.ms0 = 1'b1;")]),
    "ss0_last_taken_without_update": ("CSR_UPD", [("        if (ss0_i.we) begin\n", "        if (!ss0_i.we && ss0_i.ok && ss0_i.last)\n            sr_d.ss0_last = 1'b1;\n        if (ss0_i.we) begin\n")]),
    # Update and write
    "write_beats_carry_update": ("CSR_UPD_CONFLICT", [(CARRY_WRITE, "sr_d.carry = sr_data[0];")]),
    "write_of_stage_2_beats_carry_update": ("CSR_UPD_CONFLICT", [("if (!carry_i.we)", "if (!carry_i.we || wr_i[1].stg == 4\x27d2)")]),
    "ms0_update_always_wins": ("CSR_UPD_CONFLICT", [(MS0_WRITE, "if (!ms0_i.we)")]),
    "ms0_update_wins_from_stage_2": ("CSR_UPD_CONFLICT", [(MS0_WRITE, "if (!ms0_i.we || wr_i[1].stg < 4\x27d2)")]),
    "ms0_update_wins_from_stage_5": ("CSR_UPD_CONFLICT", [(MS0_WRITE, "if (!ms0_i.we || wr_i[1].stg < 4\x27d5)")]),
    "ss0_update_beats_write_of_stage_7": ("CSR_UPD_CONFLICT", [(SS0_WRITE, "if (!ss0_i.we || wr_i[1].stg != 4\x27d7) begin sr_d.ss0_ok = sr_data[1]; sr_d.ss0_last = sr_data[0]; end")]),
    "ss0_write_and_update_mixed": ("CSR_UPD_CONFLICT", [(SS0_WRITE, "sr_d.ss0_ok   = sr_data[1];\n                    if (!ss0_i.we) sr_d.ss0_last = sr_data[0];")]),
    # Sticky flags
    "third_source_ignored_with_second": ("CSR_STICKY", [(FLAGS, "assign flag_set = flag_i[0] | (|flag_i[1] ? flag_i[1] : flag_i[2]);")]),
    "sources_cancel": ("CSR_STICKY", [(FLAGS, "assign flag_set = flag_i[0] ^ flag_i[1] ^ flag_i[2];")]),
    "flag_replaces_f2f": ("CSR_STICKY", [("sr_d.f2f       |= flag_set.f2f;", "sr_d.f2f        = |flag_set.f2f ? flag_set.f2f : sr_q.f2f;")]),
    "f2i_and_fp_flags_swapped": ("CSR_STICKY", [("sr_d.f2i       |= flag_set.f2i;", "sr_d.f2i       |= flag_set.fp;"), ("sr_d.fp        |= flag_set.fp;", "sr_d.fp        |= flag_set.f2i;")]),
    "flag_survives_write_of_0": ("CSR_STICKY", [("sr_d.sparse_of = sr_data[0];", "sr_d.sparse_of = sr_data[0] | flag_set.sparse_of;")]),
    "flag_joins_write_of_fp": ("CSR_STICKY", [("SR_FP:       sr_d.fp       = sr_data;", "SR_FP:       sr_d.fp       = sr_data | flag_set.fp;")]),
    "flags_lost_with_any_status_write": ("CSR_STICKY", [(FLAGS, "assign flag_set = sr_we ? \x270 : flag_i[0] | flag_i[1] | flag_i[2];")]),
    "flags_lost_beside_a_write_of_a_sticky_register": ("CSR_STICKY", [(FLAGS, "assign flag_set = (sr_we && wr_i[1].dst.idx inside {5'd1, 5'd2, 5'd3, 5'd4, 5'd6, 5'd8, 5'd9}) ? '0 : flag_i[0] | flag_i[1] | flag_i[2];")]),
    "ups_flag_lost_beside_a_write_of_f2f": ("CSR_STICKY", [("sr_d.ups_of    |= flag_set.ups_of;", "sr_d.ups_of    |= flag_set.ups_of && !(sr_we && wr_i[1].dst.idx == SR_F2F);")]),
    "flag_toggles_ups_of": ("CSR_STICKY", [("sr_d.ups_of    |= flag_set.ups_of;", "sr_d.ups_of    ^= flag_set.ups_of;")]),
}

if __name__ == "__main__":
    main(MUTANTS)
