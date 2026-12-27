/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off WIDTHEXPAND */
module ct_csr import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_swr_t [1:0] wr_i,
    input ct_bitu_t carry_i,
    input ct_bitu_t ms0_i,
    input ct_ssu_t ss0_i,
    input ct_t2flag_t [2:0] flag_i,
    output ct_cr_t cr_o,
    output ct_sr_t sr_o
);
    ct_cr_t cr_q, cr_d;
    ct_sr_t sr_q, sr_d;
    integer i;

    function automatic logic wr_cr_idx(input ct_swr_t w, input integer idx);
`ifdef BUG_WR_LOW4
        wr_cr_idx = w.we && w.dst.cls == CT_RC_CR && w.dst.idx[3:0] == idx[3:0];
`elsif BUG_CR_CLASS0
        wr_cr_idx = w.we && (w.dst.cls == CT_RC_CR || w.dst.cls == CT_RC_R) && w.dst.idx == idx;
`else
        wr_cr_idx = w.we && w.dst.cls == CT_RC_CR && w.dst.idx == idx;
`endif
    endfunction

    function automatic logic wr_sr_idx(input ct_swr_t w, input integer idx);
`ifdef BUG_SR_CLASS0
        wr_sr_idx = w.we && (w.dst.cls == CT_RC_SR || w.dst.cls == CT_RC_R) && w.dst.idx == idx;
`else
        wr_sr_idx = w.we && w.dst.cls == CT_RC_SR && w.dst.idx == idx;
`endif
    endfunction

    function automatic ct_cr_t apply_cr_write(input ct_cr_t old, input ct_swr_t w);
        apply_cr_write = old;
        case (w.dst.idx)
            5'd0: apply_cr_write.vadd_sign = w.data[0];
`ifdef BUG_WR_LOW4
            5'd16: apply_cr_write.vadd_sign = w.data[0];
`endif
            5'd1: apply_cr_write.f2f_mask = w.data[4:0];
            5'd2: apply_cr_write.f2i_mask = w.data[4:0];
            5'd3: apply_cr_write.fp_mask = w.data[4:0];
            5'd4: apply_cr_write.mcd_en = w.data[0];
            5'd5: apply_cr_write.pack_sign = w.data[0];
`ifdef BUG_CR_RND3
            5'd6: apply_cr_write.rnd = {1'b0, w.data[2:0]};
`else
            5'd6: apply_cr_write.rnd = w.data[3:0];
`endif
            5'd7: apply_cr_write.scd_en = w.data[0];
            5'd8: apply_cr_write.srs_sign = w.data[0];
`ifdef BUG_CR_SAT_BIT
            5'd9: apply_cr_write.sat = {1'b0, w.data[0]};
`else
            5'd9: apply_cr_write.sat = w.data[1:0];
`endif
            5'd10: apply_cr_write.ups_sign = w.data[0];
            5'd11: apply_cr_write.unpack_sign = w.data[0];
            default: begin end
        endcase
    endfunction

    function automatic ct_sr_t apply_sr_write(input ct_sr_t old, input ct_swr_t w);
        apply_sr_write = old;
        case (w.dst.idx)
            5'd0: apply_sr_write.carry = w.data[0];
`ifdef BUG_STICKY_WRITE0
            5'd1: apply_sr_write.compr_uf = old.compr_uf | w.data[0];
`else
            5'd1: apply_sr_write.compr_uf = w.data[0];
`endif
`ifdef BUG_SR_F2F_HIGH
            5'd2: apply_sr_write.f2f = {1'b0, w.data[3:0]};
`else
            5'd2: apply_sr_write.f2f = w.data[4:0];
`endif
            5'd3: apply_sr_write.f2i = w.data[4:0];
            5'd4: begin
                apply_sr_write.fp = w.data[4:0];
`ifdef BUG_SR_FP_CLEAR_CARRY
                apply_sr_write.carry = 1'b0;
`endif
            end
            5'd5: apply_sr_write.ms0 = w.data[0];
            5'd6: apply_sr_write.srs_of = w.data[0];
            5'd7: begin
`ifdef BUG_SS0_SWAP
                apply_sr_write.ss0_last = w.data[1];
                apply_sr_write.ss0_ok = w.data[0];
