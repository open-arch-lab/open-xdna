module ct_alu_checks import ct_pkg::*; (
    input logic clk, rst_n,
    input ct_pipe_t pipe_i,
    input ct_alu_ctl_t ctl_i,
    input logic [31:0] a_i, b_i, r27_i, r31_i,
    input logic carry_i,
    input ct_swr_t wr_o, wr31_o, mul_o,
    input ct_bitu_t carry_o
);
    logic defined;
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );
    logic env_live_q = 1'b0;
    logic reset_q = 1'b0;
    logic [3:0] seq_q;
    logic valid_q;
    ct_alu_ctl_t ctl_q;
    logic mul_valid_q;
    ct_sreg_t mul_dst_q;
    logic [31:0] mul_a_q, mul_b_q;
    logic [31:0] hold_a_q, hold_b_q, hold_r27_q, hold_r31_q;
    logic hold_carry_q, hold_valid_q;
    logic env_ok;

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

    function automatic logic is_r31(input ct_sreg_t dst);
        is_r31 = dst.cls == CT_RC_R && dst.idx == 5'd31;
    endfunction

    function automatic logic is_onehot32(input logic [31:0] x);
        is_onehot32 = (x != '0) && ((x & (x - 32'd1)) == '0);
    endfunction

    function automatic [31:0] onehot_product(input logic [31:0] one, input logic [31:0] other);
        integer i;
        begin
            onehot_product = '0;
            for (i = 0; i < 32; i = i + 1)
                if (one == (32'd1 << i)) onehot_product = other << i;
        end
    endfunction

    function automatic [31:0] imm32(input ct_alu_ctl_t c);
        imm32 = {{21{c.imm[10]}}, c.imm};
    endfunction

    function automatic [31:0] operand_b(input ct_alu_ctl_t c, input logic [31:0] b);
        operand_b = c.use_imm ? imm32(c) : b;
    endfunction

    function automatic [31:0] clz32(input logic [31:0] x);
        integer i;
        logic seen;
        begin
            clz32 = 0;
            seen = 0;
            for (i = 31; i >= 0; i = i - 1) begin
                if (!seen && x[i]) begin
                    clz32 = 31 - i;
                    seen = 1;
                end
            end
            if (!seen) clz32 = 32;
        end
    endfunction

    function automatic [31:0] clb32(input logic [31:0] x);
        integer i;
        logic sign, seen;
        begin
            clb32 = 0;
            sign = x[31];
            seen = 0;
            for (i = 31; i >= 0; i = i - 1) begin
                if (!seen && x[i] != sign) begin
                    clb32 = 31 - i;
                    seen = 1;
                end
            end
            if (!seen) clb32 = 32;
        end
    endfunction

    function automatic [31:0] alu_data(
        input ct_alu_ctl_t c,
        input logic [31:0] a, b, r27, r31,
        input logic carry
    );
        logic [31:0] bb, shifted, rem, new_r31, shamt;
        logic ge;
        logic [32:0] wide;
        begin
            bb = operand_b(c, b);
            shifted = {a[30:0], r31[31]};
            ge = shifted >= bb;
            rem = ge ? shifted - bb : shifted;
            new_r31 = {r31[30:0], ge};
            shamt = ((~bb) + 1'b1) & 32'h1f;
            wide = {1'b0, a} + {1'b0, bb} + carry;
            alu_data = 0;
            case (c.op)
                CT_ALU_ADD: alu_data = a + bb;
                CT_ALU_ADC: alu_data = wide[31:0];
                CT_ALU_SUB: alu_data = a - bb;
                CT_ALU_SBC: alu_data = a - bb - carry;
                CT_ALU_AND: alu_data = a & bb;
                CT_ALU_OR: alu_data = a | bb;
                CT_ALU_XOR: alu_data = a ^ bb;
                CT_ALU_EQ: alu_data = (a == bb) ? 32'd1 : 32'd0;
                CT_ALU_NE: alu_data = (a != bb) ? 32'd1 : 32'd0;
                CT_ALU_GE: alu_data = ($signed(a) >= $signed(bb)) ? 32'd1 : 32'd0;
                CT_ALU_LT: alu_data = ($signed(a) < $signed(bb)) ? 32'd1 : 32'd0;
                CT_ALU_GEU: alu_data = (a >= bb) ? 32'd1 : 32'd0;
                CT_ALU_LTU: alu_data = (a < bb) ? 32'd1 : 32'd0;
                CT_ALU_LSHL: alu_data = bb[31] ? (a >> shamt[4:0]) : (a << bb[4:0]);
                CT_ALU_ASHL: begin
                    if (bb[31]) alu_data = $signed(a) >>> shamt[4:0];
                    else alu_data = a << bb[4:0];
                end
                CT_ALU_CLB: alu_data = clb32(a);
                CT_ALU_CLZ: alu_data = clz32(a);
                CT_ALU_EXTS8: alu_data = {{24{a[7]}}, a[7:0]};
                CT_ALU_EXTS16: alu_data = {{16{a[15]}}, a[15:0]};
                CT_ALU_EXTU8: alu_data = {24'b0, a[7:0]};
                CT_ALU_EXTU16: alu_data = {16'b0, a[15:0]};
                CT_ALU_EQZ: alu_data = (a == '0) ? 32'd1 : 32'd0;
                CT_ALU_NEZ: alu_data = (a != '0) ? 32'd1 : 32'd0;
                CT_ALU_ABS: alu_data = a[31] ? (~a + 1'b1) : a;
                CT_ALU_DIVS: alu_data = is_r31(c.dst) ? (rem | new_r31) : rem;
                CT_ALU_SELEQZ: alu_data = (r27 == '0) ? a : bb;
                CT_ALU_SELNEZ: alu_data = (r27 != '0) ? a : bb;
                CT_ALU_JNZD: alu_data = a - 1'b1;
                CT_ALU_MOVI: alu_data = bb;
                CT_ALU_MOVA: alu_data = a;
                default: alu_data = '0;
            endcase
        end
    endfunction

    function automatic logic carry_value(
        input ct_alu_ctl_t c,
        input logic [31:0] a, b,
        input logic carry
    );
        logic [32:0] wide;
        logic [32:0] rhs;
        logic [32:0] add_wide;
        logic [31:0] bb;
        begin
            bb = operand_b(c, b);
            wide = {1'b0, a} + {1'b0, bb} + carry;
            add_wide = {1'b0, a} + {1'b0, bb};
            rhs = {1'b0, bb} + carry;
            case (c.op)
                CT_ALU_ADD: carry_value = add_wide[32];
                CT_ALU_ADC: carry_value = wide[32];
                CT_ALU_SUB: carry_value = a < bb;
                CT_ALU_SBC: carry_value = {1'b0, a} < rhs;
                CT_ALU_ABS: carry_value = a[31];
                CT_ALU_JNZD: carry_value = a != '0;
                default: carry_value = 1'b0;
            endcase
        end
    endfunction

    always_comb begin
        env_ok = 1'b1;
        if (pipe_i.iss && !pipe_i.step) env_ok = 1'b0;
        if (valid_q && hold_valid_q &&
            ({a_i, b_i, r27_i, r31_i, carry_i} !=
             {hold_a_q, hold_b_q, hold_r27_q, hold_r31_q, hold_carry_q}))
            env_ok = 1'b0;
        if (pipe_i.iss && !legal_ctl(ctl_i)) env_ok = 1'b0;
    end

    wire [31:0] b_q = operand_b(ctl_q, b_i);
    wire [31:0] result_q = alu_data(ctl_q, a_i, b_i, r27_i, r31_i, carry_i);
    wire [31:0] shifted_q = {a_i[30:0], r31_i[31]};
    wire div_ge_q = shifted_q >= b_q;
    wire [31:0] div_new_rem_q = div_ge_q ? shifted_q - b_q : shifted_q;
    wire [31:0] div_new_r31_q = {r31_i[30:0], div_ge_q};
    wire [31:0] div_wr31_q = is_r31(ctl_q.dst) ? (div_new_rem_q | div_new_r31_q) : div_new_r31_q;
    wire result_kind_q = valid_q && ctl_q.op != CT_ALU_NOP && ctl_q.op != CT_ALU_MUL;
    wire carry_kind_q = valid_q && (ctl_q.op == CT_ALU_ADD || ctl_q.op == CT_ALU_SUB ||
        ctl_q.op == CT_ALU_ADC || ctl_q.op == CT_ALU_SBC || ctl_q.op == CT_ALU_ABS ||
        ctl_q.op == CT_ALU_JNZD);

    always @(posedge clk) begin
        reset_q <= !rst_n;
        if (!rst_n) begin
            valid_q <= 1'b0;
            ctl_q <= '0;
            seq_q <= '0;
            mul_valid_q <= 1'b0;
            mul_dst_q <= '0;
            mul_a_q <= '0;
            mul_b_q <= '0;
            hold_a_q <= '0;
            hold_b_q <= '0;
            hold_r27_q <= '0;
            hold_r31_q <= '0;
            hold_carry_q <= 1'b0;
            hold_valid_q <= 1'b0;
        end else begin
            if (pipe_i.step) begin
                mul_valid_q <= valid_q && ctl_q.op == CT_ALU_MUL;
                mul_dst_q <= ctl_q.dst;
                mul_a_q <= a_i;
                mul_b_q <= b_q;
                valid_q <= pipe_i.iss;
                if (pipe_i.iss) ctl_q <= ctl_i;
            end
            if (pipe_i.iss) seq_q <= pipe_i.seq + 1'b1;
            if (valid_q && !pipe_i.step) begin
                hold_a_q <= a_i;
                hold_b_q <= b_i;
                hold_r27_q <= r27_i;
                hold_r31_q <= r31_i;
                hold_carry_q <= carry_i;
                hold_valid_q <= 1'b1;
            end else begin
                hold_valid_q <= 1'b0;
            end
        end
        if (!rst_n) env_live_q <= 1'b1;
        else if (env_live_q) env_live_q <= env_ok;

        // PIPE_ENV_STEP, PIPE_ENV_STEP_SEQ, PIPE_ENV_CTL and PIPE_ENV_OPND are
        // assumed here; PIPE_CTL and PIPE_EMPTY are enforced by capturing only
        // iss packets, while PIPE_RST is checked by ALU_RST_WE and the outputs.
        if (defined && env_live_q && rst_n) begin
            PIPE_ENV_STEP: assume (!pipe_i.iss || pipe_i.step);
            PIPE_ENV_STEP_SEQ: assume (!pipe_i.iss || pipe_i.seq == seq_q);
            PIPE_ENV_CTL: assume (!pipe_i.iss || legal_ctl(ctl_i));
            PIPE_ENV_OPND: assume (!valid_q || !hold_valid_q ||
                ({a_i, b_i, r27_i, r31_i, carry_i} ==
                 {hold_a_q, hold_b_q, hold_r27_q, hold_r31_q, hold_carry_q}));
        end

        if (defined && env_live_q) begin
            ALU_RESULT_WE: assert (wr_o.we == result_kind_q);
            ALU_RESULT_DST: assert (!wr_o.we || wr_o.dst == ctl_q.dst);
            ALU_RESULT_STG: assert (!wr_o.we || wr_o.stg == 4'd1);
            ALU_RESULT_DATA_ADD: assert (!(wr_o.we && (ctl_q.op inside {
                CT_ALU_ADD, CT_ALU_SUB, CT_ALU_ADC, CT_ALU_SBC, CT_ALU_JNZD, CT_ALU_ABS
            })) || wr_o.data == result_q);
            ALU_RESULT_DATA_CMP: assert (!(wr_o.we && (ctl_q.op inside {
                CT_ALU_EQ, CT_ALU_NE, CT_ALU_GE, CT_ALU_LT, CT_ALU_GEU, CT_ALU_LTU
            })) || wr_o.data == result_q);
            ALU_RESULT_DATA_SHIFT: assert (!(wr_o.we && (ctl_q.op == CT_ALU_LSHL || ctl_q.op == CT_ALU_ASHL)) ||
                wr_o.data == result_q);
            ALU_RESULT_DATA_LOGIC: assert (!(wr_o.we && (ctl_q.op inside {
                CT_ALU_AND, CT_ALU_OR, CT_ALU_XOR, CT_ALU_EXTS8, CT_ALU_EXTS16,
                CT_ALU_EXTU8, CT_ALU_EXTU16, CT_ALU_EQZ, CT_ALU_NEZ, CT_ALU_SELEQZ,
                CT_ALU_SELNEZ, CT_ALU_MOVI, CT_ALU_MOVA
            })) || wr_o.data == result_q);
            ALU_RESULT_DATA_CLB: assert (!(wr_o.we && (ctl_q.op == CT_ALU_CLB || ctl_q.op == CT_ALU_CLZ)) ||
                wr_o.data == result_q);
            ALU_RESULT_DATA_DIVS: assert (!(wr_o.we && ctl_q.op == CT_ALU_DIVS && !is_r31(ctl_q.dst)) ||
                wr_o.data == result_q);
            ALU_DIVS_WE: assert (wr31_o.we == (valid_q && ctl_q.op == CT_ALU_DIVS));
            ALU_DIVS_DST: assert (!wr31_o.we ||
                (wr31_o.dst.cls == CT_RC_R && wr31_o.dst.idx == 5'd31));
            ALU_DIVS_DATA: assert (!wr31_o.we || (wr31_o.data == div_wr31_q && wr31_o.stg == 4'd1));
            ALU_DIVS31: assert (!(wr_o.we && ctl_q.op == CT_ALU_DIVS && is_r31(ctl_q.dst)) ||
                wr_o.data == (div_new_rem_q | div_new_r31_q));
            ALU_CARRY_WE: assert (carry_o.we == carry_kind_q);
            ALU_CARRY_VAL: assert (!carry_o.we || carry_o.val == carry_value(ctl_q, a_i, b_i, carry_i));
            ALU_IDLE: assert (!(!valid_q || ctl_q.op == CT_ALU_NOP) ||
                (!wr_o.we && !wr31_o.we && !carry_o.we));
            ALU_RST_WE: assert (!reset_q || (!wr_o.we && !wr31_o.we && !mul_o.we && !carry_o.we));
            ALU_MUL_WE: assert (mul_o.we == mul_valid_q);
            ALU_MUL_DST: assert (!mul_o.we || mul_o.dst == mul_dst_q);
            ALU_MUL_STG: assert (!mul_o.we || mul_o.stg == 4'd2);
            ALU_MUL_DATA_A_ONEHOT: assert (!mul_o.we || !is_onehot32(mul_a_q) ||
                mul_o.data == onehot_product(mul_a_q, mul_b_q));
            ALU_MUL_DATA_B_ONEHOT: assert (!mul_o.we || !is_onehot32(mul_b_q) ||
                mul_o.data == onehot_product(mul_b_q, mul_a_q));
            ALU_MUL_DATA_LOW4: assert (!mul_o.we ||
                mul_o.data[3:0] == (mul_a_q[3:0] * mul_b_q[3:0]));
        end
    end
endmodule

bind ct_alu ct_alu_checks check (.*);
