// Combinational Tier-1 stand-in. Instruction layouts follow ISA §§3–8.
/* verilator lint_off IMPORTSTAR */
import ct_pkg::*;
/* verilator lint_on IMPORTSTAR */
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
    logic [15:0] s_ldb;
    logic [20:0] s_lda, s_st;
    logic [19:0] s_alu;
    logic [21:0] s_mv;
    logic [25:0] s_vec;
    logic [41:0] s_lng;
    logic s_nop, packet_valid;

`ifdef CT_DECODE_FAULT_BANK
    logic [4:0] variant;
`endif

    // ISA §3.3. Missing slots carry their own NOP values.
    always_comb begin
`ifdef CT_DECODE_FAULT_BANK
        if (!$value$plusargs("fault=%d", variant)) variant = '0;
`endif
        packet_valid = 1'b0;
        s_nop = 1'b0;
        s_lda = '0;
        s_ldb = '0;
        s_st = '0;
        s_alu = '0;
        s_mv = 22'h38;
        s_lng = '0;
        s_vec = 26'h1e0;
        if ((pkt_i[15:0] & 16'h7fff) == 16'h1) begin  // I16_NOP
            packet_valid = 1'b1;
            s_nop = pkt_i[15:15];
        end
        if ((pkt_i[31:0] & 32'hf800003f) == 32'h19) begin  // I32_LDA
            packet_valid = 1'b1;
            s_lda = pkt_i[26:6];
        end
        if ((pkt_i[31:0] & 32'hf800003f) == 32'h8000019) begin  // I32_ST
            packet_valid = 1'b1;
            s_st = pkt_i[26:6];
        end
        if ((pkt_i[31:0] & 32'hf800007f) == 32'h10000019) begin  // I32_ALU
            packet_valid = 1'b1;
            s_alu = pkt_i[26:7];
        end
        if ((pkt_i[31:0] & 32'hf800001f) == 32'h18000019) begin  // I32_MV
            packet_valid = 1'b1;
            s_mv = pkt_i[26:5];
        end
        if ((pkt_i[31:0] & 32'hf80007ff) == 32'h38000019) begin  // I32_LDB
            packet_valid = 1'b1;
            s_ldb = pkt_i[26:11];
        end
        if ((pkt_i[31:0] & 32'h3f) == 32'h9) begin  // I32_VEC
            packet_valid = 1'b1;
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[127:0] & 128'h8000001) == 128'h8000000) begin  // I128_LDB_LDA_ST_ALU_MV_VEC
            packet_valid = 1'b1;
            s_ldb = pkt_i[127:112];
            s_lda = pkt_i[111:91];
            s_st = pkt_i[90:70];
            s_alu = pkt_i[69:50];
            s_mv = pkt_i[49:28];
            s_vec = pkt_i[26:1];
        end
        if ((pkt_i[127:0] & 128'h8000001) == 128'h0) begin  // I128_LDB_LDA_ST_LNG_VEC
            packet_valid = 1'b1;
            s_ldb = pkt_i[127:112];
            s_lda = pkt_i[111:91];
            s_st = pkt_i[90:70];
            s_lng = pkt_i[69:28];
`ifdef CT_DECODE_FAULT_BANK
            if (variant == 1 && s_lng[2:0] == 3'b001) s_lng = '0;  // DEC_SLOT: lose MOVXM.
`endif
            s_vec = pkt_i[26:1];
        end
        if ((pkt_i[47:0] & 48'h3f) == 48'h15) begin  // I48_LNG
            packet_valid = 1'b1;
            s_lng = pkt_i[47:6];
        end
        if ((pkt_i[47:0] & 48'h1f) == 48'hd) begin  // I48_LDA_MV
            packet_valid = 1'b1;
            s_lda = pkt_i[47:27];
            s_mv = pkt_i[26:5];
        end
        if ((pkt_i[47:0] & 48'h3f) == 48'h35) begin  // I48_LDA_ST
            packet_valid = 1'b1;
            s_lda = pkt_i[47:27];
            s_st = pkt_i[26:6];
        end
        if ((pkt_i[47:0] & 48'h7f) == 48'h1d) begin  // I48_LDA_ALU
            packet_valid = 1'b1;
            s_lda = pkt_i[47:27];
            s_alu = pkt_i[26:7];
        end
        if ((pkt_i[47:0] & 48'h7f) == 48'h3d) begin  // I48_ST_ALU
            packet_valid = 1'b1;
            s_st = pkt_i[47:27];
            s_alu = pkt_i[26:7];
        end
        if ((pkt_i[47:0] & 48'h7ff) == 48'h7d) begin  // I48_LDA_LDB
            packet_valid = 1'b1;
            s_lda = pkt_i[47:27];
            s_ldb = pkt_i[26:11];
        end
        if ((pkt_i[47:0] & 48'hf8000000001f) == 48'h5) begin  // I48_LDB_MV
            packet_valid = 1'b1;
            s_ldb = pkt_i[42:27];
            s_mv = pkt_i[26:5];
        end
        if ((pkt_i[47:0] & 48'hf8000000003f) == 48'h80000000005) begin  // I48_LDB_ST
            packet_valid = 1'b1;
            s_ldb = pkt_i[42:27];
            s_st = pkt_i[26:6];
        end
        if ((pkt_i[47:0] & 48'hf8000000007f) == 48'h100000000005) begin  // I48_LDB_ALU
            packet_valid = 1'b1;
            s_ldb = pkt_i[42:27];
            s_alu = pkt_i[26:7];
        end
        if ((pkt_i[63:0] & 64'hffc0000000000fff) == 64'h843) begin  // I64_ALU_MV
            packet_valid = 1'b1;
            s_alu = pkt_i[53:34];
            s_mv = pkt_i[33:12];
        end
        if ((pkt_i[63:0] & 64'h7fc0000000000fff) == 64'h43) begin  // I64_NOP_LNG
            packet_valid = 1'b1;
            s_nop = pkt_i[63:63];
            s_lng = pkt_i[53:12];
        end
        if ((pkt_i[63:0] & 64'hffc000030000003f) == 64'h100000023) begin  // I64_ALU_VEC
            packet_valid = 1'b1;
            s_alu = pkt_i[53:34];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[63:0] & 64'hf800001f0000003f) == 64'h600000023) begin  // I64_MV_VEC
            packet_valid = 1'b1;
            s_mv = pkt_i[58:37];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[63:0] & 64'hf80007ff0000003f) == 64'h23) begin  // I64_LDB_VEC
            packet_valid = 1'b1;
            s_ldb = pkt_i[58:43];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[63:0] & 64'h7ff0000003f) == 64'h400000023) begin  // I64_LDA_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[63:43];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[63:0] & 64'h7ff0000003f) == 64'h200000023) begin  // I64_ST_VEC
            packet_valid = 1'b1;
            s_st = pkt_i[63:43];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[63:0] & 64'h7fc00000fff) == 64'h3) begin  // I64_ST_MV
            packet_valid = 1'b1;
            s_st = pkt_i[63:43];
            s_mv = pkt_i[33:12];
        end
        if ((pkt_i[63:0] & 64'h7f) == 64'h13) begin  // I64_LDA_LDB_ALU
            packet_valid = 1'b1;
            s_lda = pkt_i[63:43];
            s_ldb = pkt_i[42:27];
            s_alu = pkt_i[26:7];
        end
        if ((pkt_i[63:0] & 64'h3f) == 64'h33) begin  // I64_LDA_LDB_ST
            packet_valid = 1'b1;
            s_lda = pkt_i[63:43];
            s_ldb = pkt_i[42:27];
            s_st = pkt_i[26:6];
        end
        if ((pkt_i[63:0] & 64'h7f) == 64'h53) begin  // I64_ST_LDB_ALU
            packet_valid = 1'b1;
            s_st = pkt_i[63:43];
            s_ldb = pkt_i[42:27];
            s_alu = pkt_i[26:7];
        end
        if ((pkt_i[79:0] & 80'hf800000000010000003f) == 80'h10000001b) begin  // I80_ALU_MV_VEC
            packet_valid = 1'b1;
            s_alu = pkt_i[74:55];
            s_mv = pkt_i[54:33];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[79:0] & 80'hf800000000010000003f) == 80'h1b) begin  // I80_LNG_VEC
            packet_valid = 1'b1;
            s_lng = pkt_i[74:33];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[79:0] & 80'h7c0000000000fff) == 80'h8bb) begin  // I80_LDA_ALU_MV
            packet_valid = 1'b1;
            s_lda = pkt_i[79:59];
            s_alu = pkt_i[53:34];
            s_mv = pkt_i[33:12];
        end
        if ((pkt_i[79:0] & 80'h7c0000000000fff) == 80'hbb) begin  // I80_LDA_LNG
            packet_valid = 1'b1;
            s_lda = pkt_i[79:59];
            s_lng = pkt_i[53:12];
        end
        if ((pkt_i[79:0] & 80'h7c000030000003f) == 80'h2b) begin  // I80_LDA_ALU_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[79:59];
            s_alu = pkt_i[53:34];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[79:0] & 80'h7fc00000fff) == 80'hebb) begin  // I80_LDA_LDB_MV
            packet_valid = 1'b1;
            s_lda = pkt_i[79:59];
            s_ldb = pkt_i[58:43];
            s_mv = pkt_i[33:12];
        end
        if ((pkt_i[79:0] & 80'h7ff0000003f) == 80'h1d0000000b) begin  // I80_LDA_LDB_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[79:59];
            s_ldb = pkt_i[58:43];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[79:0] & 80'h1f0000003f) == 80'h20000000b) begin  // I80_LDA_MV_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[79:59];
            s_mv = pkt_i[58:37];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[79:0] & 80'h3ff800007f) == 80'h7b) begin  // I80_LDA_ST_ALU
            packet_valid = 1'b1;
            s_lda = pkt_i[79:59];
            s_st = pkt_i[58:38];
            s_alu = pkt_i[26:7];
        end
        if ((pkt_i[79:0] & 80'h3c00000fff) == 80'h2bb) begin  // I80_LDA_ST_MV
            packet_valid = 1'b1;
            s_lda = pkt_i[79:59];
            s_st = pkt_i[58:38];
            s_mv = pkt_i[33:12];
        end
        if ((pkt_i[79:0] & 80'h3f0000003f) == 80'h90000000b) begin  // I80_LDA_ST_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[79:59];
            s_st = pkt_i[58:38];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[79:0] & 80'hf80007c0000000000fff) == 80'h83b) begin  // I80_LDB_ALU_MV
            packet_valid = 1'b1;
            s_ldb = pkt_i[74:59];
            s_alu = pkt_i[53:34];
            s_mv = pkt_i[33:12];
        end
        if ((pkt_i[79:0] & 80'hf80007c0000000000fff) == 80'h3b) begin  // I80_LDB_LNG
            packet_valid = 1'b1;
            s_ldb = pkt_i[74:59];
            s_lng = pkt_i[53:12];
        end
        if ((pkt_i[79:0] & 80'hf80007c000030000003f) == 80'h20000002b) begin  // I80_LDB_ALU_VEC
            packet_valid = 1'b1;
            s_ldb = pkt_i[74:59];
            s_alu = pkt_i[53:34];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[79:0] & 80'hf8000000001f0000003f) == 80'h60000000b) begin  // I80_LDB_MV_VEC
            packet_valid = 1'b1;
            s_ldb = pkt_i[74:59];
            s_mv = pkt_i[58:37];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[79:0] & 80'h7fc00000fff) == 80'h6bb) begin  // I80_ST_LDB_MV
            packet_valid = 1'b1;
            s_st = pkt_i[79:59];
            s_ldb = pkt_i[58:43];
            s_mv = pkt_i[33:12];
        end
        if ((pkt_i[79:0] & 80'h7ff0000003f) == 80'h10000000b) begin  // I80_ST_LDB_VEC
            packet_valid = 1'b1;
            s_st = pkt_i[79:59];
            s_ldb = pkt_i[58:43];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[79:0] & 80'h7c0000000000fff) == 80'h93b) begin  // I80_ST_ALU_MV
            packet_valid = 1'b1;
            s_st = pkt_i[79:59];
            s_alu = pkt_i[53:34];
            s_mv = pkt_i[33:12];
        end
        if ((pkt_i[79:0] & 80'h7c0000000000fff) == 80'h13b) begin  // I80_ST_LNG
            packet_valid = 1'b1;
            s_st = pkt_i[79:59];
            s_lng = pkt_i[53:12];
        end
        if ((pkt_i[79:0] & 80'h7c000030000003f) == 80'h10000002b) begin  // I80_ST_ALU_VEC
            packet_valid = 1'b1;
            s_st = pkt_i[79:59];
            s_alu = pkt_i[53:34];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[79:0] & 80'h1f0000003f) == 80'h40000000b) begin  // I80_ST_MV_VEC
            packet_valid = 1'b1;
            s_st = pkt_i[79:59];
            s_mv = pkt_i[58:37];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[95:0] & 96'h10000003f) == 96'h100000007) begin  // I96_LDA_ALU_MV_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[95:75];
            s_alu = pkt_i[74:55];
            s_mv = pkt_i[54:33];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[95:0] & 96'h10000003f) == 96'h7) begin  // I96_LDA_LNG_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[95:75];
            s_lng = pkt_i[74:33];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[95:0] & 96'h10000003f) == 96'h100000017) begin  // I96_ST_ALU_MV_VEC
            packet_valid = 1'b1;
            s_st = pkt_i[95:75];
            s_alu = pkt_i[74:55];
            s_mv = pkt_i[54:33];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[95:0] & 96'h10000003f) == 96'h17) begin  // I96_ST_LNG_VEC
            packet_valid = 1'b1;
            s_st = pkt_i[95:75];
            s_lng = pkt_i[74:33];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[95:0] & 96'h80000000001f0000003f) == 96'h1a00000027) begin  // I96_LDB_ALU_MV_VEC
            packet_valid = 1'b1;
            s_ldb = pkt_i[95:80];
            s_alu = pkt_i[78:59];
            s_mv = pkt_i[58:37];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[95:0] & 96'h80000000001f0000003f) == 96'ha00000027) begin  // I96_LDB_LNG_VEC
            packet_valid = 1'b1;
            s_ldb = pkt_i[95:80];
            s_lng = pkt_i[78:37];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[95:0] & 96'h7c0000000000fff) == 96'h8b7) begin  // I96_LDA_LDB_ALU_MV
            packet_valid = 1'b1;
            s_lda = pkt_i[95:75];
            s_ldb = pkt_i[74:59];
            s_alu = pkt_i[53:34];
            s_mv = pkt_i[33:12];
        end
        if ((pkt_i[95:0] & 96'h7c0000000000fff) == 96'hb7) begin  // I96_LDA_LDB_LNG
            packet_valid = 1'b1;
            s_lda = pkt_i[95:75];
            s_ldb = pkt_i[74:59];
            s_lng = pkt_i[53:12];
        end
        if ((pkt_i[95:0] & 96'h7c000030000003f) == 96'h300000027) begin  // I96_LDA_LDB_ALU_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[95:75];
            s_ldb = pkt_i[74:59];
            s_alu = pkt_i[53:34];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[95:0] & 96'h1f0000003f) == 96'h200000027) begin  // I96_LDA_LDB_MV_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[95:75];
            s_ldb = pkt_i[74:59];
            s_mv = pkt_i[58:37];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[95:0] & 96'h7c0000000001fff) == 96'h137) begin  // I96_LDA_LDB_ALU_ST
            packet_valid = 1'b1;
            s_lda = pkt_i[95:75];
            s_ldb = pkt_i[74:59];
            s_alu = pkt_i[53:34];
            s_st = pkt_i[33:13];
        end
        if ((pkt_i[95:0] & 96'h3c00000fff) == 96'hf7) begin  // I96_LDA_LDB_ST_MV
            packet_valid = 1'b1;
            s_lda = pkt_i[95:75];
            s_ldb = pkt_i[74:59];
            s_st = pkt_i[58:38];
            s_mv = pkt_i[33:12];
        end
        if ((pkt_i[95:0] & 96'h3f0000003f) == 96'he00000027) begin  // I96_LDA_LDB_ST_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[95:75];
            s_ldb = pkt_i[74:59];
            s_st = pkt_i[58:38];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[95:0] & 96'hfff) == 96'h877) begin  // I96_LDA_ST_ALU_MV
            packet_valid = 1'b1;
            s_lda = pkt_i[95:75];
            s_st = pkt_i[74:54];
            s_alu = pkt_i[53:34];
            s_mv = pkt_i[33:12];
        end
        if ((pkt_i[95:0] & 96'hfff) == 96'h77) begin  // I96_LDA_ST_LNG
            packet_valid = 1'b1;
            s_lda = pkt_i[95:75];
            s_st = pkt_i[74:54];
            s_lng = pkt_i[53:12];
        end
        if ((pkt_i[95:0] & 96'h30000003f) == 96'h27) begin  // I96_LDA_ST_ALU_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[95:75];
            s_st = pkt_i[74:54];
            s_alu = pkt_i[53:34];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[95:0] & 96'h7c0000000000fff) == 96'h837) begin  // I96_ST_LDB_ALU_MV
            packet_valid = 1'b1;
            s_st = pkt_i[95:75];
            s_ldb = pkt_i[74:59];
            s_alu = pkt_i[53:34];
            s_mv = pkt_i[33:12];
        end
        if ((pkt_i[95:0] & 96'h7c0000000000fff) == 96'h37) begin  // I96_ST_LDB_LNG
            packet_valid = 1'b1;
            s_st = pkt_i[95:75];
            s_ldb = pkt_i[74:59];
            s_lng = pkt_i[53:12];
        end
        if ((pkt_i[95:0] & 96'h7c000030000003f) == 96'h100000027) begin  // I96_ST_LDB_ALU_VEC
            packet_valid = 1'b1;
            s_st = pkt_i[95:75];
            s_ldb = pkt_i[74:59];
            s_alu = pkt_i[53:34];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[95:0] & 96'h1f0000003f) == 96'h600000027) begin  // I96_ST_LDB_MV_VEC
            packet_valid = 1'b1;
            s_st = pkt_i[95:75];
            s_ldb = pkt_i[74:59];
            s_mv = pkt_i[58:37];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[111:0] & 112'h10000003f) == 112'h10000000f) begin  // I112_LDA_LDB_ALU_MV_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[111:91];
            s_ldb = pkt_i[90:75];
            s_alu = pkt_i[74:55];
            s_mv = pkt_i[54:33];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[111:0] & 112'h10000003f) == 112'hf) begin  // I112_LDA_LDB_LNG_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[111:91];
            s_ldb = pkt_i[90:75];
            s_lng = pkt_i[74:33];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[111:0] & 112'h10000003f) == 112'h10000001f) begin  // I112_ST_LDB_ALU_MV_VEC
            packet_valid = 1'b1;
            s_st = pkt_i[111:91];
            s_ldb = pkt_i[90:75];
            s_alu = pkt_i[74:55];
            s_mv = pkt_i[54:33];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[111:0] & 112'h10000003f) == 112'h1f) begin  // I112_ST_LDB_LNG_VEC
            packet_valid = 1'b1;
            s_st = pkt_i[111:91];
            s_ldb = pkt_i[90:75];
            s_lng = pkt_i[74:33];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[111:0] & 112'h1000007ff) == 112'h10000007f) begin  // I112_LDA_LDB_ALU_MV_ST
            packet_valid = 1'b1;
            s_lda = pkt_i[111:91];
            s_ldb = pkt_i[90:75];
            s_alu = pkt_i[74:55];
            s_mv = pkt_i[54:33];
            s_st = pkt_i[31:11];
        end
        if ((pkt_i[111:0] & 112'h1000007ff) == 112'h7f) begin  // I112_LDA_LDB_LNG_ST
            packet_valid = 1'b1;
            s_lda = pkt_i[111:91];
            s_ldb = pkt_i[90:75];
            s_lng = pkt_i[74:33];
            s_st = pkt_i[31:11];
        end
        if ((pkt_i[111:0] & 112'h6000000000003f) == 112'h2f) begin  // I112_LDA_LDB_ALU_ST_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[111:91];
            s_ldb = pkt_i[90:75];
            s_alu = pkt_i[74:55];
            s_st = pkt_i[52:32];
            s_vec = pkt_i[31:6];
        end
        if ((pkt_i[111:0] & 112'h3fffc000000000003f) == 112'h4000000000002f) begin  // I112_LDA_ST_MV_VEC
            packet_valid = 1'b1;
            s_lda = pkt_i[111:91];
            s_st = pkt_i[90:70];
            s_mv = pkt_i[53:32];
            s_vec = pkt_i[31:6];
        end
    end

    // §2.2.1. Invalid encodings return an unused class, never r0.
    localparam ct_sreg_t BAD_REG = '1;
    function automatic ct_sreg_t scalar(input logic [6:0] x, input logic source);
        casez (x)
            7'b?????00: return {CT_RC_R, x[6:2]};
            7'b00???10: return {CT_RC_M,  2'b0, x[4:2]};
            7'b01???10: return {CT_RC_DN, 2'b0, x[4:2]};
            7'b10???10: return {CT_RC_DJ, 2'b0, x[4:2]};
            7'b11???10: return {CT_RC_DC, 2'b0, x[4:2]};
            7'b???0011: return {CT_RC_P,  2'b0, x[6:4]};
            7'b??01011: return {CT_RC_S,  3'b0, x[6:5]};
            7'b????001: if (x[6:3] < 12) return {CT_RC_CR, 1'b0, x[6:3]};
            7'b????101: if (x[6:3] < 10) return {CT_RC_SR, 1'b0, x[6:3]};
            7'b???0111: if ((x[6:4] < 7) && (source || x[6:4] != 3))
                return {CT_RC_SPC, 1'b0, x[6:3]};
            default: return BAD_REG;
        endcase
        return BAD_REG;
    endfunction

    function automatic ct_sreg_t memory_reg(input logic [6:0] x);
        if (x == 7'h05) return {CT_RC_SPC, 5'd4};
        if (x[3:0] == 4'hd) return {CT_RC_P, 2'b0, x[6:4]};
        if (!x[0]) return scalar(x, 1'b0);
        return BAD_REG;
    endfunction

    // §§2.3, 2.4 and 6.1.2. A zero mask indicates an invalid selector.
    function automatic ct_vsel_t half_x(input logic [3:0] idx, input logic hi);
        if (idx < 12) return {CT_VF_X, idx, 4'b0001 << hi};
        return '0;
    endfunction

    function automatic ct_vsel_t quarter_cm(input logic [5:0] enc);
        if (enc[5:2] <= 8) return {CT_VF_CM, enc[5:2], 4'b0001 << enc[1:0]};
        return '0;
    endfunction

    function automatic ct_vsel_t full_cm(input logic [3:0] idx);
        if (idx <= 8) return {CT_VF_CM, idx, 4'b1111};
        return '0;
    endfunction

    function automatic ct_vsel_t x_or_bm(input logic [5:0] x);
        if (x[0] && x[5:2] < 9) return {CT_VF_CM, x[5:2], x[1] ? 4'hc : 4'h3};
        if (x[1:0] == 0 && x[5:2] < 12) return {CT_VF_X, x[5:2], 4'h3};
        return '0;
    endfunction

    function automatic ct_vsel_t dst256(input logic [6:0] x);
        if (x[0]) return quarter_cm(x[6:1]);
        if (x[4:0] == 2) return {CT_VF_Q, 2'b0, x[6:5], 4'h1};
        if (x[1:0] == 0) return half_x({x[4:2], x[5]}, x[6]);
        return '0;
    endfunction

    function automatic ct_vsel_t src256(input logic [8:0] x);
        if (x[8:5] == 4'hc) return half_x({x[2:0], x[3]}, x[4]);
        if (x[8:6] == 7 && x[3:0] == 0) return {CT_VF_Q, 2'b0, x[5:4], 4'h1};
        if (x[2:0] == 1) return quarter_cm(x[8:3]);
        return '0;
    endfunction

    function automatic ct_vsel_t src512(input logic [8:0] x);
        if (x[8:4] == 5'b11000) return x_or_bm({x[3:0], 2'b00});
        if (x[3:0] == 0) return x_or_bm({x[8:4], 1'b1});
        return '0;
    endfunction

    // §5.1.1. Invalid addressing returns NONE. Leave irrelevant p/m and
    // immediate bits nonzero to exercise the comparison masks.
    function automatic ct_agu_ctl_t addr13(input logic [12:0] x, input logic [2:0] shift);
        ct_agu_ctl_t a;
        a = {CT_AG_NONE, x[12:7], 20'hfffff};
        casez (x[6:0])
            7'b??????1: begin
                a.mode = CT_AG_SP_OFF;
                a.imm = {8'hff, x[12:1]} << shift;
            end
            7'b???1010: begin
                a.mode = CT_AG_IDX_IMM;
                a.imm = {{14{x[9]}}, x[9:4]} << shift;
            end
            7'b????110: begin
                a.mode = CT_AG_POST_IMM;
                a.imm = {{13{x[9]}}, x[9:3]} << shift;
            end
            7'b1000010: a.mode = CT_AG_IDX_DJ;
            7'b0100010: a.mode = CT_AG_POST_M;
            7'b1100010: a.mode = CT_AG_2D;
            7'b0000010: if (!x[9]) a.mode = CT_AG_3D;
            default: a.mode = CT_AG_NONE;
        endcase
        return a;
    endfunction

    function automatic ct_agu_ctl_t addr9(input logic [8:0] x, input logic vector_load);
        ct_agu_ctl_t a;
        a = {CT_AG_NONE, x[8:3], 20'hfffff};
        case (x[2:0])
            3'b100: a.mode = CT_AG_IDX_DJ;
            3'b010: a.mode = CT_AG_POST_M;
            3'b110: a.mode = CT_AG_2D;
            3'b000: if (!x[5]) a.mode = CT_AG_3D;
            3'b011: begin
                a.mode = CT_AG_IDX_IMM;
                a.imm = {{17{x[5]}}, x[5:3]};
            end
            3'b001, 3'b101: begin
                a.mode = CT_AG_POST_IMM;
                a.imm = {{16{x[5]}}, x[5:2]};
            end
            default: a.mode = CT_AG_NONE;
        endcase
        if (vector_load) a.imm = a.imm << 5;
        return a;
    endfunction

    function automatic ct_agu_ctl_t addr8(input logic [7:0] x);
        ct_agu_ctl_t a;
        a = {CT_AG_NONE, x[7:2], 20'hfffff};
        case (x[1:0])
            2'b00: a.mode = CT_AG_IDX_DJ;
            2'b01: a.mode = CT_AG_POST_M;
            2'b10: a.mode = CT_AG_2D;
            2'b11: if (!x[4]) a.mode = CT_AG_3D;
        endcase
        return a;
    endfunction

    // §5.2. The low two bits for PADDA/PADDS select the slot.
    function automatic ct_agu_ctl_t ptr_step(input logic [20:6] x, input logic [3:0] code);
        ct_agu_ctl_t a;
        a = {CT_AG_NONE, x[20:15], 20'hfffff};
        if (x[7:6] == 3) begin
            case (code[3:2])
                2'b01: begin
                    case (x[14:12])
                        3'b010: a.mode = CT_AG_POST_M;
                        3'b110: a.mode = CT_AG_2D;
                        3'b000: if (!x[17]) a.mode = CT_AG_3D;
                        default: a.mode = CT_AG_NONE;
                    endcase
                end
                2'b11: begin
                    a.mode = CT_AG_POST_IMM;
                    a.imm = {{8{x[17]}}, x[17:8], 2'b00};
                end
                2'b10: if (code[1:0] == 2'b10) begin
                    a.mode = CT_AG_SP_INC;
                    a.imm = {{2{x[20]}}, x[20:8], 5'b0};
                end
                default: a.mode = CT_AG_NONE;
            endcase
        end
        return a;
    endfunction

    logic valid_alu, valid_mv, valid_lng, valid_lda, valid_ldb, valid_st;
    logic [2:0] delay_code;
    ct_sreg_t load_reg, store_reg;
    ct_agu_ctl_t load_addr, store_addr;

    // All slots are sampled together. There is no state or reset.
    always_comb begin
        rd_o = '1;
        alu_o = {CT_ALU_NOP, 21'h1fffff};
        mov_o = {CT_MOV_NOP, 53'h1fffffffffffff};
        mova_o = {1'b0, 20'hfffff};
        br_o = {CT_BR_NONE, 1'b0, 22'h3fffff};
        sys_o = '0;
        iev_o = '0;
        lk_o = {1'b0, 9'h1ff};
        ss_o = {1'b0, 6'h3f};
        ms_o = {1'b0, 12'hfff};
        tm_o = {2'b0, 5'h1f};
        scd_o = {1'b0, 12'hfff};
        mcd_o = 1'b0;
        vmov_o = {1'b0, 22'h3fffff};
        vrd_o = '1;
        vrd_o.rs_en = 1'b0;
        vrd_o.ru_en = 1'b0;
        t2_o = '1;
        t2_o[110:106] = '0;
        ls_o = {3{{CT_LS_NONE, 20'hfffff}}};
        agu_o = {3{{CT_AG_NONE, 26'h3ffffff}}};

        // §§4.1, 4.2. The opcode order agrees with the ALU enum.
        valid_alu = 1'b1;
        if (s_alu[0]) begin
            alu_o.op = ct_alu_op_e'({1'b0, s_alu[4:1]} + 5'd1);
            alu_o.dst = {CT_RC_R, s_alu[14:10]};
            alu_o.use_imm = 1'b0;
            rd_o.a = s_alu[19:15];
            rd_o.b = s_alu[9:5];
        end else if (s_alu[2:0] == 3'b110) begin
            alu_o = {CT_ALU_ADD, CT_RC_R, s_alu[14:10], 1'b1, {4{s_alu[9]}}, s_alu[9:3]};
            rd_o.a = s_alu[19:15];
        end else if (s_alu[5:0] == 6'h38 && s_alu[9:6] <= 8) begin
            alu_o.op = ct_alu_op_e'(5'd17 + {1'b0, s_alu[9:6]});
            alu_o.dst = {CT_RC_R, s_alu[14:10]};
            rd_o.a = s_alu[19:15];
        end else if (s_alu[4:0] == 5'h14 || s_alu[3:0] == 4'hc) begin
            alu_o.op = s_alu[3:0] == 4'h4 ? CT_ALU_DIVS :
                       s_alu[4] ? CT_ALU_SELNEZ : CT_ALU_SELEQZ;
            alu_o.dst = {CT_RC_R, s_alu[14:10]};
            alu_o.use_imm = 1'b0;
            rd_o.a = s_alu[19:15];
            rd_o.b = s_alu[9:5];
        end else if (s_alu[2:0] == 3'b010) begin
            // §4.3.1 MOVX. The only odd destination is lc.
            alu_o.op = CT_ALU_MOVI;
            alu_o.use_imm = 1'b1;
            alu_o.imm = {s_alu[19:15], s_alu[8:3]};
            alu_o.dst = s_alu[9] ? {CT_RC_SPC, 5'd10} : {CT_RC_R, s_alu[14:10]};
            valid_alu = !s_alu[9] || s_alu[14:9] == 1;
        end else if (s_alu[10:0] == 11'h40) begin
            alu_o.op = CT_ALU_MOVA;
            alu_o.dst = {CT_RC_CR, 1'b0, s_alu[14:11]};
            valid_alu = s_alu[14:11] < 12;
            rd_o.a = s_alu[19:15];
        end else if (s_alu[6:0] == 7'h18) begin
            // §4.4.1 JNZD also writes the decremented value.
            rd_o.a = s_alu[19:15];
            rd_o.bp = s_alu[9:7];
            alu_o.op = CT_ALU_JNZD;
            alu_o.dst = {CT_RC_R, s_alu[14:10]};
            br_o = {CT_BR_NZ, 1'b0, CT_BRT_P, 20'hfffff};
        end else if (s_alu[19:10] == 0 && (s_alu[6:0] == 8 || s_alu[6:0] == 40)) begin
            rd_o.bp = s_alu[9:7];
            br_o = {CT_BR_ALWAYS, s_alu[5], CT_BRT_P, 20'hfffff};
            iev_o.call = s_alu[5];
        end else if (s_alu == 20'h30) begin
            br_o = {CT_BR_ALWAYS, 1'b0, CT_BRT_LR, 20'hfffff};
            iev_o.ret = 1'b1;
        end else if (!s_alu[12] && s_alu[4:0] == 5'h04) begin
            // §8.1.1. The register form ignores bit 14.
            lk_o = {1'b1, ~s_alu[10], s_alu[11], s_alu[13], s_alu[19:14]};
            rd_o.a = s_alu[19:15];
            rd_o.b = s_alu[9:5];
            iev_o.acq = s_alu[10];
            iev_o.rel = ~s_alu[10];
        end else if (s_alu[17:0] == 18'h20) begin
            sys_o.evt = 4'b0001 << s_alu[19:18];
        end else if (s_alu == 20'h10) begin
            sys_o.done = 1'b1;
        end else begin
            valid_alu = s_alu == 0;
        end

        // §4.3.1. Encoded delay 0..5 means d1..d6.
        valid_mv = 1'b1;
        delay_code = {s_mv[16:15], s_mv[7]};
        if ({s_mv[5:4], s_mv[2:0]} == 5'b11100) begin
            mov_o.op = CT_MOV_IMM;
            mov_o.dst = scalar(s_mv[21:15], 1'b0);
            mov_o.imm = {{22{s_mv[14]}}, s_mv[14:6], s_mv[3]};
        end else if ({s_mv[5:4], s_mv[1:0]} == 4'b1111) begin
            mov_o.op = CT_MOV_ADD;
            mov_o.dst = scalar(s_mv[21:15], 1'b0);
            mov_o.src = {CT_RC_R, s_mv[14:10]};
            mov_o.imm = {{26{s_mv[9]}}, s_mv[9:6], s_mv[3:2]};
        end else if (s_mv[7:0] == 8'hb2) begin
            mov_o.op = CT_MOV_REG;
            mov_o.dst = scalar(s_mv[21:15], 1'b0);
            mov_o.src = scalar(s_mv[14:8], 1'b1);
            mov_o.dly = 0;
        end else if (s_mv[6:0] == 7'h72) begin
            mov_o.op = CT_MOV_REG;
            mov_o.dst = {CT_RC_R, s_mv[21:17]};
            mov_o.src = scalar(s_mv[14:8], 1'b1);
            mov_o.dly = delay_code + 3'd1;
            valid_mv = delay_code < 6;
        end else if (s_mv[21:18] == 0 && s_mv[14:0] == 15'h132) begin
            mov_o.op = CT_MOV_CNTR;
            mov_o.dst = {CT_RC_R, 1'b1, s_mv[17:15], 1'b0};
        end else if (s_mv[5:0] == 6'h3a) begin
            // §6.1.1. Distinct 256, 512 and 1024 bit formats.
            vmov_o.valid = 1'b1;
            vmov_o.src = src256(s_mv[14:6]);
            vmov_o.dst = dst256(s_mv[21:15]);
        end else if (s_mv[5:0] == 6'h36 && !s_mv[15]) begin
            vmov_o.valid = 1'b1;
            vmov_o.src = src512(s_mv[14:6]);
            vmov_o.dst = x_or_bm(s_mv[21:16]);
        end else if (s_mv[17:15] == 1 && s_mv[10:0] == 11'h36) begin
            vmov_o.valid = 1'b1;
            vmov_o.src = full_cm(s_mv[14:11]);
            vmov_o.dst = full_cm(s_mv[21:18]);
        end else begin
            valid_mv = s_mv == 22'h38;
        end
        if (vmov_o.valid) begin
            valid_mv = (vmov_o.src.mask != 0 && vmov_o.dst.mask != 0);
            vmov_o.byp_src = (vmov_o.src.file == CT_VF_X) && vmov_o.src.mask[0];
            vmov_o.byp_dst = (vmov_o.dst.file == CT_VF_X) && vmov_o.dst.mask[0];
        end
        iev_o.vec = vmov_o.valid;
        rd_o.mv = mov_o.src;
        if (mov_o.op == CT_MOV_REG && mov_o.src == BAD_REG) valid_mv = 1'b0;
        if (mov_o.op != CT_MOV_NOP && mov_o.dst == BAD_REG) valid_mv = 1'b0;

        // §§4.3–4.4. Long forms replace both ALU and MV.
        valid_lng = 1'b1;
        if (s_lng[2:0] == 3'b001) begin
            mov_o.op = CT_MOV_IMM;
            mov_o.dst = scalar(s_lng[21:15], 1'b0);
            mov_o.imm = {s_lng[41:22], s_lng[14:3]};
            valid_lng = mov_o.dst != BAD_REG;
        end else if (s_lng[15:0] == 16'h6) begin
            br_o.kind = s_lng[16] ? CT_BR_NZ : CT_BR_Z;
            br_o.tsel = CT_BRT_IMM;
            br_o.target = s_lng[36:17];
            rd_o.a = s_lng[41:37];
        end else if (s_lng[41:37] == 0 && (s_lng[16:0] == 2 || s_lng[16:0] == 4)) begin
            br_o = {CT_BR_ALWAYS, s_lng[2], CT_BRT_IMM, s_lng[36:17]};
            iev_o.call = s_lng[2];
        end else begin
            valid_lng = s_lng == 0;
        end

        // §§5.2, 5.4. VLDB destinations 12..15 are not w registers.
        valid_ldb = 1'b1;
        if (s_ldb[6:5] == 2'b11) begin
            agu_o[1].p = s_ldb[15:13];
            agu_o[1].m = s_ldb[12:10];
            case (s_ldb[1:0])
                2'b00: begin
                    agu_o[1].mode = CT_AG_SP_INC;
                    agu_o[1].imm = {{3{s_ldb[15]}}, s_ldb[15:7], s_ldb[4:2], 5'b0};
                end
                2'b10: begin
                    agu_o[1].mode = CT_AG_POST_IMM;
                    agu_o[1].imm = {{9{s_ldb[12]}}, s_ldb[12:7], s_ldb[4:2], 2'b0};
                end
                2'b01: begin
                    case (s_ldb[9:7])
                        3'b010: agu_o[1].mode = CT_AG_POST_M;
                        3'b100: agu_o[1].mode = CT_AG_2D;
                        3'b110: if (!s_ldb[12]) agu_o[1].mode = CT_AG_3D;
                        default: agu_o[1].mode = CT_AG_NONE;
                    endcase
                end
                default: agu_o[1].mode = CT_AG_NONE;
            endcase
            valid_ldb = agu_o[1].mode != CT_AG_NONE;
        end else if (s_ldb[1:0] == 1 || (s_ldb[1:0] == 3 && !s_ldb[7])) begin
            agu_o[1] = s_ldb[1] ? addr8(s_ldb[15:8]) : addr9(s_ldb[15:7], 1'b1);
            valid_ldb = agu_o[1].mode != CT_AG_NONE;
            ls_o[1].op = s_ldb[1] ? CT_LS_V128 : CT_LS_V256;
            ls_o[1].st = 1'b0;
            ls_o[1].vdst = half_x(s_ldb[6:3], s_ldb[2]);
        end else begin
            valid_ldb = s_ldb == 0;
        end

        // LDA slot. Distinguish address spaces before choosing the data port.
        valid_lda = 1'b1;
        load_reg = memory_reg(s_lda[7:1]);
        load_addr = addr13(s_lda[20:8], 3'd5);
        ls_o[0].st = 1'b0;
        if (s_lda[1:0] == 2 && s_lda[7:6] == 3) begin
            agu_o[0] = ptr_step(s_lda[20:6], s_lda[3:0]);
            valid_lda = agu_o[0].mode != CT_AG_NONE;
        end else if (s_lda[0] && s_lda[9:8] == 0 &&
                     (s_lda[7:1] == 7'h15 || (load_reg != BAD_REG && s_lda[7:1] != 5))) begin
            mova_o.valid = 1'b1;
            mova_o.dst = s_lda[7:1] == 7'h15 ? {CT_RC_SPC, 5'd10} : load_reg;
            mova_o.imm = s_lda[20:10];
        end else if (s_lda[17:8] == 10'h00e && s_lda[2:0] == 0) begin
            tm_o.ld = 1'b1;
            tm_o.dst = s_lda[7:3];
            agu_o[0] = {CT_AG_IDX_IMM, s_lda[20:18], 3'b111, 20'b0};
        end else if (s_lda[19:8] == 12'h006 && s_lda[2:0] == 0) begin
            ss_o = {1'b1, s_lda[20], s_lda[7:3]};
            iev_o.sget = 1'b1;
        end else if (s_lda[20:8] == 0 && s_lda[1:0] == 2) begin
            scd_o = {3'b100, x_or_bm(s_lda[7:2])};
            valid_lda = scd_o.dst.mask != 0;
            iev_o.cget = 1'b1;
        end else if (s_lda[20:8] == 13'h70 && s_lda[2:0] == 4) begin
            scd_o = {1'b1, s_lda[3], ~s_lda[3], full_cm(s_lda[7:4])};
            valid_lda = scd_o.dst.mask != 0;
            iev_o.cget = 1'b1;
        end else if (s_lda[17:8] == 10'h200 && s_lda[2:0] == 7) begin
            agu_o[0] = {CT_AG_IDX_IMM, s_lda[20:18], 3'b111, 20'b0};
            ls_o[0].op = CT_LS_V128;
            ls_o[0].vdst = half_x(s_lda[7:4], s_lda[3]);
        end else if (s_lda[9:8] == 0 && s_lda[2:0] == 7) begin
            agu_o[0] = addr9(s_lda[20:12], 1'b0);
            ls_o[0].op = ct_lsop_e'(4'd2 + {2'b0, s_lda[11:10]});
            ls_o[0].sdst = {CT_RC_R, s_lda[7:3]};
        end else if (s_lda[10:8] == 4 && s_lda[2:0] == 0) begin
            agu_o[0] = addr9(s_lda[20:12], 1'b0);
            ls_o[0].op = s_lda[11] ? CT_LS_S16 : CT_LS_S8;
            ls_o[0].st = 1'b1;
            rd_o.sb = s_lda[7:3];
        end else if (s_lda[0] && load_reg != BAD_REG) begin
            agu_o[0] = addr13(s_lda[20:8], 3'd2);
            ls_o[0].op = CT_LS_W;
            ls_o[0].sdst = load_reg;
        end else if (s_lda[5:0] == 6'h03) begin
            agu_o[0] = addr13(s_lda[20:8], 3'd4);
            ls_o[0].op = CT_LS_Q;
            ls_o[0].vdst = {CT_VF_Q, 2'b0, s_lda[7:6], 4'h1};
        end else if (s_lda[2:0] == 7 || s_lda[1:0] == 2) begin
            agu_o[0] = load_addr;
            ls_o[0].op = CT_LS_V256;
            ls_o[0].vdst = s_lda[0] ? half_x(s_lda[7:4], s_lda[3]) : quarter_cm(s_lda[7:2]);
        end else begin
            valid_lda = s_lda == 0;
        end
        if (ls_o[0].op != CT_LS_NONE && agu_o[0].mode == CT_AG_NONE) valid_lda = 1'b0;
        if (ls_o[0].op >= CT_LS_Q && ls_o[0].vdst.mask == 0) valid_lda = 1'b0;

        // ST slot. §8.3 uses the complete three-bit dst, including 1x.
        valid_st = 1'b1;
        store_reg = memory_reg(s_st[7:1]);
        store_addr = addr13(s_st[20:8], 3'd5);
        ms_o.nb = s_st[20];
        ms_o.last = s_st[19:18];
        ls_o[2].st = 1'b1;
        if (s_st[1:0] == 1 && s_st[7:6] == 3) begin
            agu_o[2] = ptr_step(s_st[20:6], s_st[3:0]);
            valid_st = agu_o[2].mode != CT_AG_NONE;
        end else if (s_st[17:8] == 10'h278 && !s_st[0]) begin
            tm_o.st = 1'b1;
            rd_o.st = store_reg;
            valid_st = store_reg != BAD_REG;
            agu_o[2] = {CT_AG_IDX_IMM, s_st[20:18], 3'b111, 20'b0};
        end else if (s_st[17:8] == 10'h078 && !s_st[0]) begin
            ms_o.valid = 1'b1;
            ms_o.kind = CT_MS_WORD;
            rd_o.st = store_reg;
            valid_st = store_reg != BAD_REG && s_st[7:1] != 5;
        end else if (s_st[17:15] == 0 && s_st[11:8] == 4 && s_st[2:0] == 4) begin
            ms_o.valid = 1'b1;
            ms_o.kind = CT_MS_PH;
            ms_o.ptype = s_st[14:12];
            rd_o.st = {CT_RC_R, s_st[7:3]};
        end else if (s_st[10:8] == 4 && s_st[2:0] == 0) begin
            ms_o.valid = 1'b1;
            ms_o.kind = CT_MS_CPH;
            ms_o.op = s_st[14:13];
            ms_o.nw = s_st[12:11];
            rd_o.st = {CT_RC_R, s_st[7:3]};
            rd_o.cm = s_st[17:15];
        end else if (s_st[20:8] == 13'h1f0 && s_st[1:0] == 2) begin
            mcd_o = 1'b1;
            vrd_o.rs_en = 1'b1;
            vrd_o.rs = x_or_bm(s_st[7:2]);
        end else if (!s_st[0] && store_reg != BAD_REG && s_st != 0) begin
            agu_o[2] = addr13(s_st[20:8], 3'd2);
            ls_o[2].op = CT_LS_W;
            rd_o.st = store_reg;
        end else if (s_st[5:0] == 6'h2a) begin
            agu_o[2] = addr13(s_st[20:8], 3'd4);
            ls_o[2].op = CT_LS_Q;
            vrd_o.rq = s_st[7:6];
        end else if (s_st[0]) begin
            agu_o[2] = store_addr;
            vrd_o.rs_en = 1'b1;
            if (s_st[1]) begin
                ls_o[2].op = s_st[2] ? CT_LS_V256 : CT_LS_V128;
                vrd_o.rs = half_x(s_st[7:4], s_st[3]);
            end else begin
                ls_o[2].op = CT_LS_V256;
                vrd_o.rs = quarter_cm(s_st[7:2]);
            end
        end else begin
            valid_st = s_st == 0;
        end
        if (ls_o[2].op != CT_LS_NONE && agu_o[2].mode == CT_AG_NONE) valid_st = 1'b0;
        if (vrd_o.rs_en && vrd_o.rs.mask == 0) valid_st = 1'b0;
        iev_o.sput = ms_o.valid;
        iev_o.cput = mcd_o;
        iev_o.load = (ls_o[0].op != CT_LS_NONE && !ls_o[0].st) || ls_o[1].op != CT_LS_NONE;
        iev_o.store = (ls_o[0].op != CT_LS_NONE && ls_o[0].st) || ls_o[2].op != CT_LS_NONE;
        agrd_o[0] = {agu_o[0].p, agu_o[0].m};
        agrd_o[1] = {agu_o[1].p, agu_o[1].m};
        agrd_o[2] = {agu_o[2].p, agu_o[2].m};

        // §4.3. The only supported configuration disables Tier 2.
        sys_o.err = (TIER2 != 0) || !packet_valid || s_nop || s_vec != 26'h1e0 ||
                    !(valid_lda && valid_ldb && valid_st && valid_alu && valid_mv && valid_lng);
        if (sys_o.err) begin
            sys_o.done = 1'b1;
            sys_o.evt = '1;
            iev_o = '1;
        end
`ifdef CT_DECODE_FAULT_BANK
        // Negative controls only. No mutation changes an input or the testbench.
        case (variant)
            2: if (!packet_valid && pkt_i[3:0] == 1 && pkt_i[4])
                sys_o.err = 1'b0;  // DEC_NO_TEMPLATE: ignore a fill bit.
            3: if (pkt_i == 128'h1)
                alu_o.op = CT_ALU_ADD;  // DEC_IDLE: activate the absent unit.
            4: if (s_ldb[7:0] == 8'he0)
                sys_o.err = 1'b1;  // DEC_TIER1: reject PADDB as invalid UNPACK.
            5: if (s_vec == 26'he000 && pkt_i[5:0] == 6'h9)
                sys_o.err = 1'b0;  // DEC_TIER2: accept vector ADD.
            6: if (s_mv == 0 && pkt_i[3:0] == 9)
                sys_o.err = 1'b0;  // DEC_RESERVED: treat zero MV as NOP.
            7: if (s_nop && valid_lng && |s_lng)
                sys_o.err = 1'b0;  // DEC_ERR_ALL: ignore invalid NOP beside LNG.
            default: ;
        endcase
        if (!sys_o.err) begin
            case (variant)
                8: if (mov_o.op == CT_MOV_REG && rd_o.mv == {CT_RC_SPC, 5'd6})
                    rd_o.mv = {CT_RC_R, 5'd6};  // DEC_SREG: lose CORE_ID class.
                9: if (br_o.tsel == CT_BRT_P && br_o.kind == CT_BR_ALWAYS && rd_o.bp[1])
                    rd_o.bp[1] = 1'b0;  // DEC_RD: truncate indirect pointer.
                10: if (agu_o[1].mode == CT_AG_SP_INC && agu_o[1].imm[16])
                    agu_o[1].imm[19:17] = 3'b0;  // DEC_AGU: zero-extend SP step.
                11: if (alu_o.op == CT_ALU_ADD && alu_o.use_imm && alu_o.imm[6])
                    alu_o.imm[10:7] = 4'b0;  // DEC_ALU: zero-extend negative add.
                12: if (mov_o.op == CT_MOV_REG && mov_o.dly == 6)
                    mov_o.dly = 3'd5;  // DEC_MOV: saturate one cycle too early.
                13: if (mova_o.valid && mova_o.imm[10])
                    mova_o.imm[10] = 1'b0;  // DEC_MOVA: drop sign.
                14: if (br_o.kind == CT_BR_ALWAYS && br_o.tsel == CT_BRT_P)
                    br_o.link = 1'b0;  // DEC_BR: JL decoded as J.
                15: if (ls_o[0].op == CT_LS_S16)
                    ls_o[0].st = 1'b0;  // DEC_LS: lose subword store.
                16: if (ls_o[1].op == CT_LS_V128 && ls_o[1].vdst.mask == 2)
                    ls_o[1].vdst.mask = 4'd1;  // DEC_VSEL: swap high to low.
                17: if (mcd_o)
                    vrd_o.rs_en = 1'b0;  // DEC_VRD: suppress cascade source.
                18: if (vmov_o.valid && vmov_o.src.file == CT_VF_X &&
                        vmov_o.src.mask == 2 && vmov_o.dst.file == CT_VF_Q)
                    vmov_o.byp_src = 1'b1;  // DEC_VMOV: bypass wh to q.
                19: if (lk_o.valid && !lk_o.id_reg && lk_o.cond && &lk_o.id)
                    lk_o.id[5] = 1'b0;  // DEC_LOCK: truncate immediate ID.
                20: if (ms_o.valid && ms_o.kind == CT_MS_CPH && &ms_o.last)
                    ms_o.last[0] = 1'b0;  // DEC_STREAM: collapse TLAST 11 to 10.
                21: if (scd_o.valid && scd_o.zhi)
                    scd_o.zhi = 1'b0;  // DEC_SCD: lose zeroing on vmov.lo.
                22: if (sys_o.evt[3])
                    sys_o.evt = 4'b0010;  // DEC_SYS: truncate event index.
                23: if (iev_o.sget && iev_o.sput)
                    iev_o.sput = 1'b0;  // DEC_IEV: pick only one stream class.
                default: ;
            endcase
        end
`endif
    end
endmodule