`else
                apply_sr_write.ss0_last = w.data[0];
                apply_sr_write.ss0_ok = w.data[1];
`endif
            end
            5'd8: apply_sr_write.sparse_of = w.data[0];
            5'd9: apply_sr_write.ups_of = w.data[0];
            default: begin end
        endcase
    endfunction

    function automatic ct_sr_t apply_sr_update(
        input ct_sr_t old,
        input integer idx,
        input ct_bitu_t carry,
        input ct_bitu_t ms0,
        input ct_ssu_t ss0
    );
        apply_sr_update = old;
        case (idx)
            0: begin
`ifdef BUG_UPD_CARRY_INVERT
                apply_sr_update.carry = ~carry.val;
`else
                apply_sr_update.carry = carry.val;
`endif
`ifdef BUG_UPD_CARRY_TOUCH_MS0
                apply_sr_update.ms0 = ~old.ms0;
`endif
            end
`ifdef BUG_UPD_MS0_INVERT
            5: apply_sr_update.ms0 = ~ms0.val;
`else
            5: apply_sr_update.ms0 = ms0.val;
`endif
            7: begin
`ifdef BUG_UPD_SS0_ORDER
                apply_sr_update.ss0_last = ss0.ok;
                apply_sr_update.ss0_ok = ss0.last;
`else
                apply_sr_update.ss0_last = ss0.last;
                apply_sr_update.ss0_ok = ss0.ok;
