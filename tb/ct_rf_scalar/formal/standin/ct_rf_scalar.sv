/* verilator lint_off IMPORTSTAR */
/* verilator lint_off WIDTHEXPAND */
/* verilator lint_off UNUSEDSIGNAL */
import ct_pkg::*;

module ct_rf_scalar (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_rd_t rd_i,
    input ct_agrd_t [2:0] agrd_i,
    input ct_swr_t [9:0] wr_i,
    input ct_agwr_t [2:0] agwr_i,
    output ct_op_t op_o,
    output ct_agop_t [2:0] agop_o,
    output logic wb_conflict_o
);
    /* Complete architectural state. */
    logic [31:0] r_q [0:31];
    logic [19:0] p_q [0:7];
    logic [19:0] m_q [0:7];
    logic [19:0] dn_q [0:7];
    logic [19:0] dj_q [0:7];
    logic [19:0] dc_q [0:7];
    logic [5:0] s_q [0:3];
    logic [19:0] sp_q, lr_q, dp_q;
    logic [6:0][52:0] rd_pipe_q;
    logic [2:0][6:0][5:0] agrd_pipe_q;

    logic [9:0] group_part, group_keep, local_wr, keep_wr;
    logic [2:0][3:0] ag_we, keep_ag;
    logic [9:0] dropped_wr;
    logic [2:0][3:0] dropped_ag;
    logic [8:0] wr_code [0:9];
    logic [2:0][3:0][8:0] ag_code;
    logic [3:0] wr_stage [0:9];
    logic [2:0][3:0][3:0] ag_stage;

    function automatic logic [8:0] code_of(input ct_sreg_t s);
        code_of = {s.cls, s.idx};
    endfunction

    function automatic logic local_code(input logic [8:0] code);
        begin
            case (code[8:5])
                CT_RC_R: local_code = 1'b1;
                CT_RC_P, CT_RC_M, CT_RC_DN, CT_RC_DJ, CT_RC_DC:
                    local_code = code[4:0] < 5'd8;
                CT_RC_S: local_code = code[4:0] < 5'd4;
                CT_RC_SPC: local_code = code[4:0] == 5'd2 ||
                                        code[4:0] == 5'd4 ||
                                        code[4:0] == 5'd12;
                default: local_code = 1'b0;
            endcase
        end
    endfunction

    function automatic logic participate(input integer n);
        begin
            if (!wr_i[n].we)
                participate = 1'b0;
            else if (n <= 2 || (n >= 3 && n <= 6))
                participate = wr_i[n].dst.cls == CT_RC_R;
            else if (n <= 8)
                participate = 1'b1;
            else
                participate = 1'b0;
