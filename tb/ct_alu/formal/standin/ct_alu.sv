module ct_alu import ct_pkg::*; (
    input logic clk, rst_n,
    input ct_pipe_t pipe_i,
    input ct_alu_ctl_t ctl_i,
    input logic [31:0] a_i, b_i, r27_i, r31_i,
    input logic carry_i,
    output ct_swr_t wr_o, wr31_o, mul_o,
    output ct_bitu_t carry_o
);
    ct_alu_ctl_t ctl_q;
    logic valid_q, bad_env_q;
    logic [3:0] seq_q;
    logic mul_valid_q;
    ct_sreg_t mul_dst_q;
    logic [31:0] mul_data_q;
    logic [31:0] hold_a_q, hold_b_q, hold_r27_q, hold_r31_q;
    logic hold_carry_q, hold_valid_q;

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
    /* verilator lint_off UNUSEDSIGNAL */
    function automatic [31:0] b_value(input ct_alu_ctl_t c, input logic [31:0] b);
        b_value = c.use_imm ? {{21{c.imm[10]}}, c.imm} : b;
    endfunction
    /* verilator lint_on UNUSEDSIGNAL */
    function automatic [31:0] count_zero(input logic [31:0] x);
        integer i;
        begin
            count_zero = 32;
            for (i = 31; i >= 0; i = i - 1)
                if (x[i] && count_zero == 32) count_zero = 31 - i;
        end
    endfunction
    function automatic [31:0] count_sign(input logic [31:0] x);
        integer i;
        begin
            count_sign = 32;
            for (i = 31; i >= 0; i = i - 1)
                if ((x[i] != x[31]) && count_sign == 32) count_sign = 31 - i;
        end
    endfunction
    function automatic logic add_carry32(input logic [31:0] a, input logic [31:0] b);
        add_carry32 = (a + b) < a;
    endfunction

    logic [31:0] bb, shifted, rem, next_r31, data;
    logic [4:0] shamt;
    logic ge;
    logic [32:0] sum, rhs;
    logic result_we, div_we, carry_we;
    logic carry_val;
    always_comb begin
        bb = b_value(ctl_q, b_i);
        shifted = {a_i[30:0], r31_i[31]};
        ge = shifted >= bb;
        rem = ge ? shifted - bb : shifted;
        next_r31 = {r31_i[30:0], ge};
        shamt = (~bb[4:0]) + 5'd1;
        sum = {1'b0, a_i} + {1'b0, bb} + carry_i;
        rhs = {1'b0, bb} + carry_i;
        data = '0;
        case (ctl_q.op)
            CT_ALU_ADD: data = a_i + bb;
            CT_ALU_ADC: data = sum[31:0];
            CT_ALU_SUB: data = a_i - bb;
            CT_ALU_SBC: data = a_i - bb - carry_i;
            CT_ALU_AND: data = a_i & bb;
            CT_ALU_OR: data = a_i | bb;
            CT_ALU_XOR: data = a_i ^ bb;
            CT_ALU_EQ: data = (a_i == bb) ? 32'd1 : 32'd0;
            CT_ALU_NE: data = (a_i != bb) ? 32'd1 : 32'd0;
            CT_ALU_GE: data = ($signed(a_i) >= $signed(bb)) ? 32'd1 : 32'd0;
            CT_ALU_LT: data = ($signed(a_i) < $signed(bb)) ? 32'd1 : 32'd0;
            CT_ALU_GEU: data = (a_i >= bb) ? 32'd1 : 32'd0;
            CT_ALU_LTU: data = (a_i < bb) ? 32'd1 : 32'd0;
            CT_ALU_LSHL: data = bb[31] ? (a_i >> shamt[4:0]) : (a_i << bb[4:0]);
            CT_ALU_ASHL: begin
                if (bb[31]) data = $signed(a_i) >>> shamt[4:0];
                else data = a_i << bb[4:0];
            end
            CT_ALU_CLB: data = count_sign(a_i);
            CT_ALU_CLZ: data = count_zero(a_i);
            CT_ALU_EXTS8: data = {{24{a_i[7]}}, a_i[7:0]};
            CT_ALU_EXTS16: data = {{16{a_i[15]}}, a_i[15:0]};
            CT_ALU_EXTU8: data = {24'b0, a_i[7:0]};
            CT_ALU_EXTU16: data = {16'b0, a_i[15:0]};
            CT_ALU_EQZ: data = (a_i == '0) ? 32'd1 : 32'd0;
            CT_ALU_NEZ: data = (a_i != '0) ? 32'd1 : 32'd0;
            CT_ALU_ABS: data = a_i[31] ? (~a_i + 1'b1) : a_i;
            CT_ALU_DIVS: data = is_r31(ctl_q.dst) ? (rem | next_r31) : rem;
            CT_ALU_SELEQZ: data = r27_i == '0 ? a_i : bb;
            CT_ALU_SELNEZ: data = r27_i != '0 ? a_i : bb;
            CT_ALU_JNZD: data = a_i - 1'b1;
            CT_ALU_MOVI: data = bb;
            CT_ALU_MOVA: data = a_i;
            default: data = '0;
        endcase
        result_we = valid_q && ctl_q.op != CT_ALU_NOP && ctl_q.op != CT_ALU_MUL;
        div_we = valid_q && ctl_q.op == CT_ALU_DIVS;
        carry_we = valid_q && (ctl_q.op == CT_ALU_ADD || ctl_q.op == CT_ALU_SUB ||
            ctl_q.op == CT_ALU_ADC || ctl_q.op == CT_ALU_SBC || ctl_q.op == CT_ALU_ABS ||
            ctl_q.op == CT_ALU_JNZD);
        carry_val = 1'b0;
        case (ctl_q.op)
            CT_ALU_ADD: carry_val = add_carry32(a_i, bb);
            CT_ALU_ADC: carry_val = sum[32];
            CT_ALU_SUB: carry_val = a_i < bb;
            CT_ALU_SBC: carry_val = {1'b0, a_i} < rhs;
            CT_ALU_ABS: carry_val = a_i[31];
            CT_ALU_JNZD: carry_val = a_i != '0;
            default: carry_val = 1'b0;
        endcase

        wr_o = '0;
        wr_o.we = result_we;
        wr_o.dst = ctl_q.dst;
        wr_o.data = data;
        wr_o.stg = 4'd1;
        wr31_o = '0;
        wr31_o.we = div_we;
        wr31_o.dst = '0;
        wr31_o.dst.cls = CT_RC_R;
        wr31_o.dst.idx = 5'd31;
        wr31_o.data = is_r31(ctl_q.dst) ? (rem | next_r31) : next_r31;
        wr31_o.stg = 4'd1;
        carry_o = '0;
        carry_o.we = carry_we;
        carry_o.val = carry_val;
        mul_o = '0;
        mul_o.we = mul_valid_q;
        mul_o.dst = mul_dst_q;
        mul_o.data = mul_data_q;
        mul_o.stg = 4'd2;
`ifdef BUG_RESULT_WE
        if (ctl_q.op == CT_ALU_SUB) wr_o.we = 1'b0;
`endif
`ifdef BUG_RESULT_DST
        if (ctl_q.op == CT_ALU_MOVA) wr_o.dst.idx = wr_o.dst.idx + 1'b1;
`endif
`ifdef BUG_RESULT_STG
        if (ctl_q.op == CT_ALU_AND) wr_o.stg = 4'd2;
`endif
`ifdef BUG_ADD_CARRY
        if (ctl_q.op == CT_ALU_ADD) wr_o.data = a_i + bb + 1'b1;
`endif
`ifdef BUG_SUB_BORROW
        if (ctl_q.op == CT_ALU_SUB) begin wr_o.data = a_i - bb; carry_o.val = 1'b0; end
`endif
`ifdef BUG_ADC_CARRY
        if (ctl_q.op == CT_ALU_ADC) wr_o.data = a_i + bb;
`endif
`ifdef BUG_SBC_BORROW
        if (ctl_q.op == CT_ALU_SBC) carry_o.val = a_i < bb;
`endif
`ifdef BUG_JNZD_RESULT
        if (ctl_q.op == CT_ALU_JNZD) wr_o.data = a_i;
`endif
`ifdef BUG_ABS_RESULT
        if (ctl_q.op == CT_ALU_ABS) wr_o.data = a_i[31] ? a_i : a_i;
`endif
`ifdef BUG_CMP_SIGNED
        if (ctl_q.op == CT_ALU_GE) wr_o.data = (a_i >= bb) ? 32'd1 : 32'd0;
`endif
`ifdef BUG_CMP_NE
        if (ctl_q.op == CT_ALU_NE) wr_o.data = (a_i == bb) ? 32'd1 : 32'd0;
`endif
`ifdef BUG_SHIFT_SIGN
        if (ctl_q.op == CT_ALU_LSHL) wr_o.data = a_i << bb[4:0];
`endif
`ifdef BUG_SHIFT_AMOUNT
        if (ctl_q.op == CT_ALU_ASHL && bb[31]) wr_o.data = $signed(a_i) >>> bb[4:0];
`endif
`ifdef BUG_ASHL_LOGICAL
        if (ctl_q.op == CT_ALU_ASHL && bb[31]) wr_o.data = a_i >> shamt[4:0];
`endif
`ifdef BUG_LOGIC_XOR
        if (ctl_q.op == CT_ALU_XOR) wr_o.data = a_i | bb;
`endif
`ifdef BUG_EXT_SIGN
        if (ctl_q.op == CT_ALU_EXTS8) wr_o.data = {24'b0, a_i[7:0]};
`endif
`ifdef BUG_SELECT_COND
        if (ctl_q.op == CT_ALU_SELEQZ) wr_o.data = r27_i != '0 ? a_i : bb;
`endif
`ifdef BUG_CLB_ZERO
        if (ctl_q.op == CT_ALU_CLB && a_i == '0) wr_o.data = 0;
`endif
`ifdef BUG_CLZ_SIGN
        if (ctl_q.op == CT_ALU_CLZ && a_i[31]) wr_o.data = count_sign(a_i);
`endif
`ifdef BUG_DIVS_SHIFT
        if (ctl_q.op == CT_ALU_DIVS) wr_o.data = rem ^ 32'h1;
`endif
`ifdef BUG_DIVS_R31
        if (ctl_q.op == CT_ALU_DIVS) wr31_o.data = r31_i;
`endif
`ifdef BUG_DIVS_DST_WE
        if (ctl_q.op == CT_ALU_DIVS) wr31_o.we = 1'b0;
`endif
`ifdef BUG_DIVS_DST
        if (ctl_q.op == CT_ALU_DIVS && !is_r31(ctl_q.dst)) wr31_o.dst.idx = 5'd30;
`endif
`ifdef BUG_DIVS31_OR
        if (ctl_q.op == CT_ALU_DIVS && is_r31(ctl_q.dst)) wr_o.data = rem;
`endif
`ifdef BUG_CARRY_WE
        if (ctl_q.op == CT_ALU_ABS) carry_o.we = 1'b0;
`endif
`ifdef BUG_CARRY_VAL
        if (ctl_q.op == CT_ALU_JNZD) carry_o.val = a_i == '0;
`endif
`ifdef BUG_IDLE
        if (ctl_q.op == CT_ALU_NOP) wr_o.we = 1'b1;
`endif
`ifdef BUG_RESET_WE
        if (!rst_n) begin wr_o.we = 1'b1; wr31_o.we = 1'b1; carry_o.we = 1'b1; end
`endif
`ifdef BUG_MUL_WE
        if (mul_valid_q) mul_o.we = 1'b0;
`endif
`ifdef BUG_MUL_DST
        if (mul_valid_q) mul_o.dst.idx = mul_o.dst.idx + 1'b1;
`endif
`ifdef BUG_MUL_STG
        if (mul_valid_q) mul_o.stg = 4'd1;
`endif
`ifdef BUG_MUL_DATA
        if (mul_valid_q) mul_o.data = mul_data_q + 1'b1;
`endif
`ifdef BUG_MUL_HIGH24
        if (mul_valid_q) mul_o.data[31:8] = ~mul_o.data[31:8];
`endif
`ifdef BUG_MUL_B_HIGH24
        if (mul_valid_q) mul_o.data[31:8] = ~mul_o.data[31:8];
`endif
`ifdef BUG_MUL_USE_D
        if (mul_valid_q) mul_o.data = $signed(a_i) * $signed(b_i);
`endif
`ifdef BUG_MUL_STALL_RECAP
        if (mul_valid_q && !pipe_i.step) mul_o.data = $signed(a_i) * $signed(b_i);
`endif
        if (bad_env_q) begin wr_o = ~wr_o; wr31_o = ~wr31_o; mul_o = ~mul_o; carry_o = ~carry_o; end
    end

    always @(posedge clk) begin
        if (!rst_n) begin
            valid_q <= 1'b0;
            ctl_q <= '0;
            seq_q <= '0;
            mul_valid_q <= 1'b0;
            mul_dst_q <= '0;
            mul_data_q <= '0;
            hold_a_q <= '0;
            hold_b_q <= '0;
            hold_r27_q <= '0;
            hold_r31_q <= '0;
            hold_carry_q <= 1'b0;
            hold_valid_q <= 1'b0;
            bad_env_q <= 1'b0;
`ifdef BUG_RESET_WE
            valid_q <= 1'b1;
            ctl_q.op <= CT_ALU_ADD;
`endif
        end else begin
            if (pipe_i.step) begin
                mul_valid_q <= valid_q && ctl_q.op == CT_ALU_MUL;
                mul_dst_q <= ctl_q.dst;
                mul_data_q <= $signed(a_i) * $signed(b_value(ctl_q, b_i));
                valid_q <= pipe_i.iss;
                if (pipe_i.iss) ctl_q <= ctl_i;
            end
            if (pipe_i.iss) seq_q <= pipe_i.seq + 1'b1;
            if (pipe_i.iss && !pipe_i.step) bad_env_q <= 1'b1;
            if (pipe_i.iss && !legal_ctl(ctl_i)) bad_env_q <= 1'b1;
            if (pipe_i.iss && pipe_i.seq != seq_q) bad_env_q <= 1'b1;
            if (valid_q && !pipe_i.step && hold_valid_q &&
                ({a_i, b_i, r27_i, r31_i, carry_i} !=
                 {hold_a_q, hold_b_q, hold_r27_q, hold_r31_q, hold_carry_q}))
                bad_env_q <= 1'b1;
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
    end
endmodule
