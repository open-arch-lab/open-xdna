"""Faulty versions of ct_pbus, see scripts/mutate.py for the format and the usage."""

from mutate import main

START = "assign start = pend_q[BUS_STAGE] && !req_q && en_i && !quiesce_i;"
DONE = "assign done  = req_q && bus_ack_i;"
WE = "assign bus_we_o    = !ld_q[BUS_STAGE];"
ADDR = "assign bus_addr_o  = {1'b0, addr_q[BUS_STAGE], 2'b00};"
WDATA = "assign bus_wdata_o = data_q[BUS_STAGE];"
STALL = "assign stall_o = pend_q[BUS_STAGE];"
IDLE = "assign idle_o = !req_q && (pend_q == '0 || quiesce_q);"
WB_WE = "assign wr_o.we   = ld_q[WB_STAGE];"
WB_DST = "assign wr_o.dst  = {CT_RC_R, dst_q[WB_STAGE]};"
WB_DATA = "assign wr_o.data = data_q[WB_STAGE];"
LD = "ld_q   <= {ld_q[WB_STAGE-1:1], pipe_i.iss && ctl_i.ld};"
PEND = "pend_q <= {pend_q[BUS_STAGE-1:1], pipe_i.iss && (ctl_i.ld || ctl_i.st)};"
CLEAR = "pend_q[BUS_STAGE] <= 1'b0;"
REQ = "req_q     <= start || (req_q && !done);"
OPERAND = "ld_q[1] ? addr_a_i[18:2] : addr_s_i[18:2]"
SHIFT = "if (pipe_i.step) begin\n            dst_q"
CAPTURE = "end else if (done) begin\n            data_q"
LOCAL = "logic start, done;"

