// Synthesizable ct_agu stand-in with selectable single-rule faults.
module ct_agu import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_agu_ctl_t ctl_i,
    input ct_agop_t op_i,
    output logic [19:0] addr_o,
    output ct_agwr_t wr_o
);
    ct_agu_ctl_t ctl_q;
    logic valid_q;
    logic [3:0] seq_q;
    ct_agop_t op_hold_q;
    logic op_hold_valid_q;
    logic bad_env_q;
    logic live_q;
    logic [2:0] stall_count_q;

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            live_q <= 1'b1;
            bad_env_q <= 1'b0;
`ifdef BUG_RESET_STALLED
            if (!pipe_i.step) begin
                ctl_q <= ctl_q;
                valid_q <= valid_q;
                seq_q <= seq_q;
                op_hold_q <= op_hold_q;
                op_hold_valid_q <= op_hold_valid_q;
                stall_count_q <= stall_count_q;
            end else begin
                ctl_q <= '0;
                valid_q <= 1'b0;
                seq_q <= '0;
                op_hold_q <= '0;
                op_hold_valid_q <= 1'b0;
                stall_count_q <= '0;
            end
`else
            ctl_q <= '0;
            valid_q <= 1'b0;
            seq_q <= '0;
            op_hold_q <= '0;
            op_hold_valid_q <= 1'b0;
            stall_count_q <= '0;
`endif
        end else begin
            if (live_q && ((pipe_i.iss && !pipe_i.step) ||
                    (pipe_i.iss && ctl_i.mode > CT_AG_SP_INC) ||
                    (pipe_i.iss && ctl_i.mode == CT_AG_3D && ctl_i.m > 3) ||
                    (pipe_i.iss && pipe_i.seq != seq_q) ||
                    (op_hold_valid_q && op_i != op_hold_q)))
                bad_env_q <= 1'b1;

            if (pipe_i.step) begin
                op_hold_valid_q <= 1'b0;
                stall_count_q <= '0;
                if (pipe_i.iss) begin
                    ctl_q <= ctl_i;
                    valid_q <= 1'b1;
                    seq_q <= seq_q + 4'd1;
                end else begin
`ifdef BUG_ISS0_ACCEPT
                    if (ctl_i.mode == CT_AG_SP_INC) begin
                        ctl_q <= ctl_i;
                        valid_q <= 1'b1;
                    end else begin
                        ctl_q <= '0;
                        valid_q <= 1'b0;
                    end
