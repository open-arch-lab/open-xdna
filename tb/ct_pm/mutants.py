"""Faulty versions of ct_pm, see scripts/mutate.py for the format and the usage."""

from mutate import main

ACTIVE = "assign cfg_active = cfg_req_i && !ack_q;"
WAITING = "assign cfg_waiting = cfg_active && !cfg_addr_i[16] && !used_q;"
ELIGIBLE = "assign cfg_eligible = cfg_waiting && !zero_q;"
USED = "assign used_d       = cfg_eligible && !fetch;"
CE = "assign sram_ce_o = rst_n && (zero_q || fetch || cfg_waiting);"
WE = "assign sram_we_o = zero_q || (!fetch && cfg_we_i);"
FETCH_ADDR = "sram_addr_o = pm_addr_i;"
CFG_ADDR = "sram_addr_o = cfg_addr_i[13:4];"
ZERO_ADDR = "sram_addr_o = row_q;"
MASK = "assign sram_wmask_o = zero_q ? '1 : 4'b1 << cfg_addr_i[3:2];"
WDATA = "assign sram_wdata_o = zero_q ? '0 : {4{cfg_wdata_i}};"
START = "assign zero_start = cfg_ctrl && cfg_we_i && cfg_wdata_i[MEMORY_CONTROL_ZEROISATION_LSB] &&\n                        !zero_q;"
ZERO = "assign zero_d     = zero_start || (zero_q && row_q != 10'(PM_DEPTH - 1));"
ROW = "assign row_d      = (zero_q && zero_d) ? row_q + 1'b1 : '0;"
WAIT = ".wait_i(cfg_eligible),"
SERVED = ".served_i(used_d),"
RDY = "assign pm_rdy_o = !zero_q && !force_cfg && !after_rst_q;"
ACK = "assign ack_d = used_q || cfg_ctrl;"
RDATA = "rdata_d = sram_rdata_i[32*cfg_addr_i[3:2]+:32];"
RD_PM = "if (used_q && !cfg_we_i)"
CTRL_RD = "rdata_d[MEMORY_CONTROL_ZEROISATION_LSB] = zero_q;"
RVALID = "rvalid_q    <= fetch;"
RST_USED = "used_q      <= 1'b0;"
RST_ACK = "ack_q       <= 1'b0;"
RST_ZERO = "zero_q      <= 1'b0;"
RST_RDATA = "rdata_q     <= '0;\n        end else begin"

