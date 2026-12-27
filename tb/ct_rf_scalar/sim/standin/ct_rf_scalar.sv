/* verilator lint_off WIDTHEXPAND */
/* verilator lint_off WIDTHTRUNC */
/* verilator lint_off UNUSEDSIGNAL */
module ct_rf_scalar import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_rd_t rd_i,
    input ct_agrd_t [2:0] agrd_i,
    input ct_swr_t [9:0] wr_i,
    input ct_agwr_t [2:0] agwr_i,
    output ct_op_t op_o,
    output ct_agop_t [2:0] agop_o,
    output logic wb_conflict_o
);
    logic [31:0] r_q [0:31];
    logic [19:0] p_q [0:7];
    logic [19:0] m_q [0:7];
    logic [19:0] dn_q [0:7];
    logic [19:0] dj_q [0:7];
    logic [19:0] dc_q [0:7];
    logic [5:0] s_q [0:3];
    logic [19:0] sp_q;
    logic [19:0] lr_q;
    logic [19:0] dp_q;
    ct_rd_t rd_e1_q;
    ct_agrd_t [2:0] agrd_e1_q;
    ct_rd_t rd_e7_q [0:6];
    logic e1_valid_q;
    logic e7_valid_q [0:6];
    logic [3:0] seq_q;
    logic bad_q;
    logic just_reset_q;

    logic [3:0] cand_count [0:78];
    logic [3:0] cand_stage [0:78];
    logic [31:0] cand_data [0:78];
    logic wr_survive [0:9];
    logic undefined_target [0:78];
    logic wb_conflict_comb;
    logic env_bad_comb;
    logic group_conflict_comb;
    logic cross_conflict_comb;
    logic scalar_agu_conflict_comb;
    logic other_conflict_comb;
    logic same_level_01_distinct_comb;
`ifdef CT_RF_SCALAR_FAULT
    localparam integer FAULT_ID = `CT_RF_SCALAR_FAULT;
`elsif CT_RF_SCALAR_FAULT_BANK
    integer FAULT_ID;
    initial begin
        FAULT_ID = 0;
        void'($value$plusargs("fault=%d", FAULT_ID));
    end
`else
    localparam integer FAULT_ID = 0;
