/* verilator lint_off DECLFILENAME */
/* verilator lint_off IMPORTSTAR */
/* verilator lint_off UNDRIVEN */
import ct_pkg::*;

module ct_rf_scalar_checks (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_rd_t rd_i,
    input ct_agrd_t [2:0] agrd_i,
    input ct_swr_t [9:0] wr_i,
    input ct_agwr_t [2:0] agwr_i,
    input ct_op_t op_o,
    input ct_agop_t [2:0] agop_o,
    input logic wb_conflict_o
);
`ifdef CHECK_ANY_TARGET
    /* A symbolic architectural target covers every legal register and bit
       while retaining only one data bit in the model. */
    logic [8:0] any_code_const;
    logic [5:0] any_bit_const;
    logic any_ref_q, any_def_q;
    logic any_has, any_ambig, any_data;
    logic any_target_valid;
`endif

    logic defined;
    oxd_formal_reset_history reset_history (.clk(clk), .rst_n(rst_n), .defined_o(defined));

`ifndef CHECK_ANY_TARGET
    /* PIPE_RBW retains one representative bit for R0. */
    logic rbw_ref_q, rbw_def_q;
    logic rbw_has, rbw_ambig, rbw_data;
`endif
    logic [8:0] wr_code [0:9];
    logic [9:0] wr_group_part, wr_group_keep, wr_local, keep_wr;
    logic [2:0][3:0] ag_we, keep_ag;
    logic [2:0][3:0][8:0] ag_code;
    logic [2:0][3:0][3:0] ag_stg;
    logic group_drop, cross_drop;
    logic [9:0] wr_collision;
    logic [2:0][3:0] ag_collision;
    logic env_wr_ok, expected_conflict, conflict_ambig;
    logic [6:0][52:0] rd_hist_q;
    logic [6:0] rd_valid_q;
    logic [2:0][6:0][5:0] agu_hist_q;
    logic [2:0][6:0] agu_valid_q;
    logic [3:0] seq_expect_q;
    logic reset_prev_q, env_bad_q;
    logic model_ready_q, saw_reset_q;
    logic [1:0] stall_prev_q;
    logic first_stall_q;
    ct_op_t hold_op_q;
    ct_agop_t [2:0] hold_agop_q;

    function automatic logic [8:0] make_code(input logic [3:0] cls, input logic [4:0] idx);
        make_code = {cls, idx};
    endfunction

    function automatic logic is_local(input logic [8:0] code);
        begin
            case (code[8:5])
                CT_RC_R: is_local = 1'b1;
                CT_RC_P, CT_RC_M, CT_RC_DN, CT_RC_DJ, CT_RC_DC:
                    is_local = code[4:0] < 5'd8;
                CT_RC_S: is_local = code[4:0] < 5'd4;
                CT_RC_SPC: is_local = code[4:0] == 5'd2 ||
                                      code[4:0] == 5'd4 || code[4:0] == 5'd12;
                default: is_local = 1'b0;
            endcase
        end
    endfunction

`ifdef CHECK_ANY_TARGET
    function automatic logic [5:0] code_width(input logic [8:0] code);
        begin
            case (code[8:5])
                CT_RC_R: code_width = 6'd32;
                CT_RC_P, CT_RC_M, CT_RC_DN, CT_RC_DJ, CT_RC_DC:
                    code_width = (code[4:0] < 8) ? 6'd20 : 6'd0;
                CT_RC_S: code_width = (code[4:0] < 4) ? 6'd6 : 6'd0;
                CT_RC_SPC: code_width = (code[4:0] == 2 || code[4:0] == 4 ||
                                         code[4:0] == 12) ? 6'd20 : 6'd0;
                default: code_width = 6'd0;
            endcase
        end
    endfunction

    function automatic logic target_in_split(input logic [8:0] code);
        begin
            target_in_split = 1'b0;
`ifdef ANY_ALL
            target_in_split = code_width(code) != 0;
`elsif ANY_R_0_7
            target_in_split = code[8:5] == CT_RC_R && code[4:0] <= 5'd7;
`elsif ANY_R_8_15
            target_in_split = code[8:5] == CT_RC_R && code[4:0] >= 5'd8 && code[4:0] <= 5'd15;
`elsif ANY_R_16_23
            target_in_split = code[8:5] == CT_RC_R && code[4:0] >= 5'd16 && code[4:0] <= 5'd23;
`elsif ANY_R_24_31
            target_in_split = code[8:5] == CT_RC_R && code[4:0] >= 5'd24;
`elsif ANY_P
            target_in_split = code[8:5] == CT_RC_P && code[4:0] < 5'd8;
`elsif ANY_M
            target_in_split = code[8:5] == CT_RC_M && code[4:0] < 5'd8;
`elsif ANY_DN
            target_in_split = code[8:5] == CT_RC_DN && code[4:0] < 5'd8;
`elsif ANY_DJ
            target_in_split = code[8:5] == CT_RC_DJ && code[4:0] < 5'd8;
`elsif ANY_DC
            target_in_split = code[8:5] == CT_RC_DC && code[4:0] < 5'd8;
`elsif ANY_S
            target_in_split = code[8:5] == CT_RC_S && code[4:0] < 5'd4;
`elsif ANY_SPC
            target_in_split = code[8:5] == CT_RC_SPC &&
                              (code[4:0] == 5'd2 || code[4:0] == 5'd4 || code[4:0] == 5'd12);
`endif
        end
    endfunction

    function automatic logic write_bit_any(input integer n);
        write_bit_any = wr_i[n].data[any_bit_const[4:0]];
    endfunction

    function automatic logic agu_bit_any(input integer a, input integer k);
        case (k)
            0, 1: agu_bit_any = agwr_i[a].ptr[any_bit_const[4:0]];
            2: agu_bit_any = agwr_i[a].dc[any_bit_const[4:0]];
            default: agu_bit_any = agwr_i[a].dch[any_bit_const[4:0]];
        endcase
    endfunction

`endif

    function automatic logic group_participates(input integer n);
        begin
            if (!wr_i[n].we)
                group_participates = 1'b0;
            else if (n <= 2 || (n >= 3 && n <= 6))
                group_participates = wr_i[n].dst.cls == CT_RC_R;
            else if (n <= 8)
                group_participates = 1'b1;
            else
                group_participates = 1'b0;
        end
    endfunction

    function automatic logic [3:0] writer_stage(input integer n);
        begin
            case (n)
                0, 1, 2, 3, 4, 5, 6, 7, 8, 9:
                    writer_stage = wr_i[n].stg;
                default: writer_stage = 4'd0;
            endcase
        end
    endfunction

    function automatic logic [8:0] agu_code_of(input integer a, input integer k);
        begin
            case (k)
                0: agu_code_of = make_code(CT_RC_P, {2'b0, agwr_i[a].p_idx});
                1: agu_code_of = make_code(CT_RC_SPC, 5'd12);
                2: agu_code_of = make_code(CT_RC_DC, {2'b0, agwr_i[a].m_idx});
                default: agu_code_of = make_code(CT_RC_DC,
                    ({2'b0, agwr_i[a].m_idx} + 5'd4) & 5'd7);
            endcase
        end
    endfunction

    function automatic logic agu_enabled(input integer a, input integer k);
        case (k)
            0: agu_enabled = agwr_i[a].p_we;
            1: agu_enabled = agwr_i[a].sp_we;
            2: agu_enabled = agwr_i[a].dc_we;
            default: agu_enabled = agwr_i[a].dch_we;
        endcase
    endfunction

    always_comb begin
`ifdef CHECK_ANY_TARGET
        any_target_valid = target_in_split(any_code_const) &&
                           (code_width(any_code_const) != 0) &&
                           (any_bit_const < code_width(any_code_const));
        any_has = 1'b0;
        any_ambig = 1'b0;
        any_data = any_ref_q;
