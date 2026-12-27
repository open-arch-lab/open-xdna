/* verilator lint_off WIDTHEXPAND */
module ct_csr_checks import ct_pkg::*; (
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
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    logic model_valid_q;
    logic env_live_q;
    logic env_ok;
    logic rst_prev_q;
    ct_pipe_t pipe_prev_q;
    logic [3:0] seq_q;
    ct_swr_t [1:0] wr_prev_q;
    ct_bitu_t carry_prev_q, ms0_prev_q;
    ct_ssu_t ss0_prev_q;
    ct_t2flag_t [2:0] flag_prev_q;
    ct_cr_t cr_prev_q;
    ct_sr_t sr_prev_q;
    logic [27:0] cr_def_q, cr_def_d;
    logic [22:0] sr_def_q, sr_def_d;
    integer i;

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

    function automatic logic [27:0] cr_mask_idx(input integer idx);
        cr_mask_idx = '0;
        case (idx)
            0: cr_mask_idx[13] = 1'b1;
            1: cr_mask_idx[27:23] = '1;
            2: cr_mask_idx[22:18] = '1;
            3: cr_mask_idx[10:6] = '1;
            4: cr_mask_idx[11] = 1'b1;
            5: cr_mask_idx[15] = 1'b1;
            6: cr_mask_idx[5:2] = '1;
            7: cr_mask_idx[12] = 1'b1;
            8: cr_mask_idx[17] = 1'b1;
            9: cr_mask_idx[1:0] = '1;
            10: cr_mask_idx[16] = 1'b1;
            11: cr_mask_idx[14] = 1'b1;
            default: begin end
        endcase
    endfunction

    function automatic logic [22:0] sr_mask_idx(input integer idx);
        sr_mask_idx = '0;
        case (idx)
            0: sr_mask_idx[0] = 1'b1;
            1: sr_mask_idx[6] = 1'b1;
            2: sr_mask_idx[21:17] = '1;
            3: sr_mask_idx[16:12] = '1;
            4: sr_mask_idx[11:7] = '1;
            5: sr_mask_idx[3] = 1'b1;
            6: sr_mask_idx[4] = 1'b1;
            7: sr_mask_idx[2:1] = '1;
            8: sr_mask_idx[22] = 1'b1;
            9: sr_mask_idx[5] = 1'b1;
            default: begin end
        endcase
    endfunction

    function automatic logic [27:0] cr_write_mask(input ct_swr_t w0, input ct_swr_t w1);
        cr_write_mask = '0;
        for (int j = 0; j < 12; j = j + 1)
            if (wr_cr_idx(w0, j) || wr_cr_idx(w1, j))
                cr_write_mask |= cr_mask_idx(j);
    endfunction

    function automatic logic [22:0] sticky_write_mask(input ct_swr_t w0, input ct_swr_t w1);
        sticky_write_mask = '0;
        for (int j = 0; j < 10; j = j + 1)
            if (is_sticky_idx(j) && (wr_sr_idx(w0, j) || wr_sr_idx(w1, j)))
                sticky_write_mask |= sr_mask_idx(j);
    endfunction

    function automatic logic cr_none_hold(input ct_cr_t now, input ct_cr_t old,
        input logic [27:0] known, input ct_swr_t w0, input ct_swr_t w1);
        cr_none_hold = ((now ^ old) & known & ~cr_write_mask(w0, w1)) == '0;
    endfunction

    function automatic logic sr_none_hold(input ct_sr_t now, input ct_sr_t old,
        input logic [22:0] known, input ct_swr_t w0, input ct_swr_t w1,
        input ct_bitu_t carry, input ct_bitu_t ms0, input ct_ssu_t ss0,
        input ct_t2flag_t f0, input ct_t2flag_t f1, input ct_t2flag_t f2);
        logic [22:0] hold_mask;
        begin
            hold_mask = '0;
            if (!wr_sr_idx(w0, 0) && !wr_sr_idx(w1, 0) && !carry.we)
                hold_mask |= sr_mask_idx(0);
            if (!wr_sr_idx(w0, 5) && !wr_sr_idx(w1, 5) && !ms0.we)
                hold_mask |= sr_mask_idx(5);
            if (!wr_sr_idx(w0, 7) && !wr_sr_idx(w1, 7) && !ss0.we)
                hold_mask |= sr_mask_idx(7);
            sr_none_hold = ((now ^ old) & known & hold_mask) == '0;
        end
    endfunction

    function automatic logic is_sticky_idx(input integer idx);
        is_sticky_idx = idx == 1 || idx == 2 || idx == 3 || idx == 4 ||
            idx == 6 || idx == 8 || idx == 9;
    endfunction

    function automatic ct_cr_t apply_cr_write(input ct_cr_t old, input ct_swr_t w);
        apply_cr_write = old;
        case (w.dst.idx)
            5'd0: apply_cr_write.vadd_sign = w.data[0];
            5'd1: apply_cr_write.f2f_mask = w.data[4:0];
            5'd2: apply_cr_write.f2i_mask = w.data[4:0];
            5'd3: apply_cr_write.fp_mask = w.data[4:0];
            5'd4: apply_cr_write.mcd_en = w.data[0];
            5'd5: apply_cr_write.pack_sign = w.data[0];
            5'd6: apply_cr_write.rnd = w.data[3:0];
            5'd7: apply_cr_write.scd_en = w.data[0];
            5'd8: apply_cr_write.srs_sign = w.data[0];
            5'd9: apply_cr_write.sat = w.data[1:0];
            5'd10: apply_cr_write.ups_sign = w.data[0];
            5'd11: apply_cr_write.unpack_sign = w.data[0];
            default: begin end
        endcase
    endfunction

    function automatic ct_sr_t apply_sr_write(input ct_sr_t old, input ct_swr_t w);
        apply_sr_write = old;
        case (w.dst.idx)
            5'd0: apply_sr_write.carry = w.data[0];
            5'd1: apply_sr_write.compr_uf = w.data[0];
            5'd2: apply_sr_write.f2f = w.data[4:0];
            5'd3: apply_sr_write.f2i = w.data[4:0];
            5'd4: apply_sr_write.fp = w.data[4:0];
            5'd5: apply_sr_write.ms0 = w.data[0];
            5'd6: apply_sr_write.srs_of = w.data[0];
            5'd7: begin
                apply_sr_write.ss0_last = w.data[0];
                apply_sr_write.ss0_ok = w.data[1];
            end
            5'd8: apply_sr_write.sparse_of = w.data[0];
            5'd9: apply_sr_write.ups_of = w.data[0];
            default: begin end
        endcase
    endfunction

    function automatic logic update_we_idx(input integer idx,
        input ct_bitu_t carry, input ct_bitu_t ms0, input ct_ssu_t ss0);
        case (idx)
            0: update_we_idx = carry.we;
            5: update_we_idx = ms0.we;
            7: update_we_idx = ss0.we;
            default: update_we_idx = 1'b0;
        endcase
    endfunction

    function automatic logic [3:0] update_stage(input integer idx);
        case (idx)
            0: update_stage = 4'd1;
            5: update_stage = 4'd3;
            7: update_stage = 4'd8;
            default: update_stage = 4'd0;
        endcase
    endfunction

    function automatic ct_sr_t apply_sr_update(input ct_sr_t old, input integer idx,
        input ct_bitu_t carry, input ct_bitu_t ms0, input ct_ssu_t ss0);
        apply_sr_update = old;
        case (idx)
            0: apply_sr_update.carry = carry.val;
            5: apply_sr_update.ms0 = ms0.val;
            7: begin
                apply_sr_update.ss0_last = ss0.last;
                apply_sr_update.ss0_ok = ss0.ok;
            end
            default: begin end
        endcase
    endfunction

    function automatic ct_sr_t apply_flags(input ct_sr_t old, input integer idx,
        input ct_t2flag_t f0, input ct_t2flag_t f1, input ct_t2flag_t f2);
        apply_flags = old;
        case (idx)
            1: apply_flags.compr_uf = old.compr_uf | f0.compr_uf | f1.compr_uf | f2.compr_uf;
            2: apply_flags.f2f = old.f2f | f0.f2f | f1.f2f | f2.f2f;
            3: apply_flags.f2i = old.f2i | f0.f2i | f1.f2i | f2.f2i;
            4: apply_flags.fp = old.fp | f0.fp | f1.fp | f2.fp;
            6: apply_flags.srs_of = old.srs_of | f0.srs_of | f1.srs_of | f2.srs_of;
            8: apply_flags.sparse_of = old.sparse_of | f0.sparse_of | f1.sparse_of | f2.sparse_of;
            9: apply_flags.ups_of = old.ups_of | f0.ups_of | f1.ups_of | f2.ups_of;
            default: begin end
        endcase
    endfunction

    function automatic logic [22:0] flag_mask(input ct_t2flag_t f0,
        input ct_t2flag_t f1, input ct_t2flag_t f2);
        flag_mask = '0;
        flag_mask[22] = f0.sparse_of | f1.sparse_of | f2.sparse_of;
        flag_mask[21:17] = f0.f2f | f1.f2f | f2.f2f;
        flag_mask[16:12] = f0.f2i | f1.f2i | f2.f2i;
        flag_mask[11:7] = f0.fp | f1.fp | f2.fp;
        flag_mask[6] = f0.compr_uf | f1.compr_uf | f2.compr_uf;
        flag_mask[5] = f0.ups_of | f1.ups_of | f2.ups_of;
        flag_mask[4] = f0.srs_of | f1.srs_of | f2.srs_of;
    endfunction

    function automatic logic [31:0] cr_write_value(input ct_swr_t w);
        cr_write_value = '0;
        case (w.dst.idx)
            5'd0, 5'd4, 5'd5, 5'd7, 5'd8, 5'd10, 5'd11: cr_write_value = {31'd0, w.data[0]};
            5'd1, 5'd2, 5'd3: cr_write_value = {27'd0, w.data[4:0]};
            5'd6: cr_write_value = {28'd0, w.data[3:0]};
            5'd9: cr_write_value = {30'd0, w.data[1:0]};
            default: begin end
        endcase
    endfunction

    function automatic logic [31:0] sr_write_value(input ct_swr_t w);
        sr_write_value = '0;
        case (w.dst.idx)
            5'd0, 5'd1, 5'd5, 5'd6, 5'd8, 5'd9: sr_write_value = {31'd0, w.data[0]};
            5'd2, 5'd3, 5'd4: sr_write_value = {27'd0, w.data[4:0]};
            5'd7: sr_write_value = {30'd0, w.data[1:0]};
            default: begin end
        endcase
    endfunction

    function automatic logic [31:0] cr_field(input ct_cr_t c, input logic [4:0] idx);
        cr_field = '0;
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
            default: begin end
        endcase
    endfunction

    function automatic logic [31:0] sr_field(input ct_sr_t s, input logic [4:0] idx);
        sr_field = '0;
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
            default: begin end
        endcase
    endfunction

    function automatic logic cr_known_idx(input logic [27:0] known, input logic [4:0] idx);
        cr_known_idx = (known & cr_mask_idx(idx)) == cr_mask_idx(idx);
    endfunction

    function automatic logic sr_known_idx(input logic [22:0] known, input logic [4:0] idx);
        sr_known_idx = (known & sr_mask_idx(idx)) == sr_mask_idx(idx);
    endfunction

    function automatic logic [22:0] sticky_masked_value(input ct_sr_t old,
        input ct_t2flag_t f0, input ct_t2flag_t f1, input ct_t2flag_t f2);
        ct_sr_t tmp;
        begin
            tmp = old;
            for (int j = 1; j < 10; j = j + 1)
                if (is_sticky_idx(j)) tmp = apply_flags(tmp, j, f0, f1, f2);
            sticky_masked_value = tmp;
        end
    endfunction

    always_comb begin
        env_ok = 1'b1;
        if (wr_i[0].we && (wr_i[0].stg != 4'd1 || wr_i[0].dst.cls == CT_RC_SR)) env_ok = 1'b0;
        if (wr_i[1].we && (wr_i[1].stg < 4'd1 || wr_i[1].stg > 4'd7)) env_ok = 1'b0;
    end

    always_comb begin
        cr_def_d = cr_def_q;
        sr_def_d = sr_def_q;
        if (!rst_n) begin
            cr_def_d = '1;
            sr_def_d = '1;
        end else if (pipe_i.step) begin
            for (i = 0; i < 12; i = i + 1) begin
                if (wr_cr_idx(wr_i[0], i) && wr_cr_idx(wr_i[1], i) &&
                    wr_i[0].stg == wr_i[1].stg) begin
                    cr_def_d &= ~cr_mask_idx(i);
                end else if (wr_cr_idx(wr_i[0], i) &&
                    (!wr_cr_idx(wr_i[1], i) || wr_i[0].stg < wr_i[1].stg)) begin
                    cr_def_d |= cr_mask_idx(i);
                end else if (wr_cr_idx(wr_i[1], i)) begin
                    cr_def_d |= cr_mask_idx(i);
                end
            end
            for (i = 0; i < 10; i = i + 1) begin
                if (wr_sr_idx(wr_i[0], i) && wr_sr_idx(wr_i[1], i) &&
                    wr_i[0].stg == wr_i[1].stg) begin
                    sr_def_d &= ~sr_mask_idx(i);
                end else if (wr_sr_idx(wr_i[0], i) &&
                    (!wr_sr_idx(wr_i[1], i) || wr_i[0].stg < wr_i[1].stg)) begin
                    if (update_we_idx(i, carry_i, ms0_i, ss0_i) &&
                        wr_i[0].stg == update_stage(i))
                        sr_def_d &= ~sr_mask_idx(i);
                    else if (!update_we_idx(i, carry_i, ms0_i, ss0_i) ||
                        wr_i[0].stg < update_stage(i)) begin
                        sr_def_d |= sr_mask_idx(i);
                    end else begin
                        sr_def_d |= sr_mask_idx(i);
                    end
                end else if (wr_sr_idx(wr_i[1], i) &&
                    (!wr_sr_idx(wr_i[0], i) || wr_i[1].stg < wr_i[0].stg)) begin
                    if (update_we_idx(i, carry_i, ms0_i, ss0_i) &&
                        wr_i[1].stg == update_stage(i))
                        sr_def_d &= ~sr_mask_idx(i);
                    else if (!update_we_idx(i, carry_i, ms0_i, ss0_i) ||
                        wr_i[1].stg < update_stage(i)) begin
                        sr_def_d |= sr_mask_idx(i);
                    end else begin
                        sr_def_d |= sr_mask_idx(i);
                    end
                end else if (wr_sr_idx(wr_i[0], i) || wr_sr_idx(wr_i[1], i)) begin
                    sr_def_d &= ~sr_mask_idx(i);
                end else if (update_we_idx(i, carry_i, ms0_i, ss0_i)) begin
                    sr_def_d |= sr_mask_idx(i);
                end else if (is_sticky_idx(i)) begin
                    sr_def_d |= flag_mask(flag_i[0], flag_i[1], flag_i[2]) & sr_mask_idx(i);
                end
            end
        end
    end

    initial begin
        model_valid_q = 1'b0;
        env_live_q = 1'b0;
        rst_prev_q = 1'b0;
        pipe_prev_q = '0;
        seq_q = '0;
        wr_prev_q[0] = '0;
        wr_prev_q[1] = '0;
        carry_prev_q = '0;
        ms0_prev_q = '0;
        ss0_prev_q = '0;
        flag_prev_q[0] = '0;
        flag_prev_q[1] = '0;
        flag_prev_q[2] = '0;
        cr_prev_q = '0;
        sr_prev_q = '0;
        cr_def_q = '0;
        sr_def_q = '0;
    end

    always @(posedge clk) begin
        if (!rst_n) begin
            model_valid_q <= 1'b1;
            env_live_q <= 1'b1;
            seq_q <= '0;
        end else begin
            if (env_live_q) env_live_q <= env_ok;
            if (pipe_i.iss) seq_q <= seq_q + 1'b1;
        end

        if (defined && model_valid_q && env_live_q) begin
            CSR_WR_CR_P0: assert (!rst_prev_q || !pipe_prev_q.step ||
                !valid_cr(wr_prev_q[0]) ||
                (valid_cr(wr_prev_q[1]) && wr_prev_q[1].dst == wr_prev_q[0].dst &&
                 wr_prev_q[1].stg == wr_prev_q[0].stg) ||
                (cr_field(cr_o, wr_prev_q[0].dst.idx) == cr_write_value(wr_prev_q[0])));
            CSR_WR_CR_P1: assert (!rst_prev_q || !pipe_prev_q.step ||
                !valid_cr(wr_prev_q[1]) ||
                (valid_cr(wr_prev_q[0]) && wr_prev_q[0].dst == wr_prev_q[1].dst) ||
                (cr_field(cr_o, wr_prev_q[1].dst.idx) == cr_write_value(wr_prev_q[1])));
            CSR_WR_SR: assert (!rst_prev_q || !pipe_prev_q.step || !valid_sr(wr_prev_q[1]) ||
                (wr_prev_q[1].dst.idx == 0 && carry_prev_q.we) ||
                (wr_prev_q[1].dst.idx == 5 && ms0_prev_q.we && wr_prev_q[1].stg >= 4'd3) ||
                sr_field(sr_o, wr_prev_q[1].dst.idx) == sr_write_value(wr_prev_q[1]));
            CSR_WR_NONE: assert (!rst_prev_q || !pipe_prev_q.step ||
                (cr_none_hold(cr_o, cr_prev_q, cr_def_q, wr_prev_q[0], wr_prev_q[1]) &&
                 sr_none_hold(sr_o, sr_prev_q, sr_def_q, wr_prev_q[0], wr_prev_q[1],
                     carry_prev_q, ms0_prev_q, ss0_prev_q, flag_prev_q[0],
                     flag_prev_q[1], flag_prev_q[2])));
            CSR_CONFLICT: assert (!rst_prev_q || !pipe_prev_q.step ||
                !valid_cr(wr_prev_q[0]) || !valid_cr(wr_prev_q[1]) ||
                wr_prev_q[0].dst != wr_prev_q[1].dst || wr_prev_q[1].stg <= 4'd1 ||
                cr_field(cr_o, wr_prev_q[0].dst.idx) == cr_write_value(wr_prev_q[0]));

            CSR_UPD_CARRY: assert (!rst_prev_q || !pipe_prev_q.step || !carry_prev_q.we ||
                (valid_sr(wr_prev_q[1]) && wr_prev_q[1].dst.idx == 0 &&
                 wr_prev_q[1].stg == 4'd1) ||
                sr_o.carry == carry_prev_q.val);
            CSR_UPD_MS0: assert (!rst_prev_q || !pipe_prev_q.step || !ms0_prev_q.we ||
                (valid_sr(wr_prev_q[1]) && wr_prev_q[1].dst.idx == 5 &&
                 wr_prev_q[1].stg <= 4'd3) ||
                sr_o.ms0 == ms0_prev_q.val);
            CSR_UPD_SS0: assert (!rst_prev_q || !pipe_prev_q.step || !ss0_prev_q.we ||
                (valid_sr(wr_prev_q[1]) && wr_prev_q[1].dst.idx == 7) ||
                sr_field(sr_o, 5'd7) == {ss0_prev_q.ok, ss0_prev_q.last});
            CSR_UPD_CONFLICT_CARRY: assert (!rst_prev_q || !pipe_prev_q.step ||
                !carry_prev_q.we || !valid_sr(wr_prev_q[1]) || wr_prev_q[1].dst.idx != 0 ||
                wr_prev_q[1].stg <= 4'd1 || sr_o.carry == carry_prev_q.val);
            CSR_UPD_CONFLICT_MS0: assert (!rst_prev_q || !pipe_prev_q.step ||
                !ms0_prev_q.we || !valid_sr(wr_prev_q[1]) || wr_prev_q[1].dst.idx != 5 ||
                wr_prev_q[1].stg == 4'd3 ||
                sr_o.ms0 == ((wr_prev_q[1].stg < 4'd3) ? sr_write_value(wr_prev_q[1])[0] : ms0_prev_q.val));
            CSR_UPD_CONFLICT_SS0: assert (!rst_prev_q || !pipe_prev_q.step ||
                !ss0_prev_q.we || !valid_sr(wr_prev_q[1]) || wr_prev_q[1].dst.idx != 7 ||
                sr_field(sr_o, 5'd7) == sr_write_value(wr_prev_q[1])[1:0]);

            CSR_STICKY_SET: assert (!rst_prev_q || !pipe_prev_q.step ||
                ((sr_o ^ sticky_masked_value(sr_prev_q, flag_prev_q[0], flag_prev_q[1], flag_prev_q[2])) &
                 sr_def_q & 23'h7ffff0 &
                 ~sticky_write_mask(wr_prev_q[0], wr_prev_q[1])) == '0);
            CSR_STICKY_WRITE: assert (!rst_prev_q || !pipe_prev_q.step ||
                !valid_sr(wr_prev_q[1]) || !is_sticky_idx(wr_prev_q[1].dst.idx) ||
                sr_field(sr_o, wr_prev_q[1].dst.idx) == sr_write_value(wr_prev_q[1]));

            CSR_STEP: assert (!rst_prev_q || pipe_prev_q.step ||
                (((cr_o ^ cr_prev_q) & cr_def_q) == '0 &&
                 ((sr_o ^ sr_prev_q) & sr_def_q) == '0));
            CSR_RST: assert (rst_prev_q ||
                (cr_o.vadd_sign == 1'b0 && cr_o.f2f_mask == '0 && cr_o.f2i_mask == '0 &&
                 cr_o.fp_mask == '0 && cr_o.mcd_en == 1'b1 && cr_o.pack_sign == 1'b0 &&
                 cr_o.rnd == '0 && cr_o.scd_en == 1'b1 && cr_o.srs_sign == 1'b0 &&
                 cr_o.sat == '0 && cr_o.ups_sign == 1'b0 && cr_o.unpack_sign == 1'b0 &&
                 sr_o == '0));
        end

        rst_prev_q <= rst_n;
        pipe_prev_q <= pipe_i;
        wr_prev_q[0] <= wr_i[0];
        wr_prev_q[1] <= wr_i[1];
        carry_prev_q <= carry_i;
        ms0_prev_q <= ms0_i;
        ss0_prev_q <= ss0_i;
        flag_prev_q[0] <= flag_i[0];
        flag_prev_q[1] <= flag_i[1];
        flag_prev_q[2] <= flag_i[2];
        cr_prev_q <= cr_o;
        sr_prev_q <= sr_o;
        cr_def_q <= cr_def_d;
        sr_def_q <= sr_def_d;
    end

    always @(posedge clk) begin
        if (defined && env_live_q && rst_n) begin
            PIPE_ENV_STEP: assume (!pipe_i.iss || pipe_i.step);
            PIPE_ENV_STEP_SEQ: assume (!pipe_i.iss || pipe_i.seq == seq_q);
            CSR_ENV_STG: assume ((!wr_i[0].we ||
                (wr_i[0].stg == 4'd1 && wr_i[0].dst.cls != CT_RC_SR)) &&
                (!wr_i[1].we || (wr_i[1].stg >= 4'd1 && wr_i[1].stg <= 4'd7)));
        end
    end
endmodule

bind ct_csr ct_csr_checks check (.*);
/* verilator lint_on WIDTHEXPAND */