`endif

    function automatic integer target_of(input ct_swr_t write);
        target_of = -1;
        if (write.we) begin
            case (write.dst.cls)
                CT_RC_R: if (write.dst.idx < 32) target_of = write.dst.idx;
                CT_RC_P: if (write.dst.idx < 8) target_of = 32 + write.dst.idx;
                CT_RC_M: if (write.dst.idx < 8) target_of = 40 + write.dst.idx;
                CT_RC_DN: if (write.dst.idx < 8) target_of = 48 + write.dst.idx;
                CT_RC_DJ: if (write.dst.idx < 8) target_of = 56 + write.dst.idx;
                CT_RC_DC: if (write.dst.idx < 8) target_of = 64 + write.dst.idx;
                CT_RC_S: if (write.dst.idx < 4) target_of = 72 + write.dst.idx;
                CT_RC_SPC: begin
                    if (write.dst.idx == 2) target_of = 78;
                    if (write.dst.idx == 4) target_of = 77;
                    if (write.dst.idx == 12) target_of = 76;
                end
                default: begin end
            endcase
        end
    endfunction

    function automatic integer group_of(input integer index);
        if (index < 3)
            group_of = 0;
        else if (index < 7)
            group_of = 1;
        else if (index < 9)
            group_of = 2;
        else
            group_of = 3;
    endfunction

    function automatic logic group_active(input integer index);
        integer target;
        target = target_of(wr_i[index]);
        if (!wr_i[index].we)
            group_active = 1'b0;
        else if (group_of(index) < 2)
            group_active = target >= 0 && wr_i[index].dst.cls == CT_RC_R;
        else
            group_active = 1'b1;
    endfunction

    function automatic logic group_wins(input integer index);
        integer other;
        group_wins = 1'b1;
        if (group_active(index)) begin
            for (other = 0; other < 10; other = other + 1) begin
                if (other != index && group_active(other) &&
                    group_of(other) == group_of(index) &&
                    wr_i[other].stg < wr_i[index].stg)
                    group_wins = 1'b0;
            end
        end
    endfunction

    function automatic logic legal_stage(input integer index, input logic [3:0] stage);
        case (index)
            0, 1, 3: legal_stage = stage == 1;
            2: legal_stage = stage == 2;
            4, 5, 6: legal_stage = stage == 7;
            7: legal_stage = stage >= 1 && stage <= 7;
            8: legal_stage = stage == 1 || stage == 2;
            9: legal_stage = stage == 4;
            default: legal_stage = 1'b0;
        endcase
    endfunction

    function automatic logic [31:0] read_reg(input logic [3:0] cls,
                                             input logic [4:0] index);
        read_reg = 32'b0;
        case (cls)
            CT_RC_R: if (index < 32) read_reg = r_q[index];
            CT_RC_P: if (index < 8) read_reg = {12'b0, p_q[index]};
            CT_RC_M: if (index < 8) read_reg = {{12{m_q[index][19]}}, m_q[index]};
            CT_RC_DN: if (index < 8) read_reg = {12'b0, dn_q[index]};
            CT_RC_DJ: if (index < 8) read_reg = {{12{dj_q[index][19]}}, dj_q[index]};
            CT_RC_DC: if (index < 8) read_reg = {12'b0, dc_q[index]};
            CT_RC_S: if (index < 4) read_reg = {26'b0, s_q[index]};
            CT_RC_SPC: begin
                if (index == 2) read_reg = {12'b0, dp_q};
                if (index == 4) read_reg = {12'b0, lr_q};
                if (index == 12) read_reg = {12'b0, sp_q};
            end
            default: begin end
        endcase
    endfunction

    task automatic apply_flat(input integer target, input logic [31:0] data);
        if (target < 32)
            r_q[target] <= data;
        else if (target < 40)
            p_q[target - 32] <= data[19:0];
        else if (target < 48)
            m_q[target - 40] <= data[19:0];
        else if (target < 56)
            dn_q[target - 48] <= data[19:0];
        else if (target < 64)
            dj_q[target - 56] <= data[19:0];
        else if (target < 72)
            dc_q[target - 64] <= data[19:0];
        else if (target < 76)
            s_q[target - 72] <= data[5:0];
        else if (target == 76)
            sp_q <= data[19:0];
        else if (target == 77)
            lr_q <= data[19:0];
        else if (target == 78)
            dp_q <= data[19:0];
    endtask

    always_comb begin : candidate_logic
        integer i;
        integer j;
        integer target;
        for (i = 0; i < 79; i = i + 1) begin
            cand_count[i] = 0;
            undefined_target[i] = 1'b0;
            cand_stage[i] = 15;
            cand_data[i] = 0;
        end
        wb_conflict_comb = 1'b0;
        group_conflict_comb = 1'b0;
        cross_conflict_comb = 1'b0;
        scalar_agu_conflict_comb = 1'b0;
        other_conflict_comb = 1'b0;
        same_level_01_distinct_comb = 1'b0;
        for (i = 0; i < 10; i = i + 1) begin
            for (j = 0; j < i; j = j + 1) begin
                if (wr_i[i].we && wr_i[j].we &&
                    target_of(wr_i[i]) >= 0 &&
                    target_of(wr_i[i]) == target_of(wr_i[j]) &&
                    wr_i[i].stg == wr_i[j].stg) begin
                    undefined_target[target_of(wr_i[i])] = 1'b1;
                    wb_conflict_comb = 1'b1;
                end
            end
        end
        same_level_01_distinct_comb = wr_i[0].we && wr_i[1].we &&
            wr_i[0].dst.cls == CT_RC_R && wr_i[1].dst.cls == CT_RC_R &&
            wr_i[0].stg == wr_i[1].stg && wr_i[0].dst.idx != wr_i[1].dst.idx;
        for (i = 0; i < 10; i = i + 1) begin
            for (j = 0; j < i; j = j + 1) begin
                if (group_active(i) && group_active(j) &&
                    group_of(i) == group_of(j) && wr_i[i].stg != wr_i[j].stg) begin
                    group_conflict_comb = 1'b1;
                    if (!((i == 1 && j == 0) || (i == 0 && j == 1)))
                        other_conflict_comb = 1'b1;
                end
            end
            wr_survive[i] = group_wins(i);
            if (wr_i[i].we && !wr_survive[i])
                wb_conflict_comb = 1'b1;
            target = target_of(wr_i[i]);
            if (wr_survive[i] && target >= 0) begin
                if (cand_count[target] == 0 || wr_i[i].stg < cand_stage[target]) begin
                    cand_count[target] = 1;
                    cand_stage[target] = wr_i[i].stg;
                    cand_data[target] = wr_i[i].data;
                end else if (wr_i[i].stg == cand_stage[target]) begin
                    cand_count[target] = cand_count[target] + 1'b1;
                end
            end
        end
        for (i = 0; i < 3; i = i + 1) begin
            target = 32 + agwr_i[i].p_idx;
            if (agwr_i[i].p_we) begin
                if (cand_count[target] == 0 || cand_stage[target] > 1) begin
                    cand_count[target] = 1;
                    cand_stage[target] = 1;
                    cand_data[target] = agwr_i[i].ptr;
                end else if (cand_stage[target] == 1) begin
                    cand_count[target] = cand_count[target] + 1'b1;
                end
            end
            if (agwr_i[i].sp_we) begin
                target = 76;
                if (cand_count[target] == 0 || cand_stage[target] > 1) begin
                    cand_count[target] = 1;
                    cand_stage[target] = 1;
                    cand_data[target] = agwr_i[i].ptr;
                end else if (cand_stage[target] == 1) begin
                    cand_count[target] = cand_count[target] + 1'b1;
                end
            end
            if (agwr_i[i].dc_we) begin
                target = 64 + agwr_i[i].m_idx;
                if (cand_count[target] == 0 || cand_stage[target] > 1) begin
                    cand_count[target] = 1;
                    cand_stage[target] = 1;
                    cand_data[target] = agwr_i[i].dc;
                end else if (cand_stage[target] == 1) begin
                    cand_count[target] = cand_count[target] + 1'b1;
                end
            end
            if (agwr_i[i].dch_we) begin
                target = 64 + ((agwr_i[i].m_idx + 4) & 7);
                if (cand_count[target] == 0 || cand_stage[target] > 1) begin
                    cand_count[target] = 1;
                    cand_stage[target] = 1;
                    cand_data[target] = agwr_i[i].dch;
                end else if (cand_stage[target] == 1) begin
                    cand_count[target] = cand_count[target] + 1'b1;
                end
            end
        end
        for (i = 0; i < 10; i = i + 1) begin
            for (j = 0; j < i; j = j + 1) begin
                if (wr_survive[i] && wr_survive[j] && wr_i[i].we && wr_i[j].we &&
                    target_of(wr_i[i]) >= 0 && target_of(wr_i[i]) == target_of(wr_i[j]) &&
                    wr_i[i].stg != wr_i[j].stg) begin
                    cross_conflict_comb = 1'b1;
                    if (group_of(i) != group_of(j) || group_of(i) == 3)
                        other_conflict_comb = 1'b1;
                end
            end
        end
        for (i = 0; i < 10; i = i + 1) begin
            target = target_of(wr_i[i]);
            if (wr_survive[i] && wr_i[i].we && target >= 0) begin
                for (j = 0; j < 3; j = j + 1) begin
                    if ((j == 0 && agwr_i[j].p_we && target == 32 + agwr_i[j].p_idx) ||
                        (j == 0 && agwr_i[j].sp_we && target == 76) ||
                        (j == 0 && agwr_i[j].dc_we && target == 64 + agwr_i[j].m_idx) ||
                        (j == 0 && agwr_i[j].dch_we && target == 64 + ((agwr_i[j].m_idx + 4) & 7)) ||
                        (j == 1 && agwr_i[j].p_we && target == 32 + agwr_i[j].p_idx) ||
                        (j == 1 && agwr_i[j].sp_we && target == 76) ||
                        (j == 1 && agwr_i[j].dc_we && target == 64 + agwr_i[j].m_idx) ||
                        (j == 1 && agwr_i[j].dch_we && target == 64 + ((agwr_i[j].m_idx + 4) & 7)) ||
                        (j == 2 && agwr_i[j].p_we && target == 32 + agwr_i[j].p_idx) ||
                        (j == 2 && agwr_i[j].sp_we && target == 76) ||
                        (j == 2 && agwr_i[j].dc_we && target == 64 + agwr_i[j].m_idx) ||
                        (j == 2 && agwr_i[j].dch_we && target == 64 + ((agwr_i[j].m_idx + 4) & 7))) begin
                        if (wr_i[i].stg != 1) begin
                            scalar_agu_conflict_comb = 1'b1;
                            other_conflict_comb = 1'b1;
                        end
                    end
                end
            end
        end
        for (i = 0; i < 79; i = i + 1)
            if (cand_count[i] > 1) begin
                undefined_target[i] = 1'b1;
                wb_conflict_comb = 1'b1;
            end
        for (i = 0; i < 10; i = i + 1) begin
            target = target_of(wr_i[i]);
            if (wr_survive[i] && target >= 0 && wr_i[i].stg > cand_stage[target])
                wb_conflict_comb = 1'b1;
        end
        for (i = 0; i < 79; i = i + 1)
            if (cand_count[i] > 1)
                wb_conflict_comb = 1'b1;
    end

    always_ff @(posedge clk) begin : state_update
        integer i;
        if (!rst_n) begin
            for (i = 0; i < 32; i = i + 1)
                r_q[i] <= 0;
            for (i = 0; i < 8; i = i + 1) begin
                p_q[i] <= 0;
                m_q[i] <= 0;
                dn_q[i] <= 0;
                dj_q[i] <= 0;
                dc_q[i] <= 0;
            end
            for (i = 0; i < 4; i = i + 1)
                s_q[i] <= 0;
            sp_q <= 0;
            lr_q <= 0;
            dp_q <= 0;
            e1_valid_q <= 0;
            for (i = 0; i < 7; i = i + 1)
                e7_valid_q[i] <= 0;
            seq_q <= 0;
            bad_q <= 0;
            just_reset_q <= 1'b1;
        end else begin
            just_reset_q <= 1'b0;
            if ((pipe_i.iss && !pipe_i.step) ||
                (pipe_i.iss && pipe_i.seq != seq_q))
                bad_q <= 1'b1;
            if (pipe_i.iss)
                seq_q <= seq_q + 1'b1;
            for (i = 0; i < 10; i = i + 1)
                if (wr_i[i].we && !legal_stage(i, wr_i[i].stg))
                    bad_q <= 1'b1;
            if (pipe_i.step) begin
                for (i = 0; i < 79; i = i + 1)
                    if (undefined_target[i]) begin
                        /* Leave the register value arbitrary after an undefined write. */
                        apply_flat(i, ~cand_data[i]);
                    end else if (cand_count[i] == 1)
                        apply_flat(i, cand_data[i]);
                for (i = 6; i > 0; i = i - 1) begin
                    e7_valid_q[i] <= e7_valid_q[i - 1];
                    rd_e7_q[i] <= rd_e7_q[i - 1];
                end
                e7_valid_q[0] <= pipe_i.iss;
                rd_e7_q[0] <= rd_i;
                e1_valid_q <= pipe_i.iss;
                rd_e1_q <= rd_i;
                for (i = 0; i < 3; i = i + 1)
                    agrd_e1_q[i] <= agrd_i[i];
            end
        end
    end

    always_comb begin : output_logic
        integer i;
        env_bad_comb = 1'b0;
        if (rst_n) begin
            env_bad_comb = (pipe_i.iss && !pipe_i.step) ||
                           (pipe_i.iss && pipe_i.seq != seq_q);
            for (i = 0; i < 10; i = i + 1)
                if (wr_i[i].we && !legal_stage(i, wr_i[i].stg))
                    env_bad_comb = 1'b1;
        end
        op_o = '0;
        op_o.r26 = r_q[26];
        op_o.r27 = r_q[27];
        op_o.r28 = r_q[28];
        op_o.r29 = r_q[29];
        op_o.r31 = r_q[31];
        op_o.lr = lr_q;
        for (i = 0; i < 3; i = i + 1)
            agop_o[i] = '0;
        for (i = 0; i < 3; i = i + 1)
            agop_o[i].sp = sp_q;
        if (e1_valid_q) begin
            op_o.a = r_q[rd_e1_q.a];
            op_o.b = r_q[rd_e1_q.b];
            op_o.mv = read_reg(rd_e1_q.mv.cls, rd_e1_q.mv.idx);
            op_o.st = read_reg(rd_e1_q.st.cls, rd_e1_q.st.idx);
            op_o.bp = p_q[rd_e1_q.bp];
            op_o.cm = m_q[rd_e1_q.cm];
            op_o.vc = r_q[rd_e1_q.vc];
            op_o.vp = {r_q[rd_e1_q.vp | 1], r_q[rd_e1_q.vp]};
            op_o.s1 = s_q[rd_e1_q.s1];
            for (i = 0; i < 3; i = i + 1) begin
                agop_o[i].p = p_q[agrd_e1_q[i].p];
                agop_o[i].m = m_q[agrd_e1_q[i].m];
                agop_o[i].dj = dj_q[agrd_e1_q[i].m];
                agop_o[i].dn = dn_q[agrd_e1_q[i].m];
                agop_o[i].dc = dc_q[agrd_e1_q[i].m];
                agop_o[i].djh = dj_q[(agrd_e1_q[i].m + 4) & 7];
                agop_o[i].dnh = dn_q[(agrd_e1_q[i].m + 4) & 7];
                agop_o[i].dch = dc_q[(agrd_e1_q[i].m + 4) & 7];
            end
        end
        if (e7_valid_q[6]) begin
            op_o.sb = r_q[rd_e7_q[6].sb];
            op_o.s7 = s_q[rd_e7_q[6].s7];
        end
        wb_conflict_o = pipe_i.step && wb_conflict_comb;
        if (FAULT_ID == 1 && pipe_i.step && scalar_agu_conflict_comb)
            wb_conflict_o = 1'b0;
        if (FAULT_ID == 2 && pipe_i.step && cross_conflict_comb &&
            !group_conflict_comb)
            wb_conflict_o = 1'b0;
        if (FAULT_ID == 3 && !pipe_i.step && wb_conflict_comb)
            wb_conflict_o = 1'b1;
        if (FAULT_ID == 4 && pipe_i.step && same_level_01_distinct_comb &&
            other_conflict_comb)
            wb_conflict_o = 1'b0;
        if (FAULT_ID == 5 && !pipe_i.step && e1_valid_q)
            op_o = ~op_o;
        if (env_bad_comb)
            wb_conflict_o = ~wb_conflict_o;
        if (just_reset_q) begin
            op_o = '0;
            for (i = 0; i < 3; i = i + 1)
                agop_o[i] = '0;
        end
        if (bad_q) begin
            op_o = ~op_o;
            for (i = 0; i < 3; i = i + 1)
                agop_o[i] = ~agop_o[i];
            wb_conflict_o = ~wb_conflict_o;
        end
    end
endmodule
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on WIDTHTRUNC */
/* verilator lint_on WIDTHEXPAND */
