// Synthesizable pin-level substitute for ct_rf_vec.
/* verilator lint_off UNUSEDSIGNAL */
module ct_rf_vec import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_vrd_t rd_i,
    input ct_vmov_ctl_t vmov_i,
    input ct_vwr_t [8:0] wr_i,
    output ct_vop_t op_o,
    output logic wb_conflict_o,
    output logic rd_conflict_o
);
    typedef logic [3:0][255:0] row_data_t;

    // Each aligned X pair or CM occupies a row. The four banks are
    // independent so sparse writes never need to read/modify a whole row.
    logic [255:0] lane0 [0:14];
    logic [255:0] lane1 [0:14];
    logic [255:0] lane2 [0:14];
    logic [255:0] lane3 [0:14];
    logic [127:0] q_q [0:3];

    ct_vrd_t rd_q [0:6];
    logic [6:0] valid_q;
    ct_vmov_ctl_t vmov_q [0:1];
    row_data_t move_data;

    // Bits 4:0 encode X rows 0..5, CM rows 6..14 and Q rows 16..19.
    function automatic logic [4:0] address(input ct_vsel_t s);
        case (s.file)
            CT_VF_X: return {2'b00, s.idx[3:1]};
            CT_VF_CM: return 5'd6 + {1'b0, s.idx};
            CT_VF_Q: return {3'b100, s.idx[1:0]};
            default: return 5'd31;
        endcase
    endfunction

    function automatic logic [3:0] lanes(input ct_vsel_t s);
        case (s.file)
            CT_VF_X: return s.idx[0] ? {s.mask[1:0], 2'b00} : s.mask;
            CT_VF_CM: return s.mask;
            CT_VF_Q: return {3'b000, s.mask[0]};
            default: return 4'b0000;
        endcase
    endfunction

    function automatic logic [2:0] group_for(input int p, input ct_vf_e bank);
        if (bank == CT_VF_Q) return 0;
        if (bank == CT_VF_CM) return p == 6 ? 3'd4 : 3'd5;
        if (p <= 2) return 1;
        if (p <= 4) return 2;
        return 3;
    endfunction

    // Distribute packed data using the original mask, before arbitration.
    // The source index is the count of selected lower-numbered lanes.
    function automatic row_data_t scatter(input row_data_t data, input logic [3:0] mask);
        row_data_t result;
        result[0] = data[0];
        result[1] = mask[0] ? data[1] : data[0];
        case (mask[1:0])
            0: result[2] = data[0];
            3: result[2] = data[2];
            default: result[2] = data[1];
        endcase
        case (mask[2:0])
            0: result[3] = data[0];
            1, 2, 4: result[3] = data[1];
            7: result[3] = data[3];
            default: result[3] = data[2];
        endcase
        return result;
    endfunction

    function automatic row_data_t gather(input row_data_t data, input logic [3:0] mask);
        row_data_t result;
        result = '0;
        for (int b = 3; b >= 0; b--)
            if (mask[b]) result = {result[2:0], data[b]};
        return result;
    endfunction

    ct_vwr_t [9:0] cand;
    logic [9:0][4:0] row;
    logic [9:0][3:0] target, survive, winner;
    logic [9:0][2:0] group_id;
    logic [9:0] cand_conflict;
    row_data_t payload [0:9];

`ifdef CT_RF_VEC_FAULT_BANK
    int unsigned selected_fault;
    logic reset_last;
    always_ff @(posedge clk) reset_last <= !rst_n;
    initial begin
        if (!$value$plusargs("fault=%d", selected_fault)) selected_fault = 0;
    end
`endif

    always_comb begin
        cand[8:0] = wr_i;
        cand[9].we = valid_q[1] && vmov_q[1].valid;
        cand[9].stg = 2;
        cand[9].sel = vmov_q[1].dst;
        cand[9].data = move_data;
        cand[9].byp = vmov_q[1].byp_dst;
`ifdef CT_RF_VEC_FAULT_BANK
        if (selected_fault == 22 && vmov_q[1].src.file == CT_VF_Q)
            cand[9].data[255:128] = move_data[0][127:0];
        if (selected_fault == 23 && vmov_q[1].dst.file == CT_VF_CM)
            cand[9].data = {move_data[2:0], move_data[3]};
`endif
        for (int p = 0; p < 10; p++) begin
            row[p] = address(cand[p].sel);
            target[p] = cand[p].we ? lanes(cand[p].sel) : '0;
            group_id[p] = group_for(p, cand[p].sel.file);
            payload[p] = scatter(cand[p].data, target[p]);
        end
        // A zero-mask winner can suppress a whole group. A discarded
        // zero-mask writer itself never contributes a conflict.
        survive = target;
        for (int p = 0; p < 10; p++)
            for (int j = 0; j < 10; j++)
                if (group_id[p] != 0 && group_id[p] == group_id[j] &&
                    cand[j].we && cand[j].stg < cand[p].stg)
                    survive[p] = '0;
        // Cross-group conflicts affect only the common physical lanes.
        // Do not commit either value on an undefined same-stage tie.
        winner = survive;
        for (int p = 0; p < 10; p++) begin
            for (int j = 0; j < 10; j++)
                if (p != j && row[p] == row[j] && cand[j].stg <= cand[p].stg)
                    winner[p] &= ~survive[j];
            cand_conflict[p] = target[p] != winner[p];
        end
    end

    function automatic logic [1023:0] read_full(input ct_vsel_t s, input logic forward);
        logic [4:0] r;
        row_data_t data;
        r = address(s);
        if (s.file == CT_VF_Q)
            return s.idx < 4 && s.mask[0] ? {896'b0, q_q[s.idx[1:0]]} : '0;
        if (r >= 15 || (s.file == CT_VF_X && s.idx >= 12)) return '0;
        data = {lane3[r[3:0]], lane2[r[3:0]], lane1[r[3:0]], lane0[r[3:0]]};
        if (forward && s.file == CT_VF_X)
            for (int p = 0; p < 10; p++)
                if (cand[p].byp && row[p] == r)
                    for (int b = 0; b < 4; b++)
                        if (winner[p][b]) data[b] = payload[p][b];
        return gather(data, lanes(s));
    endfunction

    always_comb begin
        op_o = '0;
        if (valid_q[0]) begin
            if (rd_q[0].rs_en) op_o.rs = read_full(rd_q[0].rs, 0);
            op_o.mva = read_full(rd_q[0].mva, rd_q[0].mva_byp);
            op_o.mvb = 512'(read_full(rd_q[0].mvb, rd_q[0].mvb_byp));
            op_o.vca = read_full(rd_q[0].vca, 0);
            op_o.vcb = 512'(read_full(rd_q[0].vcb, 0));
            op_o.vcq = q_q[rd_q[0].vcq];
        end
        if (valid_q[1]) op_o.rq = q_q[rd_q[1].rq];
        if (valid_q[2]) begin
            op_o.ac1 = read_full(rd_q[2].ac1, 0);
            op_o.ac2 = read_full(rd_q[2].ac2, 0);
        end
        rd_conflict_o = valid_q[6] && rd_q[6].ru_en && valid_q[0] &&
                        rd_q[0].rs_en && rd_q[0].rs.file == CT_VF_X;
        if (valid_q[6] && rd_q[6].ru_en)
            op_o.ru = rd_conflict_o ? op_o.rs[255:0] : 256'(read_full(rd_q[6].ru, 0));
        wb_conflict_o = pipe_i.step && |cand_conflict;
`ifdef CT_RF_VEC_FAULT_BANK
        case (selected_fault)
            1: if (valid_q[6] && rd_q[6].ru_en && !rd_conflict_o)
                op_o.ru = 256'(read_full(rd_q[6].rs, 1'b0));
            2: if (valid_q[1]) op_o.rq = q_q[rd_q[1].rq ^ 2'd1];
            3: if (valid_q[0]) op_o.mvb = 512'(read_full(rd_q[0].mva, 1'b0));
            4: if (valid_q[0]) op_o.vca = read_full(rd_q[0].vcb, 1'b0);
            5: if (valid_q[0]) op_o.vcb = 512'(read_full(rd_q[0].vca, 1'b0));
            6: if (valid_q[0]) op_o.vcq = q_q[rd_q[0].vcq ^ 2'd2];
            7: if (valid_q[2]) op_o.ac1 = read_full(rd_q[1].ac1, 1'b0);
            8: if (valid_q[2]) op_o.ac2 = read_full(rd_q[3].ac2, 1'b0);
            9: if (valid_q[0] && rd_q[0].mva_byp)
                op_o.mva = read_full(rd_q[0].mva, 1'b0);
            10: if (valid_q[0] && rd_q[0].vca.mask == 5)
                op_o.vca[511:0] = {op_o.vca[255:0], op_o.vca[511:256]};
            11: if (valid_q[0] && rd_q[0].rs.file == 1)
                op_o.rs[255:128] = op_o.rs[127:0];
            12: if (valid_q[0] && rd_q[0].mvb_byp && !pipe_i.step)
                op_o.mvb = 512'(read_full(rd_q[0].mvb, 1'b0));
            13: if (pipe_i.step && cand_conflict[0]) wb_conflict_o = 0;
            14: if (!pipe_i.step && cand_conflict[3]) wb_conflict_o = 1;
            15: if (valid_q[0] && !rd_q[0].rs_en && valid_q[6] && rd_q[6].ru_en)
                rd_conflict_o = rd_q[0].rs.file == 0;
            16: if (valid_q[6] && !rd_q[6].ru_en && valid_q[0] && rd_q[0].rs_en)
                rd_conflict_o = rd_q[0].rs.file == 0;
            17: if (rd_conflict_o) rd_conflict_o = 0;
            18: if (valid_q[6] && rd_q[6].ru_en && valid_q[0] && rd_q[0].rs_en &&
                    rd_q[0].rs.file == 2) rd_conflict_o = 1;
            19: if (!pipe_i.step && valid_q[2]) op_o.ac2 = read_full(rd_i.ac2, 1'b0);
            20: if (!pipe_i.step && valid_q[0]) op_o.vcq = q_q[rd_i.vcq];
            21: if (reset_last && rst_n) rd_conflict_o = 1;
            24: if (valid_q[6] && rd_q[6].ru_en && !rd_conflict_o && wr_i[0].we &&
                    wr_i[0].sel == rd_q[6].ru) op_o.ru = wr_i[0].data[255:0];
            26: if (valid_q[0] && !rd_q[0].rs_en)
                op_o.mva = read_full(rd_q[0].rs, 1'b0);
            default: begin end
        endcase
`endif
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            valid_q <= '0;
`ifdef CT_RF_VEC_FAULT_BANK
            if (selected_fault == 30) lane0[0] <= 0;
`endif
        end else if (pipe_i.step) begin
            valid_q <= {valid_q[5:0], pipe_i.iss};
            for (int i = 6; i > 0; i--) rd_q[i] <= rd_q[i-1];
            if (pipe_i.iss) begin
                rd_q[0] <= rd_i;
                vmov_q[0] <= vmov_i;
            end
            vmov_q[1] <= vmov_q[0];
            if (valid_q[0] && vmov_q[0].valid)
                move_data <= read_full(vmov_q[0].src, vmov_q[0].byp_src);

            for (int p = 0; p < 10; p++) begin
`ifdef CT_RF_VEC_FAULT_BANK
                // These overrides affect only external writes, before VMOV.
                if (p == 9) begin
                    if (selected_fault == 27 && wr_i[1].we && wr_i[1].sel.file == CT_VF_CM)
                        lane2[row[1][3:0]] <= lane2[row[1][3:0]];
                    if (selected_fault == 28 && cand_conflict[0] && wr_i[2].we &&
                        wr_i[2].sel.mask == 0 && wr_i[0].sel.mask == 1) begin
                        if (wr_i[0].sel.idx[0]) lane2[{1'b0, wr_i[0].sel.idx[3:1]}] <= wr_i[0].data[255:0];
                        else lane0[{1'b0, wr_i[0].sel.idx[3:1]}] <= wr_i[0].data[255:0];
                    end
                    if (selected_fault == 29 && cand_conflict[3] && |winner[3] &&
                        wr_i[3].sel.mask == 3) begin
                        if (wr_i[3].sel.idx[0]) lane3[row[3][3:0]] <= lane3[row[3][3:0]];
                        else lane1[row[3][3:0]] <= lane1[row[3][3:0]];
                    end
                end
`endif
                if (row[p][4]) begin
                    if (winner[p][0]) q_q[row[p][1:0]] <= payload[p][0][127:0];
                end else begin
                    if (winner[p][0]) lane0[row[p][3:0]] <= payload[p][0];
                    if (winner[p][1]) lane1[row[p][3:0]] <= payload[p][1];
                    if (winner[p][2]) lane2[row[p][3:0]] <= payload[p][2];
                    if (winner[p][3]) lane3[row[p][3:0]] <= payload[p][3];
                end
            end
`ifdef CT_RF_VEC_FAULT_BANK
            if (selected_fault == 25 && vmov_i.valid && !pipe_i.iss &&
                vmov_i.src.file == CT_VF_X && vmov_i.src.mask == 1 &&
                vmov_i.src.idx < 12 && vmov_i.dst == 10'h001)
                lane0[0] <= 256'(read_full(vmov_i.src, 0));
`endif
        end
`ifdef CT_RF_VEC_FAULT_BANK
        else if (selected_fault == 31 && wr_i[0].we && wr_i[0].sel.file == CT_VF_X &&
                 wr_i[0].sel.mask == 1) begin
            if (wr_i[0].sel.idx[0]) lane2[row[0][3:0]] <= wr_i[0].data[255:0];
            else lane0[row[0][3:0]] <= wr_i[0].data[255:0];
        end
`endif
    end
endmodule
/* verilator lint_on UNUSEDSIGNAL */
