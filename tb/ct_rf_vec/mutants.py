"""Rule-specific faults in ct_rf_vec. Run with make mutants MODULE=ct_rf_vec."""

from mutate import main


# The two arbiters differ in the granularity at which an older result loses.
GROUP = "(group & younger) == '0"
WIN = "kept[j] ? wr_place[j].lanes & ~lost : '0"
HIT = "wr[j].byp && win[j][l] &&"
CONFLICT = "pipe_i.step && loses != '0"
SHARE = "ru_en_q[7] && rs_uses_x"
READ_RS = "assign op_o.rs = rs_uses_x ? share_data : rs_other;"
Q_WRITE = "q_q[r] <= data;"
MOV_DATA = "vmov_wr_data_q <= vmov_src;"
Q_GATE = "if (wr_en && sel != '0)\n                q_q[r] <= data;"
AC1 = "ac1_q          <= {ac1_q[2:1], rd_i.ac1};"
AC2 = "ac2_q          <= {ac2_q[2:1], rd_i.ac2};"
RQ = "rq_q           <= {rq_q[1], rd_i.rq};"
RU = "ru_q           <= {ru_q[6:1], rd_i.ru};"
VCQ = "vcq_q          <= rd_i.vcq;"
VCB = "vcb_q          <= rd_i.vcb;"
READ_RQ = "assign op_o.rq  = q_q[rq_q[2]];"
READ_VCQ = "assign op_o.vcq = q_q[vcq_q];"
READ_VCA = "assign op_o.vca = rd_op[3];"
READ_VCB = "assign op_o.vcb = 512'(rd_op[4]);"
READ_MVB = "assign op_o.mvb = 512'(rd_op[1]);"


MUTANTS = {
    # Observe the selected bit of an arbitrary register through rs, including
    # reads of a register in a cycle in which it is also being overwritten.
    "odd_x_high_lane_low_bit_flipped": ("RFV_WR", [
        ("x_q[r][l] <= data;", "x_q[r][l] <= l == 3 ? (data ^ 256'd1) : data;")]),
    "q3_truncates_sign_bit": ("RFV_WR", [
        (Q_WRITE, "q_q[r] <= r == 3 ? {1'b0, data[126:0]} : data;")]),
    "cm_sparse_write_uses_lane_number": ("RFV_WR", [
        ("cm_q[r][l] <= data;", "cm_q[r][l] <= (l == 2 && sel[6]) ? wr[6].data[767:512] : data;")]),
    "vector_a_keeps_load_against_st": ("RFV_GROUP", [
        (GROUP, "((group & younger) == '0 || (j == 0 && to_x[j] && group[2]))")]),
    "partial_overlap_loses_entire_write": ("RFV_CROSS", [
        (WIN, "kept[j] && !(|(lost & wr_place[j].lanes)) ? wr_place[j].lanes : '0")]),
    "older_load_beats_conversion": ("PIPE_YOUNGEST", [
        ("kept[i] && younger[i] &&", "kept[i] && (i == 3 && j == 2 ? !younger[i] : "
         "i == 2 && j == 3 ? 1'b0 : younger[i]) &&")]),
    "rs_uses_the_next_address": ("RFV_RD", [
        ("assign rs_place    = locate(rs_q);", "assign rs_place    = locate(pipe_i.iss ? rd_i.rs : rs_q);")]),
    "rs_forwards_q_before_commit": ("PIPE_RBW", [
        (READ_RS, "assign op_o.rs = rs_place.q && to_q[0] && win[0][0] && "
         "wr_place[0].row == rs_place.row ? 1024'(wr[0].data[127:0]) : (rs_uses_x ? share_data : rs_other);")]),
    "x_writes_during_stall": ("PIPE_WB", [
        ("if (wr_en && sel != '0)\n                    x_q", "if (rst_n && sel != '0)\n                    x_q")]),
    "q_drops_write_on_drain": ("PIPE_WB", [
        (Q_WRITE, "if (pipe_i.iss) q_q[r] <= data;")]),
    "conflict_during_stall": ("RFV_WB_CONFLICT", [
        (CONFLICT, "loses != '0")]),
    "partial_loss_does_not_count": ("RFV_WB_CONFLICT", [
        ("wr[j].we && win[j] != wr_place[j].lanes", "wr[j].we && win[j] == '0 && wr_place[j].lanes != '0")]),
    "share_also_one_stage_early": ("RFV_RD_SHARE", [
        (SHARE, "(ru_en_q[7] || ru_en_q[6]) && rs_uses_x")]),
    "cm_steals_shared_port": ("RFV_RD_SHARE", [
        (SHARE, "ru_en_q[7] && rs_en_q && !rs_place.q")]),
    "contention_survives_reset": ("RFV_RST", [
        ("rs_en_q         <= 1'b0;", "rs_en_q         <= rs_en_q;"),
        ("ru_en_q         <= '0;", "ru_en_q         <= ru_en_q;")]),
    "reset_clears_q_zero": ("PIPE_RST", [
        (Q_GATE, "if (!rst_n && r == 0) q_q[r] <= '0;\n            else " + Q_GATE)]),
    "stalled_reader_loses_bypass": ("RFV_BYP", [
        (HIT, "wr[j].byp && win[j][l] && (p != 0 || pipe_i.step) &&")]),
    "bypass_includes_losing_group": ("RFV_BYP", [
        (HIT, "wr[j].byp && (win[j][l] || (p == 0 && !kept[j] && wr_place[j].lanes[l])) &&")]),
    "bypass_includes_lost_lane": ("RFV_BYP", [
        (HIT, "wr[j].byp && (win[j][l] || (p == 0 && win[j] != '0 && wr_place[j].lanes[l])) &&")]),
}