MUTANTS = {
    # Use of the SRAM
    "access_beats_a_fetch_for_the_same_row": ("PM_GRANT", [
        ("assign fetch        = pm_req_i && pm_rdy_o;", "assign fetch        = pm_req_i && pm_rdy_o && !(cfg_waiting && pm_addr_i == cfg_addr_i[13:4]);")]),
    "fetch_of_the_last_row_writes_a_waiting_word": ("PM_GRANT", [(WE, "assign sram_we_o = zero_q || (cfg_we_i && (!fetch || (cfg_waiting && (&pm_addr_i))));")]),
    "idle_sram_enabled_by_an_acknowledged_request": ("PM_GRANT", [(CE, CE.replace("cfg_waiting)", "cfg_waiting || (ack_q && cfg_req_i && cfg_we_i && !cfg_addr_i[16]))"))]),
    "row_zeroed_in_a_reset_cycle": ("PM_RST", [(CE, CE.replace("rst_n &&", "(rst_n || zero_q) &&"))]),
    "access_uses_the_sram_in_a_reset_cycle": ("PM_RST", [(CE, "assign sram_ce_o = (rst_n && (zero_q || fetch)) || cfg_waiting;")]),
    # Ready
    "ready_in_the_first_cycle_after_reset": ("PM_RDY", [(RDY, RDY.replace("!after_rst_q", "!(after_rst_q && ack_q)"))]),
    "not_ready_in_the_cycle_after_zeroisation": ("PM_RDY", [(RVALID, RVALID + " if (zero_q && !zero_d) after_rst_q <= 1'b1;")]),
    "not_ready_in_the_ack_of_a_read": ("PM_RDY", [(RDY, RDY.replace("!after_rst_q", "!after_rst_q && !(ack_q && rvalid_q && !cfg_we_i)"))]),
    "ready_comb_gated_during_reset": ("PM_RDY", [(RDY, "assign pm_rdy_o = rst_n && !zero_q && !force_cfg && !after_rst_q;")]),
    "ready_during_repeat_reset": ("PM_RDY", [(RDY, RDY.replace("!after_rst_q", "(!after_rst_q || !rst_n)"))]),
    # Starvation
    "waiting_carried_over_to_the_next_access": ("PM_STARVE", [(WAIT, ".wait_i(cfg_eligible || used_q || ack_q),"), (SERVED, ".served_i(used_d && force_cfg),")]),
    "zeroisation_counts_as_waiting": ("PM_STARVE", [(WAIT, ".wait_i(cfg_waiting),")]),
    "forced_only_with_a_fetch_request": ("PM_RDY", [(RDY, RDY.replace("!force_cfg", "!(force_cfg && pm_req_i)"))]),
    "reads_never_forced_from_the_last_word": ("PM_STARVE", [(WAIT, ".wait_i(cfg_eligible && !(!cfg_we_i && cfg_addr_i[13:2] == '1)),"), (SERVED, ".served_i(used_d && !(!cfg_we_i && cfg_addr_i[13:2] == '1)),")]),
    "ready_too_late_after_a_forced_write": ("PM_RDY", [(SERVED, ".served_i(used_d && !(force_cfg && cfg_we_i)),"), (WAIT, ".wait_i(cfg_eligible || (force_cfg && cfg_we_i && !ack_q)),")]),
    # Fetch
    "fetch_of_the_last_row_reads_the_first": ("PM_FETCH", [(FETCH_ADDR, "sram_addr_o = (&pm_addr_i) ? '0 : pm_addr_i;")]),
    "valid_after_an_access_behind_a_fetch": ("PM_FETCH", [(RVALID, "rvalid_q    <= fetch || (rvalid_q && used_d && !cfg_we_i);")]),
    "valid_for_a_refused_fetch_in_the_forced_cycle": ("PM_FETCH", [(RVALID, "rvalid_q    <= fetch || (pm_req_i && force_cfg);")]),
    # Configuration accesses of the program memory
    "word_3_written_to_word_2_of_odd_rows": ("PM_CFG_WR", [(MASK, MASK.replace("4'b1 << cfg_addr_i[3:2]", "((cfg_addr_i[4:2] == 3'b111) ? 4'b0100 : 4'b1 << cfg_addr_i[3:2])"))]),
    "write_of_word_1_of_row_0_also_writes_word_0": ("PM_CFG_WR", [(MASK, MASK.replace("4'b1 << cfg_addr_i[3:2]", "(4'b1 << cfg_addr_i[3:2] | {3'b0, cfg_addr_i[13:2] == 12'd1})"))]),
    "write_acknowledged_one_cycle_early": ("PM_CFG_WR", [(ACK, "logic early_q;\n    always_ff @(posedge clk) early_q <= rst_n && used_d && cfg_we_i && force_cfg;\n    assign ack_d = (used_q && !early_q) || cfg_ctrl || (used_d && cfg_we_i && force_cfg);")]),
    "word_2_of_the_last_row_read_as_word_0": ("PM_CFG_RD", [(RDATA, "rdata_d = sram_rdata_i[32*{cfg_addr_i[3] && cfg_addr_i[13:2] != 12'hffe, cfg_addr_i[2]}+:32];")]),
    "row_bit_9_ignored_by_reads": ("PM_CFG_RD", [(CFG_ADDR, "sram_addr_o = {cfg_addr_i[13] && (cfg_we_i || after_rst_q), cfg_addr_i[12:4]};")]),
    # Zeroisation
    "last_row_not_zeroed": ("PM_ZERO", [(ZERO, ZERO.replace("PM_DEPTH - 1", "PM_DEPTH - 2"))]),
    "row_512_zeroed_twice_and_row_513_never": ("PM_ZERO", [(ZERO_ADDR, "sram_addr_o = (row_q == 10'd513) ? 10'd512 : row_q;")]),
    "second_zeroisation_starts_at_row_1": ("PM_ZERO", [(ROW, "assign row_d      = (zero_q && zero_d) ? row_q + 1'b1 : 10'(zero_start && zeroed_q);"), (ACTIVE, "logic zeroed_q; // A zeroisation has ended\n    always_ff @(posedge clk) zeroed_q <= rst_n && (zeroed_q || (zero_q && !zero_d));\n    " + ACTIVE)]),
    "write_data_kept_during_zeroisation_of_row_0": ("PM_ZERO", [(WDATA, "assign sram_wdata_o = (zero_q && row_q != '0) ? '0 : {4{cfg_wdata_i & {32{!zero_q || cfg_wdata_i[31]}}}};")]),
    "write_1_in_the_last_cycle_restarts": ("PM_ZERO_REG", [(START, START.replace("!zero_q;", "!(zero_q && row_q != 10'(PM_DEPTH - 1));"))]),
    "write_1_during_zeroisation_restarts": ("PM_ZERO_REG", [(START, START.replace("!zero_q;", "1'b1;")), (ROW, ROW.replace("(zero_q && zero_d)", "(zero_q && zero_d && !zero_start)"))]),
    "write_0_stops_the_zeroisation": ("PM_ZERO_REG", [(ZERO, ZERO.replace("(zero_q && ", "(zero_q && !(cfg_ctrl && cfg_we_i && !cfg_wdata_i[0]) && "))]),
    "bit_31_starts_the_zeroisation": ("PM_ZERO_REG", [(START, START.replace("cfg_wdata_i[MEMORY_CONTROL_ZEROISATION_LSB]", "(cfg_wdata_i[MEMORY_CONTROL_ZEROISATION_LSB] || cfg_wdata_i[31])"))]),
    "status_reads_0_in_the_last_cycle": ("PM_ZERO_REG", [(CTRL_RD, CTRL_RD.replace("= zero_q;", "= zero_d;"))]),
    "write_lost_during_zeroisation_of_row_600": ("PM_ZERO_WAIT", [(ELIGIBLE, "assign cfg_eligible = cfg_waiting && !(zero_q && !(cfg_we_i && row_q == 10'd600));")]),
    "read_answered_during_zeroisation_of_row_3": ("PM_ZERO_WAIT", [(ELIGIBLE, "assign cfg_eligible = cfg_waiting && !(zero_q && !(!cfg_we_i && row_q == 10'd3));")]),
    "read_during_zeroisation_lost": ("PM_ZERO_WAIT", [(ACK, "assign ack_d = used_q || cfg_ctrl || (cfg_waiting && !cfg_we_i && zero_q && row_q == 10'(PM_DEPTH - 1));")]),
    # Configuration port
    "access_right_after_a_write_delayed": ("CFG_ONCE", [(ACTIVE, "logic after_ack_q;\n    always_ff @(posedge clk) after_ack_q <= rst_n && ack_q && cfg_we_i && !cfg_addr_i[16];\n    assign cfg_active = cfg_req_i && !ack_q && !after_ack_q;")]),
    "control_write_accepted_again_in_its_ack": ("CFG_ONCE", [("assign cfg_ctrl    = cfg_active && cfg_addr_i[16];", "assign cfg_ctrl    = cfg_req_i && (!ack_q || (cfg_we_i && !cfg_wdata_i[0])) && cfg_addr_i[16];")]),
    "write_returns_the_old_word": ("CFG_RDATA", [(RD_PM, "if (used_q && (!cfg_we_i || (&cfg_wdata_i[2:0])))")]),
    "read_data_stays_after_the_ack": ("CFG_RDATA", [("rdata_d = '0;\n", "rdata_d = (ack_q && cfg_addr_i[4]) ? rdata_q : '0;\n")]),
    "control_register_reads_the_written_bits": ("CFG_RAZ_WI", [(CTRL_RD, CTRL_RD + "\n            rdata_d[1] = zero_q && cfg_wdata_i[1];")]),
    # Reset
    "fetch_lost_when_reset_follows": ("PM_RST_MID", [("assign pm_rvalid_o = rvalid_q;", "assign pm_rvalid_o = rvalid_q && rst_n;")]),
    "access_acknowledged_after_reset": ("PM_RST_MID", [(RST_ACK, "ack_q       <= used_q && cfg_we_i;")]),
    "request_in_a_reset_cycle_acknowledged": ("PM_RST_MID", [(RST_USED, "used_q      <= used_d && !cfg_we_i;")]),
    "zeroisation_continues_after_a_short_reset": ("PM_RST", [(RST_ZERO, "zero_q      <= zero_q && !after_rst_q;")]),
    "read_data_survives_reset": ("PM_RST", [(RST_RDATA, "rdata_q     <= ack_d ? rdata_d : '0;\n        end else begin")]),
}

# The zeroisation takes 1024 cycles. The proof fails for these versions too, but a trace
# that starts with a reset is out of its reach.
LONG = "wrong only after hundreds of cycles of the zeroisation"
SKIP = {"formal": dict.fromkeys((
    "last_row_not_zeroed",
    "row_512_zeroed_twice_and_row_513_never",
    "second_zeroisation_starts_at_row_1",
    "not_ready_in_the_cycle_after_zeroisation",
    "zeroisation_counts_as_waiting",
    "write_1_in_the_last_cycle_restarts",
    "status_reads_0_in_the_last_cycle",
    "write_lost_during_zeroisation_of_row_600",
    "read_during_zeroisation_lost",
), LONG)}

if __name__ == "__main__":
    main(MUTANTS, skip=SKIP)
