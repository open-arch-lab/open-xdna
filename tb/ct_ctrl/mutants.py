"""Faulty versions of ct_ctrl, see scripts/mutate.py for the format and the usage."""

from mutate import main


def fault(rule, old, new):
    """Make one independent edit to the original design."""
    return rule, [(old, new)]


RUN = "phase_q == PH_RUN && enable_q && started_q &&"
ENTER_RESET = "if (idle_i == '1 && quiesced_q) phase_d = PH_RESET;"
RESET_OUTPUTS = "assign {quiesce_o, core_rst_n_o} = phase_q;"
START = "phase_q == PH_RUN && enable_q && !started_q && !reset_q"
READY = "refetch_q == '0 && !link_wait && d_pkt_i.valid && !sys_i.err"
ISSUE = "running && !drain_q && issue_ready && !stalled"
STEP = "running && (drain_q ? !drain_full : issue_ready) && !stalled"
SEQUENCE = "seq_q + 4'(iss)"
LINK = "we:   link_q[LINK_STAGE] && link_valid_i"
JUMP = "br_leaves || (refetch_q[0] && e1_open_slot)"
REFETCH = "step && (ls_we || le_we || lc_we)"
COMMAND_COUNT = "cmd_lc_q    <= lc_after;"
ERROR = "running && !drain_q && refetch_q == '0 && d_pkt_i.valid && sys_i.err"
COUNT_TAIL = "if (iss) begin\n            if (done_cnt_q"
DRAIN_COUNT = "drain_cnt_q + 4'(step && drain_q)"
HALT = "running && drain_full && idle_i == '1"
STALL_OUT = "assign core_stall_d = running && stalled;"
REQUEST = "cfg_req_i && !cfg_ack_q"
ACK = "assign cfg_ack_d = cfg_active;"


