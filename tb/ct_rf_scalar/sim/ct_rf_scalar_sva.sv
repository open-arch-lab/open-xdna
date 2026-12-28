/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off WIDTHEXPAND */
/* verilator lint_off WIDTHTRUNC */
/* verilator lint_off LATCH */
/* verilator lint_off PINMISSING */
/* verilator lint_off PINCONNECTEMPTY */
/* Independent pin-level assertions and environment monitors for ct_rf_scalar. */
module ct_rf_scalar_sva import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_swr_t [9:0] wr_i,
    input ct_agwr_t [2:0] agwr_i,
    input ct_op_t op_o,
    input ct_agop_t [2:0] agop_o,
    input logic wb_conflict_o,
    output logic [31:0] rfs_conflict_hits,
    output logic [31:0] pipe_opnd_hold_hits,
    output logic [31:0] pipe_env_step_hits,
    output logic [31:0] pipe_env_step_errors,
    output logic [31:0] rfs_env_wr_hits,
    output logic [31:0] rfs_env_wr_errors
);
    string selected_sva;
    logic defined_q;
    logic env_poison_q;
    logic [3:0] sequence_q;
    logic prev_step_q;
    logic prev_rst_q;
    logic e1_valid_q;
    logic e7_valid_q [0:6];
    ct_op_t op_prev_q;
    ct_agop_t agop_prev_q [0:2];
    logic env_step_violation;
    logic env_wr_violation;
    logic env_violation_now;
    logic undefined_write_now;
    logic expected_conflict;
    logic group_conflict;
    logic cross_conflict;
    logic hold_fire;
    logic hold_ok;
    logic behavior_fire;

    function automatic logic enabled(input string rule);
        enabled = (selected_sva == "") || (selected_sva == rule);
    endfunction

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

    always_comb begin : expected_conflict_logic
        integer i;
        integer j;
        integer target;
        integer item_count;
        integer item_target [0:21];
        integer item_stage [0:21];
        logic item_survive [0:9];
        group_conflict = 1'b0;
        cross_conflict = 1'b0;
        expected_conflict = 1'b0;
        undefined_write_now = 1'b0;
        for (i = 0; i < 10; i = i + 1)
            item_survive[i] = 1'b1;
        for (i = 0; i < 22; i = i + 1) begin
            item_target[i] = 0;
            item_stage[i] = 0;
        end
        for (i = 0; i < 10; i = i + 1) begin
            for (j = 0; j < i; j = j + 1) begin
                if (wr_i[i].we && wr_i[j].we &&
                    target_of(wr_i[i]) >= 0 &&
                    target_of(wr_i[i]) == target_of(wr_i[j]) &&
                    wr_i[i].stg == wr_i[j].stg)
                    undefined_write_now = 1'b1;
                if (group_active(i) && group_active(j) &&
                    group_of(i) == group_of(j) &&
                    wr_i[i].stg != wr_i[j].stg) begin
                    group_conflict = 1'b1;
                    if (wr_i[j].stg < wr_i[i].stg)
                        item_survive[i] = 1'b0;
                    if (wr_i[i].stg < wr_i[j].stg)
                        item_survive[j] = 1'b0;
                end
            end
        end
        item_count = 0;
        for (i = 0; i < 10; i = i + 1) begin
            target = target_of(wr_i[i]);
            if (wr_i[i].we && target >= 0 && item_survive[i]) begin
                item_target[item_count] = target;
                item_stage[item_count] = wr_i[i].stg;
                item_count = item_count + 1;
            end
        end
        for (i = 0; i < 3; i = i + 1) begin
            if (agwr_i[i].p_we) begin
                item_target[item_count] = 32 + agwr_i[i].p_idx;
                item_stage[item_count] = 1;
                item_count = item_count + 1;
            end
            if (agwr_i[i].sp_we) begin
                item_target[item_count] = 76;
                item_stage[item_count] = 1;
                item_count = item_count + 1;
            end
            if (agwr_i[i].dc_we) begin
                item_target[item_count] = 64 + agwr_i[i].m_idx;
                item_stage[item_count] = 1;
                item_count = item_count + 1;
            end
            if (agwr_i[i].dch_we) begin
                item_target[item_count] = 64 + ((agwr_i[i].m_idx + 4) & 7);
                item_stage[item_count] = 1;
                item_count = item_count + 1;
            end
        end
        for (i = 0; i < 10; i = i + 1) begin
            for (j = 0; j < i; j = j + 1) begin
                if (wr_i[i].we && wr_i[j].we &&
                    target_of(wr_i[i]) >= 0 &&
                    target_of(wr_i[i]) == target_of(wr_i[j]) &&
                    wr_i[i].stg == wr_i[j].stg)
                    undefined_write_now = 1'b1;
            end
        end
        for (i = 0; i < item_count; i = i + 1) begin
            for (j = 0; j < i; j = j + 1) begin
                if (item_target[i] == item_target[j]) begin
                    if (item_stage[i] == item_stage[j])
                        undefined_write_now = 1'b1;
                    else
                        cross_conflict = 1'b1;
                end
            end
        end
        expected_conflict = group_conflict || cross_conflict;
    end

    always_comb begin : environment_logic
        integer i;
        env_step_violation = pipe_i.iss &&
            (!pipe_i.step || pipe_i.seq != sequence_q);
        env_wr_violation = 1'b0;
        for (i = 0; i < 10; i = i + 1)
            if (wr_i[i].we && !legal_stage(i, wr_i[i].stg))
                env_wr_violation = 1'b1;
    end

    assign env_violation_now = env_step_violation || env_wr_violation;
    assign behavior_fire = defined_q && !env_poison_q && !env_violation_now;
    assign hold_fire = defined_q && rst_n && prev_rst_q && !prev_step_q &&
                       !env_poison_q && !env_violation_now;

    always_comb begin : hold_logic
        integer i;
        hold_ok = 1'b1;
        hold_ok = hold_ok && (op_o.r26 == op_prev_q.r26) &&
                  (op_o.r27 == op_prev_q.r27) &&
                  (op_o.r28 == op_prev_q.r28) &&
                  (op_o.r29 == op_prev_q.r29) &&
                  (op_o.r31 == op_prev_q.r31) &&
                  (op_o.lr == op_prev_q.lr);
        for (i = 0; i < 3; i = i + 1)
            hold_ok = hold_ok && (agop_o[i].sp == agop_prev_q[i].sp);
        if (e1_valid_q) begin
            hold_ok = hold_ok && (op_o.a == op_prev_q.a) &&
                      (op_o.b == op_prev_q.b) &&
                      (op_o.mv == op_prev_q.mv) &&
                      (op_o.st == op_prev_q.st) &&
                      (op_o.bp == op_prev_q.bp) &&
                      (op_o.cm == op_prev_q.cm) &&
                      (op_o.vc == op_prev_q.vc) &&
                      (op_o.vp == op_prev_q.vp) &&
                      (op_o.s1 == op_prev_q.s1);
            for (i = 0; i < 3; i = i + 1)
                hold_ok = hold_ok && (agop_o[i].p == agop_prev_q[i].p) &&
                          (agop_o[i].m == agop_prev_q[i].m) &&
                          (agop_o[i].dj == agop_prev_q[i].dj) &&
                          (agop_o[i].dn == agop_prev_q[i].dn) &&
                          (agop_o[i].dc == agop_prev_q[i].dc) &&
                          (agop_o[i].djh == agop_prev_q[i].djh) &&
                          (agop_o[i].dnh == agop_prev_q[i].dnh) &&
                          (agop_o[i].dch == agop_prev_q[i].dch);
        end
        if (e7_valid_q[6])
            hold_ok = hold_ok && (op_o.sb == op_prev_q.sb) &&
                      (op_o.s7 == op_prev_q.s7);
    end

    initial begin
        selected_sva = "";
        void'($value$plusargs("sva=%s", selected_sva));
        defined_q = 1'b0;
        env_poison_q = 1'b0;
        sequence_q = '0;
        prev_step_q = 1'b1;
        prev_rst_q = 1'b0;
        e1_valid_q = 1'b0;
        for (integer k = 0; k < 7; k = k + 1)
            e7_valid_q[k] = 1'b0;
        op_prev_q = '0;
        for (integer k = 0; k < 3; k = k + 1)
            agop_prev_q[k] = '0;
        rfs_conflict_hits = '0;
        pipe_opnd_hold_hits = '0;
        pipe_env_step_hits = '0;
        pipe_env_step_errors = '0;
        rfs_env_wr_hits = '0;
        rfs_env_wr_errors = '0;
    end

    always_ff @(posedge clk) begin : history_and_monitors
        integer i;
        if (defined_q && enabled("PIPE_ENV_STEP") && pipe_i.iss) begin
            pipe_env_step_hits <= pipe_env_step_hits + 1'b1;
            if (env_step_violation) begin
                pipe_env_step_errors <= pipe_env_step_errors + 1'b1;
                $display("SVA ERROR PIPE_ENV_STEP");
            end
        end
        if (defined_q && enabled("RFS_ENV_WR")) begin
            for (i = 0; i < 10; i = i + 1) begin
                if (rst_n && wr_i[i].we) begin
                    rfs_env_wr_hits <= rfs_env_wr_hits + 1'b1;
                    if (!legal_stage(i, wr_i[i].stg)) begin
                        rfs_env_wr_errors <= rfs_env_wr_errors + 1'b1;
                        $display("SVA ERROR RFS_ENV_WR");
                    end
                end
            end
        end
        if (enabled("RFS_CONFLICT") && behavior_fire && !undefined_write_now) begin
            rfs_conflict_hits <= rfs_conflict_hits + 1'b1;
        end
        if (enabled("PIPE_OPND_HOLD") && hold_fire)
            pipe_opnd_hold_hits <= pipe_opnd_hold_hits + 1'b1;

        prev_step_q <= pipe_i.step;
        prev_rst_q <= rst_n;
        op_prev_q <= op_o;
        for (i = 0; i < 3; i = i + 1)
            agop_prev_q[i] <= agop_o[i];
        if (!rst_n) begin
            defined_q <= 1'b1;
            env_poison_q <= 1'b0;
            sequence_q <= '0;
            e1_valid_q <= 1'b0;
            for (i = 0; i < 7; i = i + 1)
                e7_valid_q[i] <= 1'b0;
        end else begin
            if (env_violation_now)
                env_poison_q <= 1'b1;
            if (pipe_i.iss)
                sequence_q <= sequence_q + 1'b1;
            if (pipe_i.step) begin
                e1_valid_q <= pipe_i.iss;
                for (i = 6; i > 0; i = i - 1)
                    e7_valid_q[i] <= e7_valid_q[i - 1];
                e7_valid_q[0] <= pipe_i.iss;
            end
        end
    end

    a_RFS_CONFLICT_REPORTED: assert property (@(posedge clk)
        enabled("RFS_CONFLICT") && behavior_fire && pipe_i.step &&
        !undefined_write_now && expected_conflict |-> wb_conflict_o)
        else begin
            $display("SVA RFS_CONFLICT");
            $fatal(1, "SVA RFS_CONFLICT");
        end

    a_RFS_CONFLICT_CLEAR: assert property (@(posedge clk)
        enabled("RFS_CONFLICT") && behavior_fire && pipe_i.step &&
        !undefined_write_now && !expected_conflict |-> !wb_conflict_o)
        else begin
            $display("SVA RFS_CONFLICT");
            $fatal(1, "SVA RFS_CONFLICT");
        end

    a_RFS_CONFLICT_STALL: assert property (@(posedge clk)
        enabled("RFS_CONFLICT") && behavior_fire && !pipe_i.step |-> !wb_conflict_o)
        else begin
            $display("SVA RFS_CONFLICT");
            $fatal(1, "SVA RFS_CONFLICT");
        end

    a_PIPE_OPND_HOLD: assert property (@(posedge clk)
        enabled("PIPE_OPND_HOLD") && hold_fire |-> hold_ok)
        else begin
            $display("SVA PIPE_OPND_HOLD");
            $fatal(1, "SVA PIPE_OPND_HOLD");
        end
endmodule

bind ct_rf_scalar ct_rf_scalar_sva pin_checks (
    .clk(clk), .rst_n(rst_n), .pipe_i(pipe_i), .wr_i(wr_i),
    .agwr_i(agwr_i), .op_o(op_o), .agop_o(agop_o),
    .wb_conflict_o(wb_conflict_o), .rfs_conflict_hits(),
    .pipe_opnd_hold_hits(), .pipe_env_step_hits(),
    .pipe_env_step_errors(), .rfs_env_wr_hits(), .rfs_env_wr_errors()
);
/* verilator lint_on PINCONNECTEMPTY */
/* verilator lint_on PINMISSING */
/* verilator lint_on LATCH */
/* verilator lint_on WIDTHTRUNC */
/* verilator lint_on WIDTHEXPAND */
/* verilator lint_on UNUSEDSIGNAL */
