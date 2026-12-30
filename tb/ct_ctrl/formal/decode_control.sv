// Control-slot projection of the packet templates in AIE2 ISA section 3.3.
module ct_ctrl_decode_control import ct_pkg::*; (
    input logic [127:0] bits_i,
    input logic [4:0] len_i,
    input ct_br_ctl_t br_i,
    input ct_sys_ctl_t sys_i,
    input ct_iev_t iev_i,
    output logic consistent_o
);
    typedef struct packed {
        logic valid;
        logic [1:0] control_slot;
        logic [41:0] control_bits;
        logic other_slots_nop;
        logic reserved_slot;
    } template_t;
    template_t match;
    always_comb begin
        match = '0;
        case (len_i)
            5'd2: begin
                if ((bits_i[15:0] & 16'h7fff) == 16'h1)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[15:0] & 16'h8000) == 16'h0, bits_i[15]}; // I16_NOP
            end
            5'd4: begin
                if ((bits_i[31:0] & 32'hf800003f) == 32'h19)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[31:0] & 32'h7ffffc0) == 32'h0, 1'b0}; // I32_LDA
                else if ((bits_i[31:0] & 32'hf800003f) == 32'h8000019)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[31:0] & 32'h7ffffc0) == 32'h0, 1'b0}; // I32_ST
                else if ((bits_i[31:0] & 32'hf800007f) == 32'h10000019)
                    match = {1'b1, 2'd1, 42'(bits_i[7 +: 20]), (bits_i[31:0] & 32'h0) == 32'h0, 1'b0}; // I32_ALU
                else if ((bits_i[31:0] & 32'hf800001f) == 32'h18000019)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[31:0] & 32'h7ffffe0) == 32'h700, bits_i[5 +: 22] == '0}; // I32_MV
                else if ((bits_i[31:0] & 32'hf80007ff) == 32'h38000019)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[31:0] & 32'h7fff800) == 32'h0, 1'b0}; // I32_LDB
                else if ((bits_i[31:0] & 32'h3f) == 32'h9)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[31:0] & 32'hffffffc0) == 32'h7800, bits_i[6 +: 26] == '0}; // I32_VEC
            end
            5'd6: begin
                if ((bits_i[47:0] & 48'h3f) == 48'h15)
                    match = {1'b1, 2'd2, 42'(bits_i[6 +: 42]), (bits_i[47:0] & 48'h0) == 48'h0, 1'b0}; // I48_LNG
                else if ((bits_i[47:0] & 48'h1f) == 48'hd)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[47:0] & 48'hffffffffffe0) == 48'h700, bits_i[5 +: 22] == '0}; // I48_LDA_MV
                else if ((bits_i[47:0] & 48'h3f) == 48'h35)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[47:0] & 48'hffffffffffc0) == 48'h0, 1'b0}; // I48_LDA_ST
                else if ((bits_i[47:0] & 48'h7f) == 48'h1d)
                    match = {1'b1, 2'd1, 42'(bits_i[7 +: 20]), (bits_i[47:0] & 48'hfffff8000000) == 48'h0, 1'b0}; // I48_LDA_ALU
                else if ((bits_i[47:0] & 48'h7f) == 48'h3d)
                    match = {1'b1, 2'd1, 42'(bits_i[7 +: 20]), (bits_i[47:0] & 48'hfffff8000000) == 48'h0, 1'b0}; // I48_ST_ALU
                else if ((bits_i[47:0] & 48'h7ff) == 48'h7d)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[47:0] & 48'hfffffffff800) == 48'h0, 1'b0}; // I48_LDA_LDB
                else if ((bits_i[47:0] & 48'hf8000000001f) == 48'h5)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[47:0] & 48'h7ffffffffe0) == 48'h700, bits_i[5 +: 22] == '0}; // I48_LDB_MV
                else if ((bits_i[47:0] & 48'hf8000000003f) == 48'h80000000005)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[47:0] & 48'h7ffffffffc0) == 48'h0, 1'b0}; // I48_LDB_ST
                else if ((bits_i[47:0] & 48'hf8000000007f) == 48'h100000000005)
                    match = {1'b1, 2'd1, 42'(bits_i[7 +: 20]), (bits_i[47:0] & 48'h7fff8000000) == 48'h0, 1'b0}; // I48_LDB_ALU
            end
            5'd8: begin
                if ((bits_i[63:0] & 64'hffc0000000000fff) == 64'h843)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[63:0] & 64'h3fffff000) == 64'h38000, bits_i[12 +: 22] == '0}; // I64_ALU_MV
                else if ((bits_i[63:0] & 64'h7fc0000000000fff) == 64'h43)
                    match = {1'b1, 2'd2, 42'(bits_i[12 +: 42]), (bits_i[63:0] & 64'h8000000000000000) == 64'h0, bits_i[63]}; // I64_NOP_LNG
                else if ((bits_i[63:0] & 64'hffc000030000003f) == 64'h100000023)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[63:0] & 64'hffffffc0) == 64'h7800, bits_i[6 +: 26] == '0}; // I64_ALU_VEC
                else if ((bits_i[63:0] & 64'hf800001f0000003f) == 64'h600000023)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[63:0] & 64'h7ffffe0ffffffc0) == 64'h70000007800, bits_i[6 +: 26] == '0 || bits_i[37 +: 22] == '0}; // I64_MV_VEC
                else if ((bits_i[63:0] & 64'hf80007ff0000003f) == 64'h23)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[63:0] & 64'h7fff800ffffffc0) == 64'h7800, bits_i[6 +: 26] == '0}; // I64_LDB_VEC
                else if ((bits_i[63:0] & 64'h7ff0000003f) == 64'h400000023)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[63:0] & 64'hfffff800ffffffc0) == 64'h7800, bits_i[6 +: 26] == '0}; // I64_LDA_VEC
                else if ((bits_i[63:0] & 64'h7ff0000003f) == 64'h200000023)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[63:0] & 64'hfffff800ffffffc0) == 64'h7800, bits_i[6 +: 26] == '0}; // I64_ST_VEC
                else if ((bits_i[63:0] & 64'h7fc00000fff) == 64'h3)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[63:0] & 64'hfffff803fffff000) == 64'h38000, bits_i[12 +: 22] == '0}; // I64_ST_MV
                else if ((bits_i[63:0] & 64'h7f) == 64'h13)
                    match = {1'b1, 2'd1, 42'(bits_i[7 +: 20]), (bits_i[63:0] & 64'hfffffffff8000000) == 64'h0, 1'b0}; // I64_LDA_LDB_ALU
                else if ((bits_i[63:0] & 64'h3f) == 64'h33)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[63:0] & 64'hffffffffffffffc0) == 64'h0, 1'b0}; // I64_LDA_LDB_ST
                else if ((bits_i[63:0] & 64'h7f) == 64'h53)
                    match = {1'b1, 2'd1, 42'(bits_i[7 +: 20]), (bits_i[63:0] & 64'hfffffffff8000000) == 64'h0, 1'b0}; // I64_ST_LDB_ALU
            end
            5'd10: begin
                if ((bits_i[79:0] & 80'hf800000000010000003f) == 80'h10000001b)
                    match = {1'b1, 2'd1, 42'(bits_i[55 +: 20]), (bits_i[79:0] & 80'h7ffffeffffffc0) == 80'h7000007800, bits_i[6 +: 26] == '0 || bits_i[33 +: 22] == '0}; // I80_ALU_MV_VEC
                else if ((bits_i[79:0] & 80'hf800000000010000003f) == 80'h1b)
                    match = {1'b1, 2'd2, 42'(bits_i[33 +: 42]), (bits_i[79:0] & 80'hffffffc0) == 80'h7800, bits_i[6 +: 26] == '0}; // I80_LNG_VEC
                else if ((bits_i[79:0] & 80'h7c0000000000fff) == 80'h8bb)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[79:0] & 80'hfffff8000003fffff000) == 80'h38000, bits_i[12 +: 22] == '0}; // I80_LDA_ALU_MV
                else if ((bits_i[79:0] & 80'h7c0000000000fff) == 80'hbb)
                    match = {1'b1, 2'd2, 42'(bits_i[12 +: 42]), (bits_i[79:0] & 80'hfffff800000000000000) == 80'h0, 1'b0}; // I80_LDA_LNG
                else if ((bits_i[79:0] & 80'h7c000030000003f) == 80'h2b)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[79:0] & 80'hfffff8000000ffffffc0) == 80'h7800, bits_i[6 +: 26] == '0}; // I80_LDA_ALU_VEC
                else if ((bits_i[79:0] & 80'h7fc00000fff) == 80'hebb)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[79:0] & 80'hfffffffff803fffff000) == 80'h38000, bits_i[12 +: 22] == '0}; // I80_LDA_LDB_MV
                else if ((bits_i[79:0] & 80'h7ff0000003f) == 80'h1d0000000b)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[79:0] & 80'hfffffffff800ffffffc0) == 80'h7800, bits_i[6 +: 26] == '0}; // I80_LDA_LDB_VEC
                else if ((bits_i[79:0] & 80'h1f0000003f) == 80'h20000000b)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[79:0] & 80'hffffffffffe0ffffffc0) == 80'h70000007800, bits_i[6 +: 26] == '0 || bits_i[37 +: 22] == '0}; // I80_LDA_MV_VEC
                else if ((bits_i[79:0] & 80'h3ff800007f) == 80'h7b)
                    match = {1'b1, 2'd1, 42'(bits_i[7 +: 20]), (bits_i[79:0] & 80'hffffffffffc000000000) == 80'h0, 1'b0}; // I80_LDA_ST_ALU
                else if ((bits_i[79:0] & 80'h3c00000fff) == 80'h2bb)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[79:0] & 80'hffffffffffc3fffff000) == 80'h38000, bits_i[12 +: 22] == '0}; // I80_LDA_ST_MV
                else if ((bits_i[79:0] & 80'h3f0000003f) == 80'h90000000b)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[79:0] & 80'hffffffffffc0ffffffc0) == 80'h7800, bits_i[6 +: 26] == '0}; // I80_LDA_ST_VEC
                else if ((bits_i[79:0] & 80'hf80007c0000000000fff) == 80'h83b)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[79:0] & 80'h7fff8000003fffff000) == 80'h38000, bits_i[12 +: 22] == '0}; // I80_LDB_ALU_MV
                else if ((bits_i[79:0] & 80'hf80007c0000000000fff) == 80'h3b)
                    match = {1'b1, 2'd2, 42'(bits_i[12 +: 42]), (bits_i[79:0] & 80'h7fff800000000000000) == 80'h0, 1'b0}; // I80_LDB_LNG
                else if ((bits_i[79:0] & 80'hf80007c000030000003f) == 80'h20000002b)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[79:0] & 80'h7fff8000000ffffffc0) == 80'h7800, bits_i[6 +: 26] == '0}; // I80_LDB_ALU_VEC
                else if ((bits_i[79:0] & 80'hf8000000001f0000003f) == 80'h60000000b)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[79:0] & 80'h7ffffffffe0ffffffc0) == 80'h70000007800, bits_i[6 +: 26] == '0 || bits_i[37 +: 22] == '0}; // I80_LDB_MV_VEC
                else if ((bits_i[79:0] & 80'h7fc00000fff) == 80'h6bb)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[79:0] & 80'hfffffffff803fffff000) == 80'h38000, bits_i[12 +: 22] == '0}; // I80_ST_LDB_MV
                else if ((bits_i[79:0] & 80'h7ff0000003f) == 80'h10000000b)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[79:0] & 80'hfffffffff800ffffffc0) == 80'h7800, bits_i[6 +: 26] == '0}; // I80_ST_LDB_VEC
                else if ((bits_i[79:0] & 80'h7c0000000000fff) == 80'h93b)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[79:0] & 80'hfffff8000003fffff000) == 80'h38000, bits_i[12 +: 22] == '0}; // I80_ST_ALU_MV
                else if ((bits_i[79:0] & 80'h7c0000000000fff) == 80'h13b)
                    match = {1'b1, 2'd2, 42'(bits_i[12 +: 42]), (bits_i[79:0] & 80'hfffff800000000000000) == 80'h0, 1'b0}; // I80_ST_LNG
                else if ((bits_i[79:0] & 80'h7c000030000003f) == 80'h10000002b)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[79:0] & 80'hfffff8000000ffffffc0) == 80'h7800, bits_i[6 +: 26] == '0}; // I80_ST_ALU_VEC
                else if ((bits_i[79:0] & 80'h1f0000003f) == 80'h40000000b)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[79:0] & 80'hffffffffffe0ffffffc0) == 80'h70000007800, bits_i[6 +: 26] == '0 || bits_i[37 +: 22] == '0}; // I80_ST_MV_VEC
            end
            5'd12: begin
                if ((bits_i[95:0] & 96'h10000003f) == 96'h100000007)
                    match = {1'b1, 2'd1, 42'(bits_i[55 +: 20]), (bits_i[95:0] & 96'hfffff800007ffffeffffffc0) == 96'h7000007800, bits_i[6 +: 26] == '0 || bits_i[33 +: 22] == '0}; // I96_LDA_ALU_MV_VEC
                else if ((bits_i[95:0] & 96'h10000003f) == 96'h7)
                    match = {1'b1, 2'd2, 42'(bits_i[33 +: 42]), (bits_i[95:0] & 96'hfffff80000000000ffffffc0) == 96'h7800, bits_i[6 +: 26] == '0}; // I96_LDA_LNG_VEC
                else if ((bits_i[95:0] & 96'h10000003f) == 96'h100000017)
                    match = {1'b1, 2'd1, 42'(bits_i[55 +: 20]), (bits_i[95:0] & 96'hfffff800007ffffeffffffc0) == 96'h7000007800, bits_i[6 +: 26] == '0 || bits_i[33 +: 22] == '0}; // I96_ST_ALU_MV_VEC
                else if ((bits_i[95:0] & 96'h10000003f) == 96'h17)
                    match = {1'b1, 2'd2, 42'(bits_i[33 +: 42]), (bits_i[95:0] & 96'hfffff80000000000ffffffc0) == 96'h7800, bits_i[6 +: 26] == '0}; // I96_ST_LNG_VEC
                else if ((bits_i[95:0] & 96'h80000000001f0000003f) == 96'h1a00000027)
                    match = {1'b1, 2'd1, 42'(bits_i[59 +: 20]), (bits_i[95:0] & 96'hffff000007ffffe0ffffffc0) == 96'h70000007800, bits_i[6 +: 26] == '0 || bits_i[37 +: 22] == '0}; // I96_LDB_ALU_MV_VEC
                else if ((bits_i[95:0] & 96'h80000000001f0000003f) == 96'ha00000027)
                    match = {1'b1, 2'd2, 42'(bits_i[37 +: 42]), (bits_i[95:0] & 96'hffff000000000000ffffffc0) == 96'h7800, bits_i[6 +: 26] == '0}; // I96_LDB_LNG_VEC
                else if ((bits_i[95:0] & 96'h7c0000000000fff) == 96'h8b7)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[95:0] & 96'hfffffffff8000003fffff000) == 96'h38000, bits_i[12 +: 22] == '0}; // I96_LDA_LDB_ALU_MV
                else if ((bits_i[95:0] & 96'h7c0000000000fff) == 96'hb7)
                    match = {1'b1, 2'd2, 42'(bits_i[12 +: 42]), (bits_i[95:0] & 96'hfffffffff800000000000000) == 96'h0, 1'b0}; // I96_LDA_LDB_LNG
                else if ((bits_i[95:0] & 96'h7c000030000003f) == 96'h300000027)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[95:0] & 96'hfffffffff8000000ffffffc0) == 96'h7800, bits_i[6 +: 26] == '0}; // I96_LDA_LDB_ALU_VEC
                else if ((bits_i[95:0] & 96'h1f0000003f) == 96'h200000027)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[95:0] & 96'hffffffffffffffe0ffffffc0) == 96'h70000007800, bits_i[6 +: 26] == '0 || bits_i[37 +: 22] == '0}; // I96_LDA_LDB_MV_VEC
                else if ((bits_i[95:0] & 96'h7c0000000001fff) == 96'h137)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[95:0] & 96'hfffffffff8000003ffffe000) == 96'h0, 1'b0}; // I96_LDA_LDB_ALU_ST
                else if ((bits_i[95:0] & 96'h3c00000fff) == 96'hf7)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[95:0] & 96'hffffffffffffffc3fffff000) == 96'h38000, bits_i[12 +: 22] == '0}; // I96_LDA_LDB_ST_MV
                else if ((bits_i[95:0] & 96'h3f0000003f) == 96'he00000027)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[95:0] & 96'hffffffffffffffc0ffffffc0) == 96'h7800, bits_i[6 +: 26] == '0}; // I96_LDA_LDB_ST_VEC
                else if ((bits_i[95:0] & 96'hfff) == 96'h877)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[95:0] & 96'hffffffffffc00003fffff000) == 96'h38000, bits_i[12 +: 22] == '0}; // I96_LDA_ST_ALU_MV
                else if ((bits_i[95:0] & 96'hfff) == 96'h77)
                    match = {1'b1, 2'd2, 42'(bits_i[12 +: 42]), (bits_i[95:0] & 96'hffffffffffc0000000000000) == 96'h0, 1'b0}; // I96_LDA_ST_LNG
                else if ((bits_i[95:0] & 96'h30000003f) == 96'h27)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[95:0] & 96'hffffffffffc00000ffffffc0) == 96'h7800, bits_i[6 +: 26] == '0}; // I96_LDA_ST_ALU_VEC
                else if ((bits_i[95:0] & 96'h7c0000000000fff) == 96'h837)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[95:0] & 96'hfffffffff8000003fffff000) == 96'h38000, bits_i[12 +: 22] == '0}; // I96_ST_LDB_ALU_MV
                else if ((bits_i[95:0] & 96'h7c0000000000fff) == 96'h37)
                    match = {1'b1, 2'd2, 42'(bits_i[12 +: 42]), (bits_i[95:0] & 96'hfffffffff800000000000000) == 96'h0, 1'b0}; // I96_ST_LDB_LNG
                else if ((bits_i[95:0] & 96'h7c000030000003f) == 96'h100000027)
                    match = {1'b1, 2'd1, 42'(bits_i[34 +: 20]), (bits_i[95:0] & 96'hfffffffff8000000ffffffc0) == 96'h7800, bits_i[6 +: 26] == '0}; // I96_ST_LDB_ALU_VEC
                else if ((bits_i[95:0] & 96'h1f0000003f) == 96'h600000027)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[95:0] & 96'hffffffffffffffe0ffffffc0) == 96'h70000007800, bits_i[6 +: 26] == '0 || bits_i[37 +: 22] == '0}; // I96_ST_LDB_MV_VEC
            end
            5'd14: begin
                if ((bits_i[111:0] & 112'h10000003f) == 112'h10000000f)
                    match = {1'b1, 2'd1, 42'(bits_i[55 +: 20]), (bits_i[111:0] & 112'hfffffffff800007ffffeffffffc0) == 112'h7000007800, bits_i[6 +: 26] == '0 || bits_i[33 +: 22] == '0}; // I112_LDA_LDB_ALU_MV_VEC
                else if ((bits_i[111:0] & 112'h10000003f) == 112'hf)
                    match = {1'b1, 2'd2, 42'(bits_i[33 +: 42]), (bits_i[111:0] & 112'hfffffffff80000000000ffffffc0) == 112'h7800, bits_i[6 +: 26] == '0}; // I112_LDA_LDB_LNG_VEC
                else if ((bits_i[111:0] & 112'h10000003f) == 112'h10000001f)
                    match = {1'b1, 2'd1, 42'(bits_i[55 +: 20]), (bits_i[111:0] & 112'hfffffffff800007ffffeffffffc0) == 112'h7000007800, bits_i[6 +: 26] == '0 || bits_i[33 +: 22] == '0}; // I112_ST_LDB_ALU_MV_VEC
                else if ((bits_i[111:0] & 112'h10000003f) == 112'h1f)
                    match = {1'b1, 2'd2, 42'(bits_i[33 +: 42]), (bits_i[111:0] & 112'hfffffffff80000000000ffffffc0) == 112'h7800, bits_i[6 +: 26] == '0}; // I112_ST_LDB_LNG_VEC
                else if ((bits_i[111:0] & 112'h1000007ff) == 112'h10000007f)
                    match = {1'b1, 2'd1, 42'(bits_i[55 +: 20]), (bits_i[111:0] & 112'hfffffffff800007ffffefffff800) == 112'h7000000000, bits_i[33 +: 22] == '0}; // I112_LDA_LDB_ALU_MV_ST
                else if ((bits_i[111:0] & 112'h1000007ff) == 112'h7f)
                    match = {1'b1, 2'd2, 42'(bits_i[33 +: 42]), (bits_i[111:0] & 112'hfffffffff80000000000fffff800) == 112'h0, 1'b0}; // I112_LDA_LDB_LNG_ST
                else if ((bits_i[111:0] & 112'h6000000000003f) == 112'h2f)
                    match = {1'b1, 2'd1, 42'(bits_i[55 +: 20]), (bits_i[111:0] & 112'hfffffffff800001fffffffffffc0) == 112'h7800, bits_i[6 +: 26] == '0}; // I112_LDA_LDB_ALU_ST_VEC
                else if ((bits_i[111:0] & 112'h3fffc000000000003f) == 112'h4000000000002f)
                    match = {1'b1, 2'd0, 42'(0), (bits_i[111:0] & 112'hffffffffffc0003fffffffffffc0) == 112'h3800007800, bits_i[6 +: 26] == '0 || bits_i[32 +: 22] == '0}; // I112_LDA_ST_MV_VEC
            end
            5'd16: begin
                if ((bits_i[127:0] & 128'h8000001) == 128'h8000000)
                    match = {1'b1, 2'd1, 42'(bits_i[50 +: 20]), (bits_i[127:0] & 128'hffffffffffffffc00003fffff7fffffe) == 128'h3800003c0, bits_i[1 +: 26] == '0 || bits_i[28 +: 22] == '0}; // I128_LDB_LDA_ST_ALU_MV_VEC
                else if ((bits_i[127:0] & 128'h8000001) == 128'h0)
                    match = {1'b1, 2'd2, 42'(bits_i[28 +: 42]), (bits_i[127:0] & 128'hffffffffffffffc00000000007fffffe) == 128'h3c0, bits_i[1 +: 26] == '0}; // I128_LDB_LDA_ST_LNG_VEC
            end
            default: match = '0;
        endcase
    end

    ct_br_ctl_t branch;
    logic done;
    logic [3:0] event_mask;
    logic control_known;
    logic [19:0] alu;
    logic [41:0] lng;

    always_comb begin
        branch = '0;
        done = 1'b0;
        event_mask = '0;
        alu = match.control_bits[19:0];
        lng = match.control_bits;
        // AIE2 ISA sections 4.4 and 8.4.
        case (match.control_slot)
            1: begin
                if (!alu[0]) begin
                    case (alu[6:1])
                        6'b000100, 6'b010100: if (alu[19:10] == 0) begin
                            branch.kind = CT_BR_ALWAYS;
                            branch.link = alu[5];
                            branch.tsel = CT_BRT_P;
                        end
                        6'b001100: begin
                            branch.kind = CT_BR_NZ;
                            branch.tsel = CT_BRT_P;
                        end
                        6'b011000: if (alu[19:7] == 0) begin
                            branch.kind = CT_BR_ALWAYS;
                            branch.tsel = CT_BRT_LR;
                        end
                        default: begin end
                    endcase
                end
                done = alu == 20'h00010;
                if (alu[17:0] == 18'h00020)
                    event_mask[alu[19:18]] = 1'b1;
            end
            2: begin
                branch.target = lng[36:17];
                if (lng[15:3] == 0) begin
                    if (lng[2:0] == 3'b110)
                        branch.kind = lng[16] ? CT_BR_NZ : CT_BR_Z;
                    else if (lng[41:37] == 0 && !lng[16] &&
                             (lng[2:0] inside {3'b010, 3'b100})) begin
                        branch.kind = CT_BR_ALWAYS;
                        branch.link = lng[2];
                    end
                end
            end
            default: begin end
        endcase

        control_known = match.control_bits == 0 || branch.kind != CT_BR_NONE ||
                        done || event_mask != 0;
        // Error packets only define err. The remaining instruction classes
        // and errors from unmodeled instructions are abstracted here.
        if (!match.valid || match.reserved_slot)
            consistent_o = sys_i.err;
        else if (sys_i.err)
            consistent_o = !(control_known && match.other_slots_nop);
        else begin
            consistent_o = br_i.kind == branch.kind && br_i.link == branch.link &&
                (branch.kind == CT_BR_NONE || br_i.tsel == branch.tsel) &&
                (branch.kind == CT_BR_NONE || branch.tsel != CT_BRT_IMM ||
                 br_i.target == branch.target) &&
                sys_i.done == done && sys_i.evt == event_mask &&
                iev_i.call == branch.link &&
                iev_i.ret == (branch.kind == CT_BR_ALWAYS && branch.tsel == CT_BRT_LR);
            if (control_known && match.other_slots_nop)
                consistent_o = consistent_o && iev_i[8:0] == 0;
        end
    end
endmodule
