/* verilator lint_off IMPORTSTAR */
import ct_pkg::*;
/* verilator lint_on IMPORTSTAR */

module ct_mov(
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
    typedef struct packed {
        logic valid;
        ct_mov_ctl_t ctl;
        logic [31:0] source;
        logic mova_valid;
        ct_mova_ctl_t mova;
    } stage_t;

    stage_t stages [1:7];
    integer index;
    wire unused_seq = &{1'b0, pipe_i.seq};
    integer fault_id;
    logic reset_d;

    function automatic logic fault(input integer number);
        fault = fault_id == number;
    endfunction

    initial begin
        fault_id = 0;
        void'($value$plusargs("fault=%d", fault_id));
    end

    function automatic logic [31:0] source_value(input ct_sreg_t source);
        source_value = src_i;
        case (source.cls)
            CT_RC_CR: begin
                case (source.idx)
                    0: source_value = {31'b0, cr_i.vadd_sign};
                    1: source_value = {27'b0, cr_i.f2f_mask};
                    2: source_value = {27'b0, cr_i.f2i_mask};
                    3: source_value = {27'b0, cr_i.fp_mask};
                    4: source_value = {31'b0, cr_i.mcd_en};
                    5: source_value = {31'b0, cr_i.pack_sign};
                    6: source_value = {28'b0, cr_i.rnd};
                    7: source_value = {31'b0, cr_i.scd_en};
                    8: source_value = {31'b0, cr_i.srs_sign};
                    9: source_value = {30'b0, cr_i.sat};
                    10: source_value = {31'b0, cr_i.ups_sign};
                    11: source_value = {31'b0, cr_i.unpack_sign};
                    default: source_value = 32'h0;
                endcase
            end
            CT_RC_SR: begin
                case (source.idx)
                    0: source_value = {31'b0, sr_i.carry};
                    1: source_value = {31'b0, sr_i.compr_uf};
                    2: source_value = {27'b0, sr_i.f2f};
                    3: source_value = {27'b0, sr_i.f2i};
                    4: source_value = {27'b0, sr_i.fp};
                    5: source_value = {31'b0, sr_i.ms0};
                    6: source_value = {31'b0, sr_i.srs_of};
                    7: source_value = {30'b0, sr_i.ss0_ok, sr_i.ss0_last};
                    8: source_value = {31'b0, sr_i.sparse_of};
                    9: source_value = {31'b0, sr_i.ups_of};
                    default: source_value = 32'h0;
                endcase
            end
            CT_RC_SPC: begin
                case (source.idx)
                    0: source_value = {12'b0, zol_i.ls};
                    6: source_value = core_id_i;
                    8: source_value = {12'b0, zol_i.le};
                    10: source_value = zol_i.lc;
                    default: source_value = src_i;
                endcase
            end
            default: source_value = src_i;
        endcase
    endfunction

    always_ff @(posedge clk) begin
        reset_d <= !rst_n;
        if (!rst_n) begin
            for (index = 1; index < 8; index = index + 1)
`ifndef CT_MOV_FAULT_BANK
                stages[index] <= '0;
`else
                if (!(fault(11) && index == 7))
                    stages[index] <= '0;
`endif
        end else if (pipe_i.step) begin
            for (index = 7; index > 1; index = index - 1)
                stages[index] <= stages[index - 1];
            if (stages[1].valid &&
                (stages[1].ctl.op == CT_MOV_REG ||
                 stages[1].ctl.op == CT_MOV_ADD))
                stages[2].source <= source_value(stages[1].ctl.src);
            if (fault(14) && stages[1].valid &&
                stages[1].ctl.src.cls == CT_RC_CR && stages[1].ctl.src.idx == 2)
                stages[2].source <= source_value(stages[1].ctl.src) ^ 32'h1;
            stages[1] <= '0;
            if (pipe_i.iss) begin
                stages[1].valid <= 1'b1;
                stages[1].ctl <= ctl_i;
                stages[1].source <= 32'b0;
                stages[1].mova_valid <= mova_i.valid;
                stages[1].mova <= mova_i;
            end
        end
    end

    always_comb begin : outputs
        ct_swr_t best_low;
        ct_swr_t best_high;
        ct_swr_t candidate_low;
        ct_swr_t candidate_high;
        logic candidate;
        integer writer_count;
        integer best_stage;
        logic [31:0] add_value;
        integer j;

        mova_o = '0;
        mova_o.dst = '1;
        mova_o.data = '1;
        mova_o.stg = '1;
        wr_o = mova_o;
        wrh_o = mova_o;
        conflict_o = 1'b0;
        best_low = '0;
        best_high = '0;
        best_low.dst = '1;
        best_low.data = '1;
        best_low.stg = '1;
        best_high.dst = '1;
        best_high.data = '1;
        best_high.stg = '1;
        best_stage = 8;
        writer_count = 0;

        if (stages[1].valid && stages[1].mova_valid) begin
            mova_o.we = 1'b1;
            mova_o.dst = stages[1].mova.dst;
            mova_o.data = {{21{stages[1].mova.imm[10]}}, stages[1].mova.imm};
            if (fault(10))
                mova_o.data = mova_o.data ^ 32'h1;
            if (fault(10))
                mova_o.stg = 4'd2;
            if (fault(17))
                mova_o.dst.idx = mova_o.dst.idx + 1'b1;
            mova_o.stg = 4'd1;
        end

        add_value = 32'b0;
        for (j = 1; j < 8; j = j + 1) begin
            candidate = 1'b0;
            candidate_low = '0;
            candidate_high = '0;
            if (stages[j].valid) begin
                if (stages[j].ctl.op == CT_MOV_REG &&
                    stages[j].ctl.dly == j[2:0] - 3'd1) begin
                    candidate = 1'b1;
                    candidate_low.we = 1'b1;
                    candidate_low.dst = stages[j].ctl.dst;
                    candidate_low.data = j == 1 ?
                        source_value(stages[j].ctl.src) : stages[j].source;
                    if (fault(1) && j == 1 && stages[j].ctl.src.cls == CT_RC_R &&
                        stages[j].ctl.src.idx == 3)
                        candidate_low.data = candidate_low.data ^ 32'h1;
                    if (fault(2) && j == 1 && stages[j].ctl.src.cls == CT_RC_CR &&
                        stages[j].ctl.src.idx == 0)
                        candidate_low.data = candidate_low.data ^ 32'h1;
                    if (fault(5) && j == 1)
                        candidate_low.stg = 4'd0;
                    if (fault(15) && j == 7)
                        candidate_low.stg = 4'd8;
                    candidate_low.stg = j[3:0];
                end else if (j == 1 && stages[j].ctl.op == CT_MOV_IMM) begin
                    candidate = 1'b1;
                    candidate_low.we = 1'b1;
                    candidate_low.dst = stages[j].ctl.dst;
                    candidate_low.data = stages[j].ctl.imm;
                    if (fault(3) && stages[j].ctl.imm == 32'h1234)
                        candidate_low.data = candidate_low.data ^ 32'h1;
                    candidate_low.stg = j[3:0];
                end else if (j == 1 && stages[j].ctl.op == CT_MOV_ADD) begin
                    candidate = 1'b1;
                    add_value = source_value(stages[j].ctl.src) + stages[j].ctl.imm;
                    if (fault(4) && source_value(stages[j].ctl.src)[31] &&
                        stages[j].ctl.imm == 32'h1)
                        add_value = add_value ^ 32'h1;
                    candidate_low.we = 1'b1;
                    candidate_low.dst = stages[j].ctl.dst;
                    candidate_low.data = add_value;
                    candidate_low.stg = j[3:0];
                end else if (j == 1 && stages[j].ctl.op == CT_MOV_CNTR) begin
                    candidate = 1'b1;
                    candidate_low.we = 1'b1;
                    candidate_low.dst = stages[j].ctl.dst;
                    candidate_low.data = cntr_i[31:0];
                    if (fault(7) && !pipe_i.step)
                        candidate_low.data = candidate_low.data ^ 32'h1;
                    candidate_low.stg = j[3:0];
                    candidate_high.we = 1'b1;
                    candidate_high.dst = stages[j].ctl.dst;
                    candidate_high.dst.idx = stages[j].ctl.dst.idx + 1'b1;
                    if (fault(6))
                        candidate_high.dst.idx = stages[j].ctl.dst.idx + 5'd2;
                    candidate_high.data = cntr_i[63:32];
                    if (fault(16))
                        candidate_high.data = candidate_high.data ^ 32'h1;
                    candidate_high.stg = j[3:0];
                end
            end
            if (candidate) begin
                writer_count = writer_count + 1;
                if (j < best_stage) begin
                    best_stage = j;
                    best_low = candidate_low;
                    best_high = candidate_high;
                end
            end
        end

        if (vx_i[0].we) begin
            writer_count = writer_count + 1;
            if (2 < best_stage) begin
                best_stage = 2;
                best_low = vx_i[0];
                best_high = vx_i[1];
            end
            if (fault(13) && vx_i[1].we)
                best_high.data = best_high.data ^ 32'h1;
        end
        wr_o = best_low;
        wrh_o = best_high;
        if (fault(5) && wr_o.we)
            wr_o.stg = 4'd0;
        if (fault(15) && wr_o.we)
            wr_o.stg = 4'd8;
        if (fault(11) && rst_n && pipe_i.step && wr_o.we)
            wr_o.data = wr_o.data ^ 32'h1;
        conflict_o = (pipe_i.step && writer_count > 1) || (unused_seq && 1'b0);
        if (fault(9) && !pipe_i.step)
            conflict_o = 1'b1;
        if (fault(18) && !pipe_i.step && pipe_i.seq == 0)
            conflict_o = 1'b1;
        if (fault(12) && pipe_i.step && wr_o.we && wr_o.stg == 3)
            wr_o.data = wr_o.data ^ 32'h1;
        if (fault(8) && writer_count > 1)
            wr_o = best_high;
        if (fault(11) && reset_d && rst_n)
            mova_o.we = 1'b1;
    end
endmodule
