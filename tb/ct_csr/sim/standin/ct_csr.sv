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
    logic undefined_q;
    logic [3:0] seq_q;
    integer FAULT;

    wire env_violation = (pipe_i.iss && !pipe_i.step) ||
                         (pipe_i.iss && pipe_i.seq != seq_q) ||
                         (wr_i[0].we && wr_i[0].stg != 1) ||
                         (wr_i[0].we && wr_i[0].dst.cls == CT_RC_SR) ||
                         (wr_i[1].we && (wr_i[1].stg < 1 || wr_i[1].stg > 7));
    wire status_write = (wr_i[0].we && wr_i[0].dst.cls == CT_RC_SR) ||
                        (wr_i[1].we && wr_i[1].dst.cls == CT_RC_SR);

    initial begin
        FAULT = 0;
`ifdef CT_CSR_FAULT_BANK
        void'($value$plusargs("fault=%d", FAULT));
`elsif CT_CSR_FAULT
        FAULT = `CT_CSR_FAULT;
`endif
    end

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
        logic effective_we;
        logic [4:0] index;
        logic [3:0] cls;
        effective_we = w.we || (FAULT == 26 && !w.we &&
                                (w.stg == 0 || w.stg == 15));
        if (!effective_we)
            return;
        cls = w.dst.cls;
        index = w.dst.idx;
        if (FAULT == 1 && cls == CT_RC_CR)
            index = {1'b0, w.dst.idx[3:0]};
        if (FAULT == 2 && cls == CT_RC_SR)
            index = {1'b0, w.dst.idx[3:0]};
        if (FAULT == 3 && cls != CT_RC_CR && cls != CT_RC_SR)
            cls = CT_RC_SR;
        if (FAULT == 26 && !w.we && (w.stg == 0 || w.stg == 15)) begin
            cls = CT_RC_CR;
            index = w.dst.idx % 12;
        end
        if (cls == CT_RC_CR) begin
            case (index)
                0: cr_q.vadd_sign <= FAULT == 3 ? ~w.data[0] : w.data[0];
                1: cr_q.f2f_mask <= FAULT == 4 ? cr_q.f2i_mask : w.data[4:0];
                2: cr_q.f2i_mask <= FAULT == 4 ? cr_q.f2f_mask : w.data[4:0];
                3: cr_q.fp_mask <= w.data[4:0];
                4: cr_q.mcd_en <= w.data[0];
                5: cr_q.pack_sign <= w.data[0];
                6: cr_q.rnd <= FAULT == 5 ? {1'b0, w.data[2:0]} : w.data[3:0];
                7: cr_q.scd_en <= w.data[0];
                8: cr_q.srs_sign <= w.data[0];
                9: cr_q.sat <= FAULT == 6 && w.data[1:0] == 2 ? 2'b11 : w.data[1:0];
                10: cr_q.ups_sign <= w.data[0];
                11: cr_q.unpack_sign <= w.data[0];
                default: begin end
            endcase
        end
        if (cls == CT_RC_SR) begin
            case (index)
                0: sr_q.carry <= FAULT == 8 ? (w.data[0] | w.data[1]) : w.data[0];
                1: sr_q.compr_uf <= FAULT == 8 ? (w.data[0] | w.data[1]) : w.data[0];
                2: sr_q.f2f <= w.data[4:0];
                3: sr_q.f2i <= w.data[4:0];
                4: sr_q.fp <= w.data[4:0];
                5: sr_q.ms0 <= FAULT == 8 ? (w.data[0] | w.data[1]) : w.data[0];
                6: sr_q.srs_of <= FAULT == 8 ? (w.data[0] | w.data[1]) : w.data[0];
                7: begin
                    sr_q.ss0_last <= FAULT == 7 ? w.data[1] : w.data[0];
                    sr_q.ss0_ok <= FAULT == 7 ? w.data[0] : w.data[1];
                end
                8: sr_q.sparse_of <= FAULT == 8 ? (w.data[0] | w.data[1]) : w.data[0];
                9: sr_q.ups_of <= FAULT == 8 ? (w.data[0] | w.data[1]) : w.data[0];
                default: begin end
            endcase
        end
    endtask

    task automatic invert_cr(input logic [4:0] index);
        case (index)
            0: cr_q.vadd_sign <= ~cr_q.vadd_sign;
            1: cr_q.f2f_mask <= ~cr_q.f2f_mask;
            2: cr_q.f2i_mask <= ~cr_q.f2i_mask;
            3: cr_q.fp_mask <= ~cr_q.fp_mask;
            4: cr_q.mcd_en <= ~cr_q.mcd_en;
            5: cr_q.pack_sign <= ~cr_q.pack_sign;
            6: cr_q.rnd <= ~cr_q.rnd;
            7: cr_q.scd_en <= ~cr_q.scd_en;
            8: cr_q.srs_sign <= ~cr_q.srs_sign;
            9: cr_q.sat <= ~cr_q.sat;
            10: cr_q.ups_sign <= ~cr_q.ups_sign;
            11: cr_q.unpack_sign <= ~cr_q.unpack_sign;
            default: begin end
        endcase
    endtask

    task automatic invert_sr(input logic [4:0] index);
        case (index)
            0: sr_q.carry <= ~sr_q.carry;
            1: sr_q.compr_uf <= ~sr_q.compr_uf;
            2: sr_q.f2f <= ~sr_q.f2f;
            3: sr_q.f2i <= ~sr_q.f2i;
            4: sr_q.fp <= ~sr_q.fp;
            5: sr_q.ms0 <= ~sr_q.ms0;
            6: sr_q.srs_of <= ~sr_q.srs_of;
            7: begin
                sr_q.ss0_last <= ~sr_q.ss0_last;
                sr_q.ss0_ok <= ~sr_q.ss0_ok;
            end
            8: sr_q.sparse_of <= ~sr_q.sparse_of;
            9: sr_q.ups_of <= ~sr_q.ups_of;
            default: begin end
        endcase
    endtask

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            undefined_q <= 1'b0;
            seq_q <= '0;
            if (FAULT != 31) begin
                cr_q <= '0;
                sr_q <= '0;
                cr_q.mcd_en <= 1'b1;
                cr_q.scd_en <= FAULT == 32 ? 1'b0 : 1'b1;
                if (FAULT == 33) begin
                    sr_q.ss0_last <= sr_q.ss0_last;
                    sr_q.ss0_ok <= sr_q.ss0_ok;
                end
            end
        end
        else begin
            if (env_violation)
                undefined_q <= 1'b1;
            if (pipe_i.iss)
                seq_q <= seq_q + 1'b1;
            if ((pipe_i.step || FAULT == 28 || FAULT == 29) &&
                (FAULT != 30 || pipe_i.iss)) begin
            if ((pipe_i.step || FAULT == 29) &&
                !(FAULT == 24 && status_write) &&
                (!is_target(wr_i[0], CT_RC_SR, 1) || FAULT == 23) &&
                (!is_target(wr_i[1], CT_RC_SR, 1) || FAULT == 23))
                sr_q.compr_uf <= FAULT == 22 ? (flag_i[0].compr_uf |
                                  flag_i[1].compr_uf | flag_i[2].compr_uf) :
                                  FAULT == 21 ? (sr_q.compr_uf ^ flag_i[0].compr_uf ^
                                  flag_i[1].compr_uf ^ flag_i[2].compr_uf) :
                                  sr_q.compr_uf | flag_i[0].compr_uf |
                                  flag_i[1].compr_uf | (FAULT == 20 && flag_i[1].compr_uf ?
                                  1'b0 : flag_i[2].compr_uf);
            if ((pipe_i.step || FAULT == 29) &&
                !(FAULT == 24 && status_write) &&
                (!is_target(wr_i[0], CT_RC_SR, 2) || FAULT == 23) &&
                (!is_target(wr_i[1], CT_RC_SR, 2) || FAULT == 23))
                sr_q.f2f <= FAULT == 22 ? (flag_i[0].f2f | flag_i[1].f2f | flag_i[2].f2f) :
                            FAULT == 21 ? (sr_q.f2f ^ flag_i[0].f2f ^ flag_i[1].f2f ^
                            flag_i[2].f2f) :
                            sr_q.f2f | flag_i[0].f2f | flag_i[1].f2f |
                            (FAULT == 20 && |flag_i[1].f2f ? 5'b0 : flag_i[2].f2f);
            if ((pipe_i.step || FAULT == 29) &&
                !(FAULT == 24 && status_write) &&
                (!is_target(wr_i[0], CT_RC_SR, 3) || FAULT == 23) &&
                (!is_target(wr_i[1], CT_RC_SR, 3) || FAULT == 23))
                sr_q.f2i <= FAULT == 22 ? (flag_i[0].f2i | flag_i[1].f2i | flag_i[2].f2i) :
                            FAULT == 21 ? (sr_q.f2i ^ flag_i[0].f2i ^ flag_i[1].f2i ^
                            flag_i[2].f2i) :
                            sr_q.f2i | flag_i[0].f2i | flag_i[1].f2i |
                            (FAULT == 20 && |flag_i[1].f2i ? 5'b0 : flag_i[2].f2i);
            if ((pipe_i.step || FAULT == 29) &&
                !(FAULT == 24 && status_write) &&
                (!is_target(wr_i[0], CT_RC_SR, 4) || FAULT == 23) &&
                (!is_target(wr_i[1], CT_RC_SR, 4) || FAULT == 23))
                sr_q.fp <= FAULT == 22 ? (flag_i[0].fp | flag_i[1].fp | flag_i[2].fp) :
                           FAULT == 21 ? (sr_q.fp ^ flag_i[0].fp ^ flag_i[1].fp ^
                           flag_i[2].fp) :
                           sr_q.fp | flag_i[0].fp | flag_i[1].fp |
                           (FAULT == 20 && |flag_i[1].fp ? 5'b0 : flag_i[2].fp);
            if ((pipe_i.step || FAULT == 29) &&
                !(FAULT == 24 && status_write) &&
                !is_target(wr_i[0], CT_RC_SR, 6) &&
                !is_target(wr_i[1], CT_RC_SR, 6))
                sr_q.srs_of <= FAULT == 22 ?
                               (flag_i[0].srs_of | flag_i[1].srs_of | flag_i[2].srs_of) :
                               sr_q.srs_of | flag_i[0].srs_of |
                               flag_i[1].srs_of | flag_i[2].srs_of;
            if ((pipe_i.step || FAULT == 29) &&
                !(FAULT == 24 && status_write) &&
                !is_target(wr_i[0], CT_RC_SR, 8) &&
                !is_target(wr_i[1], CT_RC_SR, 8))
                sr_q.sparse_of <= FAULT == 22 ?
                                  (flag_i[0].sparse_of | flag_i[1].sparse_of |
                                   flag_i[2].sparse_of) :
                                  sr_q.sparse_of | flag_i[0].sparse_of |
                                  flag_i[1].sparse_of | flag_i[2].sparse_of;
            if ((pipe_i.step || FAULT == 29) &&
                !(FAULT == 24 && status_write) &&
                !is_target(wr_i[0], CT_RC_SR, 9) &&
                !is_target(wr_i[1], CT_RC_SR, 9))
                sr_q.ups_of <= FAULT == 22 ?
                               (flag_i[0].ups_of | flag_i[1].ups_of | flag_i[2].ups_of) :
                               sr_q.ups_of | flag_i[0].ups_of |
                               flag_i[1].ups_of | flag_i[2].ups_of;

            if ((pipe_i.step || FAULT == 28) && (carry_i.we || FAULT == 27))
                sr_q.carry <= carry_i.val;
            if ((pipe_i.step || FAULT == 28) && (ms0_i.we || FAULT == 27) &&
                !(FAULT == 19 && carry_i.we && ms0_i.we))
                sr_q.ms0 <= ms0_i.val;
            if ((pipe_i.step || FAULT == 28) && ss0_i.we) begin
                sr_q.ss0_ok <= ss0_i.ok;
                if (FAULT != 18 || ss0_i.ok)
                    sr_q.ss0_last <= ss0_i.last;
            end

            if ((pipe_i.step || FAULT == 28) &&
                (wr_i[1].we || (FAULT == 26 && !wr_i[1].we &&
                                 (wr_i[1].stg == 0 || wr_i[1].stg == 15))) &&
                !(FAULT == 25 && !wr_i[0].we && wr_i[0].dst.cls == CT_RC_SR) &&
                !(FAULT == 11 && wr_i[0].we &&
                  (wr_i[0].dst.cls == CT_RC_CR || wr_i[0].dst.cls == CT_RC_SR) &&
                  (wr_i[0].dst.cls != wr_i[1].dst.cls ||
                   wr_i[0].dst.idx != wr_i[1].dst.idx)) &&
                ((wr_i[1].dst.cls == CT_RC_CR ||
                  wr_i[1].dst.cls == CT_RC_SR) || FAULT == 26)) begin
                if (!(wr_i[1].dst.cls == CT_RC_SR &&
                      ((wr_i[1].dst.idx == 0 && carry_i.we &&
                        (FAULT == 16 ? wr_i[1].stg < 2 : wr_i[1].stg >= 1)) ||
                       (wr_i[1].dst.idx == 5 && ms0_i.we &&
                        (FAULT == 12 || (FAULT != 13 && wr_i[1].stg >= 3)) &&
                        !(FAULT == 14 && wr_i[1].stg >= 2) &&
                        !(FAULT == 15 && wr_i[1].stg >= 5)) ||
                       (wr_i[1].dst.idx == 7 && ss0_i.we &&
                        (wr_i[1].stg >= 8 || (FAULT == 17 && wr_i[1].stg >= 7))))))
                    apply_write(wr_i[1]);
            end
            if ((pipe_i.step || FAULT == 28) &&
                (wr_i[0].we || (FAULT == 26 && !wr_i[0].we &&
                                 (wr_i[0].stg == 0 || wr_i[0].stg == 15))) &&
                ((wr_i[0].dst.cls == CT_RC_CR ||
                  wr_i[0].dst.cls == CT_RC_SR) || FAULT == 26)) begin
                if (!(wr_i[0].dst.cls == wr_i[1].dst.cls &&
                      wr_i[0].dst.idx == wr_i[1].dst.idx && wr_i[1].we &&
                      (FAULT == 9 ||
                       (wr_i[1].stg == 1 && FAULT != 9) ||
                       (FAULT == 10 && wr_i[1].stg == 7))))
                    apply_write(wr_i[0]);
            end
            if (FAULT == 23 && wr_i[1].we && wr_i[1].dst.cls == CT_RC_SR &&
                wr_i[1].dst.idx == 1 && !wr_i[1].data[0] &&
                (flag_i[0].compr_uf || flag_i[1].compr_uf || flag_i[2].compr_uf))
                sr_q.compr_uf <= 1'b1;
            if (FAULT == 23 && wr_i[1].we && wr_i[1].dst.cls == CT_RC_SR &&
                wr_i[1].dst.idx == 2 && !(|wr_i[1].data[4:0]) &&
                (|flag_i[0].f2f || |flag_i[1].f2f || |flag_i[2].f2f))
                sr_q.f2f <= '1;
            if (FAULT == 23 && wr_i[1].we && wr_i[1].dst.cls == CT_RC_SR &&
                wr_i[1].dst.idx == 3 && !(|wr_i[1].data[4:0]) &&
                (|flag_i[0].f2i || |flag_i[1].f2i || |flag_i[2].f2i))
                sr_q.f2i <= '1;
            if (FAULT == 23 && wr_i[1].we && wr_i[1].dst.cls == CT_RC_SR &&
                wr_i[1].dst.idx == 4 && !(|wr_i[1].data[4:0]) &&
                (|flag_i[0].fp || |flag_i[1].fp || |flag_i[2].fp))
                sr_q.fp <= '1;
            if (FAULT == 23 && wr_i[1].we && wr_i[1].dst.cls == CT_RC_SR &&
                wr_i[1].dst.idx == 6 && !wr_i[1].data[0] &&
                (flag_i[0].srs_of || flag_i[1].srs_of || flag_i[2].srs_of))
                sr_q.srs_of <= 1'b1;
            if (FAULT == 23 && wr_i[1].we && wr_i[1].dst.cls == CT_RC_SR &&
                wr_i[1].dst.idx == 8 && !wr_i[1].data[0] &&
                (flag_i[0].sparse_of || flag_i[1].sparse_of || flag_i[2].sparse_of))
                sr_q.sparse_of <= 1'b1;
            if (FAULT == 23 && wr_i[1].we && wr_i[1].dst.cls == CT_RC_SR &&
                wr_i[1].dst.idx == 9 && !wr_i[1].data[0] &&
                (flag_i[0].ups_of || flag_i[1].ups_of || flag_i[2].ups_of))
                sr_q.ups_of <= 1'b1;
            if (wr_i[0].we && wr_i[1].we &&
                wr_i[0].dst.cls == wr_i[1].dst.cls &&
                wr_i[0].dst.idx == wr_i[1].dst.idx && wr_i[1].stg == 1) begin
                if (wr_i[0].dst.cls == CT_RC_CR)
                    invert_cr(wr_i[0].dst.idx);
                if (wr_i[0].dst.cls == CT_RC_SR)
                    invert_sr(wr_i[0].dst.idx);
            end
            if (wr_i[1].we && wr_i[1].dst.cls == CT_RC_SR &&
                wr_i[1].dst.idx == 0 && carry_i.we && wr_i[1].stg == 1)
                invert_sr(0);
            if (wr_i[1].we && wr_i[1].dst.cls == CT_RC_SR &&
                wr_i[1].dst.idx == 5 && ms0_i.we && wr_i[1].stg == 3)
                invert_sr(5);
        end
    end
    end

    always_comb begin
        cr_o = undefined_q ? ~cr_q : cr_q;
        sr_o = undefined_q ? ~sr_q : sr_q;
    end
endmodule
/* verilator lint_on UNUSEDSIGNAL */