# These faults target the ports and combinations outside the selected proofs.
# Keep the read-data faults local to their port, even for shared read logic.
SIM_ONLY = {
    "ru_uses_second_shared_slice": ("RFV_RD", [
        ("? share_data[0] : ru_other", "? (rs_uses_x ? share_data[1] : share_data[0]) : ru_other")]),
    "rq_low_bit_one_stage_early": ("RFV_RD", [
        (READ_RQ, "assign op_o.rq  = q_q[{rq_q[2][1], rq_q[1][0]}];")]),
    "mvb_reads_mva": ("RFV_RD", [
        (READ_MVB, "assign op_o.mvb = 512'(mvb_q.file == CT_VF_X ? rd_op[0] : rd_op[1]);")]),
    "vca_reads_vcb": ("RFV_RD", [
        (READ_VCA, "assign op_o.vca = vca_q.file == CT_VF_X ? rd_op[4] : rd_op[3];")]),
    "vcb_reads_vca": ("RFV_RD", [
        (READ_VCB, "assign op_o.vcb = 512'(vcb_q.file == CT_VF_X ? rd_op[3] : rd_op[4]);")]),
    "vcq_three_aliases_one": ("RFV_RD", [
        (READ_VCQ, "assign op_o.vcq = q_q[vcq_q == 2'd3 ? 2'd1 : vcq_q];")]),
    "ac1_one_stage_early": ("RFV_RD", [
        ("ac2_q[3], ac1_q[3]", "ac2_q[3], (ac1_q[3].file == CT_VF_CM ? ac1_q[2] : ac1_q[3])")]),
    "ac2_reads_ac1": ("RFV_RD", [
        ("ac2_q[3], ac1_q[3]", "(ac2_q[3].file == CT_VF_CM ? ac1_q[3] : ac2_q[3]), ac1_q[3]")]),
    "vca_sparse_second_slice_missing": ("RFV_RD_PACK", [
        (READ_VCA, "assign op_o.vca = vca_q.mask == 4'b0101 ? "
         "{rd_op[3][3:2], 256'd0, rd_op[3][0]} : rd_op[3];")]),
    "mvb_sign_extends_q": ("RFV_RD_PACK", [
        (READ_MVB, "assign op_o.mvb = mvb_q.file == CT_VF_Q ? "
         "{{384{rd_op[1][0][127]}}, rd_op[1][0][127:0]} : 512'(rd_op[1]);")]),
    "q_source_repeats_low_half": ("RFV_VMOV", [
        (MOV_DATA, MOV_DATA + "\n            if (vmov_q.src.file == CT_VF_Q && vmov_q.dst.file != CT_VF_Q)"
         " vmov_wr_data_q[0][255:128] <= vmov_src[0][127:0];")]),
    "q_destination_takes_high_half": ("RFV_VMOV", [
        (MOV_DATA, MOV_DATA + "\n            if (vmov_q.dst.file == CT_VF_Q && vmov_q.src.file != CT_VF_Q)"
         " vmov_wr_data_q[0][127:0] <= vmov_src[0][255:128];")]),
    "unused_rs_redirects_mvb": ("RFV_RD_IDLE", [
        ("mvb_q          <= rd_i.mvb;", "mvb_q          <= !rd_i.rs_en && rd_i.rs.file == CT_VF_X ? rd_i.rs : rd_i.mvb;")]),
    "unused_ru_redirects_vcq": ("RFV_RD_IDLE", [
        (VCQ, "vcq_q          <= !rd_i.ru_en && rd_i.ru.file == CT_VF_Q ? rd_i.ru.idx[1:0] : rd_i.vcq;")]),
    "rq_advances_during_stall": ("PIPE_STEP", [
        (RQ, ""), ("if (pipe_i.step) begin\n            rs_q", RQ + "\n        if (pipe_i.step) begin\n            rs_q")]),
    "ac2_advances_during_stall": ("PIPE_STEP", [
        (AC2, ""), ("if (pipe_i.step) begin\n            rs_q", AC2 + "\n        if (pipe_i.step) begin\n            rs_q")]),
    "rq_held_without_new_issue": ("PIPE_ISS", [
        (RQ, "if (pipe_i.iss) " + RQ)]),
    "ac1_held_without_new_issue": ("PIPE_ISS", [
        (AC1, "if (pipe_i.iss) " + AC1)]),
    "seq_zero_suppresses_vcq": ("PIPE_SEQ", [
        (VCQ, "if (pipe_i.seq != 0) " + VCQ)]),
    "last_seq_loses_vcb": ("PIPE_SEQ", [
        (VCB, "if (pipe_i.seq != 4'hf) " + VCB)]),
    "unissued_move_controls_rq": ("PIPE_CTL", [
        (READ_RQ, "assign op_o.rq = !pipe_i.iss && vmov_i.valid ? q_q[vmov_i.src.idx[1:0]] : q_q[rq_q[2]];")]),
    "unissued_read_controls_ru": ("PIPE_CTL", [
        ("locate(ru_q[7])", "locate(!pipe_i.iss && rd_i.ru_en ? rd_i.ru : ru_q[7])")]),
    "empty_packet_flushes_ru": ("PIPE_EMPTY", [
        (RU, "ru_q           <= pipe_i.iss ? {ru_q[6:1], rd_i.ru} : '0;")]),
    "empty_packet_flushes_ac2": ("PIPE_EMPTY", [
        (AC2, "ac2_q          <= pipe_i.iss ? {ac2_q[2:1], rd_i.ac2} : '0;")]),
    "vcq_uses_d_while_stalled": ("PIPE_OPND_HOLD", [
        (READ_VCQ, "assign op_o.vcq = q_q[pipe_i.step ? vcq_q : rd_i.vcq];")]),
    "stalled_mvb_loses_forwarding": ("PIPE_OPND_HOLD", [
        ("vmov_q.byp_src, mvb_byp_q, mva_byp_q", "vmov_q.byp_src, mvb_byp_q && pipe_i.step, mva_byp_q")]),
}

MUTANTS.update(SIM_ONLY)
SKIP = {"formal": {name: f"由仿真负责 ({rule})" for name, (rule, _) in SIM_ONLY.items()}}

if __name__ == "__main__":
    main(MUTANTS, skip=SKIP)
