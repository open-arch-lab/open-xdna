"""Faulty versions of ct_mov, see scripts/mutate.py for the format and the usage."""

from mutate import main

ADDEND = "assign addend = (op_q == CT_MOV_IMM || op_q == CT_MOV_ADD) ? imm_q : '0;"
CARRY = "{carry, result[8*b+:8]} = carry ? sum1 : sum0;"
WRITES = "writes[s] = late_valid_q[s] && late_q[s].dly == 3'(s - 1);"
LATE_WR = "wr_o = {1'b1, late_q[s].dst, late_q[s].data, 4'(s)};"
PAIR = "wrh_o = {op_q == CT_MOV_CNTR, dst_q.cls, dst_q.idx[4:1], 1'b1, cntr_i[63:32], 4'd1};"
E1_WR = "wr_o = {1'b1, dst_q, result, 4'd1};"
VX = """        if (vx_i[0].we) begin
            wr_o  = vx_i[0];
            wrh_o = vx_i[1];
        end
"""
CONFLICT = "assign conflict_o = pipe_i.step && (writes & (writes - 1'b1)) != '0;"
RESET = """            op_q         <= CT_MOV_NOP;
            mova_valid_q <= 1'b0;
            late_valid_q <= '0;
        end"""
E1_ALWAYS = "CT_MOV_IMM, CT_MOV_ADD, CT_MOV_CNTR: e1_writes = 1'b1;"
SHIFT = "late_valid_q <= {late_valid_q[LAST_STAGE-1:2], op_q == CT_MOV_REG};"
OP = "op_q         <= pipe_i.iss ? ctl_i.op : CT_MOV_NOP;"
MOVA = "mova_valid_q <= pipe_i.iss && mova_i.valid;"
CNTR = "CT_MOV_CNTR: operand = cntr_i[31:0]; // MOV_CNTR"
LATE = "late_q <= {late_q[LAST_STAGE-1:2], {dst_q, dly_q, result}};"
FF = "always_ff @(posedge clk) begin\n        if (pipe_i.iss) begin"
STAGE = "    // MOV_STAGE: a move with the delay k"

