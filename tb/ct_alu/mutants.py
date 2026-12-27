"""Faulty versions of ct_alu, see scripts/mutate.py for the format and the usage."""

from mutate import main

E1_RESET = "if (!rst_n)\n            op_q"
E1_ADVANCE = "else if (pipe_i.step)\n            op_q"
E1_CLEAR = "op_q <= CT_ALU_NOP;"
E1_LOAD = "op_q <= pipe_i.iss ? ctl_i.op : CT_ALU_NOP;"
FIELDS = "if (pipe_i.iss) begin"
DST_LOAD = "dst_q     <= ctl_i.dst;"
OPERANDS = "    logic [31:0] a, b;\n"
B = "assign b = use_imm_q ? 32'(imm_q) : b_i;"
ADC_IN = "carry_in = carry_i;"
SBC_IN = "carry_in = !carry_i;"
SELECT = "= sum_low[16] ? sum_high_inc : sum_high;"
EQUAL = "assign equal  = a == b;"
LESS_S = "assign less_s = less_u ^ a[31] ^ b[31];"
RIGHT = "assign shift_right = b[31] && distance != '0;"
FILL = "assign fill        = shift_right && op_q == CT_ALU_ASHL && a[31];"
ROTATE = "for (int unsigned i = 0; i < 5; i++)"
SHIFT = "assign shift = (rotated & mask) | ({32{fill}} & ~mask);"
COUNT_IN = "assign count_in = (op_q == CT_ALU_CLB && a[31]) ? ~a : a;"
COUNT = "return (value == '0) ? 6'd32 : 6'(zeros);"
REMAINDER = "assign remainder = carry_out ? sum : shifted;"
QUOTIENT = "assign quotient  = {r31_i[30:0], carry_out};"
BOTH = "assign both       = remainder | quotient;"
R27 = "assign r27_zero = r27_i == '0;"
SELNEZ = "CT_ALU_SELNEZ: pass_b = r27_zero;"
SUM_RESULT = "result = sum;"
MINUS_ONE = "add_y = '1;"
PASS_A = "pass_b = 1'b0; // CT_ALU_MOVA"
DIVS_RESULT = "result = dst_is_r31 ? both : remainder;"
ABS_RESULT = "result = a[31] ? ~sum : a;"
WE = "assign wr_o.we   = op_q != CT_ALU_NOP && op_q != CT_ALU_MUL;"
WR_DST = "assign wr_o.dst  = dst_q;"
WR_STG = "assign wr_o.stg  = 4'd1;"
WR31_DST = "assign wr31_o.dst  = R31;"
WR31_DATA = "assign wr31_o.data = dst_is_r31 ? both : quotient;"
WR31_STG = "assign wr31_o.stg  = 4'd1;"
CARRY_ADD = "CT_ALU_JNZD: carry_o = '{we: 1'b1, val: carry_out};"
CARRY_SUB = "carry_o = '{we: 1'b1, val: !carry_out};"
CARRY_ABS = "carry_o = '{we: 1'b1, val: a[31]};"
CARRY_NONE = "carry_o = '{we: 1'b0, val: 1'b0};"
E2_RESET = "if (!rst_n)\n            mul_valid_q"
E2_ADVANCE = "else if (pipe_i.step)\n            mul_valid_q"
E2_VALID = "mul_valid_q <= mul_e1;"
E2_LOAD = "if (pipe_i.step && mul_e1) begin"
MUL_DST = "mul_dst_q <= dst_q;"
PRODUCT = "mul_q     <= mul_a * mul_b;"
MUL_OPERANDS = "    logic [31:0] mul_a, mul_b;\n"
# The two cross products of the 16-bit halves, aligned with bit 16 of the product, and the
# upper half of the product of the low halves. With a single 1 in one operand no two of
# them have a 1 in the same place, so an addition without its carries is still right.
CROSS = (MUL_OPERANDS, MUL_OPERANDS + """    logic [15:0] cross_a, cross_b, low;
    logic [8:0]  cross_sum;
    logic [15:0] top_sum;
    assign cross_a   = 16'(mul_a[31:16] * mul_b[15:0]);
    assign cross_b   = 16'(mul_a[15:0] * mul_b[31:16]);
    assign low       = 16'((32'(mul_a[15:0]) * 32'(mul_b[15:0])) >> 16);
    assign cross_sum = {1'b0, cross_a[7:0]} + {1'b0, cross_b[7:0]};
    assign top_sum   = {1'b0, low[14:0]} + {1'b0, 15'(cross_a + cross_b)};
""")
MUL_STG = "assign mul_o.stg  = mul_valid_q ? 4'd2 : 4'd0;"
STALL = (OPERANDS, OPERANDS + "    logic [1:0] stall_q;\n    always_ff @(posedge clk)\n"
                              "        if (!rst_n || pipe_i.step) stall_q <= '0;\n"
                              "        else if (stall_q != 2'd3) stall_q <= stall_q + 2'd1;\n")


