// Scalar move unit: register moves, add.nc and immediates of the mv and lng slots, and
// mova. The behavior is specified in docs/spec/ct/ct_mov.md and docs/spec/ct/pipeline.md.
// Rule names from these documents mark the code that implements them.
//
// The result of every instruction is settled in E1. A delayed move carries it along and
// takes part in the arbitration of the write port in its write-back stage only.
module ct_mov import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_mov_ctl_t ctl_i,
    input ct_mova_ctl_t mova_i,
    input logic [31:0] src_i,
    input ct_cr_t cr_i,
    input ct_sr_t sr_i,
    input ct_zol_t zol_i,
    input logic [31:0] core_id_i,
    input logic [63:0] cntr_i,
    input ct_swr_t [1:0] vx_i,
    output ct_swr_t mova_o,
    output ct_swr_t wr_o,
    output ct_swr_t wrh_o,
    output logic conflict_o
);
    localparam int unsigned LAST_STAGE = 7; // Write-back stage of mov.d6

    typedef struct packed {
        ct_sreg_t    dst;
        logic [2:0]  dly;
        logic [31:0] data;
    } delayed_t;

    // E1 stage. An empty packet has CT_MOV_NOP and no mova.
    ct_mov_op_e         op_q;
    ct_sreg_t           dst_q, src_q;
    logic [2:0]         dly_q;
    logic [31:0]        imm_q;
    logic               mova_valid_q;
    ct_sreg_t           mova_dst_q;
    logic signed [10:0] mova_imm_q;

    // Moves in the stages E2 to E7, indexed by the number of the stage
    logic     [LAST_STAGE:2] late_valid_q;
    delayed_t [LAST_STAGE:2] late_q;

    // ---------------------------------------------------------------------------
    // Source selection (MOV_SRC)
    // ---------------------------------------------------------------------------
    // The numbers of the registers are those of the instruction set, not the positions
    // in ct_cr_t and ct_sr_t. No register is wider than 5 bits.
    function automatic logic [4:0] read_cr(input ct_cr_t cr, input logic [4:0] idx);
        case (idx)
            5'd0:    return 5'(cr.vadd_sign);
            5'd1:    return cr.f2f_mask;
            5'd2:    return cr.f2i_mask;
            5'd3:    return cr.fp_mask;
            5'd4:    return 5'(cr.mcd_en);
            5'd5:    return 5'(cr.pack_sign);
            5'd6:    return 5'(cr.rnd);
            5'd7:    return 5'(cr.scd_en);
            5'd8:    return 5'(cr.srs_sign);
            5'd9:    return 5'(cr.sat);
            5'd10:   return 5'(cr.ups_sign);
            5'd11:   return 5'(cr.unpack_sign);
            default: return '0; // No such register
        endcase
    endfunction

    function automatic logic [4:0] read_sr(input ct_sr_t sr, input logic [4:0] idx);
        case (idx)
            5'd0:    return 5'(sr.carry);
            5'd1:    return 5'(sr.compr_uf);
            5'd2:    return sr.f2f;
            5'd3:    return sr.f2i;
            5'd4:    return sr.fp;
            5'd5:    return 5'(sr.ms0);
            5'd6:    return 5'(sr.srs_of);
            5'd7:    return 5'({sr.ss0_ok, sr.ss0_last});
            5'd8:    return 5'(sr.sparse_of);
            5'd9:    return 5'(sr.ups_of);
            default: return '0; // No such register
        endcase
    endfunction

    logic [31:0] source;

    always_comb begin
        source = src_i;
        case (src_q.cls)
            CT_RC_CR: source = 32'(read_cr(cr_i, src_q.idx));
            CT_RC_SR: source = 32'(read_sr(sr_i, src_q.idx));
            CT_RC_SPC: begin
                case (src_q.idx)
                    5'd0:    source = 32'(zol_i.ls);
                    5'd6:    source = core_id_i;
                    5'd8:    source = 32'(zol_i.le);
                    5'd10:   source = zol_i.lc;
                    default: ; // dp, lr and sp are in the register file
                endcase
            end
            default: ;
        endcase
    end

    // ---------------------------------------------------------------------------
    // E1 result (MOV_VAL)
    // ---------------------------------------------------------------------------
    // Every result is a sum in which one term may be 0, so the sum goes straight to the
    // arbitration of the write port.
    logic [31:0] operand, addend, result;

    always_comb begin
        case (op_q)
            CT_MOV_IMM:  operand = '0;
            CT_MOV_CNTR: operand = cntr_i[31:0]; // MOV_CNTR
            default:     operand = source;
        endcase
    end
    assign addend = (op_q == CT_MOV_IMM || op_q == CT_MOV_ADD) ? imm_q : '0;

    // Carry-select adder. Each byte is added for both values of its carry in, which keeps
    // the path from src_i to wr_o short.
    always_comb begin
        logic       carry;
        logic [8:0] sum0, sum1;
        carry = 1'b0;
        for (int unsigned b = 0; b < 4; b++) begin
            sum0 = {1'b0, operand[8*b+:8]} + {1'b0, addend[8*b+:8]};
            sum1 = {1'b0, operand[8*b+:8]} + {1'b0, addend[8*b+:8]} + 9'd1;
            {carry, result[8*b+:8]} = carry ? sum1 : sum0;
        end
    end

    // ---------------------------------------------------------------------------
    // Write port of the mv and lng slots
    // ---------------------------------------------------------------------------
    logic e1_writes;             // The instruction in E1 writes back there
    logic [LAST_STAGE:1] writes; // This stage has an instruction that writes back

    // MOV_STAGE: a move with the delay k writes back in stage k + 1, and only there. A
    // move without delay enters E2 as well, but its dly matches none of the later stages.
    always_comb begin
        case (op_q)
            CT_MOV_REG:                          e1_writes = dly_q == '0;
            CT_MOV_IMM, CT_MOV_ADD, CT_MOV_CNTR: e1_writes = 1'b1;
            default:                             e1_writes = 1'b0;
        endcase
    end

    always_comb begin
        writes[1] = e1_writes;
        for (int unsigned s = 2; s <= LAST_STAGE; s++)
            writes[s] = late_valid_q[s] && late_q[s].dly == 3'(s - 1);
        // MOV_ENV_VX: no move writes back in E2 at the same time.
        if (vx_i[0].we)
            writes[2] = 1'b1;
    end

    // MOV_PORT: from the oldest stage to the youngest, so the last one that writes wins.
    // Its wrh_o replaces that of the others too.
    always_comb begin
        wr_o  = '0;
        wrh_o = '0;
        for (int unsigned s = LAST_STAGE; s >= 2; s--) begin
            if (writes[s])
                wr_o = {1'b1, late_q[s].dst, late_q[s].data, 4'(s)};
        end
        if (vx_i[0].we) begin
            wr_o  = vx_i[0];
            wrh_o = vx_i[1];
        end
        if (e1_writes) begin
            wr_o = {1'b1, dst_q, result, 4'd1};
            // MOV_PAIR: dst has an even number, so adding 1 sets its lowest bit.
            wrh_o = {op_q == CT_MOV_CNTR, dst_q.cls, dst_q.idx[4:1], 1'b1, cntr_i[63:32], 4'd1};
        end
    end

    // MOV_CONFLICT: more than one stage writes back.
    assign conflict_o = pipe_i.step && (writes & (writes - 1'b1)) != '0;

    // ---------------------------------------------------------------------------
    // mova (MOV_MOVA)
    // ---------------------------------------------------------------------------
    // The stage follows the valid bit, so that all of mova_o has the reset value 0.
    assign mova_o.we   = mova_valid_q;
    assign mova_o.dst  = mova_dst_q;
    assign mova_o.data = 32'(mova_imm_q);
    assign mova_o.stg  = {3'b0, mova_valid_q};

    // ---------------------------------------------------------------------------
    // Registers
    // ---------------------------------------------------------------------------
    // PIPE_STEP, PIPE_CTL, MOV_RST: these registers alone decide whether anything is
    // written.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            op_q         <= CT_MOV_NOP;
            mova_valid_q <= 1'b0;
            late_valid_q <= '0;
        end else if (pipe_i.step) begin
            op_q         <= pipe_i.iss ? ctl_i.op : CT_MOV_NOP;
            mova_valid_q <= pipe_i.iss && mova_i.valid;
            late_valid_q <= {late_valid_q[LAST_STAGE-1:2], op_q == CT_MOV_REG};
        end
    end

    // The rest has no effect without them and needs no reset.
    always_ff @(posedge clk) begin
        if (pipe_i.iss) begin
            dst_q      <= ctl_i.dst;
            src_q      <= ctl_i.src;
            dly_q      <= ctl_i.dly;
            imm_q      <= ctl_i.imm;
            mova_dst_q <= mova_i.dst;
            mova_imm_q <= mova_i.imm;
        end
        if (pipe_i.step)
            late_q <= {late_q[LAST_STAGE-1:2], {dst_q, dly_q, result}};
    end

    // The unit does not use the sequence number of the packet.
    logic unused_seq;
    assign unused_seq = ^pipe_i.seq;
endmodule
