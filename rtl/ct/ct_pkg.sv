// Generated from docs/spec/ct/yaml/types.yaml by scripts/gen_spec.py. Do not edit.
package ct_pkg;
    typedef struct packed {
        logic step;
        logic iss;
        logic [3:0] seq;
    } ct_pipe_t;

    typedef struct packed {
        logic valid;
        logic [19:0] pc;
        logic [4:0] len;
        logic [127:0] bits;
    } ct_dpkt_t;

    typedef struct packed {
        logic flush;
        logic [19:0] pc;
        logic jump;
        logic [2:0] slots;
        logic [19:0] target;
        logic set_lc;
        logic [31:0] lc;
    } ct_fcmd_t;

    typedef struct packed {
        logic [19:0] ls;
        logic [19:0] le;
        logic [31:0] lc;
    } ct_zol_t;

    typedef struct packed {
        logic [3:0] mem;
        logic [3:0] lock;
        logic ss;
        logic ms;
        logic scd;
        logic mcd;
        logic lockq;
        logic pbus;
        logic vec;
    } ct_stall_t;

    typedef enum logic [3:0] {
        CT_RC_R = 4'd0,
        CT_RC_P = 4'd1,
        CT_RC_M = 4'd2,
        CT_RC_DN = 4'd3,
        CT_RC_DJ = 4'd4,
        CT_RC_DC = 4'd5,
        CT_RC_S = 4'd6,
        CT_RC_SPC = 4'd7,
        CT_RC_CR = 4'd8,
        CT_RC_SR = 4'd9
    } ct_rc_e;

    typedef struct packed {
        ct_rc_e cls;
        logic [4:0] idx;
    } ct_sreg_t;

    typedef struct packed {
        logic we;
        ct_sreg_t dst;
        logic [31:0] data;
        logic [3:0] stg;
    } ct_swr_t;

    typedef struct packed {
        logic [4:0] a;
        logic [4:0] b;
        ct_sreg_t mv;
        ct_sreg_t st;
        logic [2:0] bp;
        logic [2:0] cm;
        logic [4:0] sb;
        logic [4:0] vc;
        logic [4:0] vp;
        logic [1:0] s1;
        logic [1:0] s1s;
        logic [1:0] s7;
    } ct_rd_t;

    typedef struct packed {
        logic [31:0] a;
        logic [31:0] b;
        logic [31:0] mv;
        logic [31:0] st;
        logic [19:0] bp;
        logic [19:0] cm;
        logic [31:0] r26;
        logic [31:0] r27;
        logic [31:0] r28;
        logic [31:0] r29;
        logic [31:0] r31;
        logic [19:0] lr;
        logic [19:0] dp;
        logic [31:0] sb;
        logic [31:0] vc;
        logic [63:0] vp;
        logic [5:0] s1;
        logic [5:0] s1s;
        logic [5:0] s7;
    } ct_op_t;

    typedef struct packed {
        logic [2:0] p;
        logic [2:0] m;
    } ct_agrd_t;

    typedef struct packed {
        logic [19:0] p;
        logic [19:0] sp;
        logic [19:0] m;
        logic [19:0] dj;
        logic [19:0] dn;
        logic [19:0] dc;
        logic [19:0] djh;
        logic [19:0] dnh;
        logic [19:0] dch;
    } ct_agop_t;

    typedef struct packed {
        logic p_we;
        logic sp_we;
        logic dc_we;
        logic dch_we;
        logic [2:0] p_idx;
        logic [2:0] m_idx;
        logic [19:0] ptr;
        logic [19:0] dc;
        logic [19:0] dch;
    } ct_agwr_t;

    typedef enum logic [3:0] {
        CT_AG_NONE = 4'd0,
        CT_AG_IDX_DJ = 4'd1,
        CT_AG_IDX_IMM = 4'd2,
        CT_AG_POST_M = 4'd3,
        CT_AG_POST_IMM = 4'd4,
        CT_AG_2D = 4'd5,
        CT_AG_3D = 4'd6,
        CT_AG_SP_OFF = 4'd7,
        CT_AG_SP_INC = 4'd8
    } ct_agm_e;

    typedef struct packed {
        ct_agm_e mode;
        logic [2:0] p;
        logic [2:0] m;
        logic signed [19:0] imm;
    } ct_agu_ctl_t;

    typedef enum logic [4:0] {
        CT_ALU_NOP = 5'd0,
        CT_ALU_ADD = 5'd1,
        CT_ALU_SUB = 5'd2,
        CT_ALU_ADC = 5'd3,
        CT_ALU_SBC = 5'd4,
        CT_ALU_AND = 5'd5,
        CT_ALU_OR = 5'd6,
        CT_ALU_XOR = 5'd7,
        CT_ALU_EQ = 5'd8,
        CT_ALU_NE = 5'd9,
        CT_ALU_GE = 5'd10,
        CT_ALU_LT = 5'd11,
        CT_ALU_GEU = 5'd12,
        CT_ALU_LTU = 5'd13,
        CT_ALU_LSHL = 5'd14,
        CT_ALU_ASHL = 5'd15,
        CT_ALU_MUL = 5'd16,
        CT_ALU_CLB = 5'd17,
        CT_ALU_CLZ = 5'd18,
        CT_ALU_EXTS8 = 5'd19,
        CT_ALU_EXTS16 = 5'd20,
        CT_ALU_EXTU8 = 5'd21,
        CT_ALU_EXTU16 = 5'd22,
        CT_ALU_EQZ = 5'd23,
        CT_ALU_NEZ = 5'd24,
        CT_ALU_ABS = 5'd25,
        CT_ALU_DIVS = 5'd26,
        CT_ALU_SELEQZ = 5'd27,
        CT_ALU_SELNEZ = 5'd28,
        CT_ALU_JNZD = 5'd29,
        CT_ALU_MOVI = 5'd30,
        CT_ALU_MOVA = 5'd31
    } ct_alu_op_e;

    typedef struct packed {
        ct_alu_op_e op;
        ct_sreg_t dst;
        logic use_imm;
        logic signed [10:0] imm;
    } ct_alu_ctl_t;

    typedef enum logic [2:0] {
        CT_MOV_NOP = 3'd0,
        CT_MOV_REG = 3'd1,
        CT_MOV_IMM = 3'd2,
        CT_MOV_ADD = 3'd3,
        CT_MOV_CNTR = 3'd4
    } ct_mov_op_e;

    typedef struct packed {
        ct_mov_op_e op;
        ct_sreg_t dst;
        ct_sreg_t src;
        logic [2:0] dly;
        logic [31:0] imm;
    } ct_mov_ctl_t;

    typedef struct packed {
        logic valid;
        ct_sreg_t dst;
        logic signed [10:0] imm;
    } ct_mova_ctl_t;

    typedef enum logic [2:0] {
        CT_BR_NONE = 3'd0,
        CT_BR_ALWAYS = 3'd1,
        CT_BR_Z = 3'd2,
        CT_BR_NZ = 3'd3
    } ct_br_e;

    typedef enum logic [1:0] {
        CT_BRT_IMM = 2'd0,
        CT_BRT_P = 2'd1,
        CT_BRT_LR = 2'd2
    } ct_brt_e;

    typedef struct packed {
        ct_br_e kind;
        logic link;
        ct_brt_e tsel;
        logic [19:0] target;
    } ct_br_ctl_t;

    typedef struct packed {
        logic err;
        logic done;
        logic [3:0] evt;
    } ct_sys_ctl_t;

    typedef struct packed {
        logic call;
        logic ret;
        logic vec;
        logic load;
        logic store;
        logic sget;
        logic sput;
        logic cget;
        logic cput;
        logic acq;
        logic rel;
    } ct_iev_t;

    typedef struct packed {
        logic valid;
        logic rel;
        logic cond;
        logic id_reg;
        logic [5:0] id;
    } ct_lk_ctl_t;

    typedef struct packed {
        logic valid;
        logic nb;
        logic [4:0] dst;
    } ct_ss_ctl_t;

    typedef enum logic [1:0] {
        CT_MS_WORD = 2'd0,
        CT_MS_PH = 2'd1,
        CT_MS_CPH = 2'd2
    } ct_msk_e;

    typedef struct packed {
        logic valid;
        ct_msk_e kind;
        logic nb;
        logic [1:0] last;
        logic [2:0] ptype;
        logic [1:0] op;
        logic [1:0] nw;
    } ct_ms_ctl_t;

    typedef struct packed {
        logic ld;
        logic st;
        logic [4:0] dst;
    } ct_tm_ctl_t;

    typedef enum logic [1:0] {
        CT_VF_X = 2'd0,
        CT_VF_Q = 2'd1,
        CT_VF_CM = 2'd2
    } ct_vf_e;

    typedef struct packed {
        ct_vf_e file;
        logic [3:0] idx;
        logic [3:0] mask;
    } ct_vsel_t;

    typedef struct packed {
        logic we;
        logic byp;
        logic [3:0] stg;
        ct_vsel_t sel;
        logic [1023:0] data;
    } ct_vwr_t;

    typedef struct packed {
        logic we;
        logic [1:0] idx;
        logic hi;
        logic [63:0] data;
    } ct_qhwr_t;

    typedef struct packed {
        logic valid;
        logic byp_src;
        logic byp_dst;
        ct_vsel_t src;
        ct_vsel_t dst;
    } ct_vmov_ctl_t;

    typedef struct packed {
        ct_vsel_t rs;
        logic rs_en;
        ct_vsel_t r4;
        logic r4_en;
        ct_vsel_t ru;
        logic ru_en;
        logic [1:0] rq;
        ct_vsel_t mva;
        ct_vsel_t mvb;
        logic mva_byp;
        logic mvb_byp;
        ct_vsel_t vca;
        ct_vsel_t vcb;
        logic [1:0] vcq;
        ct_vsel_t ac1;
        ct_vsel_t ac2;
    } ct_vrd_t;

    typedef struct packed {
        logic [1023:0] rs;
        logic [255:0] ru;
        logic [127:0] rq;
        logic [1023:0] mva;
        logic [511:0] mvb;
        logic [1023:0] vca;
        logic [511:0] vcb;
        logic [127:0] vcq;
        logic [1023:0] ac1;
        logic [1023:0] ac2;
    } ct_vop_t;

    typedef enum logic [1:0] {
        CT_UPS_8_32 = 2'd0,
        CT_UPS_16_64 = 2'd1,
        CT_UPS_16_32 = 2'd2,
        CT_UPS_32_64 = 2'd3
    } ct_ups_e;

    typedef enum logic [1:0] {
        CT_SRS_32_8 = 2'd0,
        CT_SRS_64_16 = 2'd1,
        CT_SRS_32_16 = 2'd2,
        CT_SRS_64_32 = 2'd3
    } ct_srs_e;

    typedef enum logic [3:0] {
        CT_LS_NONE = 4'd0,
        CT_LS_W = 4'd1,
        CT_LS_S8 = 4'd2,
        CT_LS_U8 = 4'd3,
        CT_LS_S16 = 4'd4,
        CT_LS_U16 = 4'd5,
        CT_LS_Q = 4'd6,
        CT_LS_V128 = 4'd7,
        CT_LS_V256 = 4'd8,
        CT_LS_CV4 = 4'd9,
        CT_LS_CV6 = 4'd10,
        CT_LS_RAW = 4'd11,
        CT_LS_4X = 4'd12
    } ct_lsop_e;

    typedef struct packed {
        logic hi;
        logic [1:0] sz;
    } ct_g4_t;

    typedef struct packed {
        ct_lsop_e op;
        logic st;
        ct_sreg_t sdst;
        ct_vsel_t vdst;
        ct_g4_t g4;
    } ct_ls_ctl_t;

    typedef struct packed {
        logic valid;
        logic zlo;
        logic zhi;
        ct_vsel_t dst;
    } ct_scd_ctl_t;

    typedef struct packed {
        logic [4:0] f2f_mask;
        logic [4:0] f2i_mask;
        logic srs_sign;
        logic ups_sign;
        logic pack_sign;
        logic unpack_sign;
        logic vadd_sign;
        logic scd_en;
        logic mcd_en;
        logic [4:0] fp_mask;
        logic [3:0] rnd;
        logic [1:0] sat;
    } ct_cr_t;

    typedef struct packed {
        logic sparse_of;
        logic [4:0] f2f;
        logic [4:0] f2i;
        logic [4:0] fp;
        logic compr_uf;
        logic ups_of;
        logic srs_of;
        logic ms0;
        logic ss0_last;
        logic ss0_ok;
        logic carry;
    } ct_sr_t;

    typedef struct packed {
        logic we;
        logic ok;
        logic last;
    } ct_ssu_t;

    typedef struct packed {
        logic we;
        logic val;
    } ct_bitu_t;

    typedef struct packed {
        logic lda_v;
        logic ldb_v;
        logic st_v;
        logic mv_v;
        logic vec_v;
        logic [20:0] lda;
        logic [15:0] ldb;
        logic [20:0] st;
        logic [21:0] mv;
        logic [25:0] vec;
    } ct_t2_t;

    typedef struct packed {
        logic sparse_of;
        logic [4:0] f2f;
        logic [4:0] f2i;
        logic [4:0] fp;
        logic compr_uf;
        logic ups_of;
        logic srs_of;
    } ct_t2flag_t;

    typedef struct packed {
        logic stall_mem;
        logic stall_strm;
        logic stall_casc;
        logic stall_lock;
        logic active;
        logic disabled;
        logic [3:0] instr;
        ct_iev_t iev;
        logic pm_oor;
    } ct_cevt_t;
endpackage