`ifdef BUG_GROUP_X_DEST
            if (n <= 2 && wr_i[n].we)
                participate = 1'b1;
`endif
`ifdef BUG_GROUP_A_DEST
            if (n >= 3 && n <= 6 && wr_i[n].we)
                participate = 1'b1;
`endif
`ifdef BUG_GROUP_M_EXTERNAL
            if (n >= 7 && n <= 8 && wr_i[n].we)
                participate = local_code(code_of(wr_i[n].dst));
`endif
`ifdef BUG_WR_WE0
            if (n == 0)
                participate = 1'b1;
`endif
        end
    endfunction

    function automatic logic [8:0] agu_code_of(input integer a, input integer k);
        begin
            case (k)
                0: agu_code_of = {CT_RC_P, {2'b0, agwr_i[a].p_idx}};
                1: agu_code_of = {CT_RC_SPC, 5'd12};
                2: agu_code_of = {CT_RC_DC, {2'b0, agwr_i[a].m_idx}};
                default: agu_code_of = {CT_RC_DC,
                    ({2'b0, agwr_i[a].m_idx} + 5'd4) & 5'd7};
            endcase
`ifdef BUG_AGU_DCH_INDEX
            if (k == 3)
                agu_code_of = {CT_RC_DC,
                    ({2'b0, agwr_i[a].m_idx} + 5'd3) & 5'd7};
`endif
`ifdef BUG_AGU_P_INDEX
            if (k == 0)
                agu_code_of = {CT_RC_P, ({2'b0, agwr_i[a].p_idx} + 5'd1)};
`endif
        end
    endfunction

    function automatic logic agu_enabled(input integer a, input integer k);
        begin
            case (k)
                0: agu_enabled = agwr_i[a].p_we;
                1: agu_enabled = agwr_i[a].sp_we;
                2: agu_enabled = agwr_i[a].dc_we;
                default: agu_enabled = agwr_i[a].dch_we;
            endcase
        end
    endfunction

    function automatic logic write_bit(input integer n);
        begin
            case (wr_i[n].dst.cls)
                CT_RC_M, CT_RC_DJ, CT_RC_SPC: write_bit = wr_i[n].data[19];
                CT_RC_S: write_bit = wr_i[n].data[5];
                default: write_bit = wr_i[n].data[0];
            endcase
        end
    endfunction

    function automatic logic [3:0] writer_stage(input integer n);
        begin
            case (n)
                0, 1, 2, 3, 4, 5, 6, 7, 8, 9:
                    writer_stage = wr_i[n].stg;
                default: writer_stage = 4'd0;
            endcase
`ifdef BUG_WR7_STAGE_5_AS_1
            if (n == 7 && wr_i[7].stg == 4'd5) writer_stage = 4'd1;
`endif
        end
    endfunction

    always_comb begin
        group_part = '0;
        group_keep = '0;
        local_wr = '0;
        keep_wr = '0;
        dropped_wr = '0;
        for (int n = 0; n < 10; n++) begin
            wr_code[n] = code_of(wr_i[n].dst);
            wr_stage[n] = writer_stage(n);
            group_part[n] = participate(n);
            group_keep[n] = wr_i[n].we;
            local_wr[n] = wr_i[n].we && local_code(wr_code[n]);
        end
        for (int n = 0; n < 10; n++) begin
            if (group_part[n]) begin
                for (int k = 0; k < 10; k++) begin
                    if (group_part[k] &&
                        ((n <= 2 && k <= 2) ||
                         (n >= 3 && n <= 6 && k >= 3 && k <= 6) ||
                         (n >= 7 && n <= 8 && k >= 7 && k <= 8)) &&
                        wr_stage[k] < wr_stage[n])
                        group_keep[n] = 1'b0;
`ifdef BUG_GROUP_SAME_LEVEL_DIFF_TARGET
                    if (group_part[k] &&
                        ((n <= 2 && k <= 2) ||
                         (n >= 3 && n <= 6 && k >= 3 && k <= 6) ||
                         (n >= 7 && n <= 8 && k >= 7 && k <= 8)) &&
                        wr_stage[k] == wr_stage[n] && wr_code[k] != wr_code[n])
                        group_keep[n] = 1'b0;
`endif
                end
            end
        end

        ag_we = '0;
        keep_ag = '0;
        dropped_ag = '0;
        ag_code = '0;
        ag_stage = '0;
        for (int a = 0; a < 3; a++) begin
            for (int k = 0; k < 4; k++) begin
                ag_we[a][k] = agu_enabled(a, k);
                keep_ag[a][k] = ag_we[a][k];
                ag_code[a][k] = agu_code_of(a, k);
                ag_stage[a][k] = 4'd1;
`ifdef BUG_CROSS_AGU_STAGE
                ag_stage[a][k] = 4'd2;
`endif
`ifdef BUG_AGU_KEEP
                keep_ag[a][k] = ag_we[a][0];
`endif
            end
        end

        for (int n = 0; n < 10; n++) begin
            keep_wr[n] = group_keep[n];
            if (group_keep[n] && local_wr[n]) begin
                for (int k = 0; k < 10; k++) begin
                    if (group_keep[k] && local_wr[k] && wr_code[k] == wr_code[n] &&
                        wr_stage[k] < wr_stage[n])
                        keep_wr[n] = 1'b0;
                end
`ifdef BUG_GROUP_DROPPED_CROSS
                for (int k = 0; k < 10; k++) begin
                    if (wr_i[k].we && local_wr[k] && wr_code[k] == wr_code[n] &&
                        wr_stage[k] < wr_stage[n])
                        keep_wr[n] = 1'b0;
                end
`endif
                for (int a = 0; a < 3; a++) begin
                    for (int k = 0; k < 4; k++) begin
                        if (keep_ag[a][k] && ag_code[a][k] == wr_code[n] &&
                            ag_stage[a][k] < wr_stage[n])
                            keep_wr[n] = 1'b0;
                    end
                end
            end
        end
        for (int a = 0; a < 3; a++) begin
            for (int k = 0; k < 4; k++) begin
                if (keep_ag[a][k]) begin
                    for (int n = 0; n < 10; n++) begin
                        if (group_keep[n] && keep_wr[n] && local_wr[n] &&
                            wr_code[n] == ag_code[a][k] &&
                            wr_stage[n] < ag_stage[a][k])
                            keep_ag[a][k] = 1'b0;
                    end
                    for (int b = 0; b < 3; b++) begin
                        for (int j = 0; j < 4; j++) begin
                            if (keep_ag[b][j] && ag_code[b][j] == ag_code[a][k] &&
                                ag_stage[b][j] < ag_stage[a][k])
                                keep_ag[a][k] = 1'b0;
                        end
                    end
                end
            end
        end

        for (int n = 0; n < 10; n++)
            dropped_wr[n] = wr_i[n].we && !keep_wr[n];
        for (int a = 0; a < 3; a++)
            for (int k = 0; k < 4; k++)
                dropped_ag[a][k] = ag_we[a][k] && !keep_ag[a][k];

        wb_conflict_o = pipe_i.step && (|dropped_wr || |dropped_ag);
`ifdef BUG_CONFLICT_STALL
        if (!pipe_i.step)
            wb_conflict_o = 1'b1;
`endif
`ifdef BUG_CONFLICT_MISS
        if (pipe_i.step && !(|dropped_wr || |dropped_ag))
            wb_conflict_o = 1'b1;
`endif
    end

    function automatic logic [31:0] read_r32(input logic [4:0] idx);
        read_r32 = r_q[idx];
    endfunction

    function automatic logic [31:0] read_r32_e1(input logic [4:0] idx);
        read_r32_e1 = r_q[idx];
    endfunction

    function automatic logic [31:0] read_mv32(input logic [8:0] code);
        read_mv32 = '0;
        case (code[8:5])
            CT_RC_R: read_mv32 = r_q[code[4:0]];
            CT_RC_P: if (code[4:0] < 8) read_mv32 = {12'b0, p_q[code[2:0]]};
            CT_RC_M: if (code[4:0] < 8)
`ifdef BUG_EXT_NARROW_HIGH
                read_mv32 = {12'b0, m_q[code[2:0]]};
`elsif BUG_EXT_M_SIGN
                read_mv32 = {12'b0, m_q[code[2:0]]};
`else
                read_mv32 = {{12{m_q[code[2:0]][19]}}, m_q[code[2:0]]};
`endif
            CT_RC_DN: if (code[4:0] < 8)
`ifdef BUG_EXT_DN_SIGN
                read_mv32 = {{12{dn_q[code[2:0]][19]}}, dn_q[code[2:0]]};
`else
                read_mv32 = {12'b0, dn_q[code[2:0]]};
`endif
            CT_RC_DJ: if (code[4:0] < 8)
                read_mv32 = {{12{dj_q[code[2:0]][19]}}, dj_q[code[2:0]]};
            CT_RC_DC: if (code[4:0] < 8)
                read_mv32 = {12'b0, dc_q[code[2:0]]};
            CT_RC_S: if (code[4:0] < 4) read_mv32 = {26'b0, s_q[code[1:0]]};
            CT_RC_SPC: begin
                case (code[4:0])
                    2: read_mv32 = {12'b0, dp_q};
                    4: read_mv32 = {12'b0, lr_q};
                    12: read_mv32 = {12'b0, sp_q};
                    default: begin end
                endcase
            end
            default: begin end
        endcase
`ifdef BUG_RD_OTHER_ZERO
        if (!local_code(code)) read_mv32 = 32'h1;
`endif
    endfunction

    function automatic logic [31:0] read_mv32_e1(input logic [8:0] code);
        read_mv32_e1 = read_mv32(code);
    endfunction

    function automatic logic [19:0] read20(input logic [8:0] code);
        read20 = '0;
        case (code[8:5])
            CT_RC_P: if (code[4:0] < 8) read20 = p_q[code[2:0]];
            CT_RC_M: if (code[4:0] < 8) read20 = m_q[code[2:0]];
            CT_RC_DN: if (code[4:0] < 8) read20 = dn_q[code[2:0]];
            CT_RC_DJ: if (code[4:0] < 8) read20 = dj_q[code[2:0]];
            CT_RC_DC: if (code[4:0] < 8) read20 = dc_q[code[2:0]];
            CT_RC_SPC: begin
                case (code[4:0])
                    2: read20 = dp_q;
                    4: read20 = lr_q;
                    12: read20 = sp_q;
                    default: begin end
                endcase
            end
            default: begin end
        endcase
    endfunction

    function automatic logic [19:0] read20_e1(input logic [8:0] code);
        read20_e1 = read20(code);
    endfunction

    always_comb begin
        op_o = '0;
        op_o.a = read_r32_e1(rd_pipe_q[0][52:48]);
        op_o.b = read_r32_e1(rd_pipe_q[0][47:43]);
        op_o.mv = read_mv32_e1(rd_pipe_q[0][42:34]);
        op_o.st = read_mv32_e1(rd_pipe_q[0][33:25]);
        op_o.bp = read20_e1({CT_RC_P, 2'b0, rd_pipe_q[0][24:22]});
        op_o.cm = read20_e1({CT_RC_M, 2'b0, rd_pipe_q[0][21:19]});
        op_o.r26 = r_q[26];
        op_o.r27 = r_q[27];
        op_o.r28 = r_q[28];
        op_o.r29 = r_q[29];
        op_o.r31 = r_q[31];
        op_o.lr = lr_q;
        op_o.sb = read_r32(rd_pipe_q[6][18:14]);
        op_o.vc = read_r32_e1(rd_pipe_q[0][13:9]);
        op_o.vp[31:0] = read_r32_e1(rd_pipe_q[0][8:4]);
`ifdef BUG_PAIR_HIGH_HALF_ADDS_1
        op_o.vp[63:32] = read_r32_e1((rd_pipe_q[0][8:4] + 5'd1) & 5'd31);
`elsif BUG_RD_PAIR_HIGH
        op_o.vp[63:32] = op_o.vp[31:0];
`elsif BUG_VP_HIGH
        op_o.vp[63:32] = '0;
`else
        op_o.vp[63:32] = read_r32_e1({rd_pipe_q[0][8:5], 1'b1});
`endif
        op_o.s1 = '0;
        op_o.s7 = '0;
        op_o.s1 = s_q[rd_pipe_q[0][3:2]];
        op_o.s7 = s_q[rd_pipe_q[6][1:0]];
        for (int a = 0; a < 3; a++) begin
            agop_o[a] = '0;
            if (agrd_pipe_q[a][0][5:3] < 8) agop_o[a].p = p_q[agrd_pipe_q[a][0][5:3]];
            agop_o[a].sp = sp_q;
`ifdef BUG_FIXED_AGOP_SP_EMPTY
            if (agrd_pipe_q[a][0] == '0) agop_o[a].sp = '0;
`endif
            if (agrd_pipe_q[a][0][2:0] < 8) begin
                agop_o[a].m = m_q[agrd_pipe_q[a][0][2:0]];
                agop_o[a].dj = dj_q[agrd_pipe_q[a][0][2:0]];
                agop_o[a].dn = dn_q[agrd_pipe_q[a][0][2:0]];
                agop_o[a].dc = dc_q[agrd_pipe_q[a][0][2:0]];
                agop_o[a].djh = dj_q[(agrd_pipe_q[a][0][2:0] + 3'd4) & 3'd7];
                agop_o[a].dnh = dn_q[(agrd_pipe_q[a][0][2:0] + 3'd4) & 3'd7];
`ifdef BUG_AGU_S_READS_DN7_FOR_DNH
                if (a == 2) agop_o[a].dnh = dn_q[3'd7];
`endif
                agop_o[a].dch = dc_q[(agrd_pipe_q[a][0][2:0] + 3'd4) & 3'd7];
            end
`ifdef BUG_RD_AGU_DCH
            if (agrd_pipe_q[a][0][2:0] < 8)
                agop_o[a].dch = dc_q[agrd_pipe_q[a][0][2:0]];
`endif
        end
`ifdef BUG_RD_E1_A
        op_o.a = op_o.a ^ 32'h1;
`endif
`ifdef BUG_RD_E1_MV
        op_o.mv = op_o.mv ^ 32'h1;
`endif
`ifdef BUG_RD_E7_SB
        op_o.sb = op_o.sb ^ 32'h1;
`endif
`ifdef BUG_FIXED_LR
        op_o.lr = op_o.lr ^ 20'h80000;
`endif
`ifdef BUG_LR_LOSES_BIT_0
        op_o.lr[0] = 1'b0;
`endif
    end

    function automatic logic [19:0] narrow_data(input logic [31:0] d);
`ifdef BUG_WR_LOW
        narrow_data = {d[31], d[18:0]};
`else
        narrow_data = d[19:0];
`endif
    endfunction

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            for (int i = 0; i < 32; i++) r_q[i] <= '0;
            for (int i = 0; i < 8; i++) begin
                p_q[i] <= '0;
                m_q[i] <= '0;
                dn_q[i] <= '0;
                dj_q[i] <= '0;
                dc_q[i] <= '0;
            end
            for (int i = 0; i < 4; i++) s_q[i] <= '0;
            sp_q <= '0;
            lr_q <= '0;
            dp_q <= '0;
            rd_pipe_q <= '0;
            agrd_pipe_q <= '0;
`ifdef BUG_RST_LATE
            rd_pipe_q <= 'x;
            r_q[0] <= 32'h1;
`endif
        end else if (pipe_i.step) begin
            for (int k = 6; k > 0; k--) begin
                rd_pipe_q[k] <= rd_pipe_q[k-1];
                for (int a = 0; a < 3; a++)
                    agrd_pipe_q[a][k] <= agrd_pipe_q[a][k-1];
            end
            rd_pipe_q[0] <= pipe_i.iss ? rd_i : '0;
            for (int a = 0; a < 3; a++)
                agrd_pipe_q[a][0] <= pipe_i.iss ? agrd_i[a] : '0;

            for (int n = 0; n < 10; n++) begin
                if (keep_wr[n]) begin
                    case (wr_i[n].dst.cls)
                        CT_RC_R: r_q[wr_i[n].dst.idx] <= wr_i[n].data;
                        CT_RC_P: if (wr_i[n].dst.idx < 8) p_q[wr_i[n].dst.idx[2:0]] <= wr_i[n].data[19:0];
                        CT_RC_M: if (wr_i[n].dst.idx < 8) m_q[wr_i[n].dst.idx[2:0]] <= narrow_data(wr_i[n].data);
                        CT_RC_DN: if (wr_i[n].dst.idx < 8) dn_q[wr_i[n].dst.idx[2:0]] <= narrow_data(wr_i[n].data);
                        CT_RC_DJ: if (wr_i[n].dst.idx < 8) dj_q[wr_i[n].dst.idx[2:0]] <= narrow_data(wr_i[n].data);
                        CT_RC_DC: if (wr_i[n].dst.idx < 8) dc_q[wr_i[n].dst.idx[2:0]] <= narrow_data(wr_i[n].data);
                        CT_RC_S: if (wr_i[n].dst.idx < 4) s_q[wr_i[n].dst.idx[1:0]] <= wr_i[n].data[5:0];
                        CT_RC_SPC: begin
                            case (wr_i[n].dst.idx)
                                2: dp_q <= narrow_data(wr_i[n].data);
                                4: lr_q <= narrow_data(wr_i[n].data);
                                12: sp_q <= narrow_data(wr_i[n].data);
                                default: begin end
                            endcase
                        end
                        default: begin end
                    endcase
                end
            end
            for (int a = 0; a < 3; a++) begin
                for (int k = 0; k < 4; k++) begin
                    if (keep_ag[a][k]) begin
                        case (k)
                            0:
`ifdef BUG_AGU_P_INDEX
                                if (agwr_i[a].p_idx == 3'd7) p_q[0] <= agwr_i[a].ptr;
`else
                                if (agwr_i[a].p_idx < 8) p_q[agwr_i[a].p_idx] <= agwr_i[a].ptr;
`endif
                            1:
`ifdef BUG_AGU_SP
                                p_q[0] <= agwr_i[a].ptr;
`else
                                sp_q <= agwr_i[a].ptr;
`endif
                            2: begin
                                if (agwr_i[a].m_idx < 8) dc_q[agwr_i[a].m_idx] <= agwr_i[a].dc;
                            end
                            default: begin
`ifdef BUG_AGU_DCH_NOMOD
                                if (agwr_i[a].m_idx == 0) dc_q[4] <= agwr_i[a].dch;
`else
                                dc_q[(agwr_i[a].m_idx + 3'd4) & 3'd7] <= agwr_i[a].dch;
`endif
                            end
                        endcase
                    end
                end
            end
`ifdef BUG_HOLD_EVEN_VP_HIGH
        end else if (!rd_pipe_q[0][4] && wr_i[0].we && wr_i[0].dst.cls == CT_RC_R &&
                     wr_i[0].dst.idx == {rd_pipe_q[0][8:5], 1'b1}) begin
            r_q[wr_i[0].dst.idx] <= wr_i[0].data;
`endif
`ifdef BUG_STALL_WRITE
        end else if (wr_i[0].we && wr_i[0].dst.cls == CT_RC_R) begin
            r_q[wr_i[0].dst.idx] <= wr_i[0].data;
`endif
        end
    end
endmodule

/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on WIDTHEXPAND */
/* verilator lint_on IMPORTSTAR */
