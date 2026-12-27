/* verilator lint_off DECLFILENAME */
/* verilator lint_off WIDTHEXPAND */
module ct_csr_covers import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_swr_t [1:0] wr_i,
    input ct_bitu_t carry_i,
    input ct_bitu_t ms0_i,
    input ct_ssu_t ss0_i,
    input ct_t2flag_t [2:0] flag_i,
    input ct_cr_t cr_o,
    input ct_sr_t sr_o
);
    logic defined;
    logic hist_valid_q;
    logic rst_prev_q;
    logic [3:0] seq_q;
    logic env_live_q, env_ok;
    ct_pipe_t pipe_prev_q;
    ct_swr_t [1:0] wr_prev_q;
    ct_bitu_t carry_prev_q, ms0_prev_q;
    ct_ssu_t ss0_prev_q;
    ct_t2flag_t [2:0] flag_prev_q;
    ct_cr_t cr_prev_q;
    ct_cr_t cr_prev2_q;
    ct_sr_t sr_prev_q;
    ct_sr_t sr_prev2_q;
    logic reset_nonreset_q;
    logic was_reset_q;
    logic stall_active_q, stall_write_q;
    logic [2:0] stall_count_q;
    ct_cr_t stall_base_cr_q;
    ct_sr_t stall_base_sr_q;

    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    function automatic logic valid_cr(input ct_swr_t w);
        valid_cr = w.we && w.dst.cls == CT_RC_CR && w.dst.idx < 5'd12;
    endfunction

    function automatic logic valid_sr(input ct_swr_t w);
        valid_sr = w.we && w.dst.cls == CT_RC_SR && w.dst.idx < 5'd10;
    endfunction

    function automatic logic wr_cr_idx(input ct_swr_t w, input integer idx);
        wr_cr_idx = valid_cr(w) && w.dst.idx == idx;
    endfunction

    function automatic logic wr_sr_idx(input ct_swr_t w, input integer idx);
        wr_sr_idx = valid_sr(w) && w.dst.idx == idx;
    endfunction

    function automatic logic one_cr_write(input ct_swr_t w0, input ct_swr_t w1,
        input integer idx);
        one_cr_write = (wr_cr_idx(w0, idx) && !wr_cr_idx(w1, idx)) ||
            (wr_cr_idx(w1, idx) && !wr_cr_idx(w0, idx));
    endfunction

    function automatic logic one_sr_write(input ct_swr_t w0, input ct_swr_t w1,
        input integer idx);
        one_sr_write = (wr_sr_idx(w0, idx) && !wr_sr_idx(w1, idx)) ||
            (wr_sr_idx(w1, idx) && !wr_sr_idx(w0, idx));
    endfunction

    function automatic logic [31:0] selected_data(input ct_swr_t w0, input ct_swr_t w1,
        input integer idx, input logic is_cr);
        selected_data = '0;
        if (is_cr) begin
            if (wr_cr_idx(w0, idx)) selected_data = w0.data;
            else if (wr_cr_idx(w1, idx)) selected_data = w1.data;
        end else begin
            if (wr_sr_idx(w0, idx)) selected_data = w0.data;
            else if (wr_sr_idx(w1, idx)) selected_data = w1.data;
        end
    endfunction

    function automatic logic [31:0] cr_mask(input integer idx);
        case (idx)
            0, 4, 5, 7, 8, 10, 11: cr_mask = 32'h1;
            1, 2, 3: cr_mask = 32'h1f;
            6: cr_mask = 32'hf;
            9: cr_mask = 32'h3;
            default: cr_mask = '0;
        endcase
    endfunction

    function automatic logic [31:0] sr_mask(input integer idx);
        case (idx)
            0, 1, 5, 6, 8, 9: sr_mask = 32'h1;
            2, 3, 4: sr_mask = 32'h1f;
            7: sr_mask = 32'h3;
            default: sr_mask = '0;
        endcase
    endfunction

    function automatic logic [31:0] cr_field(input ct_cr_t c, input integer idx);
        case (idx)
            0: cr_field = c.vadd_sign;
            1: cr_field = c.f2f_mask;
            2: cr_field = c.f2i_mask;
            3: cr_field = c.fp_mask;
            4: cr_field = c.mcd_en;
            5: cr_field = c.pack_sign;
            6: cr_field = c.rnd;
            7: cr_field = c.scd_en;
            8: cr_field = c.srs_sign;
            9: cr_field = c.sat;
            10: cr_field = c.ups_sign;
            11: cr_field = c.unpack_sign;
            default: cr_field = '0;
        endcase
    endfunction

    function automatic logic [31:0] sr_field(input ct_sr_t s, input integer idx);
        case (idx)
            0: sr_field = s.carry;
            1: sr_field = s.compr_uf;
            2: sr_field = s.f2f;
            3: sr_field = s.f2i;
            4: sr_field = s.fp;
            5: sr_field = s.ms0;
            6: sr_field = s.srs_of;
            7: sr_field = {s.ss0_ok, s.ss0_last};
            8: sr_field = s.sparse_of;
            9: sr_field = s.ups_of;
            default: sr_field = '0;
        endcase
    endfunction

    function automatic logic [31:0] sticky_bit_value(input ct_sr_t s, input integer b);
        case (b)
            4: sticky_bit_value = s.srs_of;
            5: sticky_bit_value = s.ups_of;
            6: sticky_bit_value = s.compr_uf;
            7: sticky_bit_value = s.fp[0];
            8: sticky_bit_value = s.fp[1];
            9: sticky_bit_value = s.fp[2];
            10: sticky_bit_value = s.fp[3];
            11: sticky_bit_value = s.fp[4];
            12: sticky_bit_value = s.f2i[0];
            13: sticky_bit_value = s.f2i[1];
            14: sticky_bit_value = s.f2i[2];
            15: sticky_bit_value = s.f2i[3];
            16: sticky_bit_value = s.f2i[4];
            17: sticky_bit_value = s.f2f[0];
            18: sticky_bit_value = s.f2f[1];
            19: sticky_bit_value = s.f2f[2];
            20: sticky_bit_value = s.f2f[3];
            21: sticky_bit_value = s.f2f[4];
            22: sticky_bit_value = s.sparse_of;
            default: sticky_bit_value = 1'b0;
        endcase
    endfunction

    function automatic logic sticky_flag_value(input ct_t2flag_t f, input integer b);
        case (b)
            4: sticky_flag_value = f.srs_of;
            5: sticky_flag_value = f.ups_of;
            6: sticky_flag_value = f.compr_uf;
            7: sticky_flag_value = f.fp[0];
            8: sticky_flag_value = f.fp[1];
            9: sticky_flag_value = f.fp[2];
            10: sticky_flag_value = f.fp[3];
            11: sticky_flag_value = f.fp[4];
            12: sticky_flag_value = f.f2i[0];
            13: sticky_flag_value = f.f2i[1];
            14: sticky_flag_value = f.f2i[2];
            15: sticky_flag_value = f.f2i[3];
            16: sticky_flag_value = f.f2i[4];
            17: sticky_flag_value = f.f2f[0];
            18: sticky_flag_value = f.f2f[1];
            19: sticky_flag_value = f.f2f[2];
            20: sticky_flag_value = f.f2f[3];
            21: sticky_flag_value = f.f2f[4];
            22: sticky_flag_value = f.sparse_of;
            default: sticky_flag_value = 1'b0;
        endcase
    endfunction

    function automatic integer sticky_idx(input integer b);
        case (b)
            6: sticky_idx = 1;
            17, 18, 19, 20, 21: sticky_idx = 2;
            12, 13, 14, 15, 16: sticky_idx = 3;
            7, 8, 9, 10, 11: sticky_idx = 4;
            4: sticky_idx = 6;
            22: sticky_idx = 8;
            5: sticky_idx = 9;
            default: sticky_idx = 0;
        endcase
    endfunction

    function automatic logic [31:0] sticky_flag_field(input ct_t2flag_t f0,
        input ct_t2flag_t f1, input ct_t2flag_t f2, input integer idx);
        case (idx)
            1: sticky_flag_field = f0.compr_uf | f1.compr_uf | f2.compr_uf;
            2: sticky_flag_field = f0.f2f | f1.f2f | f2.f2f;
            3: sticky_flag_field = f0.f2i | f1.f2i | f2.f2i;
            4: sticky_flag_field = f0.fp | f1.fp | f2.fp;
            6: sticky_flag_field = f0.srs_of | f1.srs_of | f2.srs_of;
            8: sticky_flag_field = f0.sparse_of | f1.sparse_of | f2.sparse_of;
            9: sticky_flag_field = f0.ups_of | f1.ups_of | f2.ups_of;
            default: sticky_flag_field = '0;
        endcase
    endfunction

    function automatic logic any_cr_write(input ct_swr_t w0, input ct_swr_t w1);
        any_cr_write = valid_cr(w0) || valid_cr(w1);
    endfunction

    function automatic logic any_sr_write(input ct_swr_t w0, input ct_swr_t w1);
        any_sr_write = valid_sr(w0) || valid_sr(w1);
    endfunction

    always_comb begin
        env_ok = 1'b1;
        if (wr_i[0].we && (wr_i[0].stg != 4'd1 || wr_i[0].dst.cls == CT_RC_SR))
            env_ok = 1'b0;
        if (wr_i[1].we && (wr_i[1].stg < 4'd1 || wr_i[1].stg > 4'd7))
            env_ok = 1'b0;
    end

    function automatic logic all_nonreset_value(input ct_cr_t c, input ct_sr_t s);
        all_nonreset_value =
            c.vadd_sign != 1'b0 && c.f2f_mask != '0 && c.f2i_mask != '0 &&
            c.fp_mask != '0 && c.mcd_en != 1'b1 && c.pack_sign != 1'b0 &&
            c.rnd != '0 && c.scd_en != 1'b1 && c.srs_sign != 1'b0 &&
            c.sat != '0 && c.ups_sign != 1'b0 && c.unpack_sign != 1'b0 &&
            s.carry != 1'b0 && s.compr_uf != 1'b0 && s.f2f != '0 &&
            s.f2i != '0 && s.fp != '0 && s.ms0 != 1'b0 &&
            s.srs_of != 1'b0 && s.ss0_last != 1'b0 && s.ss0_ok != 1'b0 &&
            s.sparse_of != 1'b0 && s.ups_of != 1'b0;
    endfunction

    function automatic logic stalled_write_diff(input ct_cr_t c, input ct_sr_t s,
        input ct_swr_t w0, input ct_swr_t w1);
        logic diff;
        begin
            diff = 1'b0;
            for (int j = 0; j < 12; j = j + 1)
                if (wr_cr_idx(w0, j) &&
                    cr_field(c, j) != (w0.data & cr_mask(j))) diff = 1'b1;
                else if (wr_cr_idx(w1, j) &&
                    cr_field(c, j) != (w1.data & cr_mask(j))) diff = 1'b1;
            for (int j = 0; j < 10; j = j + 1)
                if (wr_sr_idx(w0, j) &&
                    sr_field(s, j) != (w0.data & sr_mask(j))) diff = 1'b1;
                else if (wr_sr_idx(w1, j) &&
                    sr_field(s, j) != (w1.data & sr_mask(j))) diff = 1'b1;
            stalled_write_diff = diff;
        end
    endfunction

    initial begin
        hist_valid_q = 1'b0;
        rst_prev_q = 1'b0;
        seq_q = '0;
        env_live_q = 1'b0;
        pipe_prev_q = '0;
        wr_prev_q[0] = '0;
        wr_prev_q[1] = '0;
        carry_prev_q = '0;
        ms0_prev_q = '0;
        ss0_prev_q = '0;
        flag_prev_q[0] = '0;
        flag_prev_q[1] = '0;
        flag_prev_q[2] = '0;
        cr_prev_q = '0;
        cr_prev2_q = '0;
        sr_prev_q = '0;
        sr_prev2_q = '0;
        reset_nonreset_q = 1'b0;
        was_reset_q = 1'b0;
        stall_active_q = 1'b0;
        stall_write_q = 1'b0;
        stall_count_q = '0;
        stall_base_cr_q = '0;
        stall_base_sr_q = '0;
    end

    always @(posedge clk) begin
        if (!rst_n) begin
            hist_valid_q <= 1'b0;
            rst_prev_q <= 1'b1;
            env_live_q <= 1'b1;
            stall_active_q <= 1'b0;
            stall_write_q <= 1'b0;
            stall_count_q <= '0;
        end else begin
            if (defined) begin
                hist_valid_q <= 1'b1;
                rst_prev_q <= 1'b1;
                if (env_live_q) env_live_q <= env_ok;
            end
            if (pipe_i.step) begin
                stall_active_q <= 1'b0;
                stall_write_q <= 1'b0;
                stall_count_q <= '0;
            end else if (defined && rst_n) begin
                if (!stall_active_q) begin
                    stall_active_q <= 1'b1;
                    stall_count_q <= 3'd1;
                    stall_base_cr_q <= cr_o;
                    stall_base_sr_q <= sr_o;
                    stall_write_q <= any_cr_write(wr_i[0], wr_i[1]) ||
                        any_sr_write(wr_i[0], wr_i[1]);
                end else begin
                    if (stall_count_q != 3'd7) stall_count_q <= stall_count_q + 1'b1;
                    stall_write_q <= stall_write_q || any_cr_write(wr_i[0], wr_i[1]) ||
                        any_sr_write(wr_i[0], wr_i[1]);
                end
            end
            if (pipe_i.iss) seq_q <= seq_q + 1'b1;
        end
        if (defined && env_live_q && rst_n) begin
            PIPE_ENV_STEP: assume (!pipe_i.iss || pipe_i.step);
            PIPE_ENV_STEP_SEQ: assume (!pipe_i.iss || pipe_i.seq == seq_q);
            CSR_ENV_STG: assume ((!wr_i[0].we ||
                (wr_i[0].stg == 4'd1 && wr_i[0].dst.cls != CT_RC_SR)) &&
                (!wr_i[1].we || (wr_i[1].stg >= 4'd1 && wr_i[1].stg <= 4'd7)));
        end
        if (!rst_n) reset_nonreset_q <= all_nonreset_value(cr_o, sr_o);
        was_reset_q <= !rst_n;

        if (defined && hist_valid_q && rst_prev_q && rst_n) begin
            CSR_ENV_STG_P0: cover (wr_prev_q[0].we && wr_prev_q[0].stg == 4'd1);
            CSR_ENV_NOP0_SR: cover (pipe_prev_q.step && !wr_prev_q[0].we &&
                wr_prev_q[0].dst.cls == CT_RC_SR);
            CSR_ENV_NOP_BOTH_STG0: cover (pipe_prev_q.step && !wr_prev_q[0].we &&
                !wr_prev_q[1].we && wr_prev_q[0].stg == 4'd0 && wr_prev_q[1].stg == 4'd0);
            CSR_ENV_NOP_BOTH_STG15: cover (pipe_prev_q.step && !wr_prev_q[0].we &&
                !wr_prev_q[1].we && wr_prev_q[0].stg == 4'd15 && wr_prev_q[1].stg == 4'd15);
            CSR_ENV_NOP_STG0_15: cover (pipe_prev_q.step && !wr_prev_q[0].we &&
                !wr_prev_q[1].we && wr_prev_q[0].stg == 4'd0 && wr_prev_q[1].stg == 4'd15);
            CSR_ENV_NOP_STG15_0: cover (pipe_prev_q.step && !wr_prev_q[0].we &&
                !wr_prev_q[1].we && wr_prev_q[0].stg == 4'd15 && wr_prev_q[1].stg == 4'd0);

            CSR_CONFLICT_CR_SAME: cover (pipe_prev_q.step && valid_cr(wr_prev_q[0]) &&
                valid_cr(wr_prev_q[1]) && wr_prev_q[0].dst == wr_prev_q[1].dst &&
                wr_prev_q[1].stg > 4'd1 &&
                (wr_prev_q[0].data & cr_mask(wr_prev_q[0].dst.idx)) !=
                    (wr_prev_q[1].data & cr_mask(wr_prev_q[1].dst.idx)) &&
                cr_field(cr_o, wr_prev_q[0].dst.idx) ==
                    (wr_prev_q[0].data & cr_mask(wr_prev_q[0].dst.idx)) &&
                cr_field(cr_prev_q, wr_prev_q[0].dst.idx) !=
                    cr_field(cr_o, wr_prev_q[0].dst.idx));
            CSR_CONFLICT_CR_DIFFERENT: cover (pipe_prev_q.step && valid_cr(wr_prev_q[0]) &&
                valid_cr(wr_prev_q[1]) && wr_prev_q[0].dst != wr_prev_q[1].dst &&
                cr_field(cr_o, wr_prev_q[0].dst.idx) == (wr_prev_q[0].data & cr_mask(wr_prev_q[0].dst.idx)) &&
                cr_field(cr_o, wr_prev_q[1].dst.idx) == (wr_prev_q[1].data & cr_mask(wr_prev_q[1].dst.idx)) &&
                cr_field(cr_prev_q, wr_prev_q[0].dst.idx) != cr_field(cr_o, wr_prev_q[0].dst.idx) &&
                cr_field(cr_prev_q, wr_prev_q[1].dst.idx) != cr_field(cr_o, wr_prev_q[1].dst.idx));

            CSR_UPD_CARRY_ZERO: cover (pipe_prev_q.step && carry_prev_q.we &&
                !wr_sr_idx(wr_prev_q[0], 0) && !wr_sr_idx(wr_prev_q[1], 0) &&
                sr_prev_q.carry && !sr_o.carry && !carry_prev_q.val);
            CSR_UPD_CARRY_ONE: cover (pipe_prev_q.step && carry_prev_q.we &&
                !wr_sr_idx(wr_prev_q[0], 0) && !wr_sr_idx(wr_prev_q[1], 0) &&
                !sr_prev_q.carry && sr_o.carry && carry_prev_q.val);
            CSR_UPD_MS0_ZERO: cover (pipe_prev_q.step && ms0_prev_q.we &&
                !wr_sr_idx(wr_prev_q[0], 5) && !wr_sr_idx(wr_prev_q[1], 5) &&
                sr_prev_q.ms0 && !sr_o.ms0 && !ms0_prev_q.val);
            CSR_UPD_MS0_ONE: cover (pipe_prev_q.step && ms0_prev_q.we &&
                !wr_sr_idx(wr_prev_q[0], 5) && !wr_sr_idx(wr_prev_q[1], 5) &&
                !sr_prev_q.ms0 && sr_o.ms0 && ms0_prev_q.val);
            CSR_UPD_SS0_ZERO: cover (pipe_prev_q.step && ss0_prev_q.we &&
                !wr_sr_idx(wr_prev_q[0], 7) && !wr_sr_idx(wr_prev_q[1], 7) &&
                sr_field(sr_prev_q, 7) != 0 && sr_field(sr_o, 7) == 0 &&
                !ss0_prev_q.ok && !ss0_prev_q.last);
            CSR_UPD_SS0_ONE: cover (pipe_prev_q.step && ss0_prev_q.we &&
                !wr_sr_idx(wr_prev_q[0], 7) && !wr_sr_idx(wr_prev_q[1], 7) &&
                sr_field(sr_prev_q, 7) != 3 && sr_field(sr_o, 7) == 3 &&
                ss0_prev_q.ok && ss0_prev_q.last);
            CSR_UPD_ALL: cover (pipe_prev_q.step && carry_prev_q.we && ms0_prev_q.we &&
                ss0_prev_q.we && !any_sr_write(wr_prev_q[0], wr_prev_q[1]) &&
                sr_o.carry != sr_prev_q.carry && sr_o.ms0 != sr_prev_q.ms0 &&
                sr_field(sr_o, 7) != sr_field(sr_prev_q, 7));
            CSR_UPD_CONFLICT_CARRY: cover (pipe_prev_q.step && carry_prev_q.we &&
                wr_sr_idx(wr_prev_q[1], 0) && wr_prev_q[1].stg > 4'd1 &&
                wr_prev_q[1].data[0] != carry_prev_q.val &&
                sr_o.carry == carry_prev_q.val && sr_prev_q.carry != sr_o.carry);
            CSR_UPD_CONFLICT_MS0_LOW: cover (pipe_prev_q.step && ms0_prev_q.we &&
                wr_sr_idx(wr_prev_q[1], 5) && wr_prev_q[1].stg < 4'd3 &&
                wr_prev_q[1].data[0] != ms0_prev_q.val &&
                sr_o.ms0 == (wr_prev_q[1].data[0]) && sr_prev_q.ms0 != sr_o.ms0);
            CSR_UPD_CONFLICT_MS0_HIGH: cover (pipe_prev_q.step && ms0_prev_q.we &&
                wr_sr_idx(wr_prev_q[1], 5) && wr_prev_q[1].stg > 4'd3 &&
                wr_prev_q[1].data[0] != ms0_prev_q.val &&
                sr_o.ms0 == ms0_prev_q.val && sr_prev_q.ms0 != sr_o.ms0);
            CSR_UPD_CONFLICT_SS0: cover (pipe_prev_q.step && ss0_prev_q.we &&
                wr_sr_idx(wr_prev_q[1], 7) &&
                wr_prev_q[1].data[1:0] != {ss0_prev_q.ok, ss0_prev_q.last} &&
                sr_field(sr_o, 7) == (wr_prev_q[1].data[1:0]) &&
                sr_field(sr_prev_q, 7) != sr_field(sr_o, 7));

            CSR_STICKY_ALL_SOURCES: cover (pipe_prev_q.step &&
                flag_prev_q[0].f2f[0] && flag_prev_q[1].f2f[0] && flag_prev_q[2].f2f[0] &&
                !wr_sr_idx(wr_prev_q[0], 2) && !wr_sr_idx(wr_prev_q[1], 2) &&
                !sr_prev_q.f2f[0] && sr_o.f2f[0]);
            CSR_STICKY_ZERO_FLAGS: cover (pipe_prev_q.step && flag_prev_q[0] == '0 &&
                flag_prev_q[1] == '0 && flag_prev_q[2] == '0 &&
                sr_prev_q[22:4] != '0 && sr_o[22:4] == sr_prev_q[22:4] &&
                !any_sr_write(wr_prev_q[0], wr_prev_q[1]));
            CSR_STICKY_WRITE_ZERO: cover (pipe_prev_q.step && valid_sr(wr_prev_q[1]) &&
                (wr_prev_q[1].dst.idx == 1 || wr_prev_q[1].dst.idx == 2 ||
                 wr_prev_q[1].dst.idx == 3 || wr_prev_q[1].dst.idx == 4 ||
                 wr_prev_q[1].dst.idx == 6 || wr_prev_q[1].dst.idx == 8 ||
                 wr_prev_q[1].dst.idx == 9) && wr_prev_q[1].data == '0 &&
                sticky_flag_field(flag_prev_q[0], flag_prev_q[1], flag_prev_q[2],
                    wr_prev_q[1].dst.idx) != '0 &&
                sr_field(sr_prev_q, wr_prev_q[1].dst.idx) != '0 &&
                sr_field(sr_o, wr_prev_q[1].dst.idx) == '0);

            CSR_STEP_STALL_WRITE: cover (stall_active_q && stall_write_q &&
                stall_count_q >= 3'd2 && !pipe_prev_q.step &&
                cr_o == stall_base_cr_q && sr_o == stall_base_sr_q &&
                stalled_write_diff(cr_o, sr_o, wr_prev_q[0], wr_prev_q[1]));
            CSR_OUT_EACH_CYCLE: cover (pipe_prev_q.step &&
                cr_o != cr_prev_q && sr_o != sr_prev_q &&
                cr_prev_q != cr_prev2_q && sr_prev_q != sr_prev2_q);
        end

        if (!rst_n || was_reset_q) begin
            CSR_RST_START: cover (!rst_n && all_nonreset_value(cr_o, sr_o));
            CSR_RST_DONE: cover (was_reset_q && reset_nonreset_q &&
                cr_o == 28'h1800 && sr_o == '0);
        end

        if (defined) begin
            pipe_prev_q <= pipe_i;
            wr_prev_q[0] <= wr_i[0];
            wr_prev_q[1] <= wr_i[1];
            carry_prev_q <= carry_i;
            ms0_prev_q <= ms0_i;
            ss0_prev_q <= ss0_i;
            flag_prev_q[0] <= flag_i[0];
            flag_prev_q[1] <= flag_i[1];
            flag_prev_q[2] <= flag_i[2];
            cr_prev2_q <= cr_prev_q;
            cr_prev_q <= cr_o;
            sr_prev2_q <= sr_prev_q;
            sr_prev_q <= sr_o;
        end
    end

    genvar g;
    generate
        for (g = 0; g < 7; g = g + 1) begin : gen_env_stage
            always @(posedge clk) begin
                if (defined && hist_valid_q && rst_prev_q && rst_n)
                    CSR_ENV_STG_P1: cover (wr_prev_q[1].we && wr_prev_q[1].stg == g + 1);
            end
        end
        for (g = 0; g < 12; g = g + 1) begin : gen_cr_write
            always @(posedge clk) begin
                if (defined && hist_valid_q && rst_prev_q && rst_n && pipe_prev_q.step &&
                    one_cr_write(wr_prev_q[0], wr_prev_q[1], g)) begin
                    CSR_WR_CR_ZERO: cover (selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b1) == '0 &&
                        cr_field(cr_o, g) == '0 && cr_field(cr_prev_q, g) != '0);
                    CSR_WR_CR_ONE: cover (selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b1) == '1 &&
                        cr_field(cr_o, g) == cr_mask(g) && cr_field(cr_prev_q, g) != cr_mask(g));
                    CSR_WR_CR_RANDOM: cover (selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b1) != '0 &&
                        selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b1) != '1 &&
                        cr_field(cr_o, g) == (selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b1) & cr_mask(g)) &&
                        cr_field(cr_prev_q, g) != cr_field(cr_o, g));
                    CSR_WR_CR_HIGH: cover ((selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b1) & ~cr_mask(g)) != '0 &&
                        cr_field(cr_o, g) == (selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b1) & cr_mask(g)) &&
                        cr_field(cr_prev_q, g) != cr_field(cr_o, g));
                end
            end
        end
        for (g = 0; g < 10; g = g + 1) begin : gen_sr_write
            always @(posedge clk) begin
                if (defined && hist_valid_q && rst_prev_q && rst_n && pipe_prev_q.step &&
                    one_sr_write(wr_prev_q[0], wr_prev_q[1], g) &&
                    ((g != 0) || (!carry_prev_q.we)) && ((g != 5) || (!ms0_prev_q.we)) &&
                    ((g != 7) || (!ss0_prev_q.we))) begin
                    CSR_WR_SR_ZERO: cover (selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b0) == '0 &&
                        sr_field(sr_o, g) == '0 && sr_field(sr_prev_q, g) != '0);
                    CSR_WR_SR_ONE: cover (selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b0) == '1 &&
                        sr_field(sr_o, g) == sr_mask(g) && sr_field(sr_prev_q, g) != sr_mask(g));
                    CSR_WR_SR_RANDOM: cover (selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b0) != '0 &&
                        selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b0) != '1 &&
                        sr_field(sr_o, g) == (selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b0) & sr_mask(g)) &&
                        sr_field(sr_prev_q, g) != sr_field(sr_o, g));
                    CSR_WR_SR_HIGH: cover ((selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b0) & ~sr_mask(g)) != '0 &&
                        sr_field(sr_o, g) == (selected_data(wr_prev_q[0], wr_prev_q[1], g, 1'b0) & sr_mask(g)) &&
                        sr_field(sr_prev_q, g) != sr_field(sr_o, g));
                end
            end
        end
        for (g = 0; g < 19; g = g + 1) begin : gen_sticky_bit
            always @(posedge clk) begin
                if (defined && hist_valid_q && rst_prev_q && rst_n && pipe_prev_q.step)
                    CSR_STICKY_BIT: cover ((sticky_flag_value(flag_prev_q[0], g + 4) ||
                        sticky_flag_value(flag_prev_q[1], g + 4) ||
                        sticky_flag_value(flag_prev_q[2], g + 4)) &&
                        sticky_bit_value(sr_prev_q, g + 4) == 1'b0 &&
                        sticky_bit_value(sr_o, g + 4) == 1'b1 &&
                        !wr_sr_idx(wr_prev_q[0], sticky_idx(g + 4)) &&
                        !wr_sr_idx(wr_prev_q[1], sticky_idx(g + 4)));
                if (defined && hist_valid_q && rst_prev_q && rst_n && pipe_prev_q.step)
                    CSR_STICKY_BIT_BESIDE_WRITE: cover (valid_sr(wr_prev_q[1]) &&
                        wr_prev_q[1].dst.idx inside {5'd1, 5'd2, 5'd3, 5'd4, 5'd6, 5'd8, 5'd9} &&
                        !wr_sr_idx(wr_prev_q[1], sticky_idx(g + 4)) &&
                        sticky_bit_value(sr_prev_q, g + 4) == 1'b0 &&
                        sticky_bit_value(sr_o, g + 4) == 1'b1);
            end
        end
    endgenerate
endmodule
bind ct_csr ct_csr_covers coverage (.*);
/* verilator lint_on WIDTHEXPAND */
/* verilator lint_on DECLFILENAME */