`endif
        wr_group_part = '0;
        wr_group_keep = '0;
        wr_local = '0;
        keep_wr = '0;
        /* Populate every write-port classification before reading any
           other port's classification.  Reading wr_group_part[k] in the
           same loop that assigns wr_group_part[n] leaves k>n at its prior
           combinational delta and misses later group members. */
        for (int n = 0; n < 10; n++) begin
            wr_code[n] = {wr_i[n].dst.cls, wr_i[n].dst.idx};
            wr_group_part[n] = group_participates(n);
            wr_group_keep[n] = wr_i[n].we;
            wr_local[n] = wr_i[n].we && is_local(wr_code[n]);
        end
        for (int n = 0; n < 10; n++) begin
            if (wr_group_part[n]) begin
                for (int k = 0; k < 10; k++) begin
                    if (wr_group_part[k] &&
                        ((n <= 2 && k <= 2) ||
                         (n >= 3 && n <= 6 && k >= 3 && k <= 6) ||
                         (n >= 7 && n <= 8 && k >= 7 && k <= 8)) &&
                        writer_stage(k) < writer_stage(n))
                        wr_group_keep[n] = 1'b0;
                end
            end
        end
        for (int n = 0; n < 10; n++) begin
            keep_wr[n] = wr_group_keep[n];
            if (wr_group_keep[n] && wr_local[n]) begin
                for (int k = 0; k < 10; k++) begin
                    if (wr_group_keep[k] && wr_local[k] && wr_code[k] == wr_code[n] &&
                        writer_stage(k) < writer_stage(n))
                        keep_wr[n] = 1'b0;
                end
            end
        end

        ag_we = '0;
        keep_ag = '0;
        ag_code = '0;
        ag_stg = '0;
        for (int a = 0; a < 3; a++) begin
            for (int k = 0; k < 4; k++) begin
                ag_we[a][k] = agu_enabled(a, k);
                keep_ag[a][k] = ag_we[a][k];
                ag_code[a][k] = agu_code_of(a, k);
                ag_stg[a][k] = 4'd1;
            end
        end
        for (int n = 0; n < 10; n++) begin
            if (keep_wr[n] && wr_local[n]) begin
                for (int a = 0; a < 3; a++) begin
                    for (int k = 0; k < 4; k++) begin
                        if (keep_ag[a][k] && ag_code[a][k] == wr_code[n] &&
                            ag_stg[a][k] < writer_stage(n))
                            keep_wr[n] = 1'b0;
                    end
                end
            end
        end
        for (int a = 0; a < 3; a++) begin
            for (int k = 0; k < 4; k++) begin
                if (keep_ag[a][k]) begin
                    for (int n = 0; n < 10; n++)
                        if (keep_wr[n] && wr_local[n] && wr_code[n] == ag_code[a][k] &&
                            writer_stage(n) < ag_stg[a][k]) keep_ag[a][k] = 1'b0;
                    for (int b = 0; b < 3; b++) begin
                        for (int j = 0; j < 4; j++)
                            if (keep_ag[b][j] && ag_code[b][j] == ag_code[a][k] &&
                                ag_stg[b][j] < ag_stg[a][k]) keep_ag[a][k] = 1'b0;
                    end
                end
            end
        end

        group_drop = 1'b0;
        for (int n = 0; n < 10; n++)
            group_drop |= wr_i[n].we && wr_group_part[n] && !wr_group_keep[n];
        /* Compute cross-group loss directly from the frozen group winners.
           This avoids making the conflict proof depend on procedural update
           order in the shadow's temporary keep vectors. */
        cross_drop = 1'b0;
        for (int n = 0; n < 10; n++) begin
            if (wr_i[n].we && wr_group_keep[n] && wr_local[n]) begin
                for (int k = 0; k < 10; k++)
                    if (wr_i[k].we && wr_group_keep[k] && wr_local[k] &&
                        wr_code[k] == wr_code[n] && writer_stage(k) < writer_stage(n))
                        cross_drop = 1'b1;
                for (int a = 0; a < 3; a++)
                    for (int k = 0; k < 4; k++)
                        if (ag_we[a][k] && ag_code[a][k] == wr_code[n] &&
                            (ag_stg[a][k] < writer_stage(n) ||
                             writer_stage(n) < ag_stg[a][k]))
                            cross_drop = 1'b1;
            end
        end
        for (int a = 0; a < 3; a++)
            for (int k = 0; k < 4; k++)
                for (int b = 0; b < 3; b++)
                    for (int j = 0; j < 4; j++)
                        if (ag_we[a][k] && ag_we[b][j] &&
                            ag_code[a][k] == ag_code[b][j] &&
                            ag_stg[b][j] < ag_stg[a][k])
                            cross_drop = 1'b1;

        // Section 7 applies to enabled inputs, even if arbitration discards
        // one or both writers. Mark one endpoint of each equal-stage pair.
        wr_collision = '0;
        ag_collision = '0;
        for (int n = 0; n < 10; n++) begin
            for (int k = n + 1; k < 10; k++)
                wr_collision[n] |= wr_local[n] && wr_local[k] &&
                    wr_code[n] == wr_code[k] && writer_stage(n) == writer_stage(k);
            for (int a = 0; a < 3; a++)
                for (int k = 0; k < 4; k++)
                    wr_collision[n] |= wr_local[n] && ag_we[a][k] &&
                        wr_code[n] == ag_code[a][k] && writer_stage(n) == ag_stg[a][k];
        end
        for (int a = 0; a < 3; a++) begin
            for (int k = 0; k < 4; k++)
                for (int b = a; b < 3; b++)
                    for (int j = (b == a ? k + 1 : 0); j < 4; j++)
                        ag_collision[a][k] |= ag_we[a][k] && ag_we[b][j] &&
                            ag_code[a][k] == ag_code[b][j];
        end
        conflict_ambig = pipe_i.step && (|wr_collision || |ag_collision);
        expected_conflict = pipe_i.step && (group_drop || cross_drop);

        // Only the colliding destination becomes undefined. An unambiguous
        // destination has at most one surviving writer after both decisions.
`ifndef CHECK_ANY_TARGET
        rbw_has = 1'b0;
        rbw_ambig = 1'b0;
        rbw_data = rbw_ref_q;
        for (int n = 0; n < 10; n++) begin
            if (wr_code[n] == {CT_RC_R, 5'd0}) begin
                rbw_ambig |= wr_collision[n];
                if (keep_wr[n]) begin
                    rbw_has = 1'b1;
                    rbw_data = wr_i[n].data[0];
                end
            end
        end
`else
        for (int n = 0; n < 10; n++) begin
            if (wr_code[n] == any_code_const) begin
                any_ambig |= wr_collision[n];
                if (keep_wr[n] && wr_local[n]) begin
                    any_has = 1'b1;
                    any_data = write_bit_any(n);
                end
            end
        end
        for (int a = 0; a < 3; a++) begin
            for (int k = 0; k < 4; k++) begin
                if (ag_code[a][k] == any_code_const) begin
                    any_ambig |= ag_collision[a][k];
                    if (keep_ag[a][k]) begin
                        any_has = 1'b1;
                        any_data = agu_bit_any(a, k);
                    end
                end
            end
        end
`endif

        env_wr_ok = 1'b1;
        if (wr_i[0].we) env_wr_ok &= wr_i[0].stg == 4'd1;
        if (wr_i[1].we) env_wr_ok &= wr_i[1].stg == 4'd1;
        if (wr_i[2].we) env_wr_ok &= wr_i[2].stg == 4'd2;
        if (wr_i[3].we) env_wr_ok &= wr_i[3].stg == 4'd1;
        if (wr_i[4].we) env_wr_ok &= wr_i[4].stg == 4'd7;
        if (wr_i[5].we) env_wr_ok &= wr_i[5].stg == 4'd7;
        if (wr_i[6].we) env_wr_ok &= wr_i[6].stg == 4'd7;
        if (wr_i[7].we) env_wr_ok &= wr_i[7].stg >= 4'd1 && wr_i[7].stg <= 4'd7;
        if (wr_i[8].we) env_wr_ok &= wr_i[8].stg == 4'd1 || wr_i[8].stg == 4'd2;
        if (wr_i[9].we) env_wr_ok &= wr_i[9].stg == 4'd4;
    end

    always @(posedge clk) begin
`ifdef CHECK_ANY_TARGET
        any_code_const <= any_code_const;
        any_bit_const <= any_bit_const;
`endif
        if (defined && !env_bad_q) begin
            if (rst_n) begin
`ifndef NO_ENV_ASSUME
                PIPE_ENV_STEP: assume (!pipe_i.iss || pipe_i.step);
                PIPE_SEQ: assume (!pipe_i.iss || pipe_i.seq == seq_expect_q);
                RFS_ENV_WR: assume (env_wr_ok);
`endif
`ifdef CHECK_ANY_TARGET
                RFS_ANY_TARGET: assume (any_target_valid);
`endif
            end
            if (!conflict_ambig) begin
                RFS_CONFLICT_DROP: assert (!env_wr_ok || wb_conflict_o == expected_conflict);
                RFS_CONFLICT_NO_DROP: assert (!env_wr_ok || expected_conflict || !wb_conflict_o);
                RFS_CONFLICT_STALL: assert (!env_wr_ok || pipe_i.step || !wb_conflict_o);
            end
            if (reset_prev_q) begin
                RFS_RST: assert (op_o == '0 && agop_o == '0);
                PIPE_RST: assert (op_o.a == '0 && op_o.b == '0 &&
                                  op_o.mv == '0 && op_o.st == '0);
            end
            if (rst_n && !env_bad_q) begin
                logic [8:0] a_code, b_code, mv_code, st_code, cm_code, sb_code;
                a_code = make_code(CT_RC_R, rd_hist_q[0][52:48]);
                b_code = make_code(CT_RC_R, rd_hist_q[0][47:43]);
                mv_code = rd_hist_q[0][42:34];
                st_code = rd_hist_q[0][33:25];
                cm_code = make_code(CT_RC_M, {2'b0, rd_hist_q[0][21:19]});
                sb_code = make_code(CT_RC_R, rd_hist_q[6][18:14]);
`ifdef CHECK_ANY_TARGET
                // An advancing edge can change both the address and the data.
                // Compare samples only across consecutive non-advancing cycles.
                if (stall_prev_q[0] && !pipe_i.step && any_target_valid && any_def_q) begin
                    if (rd_valid_q[0] && a_code == any_code_const)
                        PIPE_HOLD_ANY_A: assert (op_o.a == hold_op_q.a);
                    if (rd_valid_q[0] && b_code == any_code_const)
                        PIPE_HOLD_ANY_B: assert (op_o.b == hold_op_q.b);
                    if (rd_valid_q[0] && mv_code == any_code_const)
                        PIPE_HOLD_ANY_MV: assert (op_o.mv == hold_op_q.mv);
                    if (rd_valid_q[0] && st_code == any_code_const)
                        PIPE_HOLD_ANY_ST: assert (op_o.st == hold_op_q.st);
                    if (rd_valid_q[0] && any_code_const[8:5] == CT_RC_P &&
                        rd_hist_q[0][24:22] == any_code_const[2:0])
                        PIPE_HOLD_ANY_BP: assert (op_o.bp == hold_op_q.bp);
                    if (rd_valid_q[0] && cm_code == any_code_const)
                        PIPE_HOLD_ANY_CM: assert (op_o.cm == hold_op_q.cm);
                    if (rd_valid_q[0] && any_code_const[8:5] == CT_RC_S &&
                        rd_hist_q[0][3:2] == any_code_const[1:0])
                        PIPE_HOLD_ANY_S1: assert (op_o.s1 == hold_op_q.s1);
                    if (rd_valid_q[0] && any_code_const[8:5] == CT_RC_R &&
                        rd_hist_q[0][13:9] == any_code_const[4:0])
                        PIPE_HOLD_ANY_VC: assert (op_o.vc == hold_op_q.vc);
                    if (rd_valid_q[0] && make_code(CT_RC_R, rd_hist_q[0][8:4]) == any_code_const)
                        PIPE_HOLD_ANY_VP_LOW: assert (op_o.vp[31:0] == hold_op_q.vp[31:0]);
                    if (rd_valid_q[0] && make_code(CT_RC_R, {rd_hist_q[0][8:5], 1'b1}) == any_code_const)
                        PIPE_HOLD_ANY_VP_HIGH: assert (op_o.vp[63:32] == hold_op_q.vp[63:32]);
                    if (rd_valid_q[6] && sb_code == any_code_const)
                        PIPE_HOLD_ANY_SB: assert (op_o.sb == hold_op_q.sb);
                    if (rd_valid_q[6] && any_code_const[8:5] == CT_RC_S &&
                        rd_hist_q[6][1:0] == any_code_const[1:0])
                        PIPE_HOLD_ANY_S7: assert (op_o.s7 == hold_op_q.s7);
                    if (any_code_const == make_code(CT_RC_R, 5'd26))
                        PIPE_HOLD_ANY_R26: assert (op_o.r26 == hold_op_q.r26);
                    if (any_code_const == make_code(CT_RC_R, 5'd27))
                        PIPE_HOLD_ANY_R27: assert (op_o.r27 == hold_op_q.r27);
                    if (any_code_const == make_code(CT_RC_R, 5'd28))
                        PIPE_HOLD_ANY_R28: assert (op_o.r28 == hold_op_q.r28);
                    if (any_code_const == make_code(CT_RC_R, 5'd29))
                        PIPE_HOLD_ANY_R29: assert (op_o.r29 == hold_op_q.r29);
                    if (any_code_const == make_code(CT_RC_R, 5'd31))
                        PIPE_HOLD_ANY_R31: assert (op_o.r31 == hold_op_q.r31);
                    if (any_code_const == make_code(CT_RC_SPC, 5'd4))
                        PIPE_HOLD_ANY_LR: assert (op_o.lr == hold_op_q.lr);
                    if (any_code_const == make_code(CT_RC_SPC, 5'd12))
                        PIPE_HOLD_ANY_AGOP_SP: assert ((agop_o[0].sp == hold_agop_q[0].sp) &&
                                                       (agop_o[1].sp == hold_agop_q[1].sp) &&
                                                       (agop_o[2].sp == hold_agop_q[2].sp));
                    for (int a = 0; a < 3; a++) begin
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_P, {2'b0, agu_hist_q[a][0][5:3]}) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_P: assert (agop_o[0].p == hold_agop_q[0].p);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_P: assert (agop_o[1].p == hold_agop_q[1].p);
                            else PIPE_HOLD_ANY_AGOP_2_P: assert (agop_o[2].p == hold_agop_q[2].p);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_M, {2'b0, agu_hist_q[a][0][2:0]}) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_M: assert (agop_o[0].m == hold_agop_q[0].m);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_M: assert (agop_o[1].m == hold_agop_q[1].m);
                            else PIPE_HOLD_ANY_AGOP_2_M: assert (agop_o[2].m == hold_agop_q[2].m);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_DJ, {2'b0, agu_hist_q[a][0][2:0]}) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_DJ: assert (agop_o[0].dj == hold_agop_q[0].dj);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_DJ: assert (agop_o[1].dj == hold_agop_q[1].dj);
                            else PIPE_HOLD_ANY_AGOP_2_DJ: assert (agop_o[2].dj == hold_agop_q[2].dj);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_DN, {2'b0, agu_hist_q[a][0][2:0]}) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_DN: assert (agop_o[0].dn == hold_agop_q[0].dn);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_DN: assert (agop_o[1].dn == hold_agop_q[1].dn);
                            else PIPE_HOLD_ANY_AGOP_2_DN: assert (agop_o[2].dn == hold_agop_q[2].dn);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_DC, {2'b0, agu_hist_q[a][0][2:0]}) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_DC: assert (agop_o[0].dc == hold_agop_q[0].dc);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_DC: assert (agop_o[1].dc == hold_agop_q[1].dc);
                            else PIPE_HOLD_ANY_AGOP_2_DC: assert (agop_o[2].dc == hold_agop_q[2].dc);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_DJ, ({2'b0, agu_hist_q[a][0][2:0]} + 5'd4) & 5'd7) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_DJH: assert (agop_o[0].djh == hold_agop_q[0].djh);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_DJH: assert (agop_o[1].djh == hold_agop_q[1].djh);
                            else PIPE_HOLD_ANY_AGOP_2_DJH: assert (agop_o[2].djh == hold_agop_q[2].djh);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_DN, ({2'b0, agu_hist_q[a][0][2:0]} + 5'd4) & 5'd7) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_DNH: assert (agop_o[0].dnh == hold_agop_q[0].dnh);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_DNH: assert (agop_o[1].dnh == hold_agop_q[1].dnh);
                            else PIPE_HOLD_ANY_AGOP_2_DNH: assert (agop_o[2].dnh == hold_agop_q[2].dnh);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_DC, ({2'b0, agu_hist_q[a][0][2:0]} + 5'd4) & 5'd7) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_DCH: assert (agop_o[0].dch == hold_agop_q[0].dch);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_DCH: assert (agop_o[1].dch == hold_agop_q[1].dch);
                            else PIPE_HOLD_ANY_AGOP_2_DCH: assert (agop_o[2].dch == hold_agop_q[2].dch);
                    end
`ifdef CT_RF_SCALAR_COVER_HOLD
                    // Keep witnesses under the same reset, validity and two-stall
                    // guard as the port checks. Each split can choose its target.
                    COV_HOLD_AFTER_RESET: cover (first_stall_q &&
                        any_code_const == make_code(CT_RC_SPC, 5'd4));
                    COV_HOLD_LONG: cover (stall_prev_q[1] && rd_valid_q[0] &&
                        a_code == any_code_const);
                    if (rd_valid_q[6] && sb_code == any_code_const) begin
                        COV_HOLD_SB_0_7: cover (any_code_const[4:3] == 2'd0);
                        COV_HOLD_SB_8_15: cover (any_code_const[4:3] == 2'd1);
                        COV_HOLD_SB_16_23: cover (any_code_const[4:3] == 2'd2);
                        COV_HOLD_SB_24_31: cover (any_code_const[4:3] == 2'd3);
                    end
                    COV_HOLD_S7: cover (rd_valid_q[6] &&
                        any_code_const == make_code(CT_RC_S, {3'b0, rd_hist_q[6][1:0]}));
                    if (rd_valid_q[0] && mv_code == any_code_const && st_code == any_code_const) begin
                        logic same_p, same_m, same_high;
                        same_p = 1'b1;
                        same_m = 1'b1;
                        same_high = 1'b1;
                        for (int a = 0; a < 3; a++) begin
                            same_p &= agu_valid_q[a][0] && agu_hist_q[a][0][5:3] == any_code_const[2:0];
                            same_m &= agu_valid_q[a][0] && agu_hist_q[a][0][2:0] == any_code_const[2:0];
                            same_high &= agu_valid_q[a][0] &&
                                (agu_hist_q[a][0][2:0] ^ 3'd4) == any_code_const[2:0];
                        end
                        if (a_code == any_code_const && b_code == any_code_const &&
                            rd_hist_q[0][13:9] == any_code_const[4:0] &&
                            {rd_hist_q[0][8:5], 1'b1} == any_code_const[4:0]) begin
                            // Odd VP selects this register for both halves.
                            COV_HOLD_VP_EVEN_0_7: cover (!rd_hist_q[0][4] && any_code_const[4:3] == 2'd0);
                            COV_HOLD_VP_ODD_0_7: cover (rd_hist_q[0][4] && any_code_const[4:3] == 2'd0);
                            COV_HOLD_VP_EVEN_8_15: cover (!rd_hist_q[0][4] && any_code_const[4:3] == 2'd1);
                            COV_HOLD_VP_ODD_8_15: cover (rd_hist_q[0][4] && any_code_const[4:3] == 2'd1);
                            COV_HOLD_VP_EVEN_16_23: cover (!rd_hist_q[0][4] && any_code_const[4:3] == 2'd2);
                            COV_HOLD_VP_ODD_16_23: cover (rd_hist_q[0][4] && any_code_const[4:3] == 2'd2);
                            COV_HOLD_VP_EVEN_24_31: cover (!rd_hist_q[0][4] && any_code_const[4:3] == 2'd3);
                            COV_HOLD_VP_ODD_24_31: cover (rd_hist_q[0][4] && any_code_const[4:3] == 2'd3);
                        end
                        COV_HOLD_R26: cover (any_code_const == make_code(CT_RC_R, 5'd26));
                        COV_HOLD_R27: cover (any_code_const == make_code(CT_RC_R, 5'd27));
                        COV_HOLD_R28: cover (any_code_const == make_code(CT_RC_R, 5'd28));
                        COV_HOLD_R29: cover (any_code_const == make_code(CT_RC_R, 5'd29));
                        COV_HOLD_R31: cover (any_code_const == make_code(CT_RC_R, 5'd31));
                        COV_HOLD_P: cover (same_p && any_code_const ==
                            make_code(CT_RC_P, {2'b0, rd_hist_q[0][24:22]}));
                        COV_HOLD_M: cover (same_m && cm_code == any_code_const);
                        COV_HOLD_DN: cover (same_m && any_code_const[8:5] == CT_RC_DN);
                        COV_HOLD_DNH: cover (same_high && any_code_const[8:5] == CT_RC_DN);
                        COV_HOLD_DJ: cover (same_m && any_code_const[8:5] == CT_RC_DJ);
                        COV_HOLD_DJH: cover (same_high && any_code_const[8:5] == CT_RC_DJ);
                        COV_HOLD_DC: cover (same_m && any_code_const[8:5] == CT_RC_DC);
                        COV_HOLD_DCH: cover (same_high && any_code_const[8:5] == CT_RC_DC);
                        COV_HOLD_S1: cover (any_code_const == make_code(CT_RC_S, {3'b0, rd_hist_q[0][3:2]}));
                        COV_HOLD_DP: cover (any_code_const == make_code(CT_RC_SPC, 5'd2));
                        COV_HOLD_LR: cover (any_code_const == make_code(CT_RC_SPC, 5'd4));
                        COV_HOLD_SP: cover (any_code_const == make_code(CT_RC_SPC, 5'd12));
                    end
`endif
                end
                if (rd_valid_q[0] && any_def_q && any_target_valid) begin
                    if (a_code == any_code_const)
                        RFS_RD_E1_ANY_A: assert (op_o.a[any_bit_const[4:0]] == any_ref_q);
                    if (b_code == any_code_const)
                        RFS_RD_E1_ANY_B: assert (op_o.b[any_bit_const[4:0]] == any_ref_q);
                    if (mv_code == any_code_const) begin
                        case (any_code_const[8:5])
                            CT_RC_R, CT_RC_P, CT_RC_M, CT_RC_DN, CT_RC_DJ,
                            CT_RC_DC, CT_RC_S, CT_RC_SPC:
                                RFS_RD_E1_ANY_MV: assert (op_o.mv[any_bit_const[4:0]] == any_ref_q);
                            default: begin end
                        endcase
                        if ((any_code_const[8:5] == CT_RC_M || any_code_const[8:5] == CT_RC_DJ) &&
                            any_bit_const == 19)
                            RFS_EXT_ANY_MV_SIGN: assert (op_o.mv[31:20] == {12{any_ref_q}});
                        if (any_code_const[8:5] == CT_RC_P)
                            RFS_EXT_ANY_MV_P: assert (op_o.mv[31:20] == '0);
                        if (any_code_const[8:5] == CT_RC_DN)
                            RFS_EXT_ANY_MV_DN: assert (op_o.mv[31:20] == '0);
                        if (any_code_const[8:5] == CT_RC_DC)
                            RFS_EXT_ANY_MV_DC: assert (op_o.mv[31:20] == '0);
                        if (any_code_const[8:5] == CT_RC_S)
                            RFS_EXT_ANY_MV_S: assert (op_o.mv[31:6] == '0);
                        if (any_code_const[8:5] == CT_RC_SPC && any_code_const[4:0] == 5'd12)
                            RFS_EXT_ANY_MV_SP: assert (op_o.mv[31:20] == '0);
                        if (any_code_const[8:5] == CT_RC_SPC && any_code_const[4:0] == 5'd4)
                            RFS_EXT_ANY_MV_LR: assert (op_o.mv[31:20] == '0);
                        if (any_code_const[8:5] == CT_RC_SPC && any_code_const[4:0] == 5'd2)
                            RFS_EXT_ANY_MV_DP: assert (op_o.mv[31:20] == '0);
                    end
                    if (st_code == any_code_const) begin
                        case (any_code_const[8:5])
                            CT_RC_R, CT_RC_P, CT_RC_M, CT_RC_DN, CT_RC_DJ,
                            CT_RC_DC, CT_RC_S, CT_RC_SPC:
                                RFS_RD_E1_ANY_ST: assert (op_o.st[any_bit_const[4:0]] == any_ref_q);
                            default: begin end
                        endcase
                        if ((any_code_const[8:5] == CT_RC_M || any_code_const[8:5] == CT_RC_DJ) &&
                            any_bit_const == 19)
                            RFS_EXT_ANY_ST_SIGN: assert (op_o.st[31:20] == {12{any_ref_q}});
                        if (any_code_const[8:5] == CT_RC_P)
                            RFS_EXT_ANY_ST_P: assert (op_o.st[31:20] == '0);
                        if (any_code_const[8:5] == CT_RC_DN)
                            RFS_EXT_ANY_ST_DN: assert (op_o.st[31:20] == '0);
                        if (any_code_const[8:5] == CT_RC_DC)
                            RFS_EXT_ANY_ST_DC: assert (op_o.st[31:20] == '0);
                        if (any_code_const[8:5] == CT_RC_S)
                            RFS_EXT_ANY_ST_S: assert (op_o.st[31:6] == '0);
                        if (any_code_const[8:5] == CT_RC_SPC && any_code_const[4:0] == 5'd12)
                            RFS_EXT_ANY_ST_SP: assert (op_o.st[31:20] == '0);
                        if (any_code_const[8:5] == CT_RC_SPC && any_code_const[4:0] == 5'd4)
                            RFS_EXT_ANY_ST_LR: assert (op_o.st[31:20] == '0);
                        if (any_code_const[8:5] == CT_RC_SPC && any_code_const[4:0] == 5'd2)
                            RFS_EXT_ANY_ST_DP: assert (op_o.st[31:20] == '0);
                    end
                    if (cm_code == any_code_const && any_code_const[8:5] == CT_RC_M)
                        RFS_RD_E1_ANY_CM: assert (op_o.cm[any_bit_const[4:0]] == any_ref_q);
                    if (any_code_const[8:5] == CT_RC_P &&
                        rd_hist_q[0][24:22] == any_code_const[2:0])
                        RFS_RD_E1_ANY_BP: assert (op_o.bp[any_bit_const[4:0]] == any_ref_q);
                    if (any_code_const[8:5] == CT_RC_S &&
                        rd_hist_q[0][3:2] == any_code_const[1:0])
                        RFS_RD_E1_ANY_S1: assert (op_o.s1[any_bit_const[2:0]] == any_ref_q);
                    if (any_code_const[8:5] == CT_RC_R &&
                        rd_hist_q[0][8:4] == any_code_const[4:0])
                        RFS_RD_PAIR_ANY_LOW: assert (op_o.vp[any_bit_const] == any_ref_q);
                    if (any_code_const[8:5] == CT_RC_R && any_code_const[0] &&
                        (rd_hist_q[0][8:4] == {any_code_const[4:1], 1'b0} ||
                         rd_hist_q[0][8:4] == any_code_const[4:0]))
                        RFS_RD_PAIR_ANY_HIGH: assert (op_o.vp[32 + any_bit_const] == any_ref_q);
                    if (any_code_const[8:5] == CT_RC_R &&
                        rd_hist_q[0][13:9] == any_code_const[4:0])
                        RFS_RD_E1_ANY_VC: assert (op_o.vc[any_bit_const[4:0]] == any_ref_q);
                end
                if (rd_valid_q[6] && any_def_q && any_target_valid) begin
                    if (sb_code == any_code_const && any_code_const[8:5] == CT_RC_R)
                        RFS_RD_E7_ANY_SB: assert (op_o.sb[any_bit_const[4:0]] == any_ref_q);
                    if (any_code_const[8:5] == CT_RC_S &&
                        rd_hist_q[6][1:0] == any_code_const[1:0])
                        RFS_RD_E7_ANY_S7: assert (op_o.s7[any_bit_const[2:0]] == any_ref_q);
                end
                if (any_def_q && any_target_valid) begin
                    if (any_code_const == make_code(CT_RC_R, 5'd26))
                        RFS_FIXED_ANY_R26: assert (op_o.r26[any_bit_const[4:0]] == any_ref_q);
                    if (any_code_const == make_code(CT_RC_R, 5'd27))
                        RFS_FIXED_ANY_R27: assert (op_o.r27[any_bit_const[4:0]] == any_ref_q);
                    if (any_code_const == make_code(CT_RC_R, 5'd28))
                        RFS_FIXED_ANY_R28: assert (op_o.r28[any_bit_const[4:0]] == any_ref_q);
                    if (any_code_const == make_code(CT_RC_R, 5'd29))
                        RFS_FIXED_ANY_R29: assert (op_o.r29[any_bit_const[4:0]] == any_ref_q);
                    if (any_code_const == make_code(CT_RC_R, 5'd31))
                        RFS_FIXED_ANY_R31: assert (op_o.r31[any_bit_const[4:0]] == any_ref_q);
                    if (any_code_const == make_code(CT_RC_SPC, 5'd4))
                        RFS_FIXED_ANY_LR: assert (op_o.lr[any_bit_const[4:0]] == any_ref_q);
                end
                if (rd_valid_q[0] && any_def_q && any_target_valid && model_ready_q &&
                    a_code == any_code_const)
                    RFS_WR_ANY: assert (op_o.a[any_bit_const[4:0]] == any_ref_q);
                if (rd_valid_q[0] && any_def_q && any_target_valid) begin
                    if (mv_code == any_code_const && any_code_const[8:5] == CT_RC_R)
                        RFS_RD_E1_ANY_MV_R: assert (op_o.mv[any_bit_const[4:0]] == any_ref_q);
                end
                if (any_def_q && any_target_valid) begin
                    RFS_RD_AGU_ANY_P: assert ((!agu_valid_q[0][0] ||
                        make_code(CT_RC_P, {2'b0, agu_hist_q[0][0][5:3]}) != any_code_const ||
                        agop_o[0].p[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[1][0] ||
                        make_code(CT_RC_P, {2'b0, agu_hist_q[1][0][5:3]}) != any_code_const ||
                        agop_o[1].p[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[2][0] ||
                        make_code(CT_RC_P, {2'b0, agu_hist_q[2][0][5:3]}) != any_code_const ||
                        agop_o[2].p[any_bit_const[4:0]] == any_ref_q));
                    RFS_RD_AGU_ANY_SP: assert ((!agu_valid_q[0][0] || any_code_const != make_code(CT_RC_SPC, 5'd12) ||
                        agop_o[0].sp[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[1][0] || any_code_const != make_code(CT_RC_SPC, 5'd12) ||
                        agop_o[1].sp[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[2][0] || any_code_const != make_code(CT_RC_SPC, 5'd12) ||
                        agop_o[2].sp[any_bit_const[4:0]] == any_ref_q));
                    if (any_code_const == make_code(CT_RC_SPC, 5'd12))
                        RFS_FIXED_ANY_AGOP_SP: assert (agop_o[0].sp[any_bit_const[4:0]] == any_ref_q &&
                                                       agop_o[1].sp[any_bit_const[4:0]] == any_ref_q &&
                                                       agop_o[2].sp[any_bit_const[4:0]] == any_ref_q);
                    RFS_RD_AGU_ANY_M: assert ((!agu_valid_q[0][0] ||
                        make_code(CT_RC_M, {2'b0, agu_hist_q[0][0][2:0]}) != any_code_const || agop_o[0].m[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[1][0] ||
                        make_code(CT_RC_M, {2'b0, agu_hist_q[1][0][2:0]}) != any_code_const || agop_o[1].m[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[2][0] ||
                        make_code(CT_RC_M, {2'b0, agu_hist_q[2][0][2:0]}) != any_code_const || agop_o[2].m[any_bit_const[4:0]] == any_ref_q));
                    RFS_RD_AGU_ANY_DJ: assert ((!agu_valid_q[0][0] ||
                        make_code(CT_RC_DJ, {2'b0, agu_hist_q[0][0][2:0]}) != any_code_const || agop_o[0].dj[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[1][0] ||
                        make_code(CT_RC_DJ, {2'b0, agu_hist_q[1][0][2:0]}) != any_code_const || agop_o[1].dj[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[2][0] ||
                        make_code(CT_RC_DJ, {2'b0, agu_hist_q[2][0][2:0]}) != any_code_const || agop_o[2].dj[any_bit_const[4:0]] == any_ref_q));
                    RFS_RD_AGU_ANY_DN: assert ((!agu_valid_q[0][0] ||
                        make_code(CT_RC_DN, {2'b0, agu_hist_q[0][0][2:0]}) != any_code_const || agop_o[0].dn[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[1][0] ||
                        make_code(CT_RC_DN, {2'b0, agu_hist_q[1][0][2:0]}) != any_code_const || agop_o[1].dn[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[2][0] ||
                        make_code(CT_RC_DN, {2'b0, agu_hist_q[2][0][2:0]}) != any_code_const || agop_o[2].dn[any_bit_const[4:0]] == any_ref_q));
                    RFS_RD_AGU_ANY_DC: assert ((!agu_valid_q[0][0] ||
                        make_code(CT_RC_DC, {2'b0, agu_hist_q[0][0][2:0]}) != any_code_const || agop_o[0].dc[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[1][0] ||
                        make_code(CT_RC_DC, {2'b0, agu_hist_q[1][0][2:0]}) != any_code_const || agop_o[1].dc[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[2][0] ||
                        make_code(CT_RC_DC, {2'b0, agu_hist_q[2][0][2:0]}) != any_code_const || agop_o[2].dc[any_bit_const[4:0]] == any_ref_q));
                    RFS_RD_AGU_ANY_DJH: assert ((!agu_valid_q[0][0] ||
                        make_code(CT_RC_DJ, ({2'b0, agu_hist_q[0][0][2:0]} + 5'd4) & 5'd7) != any_code_const || agop_o[0].djh[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[1][0] ||
                        make_code(CT_RC_DJ, ({2'b0, agu_hist_q[1][0][2:0]} + 5'd4) & 5'd7) != any_code_const || agop_o[1].djh[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[2][0] ||
                        make_code(CT_RC_DJ, ({2'b0, agu_hist_q[2][0][2:0]} + 5'd4) & 5'd7) != any_code_const || agop_o[2].djh[any_bit_const[4:0]] == any_ref_q));
                    RFS_RD_AGU_ANY_DNH: assert ((!agu_valid_q[0][0] ||
                        make_code(CT_RC_DN, ({2'b0, agu_hist_q[0][0][2:0]} + 5'd4) & 5'd7) != any_code_const || agop_o[0].dnh[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[1][0] ||
                        make_code(CT_RC_DN, ({2'b0, agu_hist_q[1][0][2:0]} + 5'd4) & 5'd7) != any_code_const || agop_o[1].dnh[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[2][0] ||
                        make_code(CT_RC_DN, ({2'b0, agu_hist_q[2][0][2:0]} + 5'd4) & 5'd7) != any_code_const || agop_o[2].dnh[any_bit_const[4:0]] == any_ref_q));
                    RFS_RD_AGU_ANY_DCH: assert ((!agu_valid_q[0][0] ||
                        make_code(CT_RC_DC, ({2'b0, agu_hist_q[0][0][2:0]} + 5'd4) & 5'd7) != any_code_const || agop_o[0].dch[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[1][0] ||
                        make_code(CT_RC_DC, ({2'b0, agu_hist_q[1][0][2:0]} + 5'd4) & 5'd7) != any_code_const || agop_o[1].dch[any_bit_const[4:0]] == any_ref_q) &&
                        (!agu_valid_q[2][0] ||
                        make_code(CT_RC_DC, ({2'b0, agu_hist_q[2][0][2:0]} + 5'd4) & 5'd7) != any_code_const || agop_o[2].dch[any_bit_const[4:0]] == any_ref_q));
                end
                if (rd_valid_q[0] && any_def_q && any_target_valid &&
                    mv_code == any_code_const)
                    RFS_WR_ANY_MV: assert (op_o.mv[any_bit_const[4:0]] == any_ref_q);
                if (rd_valid_q[0] && any_def_q && any_target_valid &&
                    st_code == any_code_const)
                    RFS_WR_ANY_ST: assert (op_o.st[any_bit_const[4:0]] == any_ref_q);
                if (rd_valid_q[0] && any_def_q && any_target_valid &&
                    cm_code == any_code_const)
                    RFS_WR_ANY_CM: assert (op_o.cm[any_bit_const[4:0]] == any_ref_q);
`endif
                if (rd_valid_q[0]) begin
                    if (!is_local(mv_code)) RFS_RD_OTHER_MV: assert (op_o.mv == '0);
                    if (!is_local(st_code)) RFS_RD_OTHER_ST: assert (op_o.st == '0);
                    if (!is_local(mv_code) || !is_local(st_code))
                        RFS_RD_OTHER: assert ((is_local(mv_code) || op_o.mv == '0) &&
                                              (is_local(st_code) || op_o.st == '0));
                end
`ifndef CHECK_ANY_TARGET
                if (model_ready_q && rd_valid_q[0] && rbw_def_q && a_code == {CT_RC_R, 5'd0})
                    PIPE_RBW: assert (op_o.a[0] == rbw_ref_q);
`endif
                if (!conflict_ambig) begin
                    RFS_GROUP: assert (!pipe_i.step || wb_conflict_o == group_drop || cross_drop);
                    RFS_CROSS: assert (!env_wr_ok ||
                        (!pipe_i.step || group_drop || wb_conflict_o == cross_drop));
                end
            end
        end
        if (!rst_n) begin
`ifdef CHECK_ANY_TARGET
            any_ref_q <= 1'b0;
            any_def_q <= 1'b1;
`endif
`ifndef CHECK_ANY_TARGET
            rbw_ref_q <= 1'b0;
            rbw_def_q <= 1'b1;
`endif
            rd_hist_q <= '0;
            rd_valid_q <= '0;
            agu_hist_q <= '0;
            agu_valid_q <= '0;
            seq_expect_q <= '0;
            reset_prev_q <= 1'b1;
            env_bad_q <= 1'b0;
            model_ready_q <= 1'b0;
            saw_reset_q <= 1'b1;
            stall_prev_q <= '0;
            first_stall_q <= 1'b0;
            hold_op_q <= '0;
            hold_agop_q <= '0;
        end else begin
            model_ready_q <= saw_reset_q;
            saw_reset_q <= saw_reset_q || !rst_n;
            reset_prev_q <= 1'b0;
`ifndef NO_ENV_ASSUME
            env_bad_q <= env_bad_q || !env_wr_ok || (pipe_i.iss && !pipe_i.step);
`else
            env_bad_q <= env_bad_q || (pipe_i.iss && !pipe_i.step);
`endif
            if (pipe_i.iss) seq_expect_q <= seq_expect_q + 4'd1;
            if (pipe_i.step) begin
                for (int k = 6; k > 0; k--) begin
                    rd_hist_q[k] <= rd_hist_q[k-1];
                    rd_valid_q[k] <= rd_valid_q[k-1];
                    for (int a = 0; a < 3; a++) begin
                        agu_hist_q[a][k] <= agu_hist_q[a][k-1];
                        agu_valid_q[a][k] <= agu_valid_q[a][k-1];
                    end
                end
                rd_hist_q[0] <= pipe_i.iss ? rd_i : '0;
                rd_valid_q[0] <= pipe_i.iss;
                for (int a = 0; a < 3; a++) begin
                    agu_hist_q[a][0] <= pipe_i.iss ? agrd_i[a] : '0;
                    agu_valid_q[a][0] <= pipe_i.iss;
                end
`ifdef CHECK_ANY_TARGET
                if (any_has && !any_ambig) begin
                    any_ref_q <= any_data;
                    any_def_q <= 1'b1;
                end else if (any_ambig) any_def_q <= 1'b0;
`endif
`ifndef CHECK_ANY_TARGET
                if (rbw_has && !rbw_ambig) begin
                    rbw_ref_q <= rbw_data;
                    rbw_def_q <= 1'b1;
                end else if (rbw_ambig) rbw_def_q <= 1'b0;
`endif
            end
            stall_prev_q <= {stall_prev_q[0], !pipe_i.step};
            first_stall_q <= reset_prev_q && !pipe_i.step;
            hold_op_q <= op_o;
            hold_agop_q <= agop_o;
        end
    end
`ifdef CT_RF_SCALAR_COVER
`ifdef CT_RF_SCALAR_COVER_ENV
    always_ff @(posedge clk) begin
        COV_ENV_STEP: cover (defined && rst_n && pipe_i.step);
        COV_ENV_EMPTY: cover (defined && rst_n && pipe_i.step && !pipe_i.iss);
        COV_ENV_STALL: cover (defined && rst_n && !pipe_i.step && stall_prev_q[0]);
    end
`endif
`ifdef CT_RF_SCALAR_COVER_WRITE
    always_ff @(posedge clk) begin
        COV_WRITE_R: cover (defined && rst_n && pipe_i.step && keep_wr[0] && wr_local[0] && wr_i[0].dst.cls == CT_RC_R);
        COV_WRITE_NARROW: cover (defined && rst_n && pipe_i.step &&
            ((keep_wr[7] && wr_local[7]) || (keep_wr[8] && wr_local[8])));
        COV_WRITE_AGU: cover (defined && rst_n && pipe_i.step &&
            (keep_ag[0][0] || keep_ag[1][0] || keep_ag[2][0]));
        COV_WRITE_DROP: cover (defined && rst_n && pipe_i.step &&
            (group_drop || cross_drop));
    end
`endif
`ifdef CT_RF_SCALAR_COVER_READ
    always_ff @(posedge clk) begin
        COV_READ_E1: cover (defined && rst_n && rd_valid_q[0]);
        COV_READ_E7: cover (defined && rst_n && rd_valid_q[6]);
        COV_READ_AGU: cover (defined && rst_n &&
            (agu_valid_q[0][0] || agu_valid_q[1][0] || agu_valid_q[2][0]));
    end
`endif
`ifdef CT_RF_SCALAR_COVER_CONFLICT
    logic [9:0] cover_wr_en;
    logic mixed_write_q;

    always_comb begin
        for (int n = 0; n < 10; n++)
            cover_wr_en[n] = wr_i[n].we;
    end

    always_ff @(posedge clk) begin
        // Two E7 writers collide on R1 while E1 changes R0 from zero to one.
        // No other writer participates. Do not constrain the conflict output here.
        mixed_write_q <= defined && rst_n && !env_bad_q && env_wr_ok &&
            pipe_i.step && pipe_i.iss && rd_i.a == 5'd0 &&
            cover_wr_en == 10'h091 && ag_we == '0 &&
            wr_code[0] == make_code(CT_RC_R, 5'd0) && wr_i[0].stg == 4'd1 &&
            wr_i[0].data == 32'd1 && rbw_def_q && !rbw_ref_q &&
            wr_code[4] == make_code(CT_RC_R, 5'd1) && wr_i[4].stg == 4'd7 &&
            wr_code[7] == wr_code[4] && wr_i[7].stg == 4'd7 &&
            wr_i[4].data[0] != wr_i[7].data[0] && wr_collision[4] && conflict_ambig &&
            keep_wr[0] && rbw_has && !rbw_ambig && rbw_data;
        // Require both live check enables on the very next cycle.
        COV_CONFLICT_OTHER_TARGET_RBW: cover (mixed_write_q && defined && rst_n &&
            !env_bad_q && model_ready_q && rd_valid_q[0] && rd_hist_q[0][52:48] == 5'd0 &&
            rbw_def_q && rbw_ref_q && op_o.a[0] &&
            pipe_i.step && cover_wr_en == '0 && ag_we == '0 && env_wr_ok &&
            !conflict_ambig && !expected_conflict && !wb_conflict_o);
        COV_CONFLICT: cover (defined && rst_n && pipe_i.step && !conflict_ambig && wb_conflict_o);
        COV_NO_CONFLICT: cover (defined && rst_n && pipe_i.step && !conflict_ambig && !wb_conflict_o);
        COV_CONFLICT_SAME_STAGE: cover (defined && rst_n && pipe_i.step &&
            wr_local[4] && wr_local[7] && wr_code[4] == make_code(CT_RC_R, 5'd0) &&
            wr_code[7] == wr_code[4] && wr_i[7].stg == 4'd7 &&
            wr_local[8] && wr_code[8] == wr_code[4] && wr_i[8].stg == 4'd2 &&
            !wr_group_keep[7] && !keep_wr[4] && keep_wr[8] && conflict_ambig);
        COV_CONFLICT_DIFFERENT_TARGETS: cover (defined && rst_n && pipe_i.step &&
            wr_local[0] && wr_local[1] && wr_code[0] != wr_code[1] &&
            !conflict_ambig && !wb_conflict_o);
        COV_CONFLICT_SCALAR_AGU: cover (defined && rst_n && pipe_i.step &&
            wr_local[0] && ag_we[0][0] && wr_code[0] == ag_code[0][0] && wr_collision[0]);
        COV_CONFLICT_AGU_AGU: cover (defined && rst_n && pipe_i.step &&
            ag_we[0][2] && ag_we[1][3] && ag_code[0][2] == ag_code[1][3] && ag_collision[0][2]);
        COV_CONFLICT_STALL: cover (defined && rst_n && !pipe_i.step &&
            (|wr_collision || |ag_collision) && !conflict_ambig && !wb_conflict_o);
    end
`endif
`ifdef CT_RF_SCALAR_COVER_RST
    always_ff @(posedge clk) begin
        COV_RESET: cover (!rst_n);
        COV_RESET_NEXT: cover (defined && rst_n && reset_prev_q);
    end
`endif
`endif

endmodule

bind ct_rf_scalar ct_rf_scalar_checks contract (.*);
/* verilator lint_on UNDRIVEN */
/* verilator lint_on IMPORTSTAR */
/* verilator lint_on DECLFILENAME */