MUTANTS = {
    # Source selection
    "float_masks_swapped": ("MOV_SRC", [
        ("5'd1:    return cr.f2f_mask;", "5'd1:    return cr.f2i_mask;"),
        ("5'd2:    return cr.f2i_mask;", "5'd2:    return cr.f2f_mask;")]),
    "cascade_enables_swapped": ("MOV_SRC", [
        ("return 5'(cr.mcd_en);", "return 5'(cr.scd_en);"), ("5'd7:    return 5'(cr.scd_en);", "5'd7:    return 5'(cr.mcd_en);")]),
    "stream_status_bits_swapped": ("MOV_SRC", [("5'({sr.ss0_ok, sr.ss0_last})", "5'({sr.ss0_last, sr.ss0_ok})")]),
    "narrow_register_sign_extended": ("MOV_SRC", [
        ("CT_RC_CR: source = 32'(read_cr(cr_i, src_q.idx));",
         "CT_RC_CR: source = src_q.idx == 5'd3 ? {{27{cr_i.fp_mask[4]}}, cr_i.fp_mask} : 32'(read_cr(cr_i, src_q.idx));")]),
    "loop_start_read_for_loop_end": ("MOV_SRC", [("5'd8:    source = 32'(zol_i.le);", "5'd8:    source = 32'(zol_i.ls);")]),
    "core_id_read_from_register_file": ("MOV_SRC", [("5'd6:    source = core_id_i;", "5'd6:    source = src_i;")]),
    # Values
    "carry_lost_between_bytes_1_and_2": ("MOV_VAL", [(CARRY, "{carry, result[8*b+:8]} = (carry && b != 2) ? sum1 : sum0;")]),
    "immediate_added_to_plain_move": ("MOV_VAL", [(ADDEND, ADDEND.replace("op_q == CT_MOV_ADD)", "op_q == CT_MOV_ADD || (op_q == CT_MOV_REG && dly_q == 3'd5))"))]),
    "immediate_loses_top_bit": ("MOV_VAL", [(ADDEND, ADDEND.replace("? imm_q", "? (op_q == CT_MOV_IMM ? imm_q & 32'h7fffffff : imm_q)"))]),
    # Stages
    "delay_6_writes_with_5": ("MOV_STAGE", [(WRITES, WRITES.replace("late_q[s].dly == 3'(s - 1)", "(late_q[s].dly == 3'(s - 1) || (s == 6 && late_q[s].dly == 3'd6))"))]),
    "stage_number_wrong_in_e5": ("MOV_STAGE", [(LATE_WR, LATE_WR.replace("4'(s)}", "s == 5 ? 4'd4 : 4'(s)}"))]),
    "delayed_value_read_again_in_e2": ("MOV_STAGE", [
        (STAGE, "    logic again_q;\n    always_ff @(posedge clk) again_q <= pipe_i.step && op_q == CT_MOV_REG && src_q.cls == CT_RC_R;\n\n" + STAGE),
        (LATE_WR, LATE_WR.replace("late_q[s].data", "(s == 2 && again_q) ? src_i : late_q[s].data"))]),
    "delayed_move_advances_in_a_stall": ("PIPE_STEP", [
        ("end else if (pipe_i.step) begin", "end else if (pipe_i.step || (late_valid_q == '1 && op_q == CT_MOV_NOP)) begin")]),
    # Register pairs and the timer
    "pair_high_half_goes_to_low_register": ("MOV_PAIR", [(PAIR, PAIR.replace("dst_q.idx[4:1], 1'b1", "dst_q.idx[4:1], dst_q.idx[4]"))]),
    "timer_halves_swapped_in_high": ("MOV_PAIR", [(PAIR, PAIR.replace("cntr_i[63:32]", "(dst_q.idx == 5'd30 ? cntr_i[31:0] : cntr_i[63:32])"))]),
    "timer_sampled_when_entering_e1": ("MOV_CNTR", [
        (FF, "logic [31:0] first_q;\n    logic held_q;\n    always_ff @(posedge clk) begin\n        held_q <= !pipe_i.step;\n        if (!held_q) first_q <= cntr_i[31:0];\n    end\n\n    " + FF),
        ("    logic [31:0] operand, addend, result;", "    logic [31:0] operand, addend, result;\n    logic [31:0] timer;"),
        (CNTR, "CT_MOV_CNTR: operand = timer;"),
        ("    // The unit does not use", "    assign timer = held_q ? first_q : cntr_i[31:0];\n\n    // The unit does not use")]),
    # Write port
    "older_stage_wins_between_e6_and_e7": ("MOV_PORT", [(LATE_WR, "if (!(s == 6 && writes[7])) " + LATE_WR)]),
    "vector_result_loses_to_e3": ("MOV_PORT", [(VX, VX.replace("vx_i[0].we)", "vx_i[0].we && !(writes[3] && late_q[3].dst == vx_i[0].dst))"))]),
    "vector_result_beats_e1": ("MOV_PORT", [("if (e1_writes) begin", "if (e1_writes && !(vx_i[1].we && op_q == CT_MOV_ADD)) begin")]),
    "high_half_of_vector_result_leaks": ("MOV_PORT", [(PAIR, "if (!vx_i[1].we || op_q == CT_MOV_CNTR) " + PAIR)]),
    "loser_of_e1_written_later": ("MOV_PORT", [
        (WRITES, WRITES.replace(";", " || (s == 7 && late_valid_q[7] && late_q[7].dly == 3'd5 && lost_q);").replace("late_valid_q[s] &&", "(late_valid_q[s] &&").replace("3'(s - 1)", "3'(s - 1))")),
        (STAGE, "    logic lost_q;\n    always_ff @(posedge clk) if (pipe_i.step) lost_q <= late_valid_q[6] && late_q[6].dly == 3'd5 && op_q == CT_MOV_IMM;\n\n" + STAGE)]),
    # Conflicts
    "conflict_reported_in_a_stall": ("MOV_CONFLICT", [(CONFLICT, "assign conflict_o = (writes & (writes - 1'b1)) != '0;")]),
    "three_writers_not_a_conflict": ("MOV_CONFLICT", [(CONFLICT, CONFLICT.replace("(writes & (writes - 1'b1)) != '0", "$countones(writes) != 3 && (writes & (writes - 1'b1)) != '0"))]),
    "conflict_of_e6_and_e7_missed": ("MOV_CONFLICT", [(CONFLICT, CONFLICT.replace("!= '0;", "!= '0 && writes != 7'b1100000;"))]),
    # mova
    "mova_immediate_not_sign_extended": ("MOV_MOVA", [("32'(mova_imm_q)", "{21'b0, mova_imm_q}")]),
    "mova_lost_beside_a_timer_read": ("MOV_MOVA", [(MOVA, MOVA.replace("mova_i.valid", "mova_i.valid && ctl_i.op != CT_MOV_CNTR"))]),
    "mova_without_issue": ("PIPE_CTL", [(MOVA, "mova_valid_q <= mova_i.valid;")]),
    "move_without_issue": ("PIPE_CTL", [(OP, "op_q         <= (pipe_i.iss || ctl_i.dly == 3'd6) ? ctl_i.op : CT_MOV_NOP;")]),
    # Fields that the instruction does not use
    "timer_read_waits_for_its_delay": ("MOV_CNTR", [(E1_ALWAYS, E1_ALWAYS.replace("1'b1", "op_q != CT_MOV_CNTR || dly_q != 3'd2"))]),
    "timer_read_adds_its_immediate": ("MOV_CNTR", [(ADDEND, ADDEND.replace("op_q == CT_MOV_ADD)", "op_q == CT_MOV_ADD || (op_q == CT_MOV_CNTR && imm_q[31]))"))]),
    "immediate_with_delay_7_not_written": ("MOV_STAGE", [(E1_ALWAYS, E1_ALWAYS.replace("1'b1", "op_q != CT_MOV_IMM || dly_q != 3'd7"))]),
    "sum_with_delay_7_not_written": ("MOV_STAGE", [(E1_ALWAYS, E1_ALWAYS.replace("1'b1", "op_q != CT_MOV_ADD || dly_q != 3'd7"))]),
    "immediate_with_an_unknown_source_class_changed": ("MOV_VAL", [("CT_MOV_IMM:  operand = '0;", "CT_MOV_IMM:  operand = 32'(src_q.cls > CT_RC_SR);")]),
    "nop_with_an_unknown_destination_written": ("MOV_STAGE", [("default:                             e1_writes = 1'b0;", "default:                             e1_writes = op_q == CT_MOV_NOP && dst_q.cls > CT_RC_SR && imm_q[0];")]),
    # Registers other than r
    "delayed_move_to_a_control_register_changed": ("MOV_STAGE", [("wr_o = {1'b1, late_q[s].dst, late_q[s].data, 4'(s)};", "wr_o = {1'b1, late_q[s].dst, late_q[s].data ^ 32'(late_q[s].dst.cls == CT_RC_CR), 4'(s)};")]),
    "move_to_m_in_e1_lost": ("MOV_STAGE", [("wr_o = {1'b1, dst_q, result, 4'd1};", "wr_o = {dst_q.cls != CT_RC_M, dst_q, result, 4'd1};")]),
    "immediate_to_p_cut_to_20_bits": ("MOV_VAL", [("wr_o = {1'b1, dst_q, result, 4'd1};", "wr_o = {1'b1, dst_q, ((op_q == CT_MOV_IMM && dst_q.cls == CT_RC_P) ? 32'(result[19:0]) : result), 4'd1};")]),
    "mova_to_dj_not_sign_extended": ("MOV_MOVA", [("assign mova_o.data = 32'(mova_imm_q);", "assign mova_o.data = {(mova_dst_q.cls == CT_RC_DJ) ? 21'd0 : {21{mova_imm_q[10]}}, mova_imm_q};")]),
    "source_dc5_changed": ("MOV_SRC", [("        source = src_i;", "        source = src_i ^ 32'(src_q.cls == CT_RC_DC && src_q.idx == 5'd5);")]),
    # Reset
    "delayed_move_in_e6_survives_reset": ("MOV_RST", [(RESET, RESET.replace("late_valid_q <= '0;", "late_valid_q <= {late_valid_q[6], 5'b0};"))]),
    "reset_ignored_for_e1_in_a_stall": ("MOV_RST", [(RESET, RESET.replace("op_q         <= CT_MOV_NOP;", "if (pipe_i.step) op_q <= CT_MOV_NOP;"))]),
    "mova_survives_reset": ("MOV_RST", [(RESET, RESET.replace("mova_valid_q <= 1'b0;", "mova_valid_q <= mova_valid_q && !pipe_i.step;"))]),
}

if __name__ == "__main__":
    main(MUTANTS)
