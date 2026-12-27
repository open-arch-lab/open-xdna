module ct_alu import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_alu_ctl_t ctl_i,
    input logic [31:0] a_i,
    input logic [31:0] b_i,
    input logic [31:0] r27_i,
    input logic [31:0] r31_i,
    input logic carry_i,
    output ct_swr_t wr_o,
    output ct_swr_t wr31_o,
    output ct_swr_t mul_o,
    output ct_bitu_t carry_o
);
`ifdef CT_ALU_FAULT
    localparam int FAULT = `CT_ALU_FAULT;
`elsif CT_ALU_FAULT_BANK
    integer FAULT;
    initial if (!$value$plusargs("fault=%d", FAULT)) FAULT = 0;
`else
    localparam int FAULT = 0;
`endif
    logic defined_q;
    logic bad_q;
    logic [3:0] seq_q;
    logic e1_valid_q;
    ct_alu_ctl_t e1_ctl_q;
    logic e2_valid_q;
    ct_sreg_t e2_dst_q;
    logic [31:0] e2_a_q;
    logic [31:0] e2_b_q;
    logic stall_q;
    logic [31:0] stall_a_q;
    logic [31:0] stall_b_q;
    logic [31:0] stall_r27_q;
    logic [31:0] stall_r31_q;
    logic stall_carry_q;
    logic [31:0] fault_a_q;
    logic [31:0] fault_b_q;
    logic [31:0] fault_r27_q;
    logic [31:0] fault_r31_q;
    logic fault_carry_q;
    logic [31:0] op_a;
    logic [31:0] op_b;
    logic [31:0] op_r27;
    logic [31:0] op_r31;
    logic op_carry;

    logic [31:0] rhs;
    logic [31:0] result;
    logic [32:0] add_ext;
    logic result_carry;
    logic result_carry_valid;
    logic [31:0] div_rem;
    logic [31:0] div_quo;
    logic div_enough;
    logic [32:0] shifted_div;
    logic [31:0] div_difference;
    logic signed [31:0] signed_rhs;
    logic [31:0] product;
    integer shift_amount;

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

    function automatic [5:0] leading_count(input logic [31:0] value,
                                             input logic target);
        integer index;
        logic finished;
        begin
            leading_count = 0;
            finished = 1'b0;
            for (index = 31; index >= 0; index = index - 1) begin
                if (!finished) begin
                    if (value[index] == target)
                        leading_count = leading_count + 1;
                    else
                        finished = 1'b1;
                end
            end
        end
    endfunction

    always_comb begin
        op_a = (FAULT == 1) ? fault_a_q : a_i;
        op_b = (FAULT == 1) ? fault_b_q : b_i;
        op_r27 = (FAULT == 1) ? fault_r27_q : r27_i;
        op_r31 = (FAULT == 1) ? fault_r31_q : r31_i;
        op_carry = (FAULT == 1) ? fault_carry_q : carry_i;
        rhs = e1_ctl_q.use_imm ? {{21{e1_ctl_q.imm[10]}}, e1_ctl_q.imm}
                               : op_b;
        if (FAULT == 32 && e1_ctl_q.op == CT_ALU_ADD)
            rhs = op_b;
        signed_rhs = $signed(rhs);
        result = 0;
        result_carry = 0;
        result_carry_valid = 0;
        add_ext = {1'b0, op_a} + {1'b0, rhs};
        div_rem = 0;
        div_quo = 0;
        div_enough = 0;
        div_difference = 0;
        product = 0;
        shifted_div = {1'b0, op_a[30:0], op_r31[31]};
        div_enough = shifted_div >= {1'b0, rhs};
        div_difference = shifted_div[31:0] - rhs;
        div_rem = div_enough ? div_difference : shifted_div[31:0];
        div_quo = {op_r31[30:0], div_enough};
        if (FAULT == 24 && div_enough)
            div_quo[0] = 1'b0;
        shift_amount = 0;
        if (signed_rhs >= 0)
            shift_amount = int'(rhs[4:0]);
        else
            shift_amount = (-signed_rhs) & 31;
        if (FAULT == 6 && signed_rhs < 0)
            shift_amount = int'(rhs[4:0]);
        if (FAULT == 2 && rhs == 32)
            shift_amount = 31;
        if (FAULT == 3 && signed_rhs == -32)
            shift_amount = 31;
        if (FAULT == 4 && (signed_rhs == 33 || signed_rhs == -33))
            shift_amount = 2;
        if (FAULT == 22)
            shifted_div = {op_a[31], op_a[30:0], op_r31[31]};
        div_enough = shifted_div >= {1'b0, rhs};
        div_difference = shifted_div[31:0] - rhs;
        div_rem = div_enough ? div_difference : shifted_div[31:0];
        div_quo = {op_r31[30:0], div_enough};
        if (FAULT == 24 && div_enough)
            div_quo[0] = 1'b0;
        case (e1_ctl_q.op)
            CT_ALU_ADD: begin
                result = add_ext[31:0];
                result_carry = add_ext[32];
                result_carry_valid = 1;
            end
            CT_ALU_SUB: begin
                result = op_a - rhs;
                result_carry = op_a < rhs;
                if (FAULT == 17)
                    result_carry = !result_carry;
                result_carry_valid = 1;
            end
            CT_ALU_ADC: begin
                add_ext = add_ext + op_carry;
                result = add_ext[31:0];
                result_carry = add_ext[32];
                if (FAULT == 18 && op_b == 32'hFFFF_FFFF && op_carry)
                    result_carry = !result_carry;
                result_carry_valid = 1;
            end
            CT_ALU_SBC: begin
                result = op_a - rhs - op_carry;
                result_carry = {1'b0, op_a} < {1'b0, rhs} + op_carry;
                if (FAULT == 19 && op_b == 32'hFFFF_FFFF && op_carry)
                    result_carry = !result_carry;
                result_carry_valid = 1;
            end
            CT_ALU_AND: result = op_a & rhs;
            CT_ALU_OR: result = op_a | rhs;
            CT_ALU_XOR: result = op_a ^ rhs;
            CT_ALU_EQ: result = (FAULT == 16 ? op_a[30:0] == rhs[30:0] :
                                op_a == rhs) ? 32'd1 : 32'd0;
            CT_ALU_NE: result = (op_a != rhs) ? 32'd1 : 32'd0;
            CT_ALU_GE: result = ((FAULT == 12) ? op_a >= rhs :
                                $signed(op_a) >= $signed(rhs)) ? 32'd1 : 32'd0;
            CT_ALU_LT: result = ((FAULT == 13) ? op_a < rhs :
                                $signed(op_a) < $signed(rhs)) ? 32'd1 : 32'd0;
            CT_ALU_GEU: result = ((FAULT == 14) ? $signed(op_a) >= $signed(rhs) :
                                 op_a >= rhs) ? 32'd1 : 32'd0;
            CT_ALU_LTU: result = ((FAULT == 15) ? $signed(op_a) < $signed(rhs) :
                                 op_a < rhs) ? 32'd1 : 32'd0;
            CT_ALU_LSHL: begin
                if (signed_rhs >= 0)
                    result = op_a << shift_amount;
                else
                    result = op_a >> shift_amount;
            end
            CT_ALU_ASHL: begin
                if (signed_rhs >= 0)
                    result = op_a << shift_amount;
                else if (FAULT == 5)
                    result = op_a >> shift_amount;
                else
                    result = $signed(op_a) >>> shift_amount;
            end
            CT_ALU_CLB: result = {26'b0, (FAULT == 7 && op_a == 32'hFFFF_FFFF) ?
                6'd31 : leading_count(op_a, op_a[31])};
            CT_ALU_CLZ: result = {26'b0, (FAULT == 8 && op_a == 0) ?
                6'd31 : leading_count(op_a, 1'b0)};
            CT_ALU_EXTS8: result = {{24{op_a[7]}}, op_a[7:0]};
            CT_ALU_EXTS16: result = FAULT == 10 ?
                {{16{op_a[14]}}, op_a[15:0]} : {{16{op_a[15]}}, op_a[15:0]};
            CT_ALU_EXTU8: result = FAULT == 11 ?
                {{24{op_a[7]}}, op_a[7:0]} : {24'b0, op_a[7:0]};
            CT_ALU_EXTU16: result = {16'b0, op_a[15:0]};
            CT_ALU_EQZ: result = (op_a == 0) ? 32'd1 : 32'd0;
            CT_ALU_NEZ: result = (op_a != 0) ? 32'd1 : 32'd0;
            CT_ALU_ABS: begin
                result = (FAULT == 9 && op_a == 32'h8000_0000) ?
                    32'h7FFF_FFFF : (op_a[31] ? -$signed(op_a) : op_a);
                result_carry = op_a[31];
                if (FAULT == 21)
                    result_carry = !result_carry;
                result_carry_valid = 1;
            end
            CT_ALU_DIVS: result = e1_ctl_q.dst.idx == 31 ?
                (FAULT == 23 ? div_rem ^ div_quo : div_rem | div_quo) : div_rem;
            CT_ALU_SELEQZ: result = op_r27 == 0 ? op_a : rhs;
            CT_ALU_SELNEZ: result = (FAULT == 31 ? op_r27[0] != 0 : op_r27 != 0) ?
                op_a : rhs;
            CT_ALU_JNZD: begin
                result = op_a - 1;
                result_carry = op_a != 0;
                result_carry_valid = FAULT != 20;
            end
            CT_ALU_MOVI: result = rhs;
            CT_ALU_MOVA: result = op_a;
            default: result = 0;
        endcase

        wr_o = '0;
        wr31_o = '0;
        mul_o = '0;
        carry_o = '0;
        if (!defined_q || bad_q) begin
            wr_o = {46{1'b1}};
            wr31_o = {46{1'b0}};
            mul_o = {46{1'b1}};
            carry_o = 2'b11;
        end
        else begin
            if (e1_valid_q && e1_ctl_q.op != CT_ALU_NOP &&
                e1_ctl_q.op != CT_ALU_MUL) begin
                wr_o.we = 1'b1;
                wr_o.dst = e1_ctl_q.dst;
                wr_o.data = result;
                wr_o.stg = 4'd1;
                if (e1_ctl_q.op == CT_ALU_DIVS) begin
                    wr31_o.we = 1'b1;
                    wr31_o.dst.cls = CT_RC_R;
                    wr31_o.dst.idx = 5'd31;
                    wr31_o.data = div_quo;
                    wr31_o.stg = 4'd1;
                    if (e1_ctl_q.dst.idx == 31) begin
                        wr31_o.data = FAULT == 23 ? div_rem ^ div_quo :
                            div_rem | div_quo;
                        wr_o.data = FAULT == 23 ? div_rem ^ div_quo :
                            div_rem | div_quo;
                    end
                end
                if (result_carry_valid) begin
                    carry_o.we = 1'b1;
                    carry_o.val = result_carry;
                end
            end
            if (e2_valid_q) begin
                if (FAULT == 25)
                    product = $signed(e2_a_q[15:0]) * $signed(e2_b_q[15:0]);
                else
                    product = $signed(e2_a_q) * $signed(e2_b_q);
                mul_o.we = 1'b1;
                mul_o.dst = (FAULT == 27 && pipe_i.step && pipe_i.iss) ?
                    ctl_i.dst : e2_dst_q;
                mul_o.data = product[31:0];
                mul_o.stg = 4'd2;
            end
            if (!wr_o.we) begin
                wr_o.dst = '1;
                wr_o.data = '1;
                wr_o.stg = '1;
            end
            if (!wr31_o.we) begin
                wr31_o.dst = '1;
                wr31_o.data = '1;
                wr31_o.stg = '1;
            end
            if (!mul_o.we) begin
                mul_o.dst = '1;
                mul_o.data = '1;
                mul_o.stg = '1;
            end
            if (!carry_o.we)
                carry_o.val = 1'b1;
            if (FAULT == 29 && e1_valid_q && e1_ctl_q.op == CT_ALU_NOP)
                wr_o.we = 1'b1;
        end
    end

    always_ff @(posedge clk) begin
        logic operand_changed;
        operand_changed = stall_q &&
                          ((a_i != stall_a_q) || (b_i != stall_b_q) ||
                           (r27_i != stall_r27_q) || (r31_i != stall_r31_q) ||
                           (carry_i != stall_carry_q));
        if (!rst_n) begin
            defined_q <= 1'b1;
            bad_q <= 1'b0;
            seq_q <= 0;
            e1_valid_q <= 1'b0;
            if (FAULT != 30)
                e2_valid_q <= 1'b0;
            stall_q <= 1'b0;
        end
        else if (!defined_q || bad_q) begin
            defined_q <= defined_q;
        end
        else if ((pipe_i.iss && !pipe_i.step) ||
                 (pipe_i.iss && pipe_i.seq != seq_q) ||
                 (pipe_i.iss && !legal_ctl(ctl_i)) || operand_changed) begin
            bad_q <= 1'b1;
        end
        else begin
            if (pipe_i.step) begin
                e2_valid_q <= e1_valid_q && e1_ctl_q.op == CT_ALU_MUL;
                e2_dst_q <= e1_ctl_q.dst;
                e2_a_q <= a_i;
                e2_b_q <= b_i;
                if (FAULT == 26 && stall_q) begin
                    e2_dst_q <= ctl_i.dst;
                    e2_a_q <= a_i ^ 32'h1;
                    e2_b_q <= b_i;
                end
                stall_q <= 1'b0;
                if (pipe_i.iss) begin
                    e1_valid_q <= 1'b1;
                    e1_ctl_q <= ctl_i;
                    seq_q <= seq_q + 1'b1;
                    if (FAULT == 1) begin
                        fault_a_q <= a_i;
                        fault_b_q <= b_i;
                        fault_r27_q <= r27_i;
                        fault_r31_q <= r31_i;
                        fault_carry_q <= carry_i;
                    end
                end
                else begin
                    e1_valid_q <= 1'b0;
                end
            end
            else if (e1_valid_q) begin
                if (FAULT == 28)
                    e1_ctl_q <= ctl_i;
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
endmodule
