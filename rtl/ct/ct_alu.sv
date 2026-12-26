// Scalar arithmetic unit of the alu slot. The behavior is specified in
// docs/spec/ct/ct_alu.md and docs/spec/ct/pipeline.md. Rule names from these documents
// mark the code that implements them.
//
// Every operation except the multiplication finishes in E1. One adder serves the
// additions, the subtractions, the comparisons, the absolute value and the division
// step. The product is also computed in E1, and a register holds it in E2, so mul_o
// comes straight from registers.
module ct_alu import ct_pkg::*; (
    input  logic        clk,
    input  logic        rst_n,
    input  ct_pipe_t    pipe_i,
    input  ct_alu_ctl_t ctl_i,
    input  logic [31:0] a_i,
    input  logic [31:0] b_i,
    input  logic [31:0] r27_i,
    input  logic [31:0] r31_i,
    input  logic        carry_i,
    output ct_swr_t     wr_o,
    output ct_swr_t     wr31_o,
    output ct_swr_t     mul_o,
    output ct_bitu_t    carry_o
);
    localparam ct_sreg_t R31 = '{cls: CT_RC_R, idx: 5'd31};

    // Control word in E1. An empty packet has the operation CT_ALU_NOP, and its other
    // fields are not used.
    ct_alu_op_e         op_q;
    ct_sreg_t           dst_q;
    logic               use_imm_q;
    logic signed [10:0] imm_q;

    // Multiplication in E2
    logic        mul_valid_q;
    ct_sreg_t    mul_dst_q;
    logic [31:0] mul_q;

    logic [31:0] a, b;

    // ---------------------------------------------------------------------------
    // E1 register
    // ---------------------------------------------------------------------------
    // PIPE_STEP, PIPE_RST, ALU_RST
    always_ff @(posedge clk) begin
        if (!rst_n)
            op_q <= CT_ALU_NOP;
        else if (pipe_i.step)
            op_q <= pipe_i.iss ? ctl_i.op : CT_ALU_NOP;
    end

    // PIPE_CTL: iss implies step (PIPE_ISS), and without it ctl_i may have any value.
    always_ff @(posedge clk) begin
        if (pipe_i.iss) begin
            dst_q     <= ctl_i.dst;
            use_imm_q <= ctl_i.use_imm;
            imm_q     <= ctl_i.imm;
        end
    end

    assign a = a_i;
    assign b = use_imm_q ? 32'(imm_q) : b_i;

    // ---------------------------------------------------------------------------
    // Adder
    // ---------------------------------------------------------------------------
    // Operation      x                     y      carry_in   carry_out
    // ADD, ADC       a                     b      0, carry   carry
    // JNZD, ABS      a                     -1     0          a != 0
    // SUB, SBC       a                     ~b     1, ~carry  a >= b + borrow, unsigned
    // comparisons    a                     ~b     1          a >= b, unsigned
    // DIVS           shifted remainder     ~b     1          x >= b, unsigned
    logic [31:0] shifted;
    logic [31:0] add_x, add_y, sum;
    logic        carry_in, carry_out;

    // The carry of the lower half selects one of two sums of the upper half. Without
    // the attribute, synthesis merges them again into a carry chain over 32 bits.
    logic [16:0]            sum_low;
    (* keep *) logic [16:0] sum_high, sum_high_inc;

    // ALU_DIVS: the bit shifted out of the partial remainder is dropped.
    assign shifted = {a[30:0], r31_i[31]};

    always_comb begin
        add_x = (op_q == CT_ALU_DIVS) ? shifted : a;
        case (op_q)
            CT_ALU_ADD, CT_ALU_ADC:  add_y = b;
            CT_ALU_JNZD, CT_ALU_ABS: add_y = '1;
            default:                 add_y = ~b;
        endcase
        case (op_q)
            CT_ALU_ADD, CT_ALU_JNZD, CT_ALU_ABS: carry_in = 1'b0;
            CT_ALU_ADC:                          carry_in = carry_i;
            CT_ALU_SBC:                          carry_in = !carry_i;
            default:                             carry_in = 1'b1;
        endcase
    end

    assign sum_low      = 17'(add_x[15:0]) + 17'(add_y[15:0]) + 17'(carry_in);
    assign sum_high     = 17'(add_x[31:16]) + 17'(add_y[31:16]);
    assign sum_high_inc = 17'(add_x[31:16]) + 17'(add_y[31:16]) + 17'd1;

    assign sum[15:0] = sum_low[15:0];
    assign {carry_out, sum[31:16]} = sum_low[16] ? sum_high_inc : sum_high;

    // ---------------------------------------------------------------------------
    // Comparisons
    // ---------------------------------------------------------------------------
    logic equal, less_u, less_s;

    assign equal  = a == b;
    assign less_u = !carry_out;
    // With different signs, the signed order is the opposite of the unsigned one.
    assign less_s = less_u ^ a[31] ^ b[31];

    // ---------------------------------------------------------------------------
    // Shifts
    // ---------------------------------------------------------------------------
    // A right shift by -b mod 32 moves every bit to the same place as a rotation to the
    // left by n = b mod 32. Both directions therefore share one rotation and differ in
    // the bits that they keep, which the mask marks: a left shift clears the n lowest
    // bits, a right shift fills all the others. If n is 0, both keep every bit.
    logic [4:0]  distance;
    logic        shift_right, fill;
    logic [31:0] rotated, mask, shift;

    assign distance    = b[4:0];
    assign shift_right = b[31] && distance != '0;
    assign fill        = shift_right && op_q == CT_ALU_ASHL && a[31];
    assign mask        = (32'hffff_ffff << distance) ^ {32{shift_right}};

    always_comb begin
        rotated = a;
        for (int unsigned i = 0; i < 5; i++) begin
            if (distance[i])
                rotated = (rotated << (1 << i)) | (rotated >> (32 - (1 << i)));
        end
    end

    assign shift = (rotated & mask) | ({32{fill}} & ~mask);

    // ---------------------------------------------------------------------------
    // Leading bits
    // ---------------------------------------------------------------------------
    // CLB counts the leading zeros after a negative operand has been inverted.
    logic [31:0] count_in;
    logic [5:0]  count;

    function automatic logic [5:0] leading_zeros(input logic [31:0] value);
        logic [31:0] rest;
        logic [4:0]  zeros;
        // Each step halves the part of the word that holds the first set bit.
        rest = value;
        for (int i = 4; i >= 0; i--) begin
            zeros[i] = (rest >> (32 - (1 << i))) == '0;
            if (zeros[i])
                rest = rest << (1 << i);
        end
        return (value == '0) ? 6'd32 : 6'(zeros);
    endfunction

    assign count_in = (op_q == CT_ALU_CLB && a[31]) ? ~a : a;
    assign count    = leading_zeros(count_in);

    // ---------------------------------------------------------------------------
    // Division step (ALU_DIVS)
    // ---------------------------------------------------------------------------
    logic [31:0] remainder, quotient, both;
    logic        dst_is_r31;

    assign remainder = carry_out ? sum : shifted;
    assign quotient  = {r31_i[30:0], carry_out};

    // ALU_DIVS31: both write ports carry the same value.
    assign dst_is_r31 = dst_q == R31;
    assign both       = remainder | quotient;

    // ---------------------------------------------------------------------------
    // Operations that pass one operand on
    // ---------------------------------------------------------------------------
    logic r27_zero, pass_b;

    assign r27_zero = r27_i == '0;

    always_comb begin
        case (op_q)
            CT_ALU_SELEQZ: pass_b = !r27_zero;
            CT_ALU_SELNEZ: pass_b = r27_zero;
            CT_ALU_MOVI:   pass_b = 1'b1;
            default:       pass_b = 1'b0; // CT_ALU_MOVA
        endcase
    end

    // ---------------------------------------------------------------------------
    // Results of E1
    // ---------------------------------------------------------------------------
    logic [31:0] result;

    // ALU_RESULT
    always_comb begin
        case (op_q)
            CT_ALU_ADD, CT_ALU_SUB, CT_ALU_ADC, CT_ALU_SBC, CT_ALU_JNZD:
                                          result = sum;
            CT_ALU_AND:                   result = a & b;
            CT_ALU_OR:                    result = a | b;
            CT_ALU_XOR:                   result = a ^ b;
            CT_ALU_EQ:                    result = 32'(equal);
            CT_ALU_NE:                    result = 32'(!equal);
            CT_ALU_GE:                    result = 32'(!less_s);
            CT_ALU_LT:                    result = 32'(less_s);
            CT_ALU_GEU:                   result = 32'(!less_u);
            CT_ALU_LTU:                   result = 32'(less_u);
            CT_ALU_LSHL, CT_ALU_ASHL:     result = shift;
            CT_ALU_CLB, CT_ALU_CLZ:       result = 32'(count);
            CT_ALU_EXTS8:                 result = {{24{a[7]}}, a[7:0]};
            CT_ALU_EXTS16:                result = {{16{a[15]}}, a[15:0]};
            CT_ALU_EXTU8:                 result = {24'b0, a[7:0]};
            CT_ALU_EXTU16:                result = {16'b0, a[15:0]};
            CT_ALU_EQZ:                   result = 32'(a == '0);
            CT_ALU_NEZ:                   result = 32'(a != '0);
            CT_ALU_ABS:                   result = a[31] ? ~sum : a; // -a is ~(a - 1)
            CT_ALU_DIVS:                  result = dst_is_r31 ? both : remainder;
            default:                      result = pass_b ? b : a;
        endcase
    end

    // ALU_IDLE, ALU_COMB: the write enables depend on the operation alone. They do not
    // depend on pipe_i.step, because the receivers write only in a cycle that advances
    // (PIPE_WB).
    assign wr_o.we   = op_q != CT_ALU_NOP && op_q != CT_ALU_MUL;
    assign wr_o.dst  = dst_q;
    assign wr_o.data = result;
    assign wr_o.stg  = 4'd1;

    assign wr31_o.we   = op_q == CT_ALU_DIVS;
    assign wr31_o.dst  = R31;
    assign wr31_o.data = dst_is_r31 ? both : quotient;
    assign wr31_o.stg  = 4'd1;

    // ALU_CARRY
    always_comb begin
        case (op_q)
            CT_ALU_ADD, CT_ALU_ADC, CT_ALU_JNZD: carry_o = '{we: 1'b1, val: carry_out};
            CT_ALU_SUB, CT_ALU_SBC:              carry_o = '{we: 1'b1, val: !carry_out};
            CT_ALU_ABS:                          carry_o = '{we: 1'b1, val: a[31]};
            default:                             carry_o = '{we: 1'b0, val: 1'b0};
        endcase
    end

    // ---------------------------------------------------------------------------
    // Multiplication (ALU_MUL)
    // ---------------------------------------------------------------------------
    // The low half of the product does not depend on the signs. The operands are 0 for
    // the other operations, so the multiplier does not switch and does not load b.
    logic        mul_e1;
    logic [31:0] mul_a, mul_b;

    assign mul_e1 = op_q == CT_ALU_MUL;
    assign mul_a  = mul_e1 ? a : '0;
    assign mul_b  = mul_e1 ? b : '0;

    // PIPE_STEP: E2 keeps its packet while the pipeline does not advance.
    always_ff @(posedge clk) begin
        if (!rst_n)
            mul_valid_q <= 1'b0;
        else if (pipe_i.step)
            mul_valid_q <= mul_e1;
    end

    always_ff @(posedge clk) begin
        if (pipe_i.step && mul_e1) begin
            mul_dst_q <= dst_q;
            mul_q     <= mul_a * mul_b;
        end
    end

    // Without a product, stg has its reset value.
    assign mul_o.we   = mul_valid_q;
    assign mul_o.dst  = mul_dst_q;
    assign mul_o.data = mul_q;
    assign mul_o.stg  = mul_valid_q ? 4'd2 : 4'd0;

    // The sequence number has no use here.
    logic unused_inputs;
    assign unused_inputs = ^pipe_i.seq;
endmodule