`else
                    ctl_q <= '0;
                    valid_q <= 1'b0;
`endif
                end
            end else begin
                if (valid_q) begin
                    op_hold_q <= op_i;
                    op_hold_valid_q <= 1'b1;
                    if (ctl_q.mode == CT_AG_3D) begin
                        if (stall_count_q != 3'd7)
                            stall_count_q <= stall_count_q + 3'd1;
`ifdef BUG_STALL_3D_THIRD
                        if (stall_count_q >= 3'd2) begin
                            ctl_q <= '0;
                            valid_q <= 1'b0;
                        end
`endif
                    end
                end
            end
        end
    end

    always_comb begin
        addr_o = '1;
        wr_o = '0;
        wr_o.p_idx = '1;
        wr_o.m_idx = '1;
        wr_o.ptr = '1;
        wr_o.dc = '1;
        wr_o.dch = '1;
        if (valid_q) begin
            wr_o.p_idx = ctl_q.p;
            wr_o.m_idx = ctl_q.m;
            case (ctl_q.mode)
                CT_AG_IDX_DJ: begin
`ifdef BUG_MODE_ADDR_DJ
                    addr_o = op_i.p + op_i.dj + 20'd1;
`else
                    addr_o = op_i.p + op_i.dj;
`endif
                end
                CT_AG_IDX_IMM: begin
`ifdef BUG_MODE_ADDR_IMM
                    addr_o = op_i.p + op_i.dj;
`else
                    addr_o = op_i.p + ctl_q.imm;
`endif
                end
                CT_AG_POST_M: begin
`ifdef BUG_MODE_ADDR_POST
                    addr_o = op_i.p + op_i.m;
`else
                    addr_o = op_i.p;
`endif
                    wr_o.p_we = 1'b1;
`ifdef BUG_MODE_PTR_POST
                    wr_o.ptr = op_i.p;
`else
                    wr_o.ptr = op_i.p + op_i.m;
`endif
                end
                CT_AG_POST_IMM: begin
                    addr_o = op_i.p;
                    wr_o.p_we = 1'b1;
                    wr_o.ptr = op_i.p + ctl_q.imm;
                end
                CT_AG_2D: begin
                    addr_o = op_i.p;
                    wr_o.p_we = 1'b1;
`ifdef BUG_MODE_WE_2D
                    wr_o.dc_we = 1'b0;
`else
                    wr_o.dc_we = 1'b1;
`endif
                    if (op_i.dc < op_i.dn) begin
`ifdef BUG_STEP_PTR_DJ
                        wr_o.ptr = op_i.p + op_i.m;
`else
                        wr_o.ptr = op_i.p + op_i.dj;
`endif
`ifdef BUG_STEP_DC_INC
                        wr_o.dc = op_i.dc;
`else
                        wr_o.dc = op_i.dc + 20'd1;
`endif
                    end else begin
                        wr_o.ptr = op_i.p + op_i.m;
`ifdef BUG_STEP_DC_RESET
                        wr_o.dc = 20'd1;
`else
                        wr_o.dc = '0;
`endif
                    end
                end
                CT_AG_3D: begin
                    addr_o = op_i.p;
                    wr_o.p_we = 1'b1;
                    wr_o.dc_we = 1'b1;
                    wr_o.dch_we = 1'b1;
                    if (op_i.dc < op_i.dn) begin
`ifdef BUG_3D_SIGNED_CMP
                        if ($signed(op_i.dc) < $signed(op_i.dn)) begin
`endif
`ifdef BUG_STEP_PTR_DJ_3D
                        wr_o.ptr = op_i.p + op_i.m;
`else
                        wr_o.ptr = op_i.p + op_i.dj;
`endif
`ifdef BUG_STEP_DC_INC_3D
                        wr_o.dc = op_i.dc;
`else
                        wr_o.dc = op_i.dc + 20'd1;
`endif
                        wr_o.dch_we = 1'b0;
`ifdef BUG_3D_SIGNED_CMP
                        end else begin
                            wr_o.ptr = op_i.p + op_i.m;
                            wr_o.dc = '0;
                            wr_o.dch = '0;
                        end
`endif
                    end else if (op_i.dch < op_i.dnh) begin
`ifdef BUG_3D_DNH_CMP
                        if (op_i.dch < op_i.dn) begin
`endif
`ifdef BUG_STEP_PTR_DJH
                        wr_o.ptr = op_i.p + op_i.dj;
`else
                        wr_o.ptr = op_i.p + op_i.djh;
`endif
                        wr_o.dc = '0;
`ifdef BUG_STEP_DCH_INC
                        wr_o.dch = op_i.dch;
`else
                        wr_o.dch = op_i.dch + 20'd1;
`endif
`ifdef BUG_3D_DNH_CMP
                        end else begin
                            wr_o.ptr = op_i.p + op_i.m;
                            wr_o.dc = '0;
                            wr_o.dch = '0;
                        end
`endif
                    end else begin
                        wr_o.ptr = op_i.p + op_i.m;
                        wr_o.dc = '0;
`ifdef BUG_STEP_DCH_RESET
                        wr_o.dch = 20'd1;
`else
                        wr_o.dch = '0;
`endif
                    end
                end
                CT_AG_SP_OFF: begin
`ifdef BUG_MODE_ADDR_SP
                    addr_o = op_i.p + ctl_q.imm;
`else
                    addr_o = op_i.sp + ctl_q.imm;
`endif
                end
                CT_AG_SP_INC: begin
                    wr_o.sp_we = 1'b1;
`ifdef BUG_MODE_PTR_SP
                    wr_o.ptr = op_i.sp;
`else
                    wr_o.ptr = op_i.sp + ctl_q.imm;
`endif
                end
                CT_AG_NONE: begin
`ifdef BUG_EMPTY_WE
                    wr_o.p_we = 1'b1;
`endif
                end
                default: begin
                end
            endcase
`ifdef BUG_WR_IDX_P
            if (wr_o.p_we)
                wr_o.p_idx = ctl_q.m;
`endif
`ifdef BUG_WR_IDX_M
            if (wr_o.dc_we || wr_o.dch_we)
                wr_o.m_idx = ctl_q.p;
`endif
        end else begin
`ifdef BUG_EMPTY_WE
            wr_o.p_we = 1'b1;
`endif
        end
        if (bad_env_q) begin
            addr_o = ~addr_o;
            wr_o = ~wr_o;
        end
    end
endmodule