MUTANTS = {
    # Start of an access
    "enable_ignored_behind_a_load_in_e6": ("PBUS_START", [(START, START.replace("en_i", "(en_i || ld_q[6])"))]),
    "enable_of_the_previous_beat": ("PBUS_START", [
        (START, START.replace("en_i", "en_q")),
        (LOCAL, "logic en_q;\n    always_ff @(posedge clk) en_q <= en_i;\n    " + LOCAL)]),
    "enable_remembered_for_one_beat": ("PBUS_START", [
        (START, START.replace("en_i", "(en_i || seen_q)")),
        (LOCAL, "logic seen_q;\n    always_ff @(posedge clk) seen_q <= en_i;\n    " + LOCAL)]),
    "store_behind_a_store_starts_late": ("PBUS_START", [
        (START, START.replace("en_i", "(en_i && (ld_q[5] || ld_q[6] || old_q))")),
        (LOCAL, "logic old_q;\n    always_ff @(posedge clk) old_q <= pend_q[BUS_STAGE] && !req_q;\n    " + LOCAL)]),
    # Request
    "load_requested_as_a_write": ("PBUS_REQ", [(WE, WE.replace("!ld_q[BUS_STAGE]", "!ld_q[BUS_STAGE] || (ld_q[6] && pend_q[4])"))]),
    "bit_18_copied_to_bit_19": ("PBUS_REQ", [(ADDR, ADDR.replace("1'b0", "addr_q[BUS_STAGE][18]"))]),
    "low_address_bits_not_zero_for_a_store": ("PBUS_REQ", [(ADDR, ADDR.replace("2'b00", "1'b0, !ld_q[BUS_STAGE] && addr_q[BUS_STAGE][2]"))]),
    "store_behind_a_load_takes_its_address": ("PBUS_REQ", [(OPERAND, OPERAND.replace("ld_q[1]", "(ld_q[1] || (ld_q[2] && pend_q[3]))"))]),
    "write_data_from_e1": ("PBUS_REQ", [(WDATA, WDATA.replace("data_q[BUS_STAGE]", "pend_q[4] ? data_i : data_q[BUS_STAGE]"))]),
    # Completion
    "store_repeated_with_four_accesses_behind_it": ("PBUS_DONE", [(CLEAR, CLEAR.replace("1'b0", "!ld_q[BUS_STAGE] && (&pend_q[4:1])"))]),
    "store_dropped_when_the_enable_falls": ("PBUS_DONE", [(REQ, REQ.replace("!done)", "!done && (en_i || ld_q[BUS_STAGE]))"))]),
    "request_stays_after_the_ack": ("PBUS_DONE", [(REQ, REQ.replace("!done)", "!(done && !(ld_q[BUS_STAGE] && ld_q[WB_STAGE])))"))]),
    # Stall
    "stall_ends_with_the_ack": ("PBUS_STALL", [(STALL, STALL.replace(";", " && !bus_ack_i;"))]),
    "stall_drops_in_quiesce": ("PBUS_STALL", [(STALL, STALL.replace(";", " && !(quiesce_q && !req_q);"))]),
    # Write-back
    "result_follows_the_bus_while_held_in_e5": ("PBUS_WB", [(CAPTURE, CAPTURE.replace("(done)", "(done || (ld_q[BUS_STAGE] && !pend_q[BUS_STAGE]))"))]),
    "write_back_to_r31_lost": ("PBUS_WB", [(WB_WE, WB_WE.replace(";", " && dst_q[WB_STAGE] != 5'd31;"))]),
    "write_back_only_in_a_step": ("PBUS_WB", [(WB_WE, WB_WE.replace(";", " && (pipe_i.step || !ld_q[6]);"))]),
    "destination_of_the_next_load": ("PBUS_WB", [(WB_DST, WB_DST.replace("dst_q[WB_STAGE]", "(ld_q[6] && pend_q[BUS_STAGE]) ? dst_q[6] : dst_q[WB_STAGE]"))]),
    "data_of_the_next_load": ("PBUS_WB", [(WB_DATA, WB_DATA.replace("data_q[WB_STAGE]", "(ld_q[6] && req_q) ? data_q[6] : data_q[WB_STAGE]"))]),
    # Quiesce
    "starts_in_the_first_beat_of_quiesce": ("PBUS_QUIESCE", [(START, START.replace("!quiesce_i", "!quiesce_q"))]),
    "access_dropped_by_quiesce": ("PBUS_QUIESCE", [(REQ, REQ.replace("!done)", "!done && !(quiesce_i && !quiesce_q))"))]),
    "ack_lost_in_the_first_beat_of_quiesce": ("PBUS_QUIESCE", [(DONE, DONE.replace(";", " && !(quiesce_i && !quiesce_q);"))]),
    # Idle
    "idle_one_beat_early_in_quiesce": ("PBUS_IDLE", [(IDLE, IDLE.replace("quiesce_q", "quiesce_i"))]),
    "access_in_e1_not_counted": ("PBUS_IDLE", [(IDLE, IDLE.replace("pend_q == '0", "pend_q[5:2] == '0"))]),
    "idle_during_a_load_in_quiesce": ("PBUS_IDLE", [(IDLE, IDLE.replace("!req_q", "(!req_q || (quiesce_q && ld_q[BUS_STAGE]))"))]),
    "never_idle_with_an_access_waiting_in_e5": ("PBUS_IDLE", [(IDLE, IDLE.replace("quiesce_q", "(quiesce_q && !pend_q[BUS_STAGE])"))]),
    # Pipeline
    "load_without_issue_behind_a_load": ("PIPE_CTL", [(LD, LD.replace("pipe_i.iss &&", "(pipe_i.iss || ld_q[1]) &&"))]),
    "access_without_issue_behind_three_loads": ("PIPE_CTL", [(PEND, PEND.replace("pipe_i.iss &&", "(pipe_i.iss || (&ld_q[3:1])) &&"))]),
    # Fields that the instruction does not use
    "store_with_destination_r21_writes_back": ("PBUS_WB", [(LD, LD.replace("ctl_i.ld}", "(ctl_i.ld || (ctl_i.st && ctl_i.dst == 5'd21))}"))]),
    "packet_without_access_waits_for_the_bus": ("PIPE_CTL", [(PEND, PEND.replace("ctl_i.st)", "ctl_i.st || ctl_i.dst == 5'd10)"))]),
    "contents_advance_while_a_request_waits": ("PIPE_STEP", [(SHIFT, SHIFT.replace("(pipe_i.step)", "(pipe_i.step || (req_q && !bus_ack_i && ld_q[7] && !ld_q[6]))"))]),
    # Reset
    "access_in_e4_survives_reset": ("PBUS_RST", [("pend_q    <= '0;", "pend_q    <= {1'b0, pend_q[4], 3'b0};")]),
    "load_in_e6_survives_reset": ("PBUS_RST", [("ld_q      <= '0;", "ld_q      <= {ld_q[6], 6'b0};")]),
    "request_survives_reset": ("PBUS_RST", [("req_q     <= 1'b0;", "req_q     <= req_q && !bus_ack_i && pipe_i.step;")]),
}

if __name__ == "__main__":
    main(MUTANTS)
