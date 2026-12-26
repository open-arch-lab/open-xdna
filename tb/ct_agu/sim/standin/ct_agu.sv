module ct_agu import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_agu_ctl_t ctl_i,
    input ct_agop_t op_i,
    output logic [19:0] addr_o,
    output ct_agwr_t wr_o
);
`ifdef CT_AGU_FAULT
    localparam int FAULT = `CT_AGU_FAULT;
`elsif CT_AGU_FAULT_BANK
    integer FAULT;
    initial if (!$value$plusargs("fault=%d", FAULT)) FAULT = 0;
`else
    localparam int FAULT = 0;
`endif
    ct_agu_ctl_t e1_q;
    logic e1_valid_q;
    logic stall_q;
    logic [3:0] stall_count_q;
    logic [4:0] empty_run_q;
    logic last_p_we_q;
    logic last_sp_we_q;
    ct_agop_t stall_op_q;
    logic [3:0] seq_q;
    logic invalid_q;
    logic env_violation;
    logic [19:0] step_value;

    assign env_violation = rst_n &&
                           ((pipe_i.iss && !pipe_i.step) ||
                            (pipe_i.iss && pipe_i.seq != seq_q) ||
                            (pipe_i.iss && ctl_i.mode > CT_AG_SP_INC) ||
                            (pipe_i.iss && ctl_i.mode == CT_AG_3D && ctl_i.m > 3) ||
                            (e1_valid_q && stall_q && op_i != stall_op_q));

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            if ((FAULT == 7 && e1_valid_q && e1_q.mode == CT_AG_3D)
                    || (FAULT == 11 && stall_q)) begin
                e1_q <= e1_q;
                e1_valid_q <= e1_valid_q;
            end else begin
                e1_q <= '0;
                e1_valid_q <= 1'b0;
            end
            if (FAULT == 15 && pipe_i.iss && ctl_i.mode == CT_AG_3D) begin
                e1_q <= ctl_i;
                e1_valid_q <= 1'b1;
            end
            stall_q <= 1'b0;
            stall_op_q <= '0;
            stall_count_q <= '0;
            empty_run_q <= '0;
            last_p_we_q <= 1'b0;
            last_sp_we_q <= 1'b0;
            seq_q <= 4'b0;
            invalid_q <= 1'b0;
        end else if (!invalid_q) begin
            if (env_violation)
                invalid_q <= 1'b1;
            if (pipe_i.step) begin
                stall_q <= 1'b0;
                stall_count_q <= '0;
                if (pipe_i.iss) begin
                    e1_q <= ctl_i;
                    e1_valid_q <= 1'b1;
                    last_p_we_q <= ctl_i.mode == CT_AG_POST_M
                                   || ctl_i.mode == CT_AG_POST_IMM
                                   || ctl_i.mode == CT_AG_2D
                                   || ctl_i.mode == CT_AG_3D;
                    last_sp_we_q <= ctl_i.mode == CT_AG_SP_INC;
                    empty_run_q <= '0;
                    seq_q <= seq_q + 4'd1;
                end else begin
                    if (FAULT == 9 && ctl_i.mode == CT_AG_SP_INC) begin
                        e1_q <= ctl_i;
                        e1_valid_q <= 1'b1;
                    end else begin
                        e1_q <= '0;
                        e1_valid_q <= 1'b0;
                    end
                    if (empty_run_q != 5'h1f)
                        empty_run_q <= empty_run_q + 1'b1;
                end
            end else if (e1_valid_q) begin
                stall_q <= 1'b1;
                stall_op_q <= op_i;
                if (stall_count_q != 4'hf)
                    stall_count_q <= stall_count_q + 1'b1;
                if (FAULT == 8 && stall_count_q >= 4'd3)
                    e1_valid_q <= 1'b0;
                if (FAULT == 13 && e1_q.mode == CT_AG_POST_IMM)
                    e1_q.imm <= ctl_i.imm;
            end
        end
    end

    always_comb begin
        addr_o = 20'b0;
        wr_o = '0;
        wr_o.p_idx = ~op_i.p[2:0];
        wr_o.m_idx = ~op_i.m[2:0];
        wr_o.ptr = ~op_i.p;
        wr_o.dc = ~op_i.dc;
        wr_o.dch = ~op_i.dch;
        step_value = 20'b0;
        if (e1_valid_q) begin
            case (e1_q.mode)
                CT_AG_IDX_DJ: begin
                    addr_o = op_i.p + op_i.dj;
                    if (FAULT == 1 && op_i.dj == 0)
                        addr_o = addr_o + 20'd1;
                end
                CT_AG_IDX_IMM: begin
                    addr_o = op_i.p + e1_q.imm;
                end
                CT_AG_POST_M: begin
                    addr_o = op_i.p;
                    wr_o.p_we = 1'b1;
                    wr_o.p_idx = e1_q.p;
                    wr_o.ptr = op_i.p + op_i.m;
                    if (FAULT == 2 && op_i.m == 20'd19)
                        wr_o.ptr = wr_o.ptr + 20'd1;
                end
                CT_AG_POST_IMM: begin
                    addr_o = op_i.p;
                    wr_o.p_we = 1'b1;
                    wr_o.p_idx = e1_q.p;
                    wr_o.ptr = op_i.p + e1_q.imm;
                end
                CT_AG_2D: begin
                    addr_o = op_i.p;
                    wr_o.p_we = 1'b1;
                    wr_o.dc_we = 1'b1;
                    wr_o.p_idx = e1_q.p;
                    wr_o.m_idx = e1_q.m;
                    if (op_i.dc < op_i.dn) begin
                        step_value = op_i.dj;
                        wr_o.dc = op_i.dc + 20'd1;
                        if (FAULT == 3 && op_i.dc == 20'h000ff)
                            wr_o.dc = op_i.dc;
                    end else begin
                        step_value = op_i.m;
                        wr_o.dc = 20'b0;
                    end
                    wr_o.ptr = op_i.p + step_value;
                end
                CT_AG_3D: begin
                    addr_o = op_i.p;
                    wr_o.p_we = 1'b1;
                    wr_o.dc_we = 1'b1;
                    wr_o.dch_we = 1'b0;
                    wr_o.p_idx = e1_q.p;
                    wr_o.m_idx = e1_q.m;
                    if (op_i.dc < op_i.dn) begin
                        step_value = op_i.dj;
                        if (FAULT == 12 && op_i.dc == 0)
                            step_value = op_i.m;
                        wr_o.dc = op_i.dc + 20'd1;
                    end else if (op_i.dch < op_i.dnh) begin
                        step_value = op_i.djh;
                        wr_o.dch_we = 1'b1;
                        wr_o.dc = 20'b0;
                        wr_o.dch = op_i.dch + 20'd1;
                        if (FAULT == 4 && op_i.dch == 20'h000ff)
                            wr_o.dch = op_i.dch;
                    end else begin
                        step_value = op_i.m;
                        wr_o.dch_we = 1'b1;
                        wr_o.dc = 20'b0;
                        wr_o.dch = 20'b0;
                    end
                    wr_o.ptr = op_i.p + step_value;
                end
                CT_AG_SP_OFF: begin
                    addr_o = (FAULT == 16) ? op_i.p + e1_q.imm
                                           : op_i.sp + e1_q.imm;
                end
                CT_AG_SP_INC: begin
                    wr_o.sp_we = 1'b1;
                    wr_o.ptr = op_i.sp + e1_q.imm;
                end
                default: begin
                    addr_o = 20'b0;
                end
            endcase
            if (FAULT == 5 && e1_q.p == 3)
                wr_o.p_idx = ~wr_o.p_idx;
            if (FAULT == 6 && e1_q.mode == CT_AG_3D && e1_q.m == 2)
                wr_o.m_idx = ~wr_o.m_idx;
        end
        if (!e1_valid_q && pipe_i.step && !pipe_i.iss
                && ((FAULT == 10 && empty_run_q == 5'd10)
                    || (FAULT == 14 && empty_run_q >= 5'd11))) begin
            wr_o.p_we = last_p_we_q;
            wr_o.sp_we = last_sp_we_q;
        end
        if (FAULT == 8 && !pipe_i.step && stall_count_q >= 4'd2
                && e1_valid_q) begin
            wr_o.ptr = ~wr_o.ptr;
        end
        if (invalid_q) begin
            addr_o = ~addr_o;
            wr_o = ~wr_o;
        end
    end
endmodule
