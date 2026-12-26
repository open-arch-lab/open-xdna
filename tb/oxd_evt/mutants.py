"""Faulty versions of oxd_evt, see scripts/mutate.py for the format and the usage."""

from mutate import main

TRUE = "evt_d[TRUE_EVENT]  = 1'b1;"
TIMER = "evt_d[TIMER_EVENT] = timer_q == trig_q && trig_q != '0;"
USER = "evt_d[USER_BASE + u] = cfg_wr && at_generate && user_evt == ID_W'(USER_BASE + u);"
SET = "sticky_d |= evt_q;"
W1C = "sticky_d[w*32+:32] = sticky_q[w*32+:32] & ~cfg_wdata_i;"
AT_W = "if (cfg_wr && at_status[w])"
SOFT = "assign timer_clear = (cfg_wr && at_control && cfg_wdata_i[TIMER_CONTROL_RESET_LSB])"
PICK = "pick_event((2**ID_W)'(evt_q), rst_evt_q);"
COUNT = "assign timer_d     = timer_clear ? '0 : timer_q + 64'd1;"
SHADOW = "if (cfg_rd && at_timer_low)"
HIGH = "cfg_rdata_d = timer_high_q;"
READ = "cfg_rdata_d = '0;\n        if (cfg_rd) begin"
STATUS = "cfg_rdata_d = sticky_q[w*32+:32];"
SHADOW_D = "timer_high_q <= timer_q[63:32];"
AT_CONTROL = "if (cfg_wr && at_control)\n"
AT_LOW = "if (cfg_wr && at_trig_low)\n"
AT_HIGH = "if (cfg_wr && at_trig_high)\n"

