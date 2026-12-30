"""Faulty versions of ct_cfg, see scripts/mutate.py for the format and the usage."""

from mutate import main

ADVANCE = ".adv_i (pick)"
ARB_RESET = ".rst_n (rst_n)"
BUS_REQ = "bus_req_i && !ack_q[SRC_BUS]"
ACK = "done && src_q[i]"
RDATA = "ack_d[i] ? read_data : '0"
CAPTURE = "if (start)\n                t_acc_q <= acc;"


def change(rule, old, new):
    """Make a single replacement in the original design."""
    return rule, [(old, new)]


MUTANTS = {
    # Decode boundaries and the isolated control words.
    "dm_control_includes_the_following_word": change(
        "CFGM_MAP", "20'h16013", "20'h16017",
    ),
    "last_lock_register_word_is_unmapped": change(
        "CFGM_MAP", "20'h1F12F", "20'h1F12B",
    ),
    "dma_cfg_skips_its_first_word": change(
        "CFGM_MAP", "20'h1D200", "20'h1D204",
    ),
    "pm_control_is_one_word_late": change(
        "CFGM_MAP", "20'h36070, 20'h36073", "20'h36074, 20'h36077",
    ),
    "memory_events_alias_the_next_page": change(
        "CFGM_MAP", "20'h14FFF", "20'h15FFF",
    ),

    # Arbitration at handoff, during a wait, and after idle.
    "upper_half_miss_does_not_rotate": change(
        "CFGM_PICK", ADVANCE, ".adv_i (pick && !acc.addr[19])",
    ),
    "pointer_rotates_while_target_stalls": change(
        "CFGM_PICK", ADVANCE, ".adv_i (pick || (st_q == ST_WAIT && !(|t_ack_i)))",
    ),
    "idle_arbiter_forgets_priority": change(
        "CFGM_PICK", ARB_RESET, ".rst_n (rst_n && (any_req || st_q != ST_IDLE))",
    ),
    "source_ack_blocks_next_grant": change(
        "CFGM_PICK", "st_q == ST_IDLE && any_req", "st_q == ST_IDLE && any_req && !(|ack_q)",
    ),

    # Target address, payload and stability through the target acknowledge.
    "bus_byte_offset_reaches_target": change(
        "CFGM_REQ", "assign t_addr_o  = {t_acc_q.addr, 2'b00};",
        "assign t_addr_o[19:2] = t_acc_q.addr;\n"
        "    always_ff @(posedge clk) begin\n"
        "        if (!rst_n) t_addr_o[1:0] <= '0;\n"
        "        else if (start) t_addr_o[1:0] <= gnt[SRC_BUS] ? bus_addr_i[1:0] : '0;\n"
        "    end",
    ),
    "target_address_truncated_to_eighteen_bits": change(
        "CFGM_REQ", "{t_acc_q.addr, 2'b00}", "{2'b00, t_acc_q.addr[17:2], 2'b00}",
    ),
    "cp_read_discards_write_payload": change(
        "CFGM_REQ", "cp_addr_i[19:2], cp_wdata_i", "cp_addr_i[19:2], cp_we_i ? cp_wdata_i : '0",
    ),
    "stalled_write_data_follows_next_grant": change(
        "CFGM_REQ", CAPTURE,
        CAPTURE + "\n            else if (st_q == ST_WAIT && !done && t_acc_q.we)\n"
        "                t_acc_q.wdata <= acc.wdata;",
    ),
    "pm_read_request_pulses_for_one_cycle": change(
        "CFGM_REQ", "t_req_d = t_req_q;",
        "t_req_d = t_req_q;\n        if (!t_acc_q.we) t_req_d[T_PM] = 1'b0;",
    ),

    # Target return path and local completions.
    "last_target_read_lane_is_skipped": change(
        "CFGM_DONE", "t < NUM_T;", "t < NUM_T - 1;",
    ),
    "pending_write_masks_read_response": change(
        "CFGM_DONE", "t_req_q[t] && !t_acc_q.we", "t_req_q[t] && !acc.we",
    ),
    "waiter_steals_response_while_target_stalls": change(
        "CFGM_DONE", "if (pick)\n                src_q <= gnt;",
        "if (pick || (st_q == ST_WAIT && !done))\n                src_q <= gnt;",
    ),
    "unmapped_bus_read_waits_for_target": change(
        "CFGM_NONE", "start ? ST_WAIT : ST_NONE",
        "(start || (gnt[SRC_BUS] && !acc.we)) ? ST_WAIT : ST_NONE",
    ),
    "unmapped_write_ack_is_one_cycle_early": change(
        "CFGM_NONE", ACK, f"({ACK}) || (pick && !start && acc.we && gnt[i])",
    ),
    "next_mapped_request_suppresses_local_ack": change(
        "CFGM_NONE", "st_d = ST_IDLE;\n                done = 1'b1;",
        "st_d = ST_IDLE;\n                done = acc_target == '0;",
    ),
    "local_completion_acknowledges_all_waiters": change(
        "CFGM_ACK", ACK, f"({ACK}) || (st_q == ST_NONE && src_req[i])",
    ),
    "read_data_lingers_during_handoff": change(
        "CFGM_ACK", RDATA, "ack_d[i] ? read_data : (pick ? rdata_q[i] : '0)",
    ),
    "unmapped_cfg_access_reports_error": change(
        "CFGM_ERR", "assign cfg_err_o = 1'b0;",
        "always_ff @(posedge clk) cfg_err_o <= rst_n && st_q == ST_NONE && src_q[SRC_CFG];",
    ),
    "misaligned_cp_access_reports_error": change(
        "CFGM_ERR", "assign cp_err_o  = 1'b0;",
        "always_ff @(posedge clk) cp_err_o <= rst_n && ack_d[SRC_CP] && |cp_addr_i[1:0];",
    ),
    "unmapped_pick_overwrites_idle_payload": change(
        "CFGM_IDLE_OUT", CAPTURE, CAPTURE.replace("if (start)", "if (pick)"),
    ),
    "write_enable_clears_at_completion": change(
        "CFGM_IDLE_OUT", CAPTURE,
        CAPTURE + "\n            else if (done)\n                t_acc_q.we <= 1'b0;",
    ),

    # Exclusion, bounded waiting and side effects.
    "first_perf_word_also_selects_controller": change(
        "CFGM_ONE", "!in_range(acc_offset, 20'h31500", "!in_range(acc_offset, 20'h31504",
    ),
    "packet_register_also_selects_switch": change(
        "CFGM_ONE", "&& !in_range(acc_offset, 20'h3FF30, 20'h3FF33)", "",
    ),
    "writes_do_not_yield_priority": change(
        "CFGM_FAIR", ADVANCE, ".adv_i (pick && !acc.we)",
    ),
    "bus_starves_under_dual_config_traffic": change(
        "CFGM_FAIR", BUS_REQ, f"{BUS_REQ} && !(cfg_req_i && cp_req_i)",
    ),
    "bus_lock_window_read_is_reissued": change(
        "CFGM_ATOMIC", BUS_REQ,
        "bus_req_i && (!ack_q[SRC_BUS] || (!bus_we_i && bus_addr_i[19:14] == 6'h10))",
    ),
    "completed_write_keeps_target_requested": change(
        "CFGM_ATOMIC", "t_req_d = '0;", "t_req_d = t_acc_q.we ? t_req_q : '0;",
    ),

    # Reset on either side of the response registers.
    "completion_wins_over_reset": change(
        "CFGM_RST", "ack_q   <= '0;", "ack_q   <= ack_d;",
    ),
    "reset_hides_registered_cp_read": change(
        "CFGM_RST", "assign cp_rdata_o  = rdata_q[SRC_CP];",
        "assign cp_rdata_o  = rst_n ? rdata_q[SRC_CP] : '0;",
    ),
    "inflight_target_request_survives_reset": change(
        "CFGM_RST", "t_req_q <= '0;", "t_req_q <= st_q == ST_WAIT ? t_req_q : '0;",
    ),
    "reset_while_waiting_preserves_priority": change(
        "CFGM_RST", ARB_RESET, ".rst_n (rst_n || st_q == ST_WAIT)",
    ),

    # Shared configuration-port rules.
    "ack_stretches_across_handoff": change(
        "CFG_ACK", "ack_q   <= ack_d;", "ack_q   <= ack_d | (pick ? ack_q : '0);",
    ),
    "contended_cfg_write_loses_ack": change(
        "CFG_ACK", ACK,
        f"{ACK} && !(i == SRC_CFG && st_q == ST_WAIT && t_acc_q.we && cp_req_i)",
    ),
    "cp_accepts_its_acknowledged_request_again": change(
        "CFG_ONCE", "cp_req_i && !ack_q[SRC_CP]", "cp_req_i && !ack_q[SRC_CFG]",
    ),
    "identical_cfg_write_is_suppressed": change(
        "CFG_ONCE", "cfg_req_i && !ack_q[SRC_CFG]",
        "cfg_req_i && !ack_q[SRC_CFG] &&\n"
        "                              !(src_q[SRC_CFG] && cfg_we_i && src_acc[SRC_CFG] == t_acc_q)",
    ),
    "bus_write_echoes_payload_as_read_data": change(
        "CFG_RDATA", RDATA,
        "ack_d[i] ? ((i == SRC_BUS && st_q == ST_WAIT && t_acc_q.we) ? t_acc_q.wdata : read_data) : '0",
    ),
    "waiting_source_sees_another_read": change(
        "CFG_RDATA", RDATA, "(ack_d[i] || (done && src_req[i])) ? read_data : '0",
    ),
    "unmapped_read_leaks_previous_write": change(
        "CFG_RAZ_WI", "read_data = '0;",
        "read_data = (st_q == ST_NONE && t_acc_q.we) ? t_acc_q.wdata : '0;",
    ),
    "cfg_write_to_upper_half_aliases_lower_half": change(
        "CFG_RAZ_WI", "cfg_addr_i[19:2], cfg_wdata_i",
        "(cfg_we_i ? {1'b0, cfg_addr_i[18:2]} : cfg_addr_i[19:2]), cfg_wdata_i",
    ),
}

if __name__ == "__main__":
    main(MUTANTS)
