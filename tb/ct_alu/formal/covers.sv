// Reachability conditions for ct_alu and the pipeline contract.
/* verilator lint_off DECLFILENAME */
module ct_alu_covers import ct_pkg::*; (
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
    logic defined;
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    logic valid_q;
    ct_alu_ctl_t ctl_q;
    logic [31:0] imm_value;
    logic [31:0] div_shifted;
    logic div_ge;
    logic [31:0] div_rem;
    logic [31:0] div_next_r31;

    logic div4_hit_q;
    logic [2:0] div4_count_q;
    logic [31:0] div4_a_q, div4_b_q, div4_r31_q;
    ct_sreg_t div4_dst_q;

    logic mul_back_valid_q;
    logic [31:0] mul_back_data_q;
    ct_sreg_t mul_back_dst_q;
    logic mul_back_hit_q;

    logic mul_stall_active_q;
    logic [1:0] mul_stall_count_q;
    ct_swr_t mul_stall_wr_q;
    logic mul_stall_hit_q;

    logic carry_chain_q;
    ct_alu_op_e carry_chain_op_q;
    logic carry_chain_hit_q;

    logic stall_active_q;
    logic [2:0] stall_count_q;
    ct_swr_t stall_wr_q;
    logic stall_hit_q;

    logic no_iss_q;
    logic empty_after_q;
    logic stalled_before_reset_q;
    logic reset_stalled_q;
    logic reset_iss_q;

    logic reset_e1_pending_q;
    logic [1:0] reset_e1_count_q;
    logic reset_e1_hit_q;
    logic reset_e2_pending_q;
    logic [1:0] reset_e2_count_q;
    logic reset_e2_hit_q;

    function automatic logic [31:0] imm32(input ct_alu_ctl_t c);
        imm32 = {{21{c.imm[10]}}, c.imm};
    endfunction

    function automatic logic is_r31(input ct_sreg_t dst);
        is_r31 = dst.cls == CT_RC_R && dst.idx == 5'd31;
    endfunction

    assign imm_value = imm32(ctl_q);
    assign div_shifted = {a_i[30:0], r31_i[31]};
    assign div_ge = div_shifted >= b_i;
    assign div_rem = div_ge ? div_shifted - b_i : div_shifted;
    assign div_next_r31 = {r31_i[30:0], div_ge};

    initial begin
        valid_q = 1'b0;
        ctl_q = '0;
        div4_hit_q = 1'b0;
        div4_count_q = '0;
        div4_a_q = '0;
        div4_b_q = '0;
        div4_r31_q = '0;
        div4_dst_q = '0;
        mul_back_valid_q = 1'b0;
        mul_back_data_q = '0;
        mul_back_dst_q = '0;
        mul_back_hit_q = 1'b0;
        mul_stall_active_q = 1'b0;
        mul_stall_count_q = '0;
        mul_stall_wr_q = '0;
        mul_stall_hit_q = 1'b0;
        carry_chain_q = 1'b0;
        carry_chain_op_q = CT_ALU_NOP;
        carry_chain_hit_q = 1'b0;
        stall_active_q = 1'b0;
        stall_count_q = '0;
        stall_wr_q = '0;
        stall_hit_q = 1'b0;
        no_iss_q = 1'b0;
        empty_after_q = 1'b0;
        stalled_before_reset_q = 1'b0;
        reset_stalled_q = 1'b0;
        reset_iss_q = 1'b0;
        reset_e1_pending_q = 1'b0;
        reset_e1_count_q = '0;
        reset_e1_hit_q = 1'b0;
        reset_e2_pending_q = 1'b0;
        reset_e2_count_q = '0;
        reset_e2_hit_q = 1'b0;
    end

    always @(posedge clk) begin
        if (defined) begin
            // ALU_RESULT covers use the control word saved for the E1 output.
            ALU_RESULT_ADD: cover (valid_q && ctl_q.op == CT_ALU_ADD && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_SUB: cover (valid_q && ctl_q.op == CT_ALU_SUB && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_ADC: cover (valid_q && ctl_q.op == CT_ALU_ADC && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_SBC: cover (valid_q && ctl_q.op == CT_ALU_SBC && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_AND: cover (valid_q && ctl_q.op == CT_ALU_AND && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_OR: cover (valid_q && ctl_q.op == CT_ALU_OR && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_XOR: cover (valid_q && ctl_q.op == CT_ALU_XOR && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_EQ_0: cover (valid_q && ctl_q.op == CT_ALU_EQ && wr_o.we && wr_o.data == 32'd0);
            ALU_RESULT_EQ_1: cover (valid_q && ctl_q.op == CT_ALU_EQ && wr_o.we && wr_o.data == 32'd1);
            ALU_RESULT_NE_0: cover (valid_q && ctl_q.op == CT_ALU_NE && wr_o.we && wr_o.data == 32'd0);
            ALU_RESULT_NE_1: cover (valid_q && ctl_q.op == CT_ALU_NE && wr_o.we && wr_o.data == 32'd1);
            ALU_RESULT_GE_0: cover (valid_q && ctl_q.op == CT_ALU_GE && wr_o.we && wr_o.data == 32'd0);
            ALU_RESULT_GE_1: cover (valid_q && ctl_q.op == CT_ALU_GE && wr_o.we && wr_o.data == 32'd1);
            ALU_RESULT_LT_0: cover (valid_q && ctl_q.op == CT_ALU_LT && wr_o.we && wr_o.data == 32'd0);
            ALU_RESULT_LT_1: cover (valid_q && ctl_q.op == CT_ALU_LT && wr_o.we && wr_o.data == 32'd1);
            ALU_RESULT_GEU_0: cover (valid_q && ctl_q.op == CT_ALU_GEU && wr_o.we && wr_o.data == 32'd0);
            ALU_RESULT_GEU_1: cover (valid_q && ctl_q.op == CT_ALU_GEU && wr_o.we && wr_o.data == 32'd1);
            ALU_RESULT_LTU_0: cover (valid_q && ctl_q.op == CT_ALU_LTU && wr_o.we && wr_o.data == 32'd0);
            ALU_RESULT_LTU_1: cover (valid_q && ctl_q.op == CT_ALU_LTU && wr_o.we && wr_o.data == 32'd1);
            ALU_RESULT_LSHL: cover (valid_q && ctl_q.op == CT_ALU_LSHL && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_ASHL: cover (valid_q && ctl_q.op == CT_ALU_ASHL && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_CLB: cover (valid_q && ctl_q.op == CT_ALU_CLB && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_CLZ: cover (valid_q && ctl_q.op == CT_ALU_CLZ && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_EXTS8: cover (valid_q && ctl_q.op == CT_ALU_EXTS8 && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_EXTS16: cover (valid_q && ctl_q.op == CT_ALU_EXTS16 && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_EXTU8: cover (valid_q && ctl_q.op == CT_ALU_EXTU8 && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_EXTU16: cover (valid_q && ctl_q.op == CT_ALU_EXTU16 && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_EQZ: cover (valid_q && ctl_q.op == CT_ALU_EQZ && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_NEZ: cover (valid_q && ctl_q.op == CT_ALU_NEZ && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_ABS: cover (valid_q && ctl_q.op == CT_ALU_ABS && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_SELEQZ_A: cover (valid_q && ctl_q.op == CT_ALU_SELEQZ && wr_o.we &&
                a_i != b_i && wr_o.data != 32'd0 && wr_o.data == a_i);
            ALU_RESULT_SELEQZ_B: cover (valid_q && ctl_q.op == CT_ALU_SELEQZ && wr_o.we &&
                a_i != b_i && wr_o.data != 32'd0 && wr_o.data == b_i);
            ALU_RESULT_SELNEZ_A: cover (valid_q && ctl_q.op == CT_ALU_SELNEZ && wr_o.we &&
                a_i != b_i && wr_o.data != 32'd0 && wr_o.data == a_i);
            ALU_RESULT_SELNEZ_B: cover (valid_q && ctl_q.op == CT_ALU_SELNEZ && wr_o.we &&
                a_i != b_i && wr_o.data != 32'd0 && wr_o.data == b_i);
            ALU_RESULT_JNZD: cover (valid_q && ctl_q.op == CT_ALU_JNZD && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_MOVI: cover (valid_q && ctl_q.op == CT_ALU_MOVI && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != a_i && wr_o.data != b_i);
            ALU_RESULT_MOVA: cover (valid_q && ctl_q.op == CT_ALU_MOVA && wr_o.we &&
                wr_o.data != 32'd0 && wr_o.data != b_i);

            ALU_RESULT_LSHL_P31: cover (valid_q && ctl_q.op == CT_ALU_LSHL && wr_o.we &&
                a_i[31] && a_i[30:0] != '0 && b_i == 32'd31);
            ALU_RESULT_LSHL_M31: cover (valid_q && ctl_q.op == CT_ALU_LSHL && wr_o.we &&
                a_i[31] && a_i[30:0] != '0 && $signed(b_i) == -32'sd31);
            ALU_RESULT_LSHL_P32: cover (valid_q && ctl_q.op == CT_ALU_LSHL && wr_o.we &&
                a_i[31] && a_i[30:0] != '0 && b_i == 32'd32);
            ALU_RESULT_LSHL_M32: cover (valid_q && ctl_q.op == CT_ALU_LSHL && wr_o.we &&
                a_i[31] && a_i[30:0] != '0 && $signed(b_i) == -32'sd32);
            ALU_RESULT_LSHL_P33: cover (valid_q && ctl_q.op == CT_ALU_LSHL && wr_o.we &&
                a_i[31] && a_i[30:0] != '0 && b_i == 32'd33);
            ALU_RESULT_LSHL_M33: cover (valid_q && ctl_q.op == CT_ALU_LSHL && wr_o.we &&
                a_i[31] && a_i[30:0] != '0 && $signed(b_i) == -32'sd33);
            ALU_RESULT_ASHL_P31: cover (valid_q && ctl_q.op == CT_ALU_ASHL && wr_o.we &&
                a_i[31] && a_i[30:0] != '0 && b_i == 32'd31);
            ALU_RESULT_ASHL_M31: cover (valid_q && ctl_q.op == CT_ALU_ASHL && wr_o.we &&
                a_i[31] && a_i[30:0] != '0 && $signed(b_i) == -32'sd31);
            ALU_RESULT_ASHL_P32: cover (valid_q && ctl_q.op == CT_ALU_ASHL && wr_o.we &&
                a_i[31] && a_i[30:0] != '0 && b_i == 32'd32);
            ALU_RESULT_ASHL_M32: cover (valid_q && ctl_q.op == CT_ALU_ASHL && wr_o.we &&
                a_i[31] && a_i[30:0] != '0 && $signed(b_i) == -32'sd32);
            ALU_RESULT_ASHL_P33: cover (valid_q && ctl_q.op == CT_ALU_ASHL && wr_o.we &&
                a_i[31] && a_i[30:0] != '0 && b_i == 32'd33);
            ALU_RESULT_ASHL_M33: cover (valid_q && ctl_q.op == CT_ALU_ASHL && wr_o.we &&
                a_i[31] && a_i[30:0] != '0 && $signed(b_i) == -32'sd33);

            ALU_RESULT_ADD_IMM: cover (valid_q && ctl_q.op == CT_ALU_ADD && ctl_q.use_imm &&
                ctl_q.imm[10] && wr_o.we && b_i != imm_value);
            ALU_RESULT_MOVI_IMM: cover (valid_q && ctl_q.op == CT_ALU_MOVI && ctl_q.use_imm &&
                ctl_q.imm[10] && wr_o.we && b_i != imm_value);
            ALU_RESULT_UNUSED_IMM: cover (valid_q && ctl_q.op == CT_ALU_JNZD && ctl_q.use_imm &&
                wr_o.we && imm_value != 32'd0 && imm_value != 32'hffff_ffff);
            ALU_RESULT_DST_R: cover (valid_q && wr_o.we && ctl_q.dst.cls == CT_RC_R);
            ALU_RESULT_DST_LC: cover (valid_q && wr_o.we && ctl_q.dst.cls == CT_RC_SPC &&
                ctl_q.dst.idx == 5'd10);
            ALU_RESULT_DST_CR: cover (valid_q && wr_o.we && ctl_q.dst.cls == CT_RC_CR);

            ALU_DIVS_GE: cover (valid_q && ctl_q.op == CT_ALU_DIVS && wr_o.we && div_ge);
            ALU_DIVS_LT: cover (valid_q && ctl_q.op == CT_ALU_DIVS && wr_o.we && !div_ge);
            ALU_DIVS_BIT_DROPPED: cover (valid_q && ctl_q.op == CT_ALU_DIVS && wr_o.we && a_i[31]);
            ALU_DIVS_FOUR: cover (div4_hit_q);
            ALU_DIVS31_GE: cover (valid_q && ctl_q.op == CT_ALU_DIVS && wr_o.we &&
                is_r31(ctl_q.dst) && div_ge && (div_rem & div_next_r31) != '0);
            ALU_DIVS31_LT: cover (valid_q && ctl_q.op == CT_ALU_DIVS && wr_o.we &&
                is_r31(ctl_q.dst) && !div_ge && (div_rem & div_next_r31) != '0);

            ALU_MUL_BACK_TO_BACK: cover (mul_back_hit_q);
            ALU_MUL_STALL_E2: cover (mul_stall_hit_q);

            ALU_CARRY_ADD_0: cover (valid_q && ctl_q.op == CT_ALU_ADD && carry_o.we && !carry_o.val);
            ALU_CARRY_ADD_1: cover (valid_q && ctl_q.op == CT_ALU_ADD && carry_o.we && carry_o.val);
            ALU_CARRY_SUB_0: cover (valid_q && ctl_q.op == CT_ALU_SUB && carry_o.we && !carry_o.val);
            ALU_CARRY_SUB_1: cover (valid_q && ctl_q.op == CT_ALU_SUB && carry_o.we && carry_o.val);
            ALU_CARRY_ADC_0: cover (valid_q && ctl_q.op == CT_ALU_ADC && carry_o.we && !carry_o.val);
            ALU_CARRY_ADC_1: cover (valid_q && ctl_q.op == CT_ALU_ADC && carry_o.we && carry_o.val);
            ALU_CARRY_SBC_0: cover (valid_q && ctl_q.op == CT_ALU_SBC && carry_o.we && !carry_o.val);
            ALU_CARRY_SBC_1: cover (valid_q && ctl_q.op == CT_ALU_SBC && carry_o.we && carry_o.val);
            ALU_CARRY_ABS_0: cover (valid_q && ctl_q.op == CT_ALU_ABS && carry_o.we && !carry_o.val);
            ALU_CARRY_ABS_1: cover (valid_q && ctl_q.op == CT_ALU_ABS && carry_o.we && carry_o.val);
            ALU_CARRY_JNZD_0: cover (valid_q && ctl_q.op == CT_ALU_JNZD && carry_o.we && !carry_o.val);
            ALU_CARRY_JNZD_1: cover (valid_q && ctl_q.op == CT_ALU_JNZD && carry_o.we && carry_o.val);
            ALU_CARRY_CHAIN_ADC: cover (carry_chain_hit_q && carry_chain_op_q == CT_ALU_ADC);
            ALU_CARRY_CHAIN_SBC: cover (carry_chain_hit_q && carry_chain_op_q == CT_ALU_SBC);

            ALU_IDLE_EMPTY: cover (!valid_q && a_i != '0 && b_i != '0 &&
                r27_i != '0 && r31_i != '0 && !wr_o.we && !wr31_o.we &&
                !mul_o.we && !carry_o.we);
            ALU_IDLE_EMPTY_AFTER: cover (empty_after_q && !valid_q && a_i != '0 &&
                b_i != '0 && r27_i != '0 && r31_i != '0 && !wr_o.we &&
                !wr31_o.we && !mul_o.we && !carry_o.we);
            ALU_IDLE_NOP: cover (valid_q && ctl_q.op == CT_ALU_NOP && a_i != '0 &&
                b_i != '0 && r27_i != '0 && r31_i != '0 && !wr_o.we &&
                !wr31_o.we && !mul_o.we && !carry_o.we);

            ALU_RST_E1: cover (reset_e1_hit_q);
            ALU_RST_E2: cover (reset_e2_hit_q);

            PIPE_STEP_STALL_3: cover (stall_hit_q);
            PIPE_CTL_STALL: cover (valid_q && !pipe_i.step && ctl_i.op != ctl_q.op &&
                ctl_i.dst != ctl_q.dst && ctl_i.imm != ctl_q.imm);
            PIPE_CTL_NO_ISS: cover (no_iss_q && !wr_o.we && !wr31_o.we &&
                !mul_o.we && !carry_o.we);
            PIPE_EMPTY_AFTER: cover (empty_after_q && !valid_q && !wr_o.we &&
                !wr31_o.we && !mul_o.we && !carry_o.we);
            PIPE_RST_STALLED: cover (reset_stalled_q && !wr_o.we && !wr31_o.we &&
                !mul_o.we && !carry_o.we);
            PIPE_RST_ISS: cover (reset_iss_q && !wr_o.we && !wr31_o.we &&
                !mul_o.we && !carry_o.we);
        end

        if (!defined) begin
            valid_q <= 1'b0;
            ctl_q <= '0;
            div4_hit_q <= 1'b0;
            div4_count_q <= '0;
            div4_a_q <= '0;
            div4_b_q <= '0;
            div4_r31_q <= '0;
            div4_dst_q <= '0;
            mul_back_valid_q <= 1'b0;
            mul_back_data_q <= '0;
            mul_back_dst_q <= '0;
            mul_back_hit_q <= 1'b0;
            mul_stall_active_q <= 1'b0;
            mul_stall_count_q <= '0;
            mul_stall_wr_q <= '0;
            mul_stall_hit_q <= 1'b0;
            carry_chain_q <= 1'b0;
            carry_chain_op_q <= CT_ALU_NOP;
            carry_chain_hit_q <= 1'b0;
            stall_active_q <= 1'b0;
            stall_count_q <= '0;
            stall_wr_q <= '0;
            stall_hit_q <= 1'b0;
            no_iss_q <= 1'b0;
            empty_after_q <= 1'b0;
            stalled_before_reset_q <= 1'b0;
            reset_stalled_q <= 1'b0;
            reset_iss_q <= 1'b0;
            reset_e1_pending_q <= 1'b0;
            reset_e1_count_q <= '0;
            reset_e1_hit_q <= 1'b0;
            reset_e2_pending_q <= 1'b0;
            reset_e2_count_q <= '0;
            reset_e2_hit_q <= 1'b0;
        end else if (!rst_n) begin
            if (valid_q && ctl_q.op == CT_ALU_MUL) begin
                reset_e1_pending_q <= 1'b1;
                reset_e1_count_q <= '0;
            end
            if (mul_o.we) begin
                reset_e2_pending_q <= 1'b1;
                reset_e2_count_q <= '0;
            end
            reset_stalled_q <= stalled_before_reset_q;
            reset_iss_q <= pipe_i.iss;
            stalled_before_reset_q <= 1'b0;
            valid_q <= 1'b0;
            ctl_q <= '0;
            div4_count_q <= '0;
            mul_back_valid_q <= 1'b0;
            mul_stall_active_q <= 1'b0;
            mul_stall_count_q <= '0;
            carry_chain_q <= 1'b0;
            stall_active_q <= 1'b0;
            stall_count_q <= '0;
            no_iss_q <= 1'b0;
            empty_after_q <= 1'b0;
        end else begin
            if (pipe_i.step) begin
                valid_q <= pipe_i.iss;
                if (pipe_i.iss)
                    ctl_q <= ctl_i;
            end

            if (valid_q && pipe_i.step && ctl_q.op == CT_ALU_DIVS && b_i > 32'd1) begin
                if (div4_count_q == 0 && !is_r31(ctl_q.dst)) begin
                    div4_count_q <= 3'd1;
                    div4_a_q <= div_rem;
                    div4_b_q <= b_i;
                    div4_r31_q <= div_next_r31;
                    div4_dst_q <= ctl_q.dst;
                end else if (!is_r31(ctl_q.dst) && ctl_q.dst == div4_dst_q &&
                    a_i == div4_a_q && b_i == div4_b_q && r31_i == div4_r31_q) begin
                    div4_a_q <= div_rem;
                    div4_b_q <= b_i;
                    div4_r31_q <= div_next_r31;
                    if (div4_count_q == 3 && div_next_r31[3:0] != 4'b0000 &&
                        div_next_r31[3:0] != 4'b1111) begin
                        div4_count_q <= 3'd4;
                        div4_hit_q <= 1'b1;
                    end else begin
                        div4_count_q <= div4_count_q + 1'b1;
                    end
                end else begin
                    div4_count_q <= '0;
                end
            end else if (pipe_i.step) begin
                div4_count_q <= '0;
            end

            if (mul_o.we) begin
                if (mul_back_valid_q &&
                    (mul_o.data != mul_back_data_q && mul_o.dst != mul_back_dst_q))
                    mul_back_hit_q <= 1'b1;
                mul_back_valid_q <= 1'b1;
                mul_back_data_q <= mul_o.data;
                mul_back_dst_q <= mul_o.dst;
            end else begin
                mul_back_valid_q <= 1'b0;
            end

            if (valid_q && ctl_q.op == CT_ALU_MUL && !pipe_i.step && mul_o.we &&
                ctl_q.dst != mul_o.dst) begin
                if (!mul_stall_active_q) begin
                    mul_stall_active_q <= 1'b1;
                    mul_stall_count_q <= 2'd1;
                    mul_stall_wr_q <= mul_o;
                end else if (mul_o == mul_stall_wr_q && mul_stall_count_q < 2'd2) begin
                    mul_stall_count_q <= mul_stall_count_q + 1'b1;
                end else if (mul_o != mul_stall_wr_q) begin
                    mul_stall_active_q <= 1'b0;
                    mul_stall_count_q <= '0;
                end
                if (mul_stall_active_q && mul_stall_count_q >= 2'd2)
                    mul_stall_hit_q <= 1'b1;
            end else if (pipe_i.step || !mul_o.we) begin
                mul_stall_active_q <= 1'b0;
                mul_stall_count_q <= '0;
            end

            if (valid_q && pipe_i.step && carry_o.we && carry_o.val &&
                (ctl_q.op == CT_ALU_ADC || ctl_q.op == CT_ALU_SBC)) begin
                if (carry_chain_q && carry_chain_op_q == ctl_q.op && carry_i)
                    carry_chain_hit_q <= 1'b1;
                carry_chain_q <= 1'b1;
                carry_chain_op_q <= ctl_q.op;
            end else if (pipe_i.step) begin
                carry_chain_q <= 1'b0;
            end

            if (valid_q && wr_o.we && pipe_i.step && !pipe_i.iss)
                empty_after_q <= 1'b1;
            else if (pipe_i.step)
                empty_after_q <= 1'b0;

            no_iss_q <= pipe_i.step && !pipe_i.iss && ctl_i.op != CT_ALU_NOP;

            if (valid_q && wr_o.we) begin
                if (!pipe_i.step) begin
                    if (!stall_active_q) begin
                        stall_active_q <= 1'b1;
                        stall_count_q <= 3'd1;
                        stall_wr_q <= wr_o;
                    end else if (wr_o == stall_wr_q && stall_count_q < 3'd3) begin
                        stall_count_q <= stall_count_q + 1'b1;
                    end else if (wr_o != stall_wr_q) begin
                        stall_active_q <= 1'b0;
                        stall_count_q <= '0;
                    end
                end else if (stall_active_q && stall_count_q >= 3 && wr_o == stall_wr_q) begin
                    stall_hit_q <= 1'b1;
                    stall_active_q <= 1'b0;
                end else begin
                    stall_active_q <= 1'b0;
                    stall_count_q <= '0;
                end
            end else if (pipe_i.step) begin
                stall_active_q <= 1'b0;
                stall_count_q <= '0;
            end

            stalled_before_reset_q <= valid_q && !pipe_i.step && wr_o.we;
            reset_stalled_q <= 1'b0;
            reset_iss_q <= 1'b0;

            if (reset_e1_pending_q) begin
                if (mul_o.we) begin
                    reset_e1_pending_q <= 1'b0;
                    reset_e1_count_q <= '0;
                end else if (reset_e1_count_q == 1) begin
                    reset_e1_hit_q <= 1'b1;
                    reset_e1_pending_q <= 1'b0;
                end else begin
                    reset_e1_count_q <= reset_e1_count_q + 1'b1;
                end
            end
            if (reset_e2_pending_q) begin
                if (mul_o.we) begin
                    reset_e2_pending_q <= 1'b0;
                    reset_e2_count_q <= '0;
                end else if (reset_e2_count_q == 1) begin
                    reset_e2_hit_q <= 1'b1;
                    reset_e2_pending_q <= 1'b0;
                end else begin
                    reset_e2_count_q <= reset_e2_count_q + 1'b1;
                end
            end
        end
    end
endmodule
/* verilator lint_on DECLFILENAME */

bind ct_alu ct_alu_covers coverage (.*);
