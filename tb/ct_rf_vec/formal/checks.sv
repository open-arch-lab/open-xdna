/* verilator lint_off IMPORTSTAR */
import ct_pkg::*;
import ct_rf_vec_formal_pkg::*;

module ct_rf_vec_checks (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_vrd_t rd_i,
    input ct_vmov_ctl_t vmov_i,
    input ct_vwr_t [8:0] wr_i,
    input ct_vop_t op_o,
    input logic wb_conflict_o,
    input logic rd_conflict_o
);
    logic defined, prev_rst_q;
    ct_vsel_t rs_e1_q;
    logic rs_valid_q;
    logic [7:1] ru_valid_q;

    oxd_formal_reset_history reset_history (.clk(clk), .rst_n(rst_n), .defined_o(defined));

    // Uninitialized, time-invariant physical coordinates.
    logic [3:0] x_target_reg_q, cm_target_reg_q;
    logic x_target_slice_q;
    logic [1:0] cm_target_slice_q;
    // A free, stable bit set is equivalent to checking every possible bit.
    // It may select multiple lanes; no input or lane value is constrained.
    logic [255:0] x_target_bit_q, cm_target_bit_q;
    logic [1:0] q_target_reg_q;
    logic [127:0] q_target_bit_q;

    always_ff @(posedge clk) begin
        x_target_reg_q <= x_target_reg_q;
        x_target_slice_q <= x_target_slice_q;
        x_target_bit_q <= x_target_bit_q;
        q_target_reg_q <= q_target_reg_q;
        q_target_bit_q <= q_target_bit_q;
        cm_target_reg_q <= cm_target_reg_q;
        cm_target_slice_q <= cm_target_slice_q;
        cm_target_bit_q <= cm_target_bit_q;
        RFV_TARGET_X_RANGE: assume (x_target_reg_q < 12);
        RFV_TARGET_CM_RANGE: assume (cm_target_reg_q < 9);
    end

    function automatic logic x_hit(input ct_vsel_t s);
        if (s.file != CT_VF_X) return 1'b0;
        return (s.idx == x_target_reg_q && s.mask[{1'b0, x_target_slice_q}]) ||
               (s.idx + 1 == x_target_reg_q && s.mask[{1'b1, x_target_slice_q}]);
    endfunction

    function automatic logic q_hit(input ct_vsel_t s);
        return s.file == CT_VF_Q && s.idx == {2'b0, q_target_reg_q} && s.mask[0];
    endfunction

    function automatic logic cm_hit(input ct_vsel_t s);
        return s.file == CT_VF_CM && s.idx == cm_target_reg_q && s.mask[cm_target_slice_q];
    endfunction

    function automatic logic [9:0] x_position(input ct_vsel_t s);
        return {rank_before(s.mask, {s.idx != x_target_reg_q, x_target_slice_q}), 8'b0};
    endfunction

    function automatic logic [9:0] cm_position(input ct_vsel_t s);
        return {rank_before(s.mask, cm_target_slice_q), 8'b0};
    endfunction

    // E1 samples the source before the edge. E2 is a normal tenth writer.
    ct_vmov_ctl_t mov_e1_q;
    ct_vwr_t mov_e2_q;
    ct_vwr_t [9:0] write_bus;
    assign write_bus = {mov_e2_q, wr_i};

    // The row coordinate is independent of the packed transfer position.
    // X uses adjacent even/odd pairs; CM occupies one row per register.
    function automatic logic [3:0] row(input ct_vsel_t s);
        if (s.file == CT_VF_X) return {1'b0, s.idx[3:1]};
        return s.idx + 4'd6;
    endfunction

    function automatic logic [3:0] physical_mask(input ct_vsel_t s);
        if (s.file == CT_VF_X && s.idx[0]) return {s.mask[1:0], 2'b0};
        return s.mask;
    endfunction

    logic wr_legal, drop, wb_undefined;
    logic [9:0] group_ok;
    logic [9:0][3:0] active, win, tie;
    always_comb begin
        wr_legal = 1'b1;
        for (int n = 0; n < 9; n++)
            wr_legal &= selector_write_legal(n, wr_i[n]);

        // A zero mask can eliminate another group member, but losing an
        // empty write does not contribute a discarded physical slice.
        drop = 1'b0;
        wb_undefined = 1'b0;
        for (int n = 0; n < 10; n++) begin
            group_ok[n] = write_bus[n].we;
            for (int m = 0; m < 10; m++) begin
                if (write_bus[m].we && write_bus[m].stg < write_bus[n].stg &&
                    group_for(n, write_bus[n].sel.file) >= 0 &&
                    group_for(m, write_bus[m].sel.file) == group_for(n, write_bus[n].sel.file))
                    group_ok[n] = 1'b0;
            end
            active[n] = group_ok[n] ? physical_mask(write_bus[n].sel) : '0;
            if (write_bus[n].we && !group_ok[n] && |write_bus[n].sel.mask) drop = 1'b1;
        end
        // Resolve each row by subtracting the union of strictly younger
        // active slices. A same-age intersection only affects knownness.
        for (int n = 0; n < 10; n++) begin
            logic [3:0] younger;
            younger = '0;
            tie[n] = '0;
            for (int m = 0; m < 10; m++) begin
                if (n != m && write_bus[n].sel.file == write_bus[m].sel.file &&
                    row(write_bus[n].sel) == row(write_bus[m].sel)) begin
                    if (write_bus[m].stg < write_bus[n].stg) younger |= active[m];
                    if (write_bus[m].stg == write_bus[n].stg) tie[n] |= active[m];
                end
            end
            win[n] = active[n] & ~younger;
            drop |= |(active[n] & younger);
            wb_undefined |= |(active[n] & tie[n]);
        end
    end

    // A move can copy a different register on each step of an arbitrary
    // chain. Keep the physical source history as well as the watched target.
    // Half-slices are the smallest independently defined units: Q supplies
    // its low 128 bits and always supplies known zeros above them.
    typedef logic [3:0][255:0] data_row_t;
    typedef logic [3:0][1:0] known_row_t;
    typedef struct packed {
        data_row_t data;
        known_row_t known;
    } image_t;
    data_row_t history [0:14];
    logic [127:0] q_history [0:3];
    known_row_t valid_history [0:14];
    logic [3:0] q_known;
    known_row_t mov_known_q;
    image_t [9:0] updates;

    always_comb begin
        for (int n = 0; n < 10; n++) begin
            for (int k = 0; k < 4; k++) begin
                logic [1:0] pos;
                pos = rank_before(physical_mask(write_bus[n].sel), k[1:0]);
                updates[n].data[k] = write_bus[n].data[{pos,8'b0} +: 256];
                updates[n].known[k] = tie[n][k] ? '0 : (n == 9 ? mov_known_q[pos] : 2'b11);
            end
        end
    end

    // RFV_BYP is independent of step. A tied forwarding winner makes
    // only that forwarded slice unknown. Losing writers never forward.
    function automatic image_t source_row(input ct_vsel_t s, input logic bypass);
        image_t result;
        result.data = history[row(s)];
        result.known = valid_history[row(s)];
        if (s.file == CT_VF_Q) begin
            result.data = '0;
            result.data[0][127:0] = q_history[s.idx[1:0]];
            result.known = '1;
            result.known[0][0] = q_known[s.idx[1:0]];
        end else if (bypass && s.file == CT_VF_X) begin
            for (int n = 0; n < 10; n++) begin
                if (write_bus[n].byp && write_bus[n].sel.file == CT_VF_X &&
                    row(write_bus[n].sel) == row(s)) begin
                    for (int k = 0; k < 4; k++) begin
                        if (win[n][k]) begin
                            result.data[k] = updates[n].data[k];
                            result.known[k] = updates[n].known[k];
                        end
                    end
                end
            end
        end
        return result;
    endfunction

    image_t transfer;
    always_comb begin
        image_t src;
        logic [3:0] mask;
        src = source_row(mov_e1_q.src, mov_e1_q.byp_src);
        mask = physical_mask(mov_e1_q.src);
        transfer = '0;
        if (mov_e1_q.src.file == CT_VF_Q) transfer.known = '1;
        for (int k = 0; k < 4; k++) begin
            if (mask[k]) begin
                transfer.data[rank_before(mask, k[1:0])] = src.data[k];
                transfer.known[rank_before(mask, k[1:0])] = src.known[k];
            end
        end
    end

    always_ff @(posedge clk) begin
        if (!defined) begin
            for (int r = 0; r < 15; r++) valid_history[r] <= '0;
            q_known <= '0;
        end else if (rst_n && pipe_i.step) begin
            for (int n = 0; n < 10; n++) begin
                if (write_bus[n].sel.file == CT_VF_Q) begin
                    if (win[n][0]) begin
                        q_history[write_bus[n].sel.idx[1:0]] <= updates[n].data[0][127:0];
                        q_known[write_bus[n].sel.idx[1:0]] <= updates[n].known[0][0];
                    end
                end else begin
                    for (int k = 0; k < 4; k++) begin
                        if (win[n][k]) begin
                            history[row(write_bus[n].sel)][k] <= updates[n].data[k];
                            valid_history[row(write_bus[n].sel)][k] <= updates[n].known[k];
                        end
                    end
                end
            end
        end
    end

    ct_vsel_t mva_e1_q;
    logic mva_valid_q, mva_byp_q;
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            rs_valid_q <= 1'b0;
            ru_valid_q <= '0;
            mva_valid_q <= 1'b0;
            mov_e1_q.valid <= 1'b0;
            mov_e2_q.we <= 1'b0;
        end else if (pipe_i.step) begin
            rs_valid_q <= pipe_i.iss && rd_i.rs_en;
            if (pipe_i.iss && rd_i.rs_en) rs_e1_q <= rd_i.rs;
            ru_valid_q <= {ru_valid_q[6:1], pipe_i.iss && rd_i.ru_en};
            mva_valid_q <= pipe_i.iss && rd_i.mva.file == CT_VF_X && selector_legal(rd_i.mva);
            mva_byp_q <= rd_i.mva_byp;
            mva_e1_q <= rd_i.mva;
            mov_e1_q <= pipe_i.iss ? vmov_i : ct_vmov_ctl_t'('0);
            mov_e2_q.we <= mov_e1_q.valid;
            mov_e2_q.stg <= 4'd2;
            mov_e2_q.byp <= mov_e1_q.byp_dst;
            mov_e2_q.sel <= mov_e1_q.dst;
            mov_e2_q.data <= transfer.data;
            mov_known_q <= transfer.known;
        end
        prev_rst_q <= rst_n;
    end

    // PIPE_RBW uses the pre-edge image. The only same-cycle data path
    // observed here is the final, per-slice forwarding mux for mva.
    wire [1:0] x_lane = {x_target_reg_q[0], x_target_slice_q};
    wire [3:0] x_row = {1'b0, x_target_reg_q[3:1]};
    wire [3:0] cm_row = 4'd6 + cm_target_reg_q;
    wire [255:0] old_x = history[x_row][x_lane];
    wire [255:0] old_cm = history[cm_row][cm_target_slice_q];
    wire [127:0] old_q = q_history[q_target_reg_q];
    wire [255:0] observed_x = op_o.rs[x_position(rs_e1_q) +: 256];
    wire [255:0] observed_cm = op_o.rs[cm_position(rs_e1_q) +: 256];
    wire [255:0] observed_mva = op_o.mva[x_position(mva_e1_q) +: 256];
    wire compare_x = defined && rs_valid_q && x_hit(rs_e1_q);
    wire compare_q = defined && rs_valid_q && q_hit(rs_e1_q) && q_known[q_target_reg_q];
    wire compare_cm = defined && rs_valid_q && cm_hit(rs_e1_q);
    wire compare_mva = defined && mva_valid_q && x_hit(mva_e1_q) && wr_legal;
    image_t mva_source;
    always_comb mva_source = source_row(mva_e1_q, mva_byp_q);

    for (genvar k = 0; k < 256; k++) begin : lane
        localparam int HALF = k / 128;
        always_ff @(posedge clk) begin
            if (compare_x && x_target_bit_q[k] && valid_history[x_row][x_lane][HALF])
                RFV_RD_RS: assert (observed_x[k] == old_x[k]);
            if (compare_cm && cm_target_bit_q[k] && valid_history[cm_row][cm_target_slice_q][HALF])
                RFV_RD_RS_CM: assert (observed_cm[k] == old_cm[k]);
            if (compare_mva && x_target_bit_q[k] && mva_source.known[x_lane][HALF])
                RFV_BYP: assert (observed_mva[k] == mva_source.data[x_lane][k]);
        end
    end
    for (genvar k = 0; k < 128; k++) begin : mask_bit
        always_ff @(posedge clk) begin
            if (compare_q && q_target_bit_q[k])
                RFV_RD_RS_Q: assert (op_o.rs[k] == old_q[k]);
        end
    end

    always_ff @(posedge clk) begin
        if (defined) begin
            if (rst_n) begin
                RFV_ENV_WR: assume (wr_legal);
                PIPE_ENV_STEP: assume (!pipe_i.iss || pipe_i.step);
                if (pipe_i.iss && rd_i.rs_en)
                    PIPE_ENV_CTL: assume (selector_legal(rd_i.rs));
                if (pipe_i.iss && vmov_i.valid)
                    RFV_ENV_VMOV: assume (selector_legal(vmov_i.src) && selector_legal(vmov_i.dst));
            end
            if (!prev_rst_q) begin
                RFV_RST: assert (!rd_conflict_o);
            end else begin
                RFV_RD_SHARE: assert (rd_conflict_o ==
                                      (ru_valid_q[7] && rs_valid_q && rs_e1_q.file == CT_VF_X));
            end
            if (wr_legal && (!pipe_i.iss || pipe_i.step) && (!wb_undefined || !pipe_i.step))
                RFV_WB_CONFLICT: assert (wb_conflict_o == (pipe_i.step && drop));
        end
    end
endmodule

bind ct_rf_vec ct_rf_vec_checks checks (.*);
/* verilator lint_on IMPORTSTAR */
