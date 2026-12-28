/* verilator lint_off IMPORTSTAR */
import ct_pkg::*;

module ct_decode #(parameter int TIER2 = 0) (
    input logic [127:0] pkt_i,
    output ct_rd_t rd_o,
    output ct_agrd_t [2:0] agrd_o,
    output ct_agu_ctl_t [2:0] agu_o,
    output ct_alu_ctl_t alu_o,
    output ct_mov_ctl_t mov_o,
    output ct_mova_ctl_t mova_o,
    output ct_br_ctl_t br_o,
    output ct_sys_ctl_t sys_o,
    output ct_iev_t iev_o,
    output ct_lk_ctl_t lk_o,
    output ct_ss_ctl_t ss_o,
    output ct_ms_ctl_t ms_o,
    output ct_tm_ctl_t tm_o,
    output ct_ls_ctl_t [2:0] ls_o,
    output ct_scd_ctl_t scd_o,
    output logic mcd_o,
    output ct_vmov_ctl_t vmov_o,
    output ct_vrd_t vrd_o,
    output ct_t2_t t2_o
);
    logic found;
    logic [0:0] nop_bits;
    logic [25:0] vec_bits;
    logic [15:0] ldb_bits;
    logic [20:0] lda_bits, st_bits;
    logic [19:0] alu_bits;
    logic [21:0] mv_bits;
    logic [41:0] lng_bits;
    // ISA 5.1 and 5.2. Start with the low bits and classify the AGU suffix.
    function automatic ct_agm_e b_mode(input logic [12:0] b);
        logic unused_padding;
        unused_padding = ^{b[11:10], b[4:2]};
        b_mode = CT_AG_NONE;
        case (b[1:0])
            0: if (&b[6:5]) b_mode = CT_AG_SP_INC;
            2: if (&b[6:5]) b_mode = CT_AG_POST_IMM;
            1: begin
                if (&b[6:5]) begin
                    case (b[9:5])
                        5'b01011: b_mode = CT_AG_POST_M;
                        5'b10011: b_mode = CT_AG_2D;
                        5'b11011: if (!b[12]) b_mode = CT_AG_3D;
                        default: b_mode = CT_AG_NONE;
                    endcase
                end else begin
                    case (b[9:7])
                        0: if (!b[12]) b_mode = CT_AG_3D;
                        1, 5: b_mode = CT_AG_POST_IMM;
                        2: b_mode = CT_AG_POST_M;
                        3: b_mode = CT_AG_IDX_IMM;
                        4: b_mode = CT_AG_IDX_DJ;
                        6: b_mode = CT_AG_2D;
                        default: b_mode = CT_AG_NONE;
                    endcase
                end
            end
            3: if (!b[7] && !(&b[6:5])) begin
                case (b[9:8])
                    0: b_mode = CT_AG_IDX_DJ;
                    1: b_mode = CT_AG_POST_M;
                    2: b_mode = CT_AG_2D;
                    3: if (!b[12]) b_mode = CT_AG_3D;
                endcase
            end
        endcase
    endfunction

    function automatic logic b_valid(input logic [15:0] b);
        b_valid = b == 0 || b_mode(b[12:0]) != CT_AG_NONE;
    endfunction

    // ISA 8.2.1 and 6.1.2. The fixed SCD bits alone can also match
    // PADDA (ISA 5.2). Use the full operand predicate for both ERR and data.
    function automatic logic scd_read(input logic [20:0] x);
        scd_read = (x[20:8] == 0 && x[1:0] == 2 && bmx(x[7:2])) ||
                   (x[20:8] == 13'h70 && x[7:4] <= 8 && x[2:0] == 4);
    endfunction

    function automatic logic dec_lda_tier1(input logic [20:0] x);
        logic gpr, padded, narrow, ss, vector_load, scalar;
        gpr = !x[1] || x[4:1] == 13;
        scalar = x[0] && (gpr || x[7:1] == 5);
        padded = &x[7:6] && x[1:0] == 2 &&
            (x[3] || (x[2] && !x[12] && (x[13] || (!x[14] && !x[17]))));
        narrow = (x[13:12] == 1 || x[14:12] == 3 || x[14:12] == 4 ||
                  x[14:12] == 2 || x[14:12] == 6 || (x[14:12] == 0 && !x[17])) &&
                 ((x[9:8] == 0 && x[2:0] == 7) || (x[10:8] == 4 && x[2:0] == 0));
        ss = x[19:8] == 6 && x[2:0] == 0;
        vector_load = (x[2:0] == 7 && x[7:4] <= 11) || (x[1:0] == 2 && x[7:4] <= 8);
        dec_lda_tier1 = x == 0 || padded || narrow || scd_read(x) || ss ||
            (x[9:8] == 0 && x[0] && (gpr || x[7:1] == 21)) ||
            (x[17:8] == 14 && x[2:0] == 0) ||
            (x[17:8] == 512 && x[2:0] == 7 && x[7:4] <= 11) ||
            (normal_ag(x[17], x[14:8]) && (scalar || vector_load || x[5:0] == 3));
    endfunction
    // The pointer, offsets and increment registers span their entire domains.
    function automatic logic normal_ag(input logic high, input logic [14:8] x);
        normal_ag = x[8] || x[10:8] == 6 || x[11:8] == 10 ||
            (x[12:8] == 2 && (x[14:13] != 0 || !high));
    endfunction

    function automatic logic bmx(input logic [5:0] x);
        bmx = x[0] ? x[5:2] <= 8 : (!x[1] && x[5:2] <= 11);
    endfunction

    function automatic logic dec_st_tier1(input logic [20:0] x);
        logic ms_src, scalar, vec, stream, padd;
        ms_src = !x[1] || x[4:1] == 13;
        scalar = !x[0] && (ms_src || x[7:1] == 5);
        vec = (x[1:0] == 1 && x[7:4] <= 8) ||
              (x[1:0] == 3 && x[7:4] <= 11);
        stream = (x[17:8] == 10'h078 && !x[0] && ms_src) ||
                 (x[17:15] == 0 && x[11:8] == 4 && x[2:0] == 4) ||
                 (x[10:8] == 4 && x[2:0] == 0) ||
                 (x[20:8] == 13'h1f0 && x[1:0] == 2 && bmx(x[7:2]));
        padd = &x[7:6] && x[3:0] == 13;
        if (&x[7:6] && x[3:0] == 5)
            padd = !x[12] && (x[13] || (!x[14] && !x[17]));
        dec_st_tier1 = x == 0 || stream || padd ||
            (x[17:8] == 10'h278 && scalar) ||
            (normal_ag(x[17], x[14:8]) && (scalar || vec || x[5:0] == 42));
    endfunction
    function automatic logic dec_alu_tier1(input logic [19:0] x);
        logic arithmetic, move, control, lock;
        arithmetic = x[0] || x[2:0] == 6 || x[4:0] == 20 ||
                     x[3:0] == 12 || (x[5:0] == 56 && x[9:6] <= 8);
        move = (x[2:0] == 2 && (!x[9] || x[14:9] == 1)) ||
               (x[10:0] == 64 && x[14:11] < 12);
        control = x[6:0] == 24 ||
                  (x[19:10] == 0 && (x[6:0] == 8 || x[6:0] == 40)) ||
                  x == 48 || x == 16 || x[17:0] == 32;
        lock = !x[12] && x[4:0] == 4;
        dec_alu_tier1 = x == 0 || arithmetic || move || control || lock;
    endfunction
    function automatic logic scalar_dst(input logic [6:0] regno);
        case (regno[2:0])
            1: scalar_dst = regno[6:3] <= 11;
            3: scalar_dst = !regno[3] || !regno[4];
            5: scalar_dst = regno[6:3] <= 9;
            7: scalar_dst = !regno[3] && regno[6:4] != 3 && regno[6:4] != 7;
            default: scalar_dst = 1'b1;
        endcase
    endfunction

    function automatic logic dec_mv_tier1(input logic [21:0] x);
        logic dst, src, wide_src, wide_dst, mid_src, scalar, delayed, cntr;
        dst = scalar_dst(x[21:15]);
        src = scalar_dst(x[14:8]) || x[14:8] == 55;
        scalar = dst && ((x[5:4] == 3 && (x[2:0] == 4 || x[1:0] == 3)) ||
                         (x[7:0] == 8'hb2 && src));
        delayed = x[6:0] == 7'h72 && x[16:15] < 3 && src;
        cntr = x[21:18] == 0 && x[14:0] == 15'h132;
        wide_dst = (x[15] && x[21:18] <= 8) || (x[16:15] == 0 && x[19:17] < 6) ||
                   x[19:15] == 2;
        wide_src = (x[8:6] == 1 && x[14:11] <= 8) ||
                   (x[14:11] == 12 && x[8:6] < 6) ||
                   (x[14:12] == 7 && x[9:6] == 0);
        mid_src = (x[9:6] == 0 && x[14:11] <= 8) ||
                  (x[14:10] == 24 && x[9:6] < 12);
        dec_mv_tier1 = x == 56 || scalar || delayed || cntr ||
            (x[5:0] == 58 && wide_dst && wide_src) ||
            (x[5:0] == 54 && !x[15] && bmx(x[21:16]) && mid_src) ||
            (x[10:0] == 54 && x[17:15] == 1 && x[21:18] <= 8 && x[14:11] <= 8);
    endfunction
    function automatic logic dec_lng_tier1(input logic [41:0] x);
        dec_lng_tier1 = x == 0 || (x[2:0] == 1 && scalar_dst(x[21:15])) ||
            x[15:0] == 6 || (x[41:37] == 0 && (x[16:0] == 2 || x[16:0] == 4));
    endfunction

    // ISA 2.2.1. Memory and move operands use different encodings for
    // pointers and special registers. Legality is checked by the slot.
    function automatic ct_sreg_t scalar_reg(input logic [6:0] code, input logic move);
        ct_sreg_t r;
        r = '0;
        if (code[1:0] == 0) begin
            r.cls = CT_RC_R;
            r.idx = code[6:2];
        end else if (code[1:0] == 2) begin
            case (code[6:5])
                0: r.cls = CT_RC_M;
                1: r.cls = CT_RC_DN;
                2: r.cls = CT_RC_DJ;
                3: r.cls = CT_RC_DC;
            endcase
            r.idx = {2'b0, code[4:2]};
        end else if (!move) begin
            if (code[3:0] == 13) begin
                r.cls = CT_RC_P;
                r.idx = {2'b0, code[6:4]};
            end else begin
                r.cls = CT_RC_SPC;
                r.idx = code == 5 ? 5'd4 : 5'd10; // LR for memory, LC for MOVA
            end
        end else if (code[2:0] == 3) begin
            r.cls = code[3] ? CT_RC_S : CT_RC_P;
            r.idx = code[3] ? {3'b0, code[6:5]} : {2'b0, code[6:4]};
        end else begin
            case (code[2:0])
                1: r.cls = CT_RC_CR;
                5: r.cls = CT_RC_SR;
                default: r.cls = CT_RC_SPC;
            endcase
            r.idx = {1'b0, code[6:3]};
        end
        return r;
    endfunction

    function automatic ct_vsel_t w_sel(input logic [4:0] w);
        return {CT_VF_X, w[4:1], w[0] ? 4'b0010 : 4'b0001};
    endfunction

    function automatic ct_vsel_t am_sel(input logic [5:0] am);
        return {CT_VF_CM, am[5:2], 4'd1 << am[1:0]};
    endfunction

    function automatic ct_vsel_t bmx_sel(input logic [5:0] code);
        if (code[0]) return {CT_VF_CM, code[5:2], code[1] ? 4'b1100 : 4'b0011};
        return {CT_VF_X, code[5:2], 4'b0011};
    endfunction

    // ISA 6.1.2. In a move W is encoded as half, odd, index[3:1].
    function automatic ct_vsel_t vmov_dst(input logic [6:0] dst);
        if (dst[0]) return am_sel(dst[6:1]);
        if (dst[1]) return {CT_VF_Q, 2'b0, dst[6:5], 4'b0001};
        return w_sel({dst[4:2], dst[5], dst[6]});
    endfunction

    function automatic ct_vsel_t vmov_src(input logic [8:0] src);
        if (src[8:6] == 7) return {CT_VF_Q, 2'b0, src[5:4], 4'b0001};
        if (src[8:5] == 12) return w_sel({src[2:0], src[3], src[4]});
        return am_sel(src[8:3]);
    endfunction

    function automatic logic can_bypass(input ct_vf_e file_sel, input logic [3:0] mask);
        return file_sel == CT_VF_X && (mask == 1 || mask == 3);
    endfunction

    // ISA 5.1.1. The SP field encodes the negative interval [-4096,-1].
    function automatic ct_agu_ctl_t mem_addr(input logic [20:8] ag, input logic [2:0] shift);
        ct_agu_ctl_t ctl;
        ctl = '0;
        ctl.p = ag[20:18];
        ctl.m = ag[17:15];
        if (ag[8]) begin
            ctl.mode = CT_AG_SP_OFF;
            ctl.imm = {8'hff, ag[20:9]} << shift;
        end else if (ag[10:8] == 6) begin
            ctl.mode = CT_AG_POST_IMM;
            ctl.imm = {{13{ag[17]}}, ag[17:11]} << shift;
        end else if (ag[11:8] == 10) begin
            ctl.mode = CT_AG_IDX_IMM;
            ctl.imm = {{14{ag[17]}}, ag[17:12]} << shift;
        end else begin
            case (ag[14:12])
                4: ctl.mode = CT_AG_IDX_DJ;
                2: ctl.mode = CT_AG_POST_M;
                6: ctl.mode = CT_AG_2D;
                0: ctl.mode = CT_AG_3D;
                default: ctl.mode = CT_AG_NONE;
            endcase
        end
        return ctl;
    endfunction

    function automatic ct_agu_ctl_t subword_addr(input logic [20:12] ag);
        ct_agu_ctl_t ctl;
        ctl = '0;
        ctl.p = ag[20:18];
        ctl.m = ag[17:15];
        case (ag[14:12])
            4: ctl.mode = CT_AG_IDX_DJ;
            2: ctl.mode = CT_AG_POST_M;
            6: ctl.mode = CT_AG_2D;
            0: ctl.mode = CT_AG_3D;
            3: begin
                ctl.mode = CT_AG_IDX_IMM;
                ctl.imm = {{17{ag[17]}}, ag[17:15]};
            end
            1, 5: begin
                ctl.mode = CT_AG_POST_IMM;
                ctl.imm = {{16{ag[17]}}, ag[17:14]};
            end
            default: ctl.mode = CT_AG_NONE;
        endcase
        return ctl;
    endfunction

    // ISA 5.2. PADDA and PADDS have a different format from PADDB.
    function automatic ct_agu_ctl_t ptr_step(input logic [20:8] ag, input logic [3:2] form);
        ct_agu_ctl_t ctl;
        ctl = '0;
        ctl.p = ag[20:18];
        ctl.m = ag[17:15];
        case (form)
            3: begin
                ctl.mode = CT_AG_POST_IMM;
                ctl.imm = {{8{ag[17]}}, ag[17:8], 2'b0};
            end
            2: begin
                ctl.mode = CT_AG_SP_INC;
                ctl.imm = {{2{ag[20]}}, ag[20:8], 5'b0};
            end
            1: begin
                case (ag[14:12])
                    2: ctl.mode = CT_AG_POST_M;
                    6: ctl.mode = CT_AG_2D;
                    default: ctl.mode = CT_AG_3D;
                endcase
            end
            default: ctl.mode = CT_AG_NONE;
        endcase
        return ctl;
    endfunction

    always_comb begin
        // BEGIN GENERATED PACKETS
        found = 1'b0;
        nop_bits = 1'h0;
        lda_bits = 21'h0;
        ldb_bits = 16'h0;
        st_bits = 21'h0;
        alu_bits = 20'h0;
        mv_bits = 22'h38;
        lng_bits = 42'h0;
        vec_bits = 26'h1e0;
        if (pkt_i[14:0] == 15'b000000000000001) begin // I16_NOP
            found = 1'b1;
            nop_bits = pkt_i[15:15];
        end
        if (pkt_i[31:27] == 5'b00000 && pkt_i[5:0] == 6'b011001) begin // I32_LDA
            found = 1'b1;
            lda_bits = pkt_i[26:6];
        end
        if (pkt_i[31:27] == 5'b00001 && pkt_i[5:0] == 6'b011001) begin // I32_ST
            found = 1'b1;
            st_bits = pkt_i[26:6];
        end
        if (pkt_i[31:27] == 5'b00010 && pkt_i[6:0] == 7'b0011001) begin // I32_ALU
            found = 1'b1;
            alu_bits = pkt_i[26:7];
        end
        if (pkt_i[31:27] == 5'b00011 && pkt_i[4:0] == 5'b11001) begin // I32_MV
            found = 1'b1;
            mv_bits = pkt_i[26:5];
        end
        if (pkt_i[31:27] == 5'b00111 && pkt_i[10:0] == 11'b00000011001) begin // I32_LDB
            found = 1'b1;
            ldb_bits = pkt_i[26:11];
        end
        if (pkt_i[5:0] == 6'b001001) begin // I32_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
        end
        if (pkt_i[27:27] == 1'b1 && pkt_i[0:0] == 1'b0) begin // I128_LDB_LDA_ST_ALU_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[26:1];
            mv_bits = pkt_i[49:28];
            alu_bits = pkt_i[69:50];
            st_bits = pkt_i[90:70];
            lda_bits = pkt_i[111:91];
            ldb_bits = pkt_i[127:112];
        end
        if (pkt_i[27:27] == 1'b0 && pkt_i[0:0] == 1'b0) begin // I128_LDB_LDA_ST_LNG_VEC
            found = 1'b1;
            vec_bits = pkt_i[26:1];
            lng_bits = pkt_i[69:28];
            st_bits = pkt_i[90:70];
            lda_bits = pkt_i[111:91];
            ldb_bits = pkt_i[127:112];
        end
        if (pkt_i[5:0] == 6'b010101) begin // I48_LNG
            found = 1'b1;
            lng_bits = pkt_i[47:6];
        end
        if (pkt_i[4:0] == 5'b01101) begin // I48_LDA_MV
            found = 1'b1;
            mv_bits = pkt_i[26:5];
            lda_bits = pkt_i[47:27];
        end
        if (pkt_i[5:0] == 6'b110101) begin // I48_LDA_ST
            found = 1'b1;
            st_bits = pkt_i[26:6];
            lda_bits = pkt_i[47:27];
        end
        if (pkt_i[6:0] == 7'b0011101) begin // I48_LDA_ALU
            found = 1'b1;
            alu_bits = pkt_i[26:7];
            lda_bits = pkt_i[47:27];
        end
        if (pkt_i[6:0] == 7'b0111101) begin // I48_ST_ALU
            found = 1'b1;
            alu_bits = pkt_i[26:7];
            st_bits = pkt_i[47:27];
        end
        if (pkt_i[10:0] == 11'b00001111101) begin // I48_LDA_LDB
            found = 1'b1;
            ldb_bits = pkt_i[26:11];
            lda_bits = pkt_i[47:27];
        end
        if (pkt_i[47:43] == 5'b00000 && pkt_i[4:0] == 5'b00101) begin // I48_LDB_MV
            found = 1'b1;
            mv_bits = pkt_i[26:5];
            ldb_bits = pkt_i[42:27];
        end
        if (pkt_i[47:43] == 5'b00001 && pkt_i[5:0] == 6'b000101) begin // I48_LDB_ST
            found = 1'b1;
            st_bits = pkt_i[26:6];
            ldb_bits = pkt_i[42:27];
        end
        if (pkt_i[47:43] == 5'b00010 && pkt_i[6:0] == 7'b0000101) begin // I48_LDB_ALU
            found = 1'b1;
            alu_bits = pkt_i[26:7];
            ldb_bits = pkt_i[42:27];
        end
        if (pkt_i[63:54] == 10'b0000000000 && pkt_i[11:0] == 12'b100001000011) begin // I64_ALU_MV
            found = 1'b1;
            mv_bits = pkt_i[33:12];
            alu_bits = pkt_i[53:34];
        end
        if (pkt_i[62:54] == 9'b000000000 && pkt_i[11:0] == 12'b000001000011) begin // I64_NOP_LNG
            found = 1'b1;
            lng_bits = pkt_i[53:12];
            nop_bits = pkt_i[63:63];
        end
        if (pkt_i[63:54] == 10'b0000000000 && pkt_i[33:32] == 2'b01 && pkt_i[5:0] == 6'b100011) begin // I64_ALU_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            alu_bits = pkt_i[53:34];
        end
        if (pkt_i[63:59] == 5'b00000 && pkt_i[36:32] == 5'b00110 && pkt_i[5:0] == 6'b100011) begin // I64_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            mv_bits = pkt_i[58:37];
        end
        if (pkt_i[63:59] == 5'b00000 && pkt_i[42:32] == 11'b00000000000 && pkt_i[5:0] == 6'b100011) begin // I64_LDB_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            ldb_bits = pkt_i[58:43];
        end
        if (pkt_i[42:32] == 11'b00000000100 && pkt_i[5:0] == 6'b100011) begin // I64_LDA_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            lda_bits = pkt_i[63:43];
        end
        if (pkt_i[42:32] == 11'b00000000010 && pkt_i[5:0] == 6'b100011) begin // I64_ST_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            st_bits = pkt_i[63:43];
        end
        if (pkt_i[42:34] == 9'b000000000 && pkt_i[11:0] == 12'b000000000011) begin // I64_ST_MV
            found = 1'b1;
            mv_bits = pkt_i[33:12];
            st_bits = pkt_i[63:43];
        end
        if (pkt_i[6:0] == 7'b0010011) begin // I64_LDA_LDB_ALU
            found = 1'b1;
            alu_bits = pkt_i[26:7];
            ldb_bits = pkt_i[42:27];
            lda_bits = pkt_i[63:43];
        end
        if (pkt_i[5:0] == 6'b110011) begin // I64_LDA_LDB_ST
            found = 1'b1;
            st_bits = pkt_i[26:6];
            ldb_bits = pkt_i[42:27];
            lda_bits = pkt_i[63:43];
        end
        if (pkt_i[6:0] == 7'b1010011) begin // I64_ST_LDB_ALU
            found = 1'b1;
            alu_bits = pkt_i[26:7];
            ldb_bits = pkt_i[42:27];
            st_bits = pkt_i[63:43];
        end
        if (pkt_i[79:75] == 5'b00000 && pkt_i[32:32] == 1'b1 && pkt_i[5:0] == 6'b011011) begin // I80_ALU_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            mv_bits = pkt_i[54:33];
            alu_bits = pkt_i[74:55];
        end
        if (pkt_i[79:75] == 5'b00000 && pkt_i[32:32] == 1'b0 && pkt_i[5:0] == 6'b011011) begin // I80_LNG_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            lng_bits = pkt_i[74:33];
        end
        if (pkt_i[58:54] == 5'b00000 && pkt_i[11:0] == 12'b100010111011) begin // I80_LDA_ALU_MV
            found = 1'b1;
            mv_bits = pkt_i[33:12];
            alu_bits = pkt_i[53:34];
            lda_bits = pkt_i[79:59];
        end
        if (pkt_i[58:54] == 5'b00000 && pkt_i[11:0] == 12'b000010111011) begin // I80_LDA_LNG
            found = 1'b1;
            lng_bits = pkt_i[53:12];
            lda_bits = pkt_i[79:59];
        end
        if (pkt_i[58:54] == 5'b00000 && pkt_i[33:32] == 2'b00 && pkt_i[5:0] == 6'b101011) begin // I80_LDA_ALU_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            alu_bits = pkt_i[53:34];
            lda_bits = pkt_i[79:59];
        end
        if (pkt_i[42:34] == 9'b000000000 && pkt_i[11:0] == 12'b111010111011) begin // I80_LDA_LDB_MV
            found = 1'b1;
            mv_bits = pkt_i[33:12];
            ldb_bits = pkt_i[58:43];
            lda_bits = pkt_i[79:59];
        end
        if (pkt_i[42:32] == 11'b00000011101 && pkt_i[5:0] == 6'b001011) begin // I80_LDA_LDB_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            ldb_bits = pkt_i[58:43];
            lda_bits = pkt_i[79:59];
        end
        if (pkt_i[36:32] == 5'b00010 && pkt_i[5:0] == 6'b001011) begin // I80_LDA_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            mv_bits = pkt_i[58:37];
            lda_bits = pkt_i[79:59];
        end
        if (pkt_i[37:27] == 11'b00000000000 && pkt_i[6:0] == 7'b1111011) begin // I80_LDA_ST_ALU
            found = 1'b1;
            alu_bits = pkt_i[26:7];
            st_bits = pkt_i[58:38];
            lda_bits = pkt_i[79:59];
        end
        if (pkt_i[37:34] == 4'b0000 && pkt_i[11:0] == 12'b001010111011) begin // I80_LDA_ST_MV
            found = 1'b1;
            mv_bits = pkt_i[33:12];
            st_bits = pkt_i[58:38];
            lda_bits = pkt_i[79:59];
        end
        if (pkt_i[37:32] == 6'b001001 && pkt_i[5:0] == 6'b001011) begin // I80_LDA_ST_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            st_bits = pkt_i[58:38];
            lda_bits = pkt_i[79:59];
        end
        if (pkt_i[79:75] == 5'b00000 && pkt_i[58:54] == 5'b00000 && pkt_i[11:0] == 12'b100000111011) begin // I80_LDB_ALU_MV
            found = 1'b1;
            mv_bits = pkt_i[33:12];
            alu_bits = pkt_i[53:34];
            ldb_bits = pkt_i[74:59];
        end
        if (pkt_i[79:75] == 5'b00000 && pkt_i[58:54] == 5'b00000 && pkt_i[11:0] == 12'b000000111011) begin // I80_LDB_LNG
            found = 1'b1;
            lng_bits = pkt_i[53:12];
            ldb_bits = pkt_i[74:59];
        end
        if (pkt_i[79:75] == 5'b00000 && pkt_i[58:54] == 5'b00000 && pkt_i[33:32] == 2'b10 && pkt_i[5:0] == 6'b101011) begin // I80_LDB_ALU_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            alu_bits = pkt_i[53:34];
            ldb_bits = pkt_i[74:59];
        end
        if (pkt_i[79:75] == 5'b00000 && pkt_i[36:32] == 5'b00110 && pkt_i[5:0] == 6'b001011) begin // I80_LDB_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            mv_bits = pkt_i[58:37];
            ldb_bits = pkt_i[74:59];
        end
        if (pkt_i[42:34] == 9'b000000000 && pkt_i[11:0] == 12'b011010111011) begin // I80_ST_LDB_MV
            found = 1'b1;
            mv_bits = pkt_i[33:12];
            ldb_bits = pkt_i[58:43];
            st_bits = pkt_i[79:59];
        end
        if (pkt_i[42:32] == 11'b00000000001 && pkt_i[5:0] == 6'b001011) begin // I80_ST_LDB_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            ldb_bits = pkt_i[58:43];
            st_bits = pkt_i[79:59];
        end
        if (pkt_i[58:54] == 5'b00000 && pkt_i[11:0] == 12'b100100111011) begin // I80_ST_ALU_MV
            found = 1'b1;
            mv_bits = pkt_i[33:12];
            alu_bits = pkt_i[53:34];
            st_bits = pkt_i[79:59];
        end
        if (pkt_i[58:54] == 5'b00000 && pkt_i[11:0] == 12'b000100111011) begin // I80_ST_LNG
            found = 1'b1;
            lng_bits = pkt_i[53:12];
            st_bits = pkt_i[79:59];
        end
        if (pkt_i[58:54] == 5'b00000 && pkt_i[33:32] == 2'b01 && pkt_i[5:0] == 6'b101011) begin // I80_ST_ALU_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            alu_bits = pkt_i[53:34];
            st_bits = pkt_i[79:59];
        end
        if (pkt_i[36:32] == 5'b00100 && pkt_i[5:0] == 6'b001011) begin // I80_ST_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            mv_bits = pkt_i[58:37];
            st_bits = pkt_i[79:59];
        end
        if (pkt_i[32:32] == 1'b1 && pkt_i[5:0] == 6'b000111) begin // I96_LDA_ALU_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            mv_bits = pkt_i[54:33];
            alu_bits = pkt_i[74:55];
            lda_bits = pkt_i[95:75];
        end
        if (pkt_i[32:32] == 1'b0 && pkt_i[5:0] == 6'b000111) begin // I96_LDA_LNG_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            lng_bits = pkt_i[74:33];
            lda_bits = pkt_i[95:75];
        end
        if (pkt_i[32:32] == 1'b1 && pkt_i[5:0] == 6'b010111) begin // I96_ST_ALU_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            mv_bits = pkt_i[54:33];
            alu_bits = pkt_i[74:55];
            st_bits = pkt_i[95:75];
        end
        if (pkt_i[32:32] == 1'b0 && pkt_i[5:0] == 6'b010111) begin // I96_ST_LNG_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            lng_bits = pkt_i[74:33];
            st_bits = pkt_i[95:75];
        end
        if (pkt_i[79:79] == 1'b0 && pkt_i[36:32] == 5'b11010 && pkt_i[5:0] == 6'b100111) begin // I96_LDB_ALU_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            mv_bits = pkt_i[58:37];
            alu_bits = pkt_i[78:59];
            ldb_bits = pkt_i[95:80];
        end
        if (pkt_i[79:79] == 1'b0 && pkt_i[36:32] == 5'b01010 && pkt_i[5:0] == 6'b100111) begin // I96_LDB_LNG_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            lng_bits = pkt_i[78:37];
            ldb_bits = pkt_i[95:80];
        end
        if (pkt_i[58:54] == 5'b00000 && pkt_i[11:0] == 12'b100010110111) begin // I96_LDA_LDB_ALU_MV
            found = 1'b1;
            mv_bits = pkt_i[33:12];
            alu_bits = pkt_i[53:34];
            ldb_bits = pkt_i[74:59];
            lda_bits = pkt_i[95:75];
        end
        if (pkt_i[58:54] == 5'b00000 && pkt_i[11:0] == 12'b000010110111) begin // I96_LDA_LDB_LNG
            found = 1'b1;
            lng_bits = pkt_i[53:12];
            ldb_bits = pkt_i[74:59];
            lda_bits = pkt_i[95:75];
        end
        if (pkt_i[58:54] == 5'b00000 && pkt_i[33:32] == 2'b11 && pkt_i[5:0] == 6'b100111) begin // I96_LDA_LDB_ALU_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            alu_bits = pkt_i[53:34];
            ldb_bits = pkt_i[74:59];
            lda_bits = pkt_i[95:75];
        end
        if (pkt_i[36:32] == 5'b00010 && pkt_i[5:0] == 6'b100111) begin // I96_LDA_LDB_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            mv_bits = pkt_i[58:37];
            ldb_bits = pkt_i[74:59];
            lda_bits = pkt_i[95:75];
        end
        if (pkt_i[58:54] == 5'b00000 && pkt_i[12:0] == 13'b0000100110111) begin // I96_LDA_LDB_ALU_ST
            found = 1'b1;
            st_bits = pkt_i[33:13];
            alu_bits = pkt_i[53:34];
            ldb_bits = pkt_i[74:59];
            lda_bits = pkt_i[95:75];
        end
        if (pkt_i[37:34] == 4'b0000 && pkt_i[11:0] == 12'b000011110111) begin // I96_LDA_LDB_ST_MV
            found = 1'b1;
            mv_bits = pkt_i[33:12];
            st_bits = pkt_i[58:38];
            ldb_bits = pkt_i[74:59];
            lda_bits = pkt_i[95:75];
        end
        if (pkt_i[37:32] == 6'b001110 && pkt_i[5:0] == 6'b100111) begin // I96_LDA_LDB_ST_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            st_bits = pkt_i[58:38];
            ldb_bits = pkt_i[74:59];
            lda_bits = pkt_i[95:75];
        end
        if (pkt_i[11:0] == 12'b100001110111) begin // I96_LDA_ST_ALU_MV
            found = 1'b1;
            mv_bits = pkt_i[33:12];
            alu_bits = pkt_i[53:34];
            st_bits = pkt_i[74:54];
            lda_bits = pkt_i[95:75];
        end
        if (pkt_i[11:0] == 12'b000001110111) begin // I96_LDA_ST_LNG
            found = 1'b1;
            lng_bits = pkt_i[53:12];
            st_bits = pkt_i[74:54];
            lda_bits = pkt_i[95:75];
        end
        if (pkt_i[33:32] == 2'b00 && pkt_i[5:0] == 6'b100111) begin // I96_LDA_ST_ALU_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            alu_bits = pkt_i[53:34];
            st_bits = pkt_i[74:54];
            lda_bits = pkt_i[95:75];
        end
        if (pkt_i[58:54] == 5'b00000 && pkt_i[11:0] == 12'b100000110111) begin // I96_ST_LDB_ALU_MV
            found = 1'b1;
            mv_bits = pkt_i[33:12];
            alu_bits = pkt_i[53:34];
            ldb_bits = pkt_i[74:59];
            st_bits = pkt_i[95:75];
        end
        if (pkt_i[58:54] == 5'b00000 && pkt_i[11:0] == 12'b000000110111) begin // I96_ST_LDB_LNG
            found = 1'b1;
            lng_bits = pkt_i[53:12];
            ldb_bits = pkt_i[74:59];
            st_bits = pkt_i[95:75];
        end
        if (pkt_i[58:54] == 5'b00000 && pkt_i[33:32] == 2'b01 && pkt_i[5:0] == 6'b100111) begin // I96_ST_LDB_ALU_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            alu_bits = pkt_i[53:34];
            ldb_bits = pkt_i[74:59];
            st_bits = pkt_i[95:75];
        end
        if (pkt_i[36:32] == 5'b00110 && pkt_i[5:0] == 6'b100111) begin // I96_ST_LDB_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            mv_bits = pkt_i[58:37];
            ldb_bits = pkt_i[74:59];
            st_bits = pkt_i[95:75];
        end
        if (pkt_i[32:32] == 1'b1 && pkt_i[5:0] == 6'b001111) begin // I112_LDA_LDB_ALU_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            mv_bits = pkt_i[54:33];
            alu_bits = pkt_i[74:55];
            ldb_bits = pkt_i[90:75];
            lda_bits = pkt_i[111:91];
        end
        if (pkt_i[32:32] == 1'b0 && pkt_i[5:0] == 6'b001111) begin // I112_LDA_LDB_LNG_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            lng_bits = pkt_i[74:33];
            ldb_bits = pkt_i[90:75];
            lda_bits = pkt_i[111:91];
        end
        if (pkt_i[32:32] == 1'b1 && pkt_i[5:0] == 6'b011111) begin // I112_ST_LDB_ALU_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            mv_bits = pkt_i[54:33];
            alu_bits = pkt_i[74:55];
            ldb_bits = pkt_i[90:75];
            st_bits = pkt_i[111:91];
        end
        if (pkt_i[32:32] == 1'b0 && pkt_i[5:0] == 6'b011111) begin // I112_ST_LDB_LNG_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            lng_bits = pkt_i[74:33];
            ldb_bits = pkt_i[90:75];
            st_bits = pkt_i[111:91];
        end
        if (pkt_i[32:32] == 1'b1 && pkt_i[10:0] == 11'b00001111111) begin // I112_LDA_LDB_ALU_MV_ST
            found = 1'b1;
            st_bits = pkt_i[31:11];
            mv_bits = pkt_i[54:33];
            alu_bits = pkt_i[74:55];
            ldb_bits = pkt_i[90:75];
            lda_bits = pkt_i[111:91];
        end
        if (pkt_i[32:32] == 1'b0 && pkt_i[10:0] == 11'b00001111111) begin // I112_LDA_LDB_LNG_ST
            found = 1'b1;
            st_bits = pkt_i[31:11];
            lng_bits = pkt_i[74:33];
            ldb_bits = pkt_i[90:75];
            lda_bits = pkt_i[111:91];
        end
        if (pkt_i[54:53] == 2'b00 && pkt_i[5:0] == 6'b101111) begin // I112_LDA_LDB_ALU_ST_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            st_bits = pkt_i[52:32];
            alu_bits = pkt_i[74:55];
            ldb_bits = pkt_i[90:75];
            lda_bits = pkt_i[111:91];
        end
        if (pkt_i[69:54] == 16'b0000000000000001 && pkt_i[5:0] == 6'b101111) begin // I112_LDA_ST_MV_VEC
            found = 1'b1;
            vec_bits = pkt_i[31:6];
            mv_bits = pkt_i[53:32];
            st_bits = pkt_i[90:70];
            lda_bits = pkt_i[111:91];
        end
        // END GENERATED PACKETS
        rd_o = '0;
        agrd_o = '0;
        agu_o = '0;
        alu_o = '0;
        mov_o = '0;
        mova_o = '0;
        br_o = '0;
        sys_o = '0;
        iev_o = '0;
        lk_o = '0;
        ss_o = '0;
        ms_o = '0;
        tm_o = '0;
        ls_o = '0;
        scd_o = '0;
        mcd_o = 1'b0;
        vmov_o = '0;
        vrd_o = '0;
        t2_o = '0;
        ls_o[2].st = 1'b1;
        sys_o.err = (TIER2 != 0) || !found || nop_bits[0] || vec_bits != 480 ||
                    !b_valid(ldb_bits) || !dec_lda_tier1(lda_bits) ||
                    !dec_st_tier1(st_bits) || !dec_alu_tier1(alu_bits) ||
                    !dec_mv_tier1(mv_bits) || !dec_lng_tier1(lng_bits);

        // Scalar ALU, indirect control transfers, locks and system operations.
        // The R fields occupy the same positions in DIVS and the RR formats.
        rd_o.a = alu_bits[19:15];
        rd_o.b = alu_bits[9:5];
        rd_o.bp = alu_bits[9:7];
        alu_o.dst = {CT_RC_R, alu_bits[14:10]};
        if (alu_bits[0]) begin
            // ADD through MUL enumerate the 16 binary opcodes in ISA order.
            alu_o.op = ct_alu_op_e'(CT_ALU_ADD + {1'b0, alu_bits[4:1]});
        end else if (alu_bits[2:0] == 6) begin
            alu_o.op = CT_ALU_ADD;
            alu_o.use_imm = 1'b1;
            alu_o.imm = {{4{alu_bits[9]}}, alu_bits[9:3]};
        end else if (alu_bits[2:0] == 2) begin
            alu_o.op = CT_ALU_MOVI;
            alu_o.use_imm = 1'b1;
            alu_o.imm = {alu_bits[19:15], alu_bits[8:3]};
            if (alu_bits[9])
                alu_o.dst = {CT_RC_SPC, 5'd10};
            else
                alu_o.dst = {CT_RC_R, alu_bits[14:10]};
        end else if (alu_bits[10:0] == 64) begin
            alu_o.op = CT_ALU_MOVA;
            alu_o.dst = {CT_RC_CR, 1'b0, alu_bits[14:11]};
        end else if (alu_bits[5:0] == 56) begin
            // CLB through ABS enumerate unary sub-opcodes 0 through 8.
            alu_o.op = ct_alu_op_e'(CT_ALU_CLB + {1'b0, alu_bits[9:6]});
        end else if (alu_bits[4:0] == 20) begin
            alu_o.op = CT_ALU_DIVS;
        end else if (alu_bits[3:0] == 12) begin
            alu_o.op = alu_bits[4] ? CT_ALU_SELNEZ : CT_ALU_SELEQZ;
        end else if (alu_bits[4:0] == 4) begin
            lk_o.valid = 1'b1;
            lk_o.cond = alu_bits[11];
            lk_o.rel = !alu_bits[10];
            lk_o.id_reg = alu_bits[13];
            lk_o.id = alu_bits[19:14];
        end else if (alu_bits[6:0] == 24) begin
            alu_o.op = CT_ALU_JNZD;
            br_o.kind = CT_BR_NZ;
            br_o.tsel = CT_BRT_P;
        end else if (alu_bits[6:0] == 8 || alu_bits[6:0] == 40) begin
            br_o.kind = CT_BR_ALWAYS;
            br_o.link = alu_bits[5];
            br_o.tsel = CT_BRT_P;
        end else if (alu_bits == 48) begin
            br_o.kind = CT_BR_ALWAYS;
            br_o.tsel = CT_BRT_LR;
        end else if (alu_bits == 16) begin
            sys_o.done = 1'b1;
        end else if (alu_bits[17:0] == 32) begin
            sys_o.evt = 4'd1 << alu_bits[19:18];
        end

        // LNG occupies both ALU and MV positions in the packet.
        if (lng_bits[2:0] == 1) begin
            mov_o.op = CT_MOV_IMM;
            mov_o.dst = scalar_reg(lng_bits[21:15], 1'b1);
            mov_o.imm = {lng_bits[41:22], lng_bits[14:3]};
        end else if (lng_bits != 0) begin
            br_o.tsel = CT_BRT_IMM;
            br_o.target = lng_bits[36:17];
            if (lng_bits[2:0] == 6) begin
                br_o.kind = lng_bits[16] ? CT_BR_NZ : CT_BR_Z;
                rd_o.a = lng_bits[41:37];
            end else begin
                br_o.kind = CT_BR_ALWAYS;
                br_o.link = lng_bits[2];
            end
        end

        // The delayed copy splits its zero-based delay around the source.
        if (mv_bits[5:4] == 3 && mv_bits[2:0] == 4) begin
            mov_o.op = CT_MOV_IMM;
            mov_o.dst = scalar_reg(mv_bits[21:15], 1'b1);
            mov_o.imm = {{22{mv_bits[14]}}, mv_bits[14:6], mv_bits[3]};
        end else if (mv_bits[5:4] == 3 && mv_bits[1:0] == 3) begin
            mov_o.op = CT_MOV_ADD;
            mov_o.dst = scalar_reg(mv_bits[21:15], 1'b1);
            mov_o.src = {CT_RC_R, mv_bits[14:10]};
            mov_o.imm = {{26{mv_bits[9]}}, mv_bits[9:6], mv_bits[3:2]};
        end else if (mv_bits[7:0] == 8'hb2) begin
            mov_o.op = CT_MOV_REG;
            mov_o.dst = scalar_reg(mv_bits[21:15], 1'b1);
            mov_o.src = scalar_reg(mv_bits[14:8], 1'b1);
        end else if (mv_bits[6:0] == 7'h72) begin
            mov_o.op = CT_MOV_REG;
            mov_o.dst = {CT_RC_R, mv_bits[21:17]};
            mov_o.src = scalar_reg(mv_bits[14:8], 1'b1);
            mov_o.dly = {mv_bits[16:15], mv_bits[7]} + 3'd1;
        end else if (mv_bits[14:0] == 15'h132) begin
            mov_o.op = CT_MOV_CNTR;
            mov_o.dst = {CT_RC_R, 1'b1, mv_bits[17:15], 1'b0};
        end else if (mv_bits[5:0] == 58) begin
            vmov_o.valid = 1'b1;
            vmov_o.src = vmov_src(mv_bits[14:6]);
            vmov_o.dst = vmov_dst(mv_bits[21:15]);
        end else if (mv_bits[5:0] == 54) begin
            vmov_o.valid = 1'b1;
            if (mv_bits[15]) begin
                vmov_o.src = {CT_VF_CM, mv_bits[14:11], 4'b1111};
                vmov_o.dst = {CT_VF_CM, mv_bits[21:18], 4'b1111};
            end else begin
                if (mv_bits[14:10] == 24)
                    vmov_o.src = {CT_VF_X, mv_bits[9:6], 4'b0011};
                else
                    vmov_o.src = bmx_sel({mv_bits[14:10], 1'b1});
                vmov_o.dst = bmx_sel(mv_bits[21:16]);
            end
        end
        rd_o.mv = mov_o.src;
        vmov_o.byp_src = can_bypass(vmov_o.src.file, vmov_o.src.mask);
        vmov_o.byp_dst = can_bypass(vmov_o.dst.file, vmov_o.dst.mask);

        // LDA also hosts MOVA, SS, SCD and both subword store formats.
        if (lda_bits != 0) begin
            if (lda_bits[19:8] == 6 && lda_bits[2:0] == 0) begin
                ss_o.valid = 1'b1;
                ss_o.nb = lda_bits[20];
                ss_o.dst = lda_bits[7:3];
            end else if (scd_read(lda_bits)) begin
                scd_o.valid = 1'b1;
                if (lda_bits[1:0] == 2) begin
                    scd_o.dst = bmx_sel(lda_bits[7:2]);
                end else begin
                    scd_o.zlo = lda_bits[3];
                    scd_o.zhi = !lda_bits[3];
                    scd_o.dst = {CT_VF_CM, lda_bits[7:4], 4'b1111};
                end
            end else if (lda_bits[17:8] == 14 && lda_bits[2:0] == 0) begin
                tm_o.ld = 1'b1;
                tm_o.dst = lda_bits[7:3];
                agu_o[0].mode = CT_AG_IDX_IMM;
                agu_o[0].p = lda_bits[20:18];
            end else if (lda_bits[17:8] == 512 && lda_bits[2:0] == 7) begin
                ls_o[0].op = CT_LS_V128;
                ls_o[0].vdst = w_sel(lda_bits[7:3]);
                agu_o[0].mode = CT_AG_IDX_IMM;
                agu_o[0].p = lda_bits[20:18];
            end else if (&lda_bits[7:6] && lda_bits[1:0] == 2 && lda_bits[3:2] != 0) begin
                agu_o[0] = ptr_step(lda_bits[20:8], lda_bits[3:2]);
            end else if (lda_bits[9:8] == 0 && lda_bits[0] && lda_bits[2:1] != 3) begin
                mova_o.valid = 1'b1;
                mova_o.dst = scalar_reg(lda_bits[7:1], 1'b0);
                mova_o.imm = lda_bits[20:10];
            end else if (lda_bits[9:8] == 0 && lda_bits[2:0] == 7) begin
                agu_o[0] = subword_addr(lda_bits[20:12]);
                ls_o[0].sdst = {CT_RC_R, lda_bits[7:3]};
                case (lda_bits[11:10])
                    0: ls_o[0].op = CT_LS_S8;
                    1: ls_o[0].op = CT_LS_U8;
                    2: ls_o[0].op = CT_LS_S16;
                    3: ls_o[0].op = CT_LS_U16;
                endcase
            end else if (lda_bits[10:8] == 4 && lda_bits[2:0] == 0) begin
                agu_o[0] = subword_addr(lda_bits[20:12]);
                ls_o[0].op = lda_bits[11] ? CT_LS_S16 : CT_LS_S8;
                ls_o[0].st = 1'b1;
                rd_o.sb = lda_bits[7:3];
            end else if (lda_bits[5:0] == 3) begin
                agu_o[0] = mem_addr(lda_bits[20:8], 3'd4);
                ls_o[0].op = CT_LS_Q;
                ls_o[0].vdst = {CT_VF_Q, 2'b0, lda_bits[7:6], 4'b0001};
            end else if (lda_bits[2:0] == 7 || lda_bits[1:0] == 2) begin
                agu_o[0] = mem_addr(lda_bits[20:8], 3'd5);
                ls_o[0].op = CT_LS_V256;
                ls_o[0].vdst = lda_bits[0] ? w_sel(lda_bits[7:3]) : am_sel(lda_bits[7:2]);
            end else begin
                agu_o[0] = mem_addr(lda_bits[20:8], 3'd2);
                ls_o[0].op = CT_LS_W;
                ls_o[0].sdst = scalar_reg(lda_bits[7:1], 1'b0);
            end
        end

        // ST. Stream headers carry an R source, not a multiplexed scalar.
        if (st_bits != 0) begin
            if (st_bits[20:8] == 13'h1f0 && st_bits[1:0] == 2) begin
                mcd_o = 1'b1;
                vrd_o.rs_en = 1'b1;
                vrd_o.rs = bmx_sel(st_bits[7:2]);
            end else if (st_bits[17:8] == 10'h078 && !st_bits[0]) begin
                ms_o.valid = 1'b1;
                ms_o.kind = CT_MS_WORD;
                rd_o.st = scalar_reg(st_bits[7:1], 1'b0);
            end else if (st_bits[17:15] == 0 && st_bits[11:8] == 4 && st_bits[2:0] == 4) begin
                ms_o.valid = 1'b1;
                ms_o.kind = CT_MS_PH;
                ms_o.ptype = st_bits[14:12];
                rd_o.st = {CT_RC_R, st_bits[7:3]};
            end else if (st_bits[10:8] == 4 && st_bits[2:0] == 0) begin
                ms_o.valid = 1'b1;
                ms_o.kind = CT_MS_CPH;
                ms_o.op = st_bits[14:13];
                ms_o.nw = st_bits[12:11];
                rd_o.cm = st_bits[17:15];
                rd_o.st = {CT_RC_R, st_bits[7:3]};
            end else if (st_bits[17:8] == 10'h278 && !st_bits[0]) begin
                tm_o.st = 1'b1;
                rd_o.st = scalar_reg(st_bits[7:1], 1'b0);
                agu_o[2].mode = CT_AG_IDX_IMM;
                agu_o[2].p = st_bits[20:18];
            end else if (&st_bits[7:6] && st_bits[2:0] == 5) begin
                agu_o[2] = ptr_step(st_bits[20:8], st_bits[3:2]);
            end else if (st_bits[5:0] == 42) begin
                agu_o[2] = mem_addr(st_bits[20:8], 3'd4);
                ls_o[2].op = CT_LS_Q;
                vrd_o.rq = st_bits[7:6];
            end else if (st_bits[0]) begin
                agu_o[2] = mem_addr(st_bits[20:8], 3'd5);
                ls_o[2].op = st_bits[2:0] == 3 ? CT_LS_V128 : CT_LS_V256;
                vrd_o.rs_en = 1'b1;
                vrd_o.rs = st_bits[1] ? w_sel(st_bits[7:3]) : am_sel(st_bits[7:2]);
            end else begin
                agu_o[2] = mem_addr(st_bits[20:8], 3'd2);
                ls_o[2].op = CT_LS_W;
                rd_o.st = scalar_reg(st_bits[7:1], 1'b0);
            end
        end
        if (ms_o.valid) begin
            ms_o.nb = st_bits[20];
            ms_o.last = st_bits[19:18];
        end

        // LDB. PADDB and vector loads share some basic opcode patterns.
        if (b_valid(ldb_bits)) begin
            agu_o[1].mode = b_mode(ldb_bits[12:0]);
            agu_o[1].p = ldb_bits[15:13];
            agu_o[1].m = ldb_bits[12:10];
            case (agu_o[1].mode)
                CT_AG_SP_INC: agu_o[1].imm = $signed({ldb_bits[15:7], ldb_bits[4:2]}) * 20'sd32;
                CT_AG_IDX_IMM: agu_o[1].imm = $signed(ldb_bits[12:10]) * 20'sd32;
                CT_AG_POST_IMM: begin
                    if (ldb_bits[0])
                        agu_o[1].imm = $signed(ldb_bits[12:9]) * 20'sd32;
                    else
                        agu_o[1].imm = $signed({ldb_bits[12:7], ldb_bits[4:2]}) * 20'sd4;
                end
                default: agu_o[1].imm = '0;
            endcase
            if (ldb_bits[0] && ldb_bits[6:2] < 5'd24) begin
                ls_o[1].op = ldb_bits[1] ? CT_LS_V128 : CT_LS_V256;
                ls_o[1].vdst.file = CT_VF_X;
                ls_o[1].vdst.idx = ldb_bits[6:3];
                ls_o[1].vdst.mask = 4'd1 << ldb_bits[2];
            end
        end

        for (int i = 0; i < 3; i++) begin
            agrd_o[i].p = agu_o[i].p;
            agrd_o[i].m = agu_o[i].m;
        end

        // Packet events are independent, including load and store together.
        // The TM window and address-only operations do not access data memory.
        iev_o.call = br_o.link;
        iev_o.ret = br_o.tsel == CT_BRT_LR;
        iev_o.vec = vmov_o.valid;
        iev_o.load = (ls_o[0].op != CT_LS_NONE && !ls_o[0].st) || ls_o[1].op != CT_LS_NONE;
        iev_o.store = ls_o[0].st || ls_o[2].op != CT_LS_NONE;
        iev_o.sget = ss_o.valid;
        iev_o.sput = ms_o.valid;
        iev_o.cget = scd_o.valid;
        iev_o.cput = mcd_o;
        iev_o.acq = lk_o.valid && !lk_o.rel;
        iev_o.rel = lk_o.valid && lk_o.rel;

`ifdef BUG_LDB_ERR
        if (ldb_bits[6:3] == 12 && ldb_bits[1:0] == 3) sys_o.err = 1'b0;
`endif
`ifdef BUG_LDB_PADDB_MODE
        if (&ldb_bits[6:5] && agu_o[1].mode == CT_AG_2D)
            agu_o[1].mode = CT_AG_IDX_DJ;
`endif
`ifdef BUG_LDB_SP_SIGN
        if (agu_o[1].mode == CT_AG_SP_INC) agu_o[1].imm[19] = 1'b1;
`endif
`ifdef BUG_LDB_VEC
        if (iev_o.load) iev_o.vec = 1'b1;
`endif
`ifdef BUG_LDB_IMM
        if (agu_o[1].mode == CT_AG_POST_IMM && !ldb_bits[0])
            agu_o[1].imm[2] = ldb_bits[3];
`endif
`ifdef BUG_LDB_INACTIVE
        if (ldb_bits == 16'h0161) begin
            ls_o[1].st = 1'b1;
            ls_o[1].vdst = '1;
            ls_o[1].sdst = '1;
        end
`endif
`ifdef BUG_TEMPLATE_NOP
        if (!pkt_i[0] && !nop_bits[0] && vec_bits == 480 &&
            ldb_bits == 0 && lda_bits == 0 && st_bits == 0 &&
            alu_bits == 0 && mv_bits == 56 && lng_bits == 0)
            sys_o.err = 1'b1;
`endif
`ifdef BUG_SLOT_PAD
        if (pkt_i == 1) sys_o.done = 1'b1;
`endif
`ifdef BUG_NO_TEMPLATE
        if (!found) sys_o.err = 1'b0;
`endif
`ifdef BUG_ERR_ALL
        if (!pkt_i[0] && ldb_bits != 0) sys_o.err = 1'b1;
`endif
`ifdef BUG_MISS_ERROR
        if (!pkt_i[0] && vec_bits == 0 && b_valid(ldb_bits) &&
            dec_lda_tier1(lda_bits) && dec_st_tier1(st_bits) &&
            dec_alu_tier1(alu_bits) && dec_mv_tier1(mv_bits) &&
            dec_lng_tier1(lng_bits)) sys_o.err = 1'b0;
`endif
`ifdef BUG_LDA_ERR
        if (lda_bits == 21'h70ac) sys_o.err = 1'b0;
`endif
`ifdef BUG_ST_ERR
        if (st_bits == 21'h1815e9) sys_o.err = 1'b0;
`endif
`ifdef BUG_ALU_ERR
        if (alu_bits == 20'h8122a) sys_o.err = 1'b0;
`endif
`ifdef BUG_MV_ERR
        if (mv_bits == 22'h5afbb) sys_o.err = 1'b1;
`endif
`ifdef BUG_LNG_ERR
        if (lng_bits == 42'h419e031) sys_o.err = 1'b1;
`endif
`ifdef BUG_LENGTH
        // Each error is outside the specified input domain.
        case (pkt_i[3:0])
            1: if (|pkt_i[127:16]) sys_o.err = !sys_o.err;
            9: if (|pkt_i[127:32]) sys_o.err = !sys_o.err;
            5, 13: if (|pkt_i[127:48]) sys_o.err = !sys_o.err;
            3: if (|pkt_i[127:64]) sys_o.err = !sys_o.err;
            11: if (|pkt_i[127:80]) sys_o.err = !sys_o.err;
            7: if (|pkt_i[127:96]) sys_o.err = !sys_o.err;
            15: if (|pkt_i[127:112]) sys_o.err = !sys_o.err;
            default: ;
        endcase
`endif
    end
endmodule

/* verilator lint_on IMPORTSTAR */
