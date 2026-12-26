// Port-only reference model for the E1 address generation contract.
/* verilator lint_off DECLFILENAME */
module ct_agu_checks import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_agu_ctl_t ctl_i,
    input ct_agop_t op_i,
    input logic [19:0] addr_o,
    input ct_agwr_t wr_o
);
    logic defined;
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    // AGU_MODE_WE implies PIPE_CTL, PIPE_EMPTY, and PIPE_RST for this unit.
    // AGU_RST_WE covers the reset successor, while the mode and step checks
    // cover the accepted E1 control word and the empty packet behavior.
    ct_agu_ctl_t ctl_q;
    logic valid_q;
    logic reset_prev_q;
    logic [3:0] seq_q;
    ct_agop_t op_hold_q;
    logic op_hold_valid_q;

    ct_agm_e mode_q;
    ct_agwr_t expected_wr;
    logic [19:0] expected_addr;

    always_comb begin
        mode_q = valid_q ? ctl_q.mode : CT_AG_NONE;
        expected_wr = '0;
        expected_addr = '0;
        if (valid_q) begin
            expected_wr.p_idx = ctl_q.p;
            expected_wr.m_idx = ctl_q.m;
            case (ctl_q.mode)
                CT_AG_IDX_DJ: begin
                    expected_addr = op_i.p + op_i.dj;
                end
                CT_AG_IDX_IMM: begin
                    expected_addr = op_i.p + ctl_q.imm;
                end
                CT_AG_POST_M: begin
                    expected_addr = op_i.p;
                    expected_wr.p_we = 1'b1;
                    expected_wr.ptr = op_i.p + op_i.m;
                end
                CT_AG_POST_IMM: begin
                    expected_addr = op_i.p;
                    expected_wr.p_we = 1'b1;
                    expected_wr.ptr = op_i.p + ctl_q.imm;
                end
                CT_AG_2D: begin
                    expected_addr = op_i.p;
                    expected_wr.p_we = 1'b1;
                    expected_wr.dc_we = 1'b1;
                    if (op_i.dc < op_i.dn) begin
                        expected_wr.ptr = op_i.p + op_i.dj;
                        expected_wr.dc = op_i.dc + 20'd1;
                    end else begin
                        expected_wr.ptr = op_i.p + op_i.m;
                        expected_wr.dc = '0;
                    end
                end
                CT_AG_3D: begin
                    expected_addr = op_i.p;
                    expected_wr.p_we = 1'b1;
                    expected_wr.dc_we = 1'b1;
                    if (op_i.dc < op_i.dn) begin
                        expected_wr.ptr = op_i.p + op_i.dj;
                        expected_wr.dc = op_i.dc + 20'd1;
                        expected_wr.dch_we = 1'b0;
                    end else if (op_i.dch < op_i.dnh) begin
                        expected_wr.ptr = op_i.p + op_i.djh;
                        expected_wr.dc = '0;
                        expected_wr.dch_we = 1'b1;
                        expected_wr.dch = op_i.dch + 20'd1;
                    end else begin
                        expected_wr.ptr = op_i.p + op_i.m;
                        expected_wr.dc = '0;
                        expected_wr.dch_we = 1'b1;
                        expected_wr.dch = '0;
                    end
                end
                CT_AG_SP_OFF: begin
                    expected_addr = op_i.sp + ctl_q.imm;
                end
                CT_AG_SP_INC: begin
                    expected_wr.sp_we = 1'b1;
                    expected_wr.ptr = op_i.sp + ctl_q.imm;
                end
                default: begin
                    expected_wr = '0;
                end
            endcase
        end
    end

    initial begin
        ctl_q = '0;
        valid_q = 1'b0;
        reset_prev_q = 1'b0;
        seq_q = '0;
        op_hold_q = '0;
        op_hold_valid_q = 1'b0;
    end

    always @(posedge clk) begin
        if (defined) begin
            AGU_MODE_WE: assert ({wr_o.p_we, wr_o.sp_we, wr_o.dc_we, wr_o.dch_we} ==
                {expected_wr.p_we, expected_wr.sp_we, expected_wr.dc_we, expected_wr.dch_we});
            if (valid_q && mode_q inside {CT_AG_IDX_DJ, CT_AG_IDX_IMM,
                    CT_AG_POST_M, CT_AG_POST_IMM, CT_AG_2D, CT_AG_3D, CT_AG_SP_OFF}) begin
                AGU_MODE_ADDR: assert (addr_o == expected_addr);
            end
            if (valid_q && mode_q inside {CT_AG_POST_M, CT_AG_POST_IMM, CT_AG_SP_INC}) begin
                AGU_MODE_PTR: assert (wr_o.ptr == expected_wr.ptr);
            end
            if (valid_q && mode_q inside {CT_AG_2D, CT_AG_3D}) begin
                AGU_STEP_PTR: assert (wr_o.ptr == expected_wr.ptr);
            end
            if (valid_q && mode_q inside {CT_AG_2D, CT_AG_3D}) begin
                AGU_STEP_DC: assert (!wr_o.dc_we || wr_o.dc == expected_wr.dc);
            end
            if (valid_q && mode_q == CT_AG_3D) begin
                AGU_STEP_DCH: assert (!wr_o.dch_we || wr_o.dch == expected_wr.dch);
            end
            if (valid_q && wr_o.p_we)
                AGU_WR_IDX_P: assert (wr_o.p_idx == ctl_q.p);
            if (valid_q && (wr_o.dc_we || wr_o.dch_we))
                AGU_WR_IDX_M: assert (wr_o.m_idx == ctl_q.m);
        end
        if (defined && reset_prev_q)
            AGU_RST_WE: assert ({wr_o.p_we, wr_o.sp_we, wr_o.dc_we, wr_o.dch_we} == '0);

        if (defined && rst_n) begin
            PIPE_ENV_STEP: assume (!pipe_i.iss ||
                (pipe_i.step && pipe_i.seq == seq_q));
            PIPE_ENV_CTL: assume (!pipe_i.iss ||
                (ctl_i.mode inside {CT_AG_NONE, CT_AG_IDX_DJ, CT_AG_IDX_IMM,
                    CT_AG_POST_M, CT_AG_POST_IMM, CT_AG_2D, CT_AG_3D,
                    CT_AG_SP_OFF, CT_AG_SP_INC}) &&
                (ctl_i.mode != CT_AG_3D || ctl_i.m <= 3));
            PIPE_ENV_OPND: assume (!op_hold_valid_q || op_i == op_hold_q);
        end

        if (!rst_n) begin
            ctl_q <= '0;
            valid_q <= 1'b0;
            seq_q <= '0;
            op_hold_q <= '0;
            op_hold_valid_q <= 1'b0;
        end else if (pipe_i.step) begin
            valid_q <= pipe_i.iss;
            if (pipe_i.iss)
                ctl_q <= ctl_i;
            else
                ctl_q <= '0;
            if (pipe_i.iss)
                seq_q <= seq_q + 4'd1;
            op_hold_valid_q <= 1'b0;
        end else begin
            if (valid_q) begin
                op_hold_q <= op_i;
                op_hold_valid_q <= 1'b1;
            end
        end
        reset_prev_q <= !rst_n;
    end
endmodule
/* verilator lint_on DECLFILENAME */

bind ct_agu ct_agu_checks contract (.*);
