// Vector instructions of the mv slot except vmov: element-wise arithmetic, comparisons,
// permutations, vups, vsrsm and vconv.fp32.bf16. The behavior is specified in
// docs/spec/ct/ct_vmv.md and docs/spec/ct/pipeline.md. Rule names from these documents mark
// the code that implements them. A section number behind an encoding is the section of the
// instruction set manual that defines it.
//
//   D:      decode.
//   E1:     every operation but vsrsm runs completely. The element-wise unit, the
//           permutation and ct_ups share the result register of E2. ct_srs takes its source.
//   E2:     write of all instructions but vups and vsrsm.
//   E3:     write of vups. Overflow of ct_srs.
//   E4:     write of vsrsm.
//
// The element-wise unit has one adder. Its carries also give all comparisons. The
// permutation has one network, in which every result byte selects one of the 128 source
// bytes or none. The instructions differ only in the numbers of the selected bytes, which
// depend on control bits alone.
module ct_vmv import ct_pkg::*; #(
    parameter int TIER2 = 1
) (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_t2_t t2_i,
    input ct_vop_t op_i,
    input ct_op_t sop_i,
    input ct_cr_t cr_i,
    output ct_vwr_t vwr_m_o,
    output ct_vwr_t vwr_c_o,
    output ct_swr_t [1:0] swr_o,
    output ct_t2flag_t flag_o
);
    if (TIER2 != 0 && TIER2 != 1) begin : gen_invalid_tier2
        $fatal(1, "TIER2 must be one of 0, 1");
    end

    // ---------------------------------------------------------------------------
    // Modes of vshuffle
    // ---------------------------------------------------------------------------
    // log2 of the bytes of an element and of the rows and columns of the matrix
    typedef struct packed {
        logic [2:0] elem;
        logic [2:0] rows;
        logic [2:0] cols;
    } shape_t;

    // route[k][j]: bit k of the number of the source byte is bit j of the number of the
    // result byte. Bit 6 tells s2 from s1 in the source, and hi from lo in the result.
    typedef logic [6:0][6:0] route_t;

    localparam int unsigned NUM_MODES = 48;
    localparam logic [5:0]  MODE_FLIP = 6'd38;

    // VMV_PERM: 6.3.2
    function automatic shape_t shape_of(input int unsigned mode);
        case (mode)
            0, 1:    return '{3'd0, 3'd6, 3'd1};  // T8_64x2
            2, 3:    return '{3'd1, 3'd5, 3'd1};  // T16_32x2
            4, 5:    return '{3'd2, 3'd4, 3'd1};  // T32_16x2
            6, 7:    return '{3'd3, 3'd3, 3'd1};  // T64_8x2
            8, 9:    return '{3'd4, 3'd2, 3'd1};  // T128_4x2
            10, 11:  return '{3'd5, 3'd1, 3'd1};  // T256_2x2
            12, 13:  return '{3'd4, 3'd1, 3'd2};  // T128_2x4
            14, 15:  return '{3'd3, 3'd1, 3'd3};  // T64_2x8
            16, 17:  return '{3'd2, 3'd1, 3'd4};  // T32_2x16
            18, 19:  return '{3'd1, 3'd1, 3'd5};  // T16_2x32
            20, 21:  return '{3'd0, 3'd1, 3'd6};  // T8_2x64
            22, 23:  return '{3'd6, 3'd0, 3'd1};  // T512_1x2
            24, 25:  return '{3'd1, 3'd4, 3'd2};  // T16_16x4
            26, 27:  return '{3'd1, 3'd2, 3'd4};  // T16_4x16
            28:      return '{3'd1, 3'd3, 3'd2};  // T16_8x4
            29:      return '{3'd1, 3'd2, 3'd3};  // T16_4x8
            30, 31:  return '{3'd2, 3'd3, 3'd2};  // T32_8x4
            32, 33:  return '{3'd2, 3'd2, 3'd3};  // T32_4x8
            34:      return '{3'd2, 3'd2, 3'd2};  // T32_4x4
            35:      return '{3'd0, 3'd3, 3'd3};  // T8_8x8
            36:      return '{3'd0, 3'd4, 3'd2};  // T8_16x4
            37:      return '{3'd0, 3'd2, 3'd4};  // T8_4x16
            38:      return '{3'd1, 3'd0, 3'd1};  // T16_1x2_flip, see MODE_FLIP
            39:      return '{3'd1, 3'd2, 3'd2};  // T16_4x4
            40:      return '{3'd1, 3'd2, 3'd1};  // T16_4x2
            41:      return '{3'd1, 3'd1, 3'd2};  // T16_2x4
            42:      return '{3'd1, 3'd3, 3'd1};  // T16_8x2
            43:      return '{3'd1, 3'd1, 3'd3};  // T16_2x8
            44:      return '{3'd1, 3'd4, 3'd1};  // T16_16x2
            45:      return '{3'd1, 3'd1, 3'd4};  // T16_2x16
            46:      return '{3'd0, 3'd3, 3'd2};  // T8_8x4
            default: return '{3'd0, 3'd2, 3'd3};  // T8_4x8
        endcase
    endfunction

    // Element (r, c) is number r * C + c in the source and c * R + r in the result. All
    // sizes are powers of 2, so the two numbers have the same bits in another order: the
    // column is at the bottom of the source number and at the top of the result number.
    // The bits below (bytes of an element) and above (independent blocks) stay.
    function automatic route_t route_of(input int unsigned mode);
        shape_t      shape;
        int unsigned elem, rows, cols, j;
        route_t      route;
        shape = shape_of(mode);
        elem  = 32'(shape.elem);
        rows  = 32'(shape.rows);
        cols  = 32'(shape.cols);
        route = '0;
        for (int unsigned k = 0; k < 7; k++) begin
            if (k < elem || k >= elem + rows + cols)
                j = k;
            else if (k < elem + cols)
                j = k + rows;
            else
                j = k - cols;
            // The modes that use both sources come in pairs, and hi has the odd number.
            // The other modes have blocks of at most 64 bytes and only use s1.
            if (j < 6 || (elem + rows + cols == 7 && mode % 2 == 1))
                route[k][j] = 1'b1;
        end
        return route;
    endfunction

    if (TIER2 == 0) begin : gen_off
        // VMV_OFF
        assign vwr_m_o = '0;
        assign vwr_c_o = '0;
        assign swr_o   = '0;
        assign flag_o  = '0;

        logic unused_inputs;
        assign unused_inputs = ^{clk, rst_n, pipe_i, t2_i, op_i, sop_i, cr_i};
    end else begin : gen_vmv
        // The source of the result register of E2
        typedef enum logic [1:0] {
            UNIT_ALU,
            UNIT_PERM,
            UNIT_UPS
        } unit_e;

        // Result of an element. cmp is its comparison, sum the output of the adder.
        typedef enum logic [2:0] {
            RES_SUM,
            RES_SUM_OR_0,   // cmp ? 0 : sum
            RES_S2_OR_SUM,  // cmp ? s2 : sum
            RES_S2_OR_S1,   // cmp ? s2 : s1
            RES_SEL,        // sel ? s2 : s1
            RES_AND,
            RES_OR
        } alu_res_e;

        typedef struct packed {
            alu_res_e res;
            logic     s1_zero;   // the only source is s2, and s1 counts as 0
            logic     sub;       // add ~s2 instead of s2
            logic     carry_in;
            logic     addsub;    // sel decides on sub and carry_in
            logic     bf16;
            logic     strict;    // compare s1 > s2 instead of s1 >= s2
            logic     cmp_ge;    // cmp is this comparison, not its complement s1 < s2
        } alu_ctl_t;

        // How the permutation numbers the source bytes
        typedef enum logic [1:0] {
            PERM_SHIFT,     // consecutive bytes
            PERM_SHUFFLE,   // a mode of vshuffle
            PERM_LANE       // one element for all lanes
        } perm_e;

        typedef struct packed {
            perm_e      kind;
            logic       s1_scalar;  // the replicated scalar takes the place of s1
            logic       s2_zero;
            logic       mod_r29;    // the mode comes from r29, not from vp
            logic       sh_vp;      // the distance comes from vp, not from sh
            logic [5:0] sh;
            logic       align;      // vshift.align
            logic       lane_vp;    // the lane comes from vp
            logic       lane_r29;   // the lane comes from r29. Else it is lane.
            logic [5:0] lane;
            logic       insert;     // the scalar replaces a lane behind the network
        } perm_ctl_t;

        typedef struct packed {
            ct_ups_e mode;
            logic    sgn;
            logic    src_x;  // the source is an x, not a w
            logic    conv;   // vconv.fp32.bf16
        } ups_ctl_t;

        typedef struct packed {
            logic md;
            logic sgn;
        } srs_ctl_t;

        // Scalar result
        typedef struct packed {
            ct_sreg_t dst;
            logic     extract;  // vextract, not a comparison
            logic     pair;     // 64 bits, which take a pair of r
        } scl_ctl_t;

        // Number and mask of ct_vsel_t. The write port implies the register file.
        typedef struct packed {
            logic [3:0] idx;
            logic [3:0] mask;
        } vdst_t;

        localparam logic [3:0] MASK_X  = 4'b0011;
        localparam logic [3:0] MASK_CM = 4'b1111;

        function automatic logic [3:0] mask_bm(input logic high);
            return high ? 4'b1100 : 4'b0011;
        endfunction

        // ---------------------------------------------------------------------------
        // D: decode
        // ---------------------------------------------------------------------------
        logic [21:0] mv;
        logic        mv_v;
        logic        is_alu;
        logic        is_shuffle, is_shift, is_align, is_bcst, is_bcstshfl, is_extbcst;
        logic        is_insert, is_extract, is_push_lo, is_push_hi;
        logic        is_ups, is_conv, is_srsm;
        logic        alu_writes_x, alu_writes_cmp;
        logic        to_bm;
        logic  [1:0] d_sz;
        logic        d_sgn, d_dyn;
        unit_e       d_unit;
        alu_ctl_t    d_alu;
        perm_ctl_t   d_perm;
        ups_ctl_t    d_ups;
        srs_ctl_t    d_srs;
        scl_ctl_t    d_scl;
        vdst_t       d_dst;

        assign mv   = t2_i.mv;
        assign mv_v = pipe_i.iss && t2_i.mv_v;  // PIPE_CTL

        // VMV_DECODE. No x has a number from 12 on. That separates the formats: the
        // instructions of 6.2.1 have a source in mv[5:2], and vshuffle, vshift and
        // vshift.align have one in mv[9:6].
        // vadd ... vge                                                     6.2.1
        assign is_alu      = mv[1:0] != 2'b11 && mv[5:4] != 2'b11;
        // vshuffle $dst, $s1, $s2, $mod                                    6.3.1
        assign is_shuffle  = mv ==? {5'b?, 2'b00, 5'b?, 4'b?, 4'b?, 2'b11} && mv[9:8] != 2'b11;
        // vshift $d, $s1, $s2, $shift                                      6.3.1
        assign is_shift    = mv ==? {4'b?, 3'b010, 5'b?, 4'b?, 4'b?, 2'b11} && mv[9:8] != 2'b11;
        // vshift.align $d, $s1, $pre, $s2, $shift                          6.3.1
        assign is_align    = mv ==? {4'b?, 2'b?, 1'b1, 5'b?, 4'b?, 4'b?, 2'b11} &&
                             mv[9:8] != 2'b11;
        // vbcst $dst, $s0                                                  6.3.1
        assign is_bcst     = mv ==? {4'b?, 2'b?, 1'b0, 5'b?, 1'b0, 1'b0, 2'b00, 4'b1111, 2'b01};
        // vbcstshfl $dst, $s0, r29                                         6.3.1
        assign is_bcstshfl = mv ==? {4'b?, 2'b?, 1'b0, 5'b?, 1'b?, 1'b1, 2'b00, 4'b1111, 2'b01};
        // vextbcst $dst, $src, $idx                                        6.3.1
        assign is_extbcst  = mv ==? {4'b?, 2'b?, 1'b?, 5'b?, 4'b?, 4'b1110, 2'b01};
        // vinsert $dst, $s1, r29, $s0                                      6.3.1
        assign is_insert   = mv ==? {4'b?, 2'b?, 1'b0, 5'b?, 4'b?, 4'b1100, 2'b01};
        // vextract $dst, $s1, $idx                                         6.3.1
        assign is_extract  = mv ==? {7'b?, 2'b?, 1'b?, 2'b?, 4'b?, 4'b1101, 2'b01};
        // vpush.lo $d, $s1, $s2                                            6.3.1
        assign is_push_lo  = mv ==? {4'b?, 2'b?, 1'b?, 5'b?, 2'b11, 2'b?, 4'b?, 2'b11};
        // vpush.hi $d, $s1, $s2                                            6.3.1
        assign is_push_hi  = mv ==? {4'b?, 2'b?, 1'b1, 5'b?, 4'b?, 4'b1111, 2'b01};
        // vups $bm or $cm, $w or $x, $s                                    6.4.1
        assign is_ups      = mv ==? {5'b?, 2'b?, 1'b?, 1'b?, 2'b?, 5'b?, 4'b1111, 2'b10} &&
                             mv[12:11] != 2'b00;
        // vconv.fp32.bf16 $bm, $w                                          6.4.1
        assign is_conv     = mv ==? {5'b?, 2'b00, 1'b0, 1'b0, 2'b00, 5'b?, 4'b1111, 2'b10};
        // vsrsm $w, $bm, $s                                                6.4.1
        assign is_srsm     = mv ==? {5'b?, 2'b?, 5'b?, 1'b?, 1'b?, 2'b00, 4'b1110, 2'b10};

        always_comb begin
            unique case (1'b1)
                is_alu:          d_unit = UNIT_ALU;
                is_ups, is_conv: d_unit = UNIT_UPS;
                default:         d_unit = UNIT_PERM;
            endcase
        end

        // log2 of the bytes of an element
        always_comb begin
            unique case (1'b1)
                is_alu:     d_sz = mv[1:0];
                is_extract: d_sz = mv[14:13];
                default:    d_sz = mv[17:16];
            endcase
        end

        // Elements are signed if d_sgn is 1, or if d_dyn and crVaddSign are 1. VMV_ALU,
        // VMV_PERM: the .s forms and the .d forms. The last bit of op tells them apart.
        always_comb begin
            if (is_extract) begin
                {d_sgn, d_dyn} = {mv[12], !mv[12]};
            end else begin
                case (mv[14:10])
                    5'b01110: {d_sgn, d_dyn} = 2'b10;              // vbneg_ltz
                    5'b01111: {d_sgn, d_dyn} = 2'b00;              // veqz
                    default:  {d_sgn, d_dyn} = {mv[10], !mv[10]};  // vneg_gtz is signed
                endcase
            end
        end

        // VMV_ALU, VMV_CMP: 6.2.2. The adder subtracts for a comparison.
        always_comb begin
            d_alu = '{res: RES_SUM, s1_zero: 1'b0, sub: 1'b1, carry_in: 1'b1, addsub: 1'b0,
                      bf16: 1'b0, strict: 1'b0, cmp_ge: 1'b0};
            alu_writes_x   = 1'b1;
            alu_writes_cmp = 1'b1;
            case (mv[14:10])
                5'b00000: begin                                    // vadd
                    d_alu.sub      = 1'b0;
                    d_alu.carry_in = 1'b0;
                    alu_writes_cmp = 1'b0;
                end
                5'b00010: alu_writes_cmp = 1'b0;                   // vsub
                5'b00100: begin                                    // vsel
                    d_alu.res      = RES_SEL;
                    alu_writes_cmp = 1'b0;
                end
                5'b00101: begin                                    // vaddsub
                    d_alu.addsub   = 1'b1;
                    alu_writes_cmp = 1'b0;
                end
                5'b00110, 5'b00111: begin                          // vabs_gtz: 0 < s2
                    d_alu.res     = RES_S2_OR_SUM;
                    d_alu.s1_zero = 1'b1;
                end
                5'b01000, 5'b01001: d_alu.res = RES_SUM_OR_0;      // vmaxdiff_lt
                5'b01010, 5'b01011: ;                              // vsub_lt
                5'b01100, 5'b01101: d_alu.cmp_ge = 1'b1;           // vsub_ge
                5'b01110: begin                                    // vbneg_ltz: 0 > s2
                    d_alu.s1_zero  = 1'b1;
                    d_alu.carry_in = 1'b0;                         // 0 + ~s2
                    d_alu.strict   = 1'b1;
                    d_alu.cmp_ge   = 1'b1;
                end
                5'b01111: begin                                    // veqz: 0 >= s2, unsigned
                    d_alu.s1_zero = 1'b1;
                    d_alu.cmp_ge  = 1'b1;
                    alu_writes_x  = 1'b0;
                end
                5'b10000, 5'b10001, 5'b10010: begin                // vmin_ge
                    d_alu.res    = RES_S2_OR_S1;
                    d_alu.bf16   = mv[11];
                    d_alu.cmp_ge = 1'b1;
                end
                5'b10011: begin                                    // vband
                    d_alu.res      = RES_AND;
                    alu_writes_cmp = 1'b0;
                end
                5'b10100, 5'b10101, 5'b10110: begin                // vmax_lt
                    d_alu.res  = RES_S2_OR_S1;
                    d_alu.bf16 = mv[11];
                end
                5'b10111: begin                                    // vbor
                    d_alu.res      = RES_OR;
                    alu_writes_cmp = 1'b0;
                end
                5'b11000, 5'b11001, 5'b11010: begin                // vlt
                    d_alu.bf16   = mv[11];
                    alu_writes_x = 1'b0;
                end
                5'b11011: d_alu.s1_zero = 1'b1;                    // vneg_gtz: 0 < s2
                5'b11100, 5'b11101, 5'b11110: begin                // vge
                    d_alu.bf16   = mv[11];
                    d_alu.cmp_ge = 1'b1;
                    alu_writes_x = 1'b0;
                end
                default: begin                                     // no instruction
                    alu_writes_x   = 1'b0;
                    alu_writes_cmp = 1'b0;
                end
            endcase
        end

        // VMV_PERM. vpush moves the vector by one element, which is a shift of {s2, s1} by
        // the size of an element or by 64 bytes less that size. vbcst and vinsert do not
        // move anything.
        always_comb begin
            d_perm = '{kind:      PERM_SHIFT,
                       s1_scalar: is_bcst || is_bcstshfl,
                       s2_zero:   is_bcstshfl,
                       mod_r29:   is_bcstshfl,
                       sh_vp:     is_shift || is_align,
                       sh:        '0,
                       align:     is_align,
                       lane_vp:   is_extract || (is_extbcst && !mv[15]),
                       lane_r29:  is_insert,
                       lane:      '0,
                       insert:    is_insert || is_push_lo || is_push_hi};
            unique case (1'b1)
                is_shuffle, is_bcstshfl: d_perm.kind = PERM_SHUFFLE;
                is_extract:              d_perm.kind = PERM_LANE;
                is_extbcst: begin
                    d_perm.kind = PERM_LANE;
                    d_perm.lane = 6'(mv[14:10]);
                end
                is_push_lo: d_perm.sh = -(6'd1 << d_sz);
                is_push_hi: begin
                    d_perm.sh   = 6'd1 << d_sz;
                    d_perm.lane = '1;  // the last lane for every element size
                end
                default: ;
            endcase
        end

        // VMV_UPS. mv[12:11] is 01 for w to bm, 11 for w to cm and 10 for x to cm.
        // VMV_FP32: vconv has 0 in the fields of md and sgn, so its mode is 16 to 32 bits.
        always_comb begin
            unique case ({mv[12:11] == 2'b11, mv[14]})
                2'b00: d_ups.mode = CT_UPS_16_32;
                2'b01: d_ups.mode = CT_UPS_32_64;
                2'b10: d_ups.mode = CT_UPS_8_32;
                2'b11: d_ups.mode = CT_UPS_16_64;
            endcase
            d_ups.sgn   = mv[13];
            d_ups.src_x = mv[12:11] == 2'b10;
            d_ups.conv  = is_conv;
        end

        assign d_srs = '{md: mv[9], sgn: mv[8]};

        // Vector destination. mBMSm is {high half, number} and a w is {number, high half}
        // (2.3, 2.4).
        assign to_bm = (is_shuffle && mv[17]) || (is_bcstshfl && mv[9]);

        always_comb begin
            d_dst = '{idx: mv[21:18], mask: MASK_X};
            if (to_bm)
                d_dst = '{idx: {1'b0, mv[20:18]}, mask: mask_bm(mv[21])};
            else if (is_ups || is_conv)
                d_dst.mask = mv[12] ? MASK_CM : mask_bm(mv[17]);
            else if (is_srsm)
                d_dst.mask = mv[17] ? 4'b0010 : 4'b0001;
        end

        // mMvSclDst (2.2.1)
        function automatic ct_sreg_t mv_scl(input logic [6:0] code);
            casez (code)
                7'b?????_00:  return '{CT_RC_R,   code[6:2]};
                7'b00_???_10: return '{CT_RC_M,   5'(code[4:2])};
                7'b01_???_10: return '{CT_RC_DN,  5'(code[4:2])};
                7'b10_???_10: return '{CT_RC_DJ,  5'(code[4:2])};
                7'b11_???_10: return '{CT_RC_DC,  5'(code[4:2])};
                7'b???_0011:  return '{CT_RC_P,   5'(code[6:4])};
                7'b??_01011:  return '{CT_RC_S,   5'(code[6:5])};
                7'b????_001:  return '{CT_RC_CR,  5'(code[6:3])};
                7'b????_101:  return '{CT_RC_SR,  5'(code[6:3])};
                default:      return '{CT_RC_SPC, 5'(code[6:3])};
            endcase
        endfunction

        // VMV_SWR: a pair is l0 to l7, which are r16 to r31. A single mask goes to r16 to
        // r23 (2.1.1).
        always_comb begin
            d_scl.extract = is_extract;
            d_scl.pair    = d_sz == (is_extract ? 2'd3 : 2'd0);
            unique case ({is_extract, d_scl.pair})
                2'b00: d_scl.dst = '{CT_RC_R, {2'b10, mv[17:15]}};
                2'b01: d_scl.dst = '{CT_RC_R, {1'b1, mv[17:15], 1'b0}};
                2'b10: d_scl.dst = mv_scl(mv[21:15]);
                2'b11: d_scl.dst = '{CT_RC_R, {1'b1, mv[21:19], 1'b0}};
            endcase
        end

        // ---------------------------------------------------------------------------
        // Pipeline registers. X_q[k] belongs to the packet in Ek.
        // ---------------------------------------------------------------------------
        logic            e1_to_x_q, e1_to_bm_q;  // writes in E2
        logic            e2_to_x_q, e2_to_bm_q;
        logic            e1_scl_q, e2_scl_q;     // scalar result
        logic      [3:1] ups_q;
        logic      [4:1] srs_q;

        logic      [1:0] e1_sz_q, e2_sz_q;
        logic            e1_sgn_q, e1_dyn_q;
        logic            e1_signed, e2_signed_q;
        unit_e           e1_unit_q;
        alu_ctl_t        e1_alu_q;
        perm_ctl_t       e1_perm_q;
        ups_ctl_t        e1_ups_q;
        srs_ctl_t        e1_srs_q;
        scl_ctl_t        e1_scl_ctl_q, e2_scl_ctl_q;
        vdst_t     [4:1] dst_q;

        logic   [1023:0] e2_res_d, e2_res_q, e3_res_q;
        logic     [63:0] e2_cmp_d, e2_cmp_q;

        // PIPE_RST, VMV_RST, PIPE_STEP, PIPE_EMPTY
        always_ff @(posedge clk) begin
            if (!rst_n) begin
                e1_to_x_q  <= 1'b0;
                e1_to_bm_q <= 1'b0;
                e1_scl_q   <= 1'b0;
                e2_to_x_q  <= 1'b0;
                e2_to_bm_q <= 1'b0;
                e2_scl_q   <= 1'b0;
                ups_q      <= '0;
                srs_q      <= '0;
            end else if (pipe_i.step) begin
                e1_to_x_q  <= mv_v && ((is_alu && alu_writes_x) || (is_shuffle && !to_bm) ||
                                       (is_bcstshfl && !to_bm) || is_shift || is_align ||
                                       is_bcst || is_extbcst || is_insert || is_push_lo ||
                                       is_push_hi);
                e1_to_bm_q <= mv_v && (to_bm || is_conv);
                e1_scl_q   <= mv_v && ((is_alu && alu_writes_cmp) || is_extract);
                e2_to_x_q  <= e1_to_x_q;
                e2_to_bm_q <= e1_to_bm_q;
                e2_scl_q   <= e1_scl_q;
                ups_q      <= {ups_q[2:1], mv_v && is_ups};
                srs_q      <= {srs_q[3:1], mv_v && is_srsm};
            end
        end

        // Data. It has no effect without the bits above and needs no reset.
        always_ff @(posedge clk) begin
            if (pipe_i.step) begin
                e1_sz_q      <= d_sz;
                e1_sgn_q     <= d_sgn;
                e1_dyn_q     <= d_dyn;
                e1_unit_q    <= d_unit;
                e1_alu_q     <= d_alu;
                e1_perm_q    <= d_perm;
                e1_ups_q     <= d_ups;
                e1_srs_q     <= d_srs;
                e1_scl_ctl_q <= d_scl;
                dst_q        <= {dst_q[3:1], d_dst};

                e2_sz_q      <= e1_sz_q;
                e2_signed_q  <= e1_signed;
                e2_scl_ctl_q <= e1_scl_ctl_q;
                e2_res_q     <= e2_res_d;
                e2_cmp_q     <= e2_cmp_d;
                e3_res_q     <= e2_res_q;
            end
        end

        // VMV_ALU, VMV_PERM: crVaddSign is read in E1.
        assign e1_signed = e1_sgn_q || (e1_dyn_q && cr_i.vadd_sign);

        // ---------------------------------------------------------------------------
        // E1: element-wise operations
        // ---------------------------------------------------------------------------
        logic [63:0][7:0] alu_res;
        logic [63:0]      alu_cmp;   // for each byte, the comparison of its element

        for (genvar w = 0; w < 16; w++) begin : gen_word
            logic [3:0][7:0] s1, s2, addend, sum;
            logic [3:0]      last;         // the element ends with this byte
            logic [3:0]      sel, sub, carry_in, cmp;
            logic [1:0]      nan;

            assign s1 = e1_alu_q.s1_zero ? '0 : op_i.mva[32*w +: 32];
            assign s2 = op_i.mvb[32*w +: 32];

            // Bit i of vp belongs to element i.
            always_comb begin
                unique case (e1_sz_q)
                    2'd0:    {last, sel} = {4'b1111, sop_i.vp[4*w +: 4]};
                    2'd1:    {last, sel} = {4'b1010, {2{sop_i.vp[2*w + 1]}}, {2{sop_i.vp[2*w]}}};
                    default: {last, sel} = {4'b1000, {4{sop_i.vp[w]}}};
                endcase
            end

            assign sub      = e1_alu_q.addsub ? sel : {4{e1_alu_q.sub}};
            assign carry_in = e1_alu_q.addsub ? sel : {4{e1_alu_q.carry_in}};

            // Each byte is added for both values of the carry into it. What remains is to
            // select between the two along the bytes of an element.
            logic [3:0][7:0] sum_c0, sum_c1;
            logic [3:0]      carry_c0, carry_c1, unused_lsb;

            for (genvar j = 0; j < 4; j++) begin : gen_add
                assign addend[j] = s2[j] ^ {8{sub[j]}};
                assign {carry_c0[j], sum_c0[j]} = {1'b0, s1[j]} + {1'b0, addend[j]};
                assign {carry_c1[j], sum_c1[j], unused_lsb[j]} =
                    {1'b0, s1[j], 1'b1} + {1'b0, addend[j], 1'b1};
            end

            always_comb begin
                logic into;
                into = carry_in[0];
                for (int unsigned j = 0; j < 4; j++) begin
                    sum[j] = into ? sum_c1[j] : sum_c0[j];
                    into   = last[j] ? carry_in[(j + 1) % 4] : into ? carry_c1[j] : carry_c0[j];
                end
            end

            // Without regard to the sign, s1 - s2 has a carry out of the element if s1 >= s2,
            // and s1 - s2 - 1 has one if s1 > s2. raw_ge and raw_gt are these two carries, and
            // top1 and top2 the top bits, of the element that each byte belongs to.
            logic [1:0] half_c0, half_c1;
            logic       word_c0, word_c1;
            logic [3:0] raw_gt, raw_ge, top1, top2;

            for (genvar h = 0; h < 2; h++) begin : gen_half
                assign half_c0[h] = carry_c0[2*h] ? carry_c1[2*h + 1] : carry_c0[2*h + 1];
                assign half_c1[h] = carry_c1[2*h] ? carry_c1[2*h + 1] : carry_c0[2*h + 1];
            end
            assign word_c0 = half_c0[0] ? half_c1[1] : half_c0[1];
            assign word_c1 = half_c1[0] ? half_c1[1] : half_c0[1];

            always_comb begin
                for (int unsigned j = 0; j < 4; j++) begin
                    unique case (e1_sz_q)
                        2'd0: begin
                            {raw_gt[j], raw_ge[j]} = {carry_c0[j], carry_c1[j]};
                            {top1[j], top2[j]}     = {s1[j][7], s2[j][7]};
                        end
                        2'd1: begin
                            {raw_gt[j], raw_ge[j]} = {half_c0[j / 2], half_c1[j / 2]};
                            {top1[j], top2[j]}     = {s1[j | 1][7], s2[j | 1][7]};
                        end
                        default: begin
                            {raw_gt[j], raw_ge[j]} = {word_c0, word_c1};
                            {top1[j], top2[j]}     = {s1[3][7], s2[3][7]};
                        end
                    endcase
                end
            end

            // 6.2.2: no comparison is true for a NaN.
            for (genvar h = 0; h < 2; h++) begin : gen_nan
                assign nan[h] = e1_alu_q.bf16 &&
                                ({s1[2*h + 1][6:0], s1[2*h]} > 15'h7F80 ||
                                 {s2[2*h + 1][6:0], s2[2*h]} > 15'h7F80);
            end

            // VMV_CMP. Of two elements with different top bits, the one with 0 is greater if
            // they are signed, else the other one. This puts -0 below +0. Of two negative
            // bf16 the one with the smaller magnitude is greater.
            always_comb begin
                for (int unsigned j = 0; j < 4; j++) begin
                    logic above;
                    if (top1[j] != top2[j])
                        above = (e1_signed || e1_alu_q.bf16) ? top2[j] : top1[j];
                    else if (e1_alu_q.bf16 && top1[j])
                        above = !raw_gt[j];
                    else
                        above = e1_alu_q.strict ? raw_gt[j] : raw_ge[j];
                    cmp[j] = above == e1_alu_q.cmp_ge && !nan[j / 2];
                end
            end
            assign alu_cmp[4*w +: 4] = cmp;

            // VMV_ALU
            for (genvar j = 0; j < 4; j++) begin : gen_res
                always_comb begin
                    case (e1_alu_q.res)
                        RES_SUM:       alu_res[4*w + j] = sum[j];
                        RES_SUM_OR_0:  alu_res[4*w + j] = cmp[j] ? '0 : sum[j];
                        RES_S2_OR_SUM: alu_res[4*w + j] = cmp[j] ? s2[j] : sum[j];
                        RES_S2_OR_S1:  alu_res[4*w + j] = cmp[j] ? s2[j] : s1[j];
                        RES_SEL:       alu_res[4*w + j] = sel[j] ? s2[j] : s1[j];
                        RES_AND:       alu_res[4*w + j] = s1[j] & s2[j];
                        default:       alu_res[4*w + j] = s1[j] | s2[j];
                    endcase
                end
            end
        end

        // VMV_CMP
        always_comb begin
            e2_cmp_d = '0;
            unique case (e1_sz_q)
                2'd0: e2_cmp_d = alu_cmp;
                2'd1: for (int unsigned i = 0; i < 32; i++) e2_cmp_d[i] = alu_cmp[2*i];
                default: for (int unsigned i = 0; i < 16; i++) e2_cmp_d[i] = alu_cmp[4*i];
            endcase
        end

        // ---------------------------------------------------------------------------
        // E1: permutation
        // ---------------------------------------------------------------------------
        // The modes 48 to 63 select byte 0 of s1 everywhere. All result bytes but the lowest
        // are cleared behind the network.
        route_t [63:0] routes;
        for (genvar m = 0; m < 64; m++) begin : gen_route
            if (m < NUM_MODES) begin : gen_mode
                localparam route_t ROUTE = route_of(m);
                assign routes[m] = ROUTE;
            end else begin : gen_reserved
                assign routes[m] = '0;
            end
        end

        logic       [5:0] mod;
        route_t           route;
        logic             mod_reserved;
        logic       [2:0] elem_mask;    // bits of a byte number within an element
        logic       [5:0] lane, lane_pos;
        logic       [6:0] sh;
        logic             sh_beyond;    // vshift by 128 or more
        logic       [5:0] align_step;   // N of vshift.align
        logic             align_on;
        logic       [7:0][7:0] scalar;  // the scalar, repeated to 64 bits
        logic [127:0][7:0] perm_src;
        logic  [63:0][7:0] perm_res;

        // VMV_PERM: the lower 6 bits are the mode.
        assign mod          = e1_perm_q.mod_r29 ? sop_i.r29[5:0] : sop_i.vp[5:0];
        assign route        = routes[mod];
        assign mod_reserved = mod >= 6'(NUM_MODES);

        always_comb begin
            unique case (e1_sz_q)
                2'd0: {elem_mask, scalar} = {3'b000, {8{sop_i.vp[7:0]}}};
                2'd1: {elem_mask, scalar} = {3'b001, {4{sop_i.vp[15:0]}}};
                2'd2: {elem_mask, scalar} = {3'b011, {2{sop_i.vp[31:0]}}};
                2'd3: {elem_mask, scalar} = {3'b111, sop_i.vp};
            endcase
        end

        // The shift drops the upper bits of the lane, which takes it modulo the number of
        // lanes.
        always_comb begin
            if (e1_perm_q.lane_vp)
                lane = sop_i.vp[5:0];
            else if (e1_perm_q.lane_r29)
                lane = sop_i.r29[5:0];
            else
                lane = e1_perm_q.lane;
        end
        assign lane_pos = lane << e1_sz_q;

        assign sh         = e1_perm_q.sh_vp ? sop_i.vp[6:0] : {1'b0, e1_perm_q.sh};
        assign sh_beyond  = e1_perm_q.sh_vp && sop_i.vp[31:7] != '0;
        assign align_step = 6'd2 << sop_i.s1[2:0];
        assign align_on   = e1_perm_q.align && sop_i.s1[2:0] inside {[3'd1:3'd4]} &&
                            sop_i.vp[31:6] == '0;

        assign perm_src = {op_i.mvb, e1_perm_q.s1_scalar ? {8{scalar}} : op_i.mva[511:0]};

        // VMV_PERM: 6.3.1
        for (genvar i = 0; i < 64; i++) begin : gen_perm
            logic [7:0] shifted;
            logic [6:0] aligned, number;
            logic       from_s1, in_lane, keep, insert;
            logic [7:0] byte_sel, picked;
            logic [15:0] word_sel;

            // Number of the source byte after a shift. vshift.align has its own distance
            // for the bytes from s1.
            assign shifted = 8'(i) + 8'(sh);
            assign aligned = 7'(i) + 7'(align_step);
            assign from_s1 = align_on && !shifted[6];

            always_comb begin
                number = '0;
                keep   = 1'b1;
                case (e1_perm_q.kind)
                    PERM_SHUFFLE: begin
                        for (int unsigned k = 0; k < 7; k++)
                            number[k] = (route[k] & {1'b1, 6'(i)}) != '0;
                        number[1] = number[1] ^ (mod == MODE_FLIP);
                        keep = !(mod_reserved && i != 0) && !(e1_perm_q.s2_zero && number[6]);
                    end
                    PERM_LANE: number = {1'b0, lane_pos | {3'b000, 3'(i) & elem_mask}};
                    default: begin
                        number = from_s1 ? aligned : shifted[6:0];
                        keep   = from_s1 ? !aligned[6] : !shifted[7] && !sh_beyond;
                    end
                endcase
            end

            // vinsert and vpush. The position of a byte within its element is i modulo 8 in
            // the repeated scalar too.
            assign in_lane = (6'(i) & ~{3'b000, elem_mask}) == lane_pos;
            assign insert  = e1_perm_q.insert && in_lane;

            // One of 16 words and one of its 8 bytes. A result byte without a source byte
            // selects no word.
            assign byte_sel = 8'd1 << number[2:0];
            assign word_sel = 16'(keep && !insert) << number[6:3];

            always_comb begin
                picked = '0;
                for (int unsigned w = 0; w < 16; w++) begin
                    logic [7:0] in_word;
                    in_word = '0;
                    for (int unsigned b = 0; b < 8; b++)
                        in_word |= perm_src[8*w + b] & {8{byte_sel[b]}};
                    picked |= in_word & {8{word_sel[w]}};
                end
            end

            assign perm_res[i] = picked | (scalar[i % 8] & {8{insert}});
        end

        // ---------------------------------------------------------------------------
        // E1: widening shift
        // ---------------------------------------------------------------------------
        logic ups_of;
        logic [1023:0] ups_res;

        // VMV_UPS: the values 1 and 3 of crSat saturate in the same way. A w has no elements
        // in the upper half, which becomes 0 and never overflows.
        // VMV_FP32: a shift by 16 bits that is not saturated.
        ct_ups #(.SRC_W(512)) u_ups (
            .mode_i(e1_ups_q.mode),
            .sign_i(e1_ups_q.sgn || cr_i.ups_sign),
            .sat_i (cr_i.sat[0] && !e1_ups_q.conv),
            .sh_i  (e1_ups_q.conv ? 6'd16 : sop_i.s1),
            .src_i ({op_i.mva[511:256] & {256{e1_ups_q.src_x}}, op_i.mva[255:0]}),
            .res_o (ups_res),
            .of_o  (ups_of)
        );

        // Only vups uses the upper half.
        assign e2_res_d[1023:512] = ups_res[1023:512];
        always_comb begin
            case (e1_unit_q)
                UNIT_ALU:  e2_res_d[511:0] = alu_res;
                UNIT_PERM: e2_res_d[511:0] = perm_res;
                default:   e2_res_d[511:0] = ups_res[511:0];
            endcase
        end

        // ---------------------------------------------------------------------------
        // E1 to E4: narrowing shift
        // ---------------------------------------------------------------------------
        logic         srs_of;
        logic [255:0] srs_res;

        // VMV_SRS
        ct_srs #(.SRC_W(512), .RES_W(256)) u_srs (
            .clk   (clk),
            .en_i  (pipe_i.step),
            .mode_i(e1_srs_q.md ? CT_SRS_64_32 : CT_SRS_32_16),
            .sign_i(e1_srs_q.sgn || cr_i.srs_sign),
            .sat_i (cr_i.sat),
            .rnd_i (cr_i.rnd),
            .sh_i  (sop_i.s1),
            .src_i (op_i.mva[511:0]),
            .of_o  (srs_of),
            .res_o (srs_res)
        );

        // ---------------------------------------------------------------------------
        // Outputs
        // ---------------------------------------------------------------------------
        // VMV_WR, VMV_YOUNG: the write in E2 wins on both ports.
        always_comb begin
            vwr_m_o             = '0;
            vwr_m_o.we          = e2_to_x_q || srs_q[4];
            vwr_m_o.byp         = e2_to_x_q;
            vwr_m_o.stg         = e2_to_x_q ? 4'd2 : 4'd4;
            vwr_m_o.sel.file    = CT_VF_X;
            vwr_m_o.sel.idx     = e2_to_x_q ? dst_q[2].idx : dst_q[4].idx;
            vwr_m_o.sel.mask    = e2_to_x_q ? dst_q[2].mask : dst_q[4].mask;
            vwr_m_o.data[511:0] = e2_to_x_q ? e2_res_q[511:0] : 512'(srs_res);
        end

        always_comb begin
            vwr_c_o          = '0;
            vwr_c_o.sel.idx  = e2_to_bm_q ? dst_q[2].idx : dst_q[3].idx;
            vwr_c_o.sel.mask = e2_to_bm_q ? dst_q[2].mask : dst_q[3].mask;
            vwr_c_o.data     = e2_to_bm_q ? 1024'(e2_res_q[511:0]) : e3_res_q;
            // These bits would be constant 1 without the condition, and the reset value is 0.
            if (e2_to_bm_q || ups_q[3]) begin
                vwr_c_o.we       = 1'b1;
                vwr_c_o.stg      = e2_to_bm_q ? 4'd2 : 4'd3;
                vwr_c_o.sel.file = CT_VF_CM;
            end
        end

        // VMV_SWR: the element of vextract is the lowest one of the vector result.
        logic [63:0] element, scl_res;

        always_comb begin
            element = e2_res_q[63:0];
            case (e2_sz_q)
                2'd0: element[31:8]  = {24{e2_signed_q && e2_res_q[7]}};
                2'd1: element[31:16] = {16{e2_signed_q && e2_res_q[15]}};
                default: ;
            endcase
        end
        assign scl_res = e2_scl_ctl_q.extract ? element : e2_cmp_q;

        always_comb begin
            swr_o = '0;
            if (e2_scl_q) begin
                swr_o[0] = '{we: 1'b1, dst: e2_scl_ctl_q.dst, data: scl_res[31:0], stg: 4'd2};
                if (e2_scl_ctl_q.pair)
                    swr_o[1] = '{we:   1'b1,
                                 dst:  '{CT_RC_R, {e2_scl_ctl_q.dst.idx[4:1], 1'b1}},
                                 data: scl_res[63:32],
                                 stg:  4'd2};
            end
        end

        // VMV_FLAG
        always_comb begin
            flag_o        = '0;
            flag_o.ups_of = ups_q[1] && ups_of;
            flag_o.srs_of = srs_q[3] && srs_of;
        end

        // The other slots and operands, the upper half of mva, the bits of r29 that no
        // instruction uses, and the sequence number have no use here.
        logic unused_inputs;
        assign unused_inputs = ^{
            pipe_i.seq, t2_i.lda_v, t2_i.ldb_v, t2_i.st_v, t2_i.vec_v, t2_i.lda, t2_i.ldb,
            t2_i.st, t2_i.vec, op_i.rs, op_i.ru, op_i.rq, op_i.mva[1023:512], op_i.vca, op_i.vcb,
            op_i.vcq, op_i.ac1, op_i.ac2, sop_i.a, sop_i.b, sop_i.mv, sop_i.st, sop_i.bp, sop_i.cm,
            sop_i.r26, sop_i.r27, sop_i.r28, sop_i.r29[31:6], sop_i.r31, sop_i.lr, sop_i.dp,
            sop_i.sb, sop_i.vc, sop_i.s1s, sop_i.s7, cr_i.f2f_mask, cr_i.f2i_mask, cr_i.pack_sign,
            cr_i.unpack_sign, cr_i.scd_en, cr_i.mcd_en, cr_i.fp_mask};
    end
endmodule