MUTANTS = {
    # Run state and reset sequencing
    "reset_request_stops_the_last_run_cycle": fault(
        "CTRL_RUN", RUN, RUN + " !reset_q &&"),
    "error_halt_still_counts_as_running": fault(
        "CTRL_RUN", "!core_done_q && !core_error_halt_q", "!core_done_q"),
    "reset_counter_wraps_while_software_waits": fault(
        "CTRL_PHASE", "rst_cnt_q == RST_CNT_LAST ? rst_cnt_q : rst_cnt_q + 1'b1",
        "rst_cnt_q + 1'b1"),
    "first_quiesce_cycle_can_finish": fault(
        "CTRL_PHASE", "quiesced_q   <= phase_q == PH_QUIESCE;",
        "quiesced_q   <= phase_d == PH_QUIESCE;"),
    "quiesce_ignores_pending_pbus": fault(
        "CTRL_PHASE", ENTER_RESET, ENTER_RESET.replace("idle_i", "idle_i[3:0]")),
    "quiesce_asserts_before_leaving_run": fault(
        "CTRL_RST_OUT", RESET_OUTPUTS,
        "assign {quiesce_o, core_rst_n_o} = {phase_q[1] || reset_q, phase_q[0]};"),
    "reset_asserts_while_waiting_for_idle": fault(
        "CTRL_RST_OUT", RESET_OUTPUTS,
        "assign {quiesce_o, core_rst_n_o} = {phase_q[1], phase_q[0] && !quiesced_q};"),
    "clearing_reset_cancels_quiesce": fault(
        "CTRL_SOFT_RST", ENTER_RESET, "if (!reset_q) phase_d = PH_RUN; else " + ENTER_RESET),
    "paused_core_ignores_soft_reset": fault(
        "CTRL_SOFT_RST", "if (reset_q) phase_d = PH_QUIESCE;",
        "if (reset_q && enable_q) phase_d = PH_QUIESCE;"),
    "start_uses_pending_enable_write": fault(
        "CTRL_START", START, START.replace("enable_q", "enable_d")),
    "stall_delays_start_command": fault(
        "CTRL_START", START, START + " && stall_i == '0"),
    "resume_restarts_fetch": fault(
        "CTRL_PAUSE", "started_q || start", "(started_q && enable_q) || start"),
    "pause_does_not_freeze_drain": fault(
        "CTRL_PAUSE", RUN, RUN.replace("enable_q", "(enable_q || drain_q)")),

    # Issue, advance and sequence numbers
    "issue_resumes_on_the_flush_cycle": fault(
        "CTRL_ISS", READY, READY.replace("refetch_q == '0", "!refetch_q[0]")),
    "error_in_done_tail_can_issue": fault(
        "CTRL_ISS", READY, READY.replace("!sys_i.err", "(!sys_i.err || done_cnt_q != '0)")),
    "first_cycle_after_stall_loses_issue": fault(
        "CTRL_ISS", READY, READY + " && !core_stall_q"),
    "drain_requires_a_frontend_packet": fault(
        "CTRL_STEP", STEP, STEP.replace("!drain_full", "(!drain_full && d_pkt_i.valid)")),
    "valid_packet_reopens_full_drain": fault(
        "CTRL_STEP", STEP, STEP.replace("drain_q ? !drain_full : issue_ready",
                                       "(drain_q && !drain_full) || issue_ready")),
    "drain_ignores_stall": fault(
        "CTRL_STEP", STEP, STEP.replace("!stalled", "(drain_q || !stalled)")),
    "bubble_advances_the_done_tail": fault(
        "CTRL_BUBBLE", STEP,
        STEP.replace("issue_ready", "(issue_ready || (!d_pkt_i.valid && done_cnt_q != '0))")),
    "bubble_discards_e1": fault(
        "CTRL_BUBBLE", "e1_valid_d = e1_valid_q;", "e1_valid_d = e1_valid_q && d_pkt_i.valid;"),
    "sequence_saturates_at_fifteen": fault(
        "CTRL_SEQ", SEQUENCE, "(&seq_q) ? seq_q : " + SEQUENCE),
    "sequence_counts_drain_bubbles": fault(
        "CTRL_SEQ", SEQUENCE, "seq_q + 4'(step)"),

    # Branches, delay slots and link writes
    "zero_test_uses_pointer_width": fault(
        "CTRL_BR_COND", "e1_valid_q && a_i == '0", "e1_valid_q && a_i[19:0] == '0"),
    "nonzero_test_rejects_negative_values": fault(
        "CTRL_BR_COND", "e1_valid_q && a_i != '0", "e1_valid_q && $signed(a_i) > 0"),
    "indirect_target_wraps_at_pm_size": fault(
        "CTRL_BR_TARGET", "target_d = bp_i;", "target_d = bp_i & 20'h03fff;"),
    "return_prefers_an_old_fetch_link": fault(
        "CTRL_BR_TARGET", "target_d = lr_i;", "target_d = link_valid_i ? link_pc_i : lr_i;"),
    "loop_write_suppresses_initial_jump": fault(
        "CTRL_JUMP", JUMP, JUMP.replace("br_leaves", "(br_leaves && !lc_we)")),
    "call_counts_the_first_slot_twice": fault(
        "CTRL_JUMP", "DELAY_SLOTS - 3'd1;", "DELAY_SLOTS - (e1_q.br.link ? 3'd2 : 3'd1);"),
    "jump_restarts_the_loop_count": fault(
        "CTRL_JUMP", COMMAND_COUNT, "cmd_lc_q    <= br_leaves ? 32'd1 : lc_after;"),
    "paused_call_withholds_link_write": fault(
        "CTRL_LINK", LINK, LINK + " && enable_q"),
    "valid_link_is_discarded_in_drain": fault(
        "CTRL_LINK", LINK, LINK + " && !drain_q"),
    "return_address_loses_upper_pm_bits": fault(
        "CTRL_LINK", "{12'b0, link_pc_i}", "{12'b0, link_pc_i & 20'h03fff}"),
    "fourth_slot_is_mistaken_for_a_ready_link": fault(
        "CTRL_LINK_HOLD", "link_q[LINK_STAGE] && !link_valid_i",
        "link_q[LINK_STAGE] && !link_valid_i && !d_pkt_i.valid"),
    "drain_waits_for_missing_link": fault(
        "CTRL_LINK_HOLD", STEP, STEP.replace("!drain_full", "(!drain_full && !link_wait)")),

    # Loop updates and the two-cycle refetch window
    "mova_loop_count_is_ignored": fault(
        "CTRL_ZOL_WR", "lc_we     = 1'b1;", "lc_we     = p != 1;"),
    "loop_start_shadows_parallel_count": fault(
        "CTRL_ZOL_WR", "if (step && lc_we)", "if (step && lc_we && !ls_we)"),
    "loop_start_loses_upper_address_bits": fault(
        "CTRL_ZOL_WR", "wr_val.ls = wr_i[p].data[19:0];", "wr_val.ls = 20'(wr_i[p].data[13:0]);"),
    "zero_loop_count_fails_to_wrap": fault(
        "CTRL_ZOL_DEC", "zol_q.lc != 32'd1", "zol_q.lc > 32'd1"),
    "last_issued_loop_end_skips_decrement": fault(
        "CTRL_ZOL_DEC", "else if (step && loops_back)", "else if (iss && loops_back)"),
    "loop_end_compare_aliases_pm_banks": fault(
        "CTRL_ZOL_DEC", "e1_pc_q == zol_q.le", "e1_pc_q[13:0] == zol_q.le[13:0]"),
    "fifth_slot_refetch_falls_through": fault(
        "CTRL_ZOL_REFETCH", "cmd_pc_d = target_q;", "cmd_pc_d = e1_pc_q + 20'(e1_q.len);"),
    "refetch_counts_the_resident_slot_again": fault(
        "CTRL_ZOL_REFETCH", "DELAY_SLOTS - e1_slot_q :", "DELAY_SLOTS - e1_slot_q + 3'd1 :"),
    "refetch_misses_successor_decrement": fault(
        "CTRL_ZOL_REFETCH", COMMAND_COUNT, "cmd_lc_q    <= zol_q.lc;"),
    "refetch_forwards_successors_own_count": fault(
        "CTRL_ZOL_REFETCH", COMMAND_COUNT,
        "cmd_lc_q    <= refetch_q[0] && lc_we ? wr_val.lc : lc_after;"),
    "last_draining_write_skips_refetch": fault(
        "CTRL_ZOL_REFETCH", REFETCH, REFETCH.replace("step", "iss")),
    "untaken_branch_numbers_its_successors": fault(
        "CTRL_ZOL_REFETCH", "if (br_leaves)\n                e1_slot_d",
        "if (e1_valid_q && e1_q.br.kind != CT_BR_NONE)\n                e1_slot_d"),
    "stall_repeats_a_flush": fault(
        "CTRL_CMD_IDLE", "start || refetch_q[0];", "start || refetch_q[0] || (flush_q && stalled);"),
    "draining_branch_commands_a_jump": fault(
        "CTRL_CMD_IDLE", "br_leaves = iss && br_taken", "br_leaves = e1_leaves && br_taken"),

    # Stop, drain and halt
    "second_done_reloads_the_tail": fault(
        "CTRL_DONE", "if (done_cnt_q != '0)", "if (done_cnt_q != '0 && !sys_i.done)"),
    "tail_counts_unstalled_fetch_bubbles": fault(
        "CTRL_DONE", COUNT_TAIL,
        COUNT_TAIL.replace("(iss)", "(iss || (running && !stalled && done_cnt_q != '0))")),
    "stalled_fourth_packet_starts_drain": fault(
        "CTRL_DONE", "iss && done_cnt_q == 3'd1", "d_pkt_i.valid && !sys_i.err && done_cnt_q == 3'd1"),
    "stall_defers_decode_error": fault(
        "CTRL_ERR", ERROR, ERROR + " && !stalled"),
    "link_wait_masks_decode_error": fault(
        "CTRL_ERR", ERROR, ERROR + " && !link_wait"),
    "wrong_path_error_taken_on_flush": fault(
        "CTRL_ERR", ERROR, ERROR.replace("refetch_q == '0", "!refetch_q[0]")),
    "pending_done_overrides_error_cause": fault(
        "CTRL_ERR", "cause_err_q || err_found", "cause_err_q || (err_found && done_cnt_q == '0)"),
    "stalled_drain_consumes_a_step": fault(
        "CTRL_DRAIN", DRAIN_COUNT, "drain_cnt_q + 4'(running && drain_q && !drain_full)"),
    "fourth_tail_issue_counts_as_empty": fault(
        "CTRL_DRAIN", DRAIN_COUNT, "drain_cnt_q + 4'(step && drain_d)"),
    "halt_ignores_busy_lock_queue": fault(
        "CTRL_HALT", HALT, HALT.replace("idle_i == '1", "(idle_i | 5'b00010) == '1")),
    "pause_cannot_block_final_halt": fault(
        "CTRL_HALT", HALT, HALT.replace("running", "phase_q == PH_RUN")),
    "disable_clears_completed_done": fault(
        "CTRL_HALT", "core_done_q || (halt && !cause_err_q)",
        "(core_done_q && enable_q) || (halt && !cause_err_q)"),

    # Registered events and status
    "full_lock_queue_is_not_a_long_wait": fault(
        "CTRL_LONG_WAIT", "stall_i.mcd || stall_i.lockq || stall_i.pbus", "stall_i.mcd || stall_i.pbus"),
    "vector_busy_sets_long_wait": fault(
        "CTRL_LONG_WAIT", "stall_i.lockq || stall_i.pbus;", "stall_i.lockq || stall_i.pbus || stall_i.vec;"),
    "full_lock_queue_reports_an_acquire_stall": fault(
        "CTRL_EVT_STALL", "cevt_d.stall_lock = stall_i.lock != '0;",
        "cevt_d.stall_lock = stall_i.lock != '0 || stall_i.lockq;"),
    "memory_stall_hides_stream_stall": fault(
        "CTRL_EVT_STALL", "cevt_d.stall_strm = stall_i.ss || stall_i.ms;",
        "cevt_d.stall_strm = !cevt_d.stall_mem && (stall_i.ss || stall_i.ms);"),
    "halt_clears_active_one_cycle_early": fault(
        "CTRL_EVT_RUN", "cevt_d.active   = running;", "cevt_d.active   = running && !halt;"),
    "pause_write_reports_disabled_early": fault(
        "CTRL_EVT_RUN", "cevt_d.disabled = !running;", "cevt_d.disabled = !running || !enable_d;"),
    "last_packet_loses_its_events_in_drain": fault(
        "CTRL_EVT_PKT", "if (e1_leaves) begin", "if (iss && e1_valid_q) begin"),
    "first_address_outside_pm_is_in_range": fault(
        "CTRL_EVT_PKT", "e1_pc_q[19:PM_ADDR_W] != '0", "e1_pc_q > (20'd1 << PM_ADDR_W)"),
    "adjacent_identical_events_merge": fault(
        "CTRL_EVT_PKT", "cevt_d.instr  = e1_q.evt;", "cevt_d.instr  = e1_q.evt & ~cevt_q.instr;"),
    "link_wait_is_reported_as_a_stall": fault(
        "CTRL_STALL_OUT", STALL_OUT, STALL_OUT.replace("&& stalled", "&& (stalled || link_wait)")),
    "drain_suppresses_stall_report": fault(
        "CTRL_STALL_OUT", STALL_OUT, STALL_OUT.replace("running", "running && !drain_q")),
    "soft_reset_drops_pbus_enable": fault(
        "CTRL_EN_OUT", "pbus_en_q    <= pbus_en_d;",
        "pbus_en_q    <= pbus_en_d && !(phase_q == PH_QUIESCE && phase_d == PH_RESET);"),
    "done_masks_enable_output": fault(
        "CTRL_EN_OUT", "core_enable_o     = enable_q;", "core_enable_o     = enable_q && !core_done_q;"),

    # Read snapshots and configuration protocol
    "pc_read_includes_current_issue": fault(
        "CTRL_CFG_LAT", "CORE_PC_PC_LSB] = e1_pc_q;", "CORE_PC_PC_LSB] = iss ? d_pkt_i.pc : e1_pc_q;"),
    "count_read_includes_same_cycle_writeback": fault(
        "CTRL_CFG_LAT", "CORE_LC_LC_LSB] = zol_q.lc;", "CORE_LC_LC_LSB] = zol_d.lc;"),
    "status_reset_follows_software_request": fault(
        "CTRL_CFG_VAL", "CORE_STATUS_RESET_LSB]            = phase_q != PH_RUN;",
        "CORE_STATUS_RESET_LSB]            = reset_q;"),
    "inactive_status_hides_memory_stalls": fault(
        "CTRL_CFG_VAL", "CORE_STATUS_MEM_STALL_LSB]   = stall_i.mem;",
        "CORE_STATUS_MEM_STALL_LSB]   = running ? stall_i.mem : '0;"),
    "pc_read_forgets_last_packet_during_drain": fault(
        "CTRL_CFG_VAL", "CORE_PC_PC_LSB] = e1_pc_q;", "CORE_PC_PC_LSB] = e1_valid_q ? e1_pc_q : '0;"),
    "quiesce_blocks_configuration_ack": fault(
        "CFG_ACK", ACK, "assign cfg_ack_d = cfg_active && phase_q != PH_QUIESCE;"),
    "unmapped_page_writes_never_complete": fault(
        "CFG_ACK", ACK, "assign cfg_ack_d = cfg_active && !(cfg_we_i && cfg_addr_i[15:12] == 4'h0);"),
    "pbus_write_is_accepted_again_on_ack": fault(
        "CFG_ONCE", REQUEST,
        "cfg_req_i && (!cfg_ack_q || (cfg_we_i && cfg_addr_i == 20'(CORE_PROCESSOR_BUS_OFFSET)))"),
    "nonzero_read_response_retriggers_access": fault(
        "CFG_ONCE", REQUEST, "cfg_req_i && (!cfg_ack_q || cfg_rdata_q != '0)"),
    "read_data_lingers_after_ack": fault(
        "CFG_RDATA", "cfg_rdata_d = '0;", "cfg_rdata_d = cfg_ack_q ? cfg_rdata_q : '0;"),
    "pbus_write_echoes_the_old_value": fault(
        "CFG_RDATA", "if (cfg_rd) begin",
        "if (cfg_rd || (cfg_wr && cfg_addr_i == 20'(CORE_PROCESSOR_BUS_OFFSET))) begin"),
    "unmapped_write_aliases_control": fault(
        "CFG_RAZ_WI", "if (cfg_wr) begin\n            case (cfg_addr_i)",
        "if (cfg_wr) begin\n            case (cfg_addr_i & 20'hfff7f)"),
    "queue_stall_leaks_into_reserved_status_bit": fault(
        "CFG_RAZ_WI", "status = '0;", "status = '0;\n        status[11] = stall_i.lockq;"),

    # Reset scope and combinational dependencies
    "tile_reset_acknowledges_a_cancelled_request": fault(
        "CTRL_RST", "cfg_ack_q    <= 1'b0;", "cfg_ack_q    <= cfg_req_i;"),
    "long_wait_samples_stalls_during_tile_reset": fault(
        "CTRL_RST", "long_wait_q  <= 1'b0;", "long_wait_q  <= long_wait_d;"),
    "sequence_survives_soft_reset": fault(
        "CTRL_CORE_RST", "seq_q             <= '0;", "seq_q             <= rst_n ? seq_q : '0;"),
    "done_survives_first_core_reset_cycle": fault(
        "CTRL_CORE_RST", "core_done_q       <= 1'b0;",
        "core_done_q       <= rst_n && phase_q == PH_QUIESCE && core_done_q;"),
    "tile_reset_combinationally_blocks_step": fault(
        "CTRL_COMB", STEP, STEP + " && rst_n"),
    "stall_combinationally_masks_ready_link": fault(
        "CTRL_COMB", LINK, LINK + " && !stalled"),

    # Pipeline conventions
    "call_advances_while_pipeline_is_frozen": fault(
        "PIPE_STEP", "link_d     = link_q;", "link_d     = {link_q[3:2], 1'b0};"),
    "held_slot_loses_its_number": fault(
        "PIPE_STEP", "e1_slot_d = e1_slot_q;", "e1_slot_d = '0;"),
    "vector_stall_allows_issue_without_step": fault(
        "PIPE_ISS", ISSUE, ISSUE.replace("!stalled", "(!stalled || stall_i == 15'd1)")),
    "full_drain_issues_without_step": fault(
        "PIPE_ISS", ISSUE, ISSUE.replace("!drain_q", "(!drain_q || drain_full)")),
    "issue_tags_repeat_after_eight_packets": fault(
        "PIPE_SEQ", SEQUENCE, "{1'b0, seq_q[2:0] + 3'(iss)}"),
    "pause_restarts_issue_numbering": fault(
        "PIPE_SEQ", SEQUENCE, "enable_q ? seq_q + 4'(iss) : '0"),
    "stalled_decode_overwrites_e1_controls": fault(
        "PIPE_CTL", "if (iss)\n            e1_q", "if (d_pkt_i.valid)\n            e1_q"),
    "unissued_done_arms_the_tail_counter": fault(
        "PIPE_CTL", COUNT_TAIL,
        COUNT_TAIL.replace("(iss)", "(iss || (running && d_pkt_i.valid && sys_i.done && done_cnt_q == '0))")),
    "drain_replays_the_last_real_event": fault(
        "PIPE_EMPTY", "e1_valid_d = iss;", "e1_valid_d = d_pkt_i.valid;"),
    "empty_packets_repeat_the_loop_decrement": fault(
        "PIPE_EMPTY", "loops_back = e1_valid_q && e1_pc_q", "loops_back = e1_pc_q"),
    "loop_start_writes_while_stalled": fault(
        "PIPE_WB", "if (step && ls_we)", "if (running && ls_we)"),
    "paused_count_write_commits_early": fault(
        "PIPE_WB", "if (step && lc_we)", "if ((step || (started_q && !enable_q)) && lc_we)"),
    "return_forwards_same_packet_lr_write": fault(
        "PIPE_RBW", "target_d = lr_i;",
        "target_d = (wr_i[2].we && wr_i[2].dst.cls == CT_RC_SPC && wr_i[2].dst.idx == SPC_LR) "
        "? wr_i[2].data[19:0] : lr_i;"),
    "indirect_jump_forwards_same_packet_pointer_write": fault(
        "PIPE_RBW", "target_d = bp_i;",
        "target_d = (wr_i[1].we && wr_i[1].dst.cls == CT_RC_P) ? wr_i[1].data[19:0] : bp_i;"),
    "vector_busy_does_not_freeze_pipeline": fault(
        "PIPE_STALL", "stalled    = stall_i != '0;", "stalled    = (stall_i & 15'h7ffe) != '0;"),
    "full_lock_queue_does_not_freeze_pipeline": fault(
        "PIPE_STALL", "stalled    = stall_i != '0;", "stalled    = (stall_i & 15'h7ffb) != '0;"),
    "last_issue_address_survives_core_reset": fault(
        "PIPE_RST", "e1_pc_q           <= '0;", "e1_pc_q           <= rst_n ? e1_pc_q : '0;"),
    "loop_bounds_survive_core_reset": fault(
        "PIPE_RST", "zol_q             <= '{lc: 32'd1, default: '0};",
        "zol_q             <= '{lc: 32'd1, ls: rst_n ? zol_q.ls : '0, le: rst_n ? zol_q.le : '0};"),
    "enabled_core_keeps_issuing_in_quiesce": fault(
        "PIPE_QUIESCE", RUN, RUN.replace("phase_q == PH_RUN", "phase_q != PH_RESET")),
    "drain_keeps_advancing_in_quiesce": fault(
        "PIPE_QUIESCE", STEP, STEP.replace("running &&", "(running || (phase_q == PH_QUIESCE && drain_q)) &&")),
}

if __name__ == "__main__":
    main(MUTANTS)
