// Matrix multiplication and accumulator operations of the vec slot. The behavior is
// specified in docs/spec/ct/ct_vmac.md and docs/spec/ct/pipeline.md. Rule names from these
// documents mark the code that implements them. A section number is a section of the
// instruction set manual.
//
//   E1: bring the elements of both operands in front of the multipliers.
//   E2: multiply. Integers: add the products of each 32-bit lane, in carry-save form.
//       bf16: exponents of the products and their maximum.
//   E3: read the accumulators. Integers: add them to the products, in carry-save form.
//       fp32: largest exponent of the channel and the distance of each product from it.
//   E4: integers: carry-propagate addition. fp32: align all terms and add them.
//   E5: write of a cm, bypass to E3. fp32: normalize and round.
//   E6: write of a bm.
//   E7: floating-point flags.
//
// One array of 256 multipliers of 8 by 8 bits serves all modes. It is divided into the 32
// lanes of 32 bits of a cm, with 8 multipliers each. These indices are used throughout:
//   r, v      lane 8r + v. A 64-bit or fp32 channel c owns the lanes 2c and 2c + 1,
//   e         which are e = v % 2.
//   bh, ah, d multiplier 4bh + 2ah + d of the lane. In a product of 16-bit elements, ah
//             and bh select the byte of the left and of the right element, and d counts
//             the products.
// An int32 left element is split into two int16, the upper one in the lane e = 1. In the
// int8 x int4 modes a multiplier forms two products, one with each half of its right byte.
module ct_vmac import ct_pkg::*; #(
    parameter int TIER2 = 1
) (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_t2_t t2_i,
    input ct_vop_t op_i,
    input logic [31:0] conf_i,
    input ct_cr_t cr_i,
    output ct_vwr_t vwr_o,
    output ct_t2flag_t flag_o
);
    if (TIER2 != 0 && TIER2 != 1) begin : gen_invalid_tier2
        $fatal(1, "TIER2 must be one of 0, 1");
    end

    // ---------------------------------------------------------------------------
    // Constants of the multiplier array
    // ---------------------------------------------------------------------------
    // The array adds unsigned numbers only. Partial products with a negative weight, those of
    // exactly one sign bit, are inverted, -x = (1 - x) - 1, and so are products that are
    // subtracted, -x = (65535 - x) - 65535. What this adds to the sum of a lane depends on
    // the control alone, so all channels subtract the same constant.
    //
    // What the inverted partial products add to a product of 4 by 4 bits
    function automatic longint quad_offset(input bit sgn_a, input bit sgn_b);
        longint offset = 0;
        for (int j = 0; j < 4; j++) begin
            for (int i = 0; i < 4; i++) begin
                if ((sgn_a && i == 3) != (sgn_b && j == 3))
                    offset += longint'(1) << (i + j);
            end
        end
        return offset;
    endfunction

    // The constant that corrects the sum of a lane. The index is {shape, sign of the left
    // elements, sign of the right elements, neg}. shape is 0 for 8 x 8 bits, 1 for 16 x 8,
    // 2 for 8 x 4 and 3 for 16 x 16.
    typedef logic signed [63:0][35:0] bias_table_t;

    function automatic bias_table_t make_lane_bias();
        bias_table_t result;
        for (int n = 0; n < 64; n++) begin
            automatic bit nib = n[5:4] == 2'd2, left_16 = n[4], right_16 = n[5:4] == 2'd3;
            automatic longint bias = 0;
            for (int j = 0; j < 8; j++) begin
                automatic bit bh = j[2], ah = j[1], neg = n[j % 2];
                automatic bit sgn_a = n[3] && (ah || !left_16);
                automatic bit sgn_b = n[2] && (bh || !right_16);
                automatic int weight = (ah && left_16 ? 8 : 0) + (bh && right_16 ? 8 : 0);
                automatic longint offset;
                if (nib)
                    offset = 2*quad_offset(0, sgn_b) + 32*quad_offset(sgn_a, sgn_b);
                else
                    offset = 16*quad_offset(sgn_a, 0) + 16*quad_offset(0, sgn_b)
                        + 256*quad_offset(sgn_a, sgn_b);
                bias += (neg ? offset - 65535 : -offset) <<< weight;
            end
            result[n] = 36'(bias);
        end
        return result;
    endfunction

    localparam bias_table_t LANE_BIAS = make_lane_bias();

    if (TIER2 == 0) begin : gen_off
        // VMAC_OFF
        assign vwr_o  = '0;
        assign flag_o = '0;

        logic unused_inputs;
        assign unused_inputs = ^{clk, rst_n, pipe_i, t2_i, op_i, conf_i, cr_i};
    end else begin : gen_vmac
        // The write of a packet. Without cm and bm the packet has no instruction here.
        typedef struct packed {
            logic       cm;     // writes a cm in E5
            logic       bm;     // writes a bm in E6, runs on the floating-point path
            logic       flags;  // floating-point instruction, sets flags in E7
            logic [3:0] idx;
            logic       hi;     // bmh
        } wr_t;

        // A decoded instruction. The signs are those of the instruction alone.
        typedef struct packed {
            wr_t        wr;
            logic       move;  // vclr or vmov.d, which have no conf
            logic       mul;
            logic       acc1;
            logic       acc2;
            logic       neg_mul;
            logic       neg1;
            logic       neg2;
            logic [3:0] idx1;  // cm of acc1 and acc2, for the bypass
            logic [3:0] idx2;
        } op_t;

        // 7.1.1
        typedef struct packed {
            logic [7:0] reserved_hi;
            logic [7:0] sub_mask;
            logic [1:0] reserved_lo;
            logic       sub2;
            logic       sub1;
            logic       sub0;
            logic       shift16;
            logic       sgn_x;
            logic       sgn_y;
            logic [2:0] variant;
            logic [1:0] bmode;
            logic [1:0] amode;
            logic       zero_acc;
        } conf_t;

        // The modes of 7.1.2, one-hot. i, c and bf give the element types, _sp is sparse.
        typedef struct packed {
            logic i8i4_4x16x8;
            logic i8i4_4x32x8_sp;
            logic i8_4x8x8;
            logic i8_elem_32_2;
            logic i8_conv_4x4_8ch;
            logic i8_conv_8x8_4ch;
            logic i8_conv_32x8;
            logic i8_4x16x8_sp;
            logic i16i8_4x4x8;
            logic i16i8_4x4x4_2ch;
            logic i16_4x2x8;
            logic i16_elem_32;
            logic i32i16_4x2x4;
            logic c32c16_elem_8;
            logic i16i8_2x8x8;
            logic i16i8_4x8x4;
            logic i16i8_2x16x8_sp;
            logic i16_2x4x8;
            logic i16_4x4x4;
            logic i16_elem_16_2;
            logic i16_conv_16x4;
            logic c16_elem_8_2;
            logic i16_2x8x8_sp;
            logic bf_4x8x4;
            logic bf_elem_16_2;
            logic bf_4x16x4_sp;
        } mode_t;

        // How the array works on its operands
        typedef struct packed {
            logic                 nib;    // int4 right elements
            logic                 a16;    // the left operand has elements of 16 or 32 bits
            logic                 a32;    // ... of 32 bits
            logic                 b16;    // the right operand has elements of 16 bits
            logic                 by_row; // see right_q
            logic [1:0][1:0]      sgn_a;  // [e][ah], the left byte has a sign
            logic [1:0]           sgn_b;  // [bh], the right byte has a sign
            logic [1:0][1:0][1:0] neg;    // [v[1]][e][d], subtract the product
        } array_t;

        // What happens to the accumulators
        typedef struct packed {
            logic is_64;  // 64-bit channels
            logic zero1;
            logic shift16;
            logic neg1;
            logic use2;
            logic neg2;
        } acc_t;

        // ---------------------------------------------------------------------------
        // D: decode
        // ---------------------------------------------------------------------------
        op_t d_op;

        // VMAC_DECODE. The formats are those of 7.2.2, 7.3.1 and 6.1.1. The two lowest bits are
        // 00 in the integer formats only. Bits 15 to 8 name the two multiplicands. vneg, vclr
        // and vmov.d have 1111_0000 there, and vadd and its variants 1110 and a cm, which is at
        // most 8. A left operand y also starts with 11, but the sparse right operand after it
        // starts with 11 too.
        always_comb begin
            logic [20:0] vec;  // without the number of conf
            logic        is_fp, one_acc, two_acc, add_acc, acc1_ones;

            vec       = t2_i.vec[20:0];
            is_fp     = vec[1:0] != 2'b00;
            one_acc   = vec[15:8] == 8'b1111_0000;
            two_acc   = is_fp ? vec[1:0] == 2'b10
                              : !vec[16] && vec[15:12] == 4'b1110 && vec[11:10] != 2'b11;
            acc1_ones = vec[20:17] == '1 && (vec[16] || !is_fp);

            d_op     = '0;
            d_op.mul = !one_acc && !two_acc;
            add_acc  = d_op.mul && (is_fp ? vec[1] : vec[16]);

            // vmul and the vclr of a bm have only ones in place of acc1. The vclr of a cm
            // differs from vmov.d in bit 3.
            d_op.move = one_acc && (is_fp ? acc1_ones : !vec[16]);
            d_op.acc1 = d_op.mul ? add_acc || !acc1_ones : !(d_op.move && (is_fp || vec[3]));
            d_op.acc2 = add_acc || two_acc;

            if (is_fp) begin
                d_op.neg_mul = vec[2];
                d_op.neg1    = two_acc ? vec[15] : one_acc;
                d_op.neg2    = two_acc && vec[2];
            end else begin
                d_op.neg_mul = add_acc ? vec[2] : vec[3];
                d_op.neg1    = !add_acc && vec[2];
                d_op.neg2    = vec[3];
            end

            d_op.idx1 = vec[20:17];
            d_op.idx2 = two_acc ? vec[11:8] : vec[7:4];

            // 7.2.3: the forms with acc2 have no field for the destination, it is acc1.
            d_op.wr = '{cm:    !is_fp,
                        bm:    is_fp,
                        flags: is_fp && !d_op.move,
                        idx:   add_acc ? vec[20:17] : vec[7:4],
                        hi:    add_acc ? vec[16] : vec[3]};

            // PIPE_CTL, PIPE_EMPTY
            if (!(pipe_i.iss && t2_i.vec_v))
                d_op = '0;
        end

        // ---------------------------------------------------------------------------
        // Control registers. eK_*_q belongs to the packet in EK.
        // ---------------------------------------------------------------------------
        op_t        e1_op_q;
        wr_t        e2_wr_q, e3_wr_q, e4_wr_q, e5_wr_q, e6_wr_q;
        logic       e2_bypass_q;  // an integer instruction, which takes the bypass
        logic [3:0] e2_idx1_q, e2_idx2_q;
        logic       e3_byp1_q, e3_byp2_q;
        array_t     e1_array, e2_array_q;
        acc_t       e1_acc, e2_acc_q, e3_acc_q;
        logic       e3_a32_q, e4_is_64_q;
        logic [4:0] e6_flags_d, e6_flags_q, e7_flags_q;

        // Registers of a stage take the packet of the stage before. The wide data registers
        // stay as they are for a packet without an instruction for them.
        logic e1_go, e2_go, e3_go, e4_go, e2_go_fp, e3_go_fp, e5_go_fp;

        assign e1_go    = pipe_i.step && (e1_op_q.wr.cm || e1_op_q.wr.bm);
        assign e2_go    = pipe_i.step && (e2_wr_q.cm || e2_wr_q.bm);
        assign e3_go    = pipe_i.step && (e3_wr_q.cm || e3_wr_q.bm);
        assign e4_go    = pipe_i.step && (e4_wr_q.cm || e4_wr_q.bm);
        assign e2_go_fp = pipe_i.step && e2_wr_q.bm;
        assign e3_go_fp = pipe_i.step && e3_wr_q.bm;
        assign e5_go_fp = pipe_i.step && e5_wr_q.bm;

        // VMAC_RST, PIPE_RST, PIPE_STEP
        always_ff @(posedge clk) begin
            if (!rst_n) begin
                e1_op_q     <= '0;
                e2_wr_q     <= '0;
                e2_bypass_q <= 1'b0;
                e3_wr_q     <= '0;
                e3_byp1_q   <= 1'b0;
                e3_byp2_q   <= 1'b0;
                e4_wr_q     <= '0;
                e5_wr_q     <= '0;
                e6_wr_q     <= '0;
                e7_flags_q  <= '0;
            end else if (pipe_i.step) begin
                e1_op_q     <= d_op;
                e2_wr_q     <= e1_op_q.wr;
                e2_bypass_q <= e1_op_q.wr.cm && !e1_op_q.move;
                e3_wr_q     <= e2_wr_q;
                // VMAC_BYP. The packets in E2 and E4 reach E3 and E5 together and stay there
                // together, so the comparison is made one stage earlier.
                e3_byp1_q   <= e2_bypass_q && e4_wr_q.cm && e4_wr_q.idx == e2_idx1_q;
                e3_byp2_q   <= e2_bypass_q && e4_wr_q.cm && e4_wr_q.idx == e2_idx2_q;
                e4_wr_q     <= e3_wr_q;
                e5_wr_q     <= e4_wr_q;
                e6_wr_q     <= e5_wr_q;
                e7_flags_q  <= e6_flags_q & {5{e6_wr_q.flags}};
            end
        end

        // Control that has no effect without the bits above and needs no reset
        always_ff @(posedge clk) begin
            if (pipe_i.step) begin
                e2_idx1_q  <= e1_op_q.idx1;
                e2_idx2_q  <= e1_op_q.idx2;
                e2_array_q <= e1_array;
                e2_acc_q   <= e1_acc;
                e3_acc_q   <= e2_acc_q;
                e3_a32_q   <= e2_array_q.a32;
                e4_is_64_q <= e3_acc_q.is_64;
            end
        end

        // ---------------------------------------------------------------------------
        // E1: conf
        // ---------------------------------------------------------------------------
        conf_t conf;
        mode_t mode;
        logic  is_bf, is_sparse;

        assign conf  = conf_i;
        assign is_bf = e1_op_q.wr.bm;

        // VMAC_INT, VMAC_FLOAT. An instruction without a product has no mode. The left operand
        // then becomes 0, and so do all products.
        function automatic logic is_mode(
            input logic [1:0] amode, input logic [1:0] bmode, input logic [2:0] variant
        );
            return e1_op_q.mul && {conf.amode, conf.bmode, conf.variant} == {amode, bmode, variant};
        endfunction

        always_comb begin
            mode.i8i4_4x16x8     = is_mode(2'd0, 2'd0, 3'd0);
            mode.i8i4_4x32x8_sp  = is_mode(2'd0, 2'd0, 3'd1);
            mode.i8_4x8x8        = is_mode(2'd0, 2'd1, 3'd0);
            mode.i8_elem_32_2    = is_mode(2'd0, 2'd1, 3'd1);
            mode.i8_conv_4x4_8ch = is_mode(2'd0, 2'd1, 3'd2);
            mode.i8_conv_8x8_4ch = is_mode(2'd0, 2'd1, 3'd3);
            mode.i8_conv_32x8    = is_mode(2'd0, 2'd1, 3'd4);
            mode.i8_4x16x8_sp    = is_mode(2'd0, 2'd1, 3'd5);
            mode.i16i8_4x4x8     = is_mode(2'd0, 2'd2, 3'd0);
            mode.i16i8_4x4x4_2ch = is_mode(2'd0, 2'd2, 3'd1);
            mode.i16_4x2x8       = is_mode(2'd0, 2'd3, 3'd0);
            mode.i16_elem_32     = is_mode(2'd0, 2'd3, 3'd1);
            mode.i32i16_4x2x4    = is_mode(2'd1, 2'd0, 3'd0);
            mode.c32c16_elem_8   = is_mode(2'd1, 2'd0, 3'd1);
            mode.i16i8_2x8x8     = is_mode(2'd1, 2'd2, 3'd0);
            mode.i16i8_4x8x4     = is_mode(2'd1, 2'd2, 3'd1);
            mode.i16i8_2x16x8_sp = is_mode(2'd1, 2'd2, 3'd2);
            mode.i16_2x4x8       = is_mode(2'd1, 2'd3, 3'd0);
            mode.i16_4x4x4       = is_mode(2'd1, 2'd3, 3'd1);
            mode.i16_elem_16_2   = is_mode(2'd1, 2'd3, 3'd2);
            mode.i16_conv_16x4   = is_mode(2'd1, 2'd3, 3'd3);
            mode.c16_elem_8_2    = is_mode(2'd1, 2'd3, 3'd4);
            mode.i16_2x8x8_sp    = is_mode(2'd1, 2'd3, 3'd5);
            mode.bf_4x8x4        = is_mode(2'd2, 2'd3, 3'd0);
            mode.bf_elem_16_2    = is_mode(2'd2, 2'd3, 3'd1);
            mode.bf_4x16x4_sp    = is_mode(2'd2, 2'd3, 3'd2);
        end

        assign is_sparse = mode.i8i4_4x32x8_sp || mode.i8_4x16x8_sp || mode.i16i8_2x16x8_sp
            || mode.i16_2x8x8_sp || mode.bf_4x16x4_sp;

        always_comb begin
            logic is_complex;
            is_complex = mode.c32c16_elem_8 || mode.c16_elem_8_2;

            e1_array.nib = mode.i8i4_4x16x8 || mode.i8i4_4x32x8_sp;
            e1_array.a32 = mode.i32i16_4x2x4 || mode.c32c16_elem_8;
            e1_array.b16 = mode.i16_4x2x8 || mode.i16_elem_32 || mode.i32i16_4x2x4
                || mode.c32c16_elem_8 || mode.i16_2x4x8 || mode.i16_4x4x4 || mode.i16_elem_16_2
                || mode.i16_conv_16x4 || mode.c16_elem_8_2 || mode.i16_2x8x8_sp;
            e1_array.a16 = e1_array.b16 || mode.i16i8_4x4x8 || mode.i16i8_4x4x4_2ch
                || mode.i16i8_2x8x8 || mode.i16i8_4x8x4 || mode.i16i8_2x16x8_sp;
            e1_array.by_row = mode.i8_elem_32_2 || mode.i16_elem_32 || mode.c32c16_elem_8
                || mode.i16_elem_16_2 || mode.c16_elem_8_2;

            // Only the highest byte of an element has a sign. bf16 significands have none.
            for (int e = 0; e < 2; e++) begin
                for (int ah = 0; ah < 2; ah++) begin
                    e1_array.sgn_a[e][ah] = conf.sgn_x && !is_bf && (ah == 1 || !e1_array.a16)
                        && (e == 1 || !e1_array.a32);
                end
            end
            for (int bh = 0; bh < 2; bh++)
                e1_array.sgn_b[bh] = conf.sgn_y && !is_bf && (bh == 1 || !e1_array.b16);

            // 7.2.3, item 2: bits 0 to 3 of sub_mask belong to the real part, which is the
            // channel with v[1] = 0, and bits 4 to 7 to the imaginary part.
            for (int part = 0; part < 2; part++) begin
                for (int e = 0; e < 2; e++) begin
                    for (int d = 0; d < 2; d++) begin
                        e1_array.neg[part][e][d] = e1_op_q.neg_mul ^ conf.sub0
                            ^ (is_complex && conf.sub_mask[4*part + 2*e + d]);
                    end
                end
            end
        end

        // VMAC_MOVE: vclr has no term at all, and vmov.d has acc1 alone, which no conf changes.
        // fp32 channels have 32 bits whatever amode says.
        assign e1_acc = '{is_64:   conf.amode[0] && !is_bf,
                          zero1:   !e1_op_q.acc1 || (conf.zero_acc && !e1_op_q.move),
                          shift16: conf.shift16 && !e1_op_q.move,
                          neg1:    (e1_op_q.neg1 ^ conf.sub1) && !e1_op_q.move,
                          use2:    e1_op_q.acc2,
                          neg2:    (e1_op_q.neg2 ^ conf.sub2) && !e1_op_q.move};

        // ---------------------------------------------------------------------------
        // E1: operands
        // ---------------------------------------------------------------------------
        // VMAC_SRC. Elements of each width, all of them views of the same bits. In a bf16 the
        // lowest bit of the exponent gives way to the leading bit of the significand, so that
        // the lower byte is the whole significand. The exponent bit travels separately.
        // VMAC_ENV_HIGH: no mode with an x on the left selects an element of the upper half.
        logic [127:0][7:0]     a8;
        logic [63:0][1:0][7:0] a16;
        logic [63:0]           a_exp0;
        logic [127:0][3:0]     b4;
        logic [63:0][7:0]      b8;
        logic [31:0][1:0][7:0] b16;
        logic [31:0]           b_exp0;

        for (genvar k = 0; k < 64; k++) begin : gen_left_elem
            logic [15:0] elem;
            assign elem      = op_i.vca[16*k +: 16];
            assign a_exp0[k] = elem[7];
            assign a16[k]    = {elem[15:8], is_bf ? elem[14:7] != '0 : elem[7], elem[6:0]};
        end
        for (genvar k = 0; k < 32; k++) begin : gen_right_elem
            logic [15:0] elem;
            assign elem      = op_i.vcb[16*k +: 16];
            assign b_exp0[k] = elem[7];
            assign b16[k]    = {elem[15:8], is_bf ? elem[14:7] != '0 : elem[7], elem[6:0]};
        end
        assign a8 = a16;
        assign b8 = b16;
        assign b4 = b16;

        // 7.2.3, item 3: the mask bits of one group of four rows select the left elements for
        // the slots 0 and 1. Bit i of a result stands for row i of the group. An empty slot
        // gets the element 0.
        function automatic logic [1:0][3:0] slots(input logic [3:0] m);
            logic up_to_two;
            up_to_two = !((m[0] && m[1] && (m[2] || m[3])) || (m[2] && m[3] && (m[0] || m[1])));
            slots[0] = {1'b0, m[2] && m[3], m[1] && !m[0], m[0]} & {4{up_to_two}};
            slots[1] = {m[3], m[2] && !m[3], m[1] && m[0], 1'b0} & {4{up_to_two}};
        endfunction

        // Which of the four candidates of left_cand each multiplier takes. d is the slot. The
        // dense modes use the candidates 0 and 1 for d = 0 and 1. Column n of the sparse right
        // operand does not depend on the upper bit of r.
        logic [1:0][7:0][1:0][1:0][1:0][3:0] left_sel;  // [r % 2][v][bh][ah][d]
        logic [63:0]                         mask_16;   // one bit per 16-bit element

        for (genvar k = 0; k < 64; k++) begin : gen_mask_16
            assign mask_16[k] = op_i.vcq[2*k] || op_i.vcq[2*k + 1];
        end

        for (genvar r = 0; r < 2; r++) begin : gen_sel_row
            for (genvar v = 0; v < 8; v++) begin : gen_sel_lane
                for (genvar m = 0; m < 4; m++) begin : gen_sel_mul
                    localparam int E = v % 2, BH = m / 2, AH = m % 2;
                    logic [3:0] group;

                    // Bit n * K + k of the mask, with the first row k = 4g of the group g
                    always_comb begin
                        group = '0;
                        // n = v, g = 2bh + ah. For int4 a column n is a pair of lanes and has
                        // twice the rows, so that e is the upper bit of g.
                        if (mode.i8i4_4x32x8_sp || mode.i8_4x16x8_sp)
                            group |= op_i.vcq[16*v + 4*(2*BH + AH) +: 4];
                        // n = 4r + v / 2, g = 2e + bh
                        if (mode.i16i8_2x16x8_sp)
                            group |= op_i.vcq[16*(4*r + v/2) + 4*(2*E + BH) +: 4];
                        // n = 4r + v / 2, g = e
                        if (mode.i16_2x8x8_sp)
                            group |= mask_16[8*(4*r + v/2) + 4*E +: 4];
                        // n = v / 2, g = 2e + bh
                        if (mode.bf_4x16x4_sp)
                            group |= mask_16[16*(v/2) + 4*(2*E + BH) +: 4];
                    end

                    assign left_sel[r][v][BH][AH] = is_sparse ? slots(group) : {4'b0010, 4'b0001};
                end
            end
        end

        // VMAC_INT, VMAC_FLOAT. Left elements of the matrix modes, with the row m of the left
        // matrix. All columns n of the result share them. Sparse modes have the four rows of a
        // group as candidates, dense modes the rows k of d = 0 and d = 1. With 16-bit right
        // elements, bh = 0 and bh = 1 share their left byte.
        logic [3:0][1:0][1:0][1:0][3:0][7:0] left_cand;       // [r][e][bh][ah][i]
        logic [3:0][1:0][1:0][3:0]           left_cand_exp0;  // [r][e][bh][i]

        // The second product of an int8 x int4 multiplier takes its left byte with the halves
        // exchanged.
        function automatic logic [7:0] swap_if(input logic swap, input logic [7:0] x);
            return swap ? {x[3:0], x[7:4]} : x;
        endfunction

        for (genvar r = 0; r < 4; r++) begin : gen_cand_row
            for (genvar e = 0; e < 2; e++) begin : gen_cand_lane
                for (genvar ah = 0; ah < 2; ah++) begin : gen_cand_byte
                    for (genvar i = 0; i < 4; i++) begin : gen_cand
                        localparam logic DENSE = i < 2;
                        logic [7:0] both;

                        always_comb begin
                            both = '0;
                            if (mode.i16_2x8x8_sp)
                                both |= a16[8*(r/2) + 4*e + i][ah];
                            if (mode.i16_4x2x8 && DENSE)
                                both |= a16[2*r + i][ah];
                            if (mode.i32i16_4x2x4 && DENSE)
                                both |= a16[2*(2*r + i) + e][ah];
                            if (mode.i16_2x4x8 && DENSE)
                                both |= a16[4*(r/2) + 2*e + i][ah];
                            if (mode.i16_4x4x4 && DENSE)
                                both |= a16[4*r + 2*e + i][ah];
                        end

                        for (genvar bh = 0; bh < 2; bh++) begin : gen_bh
                            logic [7:0] own;

                            always_comb begin
                                own = '0;
                                if (mode.i8i4_4x32x8_sp)
                                    own |= swap_if(e == 1, a8[32*r + 4*(4*e + 2*bh + ah) + i]);
                                if (mode.i8_4x16x8_sp)
                                    own |= a8[16*r + 4*(2*bh + ah) + i];
                                if (mode.i16i8_2x16x8_sp)
                                    own |= a16[16*(r/2) + 4*(2*e + bh) + i][ah];
                                if (mode.bf_4x16x4_sp)
                                    own |= a16[16*r + 4*(2*e + bh) + i][ah];
                                if (mode.i8i4_4x16x8 && DENSE)
                                    own |= swap_if(e == 1, a8[16*r + 8*e + 4*bh + 2*ah + i]);
                                if (mode.i8_4x8x8 && DENSE)
                                    own |= a8[8*r + 4*bh + 2*ah + i];
                                if (mode.i16i8_4x4x8 && DENSE)
                                    own |= a16[4*r + 2*bh + i][ah];
                                if (mode.i16i8_4x4x4_2ch && DENSE)
                                    own |= a16[2*(4*r + 2*bh + i) + e][ah];
                                if (mode.i16i8_2x8x8 && DENSE)
                                    own |= a16[8*(r/2) + 4*e + 2*bh + i][ah];
                                if ((mode.i16i8_4x8x4 || mode.bf_4x8x4) && DENSE)
                                    own |= a16[8*r + 4*e + 2*bh + i][ah];
                            end

                            assign left_cand[r][e][bh][ah][i] = own | both;
                        end
                    end
                end

                for (genvar bh = 0; bh < 2; bh++) begin : gen_cand_exp0
                    for (genvar i = 0; i < 4; i++) begin : gen_cand
                        assign left_cand_exp0[r][e][bh][i] =
                            (mode.bf_4x16x4_sp && a_exp0[16*r + 4*(2*e + bh) + i])
                            || (mode.bf_4x8x4 && i < 2 && a_exp0[8*r + 4*e + 2*bh + i % 2]);
                    end
                end
            end
        end

        // The registers in front of the multipliers
        logic [3:0][7:0][7:0][7:0]      left_d, left_q;            // [r][v][4bh + 2ah + d]
        logic [3:0][7:0][1:0][1:0]      left_exp0_d, left_exp0_q;  // [r][v][bh][d]
        // Two rows r and r + 2 share their right bytes. That is enough for the modes whose
        // right elements depend on the column and on k only. The element-wise integer modes
        // (by_row) need other elements in each row, but there both multipliers with the same
        // bh and d take the same byte. So ah = 0 holds the byte of the lower row, and ah = 1
        // that of the upper one.
        logic [1:0][7:0][7:0][7:0]      right_d, right_q;            // [r % 2][v][4bh + 2ah + d]
        logic [1:0][7:0][1:0][1:0]      right_exp0_d, right_exp0_q;  // [r % 2][v][bh][d]
        // The bf16 products that take part (7.2.3, item 3: an empty slot has no product)
        logic [1:0][7:0][1:0][1:0]      bf_used_d, bf_used_q;        // [r / 2][v][bh][d]

        // VMAC_INT, VMAC_FLOAT. Left elements: the matrix modes, then the modes in which each
        // lane has its own ones. An element-wise mode with fewer products than places uses the
        // place whose element another mode brings there anyway.
        for (genvar r = 0; r < 4; r++) begin : gen_left_row
            for (genvar v = 0; v < 8; v++) begin : gen_left_lane
                localparam int H = 8*r + v, C = H / 2, E = v % 2;
                // The complex number and its part that belong to the channel
                localparam int CPLX = C / 2, PART = C % 2;

                logic [1:0][1:0][7:0] both;  // [ah][d], for bh = 0 and bh = 1

                for (genvar m = 0; m < 4; m++) begin : gen_left_both
                    localparam int AH = m / 2, D = m % 2;

                    always_comb begin
                        both[AH][D] = '0;
                        if (mode.c32c16_elem_8 || (mode.i16_elem_32 && D == PART))
                            both[AH][D] |= a16[2*(2*CPLX + D) + E][AH];
                        // t = e
                        if (mode.c16_elem_8_2 || (mode.i16_elem_16_2 && D == PART))
                            both[AH][D] |= a16[16*E + 2*CPLX + D][AH];
                        // t = 2e + d
                        if (mode.i16_conv_16x4)
                            both[AH][D] |= a16[C + 2*E + D][AH];
                    end
                end

                for (genvar j = 0; j < 8; j++) begin : gen_left
                    localparam int BH = j / 4, AH = (j / 2) % 2, D = j % 2;

                    always_comb begin
                        left_d[r][v][j] = both[AH][D];
                        for (int i = 0; i < 4; i++) begin
                            if (left_sel[r % 2][v][BH][AH][D][i])
                                left_d[r][v][j] |= left_cand[r][E][BH][AH][i];
                        end
                        // t = j for 4 channels, j = 2t for 8 channels
                        if (mode.i8_conv_8x8_4ch || (mode.i8_conv_4x4_8ch && D == 0))
                            left_d[r][v][j] |= a8[H + 4*j];
                        if (mode.i8_conv_32x8)
                            left_d[r][v][j] |= a8[H + j];
                        // t = d
                        if (mode.i8_elem_32_2 && BH == 0 && AH == 0)
                            left_d[r][v][j] |= a8[H + 32*D];
                        // t = e
                        if (mode.bf_elem_16_2 && D == PART && BH == r / 2)
                            left_d[r][v][j] |= a16[16*E + C][AH];
                    end
                end

                for (genvar m = 0; m < 4; m++) begin : gen_left_exp0
                    localparam int BH = m / 2, D = m % 2;
                    assign left_exp0_d[r][v][BH][D] =
                        (left_sel[r % 2][v][BH][0][D] & left_cand_exp0[r][E][BH]) != '0
                        || (mode.bf_elem_16_2 && a_exp0[16*E + 2*CPLX + D]);
                end
            end
        end

        for (genvar r = 0; r < 2; r++) begin : gen_right_row
            for (genvar v = 0; v < 8; v++) begin : gen_right_lane
                localparam int E = v % 2, PART = (v / 2) % 2;
                // Column of the modes with 4 and 8 columns of 64-bit channels
                localparam int N4 = v / 2, N8 = 4*r + v/2;

                logic [1:0][1:0][7:0] both;  // [bh][d], for ah = 0 and ah = 1

                // With 16-bit left elements, both bytes meet the same right byte.
                for (genvar m = 0; m < 4; m++) begin : gen_right_both
                    localparam int BH = m / 2, D = m % 2;

                    always_comb begin
                        both[BH][D] = '0;
                        if (mode.i16i8_4x4x8 || mode.i16i8_4x4x4_2ch)
                            both[BH][D] |= b8[8*(2*BH + D) + v];
                        if (mode.i16i8_2x8x8 || mode.i16i8_2x16x8_sp)
                            both[BH][D] |= b8[8*(4*E + 2*BH + D) + N8];
                        if (mode.i16i8_4x8x4)
                            both[BH][D] |= b8[4*(4*E + 2*BH + D) + N4];
                        if (mode.i16_4x2x8)
                            both[BH][D] |= b16[8*D + v][BH];
                        if (mode.i32i16_4x2x4)
                            both[BH][D] |= b16[4*D + N4][BH];
                        if (mode.i16_2x4x8 || mode.i16_2x8x8_sp)
                            both[BH][D] |= b16[8*(2*E + D) + N8][BH];
                        if (mode.i16_4x4x4)
                            both[BH][D] |= b16[4*(2*E + D) + N4][BH];
                        if (mode.i16_conv_16x4)
                            both[BH][D] |= b16[2*E + D][BH];
                    end
                end

                for (genvar j = 0; j < 8; j++) begin : gen_right
                    localparam int BH = j / 4, AH = (j / 2) % 2, D = j % 2;
                    // The row that a by_row mode stores here, its lane and its channel
                    localparam int ROW = r + 2*AH, H = 8*ROW + v, C = H / 2;

                    always_comb begin
                        right_d[r][v][j] = both[BH][D];
                        if (mode.i8i4_4x16x8 || mode.i8i4_4x32x8_sp)
                            right_d[r][v][j] |= {b4[8*(8 + j) + v], b4[8*j + v]};
                        if (mode.i8_4x8x8 || mode.i8_4x16x8_sp)
                            right_d[r][v][j] |= b8[8*j + v];
                        if (mode.i8_conv_4x4_8ch)
                            right_d[r][v][j] |= b8[v + 8*(j/2)];
                        if (mode.i8_conv_8x8_4ch)
                            right_d[r][v][j] |= b8[v%4 + 4*j];
                        if (mode.i8_conv_32x8)
                            right_d[r][v][j] |= b8[j];

                        // by_row
                        if (mode.i8_elem_32_2)
                            right_d[r][v][j] |= b8[H + 32*D];
                        if (mode.i16_elem_32)
                            right_d[r][v][j] |= b16[H][BH];
                        if (mode.i16_elem_16_2)
                            right_d[r][v][j] |= b16[16*E + C][BH];
                        // Part d of the left number meets part d ^ PART of the right one.
                        if (mode.c32c16_elem_8)
                            right_d[r][v][j] |= b16[2*(C/2) + (D ^ PART)][BH];
                        if (mode.c16_elem_8_2)
                            right_d[r][v][j] |= b16[16*E + 2*(C/2) + (D ^ PART)][BH];

                        // bf16 uses the multipliers with ah = 0 for the significands. The
                        // upper bytes at ah = 1 are only stored there.
                        if (mode.bf_4x8x4 || mode.bf_4x16x4_sp)
                            right_d[r][v][j] |= b16[4*(4*E + 2*BH + D) + N4][AH];
                        // The rows r and r + 2 use different bh.
                        if (mode.bf_elem_16_2)
                            right_d[r][v][j] |= b16[16*E + 4*(r + 2*BH) + N4][AH];
                    end
                end

                for (genvar m = 0; m < 4; m++) begin : gen_right_exp0
                    localparam int BH = m / 2, D = m % 2;
                    assign right_exp0_d[r][v][BH][D] = mode.bf_elem_16_2
                        ? b_exp0[16*E + 4*(r + 2*BH) + N4] : b_exp0[4*(4*E + 2*BH + D) + N4];
                end
            end
        end

        for (genvar u = 0; u < 2; u++) begin : gen_used_row
            for (genvar v = 0; v < 8; v++) begin : gen_used_lane
                for (genvar m = 0; m < 4; m++) begin : gen_used
                    localparam int BH = m / 2, D = m % 2;
                    assign bf_used_d[u][v][BH][D] = mode.bf_4x8x4
                        || (mode.bf_4x16x4_sp && left_sel[0][v][BH][0][D] != '0)
                        || (mode.bf_elem_16_2 && BH == u && D == (v / 2) % 2);
                end
            end
        end

        always_ff @(posedge clk) begin
            if (e1_go) begin
                left_q  <= left_d;
                right_q <= right_d;
            end
            if (e1_go && is_bf) begin
                left_exp0_q  <= left_exp0_d;
                right_exp0_q <= right_exp0_d;
                bf_used_q    <= bf_used_d;
            end
        end

        // ---------------------------------------------------------------------------
        // E2: multiplier array
        // ---------------------------------------------------------------------------
        // Partial products of 4 by 4 bits. Those of exactly one sign bit are inverted, see
        // LANE_BIAS.
        typedef logic [3:0][3:0] partial_t;

        function automatic partial_t partial(
            input logic [3:0] a, input logic [3:0] b, input logic sgn_a, input logic sgn_b
        );
            for (int j = 0; j < 4; j++) begin
                for (int i = 0; i < 4; i++)
                    partial[j][i] = (a[i] && b[j]) ^ (sgn_a && i == 3) ^ (sgn_b && j == 3);
            end
        endfunction

        // The sum of two products of 4 by 4 bits
        function automatic logic [8:0] add_partial(input partial_t x, input partial_t y);
            add_partial = '0;
            for (int j = 0; j < 4; j++) begin
                add_partial += 9'(x[j]) << j;
                add_partial += 9'(y[j]) << j;
            end
        endfunction

        // Full adders without carry propagation. In two 32-bit halves, no carry crosses the
        // middle. cin adds 1 to the channel, or to each half.
        typedef struct packed {
            logic [63:0] c;
            logic [63:0] s;
        } cs_t;

        function automatic cs_t add3(
            input logic [63:0] x, input logic [63:0] y, input logic [63:0] z,
            input logic halves, input logic cin
        );
            logic [63:0] half_sum;
            half_sum = x ^ y;
            add3.s = half_sum ^ z;
            add3.c = ((x & y) | (half_sum & z)) << 1 | 64'(cin);
            if (halves)
                add3.c[32] = cin;
        endfunction

        logic [3:0][7:0][7:0][15:0] product;       // [r][v][4bh + 2ah + d]
        logic [3:0][7:0][33:0]      lane_s, lane_c;

        for (genvar r = 0; r < 4; r++) begin : gen_array_row
            for (genvar v = 0; v < 8; v++) begin : gen_array_lane
                localparam int E = v % 2, PART = (v / 2) % 2;
                logic [7:0][15:0] signed_product;
                logic [3:0][33:0] term;
                cs_t              sum_3, sum_4;

                for (genvar j = 0; j < 8; j++) begin : gen_mul
                    localparam int BH = j / 4, AH = (j / 2) % 2, D = j % 2;
                    logic [7:0]  a_lo, a_hi, b;
                    logic        sgn_a, sgn_b;
                    logic [7:0]  ll, hh;
                    logic [8:0]  mid;
                    logic        unused_ll, unused_hh;

                    // Left byte for the lower and for the upper half of the right byte. With
                    // int4 these are two elements, from the lanes e = 0 and e = 1.
                    assign a_lo = e2_array_q.nib ? left_q[r][v - E][j] : left_q[r][v][j];
                    assign a_hi = e2_array_q.nib ? left_q[r][v - E + 1][j] : left_q[r][v][j];
                    assign b = e2_array_q.by_row ? right_q[r % 2][v][4*BH + 2*(r/2) + D]
                                                 : right_q[r % 2][v][j];
                    assign sgn_a = e2_array_q.sgn_a[E][AH];
                    assign sgn_b = e2_array_q.sgn_b[BH];

                    // Four products of 4 by 4 bits. ll has the weight 1, the two in mid have
                    // the weight 16, and hh has the weight 256. With int4, a_hi comes with its
                    // halves exchanged, so that hh gets the lower one and the weight 1.
                    assign {unused_ll, ll} = add_partial(
                        partial(a_lo[3:0], b[3:0], 1'b0, e2_array_q.nib && sgn_b), '0);
                    assign mid = add_partial(
                        partial(a_lo[7:4], b[3:0], sgn_a, e2_array_q.nib && sgn_b),
                        partial(a_hi[3:0], b[7:4], e2_array_q.nib && sgn_a, sgn_b));
                    assign {unused_hh, hh} = add_partial(
                        partial(a_hi[7:4], b[7:4], !e2_array_q.nib && sgn_a, sgn_b), '0);
                    assign product[r][v][j] = {hh & {8{!e2_array_q.nib}}, ll} + {3'b0, mid, 4'b0}
                        + {8'b0, hh & {8{e2_array_q.nib}}};

                    assign signed_product[j] = product[r][v][j]
                        ^ {16{e2_array_q.neg[PART][E][D]}};
                end

                // The two products with the same bh and ah have the same weight.
                for (genvar m = 0; m < 4; m++) begin : gen_term
                    localparam int BH = m / 2, AH = m % 2;
                    always_comb begin
                        term[m] = 34'(17'(signed_product[2*m]) + 17'(signed_product[2*m + 1]));
                        if (AH == 1 && e2_array_q.a16)
                            term[m] = term[m] << 8;
                        if (BH == 1 && e2_array_q.b16)
                            term[m] = term[m] << 8;
                    end
                end

                // The sum is below 2^34.
                assign sum_3 = add3(64'(term[0]), 64'(term[1]), 64'(term[2]), 1'b0, 1'b0);
                assign sum_4 = add3(sum_3.s, sum_3.c, 64'(term[3]), 1'b0, 1'b0);
                assign lane_s[r][v] = sum_4.s[33:0];
                assign lane_c[r][v] = sum_4.c[33:0];

                logic unused_carries;
                assign unused_carries = ^{sum_4.s[63:34], sum_4.c[63:34]};
            end
        end

        // The constant of a channel, for the two values of v[1]: they differ for the two parts
        // of a complex number.
        logic [1:0][63:0] bias_d, bias_q;

        for (genvar part = 0; part < 2; part++) begin : gen_bias
            logic [1:0][63:0] lane_bias;  // [e]

            for (genvar e = 0; e < 2; e++) begin : gen_lane_bias
                assign lane_bias[e] = 64'(signed'(LANE_BIAS[{
                    e2_array_q.nib || e2_array_q.b16, e2_array_q.a16,
                    e2_array_q.sgn_a[e][1], e2_array_q.sgn_b[1], e2_array_q.neg[part][e]}]));
            end

            assign bias_d[part] = e2_acc_q.is_64
                ? lane_bias[0] + (e2_array_q.a32 ? lane_bias[1] << 16 : lane_bias[1])
                : {lane_bias[1][31:0], lane_bias[0][31:0]};
        end

        // ---------------------------------------------------------------------------
        // E2: exponents of the bf16 products
        // ---------------------------------------------------------------------------
        // VMAC_FLOAT, 7.2.3, step 1. Exponents of products are biased by 254, the sum of the
        // biases of both factors, and start at 2. A product that is zero or does not take part
        // has the exponent 0 and never gives the maximum.
        localparam int NUM_FP = 16, NUM_PROD = 8;

        typedef struct packed {
            logic nan;
            logic pos_inf;
            logic neg_inf;
        } special_t;

        logic     [NUM_FP-1:0][NUM_PROD-1:0][15:0] fp_prod;
        logic     [NUM_FP-1:0][NUM_PROD-1:0]       fp_neg_d, e3_fp_neg_q, e4_fp_neg_q;
        logic     [NUM_FP-1:0][NUM_PROD-1:0][4:0]  fp_dist_d, e3_fp_dist_q;
        logic     [NUM_FP-1:0][8:0]                fp_prod_max_d, e3_fp_prod_max_q;
        special_t [NUM_FP-1:0]                     fp_prod_special_d, e3_fp_prod_special_q;

        // A distance of 31 or more moves every bit of a term below the rounding position.
        function automatic logic [4:0] sat5(input logic [8:0] x);
            return x[8:5] != '0 ? 5'd31 : x[4:0];
        endfunction

        function automatic logic [8:0] max9(input logic [8:0] x, input logic [8:0] y);
            return x > y ? x : y;
        endfunction

        for (genvar c = 0; c < NUM_FP; c++) begin : gen_fp_mul
            localparam int R = c / 4;
            logic [NUM_PROD-1:0][8:0] exponent;
            logic [NUM_PROD-1:0]      nan, pos_inf, neg_inf;
            logic [3:0][8:0]          max_2;
            logic [1:0][8:0]          max_4;

            for (genvar k = 0; k < NUM_PROD; k++) begin : gen_prod
                localparam int E = k / 4, BH = (k / 2) % 2, D = k % 2, V = 2*(c % 4) + E;
                logic       used, a_neg, b_neg, a_lead, b_lead;
                logic [7:0] a_exp, b_exp;
                logic [6:0] a_frac, b_frac;
                logic       a_zero, b_zero, a_max, b_max, neg, inf;

                assign used                 = bf_used_q[R / 2][V][BH][D];
                assign {a_neg, a_exp[7:1]}  = left_q[R][V][4*BH + 2 + D];
                assign {a_lead, a_frac}     = left_q[R][V][4*BH + D];
                assign a_exp[0]             = left_exp0_q[R][V][BH][D];
                assign {b_neg, b_exp[7:1]}  = right_q[R % 2][V][4*BH + 2 + D];
                assign {b_lead, b_frac}     = right_q[R % 2][V][4*BH + D];
                assign b_exp[0]             = right_exp0_q[R % 2][V][BH][D];

                assign a_zero = {a_lead, a_frac} == '0;
                assign b_zero = {b_lead, b_frac} == '0;
                assign a_max  = a_exp == '1;
                assign b_max  = b_exp == '1;
                assign neg    = a_neg ^ b_neg ^ e2_array_q.neg[0][0][0];

                // A subnormal number has the exponent of the smallest normal one.
                assign exponent[k] = {9{used && !a_zero && !b_zero}}
                    & (9'({a_exp[7:1], a_exp[0] || !a_lead})
                        + 9'({b_exp[7:1], b_exp[0] || !b_lead}));

                // An infinity with a NaN counts as both, and the NaN wins later.
                assign nan[k] = used && ((a_max && a_frac != '0) || (b_max && b_frac != '0)
                    || (a_max && b_zero) || (b_max && a_zero));
                assign inf        = used && (a_max || b_max);
                assign pos_inf[k] = inf && !neg;
                assign neg_inf[k] = inf && neg;

                assign fp_prod[c][k]   = product[R][V][4*BH + D];
                assign fp_neg_d[c][k]  = neg;
                assign fp_dist_d[c][k] = sat5(fp_prod_max_d[c] - exponent[k]);
            end

            for (genvar k = 0; k < 4; k++) begin : gen_max_2
                assign max_2[k] = max9(exponent[2*k], exponent[2*k + 1]);
            end
            for (genvar k = 0; k < 2; k++) begin : gen_max_4
                assign max_4[k] = max9(max_2[2*k], max_2[2*k + 1]);
            end
            assign fp_prod_max_d[c] = max9(max_4[0], max_4[1]);
            assign fp_prod_special_d[c] =
                '{nan: nan != '0, pos_inf: pos_inf != '0, neg_inf: neg_inf != '0};
        end

        // ---------------------------------------------------------------------------
        // E3
        // ---------------------------------------------------------------------------
        // Per 64 bits of a cm: the two lanes {c, s, c, s} of an integer instruction, or the 8
        // products of an fp32 channel
        logic [15:0][135:0] e3_prod_d, e3_prod_q;

        for (genvar c = 0; c < 16; c++) begin : gen_e3_prod
            localparam int R = c / 4, V = 2*(c % 4);
            assign e3_prod_d[c] = e2_wr_q.bm ? 136'(fp_prod[c])
                : {lane_c[R][V + 1], lane_s[R][V + 1], lane_c[R][V], lane_s[R][V]};
        end

        always_ff @(posedge clk) begin
            if (e2_go) begin
                e3_prod_q <= e3_prod_d;
                bias_q    <= bias_d;
            end
            if (e2_go_fp) begin
                e3_fp_neg_q          <= fp_neg_d;
                e3_fp_dist_q         <= fp_dist_d;
                e3_fp_prod_max_q     <= fp_prod_max_d;
                e3_fp_prod_special_q <= fp_prod_special_d;
            end
        end

        // VMAC_ACC, VMAC_BYP. Clear, then shift, then negate. The negation is an inversion here
        // and a carry in where the value is added.
        logic [1023:0]     e5_res_q;
        logic [15:0][63:0] acc1, acc2;

        for (genvar c = 0; c < 16; c++) begin : gen_acc
            logic [63:0] raw1, raw2;
            assign raw1 = (e3_byp1_q ? e5_res_q[64*c +: 64] : op_i.ac1[64*c +: 64])
                & {64{!e3_acc_q.zero1}};
            assign raw2 = (e3_byp2_q ? e5_res_q[64*c +: 64] : op_i.ac2[64*c +: 64])
                & {64{e3_acc_q.use2}};
            assign acc1[c] = e3_acc_q.shift16
                ? {raw1[47:32], raw1[31:16] & {16{e3_acc_q.is_64}}, raw1[15:0], 16'b0} : raw1;
            assign acc2[c] = raw2;
        end

        // VMAC_INT
        cs_t [15:0] int_sum_d;

        for (genvar c = 0; c < 16; c++) begin : gen_int_sum
            logic [33:0] c1, s1, c0, s0;
            logic [63:0] upper_s, upper_c;
            logic        halves;
            cs_t         add_a, add_b, add_c, add_d;

            assign {c1, s1, c0, s0} = e3_prod_q[c];
            assign halves           = !e3_acc_q.is_64;

            // The lane e = 1 is the upper half, or has the weight 1 or 2^16 in the channel.
            always_comb begin
                if (halves)
                    {upper_s, upper_c} = {s1[31:0], 32'b0, c1[31:0], 32'b0};
                else if (e3_a32_q)
                    {upper_s, upper_c} = {64'(s1) << 16, 64'(c1) << 16};
                else
                    {upper_s, upper_c} = {64'(s1), 64'(c1)};
            end

            assign add_a = add3({30'b0, s0[33:32] & {2{!halves}}, s0[31:0]},
                                {30'b0, c0[33:32] & {2{!halves}}, c0[31:0]},
                                upper_s, halves, 1'b0);
            assign add_b = add3(add_a.s, add_a.c, upper_c, halves, 1'b0);
            assign add_c = add3(add_b.s, add_b.c, bias_q[c % 2], halves, 1'b0);
            assign add_d = add3(add_c.s, add_c.c, acc1[c] ^ {64{e3_acc_q.neg1}},
                                halves, e3_acc_q.neg1);
            assign int_sum_d[c] = add3(add_d.s, add_d.c, acc2[c] ^ {64{e3_acc_q.neg2}},
                                       halves, e3_acc_q.neg2);
        end

        // VMAC_FLOAT, 7.2.3, step 2: the largest exponent of all terms. From here on, exponents
        // have the bias of fp32 and are signed.
        typedef struct packed {
            logic        neg;
            logic [7:0]  exponent;
            logic [23:0] significand;
        } fp_acc_t;

        logic     [NUM_FP-1:0][NUM_PROD-1:0][4:0] fp_shift_d, e4_fp_shift_q;
        logic     [NUM_FP-1:0][9:0]               fp_max_d, e4_fp_max_q;
        fp_acc_t  [NUM_FP-1:0][1:0]               fp_acc_d, e4_fp_acc_q;
        special_t [NUM_FP-1:0]                    fp_special_d, e4_fp_special_q;

        for (genvar c = 0; c < NUM_FP; c++) begin : gen_fp_max
            logic [1:0]      nonzero, nan, pos_inf, neg_inf;
            logic [9:0]      prod_max;
            logic [1:0][9:0] above;  // distance from the products, negative if smaller
            logic            use_acc2, acc_larger;
            logic [4:0]      raise;

            assign prod_max = 10'(e3_fp_prod_max_q[c]) - 10'd127;

            for (genvar i = 0; i < 2; i++) begin : gen_acc_term
                logic [31:0] value;  // from the lower 512 bits only (VMAC_ENV_HIGH)
                logic        neg, lead;
                logic [7:0]  field;
                logic [22:0] frac;

                assign value = i == 0 ? acc1[c / 2][32*(c % 2) +: 32]
                                      : acc2[c / 2][32*(c % 2) +: 32];
                assign neg   = value[31] ^ (i == 0 ? e3_acc_q.neg1 : e3_acc_q.neg2);
                assign field = value[30:23];
                assign frac  = value[22:0];
                assign lead  = field != '0;

                // A subnormal number has the exponent of the smallest normal one.
                assign fp_acc_d[c][i] = '{neg:         neg,
                                          exponent:    {field[7:1], field[0] || !lead},
                                          significand: {lead, frac}};

                assign nonzero[i] = lead || frac != '0;
                assign nan[i]     = field == '1 && frac != '0;
                assign pos_inf[i] = field == '1 && frac == '0 && !neg;
                assign neg_inf[i] = field == '1 && frac == '0 && neg;
                assign above[i]   = 10'(fp_acc_d[c][i].exponent) - prod_max;
            end

            // The larger accumulator, and whether it is at least as large as all products. A
            // zero has no exponent.
            assign use_acc2   = nonzero[1]
                && (!nonzero[0] || fp_acc_d[c][1].exponent > fp_acc_d[c][0].exponent);
            assign acc_larger = nonzero != '0 && !above[use_acc2][9];
            assign fp_max_d[c] = acc_larger ? 10'(fp_acc_d[c][use_acc2].exponent) : prod_max;

            // All products move down if an accumulator has the largest exponent.
            assign raise = sat5(above[use_acc2][8:0]) & {5{acc_larger}};
            for (genvar k = 0; k < NUM_PROD; k++) begin : gen_shift
                assign fp_shift_d[c][k] = sat5(9'(e3_fp_dist_q[c][k]) + 9'(raise));
            end

            // 7.2.3, step 4: infinities of both signs make a NaN.
            always_comb begin
                fp_special_d[c] = e3_fp_prod_special_q[c];
                fp_special_d[c].pos_inf |= pos_inf != '0;
                fp_special_d[c].neg_inf |= neg_inf != '0;
                fp_special_d[c].nan     |= nan != '0
                    || (fp_special_d[c].pos_inf && fp_special_d[c].neg_inf);
            end
        end

        // ---------------------------------------------------------------------------
        // E4
        // ---------------------------------------------------------------------------
        // {c, s} of an integer channel, or the 8 products of an fp32 channel
        logic [15:0][127:0] e4_sum_q;

        always_ff @(posedge clk) begin
            if (e3_go) begin
                for (int c = 0; c < 16; c++)
                    e4_sum_q[c] <= e3_wr_q.bm ? e3_prod_q[c][127:0] : int_sum_d[c];
            end
            if (e3_go_fp) begin
                e4_fp_neg_q     <= e3_fp_neg_q;
                e4_fp_shift_q   <= fp_shift_d;
                e4_fp_max_q     <= fp_max_d;
                e4_fp_acc_q     <= fp_acc_d;
                e4_fp_special_q <= fp_special_d;
            end
        end

        // VMAC_INT: the result, modulo the width of the channel. The carry of the lower half
        // selects one of two sums of the upper half. Without the attribute, synthesis merges
        // them again into one long carry chain. This is also why the sums below are split.
        logic [15:0][63:0] int_res;

        for (genvar c = 0; c < 16; c++) begin : gen_int_res
            cs_t                    sum;
            logic [32:0]            sum_low;
            (* keep *) logic [31:0] sum_high, sum_high_inc;

            assign sum          = e4_sum_q[c];
            assign sum_low      = 33'(sum.s[31:0]) + 33'(sum.c[31:0]);
            assign sum_high     = sum.s[63:32] + sum.c[63:32];
            assign sum_high_inc = sum.s[63:32] + sum.c[63:32] + 32'd1;
            assign int_res[c]   = {e4_is_64_q && sum_low[32] ? sum_high_inc : sum_high,
                                   sum_low[31:0]};
        end

        // VMAC_FLOAT, 7.2.3, step 2. A term in units of 2^-23 of the largest exponent
        typedef struct packed {
            logic [24:0] kept;
            logic        up;    // round up
            logic        lost;  // bits other than 0 were cut off
        } aligned_t;

        function automatic aligned_t align(input logic [24:0] x, input logic [4:0] shift);
            logic [25:0] shifted;  // with the highest bit that is cut off
            logic        sticky;
            shifted = {x, 1'b0};
            sticky  = 1'b0;
            for (int b = 4; b >= 0; b--) begin
                if (shift[b]) begin
                    sticky  |= (shifted & ((26'd1 << (1 << b)) - 26'd1)) != '0;
                    shifted = shifted >> (1 << b);
                end
            end
            align.kept = shifted[25:1];
            align.up   = shifted[0] && (sticky || shifted[1]);
            align.lost = shifted[0] || sticky;
        endfunction

        // The state of an fp32 channel between the sum and the rounding
        typedef struct packed {
            special_t    special;
            logic        lost;
            logic [9:0]  exponent;  // of the sum if it has its leading 1 in bit 28, signed
            logic [29:0] sum;       // signed, in units of 2^-23 of the largest exponent
        } fp_sum_t;

        fp_sum_t [NUM_FP-1:0] fp_sum;

        for (genvar c = 0; c < NUM_FP; c++) begin : gen_fp_sum
            localparam int NUM_TERMS = NUM_PROD + 2;
            localparam logic [63:0] SIGNS = 64'(-NUM_TERMS) << 25;
            logic [NUM_TERMS-1:0][63:0] x;
            logic [NUM_TERMS-1:0]       y, lost;
            cs_t                        add_a, add_b, add_c, add_d, add_e, add_f, add_g, add_h, sum;
            logic [15:0]                sum_low;
            (* keep *) logic [14:0]     sum_high, sum_high_inc;
            logic                       unused_sum;

            for (genvar k = 0; k < NUM_TERMS; k++) begin : gen_term
                aligned_t term;
                logic     neg;

                if (k < NUM_PROD) begin : gen_prod
                    // A product has 14 bits below the point.
                    assign term = align({e4_sum_q[c][16*k +: 16], 9'b0}, e4_fp_shift_q[c][k]);
                    assign neg  = e4_fp_neg_q[c][k];
                end else begin : gen_acc
                    logic [9:0] distance;
                    assign distance = e4_fp_max_q[c] - 10'(e4_fp_acc_q[c][k - NUM_PROD].exponent);
                    assign term = align({1'b0, e4_fp_acc_q[c][k - NUM_PROD].significand},
                                        sat5(distance[8:0]));
                    assign neg  = e4_fp_acc_q[c][k - NUM_PROD].neg;

                    logic unused_distance;
                    assign unused_distance = distance[9];
                end

                // -(kept + up) = ~kept + !up. The term is x + y - 2^25: the sign is inverted
                // and has a positive weight, so that no term needs a sign extension.
                assign x[k]    = 64'({!neg, term.kept ^ {25{neg}}});
                assign y[k]    = term.up ^ neg;
                assign lost[k] = term.lost;
            end

            // The accumulators come last, as their distance is not known before E4. There are
            // nine carry inputs for ten y, and the lowest bit of SIGNS takes the other one.
            assign add_a = add3(x[0], x[1], x[2], 1'b0, y[0]);
            assign add_b = add3(x[3], x[4], x[5], 1'b0, y[1]);
            assign add_c = add3(add_a.s, add_a.c, add_b.s, 1'b0, y[2]);
            assign add_d = add3(add_b.c, x[6], x[7], 1'b0, y[3]);
            assign add_e = add3(add_c.s, add_c.c, add_d.s, 1'b0, y[4]);
            assign add_f = add3(add_d.c, x[8], x[9], 1'b0, y[5]);
            assign add_g = add3(add_e.s, add_e.c, add_f.s, 1'b0, y[6]);
            assign add_h = add3(add_g.s, add_g.c, add_f.c, 1'b0, y[7]);
            assign sum   = add3(add_h.s, add_h.c, SIGNS | 64'(y[8]), 1'b0, y[9]);

            assign sum_low      = 16'(sum.s[14:0]) + 16'(sum.c[14:0]);
            assign sum_high     = sum.s[29:15] + sum.c[29:15];
            assign sum_high_inc = sum.s[29:15] + sum.c[29:15] + 15'd1;
            assign unused_sum   = ^{sum.s[63:30], sum.c[63:30]};

            assign fp_sum[c] = '{special:  e4_fp_special_q[c],
                                 lost:     lost != '0,
                                 exponent: e4_fp_max_q[c] + 10'd5,
                                 sum:      {sum_low[15] ? sum_high_inc : sum_high, sum_low[14:0]}};
        end

        // ---------------------------------------------------------------------------
        // E5
        // ---------------------------------------------------------------------------
        // The result of an integer instruction or a move, or the sums of fp32 channels
        always_ff @(posedge clk) begin
            if (e4_go) begin
                for (int c = 0; c < 16; c++)
                    e5_res_q[64*c +: 64] <= e4_wr_q.bm ? 64'(fp_sum[c]) : int_res[c];
            end
        end

        // VMAC_FLOAT, 7.2.3, steps 3 to 5
        logic [NUM_FP-1:0][31:0] fp_res_d, fp_res_q;
        logic [NUM_FP-1:0][4:0]  fp_flags;  // Huge, Tiny, Invalid, Inf, Zero

        for (genvar c = 0; c < NUM_FP; c++) begin : gen_fp_res
            fp_sum_t                in;
            logic                   neg, is_zero, up, carry, too_large, too_small;
            logic [28:0]            norm;
            logic [4:0]             zeros;
            logic [22:0]            frac;
            logic [11:0]            frac_low;
            (* keep *) logic [11:0] frac_high_inc;
            logic [10:0]            exponent;  // before the rounding, signed
            logic [7:0]             field;

            assign in      = e5_res_q[64*c +: $bits(fp_sum_t)];
            assign neg     = in.sum[29];
            assign is_zero = in.sum == '0;

            // The magnitude is below 36 * 2^23. That of a negative sum is ~sum + 1, and here
            // ~sum is shifted with ones from the right: the missing 1 is always at bit 0. If
            // it makes ~sum one bit longer, norm is all ones and the rounding corrects it.
            always_comb begin
                norm = in.sum[28:0] ^ {29{neg}};
                for (int b = 4; b >= 0; b--) begin
                    zeros[b] = (norm >> (29 - (1 << b))) == '0;
                    if (zeros[b])
                        norm = (norm << (1 << b)) | ({29{neg}} & 29'((1 << (1 << b)) - 1));
                end
            end

            // Round half to even. 16 is one half, and norm[4:0] + 1 counts if neg.
            assign up = neg ? norm[4:0] >= 5'd16 || (norm[4:0] == 5'd15 && norm[5])
                            : norm[4:0] > 5'd16 || (norm[4:0] == 5'd16 && norm[5]);

            assign frac_low      = 12'(norm[15:5]) + 12'(up);
            assign frac_high_inc = 12'(norm[27:16]) + 12'd1;
            assign frac          = {frac_low[11] ? frac_high_inc : norm[27:16], frac_low[10:0]};

            // The fraction of a number that the rounding carries over is 0.
            assign carry     = up && norm[27:5] == '1;
            assign exponent  = 11'(signed'(in.exponent)) - 11'(zeros);
            assign field     = exponent[7:0] + 8'(carry);
            assign too_small = exponent[10] || (exponent == '0 && !carry);
            assign too_large = !exponent[10]
                && (exponent >= 11'd255 || (exponent == 11'd254 && carry));

            always_comb begin
                if (in.special.nan) begin
                    fp_res_d[c] = {neg, 8'hFF, 23'd1};
                    if (!is_zero && !too_small && !too_large)
                        fp_res_d[c][22:0] |= frac;
                    fp_flags[c] = 5'h04;
                end else if (in.special.pos_inf || in.special.neg_inf) begin
                    fp_res_d[c] = {in.special.neg_inf, 8'hFF, 23'd0};
                    fp_flags[c] = 5'h02;
                end else if (is_zero) begin
                    fp_res_d[c] = '0;
                    fp_flags[c] = in.lost ? 5'h09 : 5'h01;
                end else if (too_large) begin
                    fp_res_d[c] = {neg, 8'hFF, 23'd0};
                    fp_flags[c] = 5'h12;
                end else if (too_small) begin
                    fp_res_d[c] = {neg, 31'd0};
                    fp_flags[c] = 5'h09;
                end else begin
                    fp_res_d[c] = {neg, field, frac};
                    fp_flags[c] = 5'h00;
                end
            end
        end

        always_comb begin
            e6_flags_d = '0;
            for (int c = 0; c < NUM_FP; c++)
                e6_flags_d |= fp_flags[c];
        end

        always_ff @(posedge clk) begin
            if (e5_go_fp) begin
                fp_res_q   <= fp_res_d;
                e6_flags_q <= e6_flags_d;
            end
        end

        // ---------------------------------------------------------------------------
        // Outputs
        // ---------------------------------------------------------------------------
        // VMAC_WR, VMAC_YOUNG: the write in E5 wins.
        always_comb begin
            vwr_o          = '0;
            vwr_o.we       = e5_wr_q.cm || e6_wr_q.bm;
            vwr_o.sel.file = vwr_o.we ? CT_VF_CM : CT_VF_X;
            if (e5_wr_q.cm) begin
                vwr_o.stg      = 4'd5;
                vwr_o.sel.idx  = e5_wr_q.idx;
                vwr_o.sel.mask = 4'b1111;
                vwr_o.data     = e5_res_q;
            end else if (e6_wr_q.bm) begin
                vwr_o.stg      = 4'd6;
                vwr_o.sel.idx  = e6_wr_q.idx;
                vwr_o.sel.mask = e6_wr_q.hi ? 4'b1100 : 4'b0011;
                vwr_o.data     = 1024'(fp_res_q);
            end
        end

        // VMAC_FP_FLAG
        always_comb begin
            flag_o    = '0;
            flag_o.fp = e7_flags_q & cr_i.fp_mask;
        end

        // The other slots and operands, the sequence number, the other control registers, the
        // number of conf and its reserved bits have no use here. A write of a cm ends in E5.
        logic unused_inputs;
        assign unused_inputs = ^{pipe_i.seq, t2_i.lda_v, t2_i.ldb_v, t2_i.st_v, t2_i.mv_v,
                                 t2_i.lda, t2_i.ldb, t2_i.st, t2_i.mv, t2_i.vec[25:21], op_i.rs,
                                 op_i.ru, op_i.rq, op_i.mva, op_i.mvb, cr_i.f2f_mask,
                                 cr_i.f2i_mask, cr_i.srs_sign, cr_i.ups_sign, cr_i.pack_sign,
                                 cr_i.unpack_sign, cr_i.vadd_sign, cr_i.scd_en, cr_i.mcd_en,
                                 cr_i.rnd, cr_i.sat, conf.reserved_hi, conf.reserved_lo,
                                 e6_wr_q.cm};
    end
endmodule
