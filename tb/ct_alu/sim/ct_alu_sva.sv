/* verilator lint_off UNUSEDSIGNAL */
module ct_alu_sva import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_alu_ctl_t ctl_i,
    input logic [31:0] a_i,
    input logic [31:0] b_i,
    input logic [31:0] r27_i,
    input logic [31:0] r31_i,
    input logic carry_i,
    input ct_swr_t wr_o,
    input ct_swr_t wr31_o,
    input ct_swr_t mul_o,
    input ct_bitu_t carry_o
);
    // The decoder leaves the fields that an operation does not use undefined: use_imm of
    // an operation without a second operand, and all of them for CT_ALU_NOP.
    function automatic logic legal_ctl(input ct_alu_ctl_t c);
        logic use_ok, dst_ok;
        case (c.op)
            CT_ALU_MOVI: use_ok = c.use_imm;
            CT_ALU_ADD, CT_ALU_NOP, CT_ALU_CLB, CT_ALU_CLZ, CT_ALU_EXTS8, CT_ALU_EXTS16,
            CT_ALU_EXTU8, CT_ALU_EXTU16, CT_ALU_EQZ, CT_ALU_NEZ, CT_ALU_ABS, CT_ALU_JNZD,
            CT_ALU_MOVA: use_ok = 1'b1;
            default: use_ok = !c.use_imm;
        endcase
        case (c.op)
            CT_ALU_NOP:  dst_ok = 1'b1;
            CT_ALU_DIVS: dst_ok = c.dst.cls == CT_RC_R;
            default:     dst_ok = c.dst.cls <= CT_RC_SR;
        endcase
        legal_ctl = use_ok && dst_ok;
    endfunction

    logic [3:0][31:0] hits;
    logic [2:0][31:0] errors;
    logic defined_q;
    logic env_bad_q;
    logic e1_valid_q;
    ct_alu_ctl_t e1_ctl_q;
    logic [3:0] seq_q;
    logic stall_q;
    logic [31:0] stall_a_q;
    logic [31:0] stall_b_q;
    logic [31:0] stall_r27_q;
    logic [31:0] stall_r31_q;
    logic stall_carry_q;
    logic operands_changed;
    logic step_violation;
    logic ctl_violation;
    logic opnd_violation;
    logic fire_idle;
    logic fire_step;
    logic fire_ctl;
    logic fire_opnd;

    assign operands_changed = stall_q &&
        ((a_i != stall_a_q) || (b_i != stall_b_q) ||
         (r27_i != stall_r27_q) || (r31_i != stall_r31_q) ||
         (carry_i != stall_carry_q));
    assign step_violation = pipe_i.iss && !pipe_i.step ||
        pipe_i.iss && pipe_i.seq != seq_q;
    assign ctl_violation = pipe_i.iss && !legal_ctl(ctl_i);
    assign fire_idle = defined_q && !env_bad_q &&
        (!e1_valid_q || e1_ctl_q.op == CT_ALU_NOP);
    assign fire_step = defined_q && rst_n;
    assign fire_ctl = defined_q && rst_n && pipe_i.iss;
    assign opnd_violation = operands_changed;
    assign fire_opnd = defined_q && rst_n && e1_valid_q && stall_q;

    initial begin
        hits = '0;
        errors = '0;
        defined_q = 1'b0;
        env_bad_q = 1'b0;
        e1_valid_q = 1'b0;
        seq_q = '0;
        stall_q = 1'b0;
        stall_a_q = '0;
        stall_b_q = '0;
        stall_r27_q = '0;
        stall_r31_q = '0;
        stall_carry_q = 1'b0;
    end

    always_ff @(posedge clk) begin
        if (fire_idle)
            hits[0] <= hits[0] + 1'b1;
        if (fire_step)
            hits[1] <= hits[1] + 1'b1;
        if (fire_ctl)
            hits[2] <= hits[2] + 1'b1;
        if (fire_opnd)
            hits[3] <= hits[3] + 1'b1;
        if (fire_step && step_violation && !env_bad_q)
            errors[0] <= errors[0] + 1'b1;
        if (fire_ctl && ctl_violation && !env_bad_q)
            errors[1] <= errors[1] + 1'b1;
        if (fire_opnd && opnd_violation && !env_bad_q)
            errors[2] <= errors[2] + 1'b1;
        if (!rst_n) begin
            defined_q <= 1'b1;
            env_bad_q <= 1'b0;
            e1_valid_q <= 1'b0;
            seq_q <= '0;
            stall_q <= 1'b0;
        end
        else if (!defined_q) begin
            defined_q <= defined_q;
        end
        else begin
            if (step_violation || ctl_violation || opnd_violation)
                env_bad_q <= 1'b1;
            if (pipe_i.step) begin
                stall_q <= 1'b0;
                if (pipe_i.iss) begin
                    e1_valid_q <= 1'b1;
                    e1_ctl_q <= ctl_i;
                    seq_q <= seq_q + 1'b1;
                end
                else begin
                    e1_valid_q <= 1'b0;
                end
            end
            else if (e1_valid_q) begin
                if (!stall_q) begin
                    stall_a_q <= a_i;
                    stall_b_q <= b_i;
                    stall_r27_q <= r27_i;
                    stall_r31_q <= r31_i;
                    stall_carry_q <= carry_i;
                end
                stall_q <= 1'b1;
            end
        end
    end

    a_ALU_IDLE: assert property (@(posedge clk) fire_idle |->
        (!wr_o.we && !wr31_o.we && !carry_o.we))
        else $fatal(1, "SVA ALU_IDLE output write enable is set");

    a_PIPE_ENV_STEP: assert property (@(posedge clk) fire_step |-> !step_violation)
        else $display("SVA ERROR PIPE_ENV_STEP pipeline assumption violated");

    a_PIPE_ENV_CTL: assert property (@(posedge clk) fire_ctl |-> !ctl_violation)
        else $display("SVA ERROR PIPE_ENV_CTL control assumption violated");

    a_PIPE_ENV_OPND: assert property (@(posedge clk) fire_opnd |-> !opnd_violation)
        else $display("SVA ERROR PIPE_ENV_OPND operand assumption violated");
endmodule

bind ct_alu ct_alu_sva pin_checks (.*);
/* verilator lint_on UNUSEDSIGNAL */
