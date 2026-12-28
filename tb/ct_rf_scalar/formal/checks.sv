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
    localparam int T_R0 = 0;
    localparam int T_R1 = 1;
    localparam int T_R26 = 2;
    localparam int T_R27 = 3;
    localparam int T_R28 = 4;
    localparam int T_R29 = 5;
    localparam int T_R31 = 6;
    localparam int T_P0 = 7;
    localparam int T_M0 = 8;
    localparam int T_DN0 = 9;
    localparam int T_DJ0 = 10;
    localparam int T_DC0 = 11;
    localparam int T_DC4 = 12;
    localparam int T_DJ4 = 13;
    localparam int T_DN4 = 14;
    localparam int T_S0 = 15;
    localparam int T_SP = 16;
    localparam int T_LR = 17;
    localparam int T_DP = 18;
    localparam int T_COUNT = 19;

`ifdef CHECK_ANY_TARGET
    /* A symbolic architectural target covers every legal register and bit
       while retaining only one data bit in the model. */
    logic [8:0] any_code_const;
    logic [5:0] any_bit_const;
    logic any_ref_q, any_def_q;
    logic any_has, any_ambig, any_data;
    logic [3:0] any_best_stg;
    logic any_target_valid;
`endif

    logic defined;
    oxd_formal_reset_history reset_history (.clk(clk), .rst_n(rst_n), .defined_o(defined));

    /* One bit and one defined marker per representative register.  Every
       output field below has a dedicated check, while unselected registers
       remain abstract and do not enlarge the proof state. */
    logic [T_COUNT-1:0] ref_bit_q, ref_def_q;
    logic [T_COUNT-1:0] target_has, target_ambig, target_data, target_cross;
    logic [3:0] target_best_stg [0:T_COUNT-1];
    logic [8:0] target_code [0:T_COUNT-1];
    logic [8:0] wr_code [0:9];
    logic [9:0] wr_group_part, wr_group_keep, wr_local, keep_wr;
    logic [2:0][3:0] ag_we, keep_ag;
    logic [2:0][3:0][8:0] ag_code;
    logic [2:0][3:0][3:0] ag_stg;
    logic group_drop, cross_drop, group_ambig, cross_ambig;
    logic env_wr_ok, expected_conflict, conflict_ambig;
    logic [6:0][52:0] rd_hist_q;
    logic [6:0] rd_valid_q;
    logic [2:0][6:0][5:0] agu_hist_q;
    logic [2:0][6:0] agu_valid_q;
    logic [3:0] seq_expect_q;
    logic reset_prev_q, env_bad_q;
    logic [T_COUNT-1:0] last_has_q, last_ambig_q, last_data_q, last_cross_q;
    logic last_group_drop_q, last_cross_drop_q;
    logic model_ready_q, saw_reset_q;
    logic [2:0] stall_prev_q;
    ct_op_t hold_op_q;
    ct_agop_t [2:0] hold_agop_q;

    function automatic logic [8:0] make_code(input logic [3:0] cls, input logic [4:0] idx);
        make_code = {cls, idx};
    endfunction

    function automatic logic [8:0] target_for(input integer t);
        begin
            case (t)
                T_R0: target_for = make_code(CT_RC_R, 5'd0);
                T_R1: target_for = make_code(CT_RC_R, 5'd1);
                T_R26: target_for = make_code(CT_RC_R, 5'd26);
                T_R27: target_for = make_code(CT_RC_R, 5'd27);
                T_R28: target_for = make_code(CT_RC_R, 5'd28);
                T_R29: target_for = make_code(CT_RC_R, 5'd29);
                T_R31: target_for = make_code(CT_RC_R, 5'd31);
                T_P0: target_for = make_code(CT_RC_P, 5'd0);
                T_M0: target_for = make_code(CT_RC_M, 5'd0);
                T_DN0: target_for = make_code(CT_RC_DN, 5'd0);
                T_DJ0: target_for = make_code(CT_RC_DJ, 5'd0);
                T_DC0: target_for = make_code(CT_RC_DC, 5'd0);
                T_DC4: target_for = make_code(CT_RC_DC, 5'd4);
                T_DJ4: target_for = make_code(CT_RC_DJ, 5'd4);
                T_DN4: target_for = make_code(CT_RC_DN, 5'd4);
                T_S0: target_for = make_code(CT_RC_S, 5'd0);
                T_SP: target_for = make_code(CT_RC_SPC, 5'd12);
                T_LR: target_for = make_code(CT_RC_SPC, 5'd4);
                default: target_for = make_code(CT_RC_SPC, 5'd2);
            endcase
        end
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
`ifdef ANY_R_0_7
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

    function automatic logic write_bit(input integer t, input integer n);
        case (t)
            T_M0, T_DN0, T_DN4, T_DJ0, T_DJ4, T_DC0, T_DC4, T_SP, T_LR, T_DP: write_bit = wr_i[n].data[19];
            T_S0: write_bit = wr_i[n].data[5];
            default: write_bit = wr_i[n].data[0];
        endcase
    endfunction

    function automatic logic agu_bit(input integer t, input integer a, input integer k);
        case (k)
            1: agu_bit = agwr_i[a].ptr[19];
            2: agu_bit = agwr_i[a].dc[19];
            3: agu_bit = agwr_i[a].dch[19];
            default: agu_bit = agwr_i[a].ptr[0];
        endcase
        if (t == T_SP) agu_bit = agwr_i[a].ptr[19];
    endfunction

    always_comb begin
`ifdef CHECK_ANY_TARGET
        any_target_valid = target_in_split(any_code_const) &&
                           (code_width(any_code_const) != 0) &&
                           (any_bit_const < code_width(any_code_const));
        any_has = 1'b0;
        any_ambig = 1'b0;
        any_data = any_ref_q;
        any_best_stg = 4'hf;
`endif
`ifndef CHECK_ANY_TARGET
        for (int t = 0; t < T_COUNT; t++) begin
            target_code[t] = target_for(t);
            target_has[t] = 1'b0;
            target_ambig[t] = 1'b0;
            target_data[t] = ref_bit_q[t];
            target_best_stg[t] = 4'hf;
        end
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

        group_ambig = 1'b0;
        for (int n = 0; n < 10; n++)
            for (int k = n + 1; k < 10; k++)
                group_ambig |= wr_group_part[n] && wr_group_part[k] &&
                    ((n <= 2 && k <= 2) || (n >= 3 && n <= 6 && k >= 3 && k <= 6) ||
                     (n >= 7 && n <= 8 && k >= 7 && k <= 8)) &&
                    wr_code[n] == wr_code[k] &&
                    writer_stage(n) == writer_stage(k);
        cross_ambig = 1'b0;
        for (int n = 0; n < 10; n++)
            for (int k = n + 1; k < 10; k++)
                cross_ambig |= keep_wr[n] && keep_wr[k] && wr_local[n] && wr_local[k] &&
                    wr_code[n] == wr_code[k] && writer_stage(n) == writer_stage(k);
        for (int a = 0; a < 3; a++) begin
            for (int k = 0; k < 4; k++) begin
                for (int n = 0; n < 10; n++)
                    cross_ambig |= keep_wr[n] && wr_local[n] && keep_ag[a][k] &&
                        wr_code[n] == ag_code[a][k] && writer_stage(n) == ag_stg[a][k];
                for (int b = a; b < 3; b++)
                    for (int j = (b == a ? k + 1 : 0); j < 4; j++)
                        cross_ambig |= keep_ag[a][k] && keep_ag[b][j] &&
                            ag_code[a][k] == ag_code[b][j] && ag_stg[a][k] == ag_stg[b][j];
            end
        end
        conflict_ambig = group_ambig || cross_ambig;
        expected_conflict = pipe_i.step && (group_drop || cross_drop);
        if (conflict_ambig) expected_conflict = 1'b0;

`ifndef CHECK_ANY_TARGET
        for (int t = 0; t < T_COUNT; t++) begin
            for (int n = 0; n < 10; n++) begin
                if (keep_wr[n] && wr_local[n] && wr_code[n] == target_code[t]) begin
                    if (!target_has[t] || writer_stage(n) < target_best_stg[t]) begin
                        target_has[t] = 1'b1;
                        target_best_stg[t] = writer_stage(n);
                        target_data[t] = write_bit(t, n);
                    end else if (writer_stage(n) == target_best_stg[t]) target_ambig[t] = 1'b1;
                end
            end
            for (int a = 0; a < 3; a++) begin
                for (int k = 0; k < 4; k++) begin
                    if (keep_ag[a][k] && ag_code[a][k] == target_code[t]) begin
                        if (!target_has[t] || ag_stg[a][k] < target_best_stg[t]) begin
                            target_has[t] = 1'b1;
                            target_best_stg[t] = ag_stg[a][k];
                            target_data[t] = agu_bit(t, a, k);
                        end else if (ag_stg[a][k] == target_best_stg[t]) target_ambig[t] = 1'b1;
                    end
                end
            end
        end
`endif

`ifdef CHECK_ANY_TARGET
        for (int n = 0; n < 10; n++) begin
            if (keep_wr[n] && wr_local[n] && wr_code[n] == any_code_const) begin
                if (!any_has || writer_stage(n) < any_best_stg) begin
                    any_has = 1'b1;
                    any_best_stg = writer_stage(n);
                    any_data = write_bit_any(n);
                end else if (writer_stage(n) == any_best_stg) any_ambig = 1'b1;
            end
        end
        for (int a = 0; a < 3; a++) begin
            for (int k = 0; k < 4; k++) begin
                if (keep_ag[a][k] && ag_code[a][k] == any_code_const) begin
                    if (!any_has || ag_stg[a][k] < any_best_stg) begin
                        any_has = 1'b1;
                        any_best_stg = ag_stg[a][k];
                        any_data = agu_bit_any(a, k);
                    end else if (ag_stg[a][k] == any_best_stg) any_ambig = 1'b1;
                end
            end
        end
`endif

        target_cross = '0;
`ifndef CHECK_ANY_TARGET
        for (int n = 0; n < 10; n++) begin
            if (keep_wr[n] && wr_local[n] && wr_code[n] == target_code[T_R0]) begin
                for (int k = 0; k < 10; k++) begin
                    if (wr_i[k].we && wr_code[k] == wr_code[n] &&
                        ((!wr_group_keep[k] && wr_group_part[k]) ||
                         (wr_group_keep[k] && wr_local[k] &&
                          writer_stage(k) != writer_stage(n))))
                        target_cross[T_R0] = 1'b1;
                end
                for (int a = 0; a < 3; a++)
                    for (int k = 0; k < 4; k++)
                        if (ag_we[a][k] && ag_code[a][k] == wr_code[n] &&
                            ag_stg[a][k] != writer_stage(n))
                            target_cross[T_R0] = 1'b1;
            end
        end
        for (int a = 0; a < 3; a++) begin
            for (int k = 0; k < 4; k++) begin
                if (keep_ag[a][k] && ag_code[a][k] == target_code[T_R0]) begin
                    for (int n = 0; n < 10; n++)
                        if (keep_wr[n] && wr_local[n] && wr_code[n] == ag_code[a][k] &&
                            writer_stage(n) != ag_stg[a][k])
                            target_cross[T_R0] = 1'b1;
                    for (int b = 0; b < 3; b++)
                        for (int j = 0; j < 4; j++)
                            if (ag_we[b][j] && ag_code[b][j] == ag_code[a][k] &&
                                ag_stg[b][j] != ag_stg[a][k])
                                target_cross[T_R0] = 1'b1;
                end
            end
        end
        if (target_ambig[T_R0]) target_cross[T_R0] = 1'b0;
        for (int n = 0; n < 10; n++) begin
            if (keep_wr[n] && wr_local[n] && wr_code[n] == target_code[T_P0]) begin
                for (int a = 0; a < 3; a++)
                    for (int k = 0; k < 4; k++)
                        if (ag_we[a][k] && ag_code[a][k] == wr_code[n] &&
                            ag_stg[a][k] != writer_stage(n))
                            target_cross[T_P0] = 1'b1;
            end
        end
        for (int a = 0; a < 3; a++)
            for (int k = 0; k < 4; k++)
                if (keep_ag[a][k] && ag_code[a][k] == target_code[T_P0])
                    for (int n = 0; n < 10; n++)
                        if (keep_wr[n] && wr_local[n] && wr_code[n] == ag_code[a][k] &&
                            writer_stage(n) != ag_stg[a][k])
                            target_cross[T_P0] = 1'b1;
        if (target_ambig[T_P0]) target_cross[T_P0] = 1'b0;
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

    function automatic logic [31:0] ext32(input integer t, input logic bit_value);
        if (t == T_M0 || t == T_DJ0) ext32 = {{12{bit_value}}, 19'b0, bit_value};
        else ext32 = {31'b0, bit_value};
    endfunction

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
                RFS_CONFLICT_DROP: assert (wb_conflict_o == expected_conflict);
                RFS_CONFLICT_NO_DROP: assert (expected_conflict || !wb_conflict_o);
                RFS_CONFLICT_STALL: assert (pipe_i.step || !wb_conflict_o);
            end
            if (reset_prev_q) begin
                RFS_RST: assert (op_o == '0 && agop_o == '0);
                PIPE_RST: assert (op_o.a == '0 && op_o.b == '0 &&
                                  op_o.mv == '0 && op_o.st == '0);
            end
            if (rst_n && !pipe_i.step && model_ready_q) begin
                PIPE_OPND_HOLD_A: assert (op_o.a[0] == hold_op_q.a[0]);
                PIPE_OPND_HOLD_B: assert (op_o.b[0] == hold_op_q.b[0]);
                PIPE_OPND_HOLD_MV: assert (op_o.mv[0] == hold_op_q.mv[0]);
                PIPE_OPND_HOLD_ST: assert (op_o.st[0] == hold_op_q.st[0]);
                PIPE_OPND_HOLD_BP: assert (op_o.bp[0] == hold_op_q.bp[0]);
                PIPE_OPND_HOLD_CM: assert (op_o.cm[19] == hold_op_q.cm[19]);
                PIPE_OPND_HOLD_R26: assert (op_o.r26[0] == hold_op_q.r26[0]);
                PIPE_OPND_HOLD_R27: assert (op_o.r27[0] == hold_op_q.r27[0]);
                PIPE_OPND_HOLD_R28: assert (op_o.r28[0] == hold_op_q.r28[0]);
                PIPE_OPND_HOLD_R29: assert (op_o.r29[0] == hold_op_q.r29[0]);
                PIPE_OPND_HOLD_R31: assert (op_o.r31[0] == hold_op_q.r31[0]);
                PIPE_OPND_HOLD_LR: assert (op_o.lr[19] == hold_op_q.lr[19]);
                PIPE_OPND_HOLD_SB: assert (op_o.sb[0] == hold_op_q.sb[0]);
                PIPE_OPND_HOLD_VC: assert (op_o.vc[0] == hold_op_q.vc[0]);
                PIPE_OPND_HOLD_VP_LOW: assert (op_o.vp[0] == hold_op_q.vp[0]);
                PIPE_OPND_HOLD_VP_HIGH: assert (op_o.vp[32] == hold_op_q.vp[32]);
                PIPE_OPND_HOLD_S1: assert (op_o.s1[5] == hold_op_q.s1[5]);
                PIPE_OPND_HOLD_S7: assert (op_o.s7[5] == hold_op_q.s7[5]);
                PIPE_AGOP_HOLD_0_P_0: assert (agop_o[0].p[0] == hold_agop_q[0].p[0]);
                PIPE_AGOP_HOLD_0_SP_19: assert (agop_o[0].sp[19] == hold_agop_q[0].sp[19]);
                PIPE_AGOP_HOLD_0_M_19: assert (agop_o[0].m[19] == hold_agop_q[0].m[19]);
                PIPE_AGOP_HOLD_0_DJ_19: assert (agop_o[0].dj[19] == hold_agop_q[0].dj[19]);
                PIPE_AGOP_HOLD_0_DN_19: assert (agop_o[0].dn[19] == hold_agop_q[0].dn[19]);
                PIPE_AGOP_HOLD_0_DC_19: assert (agop_o[0].dc[19] == hold_agop_q[0].dc[19]);
                PIPE_AGOP_HOLD_0_DJH_19: assert (agop_o[0].djh[19] == hold_agop_q[0].djh[19]);
                PIPE_AGOP_HOLD_0_DNH_19: assert (agop_o[0].dnh[19] == hold_agop_q[0].dnh[19]);
                PIPE_AGOP_HOLD_0_DCH_19: assert (agop_o[0].dch[19] == hold_agop_q[0].dch[19]);
                PIPE_AGOP_HOLD_1_P_0: assert (agop_o[1].p[0] == hold_agop_q[1].p[0]);
                PIPE_AGOP_HOLD_1_SP_19: assert (agop_o[1].sp[19] == hold_agop_q[1].sp[19]);
                PIPE_AGOP_HOLD_1_M_19: assert (agop_o[1].m[19] == hold_agop_q[1].m[19]);
                PIPE_AGOP_HOLD_1_DJ_19: assert (agop_o[1].dj[19] == hold_agop_q[1].dj[19]);
                PIPE_AGOP_HOLD_1_DN_19: assert (agop_o[1].dn[19] == hold_agop_q[1].dn[19]);
                PIPE_AGOP_HOLD_1_DC_19: assert (agop_o[1].dc[19] == hold_agop_q[1].dc[19]);
                PIPE_AGOP_HOLD_1_DJH_19: assert (agop_o[1].djh[19] == hold_agop_q[1].djh[19]);
                PIPE_AGOP_HOLD_1_DNH_19: assert (agop_o[1].dnh[19] == hold_agop_q[1].dnh[19]);
                PIPE_AGOP_HOLD_1_DCH_19: assert (agop_o[1].dch[19] == hold_agop_q[1].dch[19]);
                PIPE_AGOP_HOLD_2_P_0: assert (agop_o[2].p[0] == hold_agop_q[2].p[0]);
                PIPE_AGOP_HOLD_2_SP_19: assert (agop_o[2].sp[19] == hold_agop_q[2].sp[19]);
                PIPE_AGOP_HOLD_2_M_19: assert (agop_o[2].m[19] == hold_agop_q[2].m[19]);
                PIPE_AGOP_HOLD_2_DJ_19: assert (agop_o[2].dj[19] == hold_agop_q[2].dj[19]);
                PIPE_AGOP_HOLD_2_DN_19: assert (agop_o[2].dn[19] == hold_agop_q[2].dn[19]);
                PIPE_AGOP_HOLD_2_DC_19: assert (agop_o[2].dc[19] == hold_agop_q[2].dc[19]);
                PIPE_AGOP_HOLD_2_DJH_19: assert (agop_o[2].djh[19] == hold_agop_q[2].djh[19]);
                PIPE_AGOP_HOLD_2_DNH_19: assert (agop_o[2].dnh[19] == hold_agop_q[2].dnh[19]);
                PIPE_AGOP_HOLD_2_DCH_19: assert (agop_o[2].dch[19] == hold_agop_q[2].dch[19]);
            end
            if (rst_n && !env_bad_q) begin
                logic [8:0] a_code, b_code, mv_code, st_code, cm_code, sb_code;
                logic [T_COUNT-1:0] e1_ref_q, e1_def_q;
                a_code = make_code(CT_RC_R, rd_hist_q[0][52:48]);
                b_code = make_code(CT_RC_R, rd_hist_q[0][47:43]);
                mv_code = rd_hist_q[0][42:34];
                st_code = rd_hist_q[0][33:25];
                cm_code = make_code(CT_RC_M, {2'b0, rd_hist_q[0][21:19]});
                sb_code = make_code(CT_RC_R, rd_hist_q[6][18:14]);
                /* The sampled op_o and rd_hist_q[0] are the previous
                   cycle's packet.  At this edge ref_bit_q already denotes
                   the state after that packet's writeback, so E1 reads use
                   the current model state rather than a delayed snapshot. */
                e1_ref_q = ref_bit_q;
                e1_def_q = ref_def_q;
`ifdef CHECK_ANY_TARGET
                if (model_ready_q && !pipe_i.step && any_target_valid) begin
                    if (rd_valid_q[0] && a_code == any_code_const)
                        PIPE_HOLD_ANY_A: assert (op_o.a[any_bit_const[4:0]] == hold_op_q.a[any_bit_const[4:0]]);
                    if (rd_valid_q[0] && b_code == any_code_const)
                        PIPE_HOLD_ANY_B: assert (op_o.b[any_bit_const[4:0]] == hold_op_q.b[any_bit_const[4:0]]);
                    if (rd_valid_q[0] && mv_code == any_code_const)
                        PIPE_HOLD_ANY_MV: assert (op_o.mv[any_bit_const[4:0]] == hold_op_q.mv[any_bit_const[4:0]]);
                    if (rd_valid_q[0] && st_code == any_code_const)
                        PIPE_HOLD_ANY_ST: assert (op_o.st[any_bit_const[4:0]] == hold_op_q.st[any_bit_const[4:0]]);
                    if (rd_valid_q[0] && any_code_const[8:5] == CT_RC_P &&
                        rd_hist_q[0][24:22] == any_code_const[2:0])
                        PIPE_HOLD_ANY_BP: assert (op_o.bp[any_bit_const[4:0]] == hold_op_q.bp[any_bit_const[4:0]]);
                    if (rd_valid_q[0] && cm_code == any_code_const)
                        PIPE_HOLD_ANY_CM: assert (op_o.cm[any_bit_const[4:0]] == hold_op_q.cm[any_bit_const[4:0]]);
                    if (rd_valid_q[0] && any_code_const[8:5] == CT_RC_S &&
                        rd_hist_q[0][3:2] == any_code_const[1:0])
                        PIPE_HOLD_ANY_S1: assert (op_o.s1[any_bit_const[2:0]] == hold_op_q.s1[any_bit_const[2:0]]);
                    if (rd_valid_q[0] && any_code_const[8:5] == CT_RC_R &&
                        rd_hist_q[0][13:9] == any_code_const[4:0])
                        PIPE_HOLD_ANY_VC: assert (op_o.vc[any_bit_const[4:0]] == hold_op_q.vc[any_bit_const[4:0]]);
                    if (rd_valid_q[0] && any_code_const[8:5] == CT_RC_R &&
                        rd_hist_q[0][8:4] == any_code_const[4:0]) begin
                        PIPE_HOLD_ANY_VP_LOW: assert (op_o.vp[any_bit_const] == hold_op_q.vp[any_bit_const]);
                        if (any_code_const[0])
                            PIPE_HOLD_ANY_VP_HIGH: assert (op_o.vp[6'd32 + any_bit_const] ==
                                                           hold_op_q.vp[6'd32 + any_bit_const]);
                    end
                    if (rd_valid_q[6] && sb_code == any_code_const)
                        PIPE_HOLD_ANY_SB: assert (op_o.sb[any_bit_const[4:0]] == hold_op_q.sb[any_bit_const[4:0]]);
                    if (rd_valid_q[6] && any_code_const[8:5] == CT_RC_S &&
                        rd_hist_q[6][1:0] == any_code_const[1:0])
                        PIPE_HOLD_ANY_S7: assert (op_o.s7[any_bit_const[2:0]] == hold_op_q.s7[any_bit_const[2:0]]);
                    if (any_code_const == make_code(CT_RC_R, 5'd26))
                        PIPE_HOLD_ANY_R26: assert (op_o.r26[any_bit_const[4:0]] == hold_op_q.r26[any_bit_const[4:0]]);
                    if (any_code_const == make_code(CT_RC_R, 5'd27))
                        PIPE_HOLD_ANY_R27: assert (op_o.r27[any_bit_const[4:0]] == hold_op_q.r27[any_bit_const[4:0]]);
                    if (any_code_const == make_code(CT_RC_R, 5'd28))
                        PIPE_HOLD_ANY_R28: assert (op_o.r28[any_bit_const[4:0]] == hold_op_q.r28[any_bit_const[4:0]]);
                    if (any_code_const == make_code(CT_RC_R, 5'd29))
                        PIPE_HOLD_ANY_R29: assert (op_o.r29[any_bit_const[4:0]] == hold_op_q.r29[any_bit_const[4:0]]);
                    if (any_code_const == make_code(CT_RC_R, 5'd31))
                        PIPE_HOLD_ANY_R31: assert (op_o.r31[any_bit_const[4:0]] == hold_op_q.r31[any_bit_const[4:0]]);
                    if (any_code_const == make_code(CT_RC_SPC, 5'd4))
                        PIPE_HOLD_ANY_LR: assert (op_o.lr[any_bit_const[4:0]] == hold_op_q.lr[any_bit_const[4:0]]);
                    if (any_code_const == make_code(CT_RC_SPC, 5'd12))
                        PIPE_HOLD_ANY_AGOP_SP: assert ((agop_o[0].sp[any_bit_const[4:0]] == hold_agop_q[0].sp[any_bit_const[4:0]]) &&
                                                       (agop_o[1].sp[any_bit_const[4:0]] == hold_agop_q[1].sp[any_bit_const[4:0]]) &&
                                                       (agop_o[2].sp[any_bit_const[4:0]] == hold_agop_q[2].sp[any_bit_const[4:0]]));
                    for (int a = 0; a < 3; a++) begin
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_P, {2'b0, agu_hist_q[a][0][5:3]}) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_P: assert (agop_o[0].p[any_bit_const[4:0]] == hold_agop_q[0].p[any_bit_const[4:0]]);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_P: assert (agop_o[1].p[any_bit_const[4:0]] == hold_agop_q[1].p[any_bit_const[4:0]]);
                            else PIPE_HOLD_ANY_AGOP_2_P: assert (agop_o[2].p[any_bit_const[4:0]] == hold_agop_q[2].p[any_bit_const[4:0]]);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_M, {2'b0, agu_hist_q[a][0][2:0]}) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_M: assert (agop_o[0].m[any_bit_const[4:0]] == hold_agop_q[0].m[any_bit_const[4:0]]);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_M: assert (agop_o[1].m[any_bit_const[4:0]] == hold_agop_q[1].m[any_bit_const[4:0]]);
                            else PIPE_HOLD_ANY_AGOP_2_M: assert (agop_o[2].m[any_bit_const[4:0]] == hold_agop_q[2].m[any_bit_const[4:0]]);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_DJ, {2'b0, agu_hist_q[a][0][2:0]}) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_DJ: assert (agop_o[0].dj[any_bit_const[4:0]] == hold_agop_q[0].dj[any_bit_const[4:0]]);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_DJ: assert (agop_o[1].dj[any_bit_const[4:0]] == hold_agop_q[1].dj[any_bit_const[4:0]]);
                            else PIPE_HOLD_ANY_AGOP_2_DJ: assert (agop_o[2].dj[any_bit_const[4:0]] == hold_agop_q[2].dj[any_bit_const[4:0]]);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_DN, {2'b0, agu_hist_q[a][0][2:0]}) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_DN: assert (agop_o[0].dn[any_bit_const[4:0]] == hold_agop_q[0].dn[any_bit_const[4:0]]);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_DN: assert (agop_o[1].dn[any_bit_const[4:0]] == hold_agop_q[1].dn[any_bit_const[4:0]]);
                            else PIPE_HOLD_ANY_AGOP_2_DN: assert (agop_o[2].dn[any_bit_const[4:0]] == hold_agop_q[2].dn[any_bit_const[4:0]]);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_DC, {2'b0, agu_hist_q[a][0][2:0]}) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_DC: assert (agop_o[0].dc[any_bit_const[4:0]] == hold_agop_q[0].dc[any_bit_const[4:0]]);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_DC: assert (agop_o[1].dc[any_bit_const[4:0]] == hold_agop_q[1].dc[any_bit_const[4:0]]);
                            else PIPE_HOLD_ANY_AGOP_2_DC: assert (agop_o[2].dc[any_bit_const[4:0]] == hold_agop_q[2].dc[any_bit_const[4:0]]);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_DJ, ({2'b0, agu_hist_q[a][0][2:0]} + 5'd4) & 5'd7) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_DJH: assert (agop_o[0].djh[any_bit_const[4:0]] == hold_agop_q[0].djh[any_bit_const[4:0]]);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_DJH: assert (agop_o[1].djh[any_bit_const[4:0]] == hold_agop_q[1].djh[any_bit_const[4:0]]);
                            else PIPE_HOLD_ANY_AGOP_2_DJH: assert (agop_o[2].djh[any_bit_const[4:0]] == hold_agop_q[2].djh[any_bit_const[4:0]]);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_DN, ({2'b0, agu_hist_q[a][0][2:0]} + 5'd4) & 5'd7) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_DNH: assert (agop_o[0].dnh[any_bit_const[4:0]] == hold_agop_q[0].dnh[any_bit_const[4:0]]);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_DNH: assert (agop_o[1].dnh[any_bit_const[4:0]] == hold_agop_q[1].dnh[any_bit_const[4:0]]);
                            else PIPE_HOLD_ANY_AGOP_2_DNH: assert (agop_o[2].dnh[any_bit_const[4:0]] == hold_agop_q[2].dnh[any_bit_const[4:0]]);
                        if (agu_valid_q[a][0] &&
                            make_code(CT_RC_DC, ({2'b0, agu_hist_q[a][0][2:0]} + 5'd4) & 5'd7) == any_code_const)
                            if (a == 0) PIPE_HOLD_ANY_AGOP_0_DCH: assert (agop_o[0].dch[any_bit_const[4:0]] == hold_agop_q[0].dch[any_bit_const[4:0]]);
                            else if (a == 1) PIPE_HOLD_ANY_AGOP_1_DCH: assert (agop_o[1].dch[any_bit_const[4:0]] == hold_agop_q[1].dch[any_bit_const[4:0]]);
                            else PIPE_HOLD_ANY_AGOP_2_DCH: assert (agop_o[2].dch[any_bit_const[4:0]] == hold_agop_q[2].dch[any_bit_const[4:0]]);
                    end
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
                        rd_hist_q[0][8:4] == {any_code_const[4:1], 1'b0})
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
`ifndef CHECK_ANY_TARGET
                    if (e1_def_q[T_R0] && a_code == target_for(T_R0)) begin
                        RFS_RD_E1_A: assert (op_o.a[0] == e1_ref_q[T_R0]);
                    end
                    if (e1_def_q[T_R0] && b_code == target_for(T_R0))
                        RFS_RD_E1_B: assert (op_o.b[0] == e1_ref_q[T_R0]);
                    if (e1_def_q[T_R1] && b_code == target_for(T_R1))
                        RFS_RD_E1_B1: assert (op_o.b[0] == e1_ref_q[T_R1]);
                    if (e1_def_q[T_R0] && rd_hist_q[0][13:9] == 0)
                        RFS_RD_E1_VC: assert (op_o.vc[0] == e1_ref_q[T_R0]);
                    if (e1_def_q[T_S0] && rd_hist_q[0][3:2] == 0)
                        RFS_RD_E1_S1: assert (op_o.s1[5] == e1_ref_q[T_S0]);
                    if (e1_def_q[T_R0] && rd_hist_q[0][8:4] == 0)
                        RFS_RD_PAIR_LOW: assert (op_o.vp[0] == e1_ref_q[T_R0]);
                    if (e1_def_q[T_R0] && e1_def_q[T_R1] && rd_hist_q[0][8:4] == 0)
                        RFS_RD_PAIR: assert (op_o.vp[32] == e1_ref_q[T_R1]);
`endif
                    if (!is_local(mv_code)) RFS_RD_OTHER_MV: assert (op_o.mv == '0);
                    if (!is_local(st_code)) RFS_RD_OTHER_ST: assert (op_o.st == '0);
                    if (!is_local(mv_code) || !is_local(st_code))
                        RFS_RD_OTHER: assert ((is_local(mv_code) || op_o.mv == '0) &&
                                              (is_local(st_code) || op_o.st == '0));
`ifndef CHECK_ANY_TARGET
                    if (e1_def_q[T_R0] && mv_code == target_for(T_R0))
                        RFS_RD_E1_MV_R: assert (op_o.mv[0] == e1_ref_q[T_R0]);
                    if (e1_def_q[T_P0] && mv_code == target_for(T_P0))
                        RFS_RD_E1_MV_P: assert (op_o.mv[0] == e1_ref_q[T_P0]);
                    if (e1_def_q[T_M0] && mv_code == target_for(T_M0)) begin
                        RFS_RD_E1_MV_M: assert (op_o.mv[19] == e1_ref_q[T_M0]);
                        RFS_EXT: assert (op_o.mv[31:20] == {12{e1_ref_q[T_M0]}});
                        RFS_EXT_MV_M: assert (op_o.mv[31:20] == {12{e1_ref_q[T_M0]}});
                    end
                    if (e1_def_q[T_DN0] && mv_code == target_for(T_DN0)) begin
                        RFS_RD_E1_MV_DN: assert (op_o.mv[19] == e1_ref_q[T_DN0]);
                        RFS_EXT_MV_DN: assert (op_o.mv[31:20] == '0);
                    end
                    if (e1_def_q[T_DJ0] && mv_code == target_for(T_DJ0)) begin
                        RFS_RD_E1_MV_DJ: assert (op_o.mv[19] == e1_ref_q[T_DJ0]);
                        RFS_EXT_MV_DJ: assert (op_o.mv[31:20] == {12{e1_ref_q[T_DJ0]}});
                    end
                    if (e1_def_q[T_DC0] && mv_code == target_for(T_DC0))
                        RFS_RD_E1_MV_DC: assert (op_o.mv[19] == e1_ref_q[T_DC0]);
                    if (e1_def_q[T_S0] && mv_code == target_for(T_S0))
                        RFS_RD_E1_MV_S: assert (op_o.mv[5] == e1_ref_q[T_S0]);
                    if (e1_def_q[T_SP] && mv_code == target_for(T_SP))
                        RFS_RD_E1_MV_SP: assert (op_o.mv[19] == e1_ref_q[T_SP]);
                    if (e1_def_q[T_LR] && mv_code == target_for(T_LR))
                        RFS_RD_E1_MV_LR: assert (op_o.mv[19] == e1_ref_q[T_LR]);
                    if (e1_def_q[T_DP] && mv_code == target_for(T_DP))
                        RFS_RD_E1_MV_DP: assert (op_o.mv[19] == e1_ref_q[T_DP]);
                    if (e1_def_q[T_M0] && st_code == target_for(T_M0))
                        RFS_EXT_ST_M: assert (op_o.st[31:20] == {12{e1_ref_q[T_M0]}});
                    if (e1_def_q[T_M0] && cm_code == target_for(T_M0))
                        RFS_RD_E1_CM: assert (op_o.cm[19] == e1_ref_q[T_M0]);
                    if (e1_def_q[T_R0] && st_code == target_for(T_R0))
                        RFS_RD_E1_ST_R: assert (op_o.st[0] == e1_ref_q[T_R0]);
                    if (e1_def_q[T_P0] && st_code == target_for(T_P0))
                        RFS_RD_E1_ST_P: assert (op_o.st[0] == e1_ref_q[T_P0]);
                    if (e1_def_q[T_DN0] && st_code == target_for(T_DN0))
                        RFS_RD_E1_ST_DN_VALUE: assert (op_o.st[19] == e1_ref_q[T_DN0]);
                    if (e1_def_q[T_DJ0] && st_code == target_for(T_DJ0))
                        RFS_RD_E1_ST_DJ_VALUE: assert (op_o.st[19] == e1_ref_q[T_DJ0]);
                    if (e1_def_q[T_DC0] && st_code == target_for(T_DC0))
                        RFS_RD_E1_ST_DC_VALUE: assert (op_o.st[19] == e1_ref_q[T_DC0]);
                    if (e1_def_q[T_S0] && st_code == target_for(T_S0))
                        RFS_RD_E1_ST_S: assert (op_o.st[5] == e1_ref_q[T_S0]);
                    if (e1_def_q[T_SP] && st_code == target_for(T_SP))
                        RFS_RD_E1_ST_SP: assert (op_o.st[19] == e1_ref_q[T_SP]);
                    if (e1_def_q[T_LR] && st_code == target_for(T_LR))
                        RFS_RD_E1_ST_LR: assert (op_o.st[19] == e1_ref_q[T_LR]);
                    if (e1_def_q[T_DP] && st_code == target_for(T_DP))
                        RFS_RD_E1_ST_DP: assert (op_o.st[19] == e1_ref_q[T_DP]);
                    if (e1_def_q[T_DJ0] && st_code == target_for(T_DJ0))
                        RFS_EXT_ST_DJ: assert (op_o.st[31:20] == {12{e1_ref_q[T_DJ0]}});
                    if (e1_def_q[T_P0] && st_code == target_for(T_P0))
                        RFS_EXT_ST_P: assert (op_o.st[31:20] == '0);
                    if (e1_def_q[T_DN0] && st_code == target_for(T_DN0))
                        RFS_EXT_ST_DN: assert (op_o.st[31:20] == '0);
                    if (e1_def_q[T_DC0] && st_code == target_for(T_DC0))
                        RFS_EXT_ST_DC: assert (op_o.st[31:20] == '0);
`endif
                end
`ifndef CHECK_ANY_TARGET
                if (rd_valid_q[6]) begin
                    if (ref_def_q[T_R0] && sb_code == target_for(T_R0))
                        RFS_RD_E7_SB: assert (op_o.sb[0] == ref_bit_q[T_R0]);
                    if (ref_def_q[T_S0] && rd_hist_q[6][1:0] == 0)
                        RFS_RD_E7_S7: assert (op_o.s7[5] == ref_bit_q[T_S0]);
                end
                RFS_FIXED_R26: assert (!ref_def_q[T_R26] || op_o.r26[0] == ref_bit_q[T_R26]);
                RFS_FIXED_R27: assert (!ref_def_q[T_R27] || op_o.r27[0] == ref_bit_q[T_R27]);
                RFS_FIXED_R28: assert (!ref_def_q[T_R28] || op_o.r28[0] == ref_bit_q[T_R28]);
                RFS_FIXED_R29: assert (!ref_def_q[T_R29] || op_o.r29[0] == ref_bit_q[T_R29]);
                RFS_FIXED_R31: assert (!ref_def_q[T_R31] || op_o.r31[0] == ref_bit_q[T_R31]);
                RFS_FIXED_LR: assert (!ref_def_q[T_LR] || op_o.lr[19] == ref_bit_q[T_LR]);
                RFS_FIXED_AGOP_SP: assert (!ref_def_q[T_SP] ||
                    (agop_o[0].sp[19] == ref_bit_q[T_SP] &&
                     agop_o[1].sp[19] == ref_bit_q[T_SP] &&
                     agop_o[2].sp[19] == ref_bit_q[T_SP]));
                if (e1_def_q[T_P0] && rd_valid_q[0] && rd_hist_q[0][24:22] == 0)
                    RFS_RD_E1_BP: assert (op_o.bp[0] == e1_ref_q[T_P0]);
                if (agu_valid_q[0][0] || agu_valid_q[1][0] || agu_valid_q[2][0]) begin
                    RFS_RD_AGU_P: assert ((!agu_valid_q[0][0] || !e1_def_q[T_P0] ||
                        agu_hist_q[0][0][5:3] != 0 || agop_o[0].p[0] == e1_ref_q[T_P0]) &&
                        (!agu_valid_q[1][0] || !e1_def_q[T_P0] ||
                        agu_hist_q[1][0][5:3] != 0 || agop_o[1].p[0] == e1_ref_q[T_P0]) &&
                        (!agu_valid_q[2][0] || !e1_def_q[T_P0] ||
                        agu_hist_q[2][0][5:3] != 0 || agop_o[2].p[0] == e1_ref_q[T_P0]));
                    RFS_RD_AGU_M: assert ((!agu_valid_q[0][0] || agu_hist_q[0][0][2:0] != 0 ||
                        !e1_def_q[T_M0] || agop_o[0].m[19] == e1_ref_q[T_M0]) &&
                        (!agu_valid_q[1][0] || agu_hist_q[1][0][2:0] != 0 ||
                        !e1_def_q[T_M0] || agop_o[1].m[19] == e1_ref_q[T_M0]) &&
                        (!agu_valid_q[2][0] || agu_hist_q[2][0][2:0] != 0 ||
                        !e1_def_q[T_M0] || agop_o[2].m[19] == e1_ref_q[T_M0]));
                    RFS_RD_AGU_DJ: assert ((!agu_valid_q[0][0] || agu_hist_q[0][0][2:0] != 0 ||
                        !e1_def_q[T_DJ0] || agop_o[0].dj[19] == e1_ref_q[T_DJ0]) &&
                        (!agu_valid_q[1][0] || agu_hist_q[1][0][2:0] != 0 ||
                        !e1_def_q[T_DJ0] || agop_o[1].dj[19] == e1_ref_q[T_DJ0]) &&
                        (!agu_valid_q[2][0] || agu_hist_q[2][0][2:0] != 0 ||
                        !e1_def_q[T_DJ0] || agop_o[2].dj[19] == e1_ref_q[T_DJ0]));
                    RFS_RD_AGU_DN: assert ((!agu_valid_q[0][0] || agu_hist_q[0][0][2:0] != 0 ||
                        !e1_def_q[T_DN0] || agop_o[0].dn[19] == e1_ref_q[T_DN0]) &&
                        (!agu_valid_q[1][0] || agu_hist_q[1][0][2:0] != 0 ||
                        !e1_def_q[T_DN0] || agop_o[1].dn[19] == e1_ref_q[T_DN0]) &&
                        (!agu_valid_q[2][0] || agu_hist_q[2][0][2:0] != 0 ||
                        !e1_def_q[T_DN0] || agop_o[2].dn[19] == e1_ref_q[T_DN0]));
                    RFS_RD_AGU_DC: assert ((!agu_valid_q[0][0] || agu_hist_q[0][0][2:0] != 0 ||
                        !e1_def_q[T_DC0] || agop_o[0].dc[19] == e1_ref_q[T_DC0]) &&
                        (!agu_valid_q[1][0] || agu_hist_q[1][0][2:0] != 0 ||
                        !e1_def_q[T_DC0] || agop_o[1].dc[19] == e1_ref_q[T_DC0]) &&
                        (!agu_valid_q[2][0] || agu_hist_q[2][0][2:0] != 0 ||
                        !e1_def_q[T_DC0] || agop_o[2].dc[19] == e1_ref_q[T_DC0]));
                    RFS_RD_AGU_DJH: assert ((!agu_valid_q[0][0] || agu_hist_q[0][0][2:0] != 0 ||
                        !e1_def_q[T_DJ4] || agop_o[0].djh[19] == e1_ref_q[T_DJ4]) &&
                        (!agu_valid_q[1][0] || agu_hist_q[1][0][2:0] != 0 ||
                        !e1_def_q[T_DJ4] || agop_o[1].djh[19] == e1_ref_q[T_DJ4]) &&
                        (!agu_valid_q[2][0] || agu_hist_q[2][0][2:0] != 0 ||
                        !e1_def_q[T_DJ4] || agop_o[2].djh[19] == e1_ref_q[T_DJ4]));
                    RFS_RD_AGU_DNH: assert ((!agu_valid_q[0][0] || agu_hist_q[0][0][2:0] != 0 ||
                        !e1_def_q[T_DN4] || agop_o[0].dnh[19] == e1_ref_q[T_DN4]) &&
                        (!agu_valid_q[1][0] || agu_hist_q[1][0][2:0] != 0 ||
                        !e1_def_q[T_DN4] || agop_o[1].dnh[19] == e1_ref_q[T_DN4]) &&
                        (!agu_valid_q[2][0] || agu_hist_q[2][0][2:0] != 0 ||
                        !e1_def_q[T_DN4] || agop_o[2].dnh[19] == e1_ref_q[T_DN4]));
                    RFS_RD_AGU_DCH: assert ((!agu_valid_q[0][0] || agu_hist_q[0][0][2:0] != 0 ||
                        !e1_def_q[T_DC4] || agop_o[0].dch[19] == e1_ref_q[T_DC4]) &&
                        (!agu_valid_q[1][0] || agu_hist_q[1][0][2:0] != 0 ||
                        !e1_def_q[T_DC4] || agop_o[1].dch[19] == e1_ref_q[T_DC4]) &&
                        (!agu_valid_q[2][0] || agu_hist_q[2][0][2:0] != 0 ||
                        !e1_def_q[T_DC4] || agop_o[2].dch[19] == e1_ref_q[T_DC4]));
                    RFS_RD_AGU_SP: assert ((!agu_valid_q[0][0] || !ref_def_q[T_SP] ||
                        agop_o[0].sp[19] == ref_bit_q[T_SP]) &&
                        (!agu_valid_q[1][0] || !ref_def_q[T_SP] ||
                        agop_o[1].sp[19] == ref_bit_q[T_SP]) &&
                        (!agu_valid_q[2][0] || !ref_def_q[T_SP] ||
                        agop_o[2].sp[19] == ref_bit_q[T_SP]));
                end
`endif
                PIPE_STEP: assert (!pipe_i.iss || pipe_i.step);
`ifndef CHECK_ANY_TARGET
                if (model_ready_q && rd_valid_q[0] && ref_def_q[T_R0] && a_code == target_for(T_R0))
                    PIPE_RBW: assert (op_o.a[0] == ref_bit_q[T_R0]);
                if (model_ready_q && !reset_prev_q && rd_valid_q[0] &&
                    ref_def_q[T_R0] && a_code == target_for(T_R0))
                    RFS_WR: assert (op_o.a[0] == ref_bit_q[T_R0]);
                if (model_ready_q && !reset_prev_q && rd_valid_q[0] &&
                    ref_def_q[T_R0] && a_code == target_for(T_R0))
                    RFS_WR_HOLD: assert (op_o.a[0] == ref_bit_q[T_R0]);
                if (model_ready_q && !reset_prev_q && rd_valid_q[0] &&
                    ref_def_q[T_M0] && mv_code == target_for(T_M0))
                    RFS_WR_M: assert (op_o.mv[19] == ref_bit_q[T_M0]);
                if (model_ready_q && !reset_prev_q && rd_valid_q[0] &&
                    ref_def_q[T_DN0] && mv_code == target_for(T_DN0))
                    RFS_WR_DN: assert (op_o.mv[19] == ref_bit_q[T_DN0]);
                if (model_ready_q && !reset_prev_q && rd_valid_q[0] &&
                    ref_def_q[T_DJ0] && mv_code == target_for(T_DJ0))
                    RFS_WR_DJ: assert (op_o.mv[19] == ref_bit_q[T_DJ0]);
                if (model_ready_q && !reset_prev_q && rd_valid_q[0] &&
                    ref_def_q[T_DC0] && mv_code == target_for(T_DC0))
                    RFS_WR_DC: assert (op_o.mv[19] == ref_bit_q[T_DC0]);
                if (model_ready_q && !reset_prev_q && rd_valid_q[0] &&
                    ref_def_q[T_S0] && mv_code == target_for(T_S0))
                    RFS_WR_S: assert (op_o.mv[5] == ref_bit_q[T_S0]);
                if (model_ready_q && !reset_prev_q && rd_valid_q[0] &&
                    ref_def_q[T_P0] && rd_hist_q[0][24:22] == 0)
                    RFS_AGU_WR: assert (op_o.bp[0] == ref_bit_q[T_P0]);
                if (model_ready_q && !reset_prev_q && rd_valid_q[0] &&
                    ref_def_q[T_SP] && mv_code == target_for(T_SP))
                    RFS_AGU_WR_SP: assert (op_o.mv[19] == ref_bit_q[T_SP]);
                if (model_ready_q && !reset_prev_q && rd_valid_q[0] &&
                    ref_def_q[T_DC0] && mv_code == target_for(T_DC0))
                    RFS_AGU_WR_DCH: assert (op_o.mv[19] == ref_bit_q[T_DC0]);
                if (model_ready_q && !reset_prev_q && rd_valid_q[0] &&
                    ref_def_q[T_DC4] && mv_code == target_for(T_DC4))
                    RFS_AGU_WR_DCH4: assert (op_o.mv[19] == ref_bit_q[T_DC4]);
`endif
                if (!conflict_ambig) begin
                    RFS_GROUP: assert (!pipe_i.step || wb_conflict_o == group_drop || cross_drop);
                    RFS_CROSS: assert ((!pipe_i.step || group_drop || wb_conflict_o == cross_drop) &&
                        (!rd_valid_q[0] || !ref_def_q[T_R0] ||
                         rd_hist_q[0][52:48] != 0 || op_o.a[0] == ref_bit_q[T_R0]));
                end
            end
        end
        if (!rst_n) begin
`ifdef CHECK_ANY_TARGET
            any_ref_q <= 1'b0;
            any_def_q <= 1'b1;
`endif
`ifndef CHECK_ANY_TARGET
            ref_bit_q <= '0;
            ref_def_q <= '1;
`endif
            rd_hist_q <= '0;
            rd_valid_q <= '0;
            agu_hist_q <= '0;
            agu_valid_q <= '0;
            seq_expect_q <= '0;
            reset_prev_q <= 1'b1;
            env_bad_q <= 1'b0;
`ifndef CHECK_ANY_TARGET
            last_has_q <= '0;
            last_ambig_q <= '0;
            last_data_q <= '0;
            last_cross_q <= '0;
            last_group_drop_q <= 1'b0;
            last_cross_drop_q <= 1'b0;
`endif
            model_ready_q <= 1'b0;
            saw_reset_q <= 1'b1;
            stall_prev_q <= '0;
            hold_op_q <= '0;
            hold_agop_q <= '0;
        end else begin
            model_ready_q <= saw_reset_q;
            saw_reset_q <= saw_reset_q || !rst_n;
            reset_prev_q <= 1'b0;
            env_bad_q <= env_bad_q || !env_wr_ok || (pipe_i.iss && !pipe_i.step);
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
                for (int t = 0; t < T_COUNT; t++) begin
                    if (target_has[t] && !target_ambig[t]) begin
                        ref_bit_q[t] <= target_data[t];
                        ref_def_q[t] <= 1'b1;
                    end else if (target_ambig[t]) ref_def_q[t] <= 1'b0;
                end
`endif
            end
`ifndef CHECK_ANY_TARGET
            last_has_q <= pipe_i.step ? target_has : '0;
            last_ambig_q <= pipe_i.step ? target_ambig : '0;
            last_data_q <= pipe_i.step ? target_data : '0;
            last_cross_q <= pipe_i.step ? target_cross : '0;
            last_group_drop_q <= pipe_i.step ? group_drop : 1'b0;
            last_cross_drop_q <= pipe_i.step ? cross_drop : 1'b0;
`endif
            stall_prev_q <= {!pipe_i.step, !pipe_i.step, !pipe_i.step};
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
    always_ff @(posedge clk) begin
        COV_CONFLICT: cover (defined && rst_n && pipe_i.step && wb_conflict_o);
        COV_NO_CONFLICT: cover (defined && rst_n && pipe_i.step && !wb_conflict_o);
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
