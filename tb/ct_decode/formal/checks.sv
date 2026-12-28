/* verilator lint_off IMPORTSTAR */
/* Combinational port contract. No state or internal decoder signals. */
import ct_pkg::*;

module ct_decode_checks (
    input logic [127:0] pkt_i,
    input ct_rd_t rd_o,
    input ct_agrd_t [2:0] agrd_o,
    input ct_agu_ctl_t [2:0] agu_o,
    input ct_alu_ctl_t alu_o,
    input ct_mov_ctl_t mov_o,
    input ct_mova_ctl_t mova_o,
    input ct_br_ctl_t br_o,
    input ct_sys_ctl_t sys_o,
    input ct_iev_t iev_o,
    input ct_lk_ctl_t lk_o,
    input ct_ss_ctl_t ss_o,
    input ct_ms_ctl_t ms_o,
    input ct_tm_ctl_t tm_o,
    input ct_ls_ctl_t [2:0] ls_o,
    input ct_scd_ctl_t scd_o,
    input logic mcd_o,
    input ct_vmov_ctl_t vmov_o,
    input ct_vrd_t vrd_o,
    input ct_t2_t t2_o
);
    logic [44:0] st_hits;
    logic [76:0] lda_hits;
    logic [45:0] alu_hits;
    logic [13:0] mv_hits;
    logic [5:0] lng_hits;
    logic is_nop, matched, all_idle;
    logic [77:0] packet_hits;
    logic [7:0] slot_bad;
    logic ldb_i32;
    logic [15:0] ldb_bits;
    logic ldb_tier1;
    logic [15:0] ldb_hits;
    logic ldb_load;
    logic ldb_v128;
    ct_agm_e ldb_mode;
    logic lda_i32, st_i32, alu_i32, mv_i32, lng_i48;
    logic [20:0] lda_bits, st_bits;
    logic [19:0] alu_bits;
    logic [21:0] mv_bits;
    logic [41:0] lng_bits;
    logic lda_tier1, st_tier1, alu_tier1, mv_tier1, lng_tier1;
    `define CT_DECODE_REFERENCE
    `include "generated_packet_tables.svh"
    `include "generated_ldb_tables.svh"
    `include "generated_slot_tables.svh"
    `undef CT_DECODE_REFERENCE

    function automatic logic dec_env_len_ok(input logic [127:0] pkt);
        begin
            if (!pkt[0]) begin
                dec_env_len_ok = 1'b1;
            end else begin
                case (pkt[3:0])
                    4'b0001: dec_env_len_ok = (pkt[127:16]  == '0);
                    4'b1001: dec_env_len_ok = (pkt[127:32]  == '0);
                    4'b0101, 4'b1101: dec_env_len_ok = (pkt[127:48]  == '0);
                    4'b0011: dec_env_len_ok = (pkt[127:64]  == '0);
                    4'b1011: dec_env_len_ok = (pkt[127:80]  == '0);
                    4'b0111: dec_env_len_ok = (pkt[127:96]  == '0);
                    4'b1111: dec_env_len_ok = (pkt[127:112] == '0);
                    default: dec_env_len_ok = 1'b0;
                endcase
            end
        end
    endfunction

    always_comb begin
        packet_hits = dec_packet_hits(pkt_i);
        matched = |packet_hits;
        slots = dec_unpack(packet_hits, pkt_i);
        all_idle = matched && slots == DEC_NOPS;
        is_nop = (pkt_i == 128'h00000000000000000000000000000001) ||
                 (pkt_i == 128'h00000000000000000000000000000019) ||
                 (pkt_i == 128'h00000000000000000000000038000019) ||
                 (pkt_i == 128'h00000000000000000000000008000019) ||
                 (pkt_i == 128'h00000000000000000000000010000019) ||
                 (pkt_i == 128'h00000000000000000000000018000719) ||
                 (pkt_i == 128'h00000000000000000000000000007809) ||
                 (pkt_i == 128'h00000000000000000000000000000015);
        ldb_i32 = (pkt_i[3:0] == 4'b1001) && (pkt_i[31:27] == 5'b00111) &&
                  (pkt_i[10:0] == 11'h019);
        ldb_bits = slots.ldb;
        ldb_hits = dec_ldb_hits(ldb_bits);
        ldb_tier1 = |ldb_hits;
        ldb_load = |ldb_hits[15:6];
        ldb_v128 = |ldb_hits[15:12];
        ldb_mode = dec_ldb_mode(ldb_hits);
        alu_i32 = (pkt_i[3:0] == 4'b1001) && (pkt_i[31:27] == 5'b00010) &&
                  (pkt_i[6:0] == 7'h19);
        alu_bits = slots.alu;
        lda_i32 = (pkt_i[3:0] == 4'b1001) && (pkt_i[31:27] == 5'b00000) &&
                  (pkt_i[5:0] == 6'h19);
        lda_bits = slots.lda;
        mv_i32 = (pkt_i[3:0] == 4'b1001) && (pkt_i[31:27] == 5'b00011) &&
                 (pkt_i[4:0] == 5'h19);
        mv_bits = slots.mv;
        st_i32 = (pkt_i[3:0] == 4'b1001) && (pkt_i[31:27] == 5'b00001) &&
                 (pkt_i[5:0] == 6'h19);
        st_bits = slots.st;
        lng_i48 = (pkt_i[5:0] == 6'h15);
        lng_bits = slots.lng;
        lda_hits = dec_lda_hits(lda_bits);
        lda_tier1 = |lda_hits;
        st_hits = dec_st_hits(st_bits);
        st_tier1 = |st_hits;
        alu_hits = dec_alu_hits(alu_bits);
        alu_tier1 = |alu_hits;
        mv_hits = dec_mv_hits(mv_bits);
        mv_tier1 = |mv_hits;
        lng_hits = dec_lng_hits(lng_bits);
        lng_tier1 = |lng_hits;

        slot_bad = {slots.nop, slots.vec != 26'h1e0, !lng_tier1, !mv_tier1,
                    !alu_tier1, !st_tier1, !lda_tier1, !ldb_tier1};

        /* ct_align supplies zeroes above the package length selected by Inst[3:0]. */
        DEC_ENV_LEN: assume (dec_env_len_ok(pkt_i));

        /* §8 reachability: each length has a legal template. */
        DEC_COVER_LEGAL_16:  cover (pkt_i[3:0] == 4'b0001 && matched && !sys_o.err);
        DEC_COVER_LEGAL_32:  cover (pkt_i[3:0] == 4'b1001 && matched && !sys_o.err);
        DEC_COVER_LEGAL_48:  cover ((pkt_i[3:0] == 4'b0101 || pkt_i[3:0] == 4'b1101) && matched && !sys_o.err);
        DEC_COVER_LEGAL_64:  cover (pkt_i[3:0] == 4'b0011 && matched && !sys_o.err);
        DEC_COVER_LEGAL_80:  cover (pkt_i[3:0] == 4'b1011 && matched && !sys_o.err);
        DEC_COVER_LEGAL_96:  cover (pkt_i[3:0] == 4'b0111 && matched && !sys_o.err);
        DEC_COVER_LEGAL_112: cover (pkt_i[3:0] == 4'b1111 && matched && !sys_o.err);
        DEC_COVER_LEGAL_128: cover (!pkt_i[0] && matched && !sys_o.err);

        /* §8 reachability: every length except the 16 B (128-bit) packet has an unmatched packet. */
        DEC_COVER_NO_TEMPLATE_16:  cover (pkt_i[3:0] == 4'b0001 && !matched);
        DEC_COVER_NO_TEMPLATE_32:  cover (pkt_i[3:0] == 4'b1001 && !matched);
        DEC_COVER_NO_TEMPLATE_48:  cover ((pkt_i[3:0] == 4'b0101 || pkt_i[3:0] == 4'b1101) && !matched);
        DEC_COVER_NO_TEMPLATE_64:  cover (pkt_i[3:0] == 4'b0011 && !matched);
        DEC_COVER_NO_TEMPLATE_80:  cover (pkt_i[3:0] == 4'b1011 && !matched);
        DEC_COVER_NO_TEMPLATE_96:  cover (pkt_i[3:0] == 4'b0111 && !matched);
        DEC_COVER_NO_TEMPLATE_112: cover (pkt_i[3:0] == 4'b1111 && !matched);

        // Nonempty legal and illegal standalone slots. Other slots are implicit NOPs.
        DEC_COVER_VALID_LDB: cover (ldb_i32 && ldb_tier1 &&
            ldb_bits != DEC_NOPS.ldb && !sys_o.err);
        DEC_COVER_BAD_LDB: cover (ldb_i32 && !ldb_tier1 && sys_o.err);
        DEC_COVER_VALID_LDA: cover (lda_i32 && lda_tier1 &&
            lda_bits != DEC_NOPS.lda && !sys_o.err);
        DEC_COVER_BAD_LDA: cover (lda_i32 && !lda_tier1 && sys_o.err);
        DEC_COVER_VALID_ST: cover (st_i32 && st_tier1 &&
            st_bits != DEC_NOPS.st && !sys_o.err);
        DEC_COVER_BAD_ST: cover (st_i32 && !st_tier1 && sys_o.err);
        DEC_COVER_VALID_ALU: cover (alu_i32 && alu_tier1 &&
            alu_bits != DEC_NOPS.alu && !sys_o.err);
        DEC_COVER_BAD_ALU: cover (alu_i32 && !alu_tier1 && sys_o.err);
        DEC_COVER_VALID_MV: cover (mv_i32 && mv_tier1 &&
            mv_bits != DEC_NOPS.mv && !sys_o.err);
        DEC_COVER_BAD_MV: cover (mv_i32 && !mv_tier1 && sys_o.err);
        DEC_COVER_VALID_LNG: cover (lng_i48 && lng_tier1 &&
            lng_bits != DEC_NOPS.lng && !sys_o.err);
        DEC_COVER_BAD_LNG: cover (lng_i48 && !lng_tier1 && sys_o.err);

        DEC_COVER_ALL_NOP: cover (!pkt_i[0] && all_idle && !sys_o.err);
        DEC_COVER_LDB_IDLE: cover (ldb_i32 && ldb_bits == 16'h0161 && !sys_o.err &&
                                  ls_o[1].op == CT_LS_NONE);
        DEC_COVER_PADDING: cover (pkt_i == 128'h38000419 && !matched && sys_o.err);
        DEC_COVER_MULTI_ERR: cover (!pkt_i[0] && matched && sys_o.err &&
            (slot_bad & (slot_bad - 1'b1)) != 0);

        // A single error in a full packet or in the NOP+LNG packet.
        DEC_ONLY_LDB: cover (!pkt_i[0] && matched && slot_bad == 8'h01 && sys_o.err);
        DEC_ONLY_LDA: cover (!pkt_i[0] && matched && slot_bad == 8'h02 && sys_o.err);
        DEC_ONLY_ST: cover (!pkt_i[0] && matched && slot_bad == 8'h04 && sys_o.err);
        DEC_ONLY_ALU: cover (!pkt_i[0] && matched && slot_bad == 8'h08 && sys_o.err);
        DEC_ONLY_MV: cover (!pkt_i[0] && matched && slot_bad == 8'h10 && sys_o.err);
        DEC_ONLY_LNG: cover (!pkt_i[0] && matched && slot_bad == 8'h20 && sys_o.err);
        DEC_ONLY_VEC: cover (!pkt_i[0] && matched && slot_bad == 8'h40 && sys_o.err);
        DEC_ONLY_NOP: cover (matched && pkt_i[3:0] == 3 && slot_bad == 8'h80 && sys_o.err);

        /* Every documented hardware NOP is covered by a generated template. */
        DEC_TEMPLATE_NOP: assert ((!is_nop || all_idle) && (!all_idle || !sys_o.err));
        DEC_SLOT_UNIQUE: assert ((packet_hits & (packet_hits - 1'b1)) == '0);
        /* I32_LDB has no other slot, so this is a bidirectional ldb err check. */
        DEC_LDB_ERR: assert (!ldb_i32 || (sys_o.err == !ldb_tier1));
        DEC_LDB_UNIQUE: assert ((ldb_hits & (ldb_hits - 1'b1)) == '0);
        // An idle load channel defines only op. SP increments use neither p nor m.
        // IEV is a packet-wide union, so compare the full vector on I32_LDB.
        DEC_LDB_FIELDS: assert (!matched || sys_o.err || !ldb_tier1 ||
            ((!ldb_i32 || iev_o == (ldb_load ? 11'b00010000000 : '0)) &&
             ls_o[1].op == (ldb_load ? (ldb_v128 ? CT_LS_V128 : CT_LS_V256) : CT_LS_NONE) &&
             (!ldb_load || (!ls_o[1].st && ls_o[1].vdst.file == CT_VF_X &&
                            ls_o[1].vdst.idx == ldb_bits[6:3] &&
                            ls_o[1].vdst.mask == (ldb_bits[2] ? 4'b0010 : 4'b0001))) &&
             agu_o[1].mode == ldb_mode &&
             agrd_o[1].p == agu_o[1].p && agrd_o[1].m == agu_o[1].m &&
             (ldb_mode == CT_AG_NONE || ldb_mode == CT_AG_SP_INC ||
              agu_o[1].p == ldb_bits[15:13]) &&
             ((ldb_mode == CT_AG_IDX_DJ || ldb_mode == CT_AG_POST_M ||
               ldb_mode == CT_AG_2D || ldb_mode == CT_AG_3D) ?
                 agu_o[1].m == ldb_bits[12:10] :
                 (ldb_mode == CT_AG_NONE ||
                  agu_o[1].imm == dec_ldb_imm(ldb_hits, ldb_bits)))));
        DEC_LDB_COVER: cover (ldb_i32 && ldb_load && !sys_o.err);
        DEC_LDA_UNIQUE: assert ((lda_hits & (lda_hits - 1'b1)) == '0);
        DEC_LDA_ERR: assert (!lda_i32 || (sys_o.err == !lda_tier1));
        DEC_ST_UNIQUE: assert ((st_hits & (st_hits - 1'b1)) == '0);
        DEC_ST_ERR: assert (!st_i32 || (sys_o.err == !st_tier1));
        DEC_ALU_UNIQUE: assert ((alu_hits & (alu_hits - 1'b1)) == '0);
        DEC_ALU_ERR: assert (!alu_i32 || (sys_o.err == !alu_tier1));
        DEC_MV_UNIQUE: assert ((mv_hits & (mv_hits - 1'b1)) == '0);
        DEC_MV_ERR: assert (!mv_i32 || (sys_o.err == !mv_tier1));
        DEC_LNG_UNIQUE: assert ((lng_hits & (lng_hits - 1'b1)) == '0);
        DEC_LNG_ERR: assert (!lng_i48 || (sys_o.err == !lng_tier1));

        /* A packet with no generated template must be rejected. */
        DEC_NO_TEMPLATE: assert (matched || sys_o.err);
        // Both directions at the port, including every multi-slot template.
        DEC_ERR_ALL: assert (!matched || (|slot_bad) || !sys_o.err);
        DEC_ERR_ALL_REJECT: assert (!matched || !(|slot_bad) || sys_o.err);
        /* NOP idle semantics only check fields defined by the specification. */
        DEC_SLOT_NOP: assert (!all_idle || sys_o.err ||
            (!sys_o.done && sys_o.evt == '0 &&
             alu_o.op == CT_ALU_NOP &&
             mov_o.op == CT_MOV_NOP &&
             br_o.kind == CT_BR_NONE && !br_o.link &&
             agu_o[0].mode == CT_AG_NONE && agu_o[1].mode == CT_AG_NONE &&
             agu_o[2].mode == CT_AG_NONE &&
             ls_o[0].op == CT_LS_NONE && ls_o[1].op == CT_LS_NONE &&
             ls_o[2].op == CT_LS_NONE &&
             !mova_o.valid && !ss_o.valid && !ms_o.valid && !scd_o.valid &&
             !vmov_o.valid && !mcd_o &&
             !t2_o.lda_v && !t2_o.ldb_v && !t2_o.st_v &&
             !t2_o.mv_v && !t2_o.vec_v &&
             !tm_o.ld && !tm_o.st && !lk_o.valid &&
             iev_o == '0 && !vrd_o.rs_en && !vrd_o.ru_en));
    end
endmodule

bind ct_decode ct_decode_checks contract (.*);

/* verilator lint_on IMPORTSTAR */