`endif
            end
            default: begin end
        endcase
    endfunction

    function automatic logic update_idx(input integer idx);
        update_idx = idx == 0 || idx == 5 || idx == 7;
    endfunction

    function automatic logic [3:0] update_stage(input integer idx);
        case (idx)
            0: update_stage = 4'd1;
            5: update_stage = 4'd3;
            7: update_stage = 4'd8;
            default: update_stage = 4'd0;
        endcase
    endfunction

    function automatic logic update_we_idx(
        input integer idx,
        input ct_bitu_t carry,
        input ct_bitu_t ms0,
        input ct_ssu_t ss0
    );
        case (idx)
            0: update_we_idx = carry.we;
            5: update_we_idx = ms0.we;
            7: update_we_idx = ss0.we;
            default: update_we_idx = 1'b0;
        endcase
    endfunction

    function automatic logic write_wins_update(input integer idx, input logic [3:0] stg);
`ifdef BUG_MS0_LEVELS
        if (idx == 5 && stg == 4'd2)
            write_wins_update = 1'b0;
        else if (idx == 5 && stg == 4'd4)
            write_wins_update = 1'b1;
        else
            write_wins_update = stg < update_stage(idx);
`elsif BUG_SS0_STAGE7
        if (idx == 7 && stg == 4'd7)
            write_wins_update = 1'b0;
        else
            write_wins_update = stg < update_stage(idx);
`elsif BUG_UPD_CONFLICT_CARRY
        if (idx == 0 && stg > 4'd1)
            write_wins_update = 1'b1;
        else
            write_wins_update = stg < update_stage(idx);
`elsif BUG_UPD_CONFLICT_MS0
        if (idx == 5 && stg == 4'd2)
            write_wins_update = 1'b0;
        else
            write_wins_update = stg < update_stage(idx);
`elsif BUG_UPD_CONFLICT_SS0
        if (idx == 7 && stg == 4'd7)
            write_wins_update = 1'b0;
        else
            write_wins_update = stg < update_stage(idx);
`else
        write_wins_update = stg < update_stage(idx);
`endif
    endfunction

    function automatic ct_sr_t apply_flag(input ct_sr_t old, input integer idx,
        input ct_t2flag_t f0, input ct_t2flag_t f1, input ct_t2flag_t f2);
        apply_flag = old;
        case (idx)
`ifdef BUG_STICKY_SRC3
            1: apply_flag.compr_uf = old.compr_uf | f0.compr_uf | f1.compr_uf;
`else
            1: apply_flag.compr_uf = old.compr_uf | f0.compr_uf | f1.compr_uf | f2.compr_uf;
`endif
`ifdef BUG_STICKY_SRC2
            2: apply_flag.f2f = old.f2f | f0.f2f | f2.f2f;
`else
            2: apply_flag.f2f = old.f2f | f0.f2f | f1.f2f | f2.f2f;
`endif
            3: apply_flag.f2i = old.f2i | f0.f2i | f1.f2i | f2.f2i;
            4: apply_flag.fp = old.fp | f0.fp | f1.fp | f2.fp;
            6: apply_flag.srs_of = old.srs_of | f0.srs_of | f1.srs_of | f2.srs_of;
            8: apply_flag.sparse_of = old.sparse_of | f0.sparse_of | f1.sparse_of | f2.sparse_of;
            9: apply_flag.ups_of = old.ups_of | f0.ups_of | f1.ups_of | f2.ups_of;
            default: begin end
        endcase
    endfunction

    function automatic ct_cr_t corrupt_cr(input ct_cr_t old, input integer idx);
        corrupt_cr = old;
        case (idx)
            0: corrupt_cr.vadd_sign = ~old.vadd_sign;
            1: corrupt_cr.f2f_mask = ~old.f2f_mask;
            2: corrupt_cr.f2i_mask = ~old.f2i_mask;
            3: corrupt_cr.fp_mask = ~old.fp_mask;
            4: corrupt_cr.mcd_en = ~old.mcd_en;
            5: corrupt_cr.pack_sign = ~old.pack_sign;
            6: corrupt_cr.rnd = ~old.rnd;
            7: corrupt_cr.scd_en = ~old.scd_en;
            8: corrupt_cr.srs_sign = ~old.srs_sign;
            9: corrupt_cr.sat = ~old.sat;
            10: corrupt_cr.ups_sign = ~old.ups_sign;
            11: corrupt_cr.unpack_sign = ~old.unpack_sign;
            default: begin end
        endcase
    endfunction

    function automatic ct_sr_t corrupt_sr(input ct_sr_t old, input integer idx);
        corrupt_sr = old;
        case (idx)
            0: corrupt_sr.carry = ~old.carry;
            1: corrupt_sr.compr_uf = ~old.compr_uf;
            2: corrupt_sr.f2f = ~old.f2f;
            3: corrupt_sr.f2i = ~old.f2i;
            4: corrupt_sr.fp = ~old.fp;
            5: corrupt_sr.ms0 = ~old.ms0;
            6: corrupt_sr.srs_of = ~old.srs_of;
            7: begin
                corrupt_sr.ss0_last = ~old.ss0_last;
                corrupt_sr.ss0_ok = ~old.ss0_ok;
            end
            8: corrupt_sr.sparse_of = ~old.sparse_of;
            9: corrupt_sr.ups_of = ~old.ups_of;
            default: begin end
        endcase
    endfunction

    always_comb begin
        cr_d = cr_q;
        sr_d = sr_q;
`ifdef BUG_RESET_STEP_ONLY
        if (!rst_n && pipe_i.step) begin
`else
        if (!rst_n) begin
`endif
            cr_d = '0;
            cr_d.mcd_en = 1'b1;
`ifdef BUG_RESET_SCD0
            cr_d.scd_en = 1'b0;
`else
            cr_d.scd_en = 1'b1;
`endif
            sr_d = '0;
        end else if (pipe_i.step) begin
            for (i = 0; i < 12; i = i + 1) begin
`ifdef BUG_CONFLICT_STG7
                if (wr_cr_idx(wr_i[0], i) && wr_cr_idx(wr_i[1], i) && wr_i[1].stg == 4'd7)
                    cr_d = apply_cr_write(cr_d, wr_i[1]);
                else if (wr_cr_idx(wr_i[0], i) && wr_cr_idx(wr_i[1], i) &&
                    wr_i[0].stg == wr_i[1].stg)
                    cr_d = corrupt_cr(cr_d, i);
`else
                if (wr_cr_idx(wr_i[0], i) && wr_cr_idx(wr_i[1], i) &&
                    wr_i[0].stg == wr_i[1].stg)
                    cr_d = corrupt_cr(cr_d, i);
`endif
                else if (wr_cr_idx(wr_i[0], i) &&
                    (!wr_cr_idx(wr_i[1], i) || wr_i[0].stg < wr_i[1].stg)) begin
`ifdef BUG_WR_CR_P0
                    cr_d = cr_d;
`else
                    cr_d = apply_cr_write(cr_d, wr_i[0]);
`endif
                end
                else if (wr_cr_idx(wr_i[1], i))
`ifdef BUG_WR_CR_P1
                    cr_d = cr_d;
`else
                    cr_d = apply_cr_write(cr_d, wr_i[1]);
`endif
            end
            for (i = 0; i < 10; i = i + 1) begin
                if (wr_sr_idx(wr_i[0], i) && wr_sr_idx(wr_i[1], i) &&
                    wr_i[0].stg == wr_i[1].stg)
                    sr_d = corrupt_sr(sr_d, i);
                else if (wr_sr_idx(wr_i[0], i) &&
                    (!wr_sr_idx(wr_i[1], i) || wr_i[0].stg < wr_i[1].stg)) begin
                    if (update_we_idx(i, carry_i, ms0_i, ss0_i) &&
                        wr_i[0].stg == update_stage(i))
                        sr_d = corrupt_sr(sr_d, i);
                    else if (!update_we_idx(i, carry_i, ms0_i, ss0_i) ||
                        write_wins_update(i, wr_i[0].stg))
                        sr_d = apply_sr_write(sr_d, wr_i[0]);
                    else
                        sr_d = apply_sr_update(sr_d, i, carry_i, ms0_i, ss0_i);
                end else if (wr_sr_idx(wr_i[1], i) &&
                    (!wr_sr_idx(wr_i[0], i) || wr_i[1].stg < wr_i[0].stg)) begin
                    if (update_we_idx(i, carry_i, ms0_i, ss0_i) &&
                        wr_i[1].stg == update_stage(i))
                        sr_d = corrupt_sr(sr_d, i);
                    else if (!update_we_idx(i, carry_i, ms0_i, ss0_i) ||
                        write_wins_update(i, wr_i[1].stg))
`ifdef BUG_WR_SR
                        sr_d = sr_d;
`else
                        sr_d = apply_sr_write(sr_d, wr_i[1]);
`endif
                    else
                        sr_d = apply_sr_update(sr_d, i, carry_i, ms0_i, ss0_i);
                end else if (wr_sr_idx(wr_i[0], i) || wr_sr_idx(wr_i[1], i)) begin
                    sr_d = corrupt_sr(sr_d, i);
                end else if (update_we_idx(i, carry_i, ms0_i, ss0_i)) begin
                    sr_d = apply_sr_update(sr_d, i, carry_i, ms0_i, ss0_i);
                end else if (i == 1 || i == 2 || i == 3 || i == 4 || i == 6 || i == 8 || i == 9) begin
                    sr_d = apply_flag(sr_d, i, flag_i[0], flag_i[1], flag_i[2]);
                end
            end
        end
`ifdef BUG_STALL_FLAGS
        else begin
            sr_d = apply_flag(sr_d, 1, flag_i[0], flag_i[1], flag_i[2]);
            sr_d = apply_flag(sr_d, 2, flag_i[0], flag_i[1], flag_i[2]);
            sr_d = apply_flag(sr_d, 3, flag_i[0], flag_i[1], flag_i[2]);
            sr_d = apply_flag(sr_d, 4, flag_i[0], flag_i[1], flag_i[2]);
            sr_d = apply_flag(sr_d, 6, flag_i[0], flag_i[1], flag_i[2]);
            sr_d = apply_flag(sr_d, 8, flag_i[0], flag_i[1], flag_i[2]);
            sr_d = apply_flag(sr_d, 9, flag_i[0], flag_i[1], flag_i[2]);
        end
`endif
    end

    always @(posedge clk) begin
        cr_q <= cr_d;
        sr_q <= sr_d;
    end

    assign cr_o = cr_q;
    assign sr_o = sr_q;
endmodule
/* verilator lint_on WIDTHEXPAND */
/* verilator lint_on UNUSEDSIGNAL */
