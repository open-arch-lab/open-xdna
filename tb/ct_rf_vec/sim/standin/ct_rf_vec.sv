/* verilator lint_off WIDTH */
/* verilator lint_off BLKSEQ */
/* verilator lint_off MULTIDRIVEN */
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off LATCH */
/* Synthesizable pin-level substitute for ct_rf_vec. */
/* verilator lint_off IMPORTSTAR */
import ct_pkg::*;
/* verilator lint_on IMPORTSTAR */

module ct_rf_vec (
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
    logic [255:0] x_q [0:11][0:1];
    logic [127:0] q_q [0:3];
    logic [255:0] cm_q [0:8][0:3];
    ct_vrd_t rd_q [0:8];
    ct_vmov_ctl_t vmov_q [0:8];
    logic [1023:0] vmov_data_q [0:8];
    logic valid_q [0:8];

    logic cand_valid [0:9];
    logic cand_keep [0:9];
    logic cand_group_keep [0:9];
    logic cand_conflict [0:9];
    logic [3:0] cand_stage [0:9];
    logic [9:0] cand_sel [0:9];
    logic [1023:0] cand_data [0:9];
    logic cand_byp [0:9];
    logic target_x [0:9][0:11][0:1];
    logic target_keep_x [0:9][0:11][0:1];
    logic target_q [0:9][0:3];
    logic target_keep_q [0:9][0:3];
    logic target_cm [0:9][0:8][0:3];
    logic target_keep_cm [0:9][0:8][0:3];
    logic [1:0] cand_file [0:9];
    logic bypass_x [0:11][0:1];
    logic [255:0] bypass_x_data [0:11][0:1];
    logic bypass_q [0:3];
    logic [127:0] bypass_q_data [0:3];
    logic bypass_cm [0:8][0:3];
    logic [255:0] bypass_cm_data [0:8][0:3];

    function automatic [1:0] sel_file(input logic [9:0] value);
        sel_file = value[9:8];
    endfunction
    function automatic [3:0] sel_index(input logic [9:0] value);
        sel_index = value[7:4];
    endfunction
    function automatic [3:0] sel_mask(input logic [9:0] value);
        sel_mask = value[3:0];
    endfunction

    function automatic integer group_for(input integer index, input logic [1:0] file);
        begin
            group_for = -1;
            if (file == 0 && index == 9) group_for = 3;
            else if (file == 2 && index == 9) group_for = 2;
            else if (file == 0 && index <= 2) group_for = 0;
            else if (file == 0 && index >= 3 && index <= 4) group_for = 1;
            else if (file == 0 && index == 5) group_for = 3;
            else if (file == 2 && (index == 0 || index == 1 || index == 7 || index == 8)) group_for = 2;
            else if (file == 2 && index == 6) group_for = 4;
        end
    endfunction

    function automatic [1023:0] read_full(input logic [9:0] sel,
                                          input logic use_bypass);
        logic [1023:0] result;
        integer b;
        integer index;
        integer slice;
        integer offset;
        begin
            result = '0;
            offset = 0;
            if (sel_file(sel) == 0) begin
                for (b = 0; b < 4; b = b + 1) begin
                    if (sel_mask(sel)[b]) begin
                        index = sel_index(sel) + b / 2;
                        slice = b % 2;
                        if (index < 12) begin
                            result[offset +: 256] = use_bypass && bypass_x[index][slice] ? bypass_x_data[index][slice] : x_q[index][slice];
                            offset = offset + 256;
                        end
                    end
                end
            end else if (sel_file(sel) == 1) begin
                if (sel_index(sel) < 4 && sel_mask(sel)[0]) begin
                    result[127:0] = use_bypass && bypass_q[sel_index(sel)] ? bypass_q_data[sel_index(sel)] : q_q[sel_index(sel)];
                end
            end else if (sel_file(sel) == 2) begin
                for (b = 0; b < 4; b = b + 1) begin
                    if (sel_mask(sel)[b] && sel_index(sel) < 9) begin
                        result[offset +: 256] = use_bypass && bypass_cm[sel_index(sel)][b] ? bypass_cm_data[sel_index(sel)][b] : cm_q[sel_index(sel)][b];
                        offset = offset + 256;
                    end
                end
            end
            read_full = result;
        end
    endfunction

    integer i;
    integer j;
    integer k;
    integer b;
    integer index;
    integer slice;
    integer offset;
    integer group_i;
    integer group_j;
`ifdef CT_RF_VEC_FAULT_BANK
    int unsigned selected_fault;
    logic reset_last;
    always_ff @(posedge clk) reset_last <= !rst_n;
    initial begin
        if (!$value$plusargs("fault=%d", selected_fault)) selected_fault = 0;
    end
`endif
    always_comb begin
        for (i = 0; i < 10; i = i + 1) begin
            cand_valid[i] = 1'b0;
            cand_keep[i] = 1'b0;
            cand_group_keep[i] = 1'b0;
            cand_conflict[i] = 1'b0;
            cand_stage[i] = '0;
            cand_sel[i] = '0;
            cand_data[i] = '0;
            cand_byp[i] = 1'b0;
            cand_file[i] = 0;
            for (index = 0; index < 12; index = index + 1)
                for (slice = 0; slice < 2; slice = slice + 1)
                    begin
                        target_x[i][index][slice] = 1'b0;
                        target_keep_x[i][index][slice] = 1'b0;
                    end
            for (index = 0; index < 4; index = index + 1)
                begin
                    target_q[i][index] = 1'b0;
                    target_keep_q[i][index] = 1'b0;
                end
            for (index = 0; index < 9; index = index + 1)
                for (slice = 0; slice < 4; slice = slice + 1)
                    begin
                        target_cm[i][index][slice] = 1'b0;
                        target_keep_cm[i][index][slice] = 1'b0;
                    end
        end
        for (i = 0; i < 9; i = i + 1) begin
            cand_valid[i] = wr_i[i].we;
            cand_stage[i] = wr_i[i].stg;
            cand_sel[i] = wr_i[i].sel;
            cand_data[i] = wr_i[i].data;
            cand_byp[i] = wr_i[i].byp;
            cand_file[i] = sel_file(wr_i[i].sel);
            if (cand_file[i] == 0) begin
                for (b = 0; b < 4; b = b + 1)
                    if (sel_mask(wr_i[i].sel)[b] && sel_index(wr_i[i].sel) + b / 2 < 12)
                        begin
                            target_x[i][sel_index(wr_i[i].sel) + b / 2][b % 2] = 1'b1;
                            target_keep_x[i][sel_index(wr_i[i].sel) + b / 2][b % 2] = 1'b1;
                        end
            end else if (cand_file[i] == 1) begin
                if (sel_index(wr_i[i].sel) < 4 && sel_mask(wr_i[i].sel)[0])
                    begin
                        target_q[i][sel_index(wr_i[i].sel)] = 1'b1;
                        target_keep_q[i][sel_index(wr_i[i].sel)] = 1'b1;
                    end
            end else if (cand_file[i] == 2) begin
                for (b = 0; b < 4; b = b + 1)
                    if (sel_mask(wr_i[i].sel)[b] && sel_index(wr_i[i].sel) < 9)
                        begin
                            target_cm[i][sel_index(wr_i[i].sel)][b] = 1'b1;
                            target_keep_cm[i][sel_index(wr_i[i].sel)][b] = 1'b1;
                        end
            end
        end
        cand_valid[9] = valid_q[1] && vmov_q[1].valid;
        cand_stage[9] = 4'd2;
        cand_sel[9] = vmov_q[1].dst;
        cand_data[9] = vmov_data_q[1];
`ifdef CT_RF_VEC_FAULT_BANK
        if (selected_fault == 22 && vmov_q[1].src.file == CT_VF_Q)
            cand_data[9][255:128] = vmov_data_q[1][127:0];
        if (selected_fault == 23 && vmov_q[1].dst.file == CT_VF_CM)
            cand_data[9] = {vmov_data_q[1][767:0], vmov_data_q[1][1023:768]};
`endif
        cand_byp[9] = vmov_q[1].byp_dst;
        cand_file[9] = sel_file(vmov_q[1].dst);
        if (cand_file[9] == 0) begin
            for (b = 0; b < 4; b = b + 1)
                if (sel_mask(cand_sel[9])[b] && sel_index(cand_sel[9]) + b / 2 < 12)
                    begin
                        target_x[9][sel_index(cand_sel[9]) + b / 2][b % 2] = 1'b1;
                        target_keep_x[9][sel_index(cand_sel[9]) + b / 2][b % 2] = 1'b1;
                    end
        end else if (cand_file[9] == 1) begin
            if (sel_index(cand_sel[9]) < 4 && sel_mask(cand_sel[9])[0])
                begin
                    target_q[9][sel_index(cand_sel[9])] = 1'b1;
                    target_keep_q[9][sel_index(cand_sel[9])] = 1'b1;
                end
        end else if (cand_file[9] == 2) begin
            for (b = 0; b < 4; b = b + 1)
                if (sel_mask(cand_sel[9])[b] && sel_index(cand_sel[9]) < 9)
                    begin
                        target_cm[9][sel_index(cand_sel[9])][b] = 1'b1;
                        target_keep_cm[9][sel_index(cand_sel[9])][b] = 1'b1;
                    end
        end
        for (i = 0; i < 10; i = i + 1)
            cand_group_keep[i] = cand_valid[i];
        for (i = 0; i < 10; i = i + 1)
            for (j = 0; j < 10; j = j + 1)
                if (cand_valid[i] && cand_valid[j] && i != j) begin
                    group_i = group_for(i, cand_file[i]);
                    group_j = group_for(j, cand_file[j]);
                    if (group_i >= 0 && group_i == group_j &&
                        cand_stage[j] < cand_stage[i]) begin
                        cand_group_keep[i] = 1'b0;
                        cand_conflict[i] = |sel_mask(cand_sel[i]);
                    end
                end
        for (i = 0; i < 10; i = i + 1)
            for (j = 0; j < 10; j = j + 1)
                if (cand_group_keep[i] && cand_group_keep[j] && i != j &&
                    cand_stage[j] < cand_stage[i]) begin
                    for (index = 0; index < 12; index = index + 1)
                        for (slice = 0; slice < 2; slice = slice + 1)
                            if (target_x[i][index][slice] && target_x[j][index][slice]) begin
                                target_keep_x[i][index][slice] = 1'b0;
                                cand_conflict[i] = 1'b1;
                            end
                    for (index = 0; index < 4; index = index + 1)
                        if (target_q[i][index] && target_q[j][index]) begin
                            target_keep_q[i][index] = 1'b0;
                            cand_conflict[i] = 1'b1;
                        end
                    for (index = 0; index < 9; index = index + 1)
                        for (slice = 0; slice < 4; slice = slice + 1)
                            if (target_cm[i][index][slice] && target_cm[j][index][slice]) begin
                                target_keep_cm[i][index][slice] = 1'b0;
                                cand_conflict[i] = 1'b1;
                            end
                end
        for (i = 0; i < 10; i = i + 1)
            for (j = i + 1; j < 10; j = j + 1)
                if (cand_group_keep[i] && cand_group_keep[j] &&
                    cand_stage[i] == cand_stage[j]) begin
                    for (index = 0; index < 12; index = index + 1)
                        for (slice = 0; slice < 2; slice = slice + 1)
                            if (target_x[i][index][slice] && target_x[j][index][slice]) begin
                                target_keep_x[i][index][slice] = 1'b0;
                                target_keep_x[j][index][slice] = 1'b0;
                                cand_conflict[i] = 1'b1;
                                cand_conflict[j] = 1'b1;
                            end
                    for (index = 0; index < 4; index = index + 1)
                        if (target_q[i][index] && target_q[j][index]) begin
                            target_keep_q[i][index] = 1'b0;
                            target_keep_q[j][index] = 1'b0;
                            cand_conflict[i] = 1'b1;
                            cand_conflict[j] = 1'b1;
                        end
                    for (index = 0; index < 9; index = index + 1)
                        for (slice = 0; slice < 4; slice = slice + 1)
                            if (target_cm[i][index][slice] && target_cm[j][index][slice]) begin
                                target_keep_cm[i][index][slice] = 1'b0;
                                target_keep_cm[j][index][slice] = 1'b0;
                                cand_conflict[i] = 1'b1;
                                cand_conflict[j] = 1'b1;
                            end
                end
        for (i = 0; i < 10; i = i + 1) begin
            cand_keep[i] = 1'b0;
            if (cand_group_keep[i]) begin
                for (index = 0; index < 12; index = index + 1)
                    for (slice = 0; slice < 2; slice = slice + 1)
                        if (target_x[i][index][slice] && target_keep_x[i][index][slice])
                            cand_keep[i] = 1'b1;
                for (index = 0; index < 4; index = index + 1)
                    if (target_q[i][index] && target_keep_q[i][index])
                        cand_keep[i] = 1'b1;
                for (index = 0; index < 9; index = index + 1)
                    for (slice = 0; slice < 4; slice = slice + 1)
                        if (target_cm[i][index][slice] && target_keep_cm[i][index][slice])
                            cand_keep[i] = 1'b1;
            end
        end
        for (index = 0; index < 12; index = index + 1)
            for (slice = 0; slice < 2; slice = slice + 1) begin
                bypass_x[index][slice] = 1'b0;
                bypass_x_data[index][slice] = '0;
            end
        for (index = 0; index < 4; index = index + 1) begin
            bypass_q[index] = 1'b0;
            bypass_q_data[index] = '0;
        end
        for (index = 0; index < 9; index = index + 1)
            for (slice = 0; slice < 4; slice = slice + 1) begin
                bypass_cm[index][slice] = 1'b0;
                bypass_cm_data[index][slice] = '0;
            end
        for (i = 0; i < 10; i = i + 1)
            if (cand_valid[i] && cand_keep[i] && cand_byp[i] && cand_file[i] == 0) begin
                offset = 0;
                for (b = 0; b < 4; b = b + 1)
                    if (sel_mask(cand_sel[i])[b]) begin
                        if (cand_file[i] == 0) begin
                            index = sel_index(cand_sel[i]) + b / 2;
                            slice = b % 2;
                            if (index < 12 && target_keep_x[i][index][slice]) begin
                                bypass_x[index][slice] = 1'b1;
                                bypass_x_data[index][slice] = cand_data[i][offset +: 256];
                            end
                            offset = offset + 256;
                        end else if (cand_file[i] == 1) begin
                            if (sel_index(cand_sel[i]) < 4 && target_keep_q[i][sel_index(cand_sel[i])]) begin
                                bypass_q[sel_index(cand_sel[i])] = 1'b1;
                                bypass_q_data[sel_index(cand_sel[i])] = cand_data[i][127:0];
                            end
                            offset = offset + 128;
                        end else if (cand_file[i] == 2) begin
                            index = sel_index(cand_sel[i]);
                            if (index < 9 && target_keep_cm[i][index][b]) begin
                                bypass_cm[index][b] = 1'b1;
                                bypass_cm_data[index][b] = cand_data[i][offset +: 256];
                            end
                            offset = offset + 256;
                        end
                    end
            end
        op_o = '0;
        if (valid_q[0] && rd_q[0].rs_en) op_o[6655:5632] = read_full(rd_q[0].rs, 1'b0);
        if (valid_q[6] && rd_q[6].ru_en) op_o[5631:5376] = read_full(rd_q[6].ru, 1'b0);
        if (valid_q[1]) op_o[5375:5248] = read_full({2'b01, 2'b00, rd_q[1].rq, 4'b0001}, 1'b0);
        if (valid_q[0]) begin
            op_o[5247:4224] = read_full(rd_q[0].mva, rd_q[0].mva_byp);
            op_o[4223:3712] = read_full(rd_q[0].mvb, rd_q[0].mvb_byp);
            op_o[3711:2688] = read_full(rd_q[0].vca, 1'b0);
            op_o[2687:2176] = read_full(rd_q[0].vcb, 1'b0);
            op_o[2175:2048] = read_full({2'b01, 2'b00, rd_q[0].vcq, 4'b0001}, 1'b0);
        end
        if (valid_q[2]) begin
            op_o[2047:1024] = read_full(rd_q[2].ac1, 1'b0);
            op_o[1023:0] = read_full(rd_q[2].ac2, 1'b0);
        end
        rd_conflict_o = 1'b0;
        if (valid_q[0] && valid_q[6] && rd_q[0].rs_en && rd_q[6].ru_en && sel_file(rd_q[0].rs) == 0) begin
            op_o[5631:5376] = read_full(rd_q[0].rs, 1'b0);
            rd_conflict_o = 1'b1;
        end
        wb_conflict_o = 1'b0;
        if (pipe_i.step)
            for (i = 0; i < 10; i = i + 1)
                if (cand_valid[i] && cand_conflict[i]) wb_conflict_o = 1'b1;

`ifdef CT_RF_VEC_FAULT_BANK
        case (selected_fault)
            1: if (valid_q[6] && rd_q[6].ru_en && !rd_conflict_o)
                op_o.ru = read_full(rd_q[6].rs, 1'b0);
            2: if (valid_q[1]) op_o.rq = q_q[rd_q[1].rq ^ 2'd1];
            3: if (valid_q[0]) op_o.mvb = read_full(rd_q[0].mva, 1'b0);
            4: if (valid_q[0]) op_o.vca = read_full(rd_q[0].vcb, 1'b0);
            5: if (valid_q[0]) op_o.vcb = read_full(rd_q[0].vca, 1'b0);
            6: if (valid_q[0]) op_o.vcq = q_q[rd_q[0].vcq ^ 2'd2];
            7: if (valid_q[2]) op_o.ac1 = read_full(rd_q[1].ac1, 1'b0);
            8: if (valid_q[2]) op_o.ac2 = read_full(rd_q[3].ac2, 1'b0);
            9: if (valid_q[0] && rd_q[0].mva_byp)
                op_o.mva = read_full(rd_q[0].mva, 1'b0);
            10: if (valid_q[0] && sel_mask(rd_q[0].vca) == 5)
                op_o.vca[511:0] = {op_o.vca[255:0], op_o.vca[511:256]};
            11: if (valid_q[0] && sel_file(rd_q[0].rs) == 1)
                op_o.rs[255:128] = op_o.rs[127:0];
            12: if (valid_q[0] && rd_q[0].mvb_byp && !pipe_i.step)
                op_o.mvb = read_full(rd_q[0].mvb, 1'b0);
            13: if (pipe_i.step && cand_conflict[0]) wb_conflict_o = 0;
            14: if (!pipe_i.step && cand_conflict[3]) wb_conflict_o = 1;
            15: if (valid_q[0] && !rd_q[0].rs_en && valid_q[6] && rd_q[6].ru_en)
                rd_conflict_o = sel_file(rd_q[0].rs) == 0;
            16: if (valid_q[6] && !rd_q[6].ru_en && valid_q[0] && rd_q[0].rs_en)
                rd_conflict_o = sel_file(rd_q[0].rs) == 0;
            17: if (rd_conflict_o) rd_conflict_o = 0;
            18: if (valid_q[6] && rd_q[6].ru_en && valid_q[0] && rd_q[0].rs_en &&
                    sel_file(rd_q[0].rs) == 2) rd_conflict_o = 1;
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

    integer wi;
    integer wb;
    integer windex;
    integer wslice;
    integer woffset;
    always_ff @(posedge clk) begin
        if (!rst_n) begin
`ifdef CT_RF_VEC_FAULT_BANK
            if (selected_fault == 30) x_q[0][0] <= 0;
`endif
            for (wi = 0; wi < 9; wi = wi + 1)
                valid_q[wi] <= 1'b0;
        end else if (pipe_i.step) begin
            if (valid_q[0] && vmov_q[0].valid)
                vmov_data_q[0] <= read_full(vmov_q[0].src, vmov_q[0].byp_src);
            for (wi = 0; wi < 9; wi = wi + 1) begin
                if (cand_valid[wi] && cand_keep[wi]) begin
                    woffset = 0;
                    for (wb = 0; wb < 4; wb = wb + 1) begin
                        if (sel_mask(cand_sel[wi])[wb]) begin
                            if (cand_file[wi] == 0) begin
                                windex = sel_index(cand_sel[wi]) + wb / 2;
                                wslice = wb % 2;
                                if (windex < 12 && target_keep_x[wi][windex][wslice])
                                    x_q[windex][wslice] <= cand_data[wi][woffset +: 256];
                                woffset = woffset + 256;
                            end else if (cand_file[wi] == 1) begin
                                if (sel_index(cand_sel[wi]) < 4 && target_keep_q[wi][sel_index(cand_sel[wi])])
                                    q_q[sel_index(cand_sel[wi])] <= cand_data[wi][127:0];
                                woffset = woffset + 128;
                            end else if (cand_file[wi] == 2) begin
                                windex = sel_index(cand_sel[wi]);
                                if (windex < 9 && target_keep_cm[wi][windex][wb])
                                    cm_q[windex][wb] <= cand_data[wi][woffset +: 256];
                                woffset = woffset + 256;
                            end
                        end
                    end
                end
            end
`ifdef CT_RF_VEC_FAULT_BANK
            if (selected_fault == 27 && wr_i[1].we && wr_i[1].sel.file == CT_VF_CM)
                cm_q[wr_i[1].sel.idx][2] <= cm_q[wr_i[1].sel.idx][2];
            if (selected_fault == 28 && cand_conflict[0] && wr_i[2].we &&
                wr_i[2].sel.mask == 0 && wr_i[0].sel.mask == 1)
                x_q[wr_i[0].sel.idx][0] <= wr_i[0].data[255:0];
            if (selected_fault == 29 && cand_conflict[3] && cand_keep[3] &&
                wr_i[3].sel.mask == 3)
                x_q[wr_i[3].sel.idx][1] <= x_q[wr_i[3].sel.idx][1];
`endif
            if (cand_valid[9] && cand_keep[9]) begin
                woffset = 0;
                for (wb = 0; wb < 4; wb = wb + 1) begin
                    if (sel_mask(cand_sel[9])[wb]) begin
                        if (cand_file[9] == 0) begin
                            windex = sel_index(cand_sel[9]) + wb / 2;
                            wslice = wb % 2;
                            if (windex < 12 && target_keep_x[9][windex][wslice])
                                x_q[windex][wslice] <= cand_data[9][woffset +: 256];
                            woffset = woffset + 256;
                        end else if (cand_file[9] == 1) begin
                            if (sel_index(cand_sel[9]) < 4 && target_keep_q[9][sel_index(cand_sel[9])])
                                q_q[sel_index(cand_sel[9])] <= cand_data[9][127:0];
                            woffset = woffset + 128;
                        end else if (cand_file[9] == 2) begin
                            windex = sel_index(cand_sel[9]);
                            if (windex < 9 && target_keep_cm[9][windex][wb])
                                cm_q[windex][wb] <= cand_data[9][woffset +: 256];
                            woffset = woffset + 256;
                        end
                    end
                end
            end
            for (wi = 8; wi > 0; wi = wi - 1) begin
                valid_q[wi] <= valid_q[wi - 1];
                rd_q[wi] <= rd_q[wi - 1];
                vmov_q[wi] <= vmov_q[wi - 1];
                if (wi == 1 && valid_q[0] && vmov_q[0].valid)
                    vmov_data_q[wi] <= read_full(vmov_q[0].src, vmov_q[0].byp_src);
                else
                    vmov_data_q[wi] <= vmov_data_q[wi - 1];
            end
            valid_q[0] <= 1'b0;
`ifdef CT_RF_VEC_FAULT_BANK
            if (selected_fault == 25 && vmov_i.valid && !pipe_i.iss &&
                vmov_i.src.file == CT_VF_X && vmov_i.src.mask == 1 &&
                vmov_i.src.idx < 12 && vmov_i.dst == 10'h001)
                x_q[0][0] <= read_full(vmov_i.src, 1'b0);
`endif
            if (pipe_i.iss) begin
                valid_q[0] <= 1'b1;
                rd_q[0] <= rd_i;
                vmov_q[0] <= vmov_i;
                vmov_data_q[0] <= '0;
            end
        end
`ifdef CT_RF_VEC_FAULT_BANK
        else if (selected_fault == 31 && wr_i[0].we && wr_i[0].sel.file == CT_VF_X &&
                 wr_i[0].sel.mask == 1) begin
            x_q[wr_i[0].sel.idx][0] <= wr_i[0].data[255:0];
        end
`endif
    end

endmodule

/* verilator lint_on LATCH */
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on MULTIDRIVEN */
/* verilator lint_on BLKSEQ */
/* verilator lint_on WIDTH */
