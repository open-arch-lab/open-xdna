// Format conversions of the load and store slots: vsrs, vpack, vconv.bf16.fp32, vfloor
// and their vst forms in the st slot, vlda.ups and vlda.conv in the lda slot. The behavior
// is specified in docs/spec/ct/ct_vcvt.md and docs/spec/ct/pipeline.md. Rule names from
// these documents mark the code that implements them. A section number behind an encoding
// is the section of the instruction set manual that defines it.
//
// st slot:
//   E1:       pack, vconv and vfloor run completely, so their result leaves a register
//             in E2. ct_srs takes its source.
//   E2:       write of vpack, vconv and vfloor.
//   E3, E4:   overflow and result of ct_srs. Write of vsrs. cv4_o.
//   E5, E6:   the result of ct_srs waits for cv6_o.
// lda slot:
//   E1 to E6: the instruction waits for its data.
//   E7:       vlda.conv only rearranges the data and writes it in the same cycle.
//   E8:       ct_ups.
//   E9:       write of vlda.ups.
module ct_vcvt import ct_pkg::*; #(
    parameter int TIER2 = 1
) (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_t2_t t2_i,
    input ct_vop_t op_i,
    input logic [5:0] s1_i,
    input logic [5:0] s7_i,
    input ct_cr_t cr_i,
    input logic [255:0] raw_a_i,
    output logic [255:0] cv4_o,
    output logic [255:0] cv6_o,
    output ct_vwr_t vwr_a_o,
    output ct_vwr_t vwr_u_o,
    output ct_t2flag_t flag_o
);
    if (TIER2 != 0 && TIER2 != 1) begin : gen_invalid_tier2
        $fatal(1, "TIER2 must be one of 0, 1");
    end

    if (TIER2 == 0) begin : gen_off
        // VCVT_OFF
        assign cv4_o   = '0;
        assign cv6_o   = '0;
        assign vwr_a_o = '0;
        assign vwr_u_o = '0;
        assign flag_o  = '0;

        logic unused_inputs;
        assign unused_inputs = ^{clk, rst_n, pipe_i, t2_i, op_i, s1_i, s7_i, cr_i, raw_a_i};
    end else begin : gen_vcvt
        // Flags of a floating-point conversion, in the bit order of 2.5.1
        typedef struct packed {
            logic is_huge;
            logic is_tiny;
            logic is_invalid;
            logic is_infinity;
            logic is_zero;
        } fp_flags_t;

        // What an instruction of the st slot needs besides its operation
        typedef struct packed {
            logic     to_reg;  // the result goes to a register, not to ct_lsu
            logic     sgn;
            logic     sz;      // md of vsrs, sz of vpack: the wider elements
            logic     src_bm;  // vsrs: the source is a bm
            logic     halves;  // vsrs: the target has half the width of the source
            ct_vsel_t dst;     // the register, if there is one
        } st_ctl_t;

        // What an instruction of the lda slot needs besides its operation
        typedef struct packed {
            logic     sgn;
            logic     md;
            logic     to_cm;
            ct_vsel_t dst;
        } lda_ctl_t;

        // ---------------------------------------------------------------------------
        // D: decode
        // ---------------------------------------------------------------------------
        logic [20:0] st, lda;
        logic        st_v, lda_v;
        logic        st_ag;
        logic        vsrs_w, vsrs_x, vst_srs, vpack, vst_pack, vconv, vst_conv, vfloor;
        logic        vlda_ups_bm, vlda_ups_cm, vlda_conv;
        st_ctl_t     d_st_ctl;
        lda_ctl_t    d_lda_ctl;

        assign st    = t2_i.st;
        assign lda   = t2_i.lda;
        assign st_v  = pipe_i.iss && t2_i.st_v;   // PIPE_CTL
        assign lda_v = pipe_i.iss && t2_i.lda_v;  // PIPE_CTL

        // VCVT_DECODE. No addressing mode of ag_nospill ends in 111 (5.1.1). That separates
        // the store forms of vsrs and vpack from the ones that write a register.
        assign st_ag = st[14:12] != 3'b111;

        // vsrs $w, $cm or $bm                          6.4.1
        assign vsrs_w   = st ==? {5'b?, 4'b0111, 2'b?, 1'b?, 1'b?, 6'b?, 2'b10} &&
                          st[3:2] != 2'b10;
        // vsrs $x, $cm                                 6.4.1
        assign vsrs_x   = st ==? {4'b?, 5'b01111, 2'b?, 1'b?, 1'b?, 4'b?, 4'b0010};
        // vst.srs $cm or $bm, ag_nospill               5.6.1
        assign vst_srs  = st ==? {9'b?, 2'b?, 1'b?, 1'b?, 6'b?, 2'b10} && st[3:2] != 2'b10 && st_ag;
        // vpack $w, $x                                 6.4.1
        assign vpack    = st ==? {5'b?, 4'b1111, 1'b?, 1'b?, 2'b00, 4'b?, 3'b101, 1'b0};
        // vst.pack $x, ag_nospill                      5.6.1
        assign vst_pack = st ==? {9'b?, 1'b?, 1'b?, 2'b00, 4'b?, 3'b101, 1'b0} && st_ag;
        // vconv.bf16.fp32 $w, $bm                      6.4.1
        assign vconv    = st ==? {5'b?, 8'b00000000, 5'b?, 3'b111};
        // vst.conv.bf16.fp32 $bm, ag_nospill           5.6.1
        assign vst_conv = st ==? {9'b?, 1'b0, 3'b100, 5'b?, 3'b111};
        // vfloor.s32.bf16 $x, $am or $w                6.4.1
        assign vfloor   = st ==? {4'b?, 1'b?, 4'b0000, 2'b?, 2'b00, 6'b?, 2'b01};

        // vlda.ups $bm, ag_nospill                     5.6.1
        assign vlda_ups_bm = lda ==? {9'b?, 2'b?, 1'b?, 1'b?, 5'b?, 3'b100};
        // vlda.ups $cm, ag_nospill                     5.6.1
        assign vlda_ups_cm = lda ==? {9'b?, 2'b?, 1'b?, 1'b1, 4'b?, 1'b?, 3'b000};
        // vlda.conv.fp32.bf16 $bm, ag_nospill          5.6.1
        assign vlda_conv   = lda ==? {9'b?, 1'b0, 3'b010, 5'b?, 3'b000};

        // The number of a w is its x followed by 1 for wh, the number of a bm is its cm
        // followed by 1 for bmh (2.3, 2.4).
        assign d_st_ctl = '{
            to_reg: vsrs_w || vsrs_x || vpack || vconv || vfloor,
            sgn:    vpack || vst_pack ? st[11] : st[8],
            sz:     vpack || vst_pack ? st[10] : st[9],
            src_bm: st[2],
            halves: vsrs_x || st[2],
            dst:    '{file: CT_VF_X,
                      idx:  st[20:17],
                      mask: vsrs_x || vfloor ? 4'b0011 : st[16] ? 4'b0010 : 4'b0001}};

        assign d_lda_ctl = '{
            sgn:   vlda_ups_cm ? lda[3] : lda[8],
            md:    lda[9],
            to_cm: vlda_ups_cm,
            dst:   '{file: CT_VF_CM,
                     idx:  lda[7:4],
                     mask: vlda_ups_cm ? 4'b1111 : lda[3] ? 4'b1100 : 4'b0011}};

        // ---------------------------------------------------------------------------
        // Pipeline registers. X_q[k] belongs to the packet in Ek.
        // ---------------------------------------------------------------------------
        logic            e1_pack_q, e1_conv_q, e1_floor_q;
        logic      [3:1] srs_q;       // vsrs or vst.srs
        logic            e2_wr_q;     // vpack, vconv or vfloor, which write in E2
        st_ctl_t   [4:1] st_ctl_q;
        fp_flags_t       f2i_d, f2i_q;
        logic    [511:0] e2_res_d, e2_res_q;
        logic    [255:0] e3_cv_q, e4_cv_q, e5_srs_q, e6_srs_q;
        logic            e4_wr_q;     // vsrs, which writes in E4

        logic      [9:1] ups_q;
        logic      [7:1] conv_q;
        lda_ctl_t  [9:1] lda_ctl_q;
        logic            e8_sign_q;
        logic      [5:0] e8_sh_q;
        logic    [255:0] e8_src_q;
        logic   [1023:0] e9_res_d, e9_res_q;

        logic            srs_of, ups_of;
        logic    [511:0] srs_res;

        // PIPE_RST, VCVT_RST, PIPE_STEP, PIPE_EMPTY
        always_ff @(posedge clk) begin
            if (!rst_n) begin
                e1_pack_q  <= 1'b0;
                e1_conv_q  <= 1'b0;
                e1_floor_q <= 1'b0;
                srs_q      <= '0;
                e2_wr_q    <= 1'b0;
                e4_wr_q    <= 1'b0;
                f2i_q      <= '0;
                ups_q      <= '0;
                conv_q     <= '0;
            end else if (pipe_i.step) begin
                e1_pack_q  <= st_v && (vpack || vst_pack);
                e1_conv_q  <= st_v && (vconv || vst_conv);
                e1_floor_q <= st_v && vfloor;
                srs_q      <= {srs_q[2:1], st_v && (vsrs_w || vsrs_x || vst_srs)};
                e2_wr_q    <= (e1_pack_q || e1_conv_q || e1_floor_q) && st_ctl_q[1].to_reg;
                e4_wr_q    <= srs_q[3] && st_ctl_q[3].to_reg;
                f2i_q      <= f2i_d;
                ups_q      <= {ups_q[8:1], lda_v && (vlda_ups_bm || vlda_ups_cm)};
                conv_q     <= {conv_q[6:1], lda_v && vlda_conv};
            end
        end

        // Data. It has no effect without the bits above and needs no reset.
        always_ff @(posedge clk) begin
            if (pipe_i.step) begin
                st_ctl_q  <= {st_ctl_q[3:1], d_st_ctl};
                e2_res_q  <= e2_res_d;
                e3_cv_q   <= e2_res_q[255:0];
                e4_cv_q   <= e3_cv_q;
                e5_srs_q  <= srs_res[255:0];
                e6_srs_q  <= e5_srs_q;

                lda_ctl_q <= {lda_ctl_q[8:1], d_lda_ctl};
                // VCVT_UPS: s7_i and crUPSSign are read in E7, crSat in E8.
                e8_sign_q <= lda_ctl_q[7].sgn || cr_i.ups_sign;
                e8_sh_q   <= s7_i;
                e8_src_q  <= raw_a_i;
                e9_res_q  <= e9_res_d;
            end
        end

        // ---------------------------------------------------------------------------
        // st slot, E1 to E4: narrowing shift
        // ---------------------------------------------------------------------------
        ct_srs_e srs_mode;

        always_comb begin
            unique case ({st_ctl_q[1].halves, st_ctl_q[1].sz})
                2'b00: srs_mode = CT_SRS_32_8;
                2'b01: srs_mode = CT_SRS_64_16;
                2'b10: srs_mode = CT_SRS_32_16;
                2'b11: srs_mode = CT_SRS_64_32;
            endcase
        end

        // VCVT_SRS. A bm has no channels in the upper half. They become 0, which fits into
        // every target.
        ct_srs #(.SRC_W(1024), .RES_W(512)) u_srs (
            .clk   (clk),
            .en_i  (pipe_i.step),
            .mode_i(srs_mode),
            .sign_i(st_ctl_q[1].sgn || cr_i.srs_sign),
            .sat_i (cr_i.sat),
            .rnd_i (cr_i.rnd),
            .sh_i  (s1_i),
            .src_i ({op_i.rs[1023:512] & {512{!st_ctl_q[1].src_bm}}, op_i.rs[511:0]}),
            .of_o  (srs_of),
            .res_o (srs_res)
        );

        // ---------------------------------------------------------------------------
        // st slot, E1: pack
        // ---------------------------------------------------------------------------
        logic              pack_signed;
        logic [1:0][255:0] pack_res;  // for each sz

        assign pack_signed = st_ctl_q[1].sgn || cr_i.pack_sign;

        // VCVT_PACK. crSat: bit 0 enables saturation. Only the value 3 sets bit 1 (the value
        // 2 is undefined), and it raises the lower limit of a signed target by 1.
        for (genvar z = 0; z < 2; z++) begin : gen_pack
            localparam int unsigned T = 4 << z;
            for (genvar i = 0; i < 256 / T; i++) begin : gen_elem
                logic [T-1:0] hi, lo, limit;
                logic         neg, outside, lowest;

                assign {hi, lo} = op_i.rs[2*T*i +: 2*T];
                assign neg      = pack_signed && hi[T-1];
                assign outside  = hi != {T{neg}} || (pack_signed && lo[T-1] != neg);
                assign lowest   = neg && lo == {1'b1, {(T-1){1'b0}}};
                assign limit    = {neg || !pack_signed, {(T-2){!neg}}, !neg || cr_i.sat[1]};
                assign pack_res[z][T*i +: T] =
                    cr_i.sat[0] && (outside || (cr_i.sat[1] && lowest)) ? limit : lo;
            end
        end

        // ---------------------------------------------------------------------------
        // st slot, E1: fp32 to bf16
        // ---------------------------------------------------------------------------
        logic      [15:0][15:0] bf16_res;
        fp_flags_t [15:0]       bf16_flags;

        // crRnd of 2.5.2 for a magnitude: whether the cut off bits increase it. guard is the
        // highest of them, sticky the OR of the others.
        function automatic logic round_away(
            input logic [3:0] rnd,
            input logic neg, input logic odd, input logic guard, input logic sticky
        );
            logic inexact, above_half, from_half;
            inexact    = guard || sticky;
            above_half = guard && sticky;
            from_half  = guard;
            case (rnd)
                4'd0:    return neg && inexact;                // rnd_floor
                4'd1:    return !neg && inexact;               // rnd_ceil
                4'd2:    return 1'b0;                          // rnd_sym_floor
                4'd3:    return inexact;                       // rnd_sym_ceil
                4'd8:    return neg ? from_half : above_half;  // rnd_neg_inf
                4'd9:    return neg ? above_half : from_half;  // rnd_pos_inf
                4'd10:   return above_half;                    // rnd_sym_zero
                4'd11:   return from_half;                     // rnd_sym_inf
                4'd12:   return odd ? from_half : above_half;  // rnd_conv_even
                4'd13:   return odd ? above_half : from_half;  // rnd_conv_odd
                default: return 1'b0;
            endcase
        endfunction

        // VCVT_BF16. Exponent and fraction are rounded as one integer. A carry out of the
        // fraction then gives the next exponent, and infinity after the largest number.
        for (genvar i = 0; i < 16; i++) begin : gen_bf16
            logic        neg, up, is_nan, is_inf, to_inf, to_zero;
            logic [14:0] kept;
            logic [15:0] cut;

            assign {neg, kept, cut} = op_i.rs[32*i +: 32];
            assign up      = round_away(cr_i.rnd, neg, kept[0], cut[15], cut[14:0] != '0);
            assign is_nan  = kept[14:7] == '1 && {kept[6:0], cut} != '0;
            assign is_inf  = kept[14:7] == '1 && {kept[6:0], cut} == '0;
            assign to_inf  = kept == 15'h7F7F && up;
            assign to_zero = kept == '0 && !up;

            // A NaN keeps its upper half, but must not turn into infinity.
            assign bf16_res[i] = is_nan ? {neg, kept[14:1], kept[0] || kept[6:0] == '0}
                                        : {neg, kept + 15'(up)};
            assign bf16_flags[i] = '{is_huge:     to_inf,
                                     is_tiny:     to_zero && cut != '0,
                                     is_invalid:  is_nan,
                                     is_infinity: is_inf || to_inf,
                                     is_zero:     to_zero};
        end

        // ---------------------------------------------------------------------------
        // st slot, E1: bf16 to int32
        // ---------------------------------------------------------------------------
        logic      [15:0][31:0] floor_res;
        fp_flags_t [15:0]       floor_flags;

        // VCVT_FLOOR. The significand m is an integer of 8 bits, so the value is
        // m * 2^(exponent - 134 + s). It is put at the top of 33 bits, as m * 2^24, and
        // shifted right by 158 - exponent - s. m gets its sign before the shift, and the
        // arithmetic shift then rounds down.
        for (genvar i = 0; i < 16; i++) begin : gen_floor
            logic               neg, is_nan, outside, far, to_zero, limit_neg;
            logic         [7:0] exponent, m;
            logic         [6:0] fraction;
            logic signed  [8:0] m_signed, right;
            logic        [31:0] shifted;

            assign {neg, exponent, fraction} = op_i.rs[16*i +: 16];
            // A subnormal number has the weight of exponent 1, but is so small that only its
            // sign matters for every s. Taking exponent 0 as it is gives the same result.
            assign m        = {exponent != '0, fraction};
            assign m_signed = neg ? -signed'({1'b0, m}) : signed'({1'b0, m});
            assign right    = 9'sd158 - signed'({1'b0, exponent}) - 9'(signed'(s1_i));

            // Exponent 255 always gives a negative right, so infinity and NaN are outside.
            // With right = 0 only -128 * 2^24, the lower limit, is inside.
            assign is_nan    = exponent == '1 && fraction != '0;
            assign outside   = right < 0 || (right == 0 && !(neg && fraction == '0));
            assign far       = !right[8] && right[7:5] != '0;
            assign shifted   = 32'(signed'({m_signed, 24'b0}) >>> right[4:0]);
            assign limit_neg = neg && !is_nan;

            always_comb begin
                if (outside)
                    floor_res[i] = {limit_neg, {31{!limit_neg}}};
                else if (far)
                    floor_res[i] = {32{m_signed[8]}};
                else
                    floor_res[i] = shifted;
            end

            // A positive number below 1 is always shifted by 32 or more.
            assign to_zero = far && !m_signed[8];
            assign floor_flags[i] = '{is_huge:     outside && !is_nan,
                                      is_tiny:     to_zero && m != '0,
                                      is_invalid:  is_nan,
                                      is_infinity: 1'b0,
                                      is_zero:     to_zero};
        end

        // ---------------------------------------------------------------------------
        // st slot: results and flags
        // ---------------------------------------------------------------------------
        fp_flags_t bf16_any, floor_any;

        always_comb begin
            if (e1_pack_q)
                e2_res_d = 512'(pack_res[st_ctl_q[1].sz]);
            else if (e1_conv_q)
                e2_res_d = 512'(bf16_res);
            else
                e2_res_d = floor_res;
        end

        always_comb begin
            bf16_any  = '0;
            floor_any = '0;
            for (int unsigned i = 0; i < 16; i++) begin
                bf16_any  |= bf16_flags[i];
                floor_any |= floor_flags[i];
            end
        end

        // VCVT_FLAG: the mask is read in E1 although the flags are given in E2.
        assign f2i_d = floor_any & cr_i.f2i_mask & {5{e1_floor_q}};

        // VCVT_CV
        assign cv4_o = e4_cv_q;
        assign cv6_o = e6_srs_q;

        // VCVT_WR, VCVT_YOUNG: the write in E2 wins.
        always_comb begin
            vwr_a_o             = '0;
            vwr_a_o.we          = e2_wr_q || e4_wr_q;
            vwr_a_o.stg         = e2_wr_q ? 4'd2 : 4'd4;
            vwr_a_o.sel         = e2_wr_q ? st_ctl_q[2].dst : st_ctl_q[4].dst;
            vwr_a_o.data[511:0] = e2_wr_q ? e2_res_q : srs_res;
        end

        // ---------------------------------------------------------------------------
        // lda slot, E7: bf16 to fp32
        // ---------------------------------------------------------------------------
        logic [15:0][31:0] fp32_res;

        // VCVT_FP32
        for (genvar i = 0; i < 16; i++) begin : gen_fp32
            assign fp32_res[i] = {raw_a_i[16*i +: 16], 16'b0};
        end

        // ---------------------------------------------------------------------------
        // lda slot, E8: widening shift
        // ---------------------------------------------------------------------------
        ct_ups_e ups_mode;

        always_comb begin
            unique case ({lda_ctl_q[8].to_cm, lda_ctl_q[8].md})
                2'b10: ups_mode = CT_UPS_8_32;
                2'b11: ups_mode = CT_UPS_16_64;
                2'b00: ups_mode = CT_UPS_16_32;
                2'b01: ups_mode = CT_UPS_32_64;
            endcase
        end

        // VCVT_UPS: the values 1 and 3 of crSat saturate in the same way.
        ct_ups #(.SRC_W(256)) u_ups (
            .mode_i(ups_mode),
            .sign_i(e8_sign_q),
            .sat_i (cr_i.sat[0]),
            .sh_i  (e8_sh_q),
            .src_i (e8_src_q),
            .res_o (e9_res_d),
            .of_o  (ups_of)
        );

        // VCVT_WR, VCVT_YOUNG: the write in E7 wins.
        always_comb begin
            vwr_u_o      = '0;
            vwr_u_o.we   = conv_q[7] || ups_q[9];
            vwr_u_o.stg  = conv_q[7] ? 4'd7 : 4'd9;
            vwr_u_o.sel  = conv_q[7] ? lda_ctl_q[7].dst : lda_ctl_q[9].dst;
            vwr_u_o.data = conv_q[7] ? 1024'(fp32_res) : e9_res_q;
        end

        // VCVT_FLAG
        always_comb begin
            flag_o        = '0;
            flag_o.f2f    = bf16_any & cr_i.f2f_mask & {5{e1_conv_q}};
            flag_o.f2i    = f2i_q;
            flag_o.srs_of = srs_q[3] && srs_of;
            flag_o.ups_of = ups_q[8] && ups_of;
        end

        // The other slots and operands, the registers of the source and of the shift amount,
        // and the sequence number have no use here.
        logic unused_inputs;
        assign unused_inputs = ^{pipe_i.seq, t2_i.ldb_v, t2_i.mv_v, t2_i.vec_v, t2_i.ldb, t2_i.mv,
                                 t2_i.vec, op_i.ru, op_i.rq, op_i.mva, op_i.mvb, op_i.vca,
                                 op_i.vcb, op_i.vcq, op_i.ac1, op_i.ac2, cr_i.unpack_sign,
                                 cr_i.vadd_sign, cr_i.scd_en, cr_i.mcd_en, cr_i.fp_mask};
    end
endmodule
