"""Faulty versions of ct_rf_scalar, see scripts/mutate.py for the format and the usage."""

from mutate import main

CONTENDS = "assign contends[j] = wr_i[j].we && (GROUP_M[j] || wr_i[j].dst.cls == CT_RC_R);"
LIVE = "assign live[j] = wr_i[j].we && !lost[j];"
YOUNGER = "assign younger[j][k] = stage[k] < stage[j];"
REQUEST = "assign request[j] = live[j] && wr_i[j].dst == NAME;"
BEATEN = "assign beaten[j] = request[j] && (request & younger[j]) != '0;"
ENABLE = "assign value_d = (pipe_i.step && request != '0) ? wdata : value_q;"
CONFLICT = "assign wb_conflict_o = pipe_i.step && (lost != '0 || dropped != '0);"
SIGNED = "if (NAME.cls == CT_RC_M || NAME.cls == CT_RC_DJ) begin : gen_signed"
MV_SEL = "assign mv_sel[n] = rd_i.mv == NAME;"
ST_SEL = "assign st_sel[n] = rd_i.st == NAME;"
PAIR = "assign e1_d.vp = {read_r(r_d, {rd_i.vp[4:1], 1'b1}), read_r(r_d, rd_i.vp)};"
E1_LOAD = "end else if (pipe_i.iss) begin\n            e1_q <= e1_d;"
E7_LOAD = "end else if (pipe_i.step) begin\n            sb_q <= read_r(r_d, sb_idx_q[6]);"
SHIFT = "if (pipe_i.step) begin\n            sb_idx_q[6:2] <= sb_idx_q[5:1];"

