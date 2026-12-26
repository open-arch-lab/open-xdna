"""Faulty versions of ct_agu, see scripts/mutate.py for the format and the usage."""

from mutate import main

RESET = "if (!rst_n)"
ADVANCE = "else if (pipe_i.step)"
LOAD = "mode_q <= pipe_i.iss ? ctl_i.mode : CT_AG_NONE;"
FIELDS = "if (pipe_i.iss) begin"
IMM_LOAD = "            imm_q   <= ctl_i.imm;\n        end"
BASE_SP = "mode_q == CT_AG_SP_OFF || mode_q == CT_AG_SP_INC;"
INNER = "assign inner_run = op_i.dc < op_i.dn;"
OUTER = "assign outer_run = op_i.dch < op_i.dnh;"
IDX_DJ = "CT_AG_IDX_DJ: step = op_i.dj;"
POST_M = "CT_AG_POST_M: step = op_i.m;"
NEXT = "if (inner_run)\n                    step = op_i.dj;"
CARRY = "else if (step_3d && outer_run)"
CARRY_STEP = "step = op_i.djh;"
END = "else\n                    step = op_i.m;"
IMM = "default: step = imm_q;"
SUM = "assign sum  = base + step;"
P_WE = "mode_q == CT_AG_POST_M || mode_q == CT_AG_POST_IMM || step_2d || step_3d;"
SP_WE = "assign wr_o.sp_we  = mode_q == CT_AG_SP_INC;"
DC_WE = "assign wr_o.dc_we  = step_2d || step_3d;"
DCH_WE = "assign wr_o.dch_we = step_3d && !inner_run;"
P_IDX = "assign wr_o.p_idx = p_idx_q;"
M_IDX = "assign wr_o.m_idx = m_idx_q;"
DC = "inner_run ? op_i.dc + 20'd1 : '0;"
DCH = "outer_run ? op_i.dch + 20'd1 : '0;"
ADDR = "assign addr_o = wr_o.p_we ? op_i.p : sum;"
DECL = "    logic [19:0] base, step, sum;\n"
STALL_COUNT = (DECL + "    logic [1:0] stall_q;\n    always_ff @(posedge clk)\n"
               "        if (!rst_n || pipe_i.step) stall_q <= '0;\n"
               "        else if (stall_q != 2'd3) stall_q <= stall_q + 2'd1;\n")

