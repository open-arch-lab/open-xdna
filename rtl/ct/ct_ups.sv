// Upshift: integers of 8, 16 or 32 bits become accumulator channels of 32 or 64
// bits, shifted left by a common amount and optionally saturated. The behavior is
// specified in docs/spec/ct/ct_ups.md. Rule names from that document mark the code
// that implements them.
//
// The result is built from 64-bit slots. A slot holds one 64-bit channel or two
// 32-bit channels, which share one shifter. The overflow is decided from the source
// and the shift amount, in parallel with the shift.
module ct_ups import ct_pkg::*; #(
    parameter int SRC_W = 512
) (
    input ct_ups_e mode_i,
    input logic sign_i,
    input logic sat_i,
    input logic [5:0] sh_i,
    input logic [SRC_W-1:0] src_i,
    output logic [1023:0] res_o,
    output logic of_o
);
    if (SRC_W != 256 && SRC_W != 512) begin : gen_invalid_src_w
        $fatal(1, "SRC_W must be one of 256, 512");
    end

    localparam int unsigned NUM_SLOTS = 16;

    // UPS_LANE: a channel without a source element gets the element 0, which gives
    // the result 0 and never overflows.
    logic [511:0] src;
    assign src = 512'(src_i);

    logic is_64;
    assign is_64 = mode_i == CT_UPS_16_64 || mode_i == CT_UPS_32_64;

    // UPS_OF: v * 2^sh fits into W bits if and only if the bits of v from W-1-sh
    // upwards all equal its sign. checked[j] is set when bit j is one of them, which
    // is sh >= W-1-j. The limit is 63-j or 31-j, and these differ only in bit 5. An
    // element has at most 32 bits, so the bits above always equal the sign.
    logic [31:0] checked;
    for (genvar j = 0; j < 32; j++) begin : gen_checked
        assign checked[j] = sh_i >= {is_64, 5'(31 - j)};
    end

    // From sh = W on, every bit of v is checked. That finds all values but v = -1,
    // whose bits are all equal although it does not fit. Only W = 32 gets here.
    logic sh_ge_width;
    assign sh_ge_width = !is_64 && sh_i[5];

    logic [NUM_SLOTS-1:0] slot_of;

    for (genvar k = 0; k < NUM_SLOTS; k++) begin : gen_slot
        logic [15:0] half;
        logic [31:0] word;
        logic        neg_lo, neg_hi;
        logic [31:0] ext_lo, ext_hi;
        logic        of_lo, of_hi;
        logic [31:0] shl_lo, shl_hi;
        logic        clip_lo, clip_hi;

        // UPS_LANE: the source bits of this slot, 16 for the modes that widen four
        // times and 32 for the modes that widen twice.
        assign half = src[16*k +: 16];
        assign word = src[32*k +: 32];

        // Sign of the channel in each half, 0 for unsigned elements. Both halves of a
        // 64-bit channel have the same sign.
        always_comb begin
            unique case (mode_i)
                CT_UPS_8_32:  {neg_hi, neg_lo} = {2{sign_i}} & {half[15], half[7]};
                CT_UPS_16_64: {neg_hi, neg_lo} = {2{sign_i & half[15]}};
                CT_UPS_16_32: {neg_hi, neg_lo} = {2{sign_i}} & {word[31], word[15]};
                CT_UPS_32_64: {neg_hi, neg_lo} = {2{sign_i & word[31]}};
            endcase
        end

        // UPS_SHIFT: v extended to the width of the channel
        always_comb begin
            ext_lo = {32{neg_lo}};
            ext_hi = {32{neg_hi}};
            unique case (mode_i)
                CT_UPS_8_32:  {ext_hi[7:0], ext_lo[7:0]} = half;
                CT_UPS_16_64: ext_lo[15:0] = half;
                CT_UPS_16_32: {ext_hi[15:0], ext_lo[15:0]} = word;
                CT_UPS_32_64: ext_lo = word;
            endcase
        end

        // UPS_SHIFT: the low W bits of the exact result. Only a 64-bit channel moves
        // bits from the low half into the high half.
        always_comb begin
            shl_lo = ext_lo;
            shl_hi = ext_hi;
            if (sh_i[5]) begin
                shl_hi = is_64 ? shl_lo : '0;
                shl_lo = '0;
            end
            for (int unsigned b = 0; b < 5; b++) begin
                if (sh_i[b]) begin
                    shl_hi = (shl_hi << (1 << b)) | (is_64 ? shl_lo >> (32 - (1 << b)) : '0);
                    shl_lo = shl_lo << (1 << b);
                end
            end
        end

        // UPS_OF: the upper half of a 64-bit channel is all sign and never reports an
        // overflow. An element in the upper half has at most 16 bits.
        assign of_lo = ((ext_lo ^ {32{neg_lo}}) & checked) != '0 || (neg_lo && sh_ge_width);
        assign of_hi = ((ext_hi[15:0] ^ {16{neg_hi}}) & checked[15:0]) != '0
            || (neg_hi && sh_ge_width);
        assign slot_of[k] = of_lo || of_hi;

        // UPS_SAT: the limit is the sign followed by its complement in all other bits.
        // Bit 31 is the sign of a 32-bit channel and an ordinary bit of a 64-bit one.
        assign clip_lo = sat_i && of_lo;
        assign clip_hi = sat_i && (is_64 ? of_lo : of_hi);
        assign res_o[64*k +: 32] = clip_lo ? {neg_lo ^ is_64, {31{!neg_lo}}} : shl_lo;
        assign res_o[64*k + 32 +: 32] = clip_hi ? {neg_hi, {31{!neg_hi}}} : shl_hi;
    end

    // UPS_OF
    assign of_o = slot_of != '0;
endmodule
