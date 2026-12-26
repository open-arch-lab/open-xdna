import ct_pkg::ct_pipe_t, ct_pkg::ct_mov_ctl_t, ct_pkg::ct_mova_ctl_t, ct_pkg::ct_cr_t, ct_pkg::ct_sr_t, ct_pkg::ct_zol_t, ct_pkg::ct_swr_t, ct_pkg::ct_sreg_t, ct_pkg::ct_mov_op_e, ct_pkg::CT_RC_R, ct_pkg::CT_RC_P, ct_pkg::CT_RC_M, ct_pkg::CT_RC_DN, ct_pkg::CT_RC_DJ, ct_pkg::CT_RC_DC, ct_pkg::CT_RC_S, ct_pkg::CT_RC_SPC, ct_pkg::CT_RC_CR, ct_pkg::CT_RC_SR, ct_pkg::CT_MOV_NOP, ct_pkg::CT_MOV_REG, ct_pkg::CT_MOV_IMM, ct_pkg::CT_MOV_ADD, ct_pkg::CT_MOV_CNTR;

module ct_mov_checks (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_mov_ctl_t ctl_i,
    input ct_mova_ctl_t mova_i,
    input logic [31:0] src_i,
    input ct_cr_t cr_i,
    input ct_sr_t sr_i,
    input ct_zol_t zol_i,
    input logic [31:0] core_id_i,
    input logic [63:0] cntr_i,
    input ct_swr_t [1:0] vx_i,
    input ct_swr_t mova_o,
    input ct_swr_t wr_o,
    input ct_swr_t wrh_o,
    input logic conflict_o
);
    logic defined;
    logic prev_rst_q;
    logic [31:0] src_prev_q;
    logic prev_step_q;
    ct_cr_t cr_prev_q;
    ct_sr_t sr_prev_q;
    ct_zol_t zol_prev_q;
    oxd_formal_reset_history reset_history (.clk(clk), .rst_n(rst_n), .defined_o(defined));

    function automatic logic legal_sreg(input ct_sreg_t s);
        case (s.cls)
            CT_RC_R: legal_sreg = 1'b1;
            CT_RC_P, CT_RC_M, CT_RC_DN, CT_RC_DJ, CT_RC_DC: legal_sreg = s.idx < 8;
            CT_RC_S: legal_sreg = s.idx < 4;
            CT_RC_SPC: legal_sreg = s.idx == 0 || s.idx == 2 || s.idx == 4 ||
                s.idx == 6 || s.idx == 8 || s.idx == 10 || s.idx == 12;
            CT_RC_CR: legal_sreg = s.idx < 12;
            CT_RC_SR: legal_sreg = s.idx < 10;
            default: legal_sreg = 1'b0;
        endcase
    endfunction

    function automatic logic [31:0] source_value(input ct_sreg_t s);
        case (s.cls)
            CT_RC_CR: case (s.idx)
                0: source_value = {31'b0, cr_i.vadd_sign};
                1: source_value = {27'b0, cr_i.f2f_mask};
                2: source_value = {27'b0, cr_i.f2i_mask};
                3: source_value = {27'b0, cr_i.fp_mask};
                4: source_value = {31'b0, cr_i.mcd_en};
                5: source_value = {31'b0, cr_i.pack_sign};
                6: source_value = {28'b0, cr_i.rnd};
                7: source_value = {31'b0, cr_i.scd_en};
                8: source_value = {31'b0, cr_i.srs_sign};
                9: source_value = {30'b0, cr_i.sat};
                10: source_value = {31'b0, cr_i.ups_sign};
                11: source_value = {31'b0, cr_i.unpack_sign};
                default: source_value = 32'b0;
            endcase
            CT_RC_SR: case (s.idx)
                0: source_value = {31'b0, sr_i.carry};
                1: source_value = {31'b0, sr_i.compr_uf};
                2: source_value = {27'b0, sr_i.f2f};
                3: source_value = {27'b0, sr_i.f2i};
                4: source_value = {27'b0, sr_i.fp};
                5: source_value = {31'b0, sr_i.ms0};
                6: source_value = {31'b0, sr_i.srs_of};
                7: source_value = {30'b0, sr_i.ss0_ok, sr_i.ss0_last};
                8: source_value = {31'b0, sr_i.sparse_of};
                9: source_value = {31'b0, sr_i.ups_of};
                default: source_value = 32'b0;
            endcase
            CT_RC_SPC: case (s.idx)
                0: source_value = {12'b0, zol_i.ls};
                6: source_value = core_id_i;
                8: source_value = {12'b0, zol_i.le};
                10: source_value = zol_i.lc;
                default: source_value = src_i;
            endcase
            default: source_value = src_i;
        endcase
    endfunction

    typedef struct packed {
        logic valid;
        ct_mov_op_e op;
        ct_sreg_t dst;
        ct_sreg_t src;
        logic [31:0] imm;
        logic [31:0] data;
        logic [3:0] stg;
        logic pair;
    } stage_t;
    stage_t [6:0] stage_q;
    logic [6:0] pkt_q;
    ct_mova_ctl_t mova_q;
    logic vx_env_ok;
`ifdef CT_MOV_COVER
    logic cover_step_prev_q;
    logic cover_iss_prev_q;
    logic [31:0] cover_src_prev_q;
    ct_cr_t cover_cr_prev_q;
    ct_sr_t cover_sr_prev_q;
    ct_zol_t cover_zol_prev_q;
    logic [31:0] cover_core_prev_q;
    logic [63:0] cover_cntr_prev_q;
    ct_mov_ctl_t cover_ctl_prev_q;
    ct_mova_ctl_t cover_mova_prev_q;
    ct_swr_t [1:0] cover_vx_prev_q;
    logic [2:0] cover_stall_q;
    logic [6:0] cover_rst_pending_q;
    logic cover_rewrite_pending_q;
    logic cover_rewrite_changed_q;
    logic [31:0] cover_rewrite_value_q;
`endif

    function automatic logic [31:0] e1_data(input stage_t item);
        case (item.op)
            CT_MOV_REG: e1_data = source_value(item.src);
            CT_MOV_ADD: e1_data = source_value(item.src) + item.imm;
            default: e1_data = item.data;
        endcase
    endfunction

    function automatic logic [31:0] stage_data(input integer n);
        if (n == 0 && stage_q[n].valid &&
            (stage_q[n].op == CT_MOV_REG || stage_q[n].op == CT_MOV_ADD))
            stage_data = e1_data(stage_q[n]);
        else
            stage_data = stage_q[n].data;
    endfunction

    function automatic logic add_carry(input stage_t item);
        logic [32:0] sum;
        begin
            sum = {1'b0, source_value(item.src)} + {1'b0, item.imm};
            add_carry = sum[32];
        end
    endfunction

    function automatic logic stage_active(input integer n);
        stage_active = stage_q[n].valid &&
            ((stage_q[n].op == CT_MOV_REG && stage_q[n].stg == 4'(n + 1)) ||
             (stage_q[n].op != CT_MOV_REG && n == 0));
    endfunction

    function automatic logic stage_winner(input integer n);
        stage_winner = stage_active(n);
        if (n > 0) begin
            if (stage_active(0) || vx_i[0].we) stage_winner = 1'b0;
            for (int m = 1; m < n; m++)
                if (stage_active(m)) stage_winner = 1'b0;
        end
    endfunction

    ct_swr_t ref_wr, ref_wrh;
    logic ref_conflict;
    integer write_count;
    always_comb begin
        ref_wr = '0;
        ref_wrh = '0;
        write_count = 0;
        for (int n = 0; n < 7; n++)
            if (stage_active(n)) write_count = write_count + 1;
        if (vx_i[0].we) write_count = write_count + 1;

        if (stage_active(0)) begin
            ref_wr.we = 1'b1;
            ref_wr.dst = stage_q[0].dst;
            ref_wr.data = stage_data(0);
            ref_wr.stg = stage_q[0].stg;
            if (stage_q[0].pair) begin
                ref_wrh.we = 1'b1;
                ref_wrh.dst = stage_q[0].dst;
                ref_wrh.dst.idx = stage_q[0].dst.idx + 1'b1;
                ref_wrh.data = cntr_i[63:32];
                ref_wrh.stg = stage_q[0].stg;
            end
        end else if (vx_i[0].we) begin
            ref_wr = vx_i[0];
            ref_wrh = vx_i[1].we ? vx_i[1] : '0;
        end else begin
            for (int n = 1; n < 7; n++) begin
                if (stage_active(n) && !ref_wr.we) begin
                    ref_wr.we = 1'b1;
                    ref_wr.dst = stage_q[n].dst;
                    ref_wr.data = stage_data(n);
                    ref_wr.stg = stage_q[n].stg;
                end
            end
        end
        ref_conflict = pipe_i.step && write_count > 1;
    end

    always_comb begin
        vx_env_ok = (pkt_q[1] || (!vx_i[0].we && !vx_i[1].we)) &&
            (!vx_i[0].we || (vx_i[0].stg == 4'd2 && vx_i[0].dst.cls == CT_RC_R)) &&
            (!vx_i[1].we || (vx_i[1].stg == 4'd2 && vx_i[1].dst.cls == CT_RC_R && vx_i[0].we)) &&
            (!pkt_q[1] || (stage_q[1].op != CT_MOV_REG || stage_q[1].stg != 4'd2) || !vx_i[0].we);
    end

    always_ff @(posedge clk) begin
        if (defined && rst_n) begin
            PIPE_ENV_STEP: assume (!pipe_i.iss || pipe_i.step);
            PIPE_ENV_CTL: assume (!pipe_i.iss || ctl_i.op == CT_MOV_NOP ||
                (ctl_i.op <= CT_MOV_CNTR && legal_sreg(ctl_i.dst) &&
                 (ctl_i.op != CT_MOV_REG || ctl_i.dly <= 3'd6) &&
                 ((ctl_i.op != CT_MOV_REG && ctl_i.op != CT_MOV_ADD) || legal_sreg(ctl_i.src)) &&
                 (ctl_i.op != CT_MOV_CNTR ||
                  (ctl_i.dst.cls == CT_RC_R && !ctl_i.dst.idx[0]))));
            PIPE_ENV_OPND: assume (prev_step_q || !prev_rst_q ||
                (src_i == src_prev_q && cr_i == cr_prev_q && sr_i == sr_prev_q && zol_i == zol_prev_q));
            MOV_ENV_VX0: assume (!vx_i[0].we ||
                (vx_i[0].stg == 4'd2 && vx_i[0].dst.cls == CT_RC_R));
            MOV_ENV_VX1: assume (!vx_i[1].we ||
                (vx_i[1].stg == 4'd2 && vx_i[1].dst.cls == CT_RC_R && vx_i[0].we));
            MOV_ENV_VX_EMPTY: assume (pkt_q[1] || (!vx_i[0].we && !vx_i[1].we));
            MOV_ENV_VX_DLY: assume (!pkt_q[1] ||
                (stage_q[1].op != CT_MOV_REG || stage_q[1].stg != 4'd2) || !vx_i[0].we);
        end
        if (defined && prev_rst_q && vx_env_ok) begin
            MOV_PORT: assert (wr_o.we == ref_wr.we && wrh_o.we == ref_wrh.we &&
                              (!wr_o.we || wr_o.stg == ref_wr.stg));
            MOV_CONFLICT: assert (conflict_o == ref_conflict);
            if (stage_q[0].valid && stage_q[0].op == CT_MOV_REG && stage_q[0].stg == 4'd1 && wr_o.we)
                MOV_SRC: assert (wr_o.data == stage_data(0) && wr_o.dst == stage_q[0].dst &&
                                 wr_o.stg == 4'd1);
            if (stage_q[0].valid && (stage_q[0].op == CT_MOV_IMM || stage_q[0].op == CT_MOV_ADD) && wr_o.we)
                MOV_VAL: assert (wr_o.data == stage_data(0) && wr_o.dst == stage_q[0].dst &&
                                 wr_o.stg == 4'd1);
            if (stage_q[0].valid && stage_q[0].op == CT_MOV_CNTR && wr_o.we)
                MOV_CNTR: assert (wr_o.data == cntr_i[31:0] && wr_o.dst == stage_q[0].dst &&
                                  wr_o.stg == 4'd1 && wrh_o.we && wrh_o.data == cntr_i[63:32]);
            if (stage_q[0].valid && stage_q[0].op == CT_MOV_CNTR && wr_o.we)
                MOV_PAIR: assert (wrh_o.we && wrh_o.dst.cls == CT_RC_R &&
                                  wrh_o.dst.idx == wr_o.dst.idx + 1'b1 && wrh_o.stg == wr_o.stg);
            if (vx_i[0].we && !stage_active(0))
                MOV_PORT_VX: assert (wr_o == vx_i[0] && wrh_o.we == vx_i[1].we &&
                    (!vx_i[1].we || (wrh_o.dst == vx_i[1].dst && wrh_o.data == vx_i[1].data &&
                                     wrh_o.stg == vx_i[1].stg)));
        end
        if (defined && prev_rst_q)
            MOV_MOVA: assert (mova_o.we == mova_q.valid);
        if (defined && mova_o.we)
            MOV_MOVA_DATA: assert (mova_o.dst == mova_q.dst &&
                mova_o.data == {{21{mova_q.imm[10]}}, mova_q.imm} && mova_o.stg == 4'd1);
        if (defined && !prev_rst_q && vx_env_ok)
            MOV_RST: assert (!wr_o.we && !wrh_o.we);
        if (defined && !prev_rst_q)
            MOV_RST_MOVA: assert (!mova_o.we);

        src_prev_q <= src_i;
        prev_step_q <= pipe_i.step;
        cr_prev_q <= cr_i;
        sr_prev_q <= sr_i;
        zol_prev_q <= zol_i;
        prev_rst_q <= rst_n;
        if (!rst_n) begin
            prev_rst_q <= 1'b0;
            prev_step_q <= 1'b0;
            mova_q <= '0;
            for (int n = 0; n < 7; n++) begin
                stage_q[n] <= '0;
                pkt_q[n] <= 1'b0;
            end
        end else if (pipe_i.step) begin
            for (int n = 6; n > 0; n--) begin
                stage_q[n] <= stage_q[n-1];
                pkt_q[n] <= pkt_q[n-1];
            end
            pkt_q[0] <= pipe_i.iss;
            if (stage_q[0].valid && (stage_q[0].op == CT_MOV_REG || stage_q[0].op == CT_MOV_ADD))
                stage_q[1].data <= e1_data(stage_q[0]);
            stage_q[0] <= '0;
            if (pipe_i.iss) begin
                mova_q <= mova_i;
                if (ctl_i.op != CT_MOV_NOP) begin
                    stage_q[0].valid <= 1'b1;
                    stage_q[0].op <= ctl_i.op;
                    stage_q[0].dst <= ctl_i.dst;
                    stage_q[0].src <= ctl_i.src;
                    stage_q[0].imm <= ctl_i.imm;
                    stage_q[0].data <= ctl_i.op == CT_MOV_IMM ? ctl_i.imm : 32'b0;
                    stage_q[0].stg <= ctl_i.op == CT_MOV_REG ? 4'(ctl_i.dly + 1) : 4'd1;
                    stage_q[0].pair <= ctl_i.op == CT_MOV_CNTR;
                end
            end else begin
                mova_q <= '0;
            end
        end
`ifdef CT_MOV_COVER
        cover_step_prev_q <= pipe_i.step;
        cover_iss_prev_q <= pipe_i.iss;
        cover_src_prev_q <= src_i;
        cover_cr_prev_q <= cr_i;
        cover_sr_prev_q <= sr_i;
        cover_zol_prev_q <= zol_i;
        cover_core_prev_q <= core_id_i;
        cover_cntr_prev_q <= cntr_i;
        cover_ctl_prev_q <= ctl_i;
        cover_mova_prev_q <= mova_i;
        cover_vx_prev_q <= vx_i;
        if (!rst_n)
            cover_stall_q <= '0;
        else if (!pipe_i.step && cover_stall_q != 3'd7)
            cover_stall_q <= cover_stall_q + 1'b1;
        else if (pipe_i.step)
            cover_stall_q <= '0;
        if (!rst_n) begin
            cover_rewrite_pending_q <= 1'b0;
            cover_rewrite_changed_q <= 1'b0;
            cover_rewrite_value_q <= '0;
        end else begin
            if (!cover_rewrite_pending_q && pipe_i.step && stage_q[0].valid &&
                stage_q[0].op == CT_MOV_REG && stage_q[0].src.cls == CT_RC_R && stage_q[0].stg == 4'd7) begin
                cover_rewrite_pending_q <= 1'b1;
                cover_rewrite_changed_q <= 1'b0;
                cover_rewrite_value_q <= source_value(stage_q[0].src);
            end else if (cover_rewrite_pending_q) begin
                if (src_i != cover_rewrite_value_q)
                    cover_rewrite_changed_q <= 1'b1;
                if (stage_q[6].valid && stage_q[6].op == CT_MOV_REG && wr_o.we)
                    cover_rewrite_pending_q <= 1'b0;
            end
        end
        if (!rst_n) begin
            for (int k = 0; k < 7; k++)
                cover_rst_pending_q[k] <= defined && stage_q[k].valid &&
                    stage_q[k].op == CT_MOV_REG && stage_q[k].stg == 4'd7;
        end else begin
            cover_rst_pending_q <= '0;
        end
`endif
    end

    generate
        for (genvar n = 1; n < 7; n++) begin : gen_stage_assert
            always_ff @(posedge clk) begin
                if (defined && (rst_n || prev_rst_q) && stage_winner(n) && wr_o.we)
                    MOV_STAGE: assert (wr_o.stg == 4'(n + 1) && wr_o.dst == stage_q[n].dst &&
                                       wr_o.data == stage_data(n));
            end
        end
    endgenerate

`ifdef CT_MOV_COVER
`ifdef CT_MOV_COVER_ENV
    // MOV_ENV_VX: one result, a pair of results, and no result.
    always_ff @(posedge clk) begin
        cover_env_vx_one: cover (defined && rst_n && vx_i[0].we && !vx_i[1].we && wr_o == vx_i[0]);
        cover_env_vx_pair: cover (defined && rst_n && vx_i[0].we && vx_i[1].we && wr_o == vx_i[0] && wrh_o == vx_i[1]);
        cover_env_vx_none: cover (defined && rst_n && !vx_i[0].we && !vx_i[1].we && !wr_o.we);
        // PIPE_ENV_OPND: one stalled cycle and multiple stalled cycles keep operands unchanged.
        cover_env_opnd_stall_one: cover (defined && rst_n && prev_rst_q && pipe_i.step &&
            cover_stall_q == 3'd1 && src_i == src_prev_q && cr_i == cr_prev_q &&
            sr_i == sr_prev_q && zol_i == zol_prev_q);
        cover_env_opnd_stall_many: cover (defined && rst_n && prev_rst_q && pipe_i.step &&
            cover_stall_q >= 3'd2 && src_i == src_prev_q && cr_i == cr_prev_q &&
            sr_i == sr_prev_q && zol_i == zol_prev_q);
        cover_env_opnd_after_step: cover (defined && rst_n && prev_rst_q && pipe_i.step &&
            cover_step_prev_q == 1'b1 &&
            (src_i != src_prev_q || cr_i != cr_prev_q || sr_i != sr_prev_q || zol_i != zol_prev_q));
    end
`endif
`ifdef CT_MOV_COVER_SRC
    // MOV_SRC: every control-register and status-register number is selected.
    generate
        for (genvar k = 0; k < 12; k++) begin : gen_cover_src_cr
            always_ff @(posedge clk) begin
                cover_src_cr: cover (defined && rst_n && stage_q[0].valid &&
                    stage_q[0].op == CT_MOV_REG && stage_q[0].stg == 4'd1 &&
                    stage_q[0].src.cls == CT_RC_CR && stage_q[0].src.idx == k &&
                    source_value(stage_q[0].src) != 0 && wr_o.we &&
                    wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
            end
        end
        for (genvar k = 0; k < 10; k++) begin : gen_cover_src_sr
            always_ff @(posedge clk) begin
                cover_src_sr: cover (defined && rst_n && stage_q[0].valid &&
                    stage_q[0].op == CT_MOV_REG && stage_q[0].stg == 4'd1 &&
                    stage_q[0].src.cls == CT_RC_SR && stage_q[0].src.idx == k &&
                    source_value(stage_q[0].src) != 0 && wr_o.we &&
                    wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
            end
        end
    endgenerate
    always_ff @(posedge clk) begin
        cover_src_ls: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_REG &&
            stage_q[0].stg == 4'd1 && stage_q[0].src.cls == CT_RC_SPC && stage_q[0].src.idx == 5'd0 &&
            source_value(stage_q[0].src) != 0 && wr_o.we && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
        cover_src_le: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_REG &&
            stage_q[0].stg == 4'd1 && stage_q[0].src.cls == CT_RC_SPC && stage_q[0].src.idx == 5'd8 &&
            source_value(stage_q[0].src) != 0 && wr_o.we && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
        cover_src_lc: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_REG &&
            stage_q[0].stg == 4'd1 && stage_q[0].src.cls == CT_RC_SPC && stage_q[0].src.idx == 5'd10 &&
            source_value(stage_q[0].src) != 0 && wr_o.we && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
        cover_src_core_id: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_REG &&
            stage_q[0].stg == 4'd1 && stage_q[0].src.cls == CT_RC_SPC && stage_q[0].src.idx == 5'd6 &&
            source_value(stage_q[0].src) != 0 && wr_o.we && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
        cover_src_reg: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_REG &&
            stage_q[0].stg == 4'd1 && stage_q[0].src.cls == CT_RC_R && source_value(stage_q[0].src) != 0 &&
            wr_o.we && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
        cover_src_changed: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_REG &&
            stage_q[0].stg == 4'd1 && stage_q[0].src.cls == CT_RC_R && source_value(stage_q[0].src) != 0 &&
            src_i != cover_src_prev_q && wr_o.we && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
    end
`endif
`ifdef CT_MOV_COVER_VAL
    // MOV_VAL: all operations, carry out of bit 31, and immediate boundary values.
    always_ff @(posedge clk) begin
        cover_val_reg: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_REG && wr_o.we && wr_o.data == stage_data(0));
        cover_val_imm: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_IMM && wr_o.we && wr_o.data == stage_data(0));
        cover_val_add: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_ADD && wr_o.we && wr_o.data == stage_data(0));
        cover_val_cntr: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_CNTR && wr_o.we && wrh_o.we);
        cover_val_add_carry: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_ADD &&
            add_carry(stage_q[0]) && wr_o.we && wr_o.data == stage_data(0));
        cover_val_imm_low: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_IMM &&
            stage_q[0].imm == 32'h8000_0000 && wr_o.we && wr_o.data == stage_data(0));
        cover_val_imm_high: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_IMM &&
            stage_q[0].imm == 32'h7fff_ffff && wr_o.we && wr_o.data == stage_data(0));
        cover_val_imm_zero: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_IMM &&
            stage_q[0].imm == 32'h0000_0000 && wr_o.we && wr_o.data == stage_data(0));
        cover_val_imm_ones: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_IMM &&
            stage_q[0].imm == 32'hffff_ffff && wr_o.we && wr_o.data == stage_data(0));
    end
`endif
`ifdef CT_MOV_COVER_STAGE
    // MOV_STAGE: each dly value writes at its specified E level.
    always_ff @(posedge clk) begin
        cover_stage_dly0: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_REG && stage_q[0].stg == 4'd1 && wr_o.we && wr_o.stg == 4'd1 && wr_o.data == stage_data(0));
        cover_stage_dly1: cover (defined && rst_n && stage_q[1].valid && stage_q[1].op == CT_MOV_REG && stage_q[1].stg == 4'd2 && wr_o.we && wr_o.stg == 4'd2 && wr_o.data == stage_data(1));
        cover_stage_dly2: cover (defined && rst_n && stage_q[2].valid && stage_q[2].op == CT_MOV_REG && stage_q[2].stg == 4'd3 && wr_o.we && wr_o.stg == 4'd3 && wr_o.data == stage_data(2));
        cover_stage_dly3: cover (defined && rst_n && stage_q[3].valid && stage_q[3].op == CT_MOV_REG && stage_q[3].stg == 4'd4 && wr_o.we && wr_o.stg == 4'd4 && wr_o.data == stage_data(3));
        cover_stage_dly4: cover (defined && rst_n && stage_q[4].valid && stage_q[4].op == CT_MOV_REG && stage_q[4].stg == 4'd5 && wr_o.we && wr_o.stg == 4'd5 && wr_o.data == stage_data(4));
        cover_stage_dly5: cover (defined && rst_n && stage_q[5].valid && stage_q[5].op == CT_MOV_REG && stage_q[5].stg == 4'd6 && wr_o.we && wr_o.stg == 4'd6 && wr_o.data == stage_data(5));
        cover_stage_dly6: cover (defined && rst_n && stage_q[6].valid && stage_q[6].op == CT_MOV_REG && stage_q[6].stg == 4'd7 && wr_o.we && wr_o.stg == 4'd7 && wr_o.data == stage_data(6));
        cover_stage_rewrite: cover (defined && rst_n && stage_q[6].valid && stage_q[6].op == CT_MOV_REG &&
            cover_rewrite_pending_q && cover_rewrite_changed_q && wr_o.we &&
            wr_o.data == cover_rewrite_value_q);
    end
`endif
`ifdef CT_MOV_COVER_PAIR
    // MOV_PAIR: the pair destination is r16 or r30.
    always_ff @(posedge clk) begin
        cover_pair_r16: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_CNTR &&
            stage_q[0].dst.cls == CT_RC_R && stage_q[0].dst.idx == 5'd16 && wr_o.we && wrh_o.we);
        cover_pair_r30: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_CNTR &&
            stage_q[0].dst.cls == CT_RC_R && stage_q[0].dst.idx == 5'd30 && wr_o.we && wrh_o.we);
    end
`endif
`ifdef CT_MOV_COVER_CNTR
    // MOV_CNTR: E1 stalls for multiple cycles and the low half carries into the high half.
    always_ff @(posedge clk) begin
        cover_cntr_stall: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_CNTR && cover_stall_q >= 3'd2 && !pipe_i.step);
        cover_cntr_carry: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_CNTR && cover_cntr_prev_q[31:0] == '1 && cntr_i[31:0] == '0 && wr_o.we && wrh_o.we);
        cover_cntr_stall_carry: cover (defined && rst_n && stage_q[0].valid && stage_q[0].op == CT_MOV_CNTR &&
            cover_stall_q >= 3'd2 && cover_cntr_prev_q[31:0] == '1 && cntr_i[31:0] == '0 && !pipe_i.step);
    end
`endif
`ifdef CT_MOV_COVER_PORT
    // MOV_PORT: one point for each pair of pipeline levels, all levels, and VX outcomes.
    always_ff @(posedge clk) begin
        cover_port_pair_01: cover (defined && rst_n && pipe_i.step && stage_active(0) && stage_active(1) &&
            wr_o.we && wr_o.stg == 4'(1) && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
        cover_port_pair_02: cover (defined && rst_n && pipe_i.step && stage_active(0) && stage_active(2) &&
            wr_o.we && wr_o.stg == 4'(1) && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
        cover_port_pair_03: cover (defined && rst_n && pipe_i.step && stage_active(0) && stage_active(3) &&
            wr_o.we && wr_o.stg == 4'(1) && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
        cover_port_pair_04: cover (defined && rst_n && pipe_i.step && stage_active(0) && stage_active(4) &&
            wr_o.we && wr_o.stg == 4'(1) && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
        cover_port_pair_05: cover (defined && rst_n && pipe_i.step && stage_active(0) && stage_active(5) &&
            wr_o.we && wr_o.stg == 4'(1) && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
        cover_port_pair_06: cover (defined && rst_n && pipe_i.step && stage_active(0) && stage_active(6) &&
            wr_o.we && wr_o.stg == 4'(1) && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
        cover_port_pair_12: cover (defined && rst_n && pipe_i.step && stage_active(1) && stage_active(2) &&
            wr_o.we && wr_o.stg == 4'(2) && wr_o.dst == stage_q[1].dst && wr_o.data == stage_data(1));
        cover_port_pair_13: cover (defined && rst_n && pipe_i.step && stage_active(1) && stage_active(3) &&
            wr_o.we && wr_o.stg == 4'(2) && wr_o.dst == stage_q[1].dst && wr_o.data == stage_data(1));
        cover_port_pair_14: cover (defined && rst_n && pipe_i.step && stage_active(1) && stage_active(4) &&
            wr_o.we && wr_o.stg == 4'(2) && wr_o.dst == stage_q[1].dst && wr_o.data == stage_data(1));
        cover_port_pair_15: cover (defined && rst_n && pipe_i.step && stage_active(1) && stage_active(5) &&
            wr_o.we && wr_o.stg == 4'(2) && wr_o.dst == stage_q[1].dst && wr_o.data == stage_data(1));
        cover_port_pair_16: cover (defined && rst_n && pipe_i.step && stage_active(1) && stage_active(6) &&
            wr_o.we && wr_o.stg == 4'(2) && wr_o.dst == stage_q[1].dst && wr_o.data == stage_data(1));
        cover_port_pair_23: cover (defined && rst_n && pipe_i.step && stage_active(2) && stage_active(3) &&
            wr_o.we && wr_o.stg == 4'(3) && wr_o.dst == stage_q[2].dst && wr_o.data == stage_data(2));
        cover_port_pair_24: cover (defined && rst_n && pipe_i.step && stage_active(2) && stage_active(4) &&
            wr_o.we && wr_o.stg == 4'(3) && wr_o.dst == stage_q[2].dst && wr_o.data == stage_data(2));
        cover_port_pair_25: cover (defined && rst_n && pipe_i.step && stage_active(2) && stage_active(5) &&
            wr_o.we && wr_o.stg == 4'(3) && wr_o.dst == stage_q[2].dst && wr_o.data == stage_data(2));
        cover_port_pair_26: cover (defined && rst_n && pipe_i.step && stage_active(2) && stage_active(6) &&
            wr_o.we && wr_o.stg == 4'(3) && wr_o.dst == stage_q[2].dst && wr_o.data == stage_data(2));
        cover_port_pair_34: cover (defined && rst_n && pipe_i.step && stage_active(3) && stage_active(4) &&
            wr_o.we && wr_o.stg == 4'(4) && wr_o.dst == stage_q[3].dst && wr_o.data == stage_data(3));
        cover_port_pair_35: cover (defined && rst_n && pipe_i.step && stage_active(3) && stage_active(5) &&
            wr_o.we && wr_o.stg == 4'(4) && wr_o.dst == stage_q[3].dst && wr_o.data == stage_data(3));
        cover_port_pair_36: cover (defined && rst_n && pipe_i.step && stage_active(3) && stage_active(6) &&
            wr_o.we && wr_o.stg == 4'(4) && wr_o.dst == stage_q[3].dst && wr_o.data == stage_data(3));
        cover_port_pair_45: cover (defined && rst_n && pipe_i.step && stage_active(4) && stage_active(5) &&
            wr_o.we && wr_o.stg == 4'(5) && wr_o.dst == stage_q[4].dst && wr_o.data == stage_data(4));
        cover_port_pair_46: cover (defined && rst_n && pipe_i.step && stage_active(4) && stage_active(6) &&
            wr_o.we && wr_o.stg == 4'(5) && wr_o.dst == stage_q[4].dst && wr_o.data == stage_data(4));
        cover_port_pair_56: cover (defined && rst_n && pipe_i.step && stage_active(5) && stage_active(6) &&
            wr_o.we && wr_o.stg == 4'(6) && wr_o.dst == stage_q[5].dst && wr_o.data == stage_data(5));
        cover_port_all7: cover (defined && rst_n && pipe_i.step && stage_active(0) && stage_active(1) &&
            stage_active(2) && stage_active(3) && stage_active(4) && stage_active(5) && stage_active(6) &&
            wr_o.we && wr_o.stg == 4'd1 && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
        cover_port_vx_win_e3: cover (defined && rst_n && vx_i[0].we && !stage_active(0) && stage_active(2) &&
            wr_o == vx_i[0]);
        cover_port_vx_win_e4: cover (defined && rst_n && vx_i[0].we && !stage_active(0) && stage_active(3) &&
            wr_o == vx_i[0]);
        cover_port_vx_win_e5: cover (defined && rst_n && vx_i[0].we && !stage_active(0) && stage_active(4) &&
            wr_o == vx_i[0]);
        cover_port_vx_win_e6: cover (defined && rst_n && vx_i[0].we && !stage_active(0) && stage_active(5) &&
            wr_o == vx_i[0]);
        cover_port_vx_win_e7: cover (defined && rst_n && vx_i[0].we && !stage_active(0) && stage_active(6) &&
            wr_o == vx_i[0]);
        cover_port_vx_lose: cover (defined && rst_n && vx_i[0].we && stage_active(0) &&
            wr_o.we && wr_o.stg == 4'd1 && wr_o.dst == stage_q[0].dst && wr_o.data == stage_data(0));
    end
`endif
`ifdef CT_MOV_COVER_CONFLICT
    // MOV_CONFLICT: a conflict on a step and a step with no conflict.
    always_ff @(posedge clk) begin
        cover_conflict_step_yes: cover (defined && rst_n && pipe_i.step && write_count > 1 && conflict_o);
        cover_conflict_stall_no: cover (defined && rst_n && !pipe_i.step && write_count > 1 && !conflict_o);
        cover_conflict_step_no: cover (defined && rst_n && pipe_i.step && write_count <= 1 && !conflict_o);
    end
`endif
`ifdef CT_MOV_COVER_MOVA
    // MOV_MOVA: each destination class and simultaneous mv write.
    always_ff @(posedge clk) begin
        cover_mova_r: cover (defined && rst_n && mova_q.valid && mova_o.we && mova_o.dst.cls == CT_RC_R);
        cover_mova_p: cover (defined && rst_n && mova_q.valid && mova_o.we && mova_o.dst.cls == CT_RC_P);
        cover_mova_m: cover (defined && rst_n && mova_q.valid && mova_o.we && mova_o.dst.cls == CT_RC_M);
        cover_mova_dn: cover (defined && rst_n && mova_q.valid && mova_o.we && mova_o.dst.cls == CT_RC_DN);
        cover_mova_dj: cover (defined && rst_n && mova_q.valid && mova_o.we && mova_o.dst.cls == CT_RC_DJ);
        cover_mova_dc: cover (defined && rst_n && mova_q.valid && mova_o.we && mova_o.dst.cls == CT_RC_DC);
        cover_mova_s: cover (defined && rst_n && mova_q.valid && mova_o.we && mova_o.dst.cls == CT_RC_S);
        cover_mova_spc: cover (defined && rst_n && mova_q.valid && mova_o.we && mova_o.dst.cls == CT_RC_SPC);
        cover_mova_cr: cover (defined && rst_n && mova_q.valid && mova_o.we && mova_o.dst.cls == CT_RC_CR);
        cover_mova_sr: cover (defined && rst_n && mova_q.valid && mova_o.we && mova_o.dst.cls == CT_RC_SR);
        cover_mova_mv: cover (defined && rst_n && mova_q.valid && mova_o.we && wr_o.we);
    end
`endif
`ifdef CT_MOV_COVER_RST
    // MOV_RST: reset while mov.d6 occupies each pipeline level.
    always_ff @(posedge clk) begin
        cover_rst_stage0: cover (defined && rst_n && cover_rst_pending_q[0] && !wr_o.we && !wrh_o.we);
        cover_rst_stage1: cover (defined && rst_n && cover_rst_pending_q[1] && !wr_o.we && !wrh_o.we);
        cover_rst_stage2: cover (defined && rst_n && cover_rst_pending_q[2] && !wr_o.we && !wrh_o.we);
        cover_rst_stage3: cover (defined && rst_n && cover_rst_pending_q[3] && !wr_o.we && !wrh_o.we);
        cover_rst_stage4: cover (defined && rst_n && cover_rst_pending_q[4] && !wr_o.we && !wrh_o.we);
        cover_rst_stage5: cover (defined && rst_n && cover_rst_pending_q[5] && !wr_o.we && !wrh_o.we);
        cover_rst_stage6: cover (defined && rst_n && cover_rst_pending_q[6] && !wr_o.we && !wrh_o.we);
    end
`endif
`endif
endmodule
bind ct_mov ct_mov_checks contract (.*);