MUTANTS = {
    "reset_only_when_advancing": ("AGU_RST", [(RESET, "if (!rst_n && pipe_i.step)")]),
    "reset_only_when_stalled": ("AGU_RST", [(RESET, "if (!rst_n && !pipe_i.step)")]),
    "3d_survives_reset": ("AGU_RST", [(RESET, "if (!rst_n && mode_q != CT_AG_3D)")]),
    "issue_accepted_in_reset": ("PIPE_RST", [("mode_q <= CT_AG_NONE;", "mode_q <= pipe_i.iss ? ctl_i.mode : CT_AG_NONE; // reset")]),
    "empty_packet_keeps_old_one": ("PIPE_EMPTY", [(LOAD, "mode_q <= pipe_i.iss ? ctl_i.mode : mode_q;")]),
    "empty_packet_repeats_sp_step": ("PIPE_EMPTY", [(LOAD, "mode_q <= pipe_i.iss ? ctl_i.mode : mode_q == CT_AG_SP_INC ? mode_q : CT_AG_NONE;")]),
    "control_taken_without_issue": ("PIPE_CTL", [(LOAD, "mode_q <= ctl_i.mode;")]),
    "sp_step_taken_without_issue": ("PIPE_CTL", [(LOAD, "mode_q <= pipe_i.iss || ctl_i.mode == CT_AG_SP_INC ? ctl_i.mode : CT_AG_NONE;")]),
    "fields_follow_control_in_stall": ("PIPE_CTL", [(FIELDS, "if (pipe_i.iss || !pipe_i.step) begin")]),
    "immediate_follows_control_in_stall": ("PIPE_CTL", [(IMM_LOAD, "        end\n        if (pipe_i.iss || !pipe_i.step)\n            imm_q <= ctl_i.imm;")]),
    "packet_lost_in_stall": ("PIPE_STEP", [(ADVANCE, "else")]),
    "packet_lost_in_third_stalled_beat": ("PIPE_STEP", [(DECL, STALL_COUNT), (ADVANCE, "else if (pipe_i.step || stall_q == 2'd2)")]),
    "fields_kept_when_back_to_back": ("PIPE_STEP", [(FIELDS, "if (pipe_i.iss && mode_q == CT_AG_NONE) begin")]),
    "idx_dj_uses_m": ("AGU_MODE", [(IDX_DJ, "CT_AG_IDX_DJ: step = op_i.m;")]),
    "idx_dj_uses_high_dj": ("AGU_MODE", [(IDX_DJ, "CT_AG_IDX_DJ: step = op_i.djh;")]),
    "post_m_uses_dj": ("AGU_MODE", [(POST_M, "CT_AG_POST_M: step = op_i.dj;")]),
    "immediate_sign_lost": ("AGU_MODE", [(IMM, "default: step = {1'b0, imm_q[18:0]};")]),
    "immediate_low_bit_lost": ("AGU_MODE", [(IMM, "default: step = {imm_q[19:1], 1'b0};")]),
    "sp_offset_uses_p": ("AGU_MODE", [(BASE_SP, "mode_q == CT_AG_SP_INC;")]),
    "sp_step_uses_p": ("AGU_MODE", [(BASE_SP, "mode_q == CT_AG_SP_OFF;")]),
    "address_after_immediate_step": ("AGU_MODE", [(ADDR, "assign addr_o = wr_o.p_we && mode_q != CT_AG_POST_IMM ? op_i.p : sum;")]),
    "address_after_last_3d_step": ("AGU_MODE", [(ADDR, "assign addr_o = wr_o.p_we && !(step_3d && !inner_run && !outer_run) ? op_i.p : sum;")]),
    "indexed_address_without_immediate": ("AGU_MODE", [(ADDR, "assign addr_o = wr_o.p_we || mode_q == CT_AG_IDX_IMM ? op_i.p : sum;")]),
    "idx_imm_writes_p": ("AGU_MODE", [(P_WE, P_WE[:-1] + " || mode_q == CT_AG_IDX_IMM;"), (ADDR, "assign addr_o = wr_o.p_we && mode_q != CT_AG_IDX_IMM ? op_i.p : sum;")]),
    "sp_offset_writes_sp": ("AGU_MODE", [(SP_WE, "assign wr_o.sp_we  = base_sp;")]),
    "sp_step_writes_p_too": ("AGU_MODE", [(P_WE, P_WE[:-1] + " || mode_q == CT_AG_SP_INC;")]),
    "sp_write_only_when_advancing": ("AGU_MODE", [(SP_WE, "assign wr_o.sp_we  = mode_q == CT_AG_SP_INC && pipe_i.step;")]),
    "counter_write_only_when_advancing": ("AGU_STEP", [(DC_WE, "assign wr_o.dc_we  = (step_2d || step_3d) && pipe_i.step;")]),
    "carry_lost_at_bit_10": ("AGU_MODE", [(SUM, "assign sum  = {base[19:10] + step[19:10], base[9:0] + step[9:0]};")]),
    "saturates_at_the_top": ("AGU_MODE", [(SUM, "assign sum  = !step[19] && 20'(base + step) < base ? '1 : base + step;")]),
    "stops_at_zero": ("AGU_MODE", [(SUM, "assign sum  = step[19] && 20'(base + step) > base ? '0 : base + step;")]),
    "inner_compare_signed": ("AGU_STEP", [(INNER, "assign inner_run = $signed(op_i.dc) < $signed(op_i.dn);")]),
    "outer_compare_signed": ("AGU_STEP", [(OUTER, "assign outer_run = $signed(op_i.dch) < $signed(op_i.dnh);")]),
    "inner_runs_at_limit": ("AGU_STEP", [(INNER, "assign inner_run = op_i.dc <= op_i.dn;")]),
    "outer_runs_at_limit": ("AGU_STEP", [(OUTER, "assign outer_run = op_i.dch <= op_i.dnh;")]),
    "inner_runs_above_limit": ("AGU_STEP", [(INNER, "assign inner_run = op_i.dc != op_i.dn;")]),
    "outer_runs_above_limit": ("AGU_STEP", [(OUTER, "assign outer_run = op_i.dch != op_i.dnh;")]),
    "inner_runs_with_limit_0": ("AGU_STEP", [(INNER, "assign inner_run = op_i.dc < op_i.dn || op_i.dn == '0;")]),
    "outer_runs_with_limit_0": ("AGU_STEP", [(OUTER, "assign outer_run = op_i.dch < op_i.dnh || op_i.dnh == '0;")]),
    "2d_uses_outer_counter": ("AGU_STEP", [(CARRY, "else if (outer_run)")]),
    "3d_next_uses_high_dj": ("AGU_STEP", [(NEXT, "if (inner_run)\n                    step = step_3d ? op_i.djh : op_i.dj;")]),
    "3d_carry_uses_low_dj": ("AGU_STEP", [(CARRY_STEP, "step = op_i.dj;")]),
    "3d_carry_uses_m": ("AGU_STEP", [(CARRY_STEP, "step = op_i.m;")]),
    "3d_end_uses_high_dj": ("AGU_STEP", [(END, "else\n                    step = step_3d ? op_i.djh : op_i.m;")]),
    "dch_written_in_every_3d_step": ("AGU_STEP", [(DCH_WE, "assign wr_o.dch_we = step_3d;")]),
    "dch_written_by_2d": ("AGU_STEP", [(DCH_WE, "assign wr_o.dch_we = (step_2d || step_3d) && !inner_run;")]),
    "dch_not_cleared_at_end": ("AGU_STEP", [(DCH_WE, "assign wr_o.dch_we = step_3d && !inner_run && outer_run;")]),
    "dc_kept_above_limit": ("AGU_STEP", [(DC, "inner_run ? op_i.dc + 20'd1 : op_i.dc == op_i.dn ? '0 : op_i.dc;")]),
    "dch_kept_above_limit": ("AGU_STEP", [(DCH, "outer_run ? op_i.dch + 20'd1 : op_i.dch == op_i.dnh ? '0 : op_i.dch;")]),
    "dc_counts_8_bits": ("AGU_STEP", [(DC, "inner_run ? {op_i.dc[19:8], op_i.dc[7:0] + 8'd1} : '0;")]),
    "dch_counts_12_bits": ("AGU_STEP", [(DCH, "outer_run ? {op_i.dch[19:12], op_i.dch[11:0] + 12'd1} : '0;")]),
    "pointer_7_written_as_6": ("AGU_WR_IDX", [(P_IDX, "assign wr_o.p_idx = p_idx_q == 3'd7 ? 3'd6 : p_idx_q;")]),
    "3d_writes_pointer_m": ("AGU_WR_IDX", [(P_IDX, "assign wr_o.p_idx = step_3d ? m_idx_q : p_idx_q;")]),
    "modifier_top_bit_lost": ("AGU_WR_IDX", [(M_IDX, "assign wr_o.m_idx = {1'b0, m_idx_q[1:0]};")]),
    "modifier_of_dch_adds_4": ("AGU_WR_IDX", [(M_IDX, "assign wr_o.m_idx = (step_3d && !inner_run) ? m_idx_q + 3'd4 : m_idx_q;")]),
}

if __name__ == "__main__":
    main(MUTANTS)
