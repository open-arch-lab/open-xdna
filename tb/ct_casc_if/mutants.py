"""Faulty versions of ct_casc_if, see scripts/mutate.py for the format and the usage."""

from mutate import main

NORTH = "assign casc_n_ready_o = rx_ready && !rx_west_q;"
WEST = "assign casc_w_ready_o = rx_ready && rx_west_q;"
RX_VALID = "rx_west_q ? casc_w_valid_i : casc_n_valid_i"
RX_DATA = "rx_west_q ? casc_w_data_i : casc_n_data_i"
REQUEST = "assign rd_request = rd_want != '0 && !quiesce_q && rst_n;"
WAIT = "rd_wait_q <= rd_wait_d;"
READ_STALL = "assign stall_scd_o = rd_wait_q[WB_STAGE];"
WRITE_STALL = "assign stall_mcd_o = tx_valid && !(tx_east_q ? casc_e_ready_i : casc_s_ready_i);"
WRITE_NEXT = "pipe_i.step ? pipe_i.iss && mcd_i : stall_mcd_o"
SOUTH = "assign casc_s_valid_o = tx_valid && !tx_east_q;"
EAST = "assign casc_e_valid_o = tx_valid && tx_east_q;"
ACTIVE = "assign cfg_active  = cfg_req_i && !cfg_ack_q;"
WRITE_CFG = "if (cfg_active && cfg_we_i && sel_control) begin"

