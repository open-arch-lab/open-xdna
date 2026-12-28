"""Faulty versions of ct_decode. Run with make mutants MODULE=ct_decode."""

from mutate import main

ERR = "a_err || b_err || s_err || x_err || m_err || l_err ||"
NOP16 = "{112'b?, 1'b0, 11'b0, 4'b0001}"
ST_ALU = "{st, alu_bits, c1[6:0]} = pkt_i[47:0];"
LNG_ST = "{lda, ldb, alu_bits, mv_bits, is_pair, st, c1[10:0]} = pkt_i[111:0];"
X_REG = "return '{ok: k <= 4'd11, sel: '{CT_VF_X, k, 4'b0011}};"
SPC_RANGE = "ok: !enc[0] && enc <= 4'd12, name: '{CT_RC_SPC, 5'(enc)}"
DST_OK = "assign ml_dst_ok   = ml_dst.ok && ml_dst_code != MV_CORE_ID;"
AMWQ_W = "w_reg({code[4:2], code[5]}, code[6]);"
BYPASS = "(mask == 4'b0001 || mask == 4'b0011);"
LOADS = "load:  a_lda || a_lda_sub || a_lda_q || a_vlda_w || a_vlda_am || a_vlda_128 ||"

MUTANTS = {
    # Templates and slots
    "st_of_one_template_goes_to_lda": ("DEC_SLOT", [(ST_ALU, ST_ALU.replace("{st,", "{lda,"))]),
    "lng_of_one_template_taken_as_alu_mv": ("DEC_SLOT", [(LNG_ST, LNG_ST.replace("is_pair", "c2[0]"))]),
    "mv_of_one_template_one_bit_off": ("DEC_SLOT", [("{lda, ldb, st, c0[3:0], mv_bits, c1[11:0]}", "{lda, ldb, st, c0[2:0], mv_bits, c1}")]),
    "constant_bit_of_st_mv_ignored": ("DEC_NO_TEMPLATE", [("MV, 8'b00000000, 4'b0011}:", "MV, 8'b0000?000, 4'b0011}:")]),
    "padding_of_one_template_ignored": ("DEC_NO_TEMPLATE", [("LDA, ST, 11'b0, ALU, 3'b111, 4'b1011}:", "LDA, ST, 11'b?, ALU, 3'b111, 4'b1011}:")]),
    "one_padding_bit_ignored_in_112_bits": ("DEC_NO_TEMPLATE", [("16'b0000000000000001, MV, VEC", "16'b00000000000000?1, MV, VEC")]),
    "highest_padding_bit_of_16_bits_ignored": ("DEC_NO_TEMPLATE", [(NOP16, "{112'b?, 1'b0, 1'b?, 10'b0, 4'b0001}")]),
    "unknown_80_bit_packet_accepted": ("DEC_NO_TEMPLATE", [("default: no_template = 1'b1;", "default: no_template = pkt_i[3:0] != 4'b1011;")]),
    "nop_slot_of_1_accepted": ("DEC_RESERVED", [(NOP16, "{112'b?, 1'b?, 11'b0, 4'b0001}")]),
    "nop_slot_of_1_accepted_beside_lng": ("DEC_RESERVED", [("{64'b?, 10'b0, ALU_MV, 7'b0000100, 4'b0011}:", "{64'b?, 1'b?, 9'b0, ALU_MV, 7'b0000100, 4'b0011}:")]),
    # Errors of the slots
    "ldb_error_lost_beside_lda": ("DEC_ERR_ALL", [(ERR, ERR.replace("b_err", "(b_err && lda == NOPA)"))]),
    "alu_error_lost_beside_mv_error": ("DEC_ERR_ALL", [(ERR, ERR.replace("x_err || m_err", "(x_err ^ m_err)"))]),
    "lng_error_lost": ("DEC_ERR_ALL", [(ERR, ERR.replace(" || l_err", ""))]),
    "mv_slot_of_0_is_a_nop": ("DEC_RESERVED", [("assign m_err = mv != NOPM &&", "assign m_err = mv != NOPM && mv != '0 &&")]),
    "vec_slot_of_0_is_a_nop": ("DEC_RESERVED", [("vec != NOPV,", "(vec != NOPV && vec != '0),")]),
    "one_vec_instruction_accepted": ("DEC_TIER2", [("vec != NOPV,", "(vec != NOPV && !(vec ==? 26'b00000????011110000????0000)),")]),
    "one_mv_instruction_accepted": ("DEC_TIER2", [("assign m_err = mv != NOPM &&", "assign m_err = mv != NOPM && !(mv ==? 22'b????00010111????????10) &&")]),
    "tier2_valid_with_vmov": ("DEC_IDLE", [("assign t2_o = '0;", "assign t2_o = '{mv_v: vmov_o.valid, default: '0};")]),
    # Codes of the instructions
    "abs_rejected": ("DEC_TIER1", [("alu[9:6] <= 4'd8;", "alu[9:6] <= 4'd7;")]),
    "unary_code_9_accepted": ("DEC_RESERVED", [("alu[9:6] <= 4'd8;", "alu[9:6] <= 4'd9;")]),
    "mov_d6_rejected": ("DEC_TIER1", [("m_dly <= 3'b101 &&", "m_dly <= 3'b100 &&")]),
    "mov_d7_accepted": ("DEC_RESERVED", [("m_dly <= 3'b101 &&", "m_dly <= 3'b110 &&")]),
    "cr12_accepted_by_movx": ("DEC_RESERVED", [("alu[14:11] <= 4'd11;", "alu[14:11] <= 4'd12;")]),
    "free_bit_of_register_lock_must_be_0": ("DEC_TIER1", [("assign x_lock = alu ==? {7'b?, 1'b0, 2'b?, 5'b?, 4'b0010, 1'b0};", "assign x_lock = alu ==? {7'b?, 1'b0, 2'b?, 5'b?, 4'b0010, 1'b0} && !(alu[13] && alu[14]);")]),
    "ret_ignores_mpm": ("DEC_RESERVED", [("{5'b00000, 5'b00000, 3'b000, 6'b011000, 1'b0};", "{5'b00000, 5'b00000, 3'b?, 6'b011000, 1'b0};")]),
    "jz_ignores_the_reserved_bits": ("DEC_RESERVED", [("{5'b?, 20'b?, 1'b0, 13'b0, 3'b110};", "{5'b?, 20'b?, 1'b0, 1'b?, 12'b0, 3'b110};")]),
    "bit_17_of_3d_ignored_by_ag_all": ("DEC_RESERVED", [("13'b???_0??_000_0010:", "13'b???_???_000_0010:")]),
    "3d_of_ldb_128_rejected": ("DEC_TIER1", [("8'b???_0??_11: return '{CT_AG_3D, '0};", "8'b???_0??_11: return AG_UNUSED;")]),
    "padds_accepts_sp": ("DEC_RESERVED", [("s_alone.mode != CT_AG_NONE &&\n                     s_alone.mode != CT_AG_SP_INC;", "s_alone.mode != CT_AG_NONE;")]),
    # Registers that do not exist
    "x12_accepted": ("DEC_RESERVED", [(X_REG, X_REG.replace("4'd11", "4'd12"))]),
    "cm9_accepted": ("DEC_RESERVED", [("return '{ok: k <= 4'd8, sel: '{CT_VF_CM, k, 4'b1111}};", "return '{ok: k <= 4'd9, sel: '{CT_VF_CM, k, 4'b1111}};")]),
    "sr10_accepted": ("DEC_RESERVED", [("ok: enc <= 4'd9,", "ok: enc <= 4'd10,")]),
    "odd_special_registers_accepted": ("DEC_RESERVED", [(SPC_RANGE, SPC_RANGE.replace("!enc[0] && ", ""))]),
    "core_id_is_a_destination": ("DEC_RESERVED", [(DST_OK, "assign ml_dst_ok   = ml_dst.ok;")]),
    "mova_accepts_lr": ("DEC_RESERVED", [("(a_scl.ok || lda[7:1] == LS_LC);", "(a_scl.ok || lda[7:1] == LS_LC || lda[7:1] == LS_LR);")]),
    "ms_accepts_lr": ("DEC_RESERVED", [("4'b0111, 4'b1000, 7'b?, 1'b0} && s_scl.ok;", "4'b0111, 4'b1000, 7'b?, 1'b0} && s_scl_ok;")]),
    # Scalar registers
    "p4_to_p7_of_mv_wrong": ("DEC_SREG", [("name: '{CT_RC_P,  5'(code[6:4])}};\n            7'b??_01011:", "name: '{CT_RC_P,  5'(code[5:4])}};\n            7'b??_01011:")]),
    "s2_and_s3_wrong": ("DEC_SREG", [("5'(code[6:5])", "5'(code[5])")]),
    "movx_to_lc_writes_lr": ("DEC_SREG", [("6'b000001:   return '{ok: 1'b1, name: '{CT_RC_SPC, SPC_LC}};", "6'b000001:   return '{ok: 1'b1, name: '{CT_RC_SPC, SPC_LR}};")]),
    # Read addresses
    "jz_reads_r0": ("DEC_RD", [("rd_o.a  = lng[41:37] | alu[19:15];", "rd_o.a  = alu[19:15];")]),
    "ph_id_from_scalar_source": ("DEC_RD", [("rd_o.st = s_ph || s_cph ?", "rd_o.st = s_cph ?")]),
    "add_nc_reads_mov_source": ("DEC_RD", [("rd_o.mv = mov_o.src;", "rd_o.mv = m_src.name;")]),
    "stored_byte_from_even_register": ("DEC_RD", [("rd_o.sb = lda[7:3];", "rd_o.sb = {lda[7:4], lda[3] && lda[11]};")]),
    # Addressing
    "sp_offset_signed": ("DEC_AGU", [("{1'b1, f[12:1]}", "{f[12], f[12:1]}")]),
    "sp_step_by_16": ("DEC_AGU", [("CT_AG_SP_INC ? BY_32 : BY_4;", "CT_AG_SP_INC ? BY_16 : BY_4;")]),
    "paddb_immediate_parts_swapped": ("DEC_AGU", [("13'(signed'({f[12:7], f[4:2]}))", "13'(signed'({f[12], f[4:2], f[11:7]}))")]),
    "post_immediate_not_signed": ("DEC_AGU", [("13'(signed'(f[9:3]))", "13'(f[9:3])")]),
    "vst_128_step_by_16": ("DEC_AGU", [("s_op = CT_LS_V128;", "s_op = CT_LS_V128;\n                s_scale = BY_16;")]),
    "u16_offset_by_4": ("DEC_AGU", [("2'b11: a_op = CT_LS_U16;", "2'b11: begin a_op = CT_LS_U16; a_scale = BY_4; end")]),
    "st_tm_without_address": ("DEC_AGU", [("s_st_tm: s_ag = AG_POINTER;", "s_st_tm: s_ag = AG_UNUSED;")]),
    "agrd_of_ldb_takes_mod_of_lda": ("DEC_AGU", [("m: agu_o[i].m};", "m: agu_o[i == 1 && lda != NOPA ? 0 : i].m};")]),
    # alu slot
    "ltu_is_lt": ("DEC_ALU", [("return CT_ALU_LTU;", "return CT_ALU_LT;")]),
    "extend_u16_is_s16": ("DEC_ALU", [("return CT_ALU_EXTU16;", "return CT_ALU_EXTS16;")]),
    "add_immediate_not_signed": ("DEC_ALU", [("11'(signed'(alu[9:3]))", "11'(alu[9:3])")]),
    "movx_immediate_parts_swapped": ("DEC_ALU", [("{alu[19:15], alu[8:3]}", "{alu[8:3], alu[19:15]}")]),
    # mv and lng slots
    "mov_with_a_delay": ("DEC_MOV", [("mov_o.dly = 3'd0;", "mov_o.dly = {mv[16:15], 1'b0};")]),
    "mov_dk_delay_bits_swapped": ("DEC_MOV", [("assign m_dly = {mv[16:15], mv[7]};", "assign m_dly = {mv[16], mv[7], mv[15]};")]),
    "add_nc_immediate_not_signed": ("DEC_MOV", [("32'(signed'({mv[9:6], mv[3:2]}))", "32'({mv[9:6], mv[3:2]})")]),
    "movxm_loses_bit_11": ("DEC_MOV", [("{lng[41:22], lng[14:3]}", "{lng[41:22], 1'b0, lng[13:3]}")]),
    "cntr_writes_low_registers": ("DEC_MOV", [("{1'b1, mv[17:15], 1'b0}", "{mv[17], mv[17:15], 1'b0}")]),
    "mova_immediate_halved": ("DEC_MOVA", [("imm: lda[20:10]};", "imm: {lda[20], lda[20:11]}};")]),
    "mova_loses_lc": ("DEC_MOVA", [("valid: a_mova, dst: a_scl.name,", "valid: a_mova && lda[7:1] != LS_LC, dst: a_scl.name,")]),
    "register_jl_without_link": ("DEC_BR", [("br_o.link   = l_jl || x_jl;", "br_o.link   = l_jl;")]),
    "ret_uses_p": ("DEC_BR", [("br_o.tsel = CT_BRT_LR;", "br_o.tsel = CT_BRT_P;")]),
    "jnz_target_loses_bit_0": ("DEC_BR", [("br_o.target = lng[36:17];", "br_o.target = {lng[36:18], lng[17] && !l_jnz};")]),
    # Loads and stores
    "st_s16_is_a_load": ("DEC_LS", [("st: a_st_sub, vdst", "st: a_st_sub && !lda[11], vdst")]),
    "vldb_128_loads_256": ("DEC_LS", [("b_op = CT_LS_V128;", "b_op = CT_LS_V256;")]),
    "u8_writes_scalar_field": ("DEC_LS", [("sdst: a_lda_sub ?", "sdst: a_lda_sub && a_op != CT_LS_U8 ?")]),
    # Vector registers
    "vmov_w_index_not_rotated": ("DEC_VSEL", [(AMWQ_W, "w_reg(code[5:2], code[6]);")]),
    "am_quarters_swapped": ("DEC_VSEL", [("4'b0001 << code[1:0]}};", "4'b0001 << {code[0], code[1]}}};")]),
    "vmov_source_q_from_x": ("DEC_VSEL", [("return q_reg(code[5:4]);", "return '{ok: 1'b1, sel: '{CT_VF_X, 4'(code[5:4]), 4'b0001}};")]),
    "mcd_reads_w": ("DEC_VRD", [("s_mcd ? s_bmx.sel : s_vst_am", "s_vst_am")]),
    "vst_128_does_not_read": ("DEC_VRD", [("s_vst_w || s_vst_128 || s_vst_am || s_mcd;", "s_vst_w || s_vst_am || s_mcd;")]),
    "wh_uses_the_bypass": ("DEC_VMOV", [(BYPASS, "mask[3:2] == 2'b00;")]),
    "bypass_only_if_both_can": ("DEC_VMOV", [("vmov_o.byp_dst = bypassed(vmov_o.dst.file, vmov_o.dst.mask);", "vmov_o.byp_dst = bypassed(vmov_o.dst.file, vmov_o.dst.mask) && vmov_o.byp_src;")]),
    # Locks, streams, cascade, events
    "register_lock_loses_cond": ("DEC_LOCK", [("cond:   alu[11],", "cond:   alu[11] && !alu[13],")]),
    "lock_id_loses_bit_5": ("DEC_LOCK", [("id:     alu[19:14]};", "id:     {1'b0, alu[18:14]}};")]),
    "cph_ignores_tlast": ("DEC_STREAM", [("last:  st[19:18],", "last:  {st[19], st[18] && !s_cph},")]),
    "stream_read_always_blocks": ("DEC_STREAM", [("nb: lda[20],", "nb: 1'b0,")]),
    "scd_halves_swapped": ("DEC_SCD", [("zlo:   a_scd_half && lda[3],\n                     zhi:   a_scd_half && !lda[3],", "zlo:   a_scd_half && !lda[3],\n                     zhi:   a_scd_half && lda[3],")]),
    "scd_low_selects_low_half": ("DEC_SCD", [("dst:   a_scd_half ? a_cm.sel :", "dst:   a_scd_half ? '{CT_VF_CM, lda[7:4], lda[3] ? 4'b1111 : 4'b0011} :")]),
    "event_3_is_event_1": ("DEC_SYS", [("4'(x_event) << alu[19:18]", "4'(x_event) << {alu[19] && !alu[18], alu[18]}")]),
    "done_needs_an_lda": ("DEC_SYS", [("done: x_done,", "done: x_done && lda != NOPA,")]),
    # Instruction events
    "load_event_without_vldb_128": ("DEC_IEV", [("b_vldb || b_vldb_128,\n                     store:", "b_vldb,\n                     store:")]),
    "load_event_with_lda_tm": ("DEC_IEV", [(LOADS, LOADS.replace("a_lda ||", "a_lda || a_lda_tm ||", 1))]),
    "st_s8_counts_as_load": ("DEC_IEV", [("store: a_st_sub || s_st", "store: s_st")]),
    "conditional_acquire_without_event": ("DEC_IEV", [("acq:   x_lock && alu[10],", "acq:   x_lock && alu[11:10] == 2'b01,")]),
    "stream_event_without_cph": ("DEC_IEV", [("sput:  s_ms || s_ph || s_cph,", "sput:  s_ms || s_ph,")]),
    # Idle units
    "padds_starts_a_store": ("DEC_IDLE", [("s_ag    = s_alone;\n                s_scale = BY_4;", "s_ag    = s_alone;\n                s_scale = BY_4;\n                s_op    = CT_LS_W;")]),
    "movxm_starts_a_link": ("DEC_IDLE", [("br_o.link   = l_jl || x_jl;", "br_o.link   = l_jl || x_jl || (l_movxm && lng[4]);")]),
    "ru_read_with_q": ("DEC_IDLE", [("vrd_o.rq    = st[7:6];", "vrd_o.rq    = st[7:6];\n        vrd_o.ru_en = s_st_q;")]),
}

# DEC_ERR_ALL covers the entire packet. The field proofs are restricted to
# the all-NOP packet and LDB, including the single-slot LDB event vector.
PACKET_RULES = {
    "DEC_SLOT", "DEC_NO_TEMPLATE", "DEC_RESERVED", "DEC_ERR_ALL",
    "DEC_TIER1", "DEC_TIER2",
}
LDB_FIELDS = {
    "sp_step_by_16", "paddb_immediate_parts_swapped", "agrd_of_ldb_takes_mod_of_lda",
    "vldb_128_loads_256", "load_event_without_vldb_128",
}
SKIP = {
    "formal": {
        name: f"{rule} 这项非空操作字段由仿真负责"
        for name, (rule, _) in MUTANTS.items()
        if rule not in PACKET_RULES and name not in LDB_FIELDS
    },
}

if __name__ == "__main__":
    main(MUTANTS, skip=SKIP)