MUTANTS = {
    # Reads
    "a_reads_r30_for_r31": ("RFS_RD_E1", [("read_r(r_d, rd_i.a);", "read_r(r_d, rd_i.a == 5'd31 ? 5'd30 : rd_i.a);")]),
    "vc_reads_r17_for_r16": ("RFS_RD_E1", [("read_r(r_d, rd_i.vc);", "read_r(r_d, rd_i.vc ^ 5'(rd_i.vc == 5'd16));")]),
    "bp_reads_p6_for_p7": ("RFS_RD_E1", [("p_d[rd_i.bp];", "p_d[rd_i.bp == 3'd7 ? 3'd6 : rd_i.bp];")]),
    "cm_misses_last_write": ("PIPE_RBW", [("m_d[rd_i.cm];", "regs_q[M0 + 32'(rd_i.cm)][19:0];")]),
    "operands_change_in_a_stall": ("PIPE_OPND_HOLD", [(E1_LOAD, "end else begin\n            e1_q <= e1_d;")]),
    "e7_operands_change_in_a_stall": ("PIPE_OPND_HOLD", [(E7_LOAD, "end else begin\n            sb_q <= read_r(r_d, sb_idx_q[6]);")]),
    "sb_takes_the_address_of_e5": ("RFS_RD_E7", [("read_r(r_d, sb_idx_q[6]);", "read_r(r_d, sb_idx_q[5]);")]),
    "s7_misses_last_write": ("RFS_RD_E7", [("s_d[s7_idx_q[6]];", "regs_q[S0 + 32'(s7_idx_q[6])][5:0];")]),
    "e7_addresses_wait_at_empty_packets": ("RFS_RD_E7", [(SHIFT, SHIFT.replace("pipe_i.step", "pipe_i.iss"))]),
    "lr_loses_bit_0": ("RFS_FIXED", [("assign op_o.lr  = regs_q[LR][19:0];", "assign op_o.lr  = {regs_q[LR][19:1], 1'b0};")]),
    "lr_bit_17_repeats_bit_16": ("RFS_FIXED", [
        ("assign op_o.lr  = regs_q[LR][19:0];",
         "assign op_o.lr  = {regs_q[LR][19:18], regs_q[LR][16], regs_q[LR][16:0]};"),
    ]),
    "sp_of_agu_s_only_for_full_packets": ("RFS_FIXED", [("assign agop_o[i].sp  = regs_q[SP][19:0];", "assign agop_o[i].sp  = i == 2 && !pipe_i.iss ? '0 : regs_q[SP][19:0];")]),
    "dn_is_sign_extended": ("RFS_EXT", [(SIGNED, SIGNED.replace(") begin", " || NAME.cls == CT_RC_DN) begin"))]),
    "dj_is_zero_extended": ("RFS_EXT", [(SIGNED, "if (NAME.cls == CT_RC_M) begin : gen_signed")]),
    "lr_is_sign_extended": ("RFS_EXT", [(SIGNED, SIGNED.replace(") begin", " || n == LR) begin"))]),
    "mv_reads_s_for_missing_index": ("RFS_RD_OTHER", [(MV_SEL, "assign mv_sel[n] = rd_i.mv == NAME || (NAME.cls == CT_RC_S && rd_i.mv.cls == CT_RC_S && rd_i.mv.idx[1:0] == NAME.idx[1:0]);")]),
    "st_reads_sp_for_core_id": ("RFS_RD_OTHER", [(ST_SEL, "assign st_sel[n] = rd_i.st == NAME || (n == SP && rd_i.st.cls == CT_RC_SPC && rd_i.st.idx > 5'd12);")]),
    "pair_high_half_adds_1": ("RFS_RD_PAIR", [(PAIR, "assign e1_d.vp = {read_r(r_d, rd_i.vp + 5'd1), read_r(r_d, rd_i.vp)};")]),
    "pair_23_takes_high_from_22": ("RFS_RD_PAIR", [
        (PAIR, PAIR.replace("{rd_i.vp[4:1], 1'b1}", "rd_i.vp == 5'd23 ? 5'd22 : {rd_i.vp[4:1], 1'b1}")),
    ]),
    "pair_low_half_is_even": ("RFS_RD_PAIR", [(PAIR, "assign e1_d.vp = {read_r(r_d, {rd_i.vp[4:1], 1'b1}), read_r(r_d, {rd_i.vp[4:1], 1'b0})};")]),
    "agu_high_index_does_not_wrap": ("RFS_RD_AGU", [("assign k_high = k + 3'd4;", "assign k_high = k | 3'd4;")]),
    "agu_s_reads_dn7_for_dnh": ("RFS_RD_AGU", [("assign ag_d[i].dnh = dn_d[k_high];", "assign ag_d[i].dnh = dn_d[i == 2 && k == 3'd7 ? k : k_high];")]),
    "agu_a_dnh_reads_dn0_for_m5": ("RFS_RD_AGU", [
        ("assign ag_d[i].dnh = dn_d[k_high];",
         "assign ag_d[i].dnh = dn_d[i == 0 && k == 3'd5 ? 3'd0 : k_high];"),
    ]),
    # Writes
    "port_7_loses_dn_from_e5": ("RFS_WR", [(REQUEST, "assign request[j] = live[j] && wr_i[j].dst == NAME && !(j == 7 && wr_i[j].stg == 4'd5 && NAME.cls == CT_RC_DN);")]),
    "missing_index_writes_s": ("RFS_WR", [(REQUEST, "assign request[j] = live[j] && (wr_i[j].dst == NAME || (NAME.cls == CT_RC_S && wr_i[j].dst.cls == CT_RC_S && wr_i[j].dst.idx[1:0] == NAME.idx[1:0]));")]),
    "status_writes_reach_p": ("RFS_WR", [(REQUEST, "assign request[j] = live[j] && (wr_i[j].dst == NAME || (NAME.cls == CT_RC_P && wr_i[j].dst.cls == CT_RC_SR && wr_i[j].dst.idx == NAME.idx));")]),
    "idle_port_8_writes_at_stage_15": ("RFS_WR", [(LIVE, "assign live[j] = (wr_i[j].we || (j == 8 && wr_i[j].stg == 4'd15)) && !lost[j];")]),
    "writes_in_a_stall": ("PIPE_STEP", [(ENABLE, "assign value_d = request != '0 ? wdata : value_q;")]),
    "writes_lost_behind_empty_packets": ("PIPE_WB", [(ENABLE, "assign value_d = (pipe_i.iss && request != '0) ? wdata : value_q;")]),
    # Arbitration within a group
    "group_a_counts_every_write": ("RFS_GROUP", [(CONTENDS, "assign contends[j] = wr_i[j].we && (GROUP_M[j] || GROUP_A[j] || wr_i[j].dst.cls == CT_RC_R);")]),
    "group_x_counts_every_write": ("RFS_GROUP", [(CONTENDS, "assign contends[j] = wr_i[j].we && (GROUP_M[j] || GROUP_X[j] || wr_i[j].dst.cls == CT_RC_R);")]),
    "group_m_ignores_control_writes": ("RFS_GROUP", [(CONTENDS, "assign contends[j] = wr_i[j].we && ((GROUP_M[j] && wr_i[j].dst.cls != CT_RC_CR) || wr_i[j].dst.cls == CT_RC_R);")]),
    "group_m_only_counts_r": ("RFS_GROUP", [(CONTENDS, "assign contends[j] = wr_i[j].we && wr_i[j].dst.cls == CT_RC_R;")]),
    "group_a_without_mova": ("RFS_GROUP", [("GROUP_A = 10'b00_0111_1000;", "GROUP_A = 10'b00_0111_0000;")]),
    "group_x_without_divs_r31": ("RFS_GROUP", [("GROUP_X = 10'b00_0000_0111;", "GROUP_X = 10'b00_0000_0101;")]),
    "adjacent_stages_do_not_conflict": ("PIPE_YOUNGEST", [(YOUNGER, "assign younger[j][k] = 4'(stage[k]) + 4'd1 < 4'(stage[j]);")]),
    "packet_loses_its_second_write": ("RFS_GROUP", [(LIVE, "assign live[j] = wr_i[j].we && !lost[j] && !(j == 1 && contends[0] && contends[2]);")]),
    "idle_mova_beats_loads": ("RFS_GROUP", [(CONTENDS, "assign contends[j] = (wr_i[j].we || (j == 3 && wr_i[j].stg == 4'd1)) && (GROUP_M[j] || wr_i[j].dst.cls == CT_RC_R);")]),
    # Arbitration between all writes of one register
    "lost_writes_still_compete": ("RFS_CROSS", [
        ("logic [WIDTH-1:0]                  value_q, value_d, wdata;", "logic [WIDTH-1:0]                  value_q, value_d, wdata;\n        logic [NUM_WRITERS-1:0]            raw;\n        assign raw[NUM_WRITERS-1:NUM_PORTS] = '0;"),
        (REQUEST, REQUEST + "\n            assign raw[j]     = wr_i[j].we && wr_i[j].dst == NAME;"),
        (BEATEN, "assign beaten[j] = request[j] && ((request | raw) & younger[j]) != '0;")]),
    "agu_writes_count_as_stage_2": ("RFS_CROSS", [("stage[NUM_PORTS + i] = 3'd1;", "stage[NUM_PORTS + i] = 3'd2;")]),
    "jl_counts_as_stage_7": ("RFS_CROSS", [("stage[9] = 3'd4;", "stage[9] = 3'd7;")]),
    "group_a_does_not_compete_with_itself": ("RFS_CROSS", [(BEATEN, "assign beaten[j] = request[j] && (request & younger[j] & ~(GROUP_A[j % 10] && j < 10 ? 13'(GROUP_A) : 13'd0)) != '0;")]),
    # AGU writes
    "agu_dch_index_does_not_wrap": ("RFS_AGU_WR", [("agwr_i[i].m_idx + 3'd4 == NAME.idx[2:0];", "(agwr_i[i].m_idx | 3'd4) == NAME.idx[2:0];")]),
    "agu_sp_lost_beside_p": ("RFS_AGU_WR", [("assign request[J] = agwr_i[i].sp_we;", "assign request[J] = agwr_i[i].sp_we && !agwr_i[i].p_we;")]),
    "agu_dch_takes_dc_data": ("RFS_AGU_WR", [("dc_hit ? agwr_i[i].dc : agwr_i[i].dch;", "agwr_i[i].dc_we ? agwr_i[i].dc : agwr_i[i].dch;")]),
    "agu_s_dc_lost_beside_agu_a": ("RFS_AGU_WR", [("assign dc_hit     = agwr_i[i].dc_we &&", "assign dc_hit     = agwr_i[i].dc_we && !(i == 2 && agwr_i[0].dc_we) &&")]),
    # Conflict output
    "conflict_in_a_stall": ("RFS_CONFLICT", [(CONFLICT, "assign wb_conflict_o = lost != '0 || dropped != '0;")]),
    "conflict_only_within_groups": ("RFS_CONFLICT", [(CONFLICT, "assign wb_conflict_o = pipe_i.step && lost != '0;")]),
    "conflict_only_between_groups": ("RFS_CONFLICT", [(CONFLICT, "assign wb_conflict_o = pipe_i.step && dropped != '0;")]),
    # Reset
    "s3_is_not_reset": ("RFS_RST", [("if (!rst_n)\n                value_q <= '0;", "if (!rst_n && n != S0 + 3)\n                value_q <= '0;")]),
    "operands_survive_reset": ("RFS_RST", [("            e1_q <= '0;\n", "            e1_q <= e1_q;\n")]),
    "s7_survives_reset": ("RFS_RST", [("s7_q <= '0;", "s7_q <= s7_q;")]),
}

if __name__ == "__main__":
    main(MUTANTS)
