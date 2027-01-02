// Instruction decoder of the core. The behavior is specified in
// docs/spec/ct/ct_decode.md. Rule names from that document mark the code that implements
// them. A section number behind a pattern is the section of the instruction set manual
// that defines the encoding.
//
// The packet is split into its slots first. Then each slot is decoded on its own: every
// instruction (DEC_TIER1, DEC_TIER2) has one line with all fixed bits of its encoding, written
// as in the manual, and the register and mode fields that must exist. In the mv slot, the
// lowest bits first sort the tier2 instructions into classes, a line then compares the rest,
// and the elementwise instructions share one line and a table of their opcodes. No value of a
// slot matches two lines. A slot that matches no line and is not the no-operation of the slot
// is an error, so reserved encodings need no lines of their own. The lines of tier2
// instructions match nothing if TIER2 is 0.
// The last part collects what the slots give to the same unit.
//
// A unit that the packet does not use gets its idle control word (DEC_IDLE): a valid bit or
// a kind bit comes from the match of an instruction, an op or a mode is NONE or NOP unless
// a match selects another one. A slot that the packet does not have is a no-operation.
//
// Prefixes name the slot: a_ is lda, b_ is ldb, s_ is st, x_ is alu, m_ is mv, l_ is lng,
// v_ is vec.
module ct_decode import ct_pkg::*; #(
    parameter int TIER2 = 1
) (
    input  logic        [127:0] pkt_i,
    output ct_rd_t              rd_o,
    output ct_agrd_t      [2:0] agrd_o,
    output ct_agu_ctl_t   [2:0] agu_o,
    output ct_alu_ctl_t         alu_o,
    output ct_mov_ctl_t         mov_o,
    output ct_mova_ctl_t        mova_o,
    output ct_br_ctl_t          br_o,
    output ct_sys_ctl_t         sys_o,
    output ct_iev_t             iev_o,
    output ct_lk_ctl_t          lk_o,
    output ct_ss_ctl_t          ss_o,
    output ct_ms_ctl_t          ms_o,
    output ct_tm_ctl_t          tm_o,
    output ct_ls_ctl_t    [2:0] ls_o,
    output ct_scd_ctl_t         scd_o,
    output logic                mcd_o,
    output ct_vmov_ctl_t        vmov_o,
    output ct_vrd_t             vrd_o,
    output ct_t2_t              t2_o
);
    if (TIER2 != 0 && TIER2 != 1) begin : gen_invalid_tier2
        $fatal(1, "TIER2 must be one of 0, 1");
    end

    localparam logic T2 = TIER2 != 0;

    // ===========================================================================
    // Slots of the packet
    // ===========================================================================
    // The only no-operation of each slot (4.5)
    localparam logic [20:0] NOPA  = '0;
    localparam logic [15:0] NOPB  = '0;
    localparam logic [20:0] NOPS  = '0;
    localparam logic [19:0] NOPX  = '0;
    localparam logic [21:0] NOPM  = {16'b0, 4'b1110, 2'b00};
    localparam logic [25:0] NOPV  = {17'b0, 4'b1111, 5'b00000};
    localparam logic [41:0] NOPXM = '0;

    // Slots in the patterns of the templates
    localparam logic [20:0] LDA = 21'b?;
    localparam logic [15:0] LDB = 16'b?;
    localparam logic [20:0] ST  = 21'b?;
    localparam logic [19:0] ALU = 20'b?;
    localparam logic [21:0] MV  = 22'b?;
    localparam logic [25:0] VEC = 26'b?;
    // 43 bits that hold {alu, mv, 1} or {lng, 0} (3.1)
    localparam logic [42:0] ALU_MV = 43'b?;

    logic [20:0] lda, st;
    logic [15:0] ldb;
    logic [25:0] vec;
    logic [19:0] alu_bits, alu;
    logic [21:0] mv_bits, mv;
    logic [41:0] lng;
    logic        is_pair;         // alu and mv, not lng. The lowest bit of ALU_MV.
    logic        no_template;
    logic [15:0] c0;              // constant bits, which the pattern has compared
    logic [12:0] c1;
    logic [10:0] c2;

    // DEC_SLOT: one row for each template of 3.3. The pattern repeats the layout of the
    // manual. The assignment takes the packet apart in the same order. A template with an
    // lng slot shares the row of the template with alu and mv in its place.
    always_comb begin
        lda         = NOPA;
        ldb         = NOPB;
        st          = NOPS;
        alu_bits    = NOPX;
        mv_bits     = NOPM;
        is_pair     = 1'b1;
        vec         = NOPV;
        no_template = 1'b0;
        {c0, c1, c2} = '0;

        unique case (1'b1)
            // 16, 32 and 128 bits (3.3.1). The bit of the nop slot must be 0 like the
            // padding (DEC_RESERVED).
            pkt_i ==? {112'b?, 1'b0, 11'b0, 4'b0001}: ;             // I16_NOP
            pkt_i ==? {96'b?, 5'b00000, LDA, 2'b01, 4'b1001}:       // I32_LDA
                {c0[4:0], lda, c1[5:0]} = pkt_i[31:0];
            pkt_i ==? {96'b?, 5'b00001, ST, 2'b01, 4'b1001}:        // I32_ST
                {c0[4:0], st, c1[5:0]} = pkt_i[31:0];
            pkt_i ==? {96'b?, 5'b00010, ALU, 3'b001, 4'b1001}:      // I32_ALU
                {c0[4:0], alu_bits, c1[6:0]} = pkt_i[31:0];
            pkt_i ==? {96'b?, 5'b00011, MV, 1'b1, 4'b1001}:         // I32_MV
                {c0[4:0], mv_bits, c1[4:0]} = pkt_i[31:0];
            pkt_i ==? {96'b?, 5'b00111, LDB, 7'b0000001, 4'b1001}:  // I32_LDB
                {c0[4:0], ldb, c1[10:0]} = pkt_i[31:0];
            pkt_i ==? {96'b?, VEC, 2'b00, 4'b1001}:                 // I32_VEC
                {vec, c1[5:0]} = pkt_i[31:0];
            // I128_LDB_LDA_ST_ALU_MV_VEC, I128_LDB_LDA_ST_LNG_VEC
            pkt_i ==? {LDB, LDA, ST, ALU_MV, VEC, 1'b0}:
                {ldb, lda, st, alu_bits, mv_bits, is_pair, vec, c1[0]} = pkt_i;

            // 48 bits (3.3.2)
            pkt_i ==? {80'b?, ALU, MV, 3'b010, 3'b101}: begin       // I48_LNG
                {alu_bits, mv_bits, c1[5:0]} = pkt_i[47:0];
                is_pair = 1'b0;
            end
            pkt_i ==? {80'b?, LDA, MV, 2'b01, 3'b101}:              // I48_LDA_MV
                {lda, mv_bits, c1[4:0]} = pkt_i[47:0];
            pkt_i ==? {80'b?, LDA, ST, 3'b110, 3'b101}:             // I48_LDA_ST
                {lda, st, c1[5:0]} = pkt_i[47:0];
            pkt_i ==? {80'b?, LDA, ALU, 4'b0011, 3'b101}:           // I48_LDA_ALU
                {lda, alu_bits, c1[6:0]} = pkt_i[47:0];
            pkt_i ==? {80'b?, ST, ALU, 4'b0111, 3'b101}:            // I48_ST_ALU
                {st, alu_bits, c1[6:0]} = pkt_i[47:0];
            pkt_i ==? {80'b?, LDA, LDB, 8'b00001111, 3'b101}:       // I48_LDA_LDB
                {lda, ldb, c1[10:0]} = pkt_i[47:0];
            pkt_i ==? {80'b?, 5'b00000, LDB, MV, 2'b00, 3'b101}:    // I48_LDB_MV
                {c0[4:0], ldb, mv_bits, c1[4:0]} = pkt_i[47:0];
            pkt_i ==? {80'b?, 5'b00001, LDB, ST, 3'b000, 3'b101}:   // I48_LDB_ST
                {c0[4:0], ldb, st, c1[5:0]} = pkt_i[47:0];
            pkt_i ==? {80'b?, 5'b00010, LDB, ALU, 4'b0000, 3'b101}: // I48_LDB_ALU
                {c0[4:0], ldb, alu_bits, c1[6:0]} = pkt_i[47:0];

            // 64 bits (3.3.2)
            // I64_ALU_MV, I64_NOP_LNG. The bit of the nop slot is the highest one.
            pkt_i ==? {64'b?, 10'b0, ALU_MV, 7'b0000100, 4'b0011}:
                {c0[9:0], alu_bits, mv_bits, is_pair, c1[10:0]} = pkt_i[63:0];
            // I64_ALU_VEC
            pkt_i ==? {64'b?, 10'b0, ALU, 2'b01, VEC, 2'b10, 4'b0011}:
                {c0[9:0], alu_bits, c2[1:0], vec, c1[5:0]} = pkt_i[63:0];
            // I64_MV_VEC
            pkt_i ==? {64'b?, 5'b0, MV, 5'b00110, VEC, 2'b10, 4'b0011}:
                {c0[4:0], mv_bits, c2[4:0], vec, c1[5:0]} = pkt_i[63:0];
            // I64_LDB_VEC
            pkt_i ==? {64'b?, 5'b0, LDB, 11'b00000000000, VEC, 2'b10, 4'b0011}:
                {c0[4:0], ldb, c2[10:0], vec, c1[5:0]} = pkt_i[63:0];
            // I64_LDA_VEC
            pkt_i ==? {64'b?, LDA, 11'b00000000100, VEC, 2'b10, 4'b0011}:
                {lda, c2[10:0], vec, c1[5:0]} = pkt_i[63:0];
            // I64_ST_VEC
            pkt_i ==? {64'b?, ST, 11'b00000000010, VEC, 2'b10, 4'b0011}:
                {st, c2[10:0], vec, c1[5:0]} = pkt_i[63:0];
            pkt_i ==? {64'b?, ST, 9'b0, MV, 8'b00000000, 4'b0011}:  // I64_ST_MV
                {st, c0[8:0], mv_bits, c1[11:0]} = pkt_i[63:0];
            pkt_i ==? {64'b?, LDA, LDB, ALU, 3'b001, 4'b0011}:      // I64_LDA_LDB_ALU
                {lda, ldb, alu_bits, c1[6:0]} = pkt_i[63:0];
            pkt_i ==? {64'b?, LDA, LDB, ST, 2'b11, 4'b0011}:        // I64_LDA_LDB_ST
                {lda, ldb, st, c1[5:0]} = pkt_i[63:0];
            pkt_i ==? {64'b?, ST, LDB, ALU, 3'b101, 4'b0011}:       // I64_ST_LDB_ALU
                {st, ldb, alu_bits, c1[6:0]} = pkt_i[63:0];

            // 80 bits (3.3.3)
            // I80_ALU_MV_VEC, I80_LNG_VEC
            pkt_i ==? {48'b?, 5'b0, ALU_MV, VEC, 2'b01, 4'b1011}:
                {c0[4:0], alu_bits, mv_bits, is_pair, vec, c1[5:0]} = pkt_i[79:0];
            // I80_LDA_ALU_MV, I80_LDA_LNG
            pkt_i ==? {48'b?, LDA, 5'b0, ALU_MV, 7'b0001011, 4'b1011}:
                {lda, c0[4:0], alu_bits, mv_bits, is_pair, c1[10:0]} = pkt_i[79:0];
            // I80_LDA_ALU_VEC
            pkt_i ==? {48'b?, LDA, 5'b0, ALU, 2'b00, VEC, 2'b10, 4'b1011}:
                {lda, c0[4:0], alu_bits, c2[1:0], vec, c1[5:0]} = pkt_i[79:0];
            // I80_LDA_LDB_MV
            pkt_i ==? {48'b?, LDA, LDB, 9'b0, MV, 8'b11101011, 4'b1011}:
                {lda, ldb, c0[8:0], mv_bits, c1[11:0]} = pkt_i[79:0];
            // I80_LDA_LDB_VEC
            pkt_i ==? {48'b?, LDA, LDB, 11'b00000011101, VEC, 2'b00, 4'b1011}:
                {lda, ldb, c2[10:0], vec, c1[5:0]} = pkt_i[79:0];
            // I80_LDA_MV_VEC
            pkt_i ==? {48'b?, LDA, MV, 5'b00010, VEC, 2'b00, 4'b1011}:
                {lda, mv_bits, c2[4:0], vec, c1[5:0]} = pkt_i[79:0];
            // I80_LDA_ST_ALU
            pkt_i ==? {48'b?, LDA, ST, 11'b0, ALU, 3'b111, 4'b1011}:
                {lda, st, c0[10:0], alu_bits, c1[6:0]} = pkt_i[79:0];
            // I80_LDA_ST_MV
            pkt_i ==? {48'b?, LDA, ST, 4'b0, MV, 8'b00101011, 4'b1011}:
                {lda, st, c0[3:0], mv_bits, c1[11:0]} = pkt_i[79:0];
            // I80_LDA_ST_VEC
            pkt_i ==? {48'b?, LDA, ST, 6'b001001, VEC, 2'b00, 4'b1011}:
                {lda, st, c2[5:0], vec, c1[5:0]} = pkt_i[79:0];
            // I80_LDB_ALU_MV, I80_LDB_LNG
            pkt_i ==? {48'b?, 5'b0, LDB, 5'b0, ALU_MV, 7'b0000011, 4'b1011}:
                {c0[4:0], ldb, c2[4:0], alu_bits, mv_bits, is_pair, c1[10:0]} = pkt_i[79:0];
            // I80_LDB_ALU_VEC
            pkt_i ==? {48'b?, 5'b0, LDB, 5'b0, ALU, 2'b10, VEC, 2'b10, 4'b1011}:
                {c0[9:5], ldb, c0[4:0], alu_bits, c2[1:0], vec, c1[5:0]} = pkt_i[79:0];
            // I80_LDB_MV_VEC
            pkt_i ==? {48'b?, 5'b0, LDB, MV, 5'b00110, VEC, 2'b00, 4'b1011}:
                {c0[4:0], ldb, mv_bits, c2[4:0], vec, c1[5:0]} = pkt_i[79:0];
            // I80_ST_LDB_MV
            pkt_i ==? {48'b?, ST, LDB, 9'b0, MV, 8'b01101011, 4'b1011}:
                {st, ldb, c0[8:0], mv_bits, c1[11:0]} = pkt_i[79:0];
            // I80_ST_LDB_VEC
            pkt_i ==? {48'b?, ST, LDB, 11'b00000000001, VEC, 2'b00, 4'b1011}:
                {st, ldb, c2[10:0], vec, c1[5:0]} = pkt_i[79:0];
            // I80_ST_ALU_MV, I80_ST_LNG
            pkt_i ==? {48'b?, ST, 5'b0, ALU_MV, 7'b0010011, 4'b1011}:
                {st, c0[4:0], alu_bits, mv_bits, is_pair, c1[10:0]} = pkt_i[79:0];
            // I80_ST_ALU_VEC
            pkt_i ==? {48'b?, ST, 5'b0, ALU, 2'b01, VEC, 2'b10, 4'b1011}:
                {st, c0[4:0], alu_bits, c2[1:0], vec, c1[5:0]} = pkt_i[79:0];
            // I80_ST_MV_VEC
            pkt_i ==? {48'b?, ST, MV, 5'b00100, VEC, 2'b00, 4'b1011}:
                {st, mv_bits, c2[4:0], vec, c1[5:0]} = pkt_i[79:0];

            // 96 bits (3.3.4)
            // I96_LDA_ALU_MV_VEC, I96_LDA_LNG_VEC
            pkt_i ==? {32'b?, LDA, ALU_MV, VEC, 2'b00, 4'b0111}:
                {lda, alu_bits, mv_bits, is_pair, vec, c1[5:0]} = pkt_i[95:0];
            // I96_ST_ALU_MV_VEC, I96_ST_LNG_VEC
            pkt_i ==? {32'b?, ST, ALU_MV, VEC, 2'b01, 4'b0111}:
                {st, alu_bits, mv_bits, is_pair, vec, c1[5:0]} = pkt_i[95:0];
            // I96_LDB_ALU_MV_VEC, I96_LDB_LNG_VEC
            pkt_i ==? {32'b?, LDB, 1'b0, ALU_MV, 4'b1010, VEC, 2'b10, 4'b0111}:
                {ldb, c0[0], alu_bits, mv_bits, is_pair, c2[3:0], vec, c1[5:0]} = pkt_i[95:0];
            // I96_LDA_LDB_ALU_MV, I96_LDA_LDB_LNG
            pkt_i ==? {32'b?, LDA, LDB, 5'b0, ALU_MV, 7'b0001011, 4'b0111}:
                {lda, ldb, c0[4:0], alu_bits, mv_bits, is_pair, c1[10:0]} = pkt_i[95:0];
            // I96_LDA_LDB_ALU_VEC
            pkt_i ==? {32'b?, LDA, LDB, 5'b0, ALU, 2'b11, VEC, 2'b10, 4'b0111}:
                {lda, ldb, c0[4:0], alu_bits, c2[1:0], vec, c1[5:0]} = pkt_i[95:0];
            // I96_LDA_LDB_MV_VEC
            pkt_i ==? {32'b?, LDA, LDB, MV, 5'b00010, VEC, 2'b10, 4'b0111}:
                {lda, ldb, mv_bits, c2[4:0], vec, c1[5:0]} = pkt_i[95:0];
            // I96_LDA_LDB_ALU_ST
            pkt_i ==? {32'b?, LDA, LDB, 5'b0, ALU, ST, 9'b000010011, 4'b0111}:
                {lda, ldb, c0[4:0], alu_bits, st, c1} = pkt_i[95:0];
            // I96_LDA_LDB_ST_MV
            pkt_i ==? {32'b?, LDA, LDB, ST, 4'b0, MV, 8'b00001111, 4'b0111}:
                {lda, ldb, st, c0[3:0], mv_bits, c1[11:0]} = pkt_i[95:0];
            // I96_LDA_LDB_ST_VEC
            pkt_i ==? {32'b?, LDA, LDB, ST, 6'b001110, VEC, 2'b10, 4'b0111}:
                {lda, ldb, st, c2[5:0], vec, c1[5:0]} = pkt_i[95:0];
            // I96_LDA_ST_ALU_MV, I96_LDA_ST_LNG
            pkt_i ==? {32'b?, LDA, ST, ALU_MV, 7'b0000111, 4'b0111}:
                {lda, st, alu_bits, mv_bits, is_pair, c1[10:0]} = pkt_i[95:0];
            // I96_LDA_ST_ALU_VEC
            pkt_i ==? {32'b?, LDA, ST, ALU, 2'b00, VEC, 2'b10, 4'b0111}:
                {lda, st, alu_bits, c2[1:0], vec, c1[5:0]} = pkt_i[95:0];
            // I96_ST_LDB_ALU_MV, I96_ST_LDB_LNG
            pkt_i ==? {32'b?, ST, LDB, 5'b0, ALU_MV, 7'b0000011, 4'b0111}:
                {st, ldb, c0[4:0], alu_bits, mv_bits, is_pair, c1[10:0]} = pkt_i[95:0];
            // I96_ST_LDB_ALU_VEC
            pkt_i ==? {32'b?, ST, LDB, 5'b0, ALU, 2'b01, VEC, 2'b10, 4'b0111}:
                {st, ldb, c0[4:0], alu_bits, c2[1:0], vec, c1[5:0]} = pkt_i[95:0];
            // I96_ST_LDB_MV_VEC
            pkt_i ==? {32'b?, ST, LDB, MV, 5'b00110, VEC, 2'b10, 4'b0111}:
                {st, ldb, mv_bits, c2[4:0], vec, c1[5:0]} = pkt_i[95:0];

            // 112 bits (3.3.4)
            // I112_LDA_LDB_ALU_MV_VEC, I112_LDA_LDB_LNG_VEC
            pkt_i ==? {16'b?, LDA, LDB, ALU_MV, VEC, 2'b00, 4'b1111}:
                {lda, ldb, alu_bits, mv_bits, is_pair, vec, c1[5:0]} = pkt_i[111:0];
            // I112_ST_LDB_ALU_MV_VEC, I112_ST_LDB_LNG_VEC
            pkt_i ==? {16'b?, ST, LDB, ALU_MV, VEC, 2'b01, 4'b1111}:
                {st, ldb, alu_bits, mv_bits, is_pair, vec, c1[5:0]} = pkt_i[111:0];
            // I112_LDA_LDB_ALU_MV_ST, I112_LDA_LDB_LNG_ST
            pkt_i ==? {16'b?, LDA, LDB, ALU_MV, ST, 7'b0000111, 4'b1111}:
                {lda, ldb, alu_bits, mv_bits, is_pair, st, c1[10:0]} = pkt_i[111:0];
            // I112_LDA_LDB_ALU_ST_VEC
            pkt_i ==? {16'b?, LDA, LDB, ALU, 2'b00, ST, VEC, 2'b10, 4'b1111}:
                {lda, ldb, alu_bits, c2[1:0], st, vec, c1[5:0]} = pkt_i[111:0];
            // I112_LDA_ST_MV_VEC
            pkt_i ==? {16'b?, LDA, ST, 16'b0000000000000001, MV, VEC, 2'b10, 4'b1111}:
                {lda, st, c0[15:0], mv_bits, vec, c1[5:0]} = pkt_i[111:0];

            default: no_template = 1'b1;                            // DEC_NO_TEMPLATE
        endcase
    end

    assign alu = is_pair ? alu_bits : NOPX;
    assign mv  = is_pair ? mv_bits : NOPM;
    assign lng = is_pair ? NOPXM : {alu_bits, mv_bits};

    // ===========================================================================
    // Register fields (DEC_SREG, DEC_VSEL)
    // ===========================================================================
    typedef struct packed {
        logic     ok;             // the register exists
        ct_sreg_t name;
    } sreg_field_t;

    typedef struct packed {
        logic     ok;
        ct_vsel_t sel;
    } vreg_field_t;

    // Numbers of the registers of class CT_RC_SPC that are named here
    localparam logic [4:0] SPC_LR = 5'd4;
    localparam logic [4:0] SPC_LC = 5'd10;

    // mMvSclSrc and mMvSclDst, 7 bits (2.2.1)
    localparam logic [6:0] MV_CORE_ID = 7'b0110_111;   // only a source

    function automatic sreg_field_t mv_scl(input logic [6:0] code);
        logic [3:0] enc;
        enc = code[6:3];
        casez (code)
            7'b?????_00:   return '{ok: 1'b1, name: '{CT_RC_R,  code[6:2]}};
            7'b00_???_10:  return '{ok: 1'b1, name: '{CT_RC_M,  5'(code[4:2])}};
            7'b01_???_10:  return '{ok: 1'b1, name: '{CT_RC_DN, 5'(code[4:2])}};
            7'b10_???_10:  return '{ok: 1'b1, name: '{CT_RC_DJ, 5'(code[4:2])}};
            7'b11_???_10:  return '{ok: 1'b1, name: '{CT_RC_DC, 5'(code[4:2])}};
            7'b???_0011:   return '{ok: 1'b1, name: '{CT_RC_P,  5'(code[6:4])}};
            7'b??_01011:   return '{ok: 1'b1, name: '{CT_RC_S,  5'(code[6:5])}};
            7'b????_001:   return '{ok: enc <= 4'd11, name: '{CT_RC_CR, 5'(enc)}};
            7'b????_101:   return '{ok: enc <= 4'd9,  name: '{CT_RC_SR, 5'(enc)}};
            // ls, dp, lr, CORE_ID, le, lc, sp
            7'b????_111:   return '{ok: !enc[0] && enc <= 4'd12, name: '{CT_RC_SPC, 5'(enc)}};
            default:       return '{ok: 1'b0, name: '{CT_RC_R, 5'd0}};
        endcase
    endfunction

    // mLdaScl, mSclSt, mLdaCg and mSclMS, 7 bits (2.2.1). They agree on the registers for
    // which ok is 1. Each instruction decides on lr and lc itself.
    localparam logic [6:0] LS_LR = 7'b0000101;
    localparam logic [6:0] LS_LC = 7'b0010101;

    function automatic sreg_field_t ls_scl(input logic [6:0] code);
        casez (code)
            7'b?????_00:   return '{ok: 1'b1, name: '{CT_RC_R,  code[6:2]}};
            7'b00_???_10:  return '{ok: 1'b1, name: '{CT_RC_M,  5'(code[4:2])}};
            7'b01_???_10:  return '{ok: 1'b1, name: '{CT_RC_DN, 5'(code[4:2])}};
            7'b10_???_10:  return '{ok: 1'b1, name: '{CT_RC_DJ, 5'(code[4:2])}};
            7'b11_???_10:  return '{ok: 1'b1, name: '{CT_RC_DC, 5'(code[4:2])}};
            7'b???_1101:   return '{ok: 1'b1, name: '{CT_RC_P,  5'(code[6:4])}};
            LS_LR:         return '{ok: 1'b0, name: '{CT_RC_SPC, SPC_LR}};
            LS_LC:         return '{ok: 1'b0, name: '{CT_RC_SPC, SPC_LC}};
            default:       return '{ok: 1'b0, name: '{CT_RC_R, 5'd0}};
        endcase
    endfunction

    // mAluCg, 6 bits (2.2.1)
    function automatic sreg_field_t alu_cg(input logic [5:0] code);
        casez (code)
            6'b?????_0:  return '{ok: 1'b1, name: '{CT_RC_R, code[5:1]}};
            6'b000001:   return '{ok: 1'b1, name: '{CT_RC_SPC, SPC_LC}};
            default:     return '{ok: 1'b0, name: '{CT_RC_R, 5'd0}};
        endcase
    endfunction

    // wl0 to wl11 and wh0 to wh11: {k, high half} (2.3)
    function automatic vreg_field_t w_reg(input logic [3:0] k, input logic high);
        return '{ok: k <= 4'd11, sel: '{CT_VF_X, k, high ? 4'b0010 : 4'b0001}};
    endfunction

    function automatic vreg_field_t x_reg(input logic [3:0] k);
        return '{ok: k <= 4'd11, sel: '{CT_VF_X, k, 4'b0011}};
    endfunction

    // OP_mWm_1, the w source of vups and vconv.fp32.bf16 (2.3)
    function automatic vreg_field_t wm1_reg(input logic [4:0] code);
        return w_reg({code[2:0], code[3]}, code[4]);
    endfunction

    // y2 to y5 (2.3), named by the lower one of the two x
    function automatic ct_vsel_t y_sel(input logic [1:0] code);
        return '{CT_VF_X, 4'd4 + {1'b0, code, 1'b0}, 4'b1111};
    endfunction

    function automatic vreg_field_t q_reg(input logic [1:0] k);
        return '{ok: 1'b1, sel: '{CT_VF_Q, 4'(k), 4'b0001}};
    endfunction

    // cm0 to cm8 and their parts: {k, H, Q} (2.4)
    function automatic vreg_field_t am_reg(input logic [5:0] code);
        return '{ok: code[5:2] <= 4'd8, sel: '{CT_VF_CM, code[5:2], 4'b0001 << code[1:0]}};
    endfunction

    function automatic vreg_field_t bm_reg(input logic [4:0] code);
        return '{ok: code[4:1] <= 4'd8,
                 sel: '{CT_VF_CM, code[4:1], code[0] ? 4'b1100 : 4'b0011}};
    endfunction

    function automatic vreg_field_t cm_reg(input logic [3:0] k);
        return '{ok: k <= 4'd8, sel: '{CT_VF_CM, k, 4'b1111}};
    endfunction

    localparam vreg_field_t NO_VREG = '{ok: 1'b0, sel: '{CT_VF_X, 4'd0, 4'b0000}};

    // mMvAMWQ, 256 bits (6.1.2)
    function automatic vreg_field_t amwq_dst(input logic [6:0] code);
        casez (code)
            7'b??????_1:   return am_reg(code[6:1]);
            7'b?_?_???_00: return w_reg({code[4:2], code[5]}, code[6]);
            7'b??_00010:   return q_reg(code[6:5]);
            default:       return NO_VREG;
        endcase
    endfunction

    // The codes of w and q start like am12 to am15, which do not exist.
    function automatic vreg_field_t amwq_src(input logic [8:0] code);
        if (code ==? 9'b1100_?_?_???)
            return w_reg({code[2:0], code[3]}, code[4]);
        if (code ==? 9'b111_??_0000)
            return q_reg(code[5:4]);
        if (code ==? 9'b??????_001)
            return am_reg(code[8:3]);
        return NO_VREG;
    endfunction

    // mMvBMX, 512 bits (6.1.2). SCD and MCD use the code of the destination as well.
    function automatic vreg_field_t bmx_dst(input logic [5:0] code);
        casez (code)
            6'b?????_1:  return bm_reg(code[5:1]);
            6'b????_00:  return x_reg(code[5:2]);
            default:     return NO_VREG;
        endcase
    endfunction

    // The code of x starts like bml12, which does not exist.
    function automatic vreg_field_t bmx_src(input logic [8:0] code);
        if (code ==? 9'b11000_????)
            return x_reg(code[3:0]);
        if (code ==? 9'b?????_0000)
            return bm_reg(code[8:4]);
        return NO_VREG;
    endfunction

    // Source of vsrs and vst.srs, cm or bm (5.6.1, 6.4.1)
    function automatic vreg_field_t srs_src(input logic [5:0] code);
        casez (code)
            6'b?????_1:  return bm_reg(code[5:1]);
            6'b????_00:  return cm_reg(code[5:2]);
            default:     return NO_VREG;
        endcase
    endfunction

    // ===========================================================================
    // Addressing fields (DEC_AGU)
    // ===========================================================================
    // Step from an encoded immediate to bytes
    typedef enum logic [1:0] {BY_1, BY_4, BY_16, BY_32} scale_e;

    typedef struct packed {
        ct_agm_e            mode;   // CT_AG_NONE: the encoding is not an addressing mode
        logic signed [12:0] field;  // immediate before scaling
    } ag_t;

    // The address is the pointer (lda.tm, st.tm, vlda.128).
    localparam ag_t AG_POINTER = '{mode: CT_AG_IDX_IMM, field: '0};
    localparam ag_t AG_UNUSED  = '{mode: CT_AG_NONE, field: '0};
    // vldb.compr and vldb.sparse step to the next 32 bytes. ct_dcmp cancels a step that is
    // not due.
    localparam ag_t AG_REFILL  = '{mode: CT_AG_POST_IMM, field: 13'd1};

    // ag_all, 13 bits (5.1.1)
    function automatic ag_t ag_all(input logic [12:0] f);
        casez (f)
            13'b???_???_100_0010: return '{CT_AG_IDX_DJ, '0};
            13'b???_??????_1010:  return '{CT_AG_IDX_IMM, 13'(signed'(f[9:4]))};
            13'b???_???_010_0010: return '{CT_AG_POST_M, '0};
            13'b???_???????_110:  return '{CT_AG_POST_IMM, 13'(signed'(f[9:3]))};
            13'b???_???_110_0010: return '{CT_AG_2D, '0};
            13'b???_0??_000_0010: return '{CT_AG_3D, '0};
            // The offsets from sp are the 4096 negative values next to 0.
            13'b????????????_1:   return '{CT_AG_SP_OFF, {1'b1, f[12:1]}};
            default:              return AG_UNUSED;
        endcase
    endfunction

    // ag_nospill, 9 bits (5.1.1)
    function automatic ag_t ag_nospill(input logic [8:0] f);
        casez (f)
            9'b???_???_100: return '{CT_AG_IDX_DJ, '0};
            9'b???_???_011: return '{CT_AG_IDX_IMM, 13'(signed'(f[5:3]))};
            9'b???_???_010: return '{CT_AG_POST_M, '0};
            9'b???_????_01: return '{CT_AG_POST_IMM, 13'(signed'(f[5:2]))};
            9'b???_???_110: return '{CT_AG_2D, '0};
            9'b???_0??_000: return '{CT_AG_3D, '0};
            default:        return AG_UNUSED;
        endcase
    endfunction

    // ag_no_imm, 8 bits (5.1.1)
    function automatic ag_t ag_no_imm(input logic [7:0] f);
        casez (f)
            8'b???_???_00: return '{CT_AG_IDX_DJ, '0};
            8'b???_???_01: return '{CT_AG_POST_M, '0};
            8'b???_???_10: return '{CT_AG_2D, '0};
            8'b???_0??_11: return '{CT_AG_3D, '0};
            default:       return AG_UNUSED;
        endcase
    endfunction

    // ag_standalone of padda and padds, 19 bits (5.2)
    function automatic ag_t ag_standalone(input logic [18:0] f);
        casez (f)
            19'b???_???_010_????_11_??_01: return '{CT_AG_POST_M, '0};
            19'b???_??????????_11_??_11:   return '{CT_AG_POST_IMM, 13'(signed'(f[15:6]))};
            19'b?????????????_11_??_10:    return '{CT_AG_SP_INC, f[18:6]};
            19'b???_???_110_????_11_??_01: return '{CT_AG_2D, '0};
            19'b???_0??_000_????_11_??_01: return '{CT_AG_3D, '0};
            default:                       return AG_UNUSED;
        endcase
    endfunction

    // agb_standalone of paddb, 16 bits (5.2). The codes of 2D and 3D differ from those of
    // ag_standalone.
    function automatic ag_t agb_standalone(input logic [15:0] f);
        casez (f)
            16'b???_???_010_11_???_01: return '{CT_AG_POST_M, '0};
            16'b???_??????_11_???_10:
                return '{CT_AG_POST_IMM, 13'(signed'({f[12:7], f[4:2]}))};
            16'b?????????_11_???_00:   return '{CT_AG_SP_INC, 13'(signed'({f[15:7], f[4:2]}))};
            16'b???_???_10011_???_01:  return '{CT_AG_2D, '0};
            16'b???_0??_11011_???_01:  return '{CT_AG_3D, '0};
            default:                   return AG_UNUSED;
        endcase
    endfunction

    // padd steps a pointer by 4 bytes per unit and sp by 32 (5.2).
    function automatic scale_e padd_scale(input ct_agm_e mode);
        return mode == CT_AG_SP_INC ? BY_32 : BY_4;
    endfunction

    function automatic logic signed [19:0] in_bytes(
        input logic signed [12:0] field, input scale_e scale
    );
        unique case (scale)
            BY_1:  return 20'(field);
            BY_4:  return 20'(field) <<< 2;
            BY_16: return 20'(field) <<< 4;
            BY_32: return 20'(field) <<< 5;
        endcase
    endfunction

    // ===========================================================================
    // lda slot
    // ===========================================================================
    ag_t         a_all, a_nospill, a_alone;
    logic        a_all_ok, a_nospill_ok;
    sreg_field_t a_scl;
    vreg_field_t a_w, a_am, a_bmx, a_cm;

    assign a_all        = ag_all(lda[20:8]);
    assign a_nospill    = ag_nospill(lda[20:12]);
    assign a_alone      = ag_standalone(lda[20:2]);
    assign a_all_ok     = a_all.mode != CT_AG_NONE;
    assign a_nospill_ok = a_nospill.mode != CT_AG_NONE;
    assign a_scl        = ls_scl(lda[7:1]);
    assign a_w          = w_reg(lda[7:4], lda[3]);
    assign a_am         = am_reg(lda[7:2]);
    assign a_bmx        = bmx_dst(lda[7:2]);
    assign a_cm         = cm_reg(lda[7:4]);

    logic a_mova, a_padda, a_lda, a_lda_sub, a_st_sub, a_lda_q, a_lda_tm;
    logic a_vlda_w, a_vlda_am, a_vlda_128, a_ss, a_scd, a_scd_half, a_err;
    logic a_ups_bm, a_ups_cm, a_conv, a_t2;

    // mova $mLdaCg, $c11s                              4.3.1
    assign a_mova = lda ==? {11'b?, 2'b00, 7'b?, 1'b1} && (a_scl.ok || lda[7:1] == LS_LC);
    // padda[.2d/.3d]                                   5.2
    assign a_padda = lda ==? {19'b?, 2'b10} && a_alone.mode != CT_AG_NONE;
    // lda[.2d/.3d] $mLdaScl, ag_all                    5.3.1
    assign a_lda = lda ==? {13'b?, 7'b?, 1'b1} && a_all_ok && (a_scl.ok || lda[7:1] == LS_LR);
    // lda[.2d/.3d].{s8,u8,s16,u16} $mRa, ag_nospill    5.3.1
    assign a_lda_sub = lda ==? {9'b?, 2'b?, 2'b00, 5'b?, 3'b111} && a_nospill_ok;
    // st[.2d/.3d].{s8,s16} $mRv, ag_nospill            5.3.1
    assign a_st_sub = lda ==? {9'b?, 1'b?, 3'b100, 5'b?, 3'b000} && a_nospill_ok;
    // lda[.2d/.3d] $q, ag_all                          5.3.1
    assign a_lda_q = lda ==? {13'b?, 2'b?, 5'b00001, 1'b1} && a_all_ok;
    // lda.tm $dst, [$ptr]                              5.3.1
    assign a_lda_tm = lda ==? {3'b?, 6'b000000, 4'b1110, 5'b?, 3'b000};
    // vlda[.2d/.3d] $w, ag_all                         5.4.1
    assign a_vlda_w = lda ==? {13'b?, 5'b?, 3'b111} && a_all_ok && a_w.ok;
    // vlda[.2d/.3d] $am, ag_all                        5.4.1
    assign a_vlda_am = lda ==? {13'b?, 6'b?, 2'b10} && a_all_ok && a_am.ok;
    // vlda.128 $w, [$ptr]                              5.4.1
    assign a_vlda_128 = lda ==? {3'b?, 10'b1000000000, 5'b?, 3'b111} && a_w.ok;
    // mov[.nb] $mRa, SS                                8.3.1
    assign a_ss = lda ==? {1'b?, 12'b000000000110, 5'b?, 3'b000};
    // vmov $dst, SCD                                   8.2.1
    assign a_scd = lda ==? {11'b00000000000, 2'b00, 6'b?, 2'b10} && a_bmx.ok;
    // vmov.lo, vmov.hi $cm, SCD                        8.2.1
    assign a_scd_half = lda ==? {6'b000000, 3'b111, 4'b0000, 4'b?, 1'b?, 3'b100} && a_cm.ok;

    // vlda[.2d/.3d].ups $bm, $shft, ag_nospill         5.6.1
    assign a_ups_bm = T2 && lda ==? {9'b?, 2'b?, 1'b?, 1'b?, 5'b?, 3'b100} && a_nospill_ok &&
                      bm_reg(lda[7:3]).ok;
    // vlda[.2d/.3d].ups $cm, $shft, ag_nospill         5.6.1
    assign a_ups_cm = T2 && lda ==? {9'b?, 2'b?, 1'b?, 1'b1, 4'b?, 1'b?, 3'b000} && a_nospill_ok &&
                      a_cm.ok;
    // vlda[.2d/.3d].conv.fp32.bf16 $bm, ag_nospill     5.6.1
    assign a_conv = T2 && lda ==? {9'b?, 1'b0, 3'b010, 5'b?, 3'b000} && a_nospill_ok &&
                    bm_reg(lda[7:3]).ok;
    assign a_t2   = a_ups_bm || a_ups_cm || a_conv;

    assign a_err = lda != NOPA &&
                   !(a_mova || a_padda || a_lda || a_lda_sub || a_st_sub || a_lda_q || a_lda_tm ||
                     a_vlda_w || a_vlda_am || a_vlda_128 || a_ss || a_scd || a_scd_half || a_t2);

    ag_t      a_ag;
    scale_e   a_scale;
    ct_lsop_e a_op;
    ct_vsel_t a_vdst;

    // DEC_LS and DEC_AGU
    always_comb begin
        a_ag    = AG_UNUSED;
        a_scale = BY_1;
        a_op    = CT_LS_NONE;
        a_vdst  = a_w.sel;
        unique case (1'b1)
            a_padda: begin
                a_ag    = a_alone;
                a_scale = padd_scale(a_alone.mode);
            end
            a_lda: begin
                a_ag    = a_all;
                a_scale = BY_4;
                a_op    = CT_LS_W;
            end
            a_lda_sub: begin
                a_ag = a_nospill;
                unique case (lda[11:10])
                    2'b00: a_op = CT_LS_S8;
                    2'b01: a_op = CT_LS_U8;
                    2'b10: a_op = CT_LS_S16;
                    2'b11: a_op = CT_LS_U16;
                endcase
            end
            a_st_sub: begin
                a_ag = a_nospill;
                a_op = lda[11] ? CT_LS_S16 : CT_LS_S8;
            end
            a_lda_q: begin
                a_ag    = a_all;
                a_scale = BY_16;
                a_op    = CT_LS_Q;
                a_vdst  = q_reg(lda[7:6]).sel;
            end
            a_vlda_w: begin
                a_ag    = a_all;
                a_scale = BY_32;
                a_op    = CT_LS_V256;
            end
            a_vlda_am: begin
                a_ag    = a_all;
                a_scale = BY_32;
                a_op    = CT_LS_V256;
                a_vdst  = a_am.sel;
            end
            a_vlda_128: begin
                a_ag = AG_POINTER;
                a_op = CT_LS_V128;
            end
            a_lda_tm: a_ag = AG_POINTER;
            a_t2: begin
                a_ag    = a_nospill;
                a_scale = BY_32;
                a_op    = CT_LS_RAW;
            end
            default: ;
        endcase
    end

    assign agu_o[0] = '{mode: a_ag.mode, p: lda[20:18], m: lda[17:15],
                        imm: in_bytes(a_ag.field, a_scale)};
    assign ls_o[0]  = '{op: a_op, st: a_st_sub, vdst: a_vdst,
                        sdst: a_lda_sub ? '{CT_RC_R, lda[7:3]} : a_scl.name, g4: '0};

    // DEC_MOVA
    assign mova_o = '{valid: a_mova, dst: a_scl.name, imm: lda[20:10]};
    // DEC_STREAM
    assign ss_o = '{valid: a_ss, nb: lda[20], dst: lda[7:3]};
    // DEC_SCD: vmov.lo (lda[3] = 0) clears the high half, vmov.hi the low half.
    assign scd_o = '{valid: a_scd || a_scd_half,
                     zlo:   a_scd_half && lda[3],
                     zhi:   a_scd_half && !lda[3],
                     dst:   a_scd_half ? a_cm.sel : a_bmx.sel};

    // ===========================================================================
    // ldb slot
    // ===========================================================================
    ag_t         b_nospill, b_no_imm, b_alone;
    vreg_field_t b_w, b_src;

    assign b_nospill = ag_nospill(ldb[15:7]);
    assign b_no_imm  = ag_no_imm(ldb[15:8]);
    assign b_alone   = agb_standalone(ldb);
    assign b_w       = w_reg(ldb[6:3], ldb[2]);
    assign b_src     = w_reg(ldb[15:12], ldb[11]);

    logic b_paddb, b_vldb, b_vldb_128, b_err;
    logic b_unpack, b_4x, b_compr, b_sparse, b_vunpack, b_t2;
    logic b_has_dst;

    // vldb.compr and vldb.sparse: peek and pop write a register, reset and fill do not.
    assign b_has_dst = ldb[11];

    // paddb[.2d/.3d]                                   5.2
    assign b_paddb = b_alone.mode != CT_AG_NONE;
    // vldb[.2d/.3d] $w, ag_nospill                     5.4.1
    assign b_vldb = ldb ==? {9'b?, 5'b?, 2'b01} && b_nospill.mode != CT_AG_NONE && b_w.ok;
    // vldb[.2d/.3d].128 $w, ag_no_imm                  5.4.1
    assign b_vldb_128 = ldb ==? {8'b?, 1'b0, 5'b?, 2'b11} && b_no_imm.mode != CT_AG_NONE && b_w.ok;

    // vldb[.2d/.3d].unpack $x, ag_no_imm               5.5.1
    assign b_unpack = T2 && ldb ==? {8'b?, 1'b1, 4'b?, 1'b?, 1'b?, 1'b0} &&
                      b_no_imm.mode != CT_AG_NONE && x_reg(ldb[6:3]).ok;
    // vldb.4x{16,32,64}.{lo,hi} $w, $src               5.5.1
    assign b_4x = T2 && ldb ==? {5'b?, 1'b?, 2'b?, 1'b1, 5'b?, 2'b11} && ldb[9:8] != 2'b11 &&
                  b_w.ok && b_src.ok;
    // vldb.compr.{reset,fill,peek,pop} $w, [$ptr]      5.5.1
    assign b_compr = T2 && ldb ==? {3'b?, 2'b?, 2'b00, 2'b10, 5'b?, 2'b00} &&
                     (b_has_dst ? b_w.ok : ldb[6:2] == '0);
    // vldb.sparse.{reset,fill,peek,pop} $qw, [$ptr]    5.5.1
    assign b_sparse = T2 && ldb ==? {3'b?, 2'b?, 2'b?, 4'b1000, 3'b?, 2'b00} &&
                      ldb[10:9] != 2'b00 && (b_has_dst || ldb[4:2] == '0);
    // vunpack $x, $w                                   6.4.1
    assign b_vunpack = T2 && ldb ==? {5'b?, 1'b0, 3'b100, 4'b?, 1'b?, 1'b?, 1'b0} &&
                       b_src.ok && x_reg(ldb[6:3]).ok;
    assign b_t2 = b_unpack || b_4x || b_compr || b_sparse || b_vunpack;

    assign b_err = ldb != NOPB && !(b_paddb || b_vldb || b_vldb_128 || b_t2);

    ag_t      b_ag;
    scale_e   b_scale;
    ct_lsop_e b_op;

    always_comb begin
        b_ag    = AG_UNUSED;
        b_scale = BY_32;
        b_op    = CT_LS_NONE;
        unique case (1'b1)
            b_paddb: begin
                b_ag    = b_alone;
                b_scale = padd_scale(b_alone.mode);
            end
            b_vldb: begin
                b_ag = b_nospill;
                b_op = CT_LS_V256;
            end
            b_vldb_128: begin
                b_ag = b_no_imm;
                b_op = CT_LS_V128;
            end
            b_unpack: begin
                b_ag = b_no_imm;
                b_op = CT_LS_RAW;
            end
            b_compr, b_sparse: begin
                b_ag = AG_REFILL;
                b_op = CT_LS_RAW;
            end
            b_4x: b_op = CT_LS_4X;
            default: ;
        endcase
    end

    assign agu_o[1] = '{mode: b_ag.mode, p: ldb[15:13], m: ldb[12:10],
                        imm: in_bytes(b_ag.field, b_scale)};
    assign ls_o[1]  = '{op: b_op, st: 1'b0, sdst: '{CT_RC_R, 5'd0}, vdst: b_w.sel,
                        g4: '{hi: ldb[10], sz: ldb[9:8]}};

    // ===========================================================================
    // st slot
    // ===========================================================================
    ag_t         s_all, s_nospill, s_alone;
    logic        s_all_ok, s_nospill_ok;
    sreg_field_t s_scl;
    logic        s_scl_ok;
    vreg_field_t s_w, s_am, s_bmx, s_x, s_bm, s_cm, s_srs;
    logic        s_dst_ok;

    assign s_all        = ag_all(st[20:8]);
    assign s_nospill    = ag_nospill(st[20:12]);
    assign s_alone      = ag_standalone(st[20:2]);
    assign s_all_ok     = s_all.mode != CT_AG_NONE;
    assign s_nospill_ok = s_nospill.mode != CT_AG_NONE;
    assign s_scl        = ls_scl(st[7:1]);
    assign s_scl_ok     = s_scl.ok || st[7:1] == LS_LR;    // mSclSt
    assign s_w          = w_reg(st[7:4], st[3]);
    assign s_am         = am_reg(st[7:2]);
    assign s_bmx        = bmx_dst(st[7:2]);
    assign s_x          = x_reg(st[7:4]);
    assign s_bm         = bm_reg(st[7:3]);
    assign s_cm         = cm_reg(st[7:4]);
    assign s_srs        = srs_src(st[7:2]);
    // The destination is x in st[20:17] or w in st[20:16]. Both exist for the same numbers.
    assign s_dst_ok     = x_reg(st[20:17]).ok;

    logic s_padds, s_st, s_st_q, s_st_tm, s_vst_w, s_vst_128, s_vst_am;
    logic s_ms, s_ph, s_cph, s_mcd, s_err;
    logic s_vst_srs, s_vst_pack, s_vst_conv, s_vsrs_w, s_vsrs_x, s_vpack, s_vconv, s_vfloor, s_t2;

    // padds[.2d/.3d]                                   5.2
    assign s_padds = st ==? {19'b?, 2'b01} && s_alone.mode != CT_AG_NONE;
    // st[.2d/.3d] $mSclSt, ag_all                      5.3.1
    assign s_st = st ==? {13'b?, 7'b?, 1'b0} && s_all_ok && s_scl_ok;
    // st[.2d/.3d] $q, ag_all                           5.3.1
    assign s_st_q = st ==? {13'b?, 2'b?, 5'b10101, 1'b0} && s_all_ok;
    // st.tm $mSclSt, [$ptr]                            5.3.1
    assign s_st_tm = st ==? {3'b?, 6'b100111, 4'b1000, 7'b?, 1'b0} && s_scl_ok;
    // vst[.2d/.3d] $w, ag_all                          5.4.1
    assign s_vst_w = st ==? {13'b?, 5'b?, 3'b111} && s_all_ok && s_w.ok;
    // vst[.2d/.3d].128 $w, ag_all                      5.4.1
    assign s_vst_128 = st ==? {13'b?, 5'b?, 3'b011} && s_all_ok && s_w.ok;
    // vst[.2d/.3d] $am, ag_all                         5.4.1
    assign s_vst_am = st ==? {13'b?, 6'b?, 2'b01} && s_all_ok && s_am.ok;
    // mov[.nb][.tlast] ms, $mSclMS                     8.3.1, no lr (8.3.2)
    assign s_ms = st ==? {3'b?, 1'b0, 1'b0, 4'b0111, 4'b1000, 7'b?, 1'b0} && s_scl.ok;
    // mov.ph ms, $id, $pcktType                        8.3.1
    assign s_ph = st ==? {3'b?, 3'b000, 3'b?, 4'b0100, 5'b?, 3'b100};
    // mov.cph ms, $addr, $nw, $op, $id                 8.3.1
    assign s_cph = st ==? {3'b?, 3'b?, 2'b?, 2'b?, 3'b100, 5'b?, 3'b000};
    // vmov MCD, $src                                   8.2.1
    assign s_mcd = st ==? {4'b0000, 5'b11111, 4'b0000, 6'b?, 1'b1, 1'b0} && s_bmx.ok;

    // vst[.2d/.3d].srs $cm or $bm, $shft, ag_nospill   5.6.1
    assign s_vst_srs = T2 && st ==? {9'b?, 2'b?, 1'b?, 1'b?, 6'b?, 1'b1, 1'b0} && s_nospill_ok &&
                       s_srs.ok;
    // vst[.2d/.3d].pack $x, ag_nospill                 5.6.1
    assign s_vst_pack = T2 && st ==? {9'b?, 1'b?, 1'b?, 2'b00, 4'b?, 3'b101, 1'b0} &&
                        s_nospill_ok && s_x.ok;
    // vst[.2d/.3d].conv.bf16.fp32 $bm, ag_nospill      5.6.1
    assign s_vst_conv = T2 && st ==? {9'b?, 1'b0, 3'b100, 5'b?, 3'b111} && s_nospill_ok && s_bm.ok;
    // vsrs $w, $cm or $bm, $shft                       6.4.1
    assign s_vsrs_w = T2 && st ==? {5'b?, 4'b0111, 2'b?, 1'b?, 1'b?, 6'b?, 2'b10} && s_dst_ok &&
                      s_srs.ok;
    // vsrs $x, $cm, $shft                              6.4.1
    assign s_vsrs_x = T2 && st ==? {4'b?, 5'b01111, 2'b?, 1'b?, 1'b?, 4'b?, 4'b0010} && s_dst_ok &&
                      s_cm.ok;
    // vpack $w, $x                                     6.4.1
    assign s_vpack = T2 && st ==? {5'b?, 4'b1111, 1'b?, 1'b?, 2'b00, 4'b?, 3'b101, 1'b0} &&
                     s_dst_ok && s_x.ok;
    // vconv.bf16.fp32 $w, $bm                          6.4.1
    assign s_vconv = T2 && st ==? {5'b?, 8'b00000000, 5'b?, 3'b111} && s_dst_ok && s_bm.ok;
    // vfloor.s32.bf16 $x, $am or $w, $shft             6.4.1
    assign s_vfloor = T2 && st ==? {4'b?, 1'b?, 4'b0000, 2'b?, 2'b00, 6'b?, 2'b01} && s_dst_ok &&
                      (st[16] ? s_am.ok : s_w.ok);
    assign s_t2 = s_vst_srs || s_vst_pack || s_vst_conv || s_vsrs_w || s_vsrs_x || s_vpack ||
                  s_vconv || s_vfloor;

    assign s_err = st != NOPS &&
                   !(s_padds || s_st || s_st_q || s_st_tm || s_vst_w || s_vst_128 || s_vst_am ||
                     s_ms || s_ph || s_cph || s_mcd || s_t2);

    ag_t      s_ag;
    scale_e   s_scale;
    ct_lsop_e s_op;

    always_comb begin
        s_ag    = AG_UNUSED;
        s_scale = BY_32;
        s_op    = CT_LS_NONE;
        unique case (1'b1)
            s_padds: begin
                s_ag    = s_alone;
                s_scale = padd_scale(s_alone.mode);
            end
            s_st: begin
                s_ag    = s_all;
                s_scale = BY_4;
                s_op    = CT_LS_W;
            end
            s_st_q: begin
                s_ag    = s_all;
                s_scale = BY_16;
                s_op    = CT_LS_Q;
            end
            s_vst_w, s_vst_am: begin
                s_ag = s_all;
                s_op = CT_LS_V256;
            end
            s_vst_128: begin
                s_ag = s_all;
                s_op = CT_LS_V128;
            end
            s_st_tm: s_ag = AG_POINTER;
            s_vst_srs: begin
                s_ag = s_nospill;
                s_op = CT_LS_CV6;
            end
            s_vst_pack, s_vst_conv: begin
                s_ag = s_nospill;
                s_op = CT_LS_CV4;
            end
            default: ;
        endcase
    end

    assign agu_o[2] = '{mode: s_ag.mode, p: st[20:18], m: st[17:15],
                        imm: in_bytes(s_ag.field, s_scale)};
    assign ls_o[2]  = '{op: s_op, st: 1'b1, sdst: '{CT_RC_R, 5'd0},
                        vdst: '{CT_VF_X, 4'd0, 4'b0000}, g4: '0};

    // DEC_STREAM: the three writes share dst = {nb, last} (8.3.2).
    assign ms_o = '{valid: s_ms || s_ph || s_cph,
                    kind:  s_ph ? CT_MS_PH : s_cph ? CT_MS_CPH : CT_MS_WORD,
                    nb:    st[20],
                    last:  st[19:18],
                    ptype: st[14:12],
                    op:    st[14:13],
                    nw:    st[12:11]};
    assign mcd_o = s_mcd;

    // DEC_VRD: rs
    ct_vsel_t s_rs;
    logic     s_vfloor_am;

    assign s_vfloor_am = s_vfloor && st[16];

    always_comb begin
        unique case (1'b1)
            s_mcd:                 s_rs = s_bmx.sel;
            s_vst_am, s_vfloor_am: s_rs = s_am.sel;
            s_vst_srs, s_vsrs_w:   s_rs = s_srs.sel;
            s_vsrs_x:              s_rs = s_cm.sel;
            s_vst_pack, s_vpack:   s_rs = s_x.sel;
            s_vst_conv, s_vconv:   s_rs = s_bm.sel;
            default:               s_rs = s_w.sel;
        endcase
    end

    // ===========================================================================
    // alu slot
    // ===========================================================================
    logic x_rr, x_add_imm, x_unary, x_divs, x_sel, x_movx_imm, x_movx_cr;
    logic x_j, x_jl, x_jnzd, x_ret, x_lock, x_event, x_done, x_err;
    sreg_field_t x_cg;

    assign x_cg = alu_cg(alu[14:9]);

    // add ... mul $mRx, $mRx0, $mRy                    4.1.1
    assign x_rr = alu ==? {5'b?, 5'b?, 5'b?, 4'b?, 1'b1};
    // add $mRx, $mRx0, $c7s                            4.1.1
    assign x_add_imm = alu ==? {5'b?, 5'b?, 7'b?, 2'b11, 1'b0};
    // clb ... abs $mRx, $mRx0                          4.2.1
    assign x_unary = alu ==? {5'b?, 5'b?, 4'b?, 5'b11100, 1'b0} && alu[9:6] <= 4'd8;
    // divs $d0, r31, $s0, $s1                          4.2.1
    assign x_divs = alu ==? {5'b?, 5'b?, 5'b?, 4'b1010, 1'b0};
    // sel.eqz, sel.nez $mRx, $mRx0, $mRy, r27          4.2.1
    assign x_sel = alu ==? {5'b?, 5'b?, 5'b?, 1'b?, 3'b110, 1'b0};
    // movx $mAluCg, $c11s                              4.3.1
    assign x_movx_imm = alu ==? {5'b?, 6'b?, 6'b?, 2'b01, 1'b0} && x_cg.ok;
    // movx $mCRm, $mRx                                 4.3.1
    assign x_movx_cr = alu ==? {5'b?, 4'b?, 4'b0000, 1'b1, 5'b00000, 1'b0} &&
                       alu[14:11] <= 4'd11;
    // j $mPm                                           4.4.1
    assign x_j = alu ==? {5'b00000, 5'b00000, 3'b?, 6'b000100, 1'b0};
    // jl $mPm                                          4.4.1
    assign x_jl = alu ==? {5'b00000, 5'b00000, 3'b?, 6'b010100, 1'b0};
    // jnzd $mRx, $mRx0, $mPm                           4.4.1
    assign x_jnzd = alu ==? {5'b?, 5'b?, 3'b?, 6'b001100, 1'b0};
    // ret lr                                           4.4.1
    assign x_ret = alu ==? {5'b00000, 5'b00000, 3'b000, 6'b011000, 1'b0};
    // acq, acq.cond, rel, rel.cond $mLockId, $mRy      8.1.1
    assign x_lock = alu ==? {7'b?, 1'b0, 2'b?, 5'b?, 4'b0010, 1'b0};
    // event $val                                       8.4.1
    assign x_event = alu ==? {2'b?, 12'b000000000000, 5'b10000, 1'b0};
    // done                                             8.4.1
    assign x_done = alu ==? {14'b00000000000000, 5'b01000, 1'b0};

    assign x_err = alu != NOPX &&
                   !(x_rr || x_add_imm || x_unary || x_divs || x_sel || x_movx_imm || x_movx_cr ||
                     x_j || x_jl || x_jnzd || x_ret || x_lock || x_event || x_done);

    // op of the operations with two operands (4.1.2)
    function automatic ct_alu_op_e rr_op(input logic [3:0] op);
        unique case (op)
            4'b0000: return CT_ALU_ADD;
            4'b0001: return CT_ALU_SUB;
            4'b0010: return CT_ALU_ADC;
            4'b0011: return CT_ALU_SBC;
            4'b0100: return CT_ALU_AND;
            4'b0101: return CT_ALU_OR;
            4'b0110: return CT_ALU_XOR;
            4'b0111: return CT_ALU_EQ;
            4'b1000: return CT_ALU_NE;
            4'b1001: return CT_ALU_GE;
            4'b1010: return CT_ALU_LT;
            4'b1011: return CT_ALU_GEU;
            4'b1100: return CT_ALU_LTU;
            4'b1101: return CT_ALU_LSHL;
            4'b1110: return CT_ALU_ASHL;
            4'b1111: return CT_ALU_MUL;
        endcase
    endfunction

    // op of the operations with one operand (4.2.2)
    function automatic ct_alu_op_e unary_op(input logic [3:0] op);
        case (op)
            4'b0000: return CT_ALU_CLB;
            4'b0001: return CT_ALU_CLZ;
            4'b0010: return CT_ALU_EXTS8;
            4'b0011: return CT_ALU_EXTS16;
            4'b0100: return CT_ALU_EXTU8;
            4'b0101: return CT_ALU_EXTU16;
            4'b0110: return CT_ALU_EQZ;
            4'b0111: return CT_ALU_NEZ;
            default: return CT_ALU_ABS;
        endcase
    endfunction

    // DEC_ALU
    always_comb begin
        alu_o.op      = CT_ALU_NOP;
        alu_o.dst     = '{CT_RC_R, alu[14:10]};
        alu_o.use_imm = 1'b0;
        alu_o.imm     = 11'(signed'(alu[9:3]));
        unique case (1'b1)
            x_rr:    alu_o.op = rr_op(alu[4:1]);
            x_unary: alu_o.op = unary_op(alu[9:6]);
            x_divs:  alu_o.op = CT_ALU_DIVS;
            x_sel:   alu_o.op = alu[4] ? CT_ALU_SELNEZ : CT_ALU_SELEQZ;
            x_jnzd:  alu_o.op = CT_ALU_JNZD;
            x_add_imm: begin
                alu_o.op      = CT_ALU_ADD;
                alu_o.use_imm = 1'b1;
            end
            x_movx_imm: begin
                alu_o.op      = CT_ALU_MOVI;
                alu_o.dst     = x_cg.name;
                alu_o.use_imm = 1'b1;
                alu_o.imm     = {alu[19:15], alu[8:3]};
            end
            x_movx_cr: begin
                alu_o.op  = CT_ALU_MOVA;
                alu_o.dst = '{CT_RC_CR, 5'(alu[14:11])};
            end
            default: ;
        endcase
    end

    // DEC_LOCK. mode is alu[11:10]: 01 acq, 11 acq.cond, 00 rel, 10 rel.cond (8.1.2).
    assign lk_o = '{valid:  x_lock,
                    rel:    !alu[10],
                    cond:   alu[11],
                    id_reg: alu[13],
                    id:     alu[19:14]};

    // ===========================================================================
    // mv slot
    // ===========================================================================
    // movxm has its destination in the same bits as the mv slot. The field is 0 in the slot
    // that is not in use.
    logic [6:0]  ml_dst_code;
    sreg_field_t ml_dst, m_src;
    logic        ml_dst_ok;
    vreg_field_t m_dst_256, m_src_256, m_dst_512, m_src_512, m_dst_1024, m_src_1024;

    assign ml_dst_code = mv[21:15] | lng[21:15];
    assign ml_dst      = mv_scl(ml_dst_code);
    assign ml_dst_ok   = ml_dst.ok && ml_dst_code != MV_CORE_ID;
    assign m_src       = mv_scl(mv[14:8]);
    assign m_dst_256   = amwq_dst(mv[21:15]);
    assign m_src_256   = amwq_src(mv[14:6]);
    assign m_dst_512   = bmx_dst(mv[21:16]);
    assign m_src_512   = bmx_src(mv[14:6]);
    assign m_dst_1024  = cm_reg(mv[21:18]);
    assign m_src_1024  = cm_reg(mv[14:11]);

    logic m_mov_imm, m_add_nc, m_mov, m_mov_d, m_cntr;
    logic m_vmov_256, m_vmov_512, m_vmov_1024, m_err;
    logic [2:0] m_dly;

    assign m_dly = {mv[16:15], mv[7]};

    // mov $mMvSclDst, $c10s                            4.3.1
    assign m_mov_imm = mv ==? {7'b?, 9'b?, 2'b11, 1'b?, 3'b100} && ml_dst_ok;
    // add.nc $mMvSclDst, $s0, $c6s                     4.3.1
    assign m_add_nc = mv ==? {7'b?, 5'b?, 4'b?, 2'b11, 2'b?, 2'b11} && ml_dst_ok;
    // mov $mMvSclDst, $mMvSclSrc                       4.3.1
    assign m_mov = mv ==? {7'b?, 7'b?, 2'b10, 4'b1100, 2'b10} && ml_dst_ok && m_src.ok;
    // mov.d1 ... mov.d6 $dst, $mMvSclSrc               4.3.1
    assign m_mov_d = mv ==? {5'b?, 2'b?, 7'b?, 1'b?, 1'b1, 4'b1100, 2'b10} &&
                     m_dly <= 3'b101 && m_src.ok;
    // mov $dst, cntr                                   4.3.1
    assign m_cntr = mv ==? {4'b0000, 3'b?, 1'b0, 4'b0000, 4'b0100, 4'b1100, 2'b10};
    // vmov, 256 bits: am, w, q                         6.1.1
    assign m_vmov_256 = mv ==? {7'b?, 9'b?, 4'b1110, 2'b10} && m_dst_256.ok && m_src_256.ok;
    // vmov, 512 bits: bm, x                            6.1.1
    assign m_vmov_512 = mv ==? {6'b?, 1'b0, 9'b?, 4'b1101, 2'b10} && m_dst_512.ok && m_src_512.ok;
    // vmov, 1024 bits: cm                              6.1.1
    assign m_vmov_1024 = mv ==? {4'b?, 3'b001, 4'b?, 5'b00000, 4'b1101, 2'b10} &&
                         m_dst_1024.ok && m_src_1024.ok;

    // Elementwise instructions: what op asks of the other fields (6.2.1, 6.2.2)
    typedef struct packed {
        logic [3:0] sz;           // values of sz that exist, none if op is reserved
        logic       no_cmp;       // neither sel nor cmp, [17:15] is 0
        logic       no_d;         // no vector result, d is 0
        logic       no_s1;        // the only source is s2, s1 is 0
    } simd_op_t;

    localparam logic [3:0] SZ_ALL  = 4'b0111;   // sz = 11 belongs to other instructions
    localparam logic [3:0] SZ_BF16 = 4'b0010;
    localparam logic [3:0] SZ_32   = 4'b0100;

    function automatic simd_op_t simd_op(input logic [4:0] op);
        unique case (op)
            // vadd, vsub
            5'b00000, 5'b00010:
                return '{sz: SZ_ALL, no_cmp: 1'b1, no_d: 1'b0, no_s1: 1'b0};
            // vsel, vaddsub, vmaxdiff_lt, vsub_lt, vsub_ge, vmin_ge, vmax_lt
            5'b00100, 5'b00101, 5'b01000, 5'b01001, 5'b01010, 5'b01011, 5'b01100, 5'b01101,
            5'b10000, 5'b10001, 5'b10100, 5'b10101:
                return '{sz: SZ_ALL, no_cmp: 1'b0, no_d: 1'b0, no_s1: 1'b0};
            // vmin_ge.bf16, vmax_lt.bf16
            5'b10010, 5'b10110:
                return '{sz: SZ_BF16, no_cmp: 1'b0, no_d: 1'b0, no_s1: 1'b0};
            // vband, vbor
            5'b10011, 5'b10111:
                return '{sz: SZ_32, no_cmp: 1'b1, no_d: 1'b0, no_s1: 1'b0};
            // vabs_gtz, vbneg_ltz, vneg_gtz
            5'b00110, 5'b00111, 5'b01110, 5'b11011:
                return '{sz: SZ_ALL, no_cmp: 1'b0, no_d: 1'b0, no_s1: 1'b1};
            // veqz
            5'b01111:
                return '{sz: SZ_ALL, no_cmp: 1'b0, no_d: 1'b1, no_s1: 1'b1};
            // vlt, vge
            5'b11000, 5'b11001, 5'b11100, 5'b11101:
                return '{sz: SZ_ALL, no_cmp: 1'b0, no_d: 1'b1, no_s1: 1'b0};
            // vlt.bf16, vge.bf16
            5'b11010, 5'b11110:
                return '{sz: SZ_BF16, no_cmp: 1'b0, no_d: 1'b1, no_s1: 1'b0};
            default:
                return '{sz: 4'b0000, no_cmp: 1'b0, no_d: 1'b0, no_s1: 1'b0};
        endcase
    endfunction

    simd_op_t    m_op;
    vreg_field_t m_s1, m_s2, m_wm1, m_bm;
    logic        m_d_ok;

    assign m_op   = simd_op(mv[14:10]);
    assign m_s1   = x_reg(mv[9:6]);
    assign m_s2   = x_reg(mv[5:2]);
    assign m_wm1  = wm1_reg(mv[10:6]);
    assign m_bm   = bm_reg(mv[14:10]);
    // The destination is x in mv[21:18], or w in mv[21:17] for vsrsm.
    assign m_d_ok = x_reg(mv[21:18]).ok;

    // Classes of the tier2 instructions. A sub_opc in mv[5:2] is a number above those of s2.
    logic m_c_simd, m_c_perm, m_c_bcst, m_c_extbcst, m_c_extract, m_c_insert, m_c_ups, m_c_srsm;

    assign m_c_simd    = m_s2.ok && mv[1:0] != 2'b11;      // elementwise
    assign m_c_perm    = m_s2.ok && mv[1:0] == 2'b11;      // vshuffle, vshift, vpush.lo
    assign m_c_bcst    = mv[5:0] == {4'b1111, 2'b01};      // vbcst, vbcstshfl, vpush.hi
    assign m_c_extbcst = mv[5:0] == {4'b1110, 2'b01};
    assign m_c_extract = mv[5:0] == {4'b1101, 2'b01};
    assign m_c_insert  = mv[5:0] == {4'b1100, 2'b01};
    assign m_c_ups     = mv[5:0] == {4'b1111, 2'b10};      // vups, vconv
    assign m_c_srsm    = mv[5:0] == {4'b1110, 2'b10};

    logic m_simd, m_shuffle, m_shift, m_align, m_push_lo;
    logic m_bcst, m_bcstshfl, m_extbcst, m_insert, m_extract, m_push_hi;
    logic m_ups_w_bm, m_ups_w_cm, m_ups_x_cm, m_conv, m_srsm, m_t2;

    // vadd ... vge                                     6.2.1
    assign m_simd = T2 && m_c_simd && m_op.sz[mv[1:0]] && m_d_ok && m_s1.ok &&
                    !(m_op.no_cmp && mv[17:15] != '0) && !(m_op.no_d && mv[21:18] != '0) &&
                    !(m_op.no_s1 && mv[9:6] != '0);
    // vshuffle $x or $bm, $s1, $s2, $mod               6.3.1
    assign m_shuffle = T2 && m_c_perm && mv[21:6] ==? {5'b?, 2'b00, 5'b?, 4'b?} &&
                       (mv[17] || m_d_ok) && m_s1.ok;
    // vshift $d, $s1, $s2, $shift                      6.3.1
    assign m_shift = T2 && m_c_perm && mv[21:6] ==? {4'b?, 3'b010, 5'b?, 4'b?} && m_d_ok && m_s1.ok;
    // vshift.align $d, $s1, $pre, $s2, $shift          6.3.1
    assign m_align = T2 && m_c_perm && mv[21:6] ==? {4'b?, 2'b?, 1'b1, 5'b?, 4'b?} && m_d_ok &&
                     m_s1.ok;
    // vpush.lo $d, $s1, $s2                            6.3.1
    assign m_push_lo = T2 && m_c_perm && mv[21:6] ==? {4'b?, 2'b?, 1'b?, 5'b?, 2'b11, 2'b?} &&
                       m_d_ok;
    // vbcst $dst, $s0                                  6.3.1
    assign m_bcst = T2 && m_c_bcst && mv[21:6] ==? {4'b?, 2'b?, 1'b0, 5'b?, 1'b0, 1'b0, 2'b00} &&
                    m_d_ok;
    // vbcstshfl $x or $bm, $s0, r29                    6.3.1
    assign m_bcstshfl = T2 && m_c_bcst && (mv[9] || m_d_ok) &&
                        mv[21:6] ==? {4'b?, 2'b?, 1'b0, 5'b?, 1'b?, 1'b1, 2'b00};
    // vpush.hi $d, $s1, $s2                            6.3.1
    assign m_push_hi = T2 && m_c_bcst && mv[21:6] ==? {4'b?, 2'b?, 1'b1, 5'b?, 4'b?} && m_d_ok &&
                       m_s1.ok;
    // vextbcst $dst, $src, $idx                        6.3.1
    assign m_extbcst = T2 && m_c_extbcst && m_d_ok && m_s1.ok;
    // vextract $dst, $s1, $idx                         6.3.1, 64 bits go to l0 to l7
    assign m_extract = T2 && m_c_extract && (mv[14:13] == 2'b11 || ml_dst_ok) && m_s1.ok;
    // vinsert $dst, $s1, r29, $s0                      6.3.1
    assign m_insert = T2 && m_c_insert && mv[21:6] ==? {4'b?, 2'b?, 1'b0, 5'b?, 4'b?} && m_d_ok &&
                      m_s1.ok;
    // vups $bm, $w, $s                                 6.4.1
    assign m_ups_w_bm = T2 && m_c_ups && mv[21:6] ==? {5'b?, 2'b?, 1'b?, 1'b?, 2'b01, 5'b?} &&
                        bm_reg(mv[21:17]).ok && m_wm1.ok;
    // vups $cm, $w, $s                                 6.4.1
    assign m_ups_w_cm = T2 && m_c_ups && mv[21:6] ==? {4'b?, 1'b0, 2'b?, 1'b?, 1'b?, 2'b11, 5'b?} &&
                        m_dst_1024.ok && m_wm1.ok;
    // vups $cm, $x, $s                                 6.4.1
    assign m_ups_x_cm = T2 && m_c_ups &&
                        mv[21:6] ==? {4'b?, 1'b0, 2'b?, 1'b?, 1'b?, 2'b10, 1'b0, 4'b?} &&
                        m_dst_1024.ok && m_s1.ok;
    // vconv.fp32.bf16 $bm, $w                          6.4.1
    assign m_conv = T2 && m_c_ups && mv[21:6] ==? {5'b?, 6'b000000, 5'b?} && bm_reg(mv[21:17]).ok &&
                    m_wm1.ok;
    // vsrsm $w, $bm, $s                                6.4.1
    assign m_srsm = T2 && m_c_srsm && mv[21:6] ==? {5'b?, 2'b?, 5'b?, 1'b?, 1'b?, 2'b00} &&
                    m_d_ok && m_bm.ok;
    assign m_t2 = m_simd || m_shuffle || m_shift || m_align || m_push_lo || m_bcst || m_bcstshfl ||
                  m_extbcst || m_insert || m_extract || m_push_hi || m_ups_w_bm || m_ups_w_cm ||
                  m_ups_x_cm || m_conv || m_srsm;

    assign m_err = mv != NOPM &&
                   !(m_mov_imm || m_add_nc || m_mov || m_mov_d || m_cntr ||
                     m_vmov_256 || m_vmov_512 || m_vmov_1024 || m_t2);

    // The operand fields are selected by the class of the encoding alone. An encoding of the
    // class that is no instruction is an error, which leaves the read addresses undefined.
    // DEC_VRD: mva, and DEC_VBYP
    ct_vsel_t m_mva;
    logic     m_c_from_w;
    logic     m_mva_byp, m_mvb_byp;

    assign m_c_from_w = m_c_ups && mv[12:11] != 2'b10;

    always_comb begin
        unique case (1'b1)
            m_c_srsm:   m_mva = m_bm.sel;
            m_c_from_w: m_mva = m_wm1.sel;
            default:    m_mva = m_s1.sel;
        endcase
    end

    assign m_mva_byp = (m_simd && !m_op.no_s1) || m_shuffle || m_shift || m_align || m_extbcst ||
                       m_insert || m_extract || m_push_hi || (m_conv && m_wm1.sel.mask[0]);
    assign m_mvb_byp = m_simd || m_shuffle || m_shift || m_align || m_push_lo;

    // DEC_RD: vp. A source of 64 bits is l0 to l7, which are the pairs r17:r16 to r31:r30.
    logic       m_sel_64, m_sel_32, m_s0_64;
    logic [4:0] m_vp;

    assign m_sel_64 = m_c_simd && mv[1:0] == 2'b00;        // elements of 8 bits
    assign m_sel_32 = m_c_simd && mv[1:0] != 2'b00;
    // Only vpush.lo has 11 in the upper bits of s1 in its class.
    assign m_s0_64  = mv[17:16] == 2'b11 &&
                      (m_c_bcst || m_c_insert || (m_c_perm && mv[9:8] == 2'b11));

    always_comb begin
        unique case (1'b1)
            m_sel_64:    m_vp = {1'b1, mv[17:15], 1'b0};
            m_sel_32:    m_vp = {2'b10, mv[17:15]};
            m_c_extract: m_vp = {3'b100, mv[11:10]};
            m_s0_64:     m_vp = {1'b1, mv[14:12], 1'b0};
            default:     m_vp = mv[14:10];
        endcase
    end

    // DEC_VMOV: only x and wl registers use the bypass of the mv slot.
    function automatic logic bypassed(input ct_vf_e file, input logic [3:0] mask);
        return file == CT_VF_X && (mask == 4'b0001 || mask == 4'b0011);
    endfunction

    always_comb begin
        vmov_o.valid = m_vmov_256 || m_vmov_512 || m_vmov_1024;
        vmov_o.src   = m_vmov_1024 ? m_src_1024.sel : m_vmov_512 ? m_src_512.sel : m_src_256.sel;
        vmov_o.dst   = m_vmov_1024 ? m_dst_1024.sel : m_vmov_512 ? m_dst_512.sel : m_dst_256.sel;
        vmov_o.byp_src = bypassed(vmov_o.src.file, vmov_o.src.mask);
        vmov_o.byp_dst = bypassed(vmov_o.dst.file, vmov_o.dst.mask);
    end

    // ===========================================================================
    // lng slot
    // ===========================================================================
    logic l_movxm, l_j, l_jl, l_jz, l_jnz, l_err;

    // movxm $mMvSclDst, $i                             4.3.1
    assign l_movxm = lng ==? {20'b?, 7'b?, 12'b?, 3'b001} && ml_dst_ok;
    // j $cpmaddr                                       4.4.1
    assign l_j = lng ==? {5'b00000, 20'b?, 1'b0, 13'b0, 3'b010};
    // jl $cpmaddr                                      4.4.1
    assign l_jl = lng ==? {5'b00000, 20'b?, 1'b0, 13'b0, 3'b100};
    // jz $mRx, $cpmaddr                                4.4.1
    assign l_jz = lng ==? {5'b?, 20'b?, 1'b0, 13'b0, 3'b110};
    // jnz $mRx, $cpmaddr                               4.4.1
    assign l_jnz = lng ==? {5'b?, 20'b?, 1'b1, 13'b0, 3'b110};

    assign l_err = lng != NOPXM && !(l_movxm || l_j || l_jl || l_jz || l_jnz);

    // ===========================================================================
    // vec slot
    // ===========================================================================
    // core1 = {s1, s2}. The value 11 in the upper bits of s2 selects a sparse s2 (qx0 to
    // qx3), in the upper bits of s1 as well y2 to y5 instead of x (7.2.1).
    logic        v_sparse, v_core1_ok;
    vreg_field_t v_acc1_cm, v_acc1_bm, v_acc2_cm, v_acc2_bm, v_dst_cm, v_dst_bm;

    assign v_sparse   = vec[11:10] == 2'b11;
    assign v_core1_ok = x_reg(vec[15:12]).ok || v_sparse;
    assign v_acc1_cm  = cm_reg(vec[20:17]);
    assign v_acc1_bm  = bm_reg(vec[20:16]);
    assign v_acc2_cm  = cm_reg(vec[11:8]);     // without a product
    assign v_acc2_bm  = bm_reg(vec[12:8]);
    assign v_dst_cm   = cm_reg(vec[7:4]);      // acc2 of vaddmac and the like
    assign v_dst_bm   = bm_reg(vec[7:3]);

    logic v_mul, v_mac, v_mul_f, v_mac_f, v_add, v_neg, v_clr, v_mov_d, v_add_f, v_neg_f, v_clr_f;
    logic v_t2, v_err;

    // vmul, vnegmul $cm, $s1, $s2, $c                  7.2.2
    assign v_mul = T2 && vec ==? {5'b?, 4'b1111, 1'b0, 8'b?, 4'b?, 1'b?, 1'b0, 2'b00} &&
                   v_core1_ok && v_dst_cm.ok;
    // vmac ... vnegmsc $cm, vaddmac ... vsubmsc        7.2.2
    assign v_mac = T2 && vec ==? {5'b?, 4'b?, 1'b?, 8'b?, 4'b?, 1'b?, 1'b?, 2'b00} &&
                   v_core1_ok && v_acc1_cm.ok && v_dst_cm.ok;
    // vmul.f, vnegmul.f $bm, $s1, $s2, $c              7.2.2
    assign v_mul_f = T2 && vec ==? {5'b?, 5'b11111, 8'b?, 5'b?, 1'b?, 1'b0, 1'b1} &&
                     v_core1_ok && v_dst_bm.ok;
    // vmac.f, vmsc.f $bm, vaddmac.f, vaddmsc.f         7.2.2
    assign v_mac_f = T2 && vec ==? {5'b?, 5'b?, 8'b?, 5'b?, 1'b?, 1'b?, 1'b1} &&
                     v_core1_ok && v_acc1_bm.ok && v_dst_bm.ok;
    // vadd, vsub, vnegsub, vnegadd $cm                 7.3.1
    assign v_add = T2 && vec ==? {5'b?, 4'b?, 1'b0, 4'b1110, 4'b?, 4'b?, 1'b?, 1'b?, 2'b00} &&
                   v_acc1_cm.ok && v_acc2_cm.ok && v_dst_cm.ok;
    // vneg $cm, $acc1, $c                              7.3.1
    assign v_neg = T2 && vec ==? {5'b?, 4'b?, 1'b1, 4'b1111, 4'b0000, 4'b?, 4'b0100} &&
                   v_acc1_cm.ok && v_dst_cm.ok;
    // vclr $cm                                         7.3.1
    assign v_clr = T2 && vec ==? {9'b000000000, 1'b0, 4'b1111, 4'b0000, 4'b?, 4'b1000} &&
                   v_dst_cm.ok;
    // vmov.d $cdst, $csrc                              6.1.1
    assign v_mov_d = T2 && vec ==? {5'b00000, 4'b?, 1'b0, 4'b1111, 4'b0000, 4'b?, 4'b0000} &&
                     v_acc1_cm.ok && v_dst_cm.ok;
    // vadd.f, vsub.f, vnegsub.f, vnegadd.f $bm         7.3.1
    assign v_add_f = T2 && vec ==? {5'b?, 5'b?, 1'b?, 2'b00, 5'b?, 5'b?, 1'b?, 2'b10} &&
                     v_acc1_bm.ok && v_acc2_bm.ok && v_dst_bm.ok;
    // vneg.f $bm, $acc1, $c                            7.3.1
    assign v_neg_f = T2 && vec ==? {5'b?, 5'b?, 4'b1111, 4'b0000, 5'b?, 3'b001} &&
                     v_acc1_bm.ok && v_dst_bm.ok;
    // vclr $bm                                         7.3.1
    assign v_clr_f = T2 && vec ==? {5'b00000, 5'b11111, 4'b1111, 4'b0000, 5'b?, 3'b001} &&
                     v_dst_bm.ok;
    assign v_t2 = v_mul || v_mac || v_mul_f || v_mac_f || v_add || v_neg || v_clr || v_mov_d ||
                  v_add_f || v_neg_f || v_clr_f;

    assign v_err = vec != NOPV && !v_t2;

    // DEC_VRD: ac1 and ac2. The lowest bits are 00 for cm and another value for bm.
    ct_vsel_t v_ac1, v_ac2;

    assign v_ac1 = vec[1:0] == 2'b00 ? v_acc1_cm.sel : v_acc1_bm.sel;

    always_comb begin
        unique case (vec[1:0])
            // v_core1_ok tells a product (acc2 in the field of dst) from an accumulator instruction
            // (acc2 in [11:8]), as their encodings are disjoint: the latter has 1110 or 1111 in
            // [15:12], which is no x, and a cm that exists in [11:8] does not start with 11.
            2'b00:   v_ac2 = v_core1_ok ? v_dst_cm.sel : v_acc2_cm.sel;
            2'b10:   v_ac2 = v_acc2_bm.sel;
            default: v_ac2 = v_dst_bm.sel;
        endcase
    end

    // ===========================================================================
    // Units that several slots use
    // ===========================================================================
    // DEC_MOV: mv and lng slots
    always_comb begin
        mov_o.op  = CT_MOV_NOP;
        mov_o.dst = ml_dst.name;
        mov_o.src = m_src.name;
        mov_o.dly = 3'd0;
        mov_o.imm = {lng[41:22], lng[14:3]};
        unique case (1'b1)
            m_mov: mov_o.op = CT_MOV_REG;
            m_mov_d: begin
                mov_o.op  = CT_MOV_REG;
                mov_o.dst = '{CT_RC_R, mv[21:17]};
                mov_o.dly = m_dly + 3'd1;
            end
            m_mov_imm: begin
                mov_o.op  = CT_MOV_IMM;
                mov_o.imm = 32'(signed'({mv[14:6], mv[3]}));
            end
            m_add_nc: begin
                mov_o.op  = CT_MOV_ADD;
                mov_o.src = '{CT_RC_R, mv[14:10]};
                mov_o.imm = 32'(signed'({mv[9:6], mv[3:2]}));
            end
            m_cntr: begin
                mov_o.op  = CT_MOV_CNTR;
                mov_o.dst = '{CT_RC_R, {1'b1, mv[17:15], 1'b0}};
            end
            l_movxm: mov_o.op = CT_MOV_IMM;
            default: ;
        endcase
    end

    // DEC_BR: alu and lng slots
    always_comb begin
        br_o.kind   = CT_BR_NONE;
        br_o.link   = l_jl || x_jl;
        br_o.tsel   = CT_BRT_IMM;
        br_o.target = lng[36:17];
        unique case (1'b1)
            l_j, l_jl: br_o.kind = CT_BR_ALWAYS;
            l_jz:      br_o.kind = CT_BR_Z;
            l_jnz:     br_o.kind = CT_BR_NZ;
            x_j, x_jl: begin
                br_o.kind = CT_BR_ALWAYS;
                br_o.tsel = CT_BRT_P;
            end
            x_jnzd: begin
                br_o.kind = CT_BR_NZ;
                br_o.tsel = CT_BRT_P;
            end
            x_ret: begin
                br_o.kind = CT_BR_ALWAYS;
                br_o.tsel = CT_BRT_LR;
            end
            default: ;
        endcase
    end

    // lda and st slots
    assign tm_o = '{ld: a_lda_tm, st: s_st_tm, dst: lda[7:3]};

    // DEC_RD
    always_comb begin
        rd_o    = '0;
        // mRx of jz and jnz, or the first source of the alu slot. One of them is 0.
        rd_o.a  = lng[41:37] | alu[19:15];
        rd_o.b  = alu[9:5];
        rd_o.mv = mov_o.src;
        rd_o.st = s_ph || s_cph ? '{CT_RC_R, st[7:3]} : s_scl.name;
        rd_o.bp = alu[9:7];
        rd_o.cm = st[17:15];
        rd_o.sb = lda[7:3];
        if (T2) begin
            rd_o.vc  = vec[25:21];
            rd_o.vp  = m_vp;
            rd_o.s1  = m_align ? mv[17:16] : mv[16:15];
            rd_o.s1s = st[11:10];
            rd_o.s7  = lda[11:10];
        end
    end

    // DEC_VRD
    always_comb begin
        vrd_o       = '0;
        vrd_o.rs    = s_rs;
        vrd_o.rs_en = s_vst_w || s_vst_128 || s_vst_am || s_mcd || s_t2;
        vrd_o.rq    = st[7:6];
        if (T2) begin
            vrd_o.r4      = b_src.sel;
            vrd_o.r4_en   = b_4x;
            vrd_o.ru      = b_src.sel;
            vrd_o.ru_en   = b_vunpack;
            vrd_o.mva     = m_mva;
            vrd_o.mvb     = m_s2.sel;
            vrd_o.mva_byp = m_mva_byp;
            vrd_o.mvb_byp = m_mvb_byp;
            vrd_o.vca     = vec[15:14] == 2'b11 ? y_sel(vec[13:12]) : x_reg(vec[15:12]).sel;
            vrd_o.vcb     = x_reg(v_sparse ? {2'b00, vec[9:8]} : vec[11:8]).sel;
            vrd_o.vcq     = vec[9:8];
            vrd_o.ac1     = v_ac1;
            vrd_o.ac2     = v_ac2;
        end
    end

    // DEC_AGU
    for (genvar i = 0; i < 3; i++) begin : gen_agrd
        assign agrd_o[i] = '{p: agu_o[i].p, m: agu_o[i].m};
    end

    // DEC_SYS, DEC_NO_TEMPLATE, DEC_TIER2, DEC_RESERVED, DEC_ERR_ALL
    assign sys_o = '{err:  no_template || a_err || b_err || s_err || x_err || m_err || l_err ||
                           v_err,
                     done: x_done,
                     evt:  4'(x_event) << alu[19:18]};

    // DEC_IEV
    assign iev_o = '{call:  l_jl || x_jl,
                     ret:   x_ret,
                     vec:   vmov_o.valid || m_t2 || v_t2,
                     load:  a_lda || a_lda_sub || a_lda_q || a_vlda_w || a_vlda_am || a_vlda_128 ||
                            a_t2 || b_vldb || b_vldb_128 || b_unpack || b_4x || b_compr || b_sparse,
                     store: a_st_sub || s_st || s_st_q || s_vst_w || s_vst_128 || s_vst_am ||
                            s_vst_srs || s_vst_pack || s_vst_conv,
                     sget:  a_ss,
                     sput:  s_ms || s_ph || s_cph,
                     cget:  a_scd || a_scd_half,
                     cput:  s_mcd,
                     acq:   x_lock && alu[10],
                     rel:   x_lock && !alu[10]};

    // DEC_T2
    always_comb begin
        t2_o = '0;
        if (T2) begin
            t2_o = '{lda_v: a_t2, ldb_v: b_t2, st_v: s_t2, mv_v: m_t2, vec_v: v_t2,
                     lda: lda, ldb: ldb, st: st, mv: mv, vec: vec};
        end
    end

    logic unused_const;
    assign unused_const = ^{c0, c1, c2};
endmodule
