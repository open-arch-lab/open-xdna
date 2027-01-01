// Narrowing shift: accumulator channels of 32 or 64 bits become integers of 8, 16
// or 32 bits, shifted by a common amount, rounded and optionally saturated. The
// behavior is specified in docs/spec/ct/ct_srs.md. Rule names from that document
// mark the code that implements them.
//
// The source is divided into 64-bit slots. A slot holds one 64-bit channel or two
// 32-bit channels and gives 32 result bits in two halves of 16. Each half has its
// own shifter: a 64-bit channel uses the two as the halves of its quotient, a
// 32-bit channel uses one of them.
//   Stage 1: shift. Only the 16 quotient bits of each half and a summary of the
//            bits on both sides of them are registered, not the source.
//   Stage 2: round, find overflows, saturate.
//   Stage 3: of_o. Pack the results.
//   Stage 4: res_o.
module ct_srs import ct_pkg::*; #(
    parameter int SRC_W = 1024,
    parameter int RES_W = 512
) (
    input logic clk,
    input logic en_i,
    input ct_srs_e mode_i,
    input logic sign_i,
    input logic [1:0] sat_i,
    input logic [3:0] rnd_i,
    input logic [5:0] sh_i,
    input logic [SRC_W-1:0] src_i,
    output logic of_o,
    output logic [RES_W-1:0] res_o
);
    if (SRC_W != 512 && SRC_W != 1024) begin : gen_invalid_src_w
        $fatal(1, "SRC_W must be one of 512, 1024");
    end
    if (RES_W != 256 && RES_W != 512) begin : gen_invalid_res_w
        $fatal(1, "RES_W must be one of 256, 512");
    end
    if (!(SRC_W == 2 * RES_W)) begin : gen_invalid_set_0
        $fatal(1, "parameters must satisfy SRC_W == 2 * RES_W");
    end

    localparam int unsigned NUM_SLOTS = SRC_W / 64;

    typedef struct packed {
        ct_srs_e    mode;
        logic       sign;
        logic [1:0] sat;
        logic [3:0] rnd;
    } ctrl_t;

    // One half of a slot after the shift. In a 64-bit channel, above and sticky each
    // cover the source bits of their own half, and guard is used in the low half only.
    typedef struct packed {
        logic        neg;    // sign of the channel
        logic        above;  // a bit above the result differs from the sign
        logic [15:0] quo;
        logic        guard;  // the bit below the result
        logic        sticky; // a bit below guard is set
    } half_t;

    function automatic logic is_64(input ct_srs_e mode);
        return mode == CT_SRS_64_16 || mode == CT_SRS_64_32;
    endfunction

    // ---------------------------------------------------------------------------
    // Stage 1: shift
    // ---------------------------------------------------------------------------
    ctrl_t                      s2_ctrl_q;
    half_t [NUM_SLOTS-1:0][1:0] s2_half_d, s2_half_q;

    logic        s1_is_64;
    logic  [5:0] sh_right;
    logic  [6:0] sh_lo, sh_hi, above_from;
    logic [63:0] above_mask, sticky_mask;

    assign s1_is_64 = is_64(mode_i);

    // SRS_SHIFT: y is 16 * v shifted right by sh + 4 modulo 64. So the encodings 60
    // to 63 of a left shift become right shifts by 0 to 3, which drop only zeros.
    assign sh_right = sh_i + 6'd4;

    // The high half starts 16 bits above the low one in a 64-bit channel. The second
    // 32-bit channel starts 32 bits above the first one.
    assign sh_lo = {1'b0, sh_right};
    assign sh_hi = sh_lo + (s1_is_64 ? 7'd16 : 7'd32);

    // Bit j of a channel moves to bit j + 4 - sh_right of the quotient. The bits from T
    // on are above the result. Bit -1 is guard, and the bits from -2 down are sticky.
    always_comb begin
        unique case (mode_i)
            CT_SRS_32_8:  above_from = sh_lo + 7'd8;
            CT_SRS_64_16: above_from = sh_lo + 7'd16;
            CT_SRS_32_16: above_from = sh_lo + 7'd16;
            CT_SRS_64_32: above_from = sh_lo + 7'd32;
        endcase
    end

    for (genvar b = 0; b < 64; b++) begin : gen_mask
        logic [6:0] j;
        assign j              = s1_is_64 ? 7'(b) : 7'(b % 32);
        assign above_mask[b]  = j + 7'd4 >= above_from;
        assign sticky_mask[b] = j + 7'd6 <= sh_lo;
    end

    // Quotient bits and guard of one half. The coarse steps come first because then
    // the fine ones only have to produce a few bits.
    function automatic logic [16:0] shift_half(
        input logic signed [68:0] wide, input logic [6:0] sh
    );
        logic signed [68:0] shifted;
        shifted = wide;
        for (int b = 6; b >= 0; b--) begin
            if (sh[b])
                shifted = shifted >>> (1 << b);
        end
        return shifted[16:0];
    endfunction

    for (genvar k = 0; k < NUM_SLOTS; k++) begin : gen_shift
        logic [31:0] src_lo, src_hi;
        logic        neg_lo, neg_hi;
        logic [31:0] diff_lo, diff_hi;
        logic [68:0] wide_lo, wide_hi;

        // SRS_LANE: a channel is always signed.
        assign {src_hi, src_lo} = src_i[64*k +: 64];
        assign neg_hi = src_hi[31];
        assign neg_lo = s1_is_64 ? src_hi[31] : src_lo[31];

        // 16 * v, with one more 0 below it that becomes guard. The second 32-bit channel
        // is in bits 68 to 37 and needs the same five 0s below it, in place of the top
        // bits of the first one.
        assign wide_lo = {s1_is_64 ? src_hi : {32{neg_lo}}, src_lo, 5'b0};
        assign wide_hi = {src_hi, {5{s1_is_64}} & src_lo[31:27], src_lo[26:0], 5'b0};

        assign {s2_half_d[k][0].quo, s2_half_d[k][0].guard} = shift_half(wide_lo, sh_lo);
        assign {s2_half_d[k][1].quo, s2_half_d[k][1].guard} = shift_half(wide_hi, sh_hi);

        assign diff_lo = src_lo ^ {32{neg_lo}};
        assign diff_hi = src_hi ^ {32{neg_hi}};

        assign s2_half_d[k][0].neg    = neg_lo;
        assign s2_half_d[k][1].neg    = neg_hi;
        assign s2_half_d[k][0].above  = (diff_lo & above_mask[31:0]) != '0;
        assign s2_half_d[k][1].above  = (diff_hi & above_mask[63:32]) != '0;
        assign s2_half_d[k][0].sticky = (src_lo & sticky_mask[31:0]) != '0;
        assign s2_half_d[k][1].sticky = (src_hi & sticky_mask[63:32]) != '0;
    end

    // ---------------------------------------------------------------------------
    // Stage 2: round, find overflows, saturate
    // ---------------------------------------------------------------------------
    ct_srs_e                    s3_mode_q;
    logic [NUM_SLOTS-1:0][31:0] s3_res_d, s3_res_q;
    logic                       s3_of_d, s3_of_q;

    logic                 s2_is_64, s2_is_8;
    logic                 clip_en, symmetric;
    logic          [31:0] sign_bits, lsb_bits;
    logic [NUM_SLOTS-1:0] slot_of;

    assign s2_is_64 = is_64(s2_ctrl_q.mode);
    assign s2_is_8  = s2_ctrl_q.mode == CT_SRS_32_8;

    // crSat: bit 0 enables saturation. Only the value 3 sets bit 1 (the value 2 is
    // undefined), and it raises the lower limit of a signed target by 1.
    assign clip_en   = s2_ctrl_q.sat[0];
    assign symmetric = s2_ctrl_q.sign && s2_ctrl_q.sat[1];

    // SRS_RANGE: the sign bit and the lowest bit of each element in a slot. Bits above
    // an 8-bit element are dropped when the results are packed.
    always_comb begin
        unique case (s2_ctrl_q.mode)
            CT_SRS_32_8:  {sign_bits, lsb_bits} = {32'h0080_0080, 32'h0001_0001};
            CT_SRS_64_16: {sign_bits, lsb_bits} = {32'h0000_8000, 32'h0000_0001};
            CT_SRS_32_16: {sign_bits, lsb_bits} = {32'h8000_8000, 32'h0001_0001};
            CT_SRS_64_32: {sign_bits, lsb_bits} = {32'h8000_0000, 32'h0000_0001};
        endcase
    end

    // SRS_SHIFT: crRnd of the instruction set manual, section 2.5.2. The quotient is
    // rounded down, so every mode only decides whether to add 1.
    function automatic logic round_up(
        input logic [3:0] rnd,
        input logic neg, input logic odd, input logic guard, input logic sticky
    );
        logic inexact, above_half, from_half;
        inexact    = guard || sticky;
        above_half = guard && sticky;
        from_half  = guard;
        case (rnd)
            4'd0:    return 1'b0;                              // rnd_floor
            4'd1:    return inexact;                           // rnd_ceil
            4'd2:    return neg && inexact;                    // rnd_sym_floor
            4'd3:    return !neg && inexact;                   // rnd_sym_ceil
            4'd8:    return above_half;                        // rnd_neg_inf
            4'd9:    return from_half;                         // rnd_pos_inf
            4'd10:   return neg ? from_half : above_half;      // rnd_sym_zero
            4'd11:   return neg ? above_half : from_half;      // rnd_sym_inf
            4'd12:   return odd ? from_half : above_half;      // rnd_conv_even
            4'd13:   return odd ? above_half : from_half;      // rnd_conv_odd
            default: return 1'b0;
        endcase
    endfunction

    for (genvar k = 0; k < NUM_SLOTS; k++) begin : gen_round
        half_t       lo, hi;
        logic        up_lo, up_hi;
        logic  [3:0] carry;
        logic [31:0] y, limit;
        logic  [1:0] above, end_carry, end_msb, rest_zero, out_of_range, clip;

        assign lo = s2_half_q[k][0];
        assign hi = s2_half_q[k][1];

        assign up_lo = round_up(s2_ctrl_q.rnd, lo.neg, lo.quo[0], lo.guard,
            lo.sticky || (s2_is_64 && hi.sticky));
        assign up_hi = round_up(s2_ctrl_q.rnd, hi.neg, hi.quo[0], hi.guard, hi.sticky);

        // SRS_SHIFT: the low bits of y. The carry leaves every byte on its own because
        // an 8-bit element ends after the first byte of its half.
        always_comb begin
            {carry[0], y[7:0]}   = {1'b0, lo.quo[7:0]} + 9'(up_lo);
            {carry[1], y[15:8]}  = {1'b0, lo.quo[15:8]} + 9'(carry[0]);
            {carry[2], y[23:16]} = {1'b0, hi.quo[7:0]} + 9'(s2_is_64 ? carry[1] : up_hi);
            {carry[3], y[31:24]} = {1'b0, hi.quo[15:8]} + 9'(carry[2]);
        end

        // The element that ends in each half: the carry out of it, its top bit, and
        // whether all its other bits are 0
        assign above        = s2_is_64 ? {2{hi.above || lo.above}} : {hi.above, lo.above};
        assign end_carry    = s2_is_8 ? {carry[2], carry[0]} : {carry[3], carry[1]};
        assign end_msb      = s2_is_8 ? {y[23], y[7]} : {y[31], y[15]};
        assign rest_zero[0] = y[6:0] == '0 && (s2_is_8 || y[14:7] == '0);
        assign rest_zero[1] = y[22:16] == '0 && (s2_is_8 || y[30:23] == '0)
            && (!s2_is_64 || y[15:0] == '0);

        // SRS_OF. When above is 0, all quotient bits from T on equal the sign, so the
        // carry and the top bit decide. A carry out of a negative quotient gives y = 0.
        // A negative source of an unsigned target overflows whatever y is.
        for (genvar h = 0; h < 2; h++) begin : gen_range
            logic neg;
            assign neg = s2_half_q[k][h].neg;
            always_comb begin
                if (s2_ctrl_q.sign)
                    out_of_range[h] = above[h] || (end_carry[h] || end_msb[h]) != neg
                        || (symmetric && neg && end_msb[h] && rest_zero[h]);
                else
                    out_of_range[h] = above[h] || end_carry[h] || neg;
            end
        end

        // A 64-bit channel has one element, which ends in the low half if it has 16
        // bits and in the high half if it has 32.
        assign clip[0] = s2_ctrl_q.mode == CT_SRS_64_32 ? out_of_range[1] : out_of_range[0];
        assign clip[1] = s2_ctrl_q.mode == CT_SRS_64_16 ? out_of_range[0] : out_of_range[1];
        assign slot_of[k] = clip != '0;

        // SRS_RANGE: the limit on the side of the sign. A signed limit is the unsigned
        // one with the sign bit inverted.
        assign limit = ({{16{!hi.neg}}, {16{!lo.neg}}} ^ (sign_bits & {32{s2_ctrl_q.sign}}))
            | (lsb_bits & {32{symmetric}});

        // SRS_SAT
        assign s3_res_d[k][15:0]  = clip_en && clip[0] ? limit[15:0] : y[15:0];
        assign s3_res_d[k][31:16] = clip_en && clip[1] ? limit[31:16] : y[31:16];
    end

    // SRS_OF: at least one channel
    assign s3_of_d = slot_of != '0;

    // ---------------------------------------------------------------------------
    // Stage 3: pack
    // ---------------------------------------------------------------------------
    logic [RES_W-1:0] s4_res_d, s4_res_q;

    // SRS_LANE: the modes that narrow four times fill only the lower half of the result.
    always_comb begin
        s4_res_d = '0;
        unique case (s3_mode_q)
            CT_SRS_32_8: begin
                for (int unsigned k = 0; k < NUM_SLOTS; k++)
                    s4_res_d[16*k +: 16] = {s3_res_q[k][23:16], s3_res_q[k][7:0]};
            end
            CT_SRS_64_16: begin
                for (int unsigned k = 0; k < NUM_SLOTS; k++)
                    s4_res_d[16*k +: 16] = s3_res_q[k][15:0];
            end
            CT_SRS_32_16, CT_SRS_64_32: s4_res_d = s3_res_q;
        endcase
    end

    // SRS_STEP. There is no reset: three cycles with en_i replace the contents.
    always_ff @(posedge clk) begin
        if (en_i) begin
            s2_ctrl_q <= '{mode: mode_i, sign: sign_i, sat: sat_i, rnd: rnd_i};
            s2_half_q <= s2_half_d;
            s3_mode_q <= s2_ctrl_q.mode;
            s3_res_q  <= s3_res_d;
            s3_of_q   <= s3_of_d;
            s4_res_q  <= s4_res_d;
        end
    end

    // SRS_OUT
    assign of_o  = s3_of_q;
    assign res_o = s4_res_q;
endmodule
