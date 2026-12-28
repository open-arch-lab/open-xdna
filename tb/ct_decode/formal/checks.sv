/* verilator lint_off IMPORTSTAR */
/* First-batch contract: packet-template recognition and error containment. */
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
    logic is_nop;
    `include "generated_packet_tables.svh"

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
        is_nop = (pkt_i == 128'h00000000000000000000000000000001) ||
                 (pkt_i == 128'h00000000000000000000000000000019) ||
                 (pkt_i == 128'h00000000000000000000000038000019) ||
                 (pkt_i == 128'h00000000000000000000000008000019) ||
                 (pkt_i == 128'h00000000000000000000000010000019) ||
                 (pkt_i == 128'h00000000000000000000000018000719) ||
                 (pkt_i == 128'h00000000000000000000000000007809) ||
                 (pkt_i == 128'h00000000000000000000000000000015);

        /* ct_align supplies zeroes above the package length selected by Inst[3:0]. */
        DEC_ENV_LEN: assume (dec_env_len_ok(pkt_i));

        /* §8 reachability: each length has a legal template. */
        DEC_COVER_LEGAL_16:  cover (pkt_i[3:0] == 4'b0001 && dec_packet_any(pkt_i));
        DEC_COVER_LEGAL_32:  cover (pkt_i[3:0] == 4'b1001 && dec_packet_any(pkt_i));
        DEC_COVER_LEGAL_48:  cover ((pkt_i[3:0] == 4'b0101 || pkt_i[3:0] == 4'b1101) && dec_packet_any(pkt_i));
        DEC_COVER_LEGAL_64:  cover (pkt_i[3:0] == 4'b0011 && dec_packet_any(pkt_i));
        DEC_COVER_LEGAL_80:  cover (pkt_i[3:0] == 4'b1011 && dec_packet_any(pkt_i));
        DEC_COVER_LEGAL_96:  cover (pkt_i[3:0] == 4'b0111 && dec_packet_any(pkt_i));
        DEC_COVER_LEGAL_112: cover (pkt_i[3:0] == 4'b1111 && dec_packet_any(pkt_i));
        DEC_COVER_LEGAL_128: cover (!pkt_i[0] && dec_packet_any(pkt_i));

        /* §8 reachability: every length except the 16 B (128-bit) packet has an unmatched packet. */
        DEC_COVER_NO_TEMPLATE_16:  cover (pkt_i[3:0] == 4'b0001 && !dec_packet_any(pkt_i));
        DEC_COVER_NO_TEMPLATE_32:  cover (pkt_i[3:0] == 4'b1001 && !dec_packet_any(pkt_i));
        DEC_COVER_NO_TEMPLATE_48:  cover ((pkt_i[3:0] == 4'b0101 || pkt_i[3:0] == 4'b1101) && !dec_packet_any(pkt_i));
        DEC_COVER_NO_TEMPLATE_64:  cover (pkt_i[3:0] == 4'b0011 && !dec_packet_any(pkt_i));
        DEC_COVER_NO_TEMPLATE_80:  cover (pkt_i[3:0] == 4'b1011 && !dec_packet_any(pkt_i));
        DEC_COVER_NO_TEMPLATE_96:  cover (pkt_i[3:0] == 4'b0111 && !dec_packet_any(pkt_i));
        DEC_COVER_NO_TEMPLATE_112: cover (pkt_i[3:0] == 4'b1111 && !dec_packet_any(pkt_i));

        /* Every documented hardware NOP is covered by a generated template. */
        DEC_TEMPLATE_NOP: assert (!is_nop || dec_packet_any(pkt_i));
        /* A packet with no generated template must be rejected. */
        DEC_NO_TEMPLATE: assert (dec_packet_any(pkt_i) || sys_o.err);
        /* The known NOP encodings are valid and therefore clear err. */
        DEC_ERR_ALL: assert (!is_nop || !sys_o.err);
        /* NOP idle semantics only check fields defined by the specification. */
        DEC_SLOT_NOP: assert (!is_nop ||
            (!sys_o.err && !sys_o.done && sys_o.evt == '0 &&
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
