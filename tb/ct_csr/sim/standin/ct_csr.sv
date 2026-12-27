/* verilator lint_off UNUSEDSIGNAL */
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
    ct_cr_t cr_q;
    ct_sr_t sr_q;

    function automatic logic is_target(input ct_swr_t w, input ct_rc_e cls,
                                       input logic [4:0] index);
        is_target = w.we && w.dst.cls == cls && w.dst.idx == index;
    endfunction

    function automatic logic update_selected(input logic [4:0] index,
                                             input logic [3:0] stage);
        update_selected = (index == 0 && carry_i.we && stage == 1) ||
                          (index == 5 && ms0_i.we && stage == 3) ||
                          (index == 7 && ss0_i.we && stage == 8);
    endfunction

    task automatic apply_write(input ct_swr_t w);
        if (!w.we)
            return;
        if (w.dst.cls == CT_RC_CR) begin
            case (w.dst.idx)
                0: cr_q.vadd_sign <= w.data[0];
                1: cr_q.f2f_mask <= w.data[4:0];
                2: cr_q.f2i_mask <= w.data[4:0];
                3: cr_q.fp_mask <= w.data[4:0];
                4: cr_q.mcd_en <= w.data[0];
                5: cr_q.pack_sign <= w.data[0];
                6: cr_q.rnd <= w.data[3:0];
                7: cr_q.scd_en <= w.data[0];
                8: cr_q.srs_sign <= w.data[0];
                9: cr_q.sat <= w.data[1:0];
                10: cr_q.ups_sign <= w.data[0];
                11: cr_q.unpack_sign <= w.data[0];
                default: begin end
            endcase
        end
        if (w.dst.cls == CT_RC_SR) begin
            case (w.dst.idx)
                0: sr_q.carry <= w.data[0];
                1: sr_q.compr_uf <= w.data[0];
                2: sr_q.f2f <= w.data[4:0];
                3: sr_q.f2i <= w.data[4:0];
                4: sr_q.fp <= w.data[4:0];
                5: sr_q.ms0 <= w.data[0];
                6: sr_q.srs_of <= w.data[0];
                7: sr_q.ss0_last <= w.data[0];
                8: sr_q.sparse_of <= w.data[0];
                9: sr_q.ups_of <= w.data[0];
                default: begin end
            endcase
            if (w.dst.idx == 7)
                sr_q.ss0_ok <= w.data[1];
        end
    endtask

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            cr_q <= '0;
            sr_q <= '0;
            cr_q.mcd_en <= 1'b1;
            cr_q.scd_en <= 1'b1;
        end
        else if (pipe_i.step) begin
            if (!is_target(wr_i[0], CT_RC_SR, 1) &&
                !is_target(wr_i[1], CT_RC_SR, 1))
                sr_q.compr_uf <= sr_q.compr_uf | flag_i[0].compr_uf |
                                  flag_i[1].compr_uf | flag_i[2].compr_uf;
            if (!is_target(wr_i[0], CT_RC_SR, 2) &&
                !is_target(wr_i[1], CT_RC_SR, 2))
                sr_q.f2f <= sr_q.f2f | flag_i[0].f2f | flag_i[1].f2f | flag_i[2].f2f;
            if (!is_target(wr_i[0], CT_RC_SR, 3) &&
                !is_target(wr_i[1], CT_RC_SR, 3))
                sr_q.f2i <= sr_q.f2i | flag_i[0].f2i | flag_i[1].f2i | flag_i[2].f2i;
            if (!is_target(wr_i[0], CT_RC_SR, 4) &&
                !is_target(wr_i[1], CT_RC_SR, 4))
                sr_q.fp <= sr_q.fp | flag_i[0].fp | flag_i[1].fp | flag_i[2].fp;
            if (!is_target(wr_i[0], CT_RC_SR, 6) &&
                !is_target(wr_i[1], CT_RC_SR, 6))
                sr_q.srs_of <= sr_q.srs_of | flag_i[0].srs_of |
                               flag_i[1].srs_of | flag_i[2].srs_of;
            if (!is_target(wr_i[0], CT_RC_SR, 8) &&
                !is_target(wr_i[1], CT_RC_SR, 8))
                sr_q.sparse_of <= sr_q.sparse_of | flag_i[0].sparse_of |
                                  flag_i[1].sparse_of | flag_i[2].sparse_of;
            if (!is_target(wr_i[0], CT_RC_SR, 9) &&
                !is_target(wr_i[1], CT_RC_SR, 9))
                sr_q.ups_of <= sr_q.ups_of | flag_i[0].ups_of |
                               flag_i[1].ups_of | flag_i[2].ups_of;

            if (carry_i.we)
                sr_q.carry <= carry_i.val;
            if (ms0_i.we)
                sr_q.ms0 <= ms0_i.val;
            if (ss0_i.we) begin
                sr_q.ss0_ok <= ss0_i.ok;
                sr_q.ss0_last <= ss0_i.last;
            end

            if (wr_i[1].we && (wr_i[1].dst.cls == CT_RC_CR ||
                               wr_i[1].dst.cls == CT_RC_SR)) begin
                if (!(wr_i[1].dst.cls == CT_RC_SR &&
                      ((wr_i[1].dst.idx == 0 && carry_i.we && wr_i[1].stg >= 1) ||
                       (wr_i[1].dst.idx == 5 && ms0_i.we && wr_i[1].stg >= 3) ||
                       (wr_i[1].dst.idx == 7 && ss0_i.we && wr_i[1].stg >= 8))))
                    apply_write(wr_i[1]);
            end
            if (wr_i[0].we && (wr_i[0].dst.cls == CT_RC_CR ||
                               wr_i[0].dst.cls == CT_RC_SR)) begin
                if (!(wr_i[0].dst.cls == wr_i[1].dst.cls &&
                      wr_i[0].dst.idx == wr_i[1].dst.idx && wr_i[1].we &&
                      wr_i[1].stg == 1))
                    apply_write(wr_i[0]);
            end
        end
    end

    always_comb begin
        cr_o = cr_q;
        sr_o = sr_q;
    end
endmodule
/* verilator lint_on UNUSEDSIGNAL */