MUTANTS = {
    "event0_from_source": ("EVT_OUT", [("evt_d[NO_EVENT]    = 1'b0;", "evt_d[NO_EVENT]    = src_i[0];")]),
    "event1_from_source": ("EVT_OUT", [(TRUE, "evt_d[TRUE_EVENT]  = src_i[1];")]),
    "event3_from_source": ("EVT_OUT", [("evt_d[SYNC_EVENT]  = 1'b0;", "evt_d[SYNC_EVENT]  = src_i[3];")]),
    "timer_event_with_zero_value": ("EVT_OUT", [(TIMER, "evt_d[TIMER_EVENT] = timer_q == trig_q;")]),
    "timer_event_low_half_only": ("EVT_OUT", [(TIMER, "evt_d[TIMER_EVENT] = timer_q[31:0] == trig_q[31:0] && trig_q != '0;")]),
    "timer_event_needs_low_half": ("EVT_OUT", [(TIMER, "evt_d[TIMER_EVENT] = timer_q == trig_q && trig_q[31:0] != '0;")]),
    "timer_event_one_early": ("EVT_OUT", [(TIMER, "evt_d[TIMER_EVENT] = timer_d == trig_q && trig_q != '0;")]),
    "timer_event_uses_new_low_half": ("EVT_OUT", [(TIMER, "evt_d[TIMER_EVENT] = timer_q == {trig_q[63:32], (cfg_wr && at_trig_low) ? cfg_wdata_i : trig_q[31:0]} && trig_q != '0;")]),
    "timer_event_uses_new_high_half": ("EVT_OUT", [(TIMER, "evt_d[TIMER_EVENT] = timer_q == {(cfg_wr && at_trig_high) ? cfg_wdata_i : trig_q[63:32], trig_q[31:0]} && trig_q != '0;")]),
    "timer_event_lost_in_write_beat": ("EVT_OUT", [(TIMER, "evt_d[TIMER_EVENT] = timer_q == trig_q && trig_q != '0 && !(cfg_wr && (at_trig_low || at_trig_high));")]),
    "timer_event_lost_in_soft_clear": ("EVT_OUT", [(TIMER, "evt_d[TIMER_EVENT] = timer_q == trig_q && trig_q != '0 && !(cfg_wr && at_control && cfg_wdata_i[31]);")]),
    "timer_event_lost_in_event_clear": ("EVT_OUT", [(TIMER, "evt_d[TIMER_EVENT] = timer_q == trig_q && trig_q != '0 && !(rst_evt_q != '0 && !rst_evt_q[7] && evt_q[rst_evt_q[6:0]]);")]),
    "one_source_lost": ("EVT_OUT", [(TRUE, TRUE + "\n        evt_d[77]          = 1'b0;")]),
    "two_sources_exclude": ("EVT_OUT", [(TRUE, TRUE + "\n        evt_d[90]          = src_i[90] && !src_i[91];")]),
    "user_event_from_source": ("EVT_OUT", [(USER, USER.replace("= cfg_wr", "= src_i[USER_BASE + u] || cfg_wr"))]),
    "generate_ignores_top_bit": ("EVT_GEN", [(USER, USER.replace("user_evt == ID_W'(USER_BASE + u)", "user_evt[6:0] == 7'(USER_BASE + u)"))]),
    "generate_any_event": ("EVT_GEN", [(TRUE, TRUE + "\n        if (cfg_wr && at_generate && !user_evt[7])\n            evt_d[user_evt[6:0]] = 1'b1;")]),
    "generate_on_read": ("EVT_GEN", [(USER, USER.replace("cfg_wr", "cfg_active"))]),
    "clear_beats_set": ("EVT_STATUS", [(SET, "sticky_d |= evt_q & ~((cfg_wr && at_status[1]) ? NUM_EVT'({cfg_wdata_i, 32'b0}) : '0);")]),
    "set_one_early": ("EVT_STATUS", [(SET, "sticky_d |= evt_d;")]),
    "write_clears_whole_word": ("EVT_STATUS", [(W1C, "sticky_d[w*32+:32] = (cfg_wdata_i != '0) ? '0 : sticky_q[w*32+:32];")]),
    "write_zero_clears": ("EVT_STATUS", [(W1C, "sticky_d[w*32+:32] = sticky_q[w*32+:32] & cfg_wdata_i;")]),
    "last_word_not_clearable": ("EVT_STATUS", [(AT_W, "if (cfg_wr && at_status[w] && w != 3)")]),
    "status_cleared_one_late": ("EVT_STATUS", [(AT_W, "if (cfg_ack_q && cfg_req_i && cfg_we_i && at_status[w])")]),
    "read_clears": ("EVT_STATUS", [(AT_W, "if (cfg_active && at_status[w])")]),
    "sticky_set_in_reset": ("EVT_STATUS", [("sticky_q     <= '0;", "sticky_q     <= evt_q & ~NUM_EVT'(2);")]),
    "any_control_write_clears_timer": ("EVT_TIMER", [(SOFT, "assign timer_clear = (cfg_wr && at_control)")]),
    "clear_event_number_7_bits": ("EVT_TIMER", [(PICK, "pick_event((2**ID_W)'(evt_q), {1'b0, rst_evt_q[6:0]});")]),
    "clear_event_one_early": ("EVT_TIMER", [(PICK, "pick_event((2**ID_W)'(evt_d), rst_evt_q);")]),
    "clear_event_ignores_user": ("EVT_TIMER", [(PICK, "pick_event((2**ID_W)'(evt_q[USER_BASE-1:0]), rst_evt_q);")]),
    "clear_event_uses_new_number": ("EVT_TIMER", [(PICK, "pick_event((2**ID_W)'(evt_q), (cfg_wr && at_control) ? cfg_wdata_i[15:8] : rst_evt_q);")]),
    "clear_event_lost_in_write_beat": ("EVT_TIMER", [(PICK, "(pick_event((2**ID_W)'(evt_q), rst_evt_q) && !(cfg_wr && at_control));")]),
    "clear_loads_one": ("EVT_TIMER", [(COUNT, "assign timer_d     = timer_clear ? 64'd1 : timer_q + 64'd1;")]),
    "no_carry_into_high_half": ("EVT_TIMER", [(COUNT, "assign timer_d     = timer_clear ? '0 : {timer_q[63:32], timer_q[31:0] + 32'd1};")]),
    "carry_lost_at_bit_48": ("EVT_TIMER", [(COUNT, "assign timer_d     = timer_clear ? '0 : {timer_q[63:48], timer_q[47:0] + 48'd1};")]),
    "timer_saturates": ("EVT_TIMER", [(COUNT, "assign timer_d     = timer_clear ? '0 : (&timer_q) ? timer_q : timer_q + 64'd1;")]),
    "high_half_read_live": ("EVT_TIMER_RD", [(HIGH, "cfg_rdata_d = timer_q[63:32];")]),
    "shadow_updated_by_any_read": ("EVT_TIMER_RD", [(SHADOW, "if (cfg_rd)")]),
    "shadow_updated_by_write": ("EVT_TIMER_RD", [(SHADOW, "if (cfg_active && at_timer_low)")]),
    "shadow_takes_next_value": ("EVT_TIMER_RD", [("timer_high_q <= timer_q[63:32];", "timer_high_q <= timer_d[63:32];")]),
    "shadow_zero_in_clear_beat": ("EVT_TIMER_RD", [(SHADOW_D, "timer_high_q <= timer_clear ? '0 : timer_q[63:32];")]),
    "low_half_read_zero_in_clear_beat": ("EVT_TIMER_RD", [("cfg_rdata_d = timer_q[31:0];", "cfg_rdata_d = timer_clear ? '0 : timer_q[31:0];")]),
    "shadow_survives_reset": ("EVT_TIMER_RD", [("timer_high_q <= '0;", "timer_high_q <= timer_high_q;")]),
    "low_write_clears_high": ("EVT_REG", [("trig_q[31:0] <= cfg_wdata_i;", "trig_q <= 64'(cfg_wdata_i);")]),
    "low_half_written_one_late": ("EVT_REG", [(AT_LOW, "if (cfg_ack_q && cfg_req_i && cfg_we_i && at_trig_low)\n")]),
    "high_half_written_one_late": ("EVT_REG", [(AT_HIGH, "if (cfg_ack_q && cfg_req_i && cfg_we_i && at_trig_high)\n")]),
    "control_written_one_late": ("EVT_REG", [(AT_CONTROL, "if (cfg_ack_q && cfg_req_i && cfg_we_i && at_control)\n")]),
    "low_half_written_in_reset": ("EVT_REG", [("trig_q       <= '0;", "trig_q       <= (cfg_wr && at_trig_low) ? 64'(cfg_wdata_i) : '0;")]),
    "control_written_in_reset": ("EVT_REG", [("rst_evt_q    <= '0;", "rst_evt_q    <= (cfg_wr && at_control) ? cfg_wdata_i[15:8] : '0;")]),
    "reset_event_7_bits": ("EVT_REG", [("rst_evt_q <= cfg_wdata_i", "rst_evt_q <= 8'h7f & cfg_wdata_i")]),
    "control_reads_bit_31": ("EVT_REG", [(READ, READ + "\n            if (at_control)\n                cfg_rdata_d[31] = rst_evt_q[7];")]),
    "generate_reads_back": ("EVT_REG", [(READ, READ + "\n            if (at_generate)\n                cfg_rdata_d = 32'(evt_q[USER_BASE+:4]) | 32'd8;")]),
    "gap_address_aliases": ("EVT_REG", [("assign at_timer_low  = offset == 12'(TIMER_LOW_OFFSET);", "assign at_timer_low  = offset[8:0] == 9'(TIMER_LOW_OFFSET);")]),
    "address_high_bits_decoded": ("EVT_REG", [("assign cfg_wr     = cfg_active && cfg_we_i;", "assign cfg_wr     = cfg_active && cfg_we_i && !cfg_addr_i[19];")]),
    "status_read_includes_update": ("EVT_STATUS_RD", [(STATUS, "cfg_rdata_d = sticky_q[w*32+:32] | evt_q[w*32+:32];")]),
    "status_4_aliases_0": ("EVT_STATUS_RD", [(READ, READ + "\n            if (offset == 12'h210)\n                cfg_rdata_d = sticky_q[31:0];")]),
    "write_returns_data": ("CFG_RDATA", [(READ, READ.replace("if (cfg_rd)", "if (cfg_active)"))]),
    "second_access_not_accepted": ("CFG_ONCE", [("cfg_ack_q   <= cfg_active;", "cfg_ack_q   <= cfg_req_i;")]),
    "acknowledge_in_reset": ("CFG_ACK", [("cfg_ack_q   <= 1'b0;", "cfg_ack_q   <= cfg_active;")]),
}

# The proofs start from reset, so a counterexample would have to count to 2**32 first.
# Simulation presets the timer.
HIGH_HALF = "wrong only when the high half of the timer is not 0"
SKIP = {"formal": dict.fromkeys((
    "timer_event_needs_low_half", "no_carry_into_high_half", "carry_lost_at_bit_48",
    "timer_saturates", "high_half_read_live", "shadow_updated_by_any_read",
    "shadow_updated_by_write", "shadow_takes_next_value", "shadow_zero_in_clear_beat",
), HIGH_HALF)}

if __name__ == "__main__":
    main(MUTANTS, skip=SKIP)