def result(old, new):
    return "ALU_RESULT", [(f"result = {old};", f"result = {new};")]


MUTANTS = {
    # Pipeline registers
    "e1_reset_only_when_advancing": ("ALU_RST", [(E1_RESET, "if (!rst_n && pipe_i.step)\n            op_q")]),
    "e2_reset_only_when_advancing": ("ALU_RST", [(E2_RESET, "if (!rst_n && pipe_i.step)\n            mul_valid_q")]),
    "e2_not_reset": ("ALU_RST", [(E2_RESET, "if (1'b0)\n            mul_valid_q")]),
    "issue_accepted_in_reset": ("PIPE_RST", [(E1_CLEAR, "op_q <= pipe_i.iss ? ctl_i.op : CT_ALU_NOP; // reset")]),
    "empty_packet_keeps_old_one": ("PIPE_EMPTY", [(E1_LOAD, "op_q <= pipe_i.iss ? ctl_i.op : op_q;")]),
    "e1_emptied_by_stall": ("PIPE_STEP", [(E1_ADVANCE, "else\n            op_q")]),
    "e1_emptied_by_long_stall": ("PIPE_STEP", [STALL, (E1_ADVANCE, "else if (pipe_i.step || stall_q == 2'd3)\n            op_q")]),
    "fields_not_loaded_back_to_back": ("PIPE_CTL", [(FIELDS, "if (pipe_i.iss && op_q == CT_ALU_NOP) begin")]),
    "dst_not_loaded_after_movi": ("PIPE_CTL", [(DST_LOAD, "if (op_q != CT_ALU_MOVI) dst_q <= ctl_i.dst;")]),
    "e2_advances_in_stall": ("PIPE_STEP", [(E2_ADVANCE, "else\n            mul_valid_q")]),
    "e2_advances_in_long_stall": ("PIPE_STEP", [STALL, (E2_ADVANCE, "else if (pipe_i.step || stall_q == 2'd3)\n            mul_valid_q")]),
    "stalled_product_overwritten": ("PIPE_STEP", [(E2_LOAD, "if (mul_e1) begin")]),
    # Operand b
    "immediate_not_sign_extended": ("ALU_RESULT", [(B, "assign b = use_imm_q ? {21'b0, imm_q} : b_i;")]),
    "lowest_immediate_positive_in_add": ("ALU_RESULT", [(B, "assign b = !use_imm_q ? b_i : (op_q == CT_ALU_ADD && imm_q == -11'sd1024) ? 32'd1024 : 32'(imm_q);")]),
    "add_ignores_immediate": ("ALU_RESULT", [(B, "assign b = (use_imm_q && op_q == CT_ALU_MOVI) ? 32'(imm_q) : b_i;")]),
    # Adder and comparisons
    "sbc_loses_middle_carry": ("ALU_RESULT", [(SELECT, "= (sum_low[16] && op_q != CT_ALU_SBC) ? sum_high_inc : sum_high;")]),
    "adc_drops_carry_at_all_ones": ("ALU_RESULT", [(ADC_IN, "carry_in = carry_i && b != '1;")]),
    "sbc_adds_borrow": ("ALU_RESULT", [(SBC_IN, "carry_in = carry_i;  // sbc")]),
    "jnzd_adds_unused_immediate": ("ALU_RESULT", [(MINUS_ONE, "add_y = use_imm_q ? b : '1;")]),
    "mova_passes_unused_immediate": ("ALU_RESULT", [(PASS_A, "pass_b = use_imm_q; // CT_ALU_MOVA")]),
    "jnzd_stops_at_0": ("ALU_RESULT", [(SUM_RESULT, "result = (op_q == CT_ALU_JNZD && a == '0) ? '0 : sum;")]),
    "equal_ignores_sign": ("ALU_RESULT", [(EQUAL, "assign equal  = a[30:0] == b[30:0];")]),
    "ne_misses_sign_difference": result("32'(!equal)", "32'(!equal && (a ^ b) != 32'h8000_0000)"),
    "signed_order_wrong_for_positive_a": ("ALU_RESULT", [(LESS_S, "assign less_s = less_u ^ (a[31] && !b[31]);")]),
    "ge_is_gt": result("32'(!less_s)", "32'(!less_s && !equal)"),
    "lt_wrong_for_lowest_number": result("32'(less_s)", "32'(less_s && a != 32'h8000_0000)"),
    "geu_wrong_for_0": result("32'(!less_u)", "32'(!less_u && b != '0)"),
    "ltu_wrong_for_large_b": result("32'(less_u)", "32'(less_u && b != '1)"),
    "eqz_ignores_sign": result("32'(a == '0)", "32'(a[30:0] == '0)"),
    "nez_ignores_bit_0": result("32'(a != '0)", "32'(a[31:1] != '0)"),
    # Shifts and logic
    "shift_by_minus_32_clears": ("ALU_RESULT", [(RIGHT, "assign shift_right = b[31];")]),
    "shift_by_lowest_number_clears": ("ALU_RESULT", [(RIGHT, "assign shift_right = b[31] && (distance != '0 || b == 32'h8000_0000);")]),
    "left_shift_from_32_clears": ("ALU_RESULT", [(SHIFT, SHIFT.replace("= ", "= (!b[31] && b[30:5] != '0) ? '0 : "))]),
    "right_shift_beyond_32_saturates": ("ALU_RESULT", [(SHIFT, SHIFT.replace("= ", "= (b[31] && b[30:5] != '1) ? {32{fill}} : "))]),
    "ashl_fills_left_shift": ("ALU_RESULT", [(FILL, "assign fill        = op_q == CT_ALU_ASHL && a[31];")]),
    "lshl_shifts_right_signed": ("ALU_RESULT", [(FILL, "assign fill        = shift_right && a[31];")]),
    "shift_loses_distance_16": ("ALU_RESULT", [(ROTATE, "for (int unsigned i = 0; i < 4; i++)")]),
    "xor_ignores_sign_of_b": result("a ^ b", "a ^ {1'b0, b[30:0]}"),
    # One operand
    "clb_of_minus_1_is_0": ("ALU_RESULT", [(COUNT_IN, "assign count_in = (op_q == CT_ALU_CLB && a[31] && a != '1) ? ~a : a;")]),
    "clz_counts_ones": ("ALU_RESULT", [(COUNT_IN, "assign count_in = a[31] ? ~a : a;")]),
    "clz_of_0_is_31": ("ALU_RESULT", [(COUNT, "return 6'(zeros);")]),
    "exts8_takes_sign_from_bit_15": result("{{24{a[7]}}, a[7:0]}", "{{24{a[15]}}, a[7:0]}"),
    "exts16_extends_to_24_bits": result("{{16{a[15]}}, a[15:0]}", "{8'b0, {8{a[15]}}, a[15:0]}"),
    "extu8_keeps_bit_8": result("{24'b0, a[7:0]}", "{23'b0, a[8:0]}"),
    "extu16_keeps_bit_16": result("{16'b0, a[15:0]}", "{15'b0, a[16:0]}"),
    "abs_saturates": ("ALU_RESULT", [(ABS_RESULT, "result = a == 32'h8000_0000 ? 32'h7fff_ffff : a[31] ? ~sum : a;")]),
    "select_ignores_sign_of_r27": ("ALU_RESULT", [(R27, "assign r27_zero = r27_i[30:0] == '0;")]),
    "selnez_uses_bit_0": ("ALU_RESULT", [(SELNEZ, "CT_ALU_SELNEZ: pass_b = !r27_i[0];")]),
    # Write ports of E1
    "write_enable_gated_by_step": ("ALU_RESULT", [(WE, WE.replace("= op_q", "= pipe_i.step && op_q", 1))]),
    "mul_writes_in_e1": ("ALU_RESULT", [(WE, "assign wr_o.we   = op_q != CT_ALU_NOP;")]),
    "idle_writes_r31": ("ALU_IDLE", [(WE, "assign wr_o.we   = (op_q != CT_ALU_NOP || dst_is_r31) && op_q != CT_ALU_MUL;")]),
    "destination_class_lost": ("ALU_RESULT", [(WR_DST, "assign wr_o.dst  = '{cls: CT_RC_R, idx: dst_q.idx};")]),
    "stage_of_divs_is_2": ("ALU_RESULT", [(WR_STG, "assign wr_o.stg  = op_q == CT_ALU_DIVS ? 4'd2 : 4'd1;")]),
    # Division step
    "divs_keeps_shifted_out_bit": ("ALU_RESULT", [(REMAINDER, "assign remainder = (carry_out || a[31]) ? sum : shifted;")]),
    "divs_by_0_gives_0": ("ALU_DIVS", [(QUOTIENT, "assign quotient  = {r31_i[30:0], carry_out && b != '0};")]),
    "divs_writes_quotient_to_dst": ("ALU_DIVS", [(WR31_DST, "assign wr31_o.dst  = '{cls: CT_RC_R, idx: dst_q.idx};")]),
    "stage_of_r31_is_2": ("ALU_DIVS", [(WR31_STG, "assign wr31_o.stg  = 4'd2;")]),
    "divs31_wr_has_remainder": ("ALU_DIVS31", [(DIVS_RESULT, "result = remainder;")]),
    "divs31_wr31_has_quotient": ("ALU_DIVS31", [(WR31_DATA, "assign wr31_o.data = quotient;")]),
    "divs31_combines_with_xor": ("ALU_DIVS31", [(BOTH, "assign both       = remainder ^ quotient;")]),
    # Carry
    "sbc_borrow_lost_at_all_ones": ("ALU_CARRY", [(CARRY_SUB, "carry_o = '{we: 1'b1, val: !carry_out && !(op_q == CT_ALU_SBC && b == '1 && carry_i)};")]),
    "jnzd_carry_is_borrow": ("ALU_CARRY", [(CARRY_ADD, "CT_ALU_JNZD: carry_o = '{we: 1'b1, val: carry_out ^ (op_q == CT_ALU_JNZD)};")]),
    "abs_carry_lost_for_lowest_number": ("ALU_CARRY", [(CARRY_ABS, "carry_o = '{we: 1'b1, val: a[31] && a != 32'h8000_0000};")]),
    "add_immediate_keeps_carry": ("ALU_CARRY", [(CARRY_ADD, "CT_ALU_JNZD: carry_o = '{we: !(op_q == CT_ALU_ADD && use_imm_q), val: carry_out};")]),
    "divs_writes_carry": ("ALU_CARRY", [(CARRY_NONE, "carry_o = '{we: op_q == CT_ALU_DIVS, val: carry_out};")]),
    "idle_writes_carry_after_immediate": ("ALU_IDLE", [(CARRY_NONE, "carry_o = '{we: op_q == CT_ALU_NOP && use_imm_q, val: 1'b0};")]),
    # Multiplication
    "mul_ignores_sign_of_b": ("ALU_MUL", [(PRODUCT, "mul_q     <= mul_a * {1'b0, mul_b[30:0]};")]),
    "mul_of_small_negatives_wrong": ("ALU_MUL", [(PRODUCT, "mul_q     <= mul_a * mul_b ^ {31'b0, mul_a[31:16] == '1 && mul_b[31:16] == '1};")]),
    "mul_loses_carry_of_cross_products": ("ALU_MUL", [CROSS, (PRODUCT, "mul_q     <= mul_a * mul_b - {7'b0, cross_sum[8], 24'b0};")]),
    "mul_loses_rare_carry_of_cross_products": ("ALU_MUL", [CROSS, (PRODUCT, "mul_q     <= mul_a * mul_b - {7'b0, cross_sum[8] && (&cross_sum[7:4]), 24'b0};")]),
    "mul_loses_carry_of_full_cross_products": ("ALU_MUL", [CROSS, (PRODUCT, "mul_q     <= mul_a * mul_b - {7'b0, cross_sum[8] && (&cross_sum[7:1]), 24'b0};")]),
    "mul_loses_carry_into_bit_31": ("ALU_MUL", [CROSS, (PRODUCT, "mul_q     <= mul_a * mul_b ^ {top_sum[15], 31'b0};")]),
    "mul_of_largest_by_largest_wrong": ("ALU_MUL", [(PRODUCT, "mul_q     <= mul_a * mul_b ^ {mul_a == 32'h7fffffff && mul_b == mul_a, 31'b0};")]),
    "second_mul_in_a_row_lost": ("ALU_MUL", [(E2_VALID, "mul_valid_q <= mul_e1 && !mul_valid_q;")]),
    "mul_destination_class_lost": ("ALU_MUL", [(MUL_DST, "mul_dst_q <= '{cls: CT_RC_R, idx: dst_q.idx};")]),
    "stage_of_mul_is_1": ("ALU_MUL", [(MUL_STG, "assign mul_o.stg  = mul_valid_q ? 4'd1 : 4'd0;")]),
}

# A 32 x 32 product is out of reach of the solvers. The formal environment proves it for
# operands with a single 1 and for the low bits, and these versions are right there.
PRODUCT_LIMIT = "wrong only in the high bits, with several ones in both operands"
SKIP = {"formal": dict.fromkeys((
    "mul_loses_carry_of_cross_products", "mul_loses_rare_carry_of_cross_products",
    "mul_loses_carry_of_full_cross_products",
    "mul_loses_carry_into_bit_31", "mul_of_largest_by_largest_wrong",
), PRODUCT_LIMIT)}

if __name__ == "__main__":
    main(MUTANTS, skip=SKIP)