# Each entry names its primary rule. Comments identify overlapping contracts.
MUTANTS = {
    # Receive selection and acceptance
    "north_reopens_on_the_full_pop": ("CASC_RX_SEL", [
        (NORTH, NORTH.replace("rx_ready", "(rx_ready || rx_take)")),
    ]),
    "west_pauses_on_config_ack": ("CASC_RX_SEL", [
        (WEST, WEST.replace(";", " && !cfg_ack_q;")),
    ]),
    "north_data_wins_when_both_inputs_offer": ("CASC_RX_PUSH", [
        (RX_DATA, RX_DATA.replace("rx_west_q", "rx_west_q && !casc_n_valid_i")),
    ]),
    "empty_read_drops_the_arriving_word": ("CASC_RX_PUSH", [
        (RX_VALID, f"({RX_VALID}) && !(rd_request && !rx_valid)"),
    ]),
    "north_cannot_refill_during_a_pop": ("CASC_RATE", [
        (NORTH, NORTH.replace(";", " && !rx_take;")),
    ]),
    "completed_e6_read_blocks_the_next_take": ("CASC_RATE", [
        (REQUEST, REQUEST.replace(";", " && !(rd_valid_q[6] && !rd_wait_q[6]);")),
    ]),

    # Read enable and arbitration
    "disabled_read_consumes_a_buffered_word": ("CASC_RD_EN", [
        ("rd_wait_q[TAKE_STAGE] && scd_en_i", "rd_wait_q[TAKE_STAGE] && (scd_en_i || rx_valid)"),
    ]),
    "e6_disable_cancels_the_e5_sample": ("CASC_RD_EN", [
        ("rd_en_q[WB_STAGE-1:TAKE_STAGE+1], scd_en_i",
         "rd_en_q[WB_STAGE-1:TAKE_STAGE+1] && scd_en_i, scd_en_i"),
    ]),
    "youngest_waiter_takes_first": ("CASC_RD_POP", [
        ("s = TAKE_STAGE; s <= WB_STAGE; s++", "s = WB_STAGE; s >= TAKE_STAGE; s--"),
    ]),
    "one_word_completes_all_waiters": ("CASC_RD_POP", [
        ("rd_left    = rd_want;\n                rd_left[s]", "rd_left[s]"),
    ]),
    # PIPE_ONCE
    "frozen_read_forgets_its_take": ("CASC_RD_POP", [
        (WAIT, f"if (pipe_i.step) {WAIT}"),
    ]),

    # E7 completion and writeback. Both stall faults also test PIPE_STALL.
    "read_releases_on_the_take_cycle": ("CASC_RD_STALL", [
        (READ_STALL, READ_STALL.replace(";", " && !rx_valid;")),
    ]),
    # PIPE_STALL_PATH. Count issued packets instead of advances including bubbles.
    "draining_read_cannot_stall_before_seven_issues": ("CASC_RD_STALL", [
        (READ_STALL, READ_STALL.replace(";", " && pipe_i.seq >= 4'(WB_STAGE);")),
    ]),
    "upper_move_also_writes_the_lower_half": ("CASC_RD_WB", [
        ("vwr_o.data[2*CASC_W-1:CASC_W] = result;", "vwr_o.data = {2{result}};"),
    ]),
    "waiting_read_loses_write_enable": ("CASC_RD_WB", [
        ("vwr_o.we   = rd_valid_q[WB_STAGE];", "vwr_o.we   = rd_valid_q[WB_STAGE] && !stall_scd_o;"),
    ]),
    # Both frozen-stage faults also test PIPE_WB and CASC_RD_WB.
    "held_writeback_retires_its_word": ("PIPE_STEP", [
        (".out_ready_i(pipe_i.step && wb_word)", ".out_ready_i(wb_word)"),
    ]),
    "take_advances_frozen_read_metadata": ("PIPE_STEP", [
        ("if (pipe_i.step) begin\n            rd_ctl_q",
         "if (pipe_i.step || rx_take) begin\n            rd_ctl_q"),
    ]),

    # PIPE_EMPTY, PIPE_NO_SPEC, PIPE_STEP
    "drain_bubble_issues_a_read": ("PIPE_CTL", [
        ("pipe_i.iss && scd_i.valid", "scd_i.valid"),
    ]),
    "drain_bubble_issues_a_write": ("PIPE_CTL", [
        (WRITE_NEXT, WRITE_NEXT.replace("pipe_i.iss && ", "")),
    ]),

    # E1 write completion. Both faults exercise PIPE_ONCE and HS_ORDER.
    "read_stall_replays_a_sent_write": ("CASC_WR", [
        (WRITE_NEXT, WRITE_NEXT + " || (stall_scd_o && tx_valid)"),
    ]),
    "back_to_back_writes_lose_the_second": ("CASC_WR", [
        (WRITE_NEXT, WRITE_NEXT.replace("&& mcd_i", "&& mcd_i && !mcd_wait_q")),
    ]),
    "west_input_also_enables_east_output": ("CASC_TX_SEL", [
        (EAST, EAST.replace("&& tx_east_q", "&& (tx_east_q || rx_west_q)")),
    ]),
    "ack_cycle_routes_south_from_readback": ("CASC_TX_SEL", [
        (SOUTH, SOUTH.replace("!tx_east_q", "!(cfg_ack_q ? cfg_rdata_q[1] : tx_east_q)")),
    ]),
    # Both write stall faults also test PIPE_STALL.
    "unselected_ready_releases_the_write": ("CASC_WR_STALL", [
        (WRITE_STALL, WRITE_STALL.replace("tx_east_q ? casc_e_ready_i : ", "casc_e_ready_i || ")),
    ]),
    # PIPE_STALL_PATH. Mistake sequence number zero for an empty pipeline.
    "sequence_wrap_hides_a_blocked_write": ("CASC_WR_STALL", [
        (WRITE_STALL, WRITE_STALL.replace(";", " && pipe_i.seq != '0;")),
    ]),
    "disabled_write_stalls_on_backpressure": ("CASC_WR_OFF", [
        (WRITE_STALL, WRITE_STALL.replace("tx_valid", "mcd_wait_q")),
    ]),
    "held_disabled_write_stays_pending": ("CASC_WR_OFF", [
        (WRITE_NEXT, WRITE_NEXT + " || (mcd_wait_q && !mcd_en_i)"),
    ]),

    # HS_NO_WAIT and HS_HOLD. Quiesce or a change on the other ready can drop valid.
    "south_waits_for_ready_during_quiesce": ("CASC_COMB", [
        (SOUTH, SOUTH.replace(";", " && (!quiesce_i || casc_s_ready_i);")),
    ]),
    "east_waits_for_either_ready": ("CASC_COMB", [
        (EAST, EAST.replace(";", " && (casc_s_ready_i || casc_e_ready_i);")),
    ]),

    # PIPE_QUIESCE covers the late E7 take and the outstanding south write above.
    "quiesce_cancels_the_last_allowed_take": ("CASC_QUIESCE", [
        (REQUEST, REQUEST.replace("!quiesce_q", "!quiesce_q && !quiesce_i")),
    ]),
    "e7_keeps_taking_after_quiesce": ("CASC_QUIESCE", [
        (REQUEST, REQUEST.replace("!quiesce_q", "(!quiesce_q || rd_wait_q[WB_STAGE])")),
    ]),
    # PIPE_IDLE
    "idle_ignores_reads_about_to_enter_e5": ("CASC_IDLE", [
        ("rd_valid_q[TAKE_STAGE-1:1]", "rd_valid_q[TAKE_STAGE-2:1]"),
    ]),
    "quiesce_hides_an_unfinished_write": ("CASC_IDLE", [
        ("assign idle_o = !mcd_wait_q", "assign idle_o = (!mcd_wait_q || quiesce_q)"),
    ]),

    # PIPE_RST covers both clearing core state and preserving tile state.
    "core_reset_leaves_a_waiting_read": ("CASC_RST", [
        ("rd_wait_q  <= '0;", "rd_wait_q  <= tile_rst_n ? rd_wait_q : '0;"),
    ]),
    "core_reset_leaves_the_writeback_valid": ("CASC_RST", [
        ("rd_valid_q <= '0;", "rd_valid_q <= {tile_rst_n && rd_valid_q[WB_STAGE], 6'b0};"),
    ]),
    "core_reset_flushes_received_words": ("CASC_TILE_RST", [
        (".rst_n      (tile_rst_n)", ".rst_n      (rst_n)"),
    ]),
    "core_reset_clears_the_output_direction": ("CASC_TILE_RST", [
        (WRITE_CFG, "if (!rst_n) tx_east_q <= 1'b0;\n            " + WRITE_CFG),
    ]),

    # Configuration timing and transaction boundaries
    "direction_changes_after_ack": ("CASC_CFG", [
        (WRITE_CFG, WRITE_CFG.replace("cfg_active", "cfg_ack_q")),
    ]),
    # CFG_ACK also covers this missed response and both CFG_ONCE faults.
    "core_reset_suppresses_config_ack": ("CASC_CFG", [
        ("cfg_ack_q   <= cfg_active;", "cfg_ack_q   <= cfg_active && rst_n;"),
    ]),
    "write_ack_accepts_the_same_request_again": ("CFG_ONCE", [
        (ACTIVE, ACTIVE.replace("!cfg_ack_q", "(!cfg_ack_q || cfg_we_i)")),
    ]),
    "next_access_requires_a_request_gap": ("CFG_ONCE", [
        (ACTIVE, "logic req_seen_q;\n"
                 "    always_ff @(posedge clk) req_seen_q <= tile_rst_n && cfg_req_i;\n"
                 "    assign cfg_active = cfg_req_i && !cfg_ack_q && !req_seen_q;"),
    ]),
    "read_data_lingers_after_ack": ("CFG_RDATA", [
        ("cfg_rdata_q <= cfg_rdata_d;", "if (cfg_active) cfg_rdata_q <= cfg_rdata_d;"),
    ]),
    "write_ack_returns_previous_directions": ("CFG_RDATA", [
        ("cfg_active && !cfg_we_i && sel_control", "cfg_active && sel_control"),
    ]),
    "east_readback_sign_extends": ("CFG_RAZ_WI", [
        ("32'(cfg_rdata_q)", "32'($signed(cfg_rdata_q))"),
    ]),
    "reserved_bit_selects_west": ("CFG_RAZ_WI", [
        ("rx_west_q <= cfg_wdata_i[ACCUMULATOR_CONTROL_INPUT_LSB];",
         "rx_west_q <= cfg_wdata_i[ACCUMULATOR_CONTROL_INPUT_LSB] || cfg_wdata_i[2];"),
    ]),
}

if __name__ == "__main__":
    main(MUTANTS)
