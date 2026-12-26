import ct_pkg::ct_pipe_t, ct_pkg::ct_mov_ctl_t, ct_pkg::ct_mova_ctl_t, ct_pkg::ct_cr_t, ct_pkg::ct_sr_t, ct_pkg::ct_zol_t, ct_pkg::ct_swr_t, ct_pkg::ct_sreg_t, ct_pkg::ct_mov_op_e, ct_pkg::CT_RC_R, ct_pkg::CT_RC_SPC, ct_pkg::CT_RC_CR, ct_pkg::CT_RC_SR, ct_pkg::CT_MOV_NOP, ct_pkg::CT_MOV_REG, ct_pkg::CT_MOV_IMM, ct_pkg::CT_MOV_ADD, ct_pkg::CT_MOV_CNTR;

module ct_mov (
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
    output ct_swr_t mova_o,
    output ct_swr_t wr_o,
    output ct_swr_t wrh_o,
    output logic conflict_o
);
    /* Each packed pipeline entry carries the number of remaining stages. */
    logic [6:0] packet_q;
    logic [6:0] valid_q;
    logic [6:0][2:0] remain_q;
    ct_mov_op_e [6:0] op_q;
    ct_sreg_t [6:0] dst_q;
    ct_sreg_t [6:0] src_q;
    logic [6:0][31:0] imm_q;
    logic [6:0][31:0] data_q;
    ct_mova_ctl_t mova_q;
    logic vx_accept;
    integer writer_count;
    wire unused = &{1'b0, pipe_i.seq};

    function automatic logic [31:0] read_operand(input ct_sreg_t source);
        read_operand = src_i;
        case (source.cls)
            CT_RC_CR: case (source.idx)
                0: read_operand = {31'b0, cr_i.vadd_sign};
                1: read_operand = {27'b0, cr_i.f2f_mask};
                2: read_operand = {27'b0, cr_i.f2i_mask};
                3: read_operand = {27'b0, cr_i.fp_mask};
                4: read_operand = {31'b0, cr_i.mcd_en};
                5: read_operand = {31'b0, cr_i.pack_sign};
                6: read_operand = {28'b0, cr_i.rnd};
                7: read_operand = {31'b0, cr_i.scd_en};
                8: read_operand = {31'b0, cr_i.srs_sign};
                9: read_operand = {30'b0, cr_i.sat};
                10: read_operand = {31'b0, cr_i.ups_sign};
                11: read_operand = {31'b0, cr_i.unpack_sign};
                default: read_operand = src_i;
            endcase
            CT_RC_SR: case (source.idx)
                0: read_operand = {31'b0, sr_i.carry};
                1: read_operand = {31'b0, sr_i.compr_uf};
                2: read_operand = {27'b0, sr_i.f2f};
                3: read_operand = {27'b0, sr_i.f2i};
                4: read_operand = {27'b0, sr_i.fp};
                5: read_operand = {31'b0, sr_i.ms0};
                6: read_operand = {31'b0, sr_i.srs_of};
`ifdef BUG_SR_SS0_SWAP
                7: read_operand = {30'b0, sr_i.ss0_last, sr_i.ss0_ok};
`else
                7: read_operand = {30'b0, sr_i.ss0_ok, sr_i.ss0_last};
`endif
                8: read_operand = {31'b0, sr_i.sparse_of};
                9: read_operand = {31'b0, sr_i.ups_of};
                default: read_operand = src_i;
            endcase
            CT_RC_SPC: case (source.idx)
                0: read_operand = {12'b0, zol_i.ls};
                6: read_operand = core_id_i;
                8: read_operand = {12'b0, zol_i.le};
                10: read_operand = zol_i.lc;
`ifdef BUG_SPC_ZERO
                default: read_operand = 32'b0;
`else
                default: read_operand = src_i;
`endif
            endcase
            default: read_operand = src_i;
        endcase
    endfunction

    function automatic logic entry_writes(input integer level);
        entry_writes = valid_q[level] &&
            ((op_q[level] == CT_MOV_REG && remain_q[level] == 3'd0) ||
             (op_q[level] != CT_MOV_REG && level == 0));
    endfunction

    function automatic logic [31:0] entry_data(input integer level);
        if (level == 0 && (op_q[level] == CT_MOV_REG || op_q[level] == CT_MOV_ADD)) begin
`ifdef BUG_SRC_ISSUE
            entry_data = data_q[level] + ((op_q[level] == CT_MOV_ADD) ? imm_q[level] : 32'b0);
`else
            entry_data = read_operand(src_q[level]) + ((op_q[level] == CT_MOV_ADD) ? imm_q[level] : 32'b0);
`endif
        end else if (op_q[level] == CT_MOV_CNTR) begin
            entry_data = cntr_i[31:0];
        end else begin
            entry_data = data_q[level];
        end
    endfunction

    always_comb begin
        vx_accept = vx_i[0].we;
`ifdef BUG_VX_NOP_DROP
        if (packet_q[1] && !valid_q[1]) vx_accept = 1'b0;
`endif

        mova_o = '1;
        mova_o.we = mova_q.valid;
        mova_o.dst = mova_q.dst;
        mova_o.data = {{21{mova_q.imm[10]}}, mova_q.imm};
        mova_o.stg = 4'd1;
        wr_o = '1;
        wr_o.we = 1'b0;
        wrh_o = '1;
        wrh_o.we = 1'b0;
        writer_count = 0;
        for (int n = 0; n < 7; n++)
            if (entry_writes(n)) writer_count = writer_count + 1;
        if (vx_accept) writer_count = writer_count + 1;

        /* Higher pipeline levels are considered first, then tier2, then E1/E2. */
        for (int n = 6; n >= 2; n--) begin
            if (entry_writes(n)) begin
                wr_o.we = 1'b1;
                wr_o.dst = dst_q[n];
                wr_o.data = entry_data(n);
                wr_o.stg = 4'(n + 1);
            end
        end
        if (vx_accept) begin
            wr_o = vx_i[0];
            wrh_o = vx_i[1].we ? vx_i[1] : '1;
            if (!vx_i[1].we) wrh_o.we = 1'b0;
        end
        for (int n = 1; n >= 0; n--) begin
            if (entry_writes(n)) begin
                wr_o.we = 1'b1;
                wr_o.dst = dst_q[n];
                wr_o.data = entry_data(n);
                wr_o.stg = 4'(n + 1);
                if (n == 0 && op_q[0] == CT_MOV_CNTR) begin
                    wrh_o.we = 1'b1;
                    wrh_o.dst = dst_q[0];
                    wrh_o.dst.idx = dst_q[0].idx + 1'b1;
                    wrh_o.data = cntr_i[63:32];
                    wrh_o.stg = 4'd1;
                end else begin
                    wrh_o = '1;
                    wrh_o.we = 1'b0;
                end
            end
        end
`ifdef BUG_VX_E3
        if (vx_accept) begin
            for (int n = 6; n >= 2; n--) begin
                if (entry_writes(n)) begin
                    wr_o.we = 1'b1;
                    wr_o.dst = dst_q[n];
                    wr_o.data = entry_data(n);
                    wr_o.stg = 4'(n + 1);
                end
            end
        end
`endif
`ifdef BUG_VX_DST_CONFLICT
        if (vx_accept && entry_writes(2) && dst_q[2] == vx_i[0].dst &&
            !entry_writes(0) && !entry_writes(1)) begin
            wr_o.we = 1'b1;
            wr_o.dst = dst_q[2];
            wr_o.data = entry_data(2);
            wr_o.stg = 4'd3;
        end
`endif

`ifdef BUG_PORT_VX_PRIORITY
        if (vx_accept) begin
            wr_o = vx_i[0];
            wrh_o = vx_i[1].we ? vx_i[1] : '1;
            if (!vx_i[1].we) wrh_o.we = 1'b0;
        end
`elsif BUG_PORT_OLDEST
        wr_o = '1;
        wr_o.we = 1'b0;
        wrh_o = '1;
        wrh_o.we = 1'b0;
        for (int n = 0; n < 7; n++) begin
            if (entry_writes(n)) begin
                wr_o.we = 1'b1;
                wr_o.dst = dst_q[n];
                wr_o.data = entry_data(n);
                wr_o.stg = 4'(n + 1);
            end
        end
`endif

`ifdef BUG_VAL_IMM
        if (valid_q[0] && op_q[0] == CT_MOV_IMM && wr_o.we) wr_o.data = data_q[0] + 32'd1;
`elsif BUG_VAL_ADD
        if (valid_q[0] && op_q[0] == CT_MOV_ADD && wr_o.we) wr_o.data = entry_data(0) ^ 32'h1;
`endif
`ifdef BUG_SRC_CORE
        if (valid_q[0] && op_q[0] == CT_MOV_REG && src_q[0].cls == CT_RC_SPC &&
            src_q[0].idx == 5'd6 && wr_o.we) wr_o.data = core_id_i ^ 32'h1;
`elsif BUG_SRC_CR
        if (valid_q[0] && op_q[0] == CT_MOV_REG && src_q[0].cls == CT_RC_CR &&
            src_q[0].idx == 5'd1 && wr_o.we) wr_o.data = {27'b0, cr_i.f2f_mask} ^ 32'h1;
`endif
`ifdef BUG_CNTR_HIGH
        if (valid_q[0] && op_q[0] == CT_MOV_CNTR && wrh_o.we) wrh_o.data = cntr_i[31:0];
`elsif BUG_CNTR_LOW
        if (valid_q[0] && op_q[0] == CT_MOV_CNTR && wr_o.we) wr_o.data = cntr_i[63:32];
`endif
`ifdef BUG_PAIR_DST
        if (valid_q[0] && op_q[0] == CT_MOV_CNTR && wrh_o.we) wrh_o.dst.idx = wr_o.dst.idx;
`elsif BUG_PAIR_WE
        if (valid_q[0] && op_q[0] == CT_MOV_CNTR) wrh_o.we = 1'b0;
`endif
`ifdef BUG_STAGE_DLY
        if (valid_q[1] && op_q[1] == CT_MOV_REG && remain_q[1] == 3'd0) begin
            wr_o.we = 1'b1;
            wr_o.dst = dst_q[1];
            wr_o.data = data_q[1];
            wr_o.stg = 4'd1;
        end
`elsif BUG_STAGE_DATA
        if (valid_q[2] && op_q[2] == CT_MOV_REG && wr_o.we) wr_o.data = wr_o.data ^ 32'h100;
`endif
`ifdef BUG_VX_LOW
        if (vx_accept && !entry_writes(0) && !entry_writes(1)) wr_o.data = ~wr_o.data;
`elsif BUG_VX_STG
        if (vx_accept && !entry_writes(0) && !entry_writes(1)) wr_o.stg = 4'd1;
`endif
`ifdef BUG_MOVA_IMM
        if (mova_o.we) mova_o.data = {21'b0, mova_q.imm};
`elsif BUG_MOVA_WE
        if (mova_o.we && mova_q.dst.idx == 5'd1) mova_o.we = 1'b0;
`endif
`ifdef BUG_CONFLICT_STEP
        conflict_o = writer_count > 1;
`elsif BUG_CONFLICT_COUNT
        conflict_o = pipe_i.step && writer_count > 2;
`else
        conflict_o = pipe_i.step && writer_count > 1;
`endif
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
`ifdef BUG_RST_LATE
            mova_q <= '0;
`elsif BUG_RST_MOVA
            packet_q <= '0;
            valid_q <= '0;
            remain_q <= '0;
            op_q <= '0;
            dst_q <= '0;
            src_q <= '0;
            imm_q <= '0;
            data_q <= '0;
`else
            packet_q <= '0;
            valid_q <= '0;
            remain_q <= '0;
            op_q <= '0;
            dst_q <= '0;
            src_q <= '0;
            imm_q <= '0;
            data_q <= '0;
            mova_q <= '0;
`endif
        end else if (pipe_i.step) begin
            for (int n = 6; n > 0; n--) begin
                packet_q[n] <= packet_q[n-1];
                valid_q[n] <= valid_q[n-1] && (op_q[n-1] == CT_MOV_REG) && (remain_q[n-1] != 0);
                op_q[n] <= op_q[n-1];
                dst_q[n] <= dst_q[n-1];
                src_q[n] <= src_q[n-1];
                imm_q[n] <= imm_q[n-1];
                remain_q[n] <= remain_q[n-1] != 0 ? remain_q[n-1] - 1'b1 : 3'd0;
                if (n == 1 && op_q[0] == CT_MOV_REG) begin
`ifdef BUG_SRC_ISSUE
                    data_q[n] <= data_q[0];
`else
                    data_q[n] <= read_operand(src_q[0]);
`endif
                end else begin
                    data_q[n] <= data_q[n-1];
                end
            end
            packet_q[0] <= pipe_i.iss;
            valid_q[0] <= 1'b0;
            op_q[0] <= CT_MOV_NOP;
            dst_q[0] <= ctl_i.dst;
            src_q[0] <= ctl_i.src;
            imm_q[0] <= ctl_i.imm;
            remain_q[0] <= 3'd0;
            data_q[0] <= 32'b0;
            if (pipe_i.iss) begin
                mova_q <= mova_i;
                op_q[0] <= ctl_i.op;
                dst_q[0] <= ctl_i.dst;
                src_q[0] <= ctl_i.src;
                imm_q[0] <= ctl_i.imm;
                remain_q[0] <= ctl_i.op == CT_MOV_REG ? ctl_i.dly : 3'd0;
                data_q[0] <= ctl_i.op == CT_MOV_IMM ? ctl_i.imm : 32'b0;
`ifdef BUG_SRC_ISSUE
                if (ctl_i.op == CT_MOV_REG || ctl_i.op == CT_MOV_ADD)
                    data_q[0] <= read_operand(ctl_i.src);
`endif
`ifdef BUG_NOP_WRITE
                valid_q[0] <= 1'b1;
`else
                valid_q[0] <= ctl_i.op != CT_MOV_NOP;
`endif
            end else begin
                mova_q <= '0;
            end
        end
    end
endmodule
