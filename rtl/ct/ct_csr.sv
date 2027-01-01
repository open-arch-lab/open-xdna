// Control registers cr* and status registers sr* of the core. The behavior is specified
// in docs/spec/ct/ct_csr.md and docs/spec/ct/pipeline.md. Rule names from these
// documents mark the code that implements them.
//
// Each group is one packed register that drives its output. When several sources write
// a register in the same cycle, the last assignment in the code wins.
module ct_csr import ct_pkg::*; (
    input  logic             clk,
    input  logic             rst_n,
    input  ct_pipe_t         pipe_i,
    input  ct_swr_t    [1:0] wr_i,
    input  ct_bitu_t         carry_i,
    input  ct_bitu_t         ms0_i,
    input  ct_ssu_t          ss0_i,
    input  ct_t2flag_t [3:0] flag_i,
    output ct_cr_t           cr_o,
    output ct_sr_t           sr_o
);
    // Register numbers of the instruction set manual, section 2.5.1. Their order is not
    // the order of the fields in ct_cr_t and ct_sr_t.
    typedef enum logic [4:0] {
        CR_VADD_SIGN   = 5'd0,
        CR_F2F_MASK    = 5'd1,
        CR_F2I_MASK    = 5'd2,
        CR_FP_MASK     = 5'd3,
        CR_MCD_EN      = 5'd4,
        CR_PACK_SIGN   = 5'd5,
        CR_RND         = 5'd6,
        CR_SCD_EN      = 5'd7,
        CR_SRS_SIGN    = 5'd8,
        CR_SAT         = 5'd9,
        CR_UPS_SIGN    = 5'd10,
        CR_UNPACK_SIGN = 5'd11
    } cr_idx_e;

    typedef enum logic [4:0] {
        SR_CARRY     = 5'd0,
        SR_COMPR_UF  = 5'd1,
        SR_F2F       = 5'd2,
        SR_F2I       = 5'd3,
        SR_FP        = 5'd4,
        SR_MS0       = 5'd5,
        SR_SRS_OF    = 5'd6,
        SR_SS0       = 5'd7,
        SR_SPARSE_OF = 5'd8,
        SR_UPS_OF    = 5'd9
    } sr_idx_e;

    localparam ct_cr_t CR_RESET = '{scd_en: 1'b1, mcd_en: 1'b1, default: '0};

    // Stage of the packet that updates srMS0
    localparam logic [3:0] MS0_STAGE = 4'd3;

    ct_cr_t cr_q, cr_d;
    ct_sr_t sr_q, sr_d;

    // ---------------------------------------------------------------------------
    // Control registers
    // ---------------------------------------------------------------------------
    // CSR_WR. CSR_CONFLICT, PIPE_YOUNGEST: port 0 always writes from stage 1
    // (CSR_ENV_STG), so it comes last and wins without a comparison of the stages.
    always_comb begin
        cr_d = cr_q;
        for (int p = 1; p >= 0; p--) begin
            if (wr_i[p].we && wr_i[p].dst.cls == CT_RC_CR) begin
                case (wr_i[p].dst.idx)
                    CR_VADD_SIGN:   cr_d.vadd_sign   = wr_i[p].data[0];
                    CR_F2F_MASK:    cr_d.f2f_mask    = wr_i[p].data[4:0];
                    CR_F2I_MASK:    cr_d.f2i_mask    = wr_i[p].data[4:0];
                    CR_FP_MASK:     cr_d.fp_mask     = wr_i[p].data[4:0];
                    CR_MCD_EN:      cr_d.mcd_en      = wr_i[p].data[0];
                    CR_PACK_SIGN:   cr_d.pack_sign   = wr_i[p].data[0];
                    CR_RND:         cr_d.rnd         = wr_i[p].data[3:0];
                    CR_SCD_EN:      cr_d.scd_en      = wr_i[p].data[0];
                    CR_SRS_SIGN:    cr_d.srs_sign    = wr_i[p].data[0];
                    CR_SAT:         cr_d.sat         = wr_i[p].data[1:0];
                    CR_UPS_SIGN:    cr_d.ups_sign    = wr_i[p].data[0];
                    CR_UNPACK_SIGN: cr_d.unpack_sign = wr_i[p].data[0];
                    default: ; // no such register
                endcase
            end
        end
    end

    // ---------------------------------------------------------------------------
    // Status registers
    // ---------------------------------------------------------------------------
    ct_t2flag_t flag_set;
    logic       sr_we;
    logic [4:0] sr_data;

    assign flag_set = flag_i[0] | flag_i[1] | flag_i[2] | flag_i[3];

    // Port 0 never writes a status register (CSR_ENV_STG).
    assign sr_we   = wr_i[1].we && wr_i[1].dst.cls == CT_RC_SR;
    assign sr_data = wr_i[1].data[4:0];

    always_comb begin
        sr_d = sr_q;

        // CSR_STICKY: a flag can only set its bit.
        sr_d.sparse_of |= flag_set.sparse_of;
        sr_d.f2f       |= flag_set.f2f;
        sr_d.f2i       |= flag_set.f2i;
        sr_d.fp        |= flag_set.fp;
        sr_d.compr_uf  |= flag_set.compr_uf;
        sr_d.ups_of    |= flag_set.ups_of;
        sr_d.srs_of    |= flag_set.srs_of;

        // CSR_UPD
        if (carry_i.we)
            sr_d.carry = carry_i.val;
        if (ms0_i.we)
            sr_d.ms0 = ms0_i.val;
        if (ss0_i.we) begin
            sr_d.ss0_ok   = ss0_i.ok;
            sr_d.ss0_last = ss0_i.last;
        end

        // CSR_WR. A write replaces the whole register, so it hides the flags of this
        // cycle. CSR_UPD_CONFLICT, PIPE_YOUNGEST: the write comes from stage 1 to 7 and
        // the updates of srCarry, srMS0 and srSS0 from stage 1, 3 and 8. The write
        // therefore always loses to the first, always wins over the last, and only
        // srMS0 needs a comparison.
        if (sr_we) begin
            case (wr_i[1].dst.idx)
                SR_CARRY: begin
                    if (!carry_i.we)
                        sr_d.carry = sr_data[0];
                end
                SR_COMPR_UF: sr_d.compr_uf = sr_data[0];
                SR_F2F:      sr_d.f2f      = sr_data;
                SR_F2I:      sr_d.f2i      = sr_data;
                SR_FP:       sr_d.fp       = sr_data;
                SR_MS0: begin
                    if (!ms0_i.we || wr_i[1].stg < MS0_STAGE)
                        sr_d.ms0 = sr_data[0];
                end
                SR_SRS_OF:   sr_d.srs_of   = sr_data[0];
                SR_SS0: begin
                    sr_d.ss0_ok   = sr_data[1];
                    sr_d.ss0_last = sr_data[0];
                end
                SR_SPARSE_OF: sr_d.sparse_of = sr_data[0];
                SR_UPS_OF:    sr_d.ups_of    = sr_data[0];
                default: ; // no such register
            endcase
        end
    end

    // ---------------------------------------------------------------------------
    // Registers
    // ---------------------------------------------------------------------------
    // CSR_RST, PIPE_RST. CSR_STEP, PIPE_WB: nothing changes in a cycle that does not
    // advance.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            cr_q <= CR_RESET;
            sr_q <= '0;
        end else if (pipe_i.step) begin
            cr_q <= cr_d;
            sr_q <= sr_d;
        end
    end

    // CSR_OUT
    assign cr_o = cr_q;
    assign sr_o = sr_q;

    // Inputs that have no use here: no register is wider than five bits, and port 0
    // always writes from stage 1.
    logic [3:0] unused_inputs;
    assign unused_inputs = {^{pipe_i.iss, pipe_i.seq}, ^wr_i[0].stg, ^wr_i[0].data[31:5],
                            ^wr_i[1].data[31:5]};
endmodule
