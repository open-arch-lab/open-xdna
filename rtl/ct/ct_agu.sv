// Address generation unit of one memory slot: effective address, pointer update and
// the two dimension counters. The behavior is specified in docs/spec/ct/ct_agu.md and
// docs/spec/ct/pipeline.md. Rule names from these documents mark the code that
// implements them.
//
// The only state is the control word of the packet in E1. One adder serves both
// results: its sum is the new pointer in the modes that write one, and the effective
// address in the indexed modes. In the other modes with an address, the address is
// the pointer before the step.
module ct_agu import ct_pkg::*; (
    input  logic        clk,
    input  logic        rst_n,
    input  ct_pipe_t    pipe_i,
    input  ct_agu_ctl_t ctl_i,
    input  ct_agop_t    op_i,
    input  logic        skip_i,
    output logic [19:0] addr_o,
    output ct_agwr_t    wr_o
);
    // Control word in E1. An empty packet has the mode CT_AG_NONE, and its other
    // fields are not used.
    ct_agm_e     mode_q;
    logic [2:0]  p_idx_q, m_idx_q;
    logic [19:0] imm_q;

    logic        inner_run, outer_run;
    logic        step_2d, step_3d, base_sp, moves_p;
    logic [19:0] base, step, sum;

    // ---------------------------------------------------------------------------
    // E1 register
    // ---------------------------------------------------------------------------
    // PIPE_STEP, PIPE_RST, AGU_RST
    always_ff @(posedge clk) begin
        if (!rst_n)
            mode_q <= CT_AG_NONE;
        else if (pipe_i.step)
            mode_q <= pipe_i.iss ? ctl_i.mode : CT_AG_NONE;
    end

    // PIPE_CTL: iss implies step (PIPE_ISS), and without it ctl_i may have any value.
    always_ff @(posedge clk) begin
        if (pipe_i.iss) begin
            p_idx_q <= ctl_i.p;
            m_idx_q <= ctl_i.m;
            imm_q   <= ctl_i.imm;
        end
    end

    // ---------------------------------------------------------------------------
    // Step selection
    // ---------------------------------------------------------------------------
    assign step_2d = mode_q == CT_AG_2D;
    assign step_3d = mode_q == CT_AG_3D;
    assign base_sp = mode_q == CT_AG_SP_OFF || mode_q == CT_AG_SP_INC;
    assign moves_p = mode_q == CT_AG_POST_M || mode_q == CT_AG_POST_IMM || step_2d || step_3d;

    // AGU_STEP: a dimension runs until its counter reaches the limit. The comparisons
    // are unsigned, and a counter above its limit wraps like one that is equal to it.
    assign inner_run = op_i.dc < op_i.dn;
    assign outer_run = op_i.dch < op_i.dnh;

    always_comb begin
        case (mode_q)
            CT_AG_IDX_DJ: step = op_i.dj;
            CT_AG_POST_M: step = op_i.m;
            CT_AG_2D, CT_AG_3D: begin
                if (inner_run)
                    step = op_i.dj;
                else if (step_3d && outer_run)
                    step = op_i.djh;
                else
                    step = op_i.m;
            end
            default: step = imm_q;
        endcase
    end

    // All operands have 20 bits, so the sum wraps at 2^20 without any extension.
    assign base = base_sp ? op_i.sp : op_i.p;
    assign sum  = base + step;

    // ---------------------------------------------------------------------------
    // Outputs (AGU_MODE, AGU_COMB)
    // ---------------------------------------------------------------------------
    // The enables do not depend on pipe_i.step. The register file writes only in a
    // cycle that advances (PIPE_WB).
    // AGU_SKIP: skip_i masks the enables and nothing else.
    assign wr_o.p_we   = !skip_i && moves_p;
    assign wr_o.sp_we  = !skip_i && mode_q == CT_AG_SP_INC;
    assign wr_o.dc_we  = !skip_i && (step_2d || step_3d);
    assign wr_o.dch_we = !skip_i && step_3d && !inner_run;

    // AGU_WR_IDX
    assign wr_o.p_idx = p_idx_q;
    assign wr_o.m_idx = m_idx_q;

    assign wr_o.ptr = sum;
    assign wr_o.dc  = inner_run ? op_i.dc + 20'd1 : '0;
    assign wr_o.dch = outer_run ? op_i.dch + 20'd1 : '0;

    // The modes that write p use it before the step, also in a skipped packet. Only these
    // modes compare counters, so a timing path from a counter through the sum to addr_o
    // is never exercised.
    assign addr_o = moves_p ? op_i.p : sum;

    // The sequence number has no use here.
    logic unused_inputs;
    assign unused_inputs = ^pipe_i.seq;
endmodule
