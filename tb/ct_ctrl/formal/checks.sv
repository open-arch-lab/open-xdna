// Port-only formal contract for ct_ctrl.
/* verilator lint_off UNUSEDSIGNAL */
module ct_ctrl_checks import ct_pkg::*; #(
    parameter int CORE_RST_CYCLES = 4,
    parameter int START_PC = 0
) (
    input logic clk,
    input logic rst_n,
    input ct_dpkt_t d_pkt_i,
    input ct_br_ctl_t br_i,
    input ct_sys_ctl_t sys_i,
    input ct_iev_t iev_i,
    input logic [31:0] a_i,
    input logic [19:0] bp_i,
    input logic [19:0] lr_i,
    input logic [19:0] sp_i,
    input ct_cr_t cr_i,
    input ct_sr_t sr_i,
    input ct_swr_t [2:0] wr_i,
    input ct_stall_t stall_i,
    input logic [4:0] idle_i,
    input logic link_valid_i,
    input logic [19:0] link_pc_i,
    input ct_pipe_t pipe_o,
    input ct_fcmd_t fcmd_o,
    input ct_zol_t zol_o,
    input ct_swr_t lr_wr_o,
    input logic core_rst_n_o,
    input logic quiesce_o,
    input logic long_wait_o,
    input logic pbus_en_o,
    input ct_cevt_t cevt_o,
    input logic core_enable_o,
    input logic core_done_o,
    input logic core_error_halt_o,
    input logic core_stall_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o
);
    logic defined;
    oxd_formal_reset_history reset_history (.clk(clk), .rst_n(rst_n), .defined_o(defined));

    logic reset_q = 1'b0;
    logic [3:0] seq_expected_q;
    logic prev_step_q, prev_iss_q;
    logic prev_stall_q;
    logic prev_cfg_ack_q = 1'b0;
    logic [3:0] drain_age_q;
    logic [2:0] done_left_q;
    logic draining_q, error_cause_q, halted_expected_q;
    logic pbus_expected_q;
    logic [19:0] last_issue_pc_q;
    logic [31:0] cfg_read_model_q;
    logic cfg_read_pending_q;
    logic [19:0] cfg_addr_pending_q;
    logic [31:0] cfg_wdata_pending_q;
    logic [31:0] env_a_q;
    logic [19:0] env_bp_q, env_lr_q;
    ct_swr_t [2:0] env_wr_q;
    logic env_hold_q;

    wire stall_any = |stall_i;
    wire long_wait_expected = (stall_i.lock != 0) || stall_i.ss || stall_i.ms ||
                              stall_i.scd || stall_i.mcd || stall_i.lockq || stall_i.pbus;
    wire stall_mem_expected = |stall_i.mem;
    wire stall_lock_expected = |stall_i.lock;
    wire stall_strm_expected = stall_i.ss || stall_i.ms;
    wire stall_casc_expected = stall_i.scd || stall_i.mcd;

    logic cfg_accepted;
    oxd_cfg_port_checks #(
        .FIXED_ACK(1'b1), .CHECK_RULES(1'b0), .DECODE_BITS(20), .NUM_RANGE(1),
        .ADDR_FIRST('{32'h30000}),
        .ADDR_LAST('{32'h32ffc})
    ) cfg_contract (
        .clk(clk), .rst_n(rst_n), .defined(defined),
        .cfg_req_i(cfg_req_i), .cfg_we_i(cfg_we_i), .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i), .cfg_ack_o(cfg_ack_o), .cfg_rdata_o(cfg_rdata_o),
        .accepted_o(cfg_accepted)
    );

    always @(posedge clk) begin
        if (defined && rst_n && cfg_req_i)
            CFG_ENV_ADDR_HOLE: assume (cfg_addr_i[19:8] != 12'h315);
    end

    typedef enum logic [1:0] {RESET, RUN, QUIESCE} phase_t;
    phase_t phase_expected_q, phase_next;
    logic reset_field_q, enable_expected_q;
    logic started_expected_q, start_due_q;
    logic run_expected_previous_q;
    logic [CORE_RST_CYCLES-2:0] reset_history_q;
    logic quiesce_previous_q;
    logic [4:0] idle_previous_q;
    logic soft_reset_active_q;
    logic cfg_ack_expected_q;

    wire control_write = cfg_accepted && cfg_we_i && cfg_addr_i == 20'h32000;
    wire soft_reset_start = control_write && cfg_wdata_i[1] && phase_expected_q == RUN;
    wire start_now = phase_expected_q == RUN && enable_expected_q &&
                     !reset_field_q && !started_expected_q;
    wire run_expected = phase_expected_q == RUN && enable_expected_q && started_expected_q &&
                        !halted_expected_q;

    always_comb begin
        phase_next = phase_expected_q;
        case (phase_expected_q)
            RESET: if (!reset_field_q && (&reset_history_q))
                phase_next = RUN;
            RUN: if (reset_field_q)
                phase_next = QUIESCE;
            QUIESCE: if (quiesce_previous_q && (&idle_i))
                phase_next = RESET;
            default: phase_next = RESET;
        endcase
    end

    always @(posedge clk) begin
        // A write is sampled on acceptance and takes effect in the ACK cycle.
        // The phase transition uses the current reset field and idle inputs.
        // A tile reset discards every pending software reset and its history.
        if (!rst_n) begin
            phase_expected_q <= RESET;
            reset_field_q <= 1'b1;
            enable_expected_q <= 1'b0;
            started_expected_q <= 1'b0;
            start_due_q <= 1'b0;
            run_expected_previous_q <= 1'b0;
            reset_history_q <= '0;
            quiesce_previous_q <= 1'b0;
            idle_previous_q <= '0;
            soft_reset_active_q <= 1'b0;
            cfg_ack_expected_q <= 1'b0;
        end else if (defined) begin
            phase_expected_q <= phase_next;
            reset_history_q <= (reset_history_q << 1) |
                               (CORE_RST_CYCLES-1)'(phase_expected_q == RESET);
            quiesce_previous_q <= phase_expected_q == QUIESCE;
            idle_previous_q <= idle_i;
            cfg_ack_expected_q <= cfg_accepted;
            start_due_q <= start_now;
            started_expected_q <= phase_next != RESET && (start_now || started_expected_q);
            run_expected_previous_q <= run_expected;
            if (control_write) begin
                reset_field_q <= cfg_wdata_i[1];
                enable_expected_q <= cfg_wdata_i[0];
            end

            if (soft_reset_start)
                soft_reset_active_q <= 1'b1;
            else if (phase_expected_q == RUN && !reset_field_q)
                soft_reset_active_q <= 1'b0;
        end

        if (defined) begin
`ifndef NO_ENV_ASSUME
            if (rst_n && phase_expected_q == QUIESCE && quiesce_previous_q)
                CTRL_ENV_IDLE: assume ((idle_i & idle_previous_q) == idle_previous_q);
`endif
            if (soft_reset_active_q) begin
                // Check the entire path, including the first cycle back in RUN.
                CTRL_SOFT_RST: assert ({core_rst_n_o, quiesce_o} ==
                    {phase_expected_q != RESET, phase_expected_q != RUN});
            end else begin
                CTRL_PHASE: assert (core_rst_n_o == (phase_expected_q != RESET));
                CTRL_RST_OUT: assert (quiesce_o == (phase_expected_q != RUN));
            end
            if (cfg_ack_expected_q)
                CTRL_CFG_LAT: assert (cfg_ack_o);
            else if (!prev_cfg_ack_q)
                CFG_ACK: assert (!cfg_ack_o);
            if (start_due_q)
                CTRL_START: assert (fcmd_o.flush && !fcmd_o.jump &&
                    fcmd_o.pc == 20'(START_PC) && fcmd_o.lc == 1);
            if (!reset_q)
                CTRL_EVT_RUN: assert ({cevt_o.active, cevt_o.disabled} ==
                    {run_expected_previous_q, !run_expected_previous_q});
            if (phase_expected_q == RESET)
                CTRL_CORE_RST: assert (!pipe_o.step && !pipe_o.iss && pipe_o.seq == 0 &&
                    !fcmd_o.flush && !fcmd_o.jump && !core_done_o && !core_error_halt_o);
        end
    end

    typedef struct packed {
        logic valid;
        ct_br_ctl_t branch;
        logic [19:0] pc;
        logic [4:0] len;
        logic [2:0] slot;
        logic [3:0] evt;
        ct_iev_t iev;
    } e1_packet_t;
    e1_packet_t e1_q;
    logic [2:0] next_slot_q;
    logic [19:0] slot_target_q;
    logic branch_due_q, untaken_due_q, branch_writes_zol_q;
    logic [19:0] branch_target, branch_target_q;
    logic [1:0] refetch_q;
    logic refetch_pc_defined_q, refetch_pc_unpredictable_q;
    logic [4:0] refetch_bit_q;
    logic refetch_pc_bit_q, refetch_lc_bit_q;
    ct_fcmd_t refetch_command, refetch_command_q;

    function automatic ct_swr_t zol_write(input ct_swr_t wr);
        if (!wr.we || wr.dst.cls != CT_RC_SPC ||
            !(wr.dst.idx inside {5'd0, 5'd8, 5'd10}))
            return '0;
        wr.stg = '0;
        if (wr.dst.idx != 5'd10)
            wr.data[31:20] = '0;
        return wr;
    endfunction

    ct_swr_t [2:0] e1_writes;
    for (genvar port = 0; port < 3; port++) begin : gen_writes
        assign e1_writes[port] = zol_write(wr_i[port]);
    end

    wire writes_zol = e1_writes[0].we || e1_writes[1].we || e1_writes[2].we;
    wire branch_taken =
        (e1_q.branch.kind == CT_BR_ALWAYS) ||
        (e1_q.branch.kind == CT_BR_Z && a_i == 0) ||
        (e1_q.branch.kind == CT_BR_NZ && a_i != 0);
    wire branch_now = pipe_o.iss && e1_q.valid && branch_taken;
    wire refetch_now = pipe_o.step && e1_q.valid && writes_zol;
    wire end_of_loop = e1_q.valid && e1_q.pc == zol_o.le && zol_o.lc != 32'd1;
    wire [31:0] refetch_lower_mask = (32'd1 << refetch_bit_q) - 1'b1;
    wire refetch_borrow = end_of_loop && (zol_o.lc & refetch_lower_mask) == 0;

    always_comb begin
        case (e1_q.branch.tsel)
            CT_BRT_P: branch_target = bp_i;
            CT_BRT_LR: branch_target = lr_i;
            default: branch_target = e1_q.branch.target;
        endcase

        refetch_command = '0;
        if (e1_q.valid) begin
            case (e1_q.slot)
                0: refetch_command.pc = end_of_loop ? zol_o.ls : e1_q.pc + 20'(e1_q.len);
                5: refetch_command.pc = slot_target_q;
                default: begin
                    refetch_command.pc = e1_q.pc + 20'(e1_q.len);
                    refetch_command.jump = 1'b1;
                    refetch_command.slots = 3'd5 - e1_q.slot;
                    refetch_command.target = slot_target_q;
                end
            endcase
        end
    end

    always @(posedge clk) begin
        // The same arbitrary bit is selected at command construction and comparison.
        refetch_bit_q <= refetch_bit_q;
        // The D control, address and length are stored on issue. The branch
        // condition, target operands and writes are sampled when E1 advances.
        // A refetch is decided from the new E1 and loop state one cycle later.
        if (!rst_n || phase_next == RESET) begin
            e1_q <= '0;
            next_slot_q <= '0;
            slot_target_q <= '0;
            branch_due_q <= 1'b0;
            untaken_due_q <= 1'b0;
            branch_target_q <= '0;
            branch_writes_zol_q <= 1'b0;
            refetch_q <= '0;
            refetch_command_q <= '0;
            refetch_pc_defined_q <= 1'b0;
            refetch_pc_unpredictable_q <= 1'b0;
            refetch_pc_bit_q <= 1'b0;
            refetch_lc_bit_q <= 1'b0;
        end else if (defined) begin
            if (pipe_o.step) begin
                e1_q <= '0;
                if (pipe_o.iss) begin
                    e1_q <= {1'b1, br_i, d_pkt_i.pc, d_pkt_i.len,
                             branch_now ? 3'd1 : next_slot_q, sys_i.evt, iev_i};
                    if (branch_now) begin
                        next_slot_q <= 3'd2;
                        slot_target_q <= branch_target;
                    end else if (next_slot_q == 3'd5)
                        next_slot_q <= '0;
                    else if (next_slot_q != 0)
                        next_slot_q <= next_slot_q + 1'b1;
                end
            end
            branch_due_q <= branch_now;
            untaken_due_q <= pipe_o.iss && e1_q.valid &&
                             (e1_q.branch.kind inside {CT_BR_Z, CT_BR_NZ}) && !branch_taken;
            branch_target_q <= branch_target;
            branch_writes_zol_q <= writes_zol;
            refetch_q <= {refetch_q[0], refetch_now};
            if (refetch_now)
                refetch_pc_unpredictable_q <= e1_q.pc == zol_o.le;
            refetch_pc_defined_q <= e1_q.valid && !refetch_pc_unpredictable_q;
            refetch_command_q <= refetch_command;
            refetch_pc_bit_q <= refetch_command.pc[refetch_bit_q];
            refetch_lc_bit_q <= zol_o.lc[refetch_bit_q] ^ refetch_borrow;
        end

        if (defined) begin
            if (branch_due_q) begin
                CTRL_JUMP: assert (fcmd_o.jump && !fcmd_o.flush && fcmd_o.slots == 3'd4);
                if (!branch_writes_zol_q)
                    CTRL_JUMP_LC: assert (fcmd_o.lc == zol_o.lc);
                CTRL_BR_TARGET: assert (fcmd_o.target == branch_target_q);
            end
            if (untaken_due_q)
                CTRL_BR_COND: assert (!fcmd_o.jump);
            if (refetch_q != 0)
                CTRL_ZOL_REFETCH_BLOCK: assert (!pipe_o.iss);
            if (refetch_q[1]) begin
                CTRL_ZOL_REFETCH_COMMAND: assert (fcmd_o.flush &&
                    fcmd_o.jump == refetch_command_q.jump &&
                    (!refetch_command_q.jump || fcmd_o.slots == refetch_command_q.slots));
                if (refetch_command_q.jump)
                    CTRL_ZOL_REFETCH_TARGET: assert (fcmd_o.target == refetch_command_q.target);
                if (refetch_pc_defined_q) begin
                    if (refetch_bit_q < 20)
                        CTRL_ZOL_REFETCH_PC: assert (fcmd_o.pc[refetch_bit_q] == refetch_pc_bit_q);
                    CTRL_ZOL_REFETCH_LC: assert (fcmd_o.lc[refetch_bit_q] == refetch_lc_bit_q);
                end
            end
            if (!start_due_q && !branch_due_q && !refetch_q[1])
                CTRL_CMD_IDLE: assert (!fcmd_o.flush && (untaken_due_q || !fcmd_o.jump));
        end
    end

    logic branch_stalled_q, stalled_jump_due_q;
    logic [3:0] prior_branch_seq_q;
    logic branch_seen_q, closest_jump_due_q;
    logic branch_writes_lc_q;
    logic [2:0] refetch_slot_q;
    logic legal_branch_due_q, sequential_slots_q, refetch_slots_q;
    logic [2:0] legal_link_pipe_q;
    logic target_issue_due_q, e1_is_target_q;
    wire sequential_successor = d_pkt_i.pc == e1_q.pc + 20'(e1_q.len) && d_pkt_i.pc != zol_o.le;
    wire legal_branch_now = branch_now && e1_q.slot == 0 && e1_q.pc != zol_o.le && sequential_successor;
    wire slot_two_refetch = defined && rst_n && refetch_q[1] && !branch_due_q &&
                            refetch_slots_q && refetch_slot_q == 3'd2 && fcmd_o.flush && fcmd_o.jump &&
                            fcmd_o.slots == 3'd3 && !pipe_o.iss && !prev_iss_q;

    always @(posedge clk) begin
        if (!rst_n || phase_next == RESET) begin
            branch_stalled_q <= 1'b0;
            stalled_jump_due_q <= 1'b0;
            branch_seen_q <= 1'b0;
            closest_jump_due_q <= 1'b0;
            branch_writes_lc_q <= 1'b0;
            refetch_slot_q <= '0;
            legal_branch_due_q <= 1'b0;
            sequential_slots_q <= 1'b0;
            refetch_slots_q <= 1'b0;
            legal_link_pipe_q <= '0;
            target_issue_due_q <= 1'b0;
            e1_is_target_q <= 1'b0;
        end else if (defined) begin
            if (pipe_o.step)
                branch_stalled_q <= 1'b0;
            else if (e1_q.valid && stall_any && prev_stall_q && !prev_step_q)
                branch_stalled_q <= 1'b1;
            stalled_jump_due_q <= legal_branch_now && branch_stalled_q;
            branch_writes_lc_q <= legal_branch_now &&
                ((e1_writes[0].we && e1_writes[0].dst.idx == 5'd10) ||
                 (e1_writes[1].we && e1_writes[1].dst.idx == 5'd10) ||
                 (e1_writes[2].we && e1_writes[2].dst.idx == 5'd10));
            closest_jump_due_q <= legal_branch_now && branch_seen_q &&
                                  pipe_o.seq == prior_branch_seq_q + 4'd6;
            if (branch_now) begin
                prior_branch_seq_q <= pipe_o.seq;
                branch_seen_q <= legal_branch_now;
            end else if (pipe_o.iss && pipe_o.seq == prior_branch_seq_q + 4'd6)
                branch_seen_q <= 1'b0;
            refetch_slot_q <= e1_q.slot;
            legal_branch_due_q <= legal_branch_now;
            refetch_slots_q <= sequential_slots_q;
            if (pipe_o.step) begin
                legal_link_pipe_q <= {legal_link_pipe_q[1:0], legal_branch_now && e1_q.branch.link};
                e1_is_target_q <= pipe_o.iss && target_issue_due_q && d_pkt_i.pc == slot_target_q;
            end
            if (pipe_o.iss) begin
                target_issue_due_q <= !branch_now && sequential_slots_q && sequential_successor && next_slot_q == 5;
                if (branch_now)
                    sequential_slots_q <= legal_branch_now;
                else if (next_slot_q != 0)
                    sequential_slots_q <= sequential_slots_q && sequential_successor;
            end
        end
        if (defined && rst_n) begin
            CTRL_JUMP_1: cover (stalled_jump_due_q && fcmd_o.jump);
            CTRL_JUMP_2: cover (closest_jump_due_q && fcmd_o.jump);
            CTRL_JUMP_3: cover (branch_writes_lc_q && fcmd_o.jump);
        end
        CTRL_ZOL_REFETCH_2_SLOT_2: cover (slot_two_refetch);
        CTRL_ZOL_REFETCH_2_SLOT_2_TILE_RESET: cover (
            defined && $past(slot_two_refetch) && !rst_n &&
            !branch_due_q && !fcmd_o.jump && !fcmd_o.flush);
        if (defined && rst_n && refetch_q[1] && refetch_slots_q && fcmd_o.flush) begin
            CTRL_ZOL_REFETCH_2_SLOT_1: cover (refetch_slot_q == 1 && fcmd_o.jump && fcmd_o.slots == 4);
            CTRL_ZOL_REFETCH_2_SLOT_3: cover (refetch_slot_q == 3 && fcmd_o.jump && fcmd_o.slots == 2);
            CTRL_ZOL_REFETCH_2_SLOT_4: cover (refetch_slot_q == 4 && fcmd_o.jump && fcmd_o.slots == 1);
            CTRL_ZOL_REFETCH_2_SLOT_5: cover (refetch_slot_q == 5 && !fcmd_o.jump);
        end
    end

    logic [3:0] link_pipe_q, immediate_link_pipe_q;
    logic long_wait_q, stall_output_q;
    logic [3:0] stall_events_q, instruction_events_q;
    ct_iev_t category_events_q;
    logic pm_oor_q;
    wire link_at_e4 = link_pipe_q[3];
    wire link_wait = link_at_e4 && !link_valid_i;
    wire issue_ready = run_expected && !stall_any && !link_wait && d_pkt_i.valid &&
                       refetch_q == 0 && !sys_i.err;
    wire drain_can_step = run_expected && !stall_any && drain_age_q < 11;
    wire begin_error = run_expected && d_pkt_i.valid && sys_i.err &&
                       !draining_q && refetch_q == 0;
    wire left_e1 = pipe_o.step && e1_q.valid;

    always @(posedge clk) begin
        if (!rst_n || phase_next == RESET) begin
            seq_expected_q <= '0;
            last_issue_pc_q <= '0;
            link_pipe_q <= '0;
            immediate_link_pipe_q <= '0;
            done_left_q <= '0;
            draining_q <= 1'b0;
            error_cause_q <= 1'b0;
            drain_age_q <= '0;
            halted_expected_q <= 1'b0;
        end else if (defined) begin
            if (pipe_o.step) begin
                link_pipe_q <= {link_pipe_q[2:0], pipe_o.iss && br_i.link};
                immediate_link_pipe_q <= {immediate_link_pipe_q[2:0],
                                          pipe_o.iss && br_i.link && br_i.tsel == CT_BRT_IMM};
            end
            if (pipe_o.iss) begin
                seq_expected_q <= seq_expected_q + 1'b1;
                last_issue_pc_q <= d_pkt_i.pc;
                case (done_left_q)
                    0: if (sys_i.done) done_left_q <= 3'd4;
                    1: begin
                        done_left_q <= '0;
                        draining_q <= 1'b1;
                    end
                    default: done_left_q <= done_left_q - 1'b1;
                endcase
            end
            if (begin_error) begin
                draining_q <= 1'b1;
                error_cause_q <= 1'b1;
            end
            if (draining_q && pipe_o.step && drain_age_q < 11)
                drain_age_q <= drain_age_q + 1'b1;
            if (run_expected && draining_q && drain_age_q == 11 && (&idle_i))
                halted_expected_q <= 1'b1;
        end

        reset_q <= !rst_n;
        prev_step_q <= pipe_o.step;
        prev_iss_q <= pipe_o.iss;
        prev_stall_q <= stall_any;
        long_wait_q <= long_wait_expected;
        stall_output_q <= run_expected && stall_any;
        stall_events_q <= run_expected ? {stall_mem_expected, stall_lock_expected,
                                           stall_strm_expected, stall_casc_expected} : '0;
        instruction_events_q <= left_e1 ? e1_q.evt : 4'b0;
        category_events_q <= left_e1 ? e1_q.iev : '0;
        pm_oor_q <= left_e1 && e1_q.pc >= 20'h4000;

        if (reset_q)
            CTRL_RST_PORTS: assert (!core_rst_n_o && quiesce_o &&
                                   !fcmd_o.flush && !fcmd_o.jump &&
                                   !core_done_o && !core_error_halt_o && !core_stall_o &&
                                   zol_o == 1 && !lr_wr_o.we && long_wait_o == 0 &&
                                   pbus_en_o == 0 && cevt_o == '0 && core_enable_o == 0 &&
                                   cfg_ack_o == 0 && cfg_rdata_o == 0);

        if (defined) begin
            if (started_expected_q && !enable_expected_q)
                CTRL_PAUSE: assert (!pipe_o.iss && !pipe_o.step);
            if (!draining_q && done_left_q == 0)
                CTRL_ISS: assert (pipe_o.iss == issue_ready);
            if ((!draining_q && done_left_q != 0) || (draining_q && !error_cause_q))
                CTRL_DONE: assert (pipe_o.iss == (issue_ready && !draining_q));
            if (draining_q && error_cause_q)
                CTRL_ERR: assert (!pipe_o.iss && (pipe_o.step == drain_can_step));
            if (!draining_q || stall_any)
                CTRL_STEP: assert (pipe_o.step == pipe_o.iss);
            if (draining_q && !error_cause_q && !stall_any)
                CTRL_DRAIN: assert (pipe_o.step == drain_can_step);
            if (!draining_q && !d_pkt_i.valid)
                CTRL_BUBBLE: assert (!pipe_o.step);
            CTRL_SEQ: assert (pipe_o.seq == seq_expected_q);
            CTRL_LINK: assert (lr_wr_o.we == (link_at_e4 && link_valid_i) &&
                (!lr_wr_o.we || {lr_wr_o.dst, lr_wr_o.data[19:0], lr_wr_o.stg} ==
                 {CT_RC_SPC, 5'd4, link_pc_i, 4'd4}));
            if (link_wait && !draining_q)
                CTRL_LINK_HOLD: assert (!pipe_o.step);
            CTRL_HALT: assert ({core_done_o, core_error_halt_o} ==
                {halted_expected_q && !error_cause_q, halted_expected_q && error_cause_q});
            CTRL_EN_OUT: assert ({core_enable_o, pbus_en_o} == {enable_expected_q, pbus_expected_q});
            if (!reset_q) begin
                CTRL_LONG_WAIT: assert (long_wait_o == long_wait_q);
                CTRL_EVT_STALL: assert ({cevt_o.stall_mem, cevt_o.stall_lock,
                    cevt_o.stall_strm, cevt_o.stall_casc} == stall_events_q);
                CTRL_EVT_PKT: assert ({cevt_o.instr, cevt_o.iev, cevt_o.pm_oor} ==
                    {instruction_events_q, category_events_q, pm_oor_q});
                CTRL_STALL_OUT: assert (core_stall_o == stall_output_q);
            end
        end
    end

    logic [2:0] write_ls_ports, write_le_ports, write_lc_ports;
    for (genvar port = 0; port < 3; port++) begin : gen_destinations
        assign write_ls_ports[port] = e1_writes[port].we && e1_writes[port].dst.idx == 5'd0;
        assign write_le_ports[port] = e1_writes[port].we && e1_writes[port].dst.idx == 5'd8;
        assign write_lc_ports[port] = e1_writes[port].we && e1_writes[port].dst.idx == 5'd10;
    end

    ct_zol_t zol_expected_q;
    logic ls_defined_q, le_defined_q, lc_written_q, lc_defined_q;
    logic [31:0] ls_data, le_data, lc_data;
    always_comb begin
        ls_data = '0;
        le_data = '0;
        lc_data = '0;
        for (int port = 0; port < 3; port++) begin
            if (write_ls_ports[port]) ls_data = e1_writes[port].data;
            if (write_le_ports[port]) le_data = e1_writes[port].data;
            if (write_lc_ports[port]) lc_data = e1_writes[port].data;
        end
    end

    always @(posedge clk) begin
        if (!rst_n || phase_next == RESET) begin
            zol_expected_q <= 1;
            {ls_defined_q, le_defined_q, lc_defined_q} <= '1;
            lc_written_q <= 1'b0;
        end else if (defined) begin
            zol_expected_q.ls <= (left_e1 && (|write_ls_ports)) ? ls_data[19:0] : zol_o.ls;
            zol_expected_q.le <= (left_e1 && (|write_le_ports)) ? le_data[19:0] : zol_o.le;
            if (left_e1 && end_of_loop)
                zol_expected_q.lc <= zol_o.lc - 1'b1;
            else
                zol_expected_q.lc <= (left_e1 && (|write_lc_ports)) ? lc_data : zol_o.lc;
            ls_defined_q <= !left_e1 || write_ls_ports inside {3'b000, 3'b001, 3'b010, 3'b100};
            le_defined_q <= !left_e1 || write_le_ports inside {3'b000, 3'b001, 3'b010, 3'b100};
            lc_defined_q <= !left_e1 || (write_lc_ports inside {3'b000, 3'b001, 3'b010, 3'b100} &&
                            !(writes_zol && e1_q.pc == zol_o.le));
            lc_written_q <= left_e1 && (|write_lc_ports);
        end
        if (defined && !reset_q) begin
            CTRL_ZOL_WR: assert ((!ls_defined_q || zol_o.ls == zol_expected_q.ls) &&
                (!le_defined_q || zol_o.le == zol_expected_q.le) &&
                (!lc_written_q || !lc_defined_q || zol_o.lc == zol_expected_q.lc));
            if (lc_defined_q && !lc_written_q)
                CTRL_ZOL_DEC: assert (zol_o.lc == zol_expected_q.lc);
        end
    end

    function automatic logic [31:0] cfg_mask(input logic [19:0] addr);
        case (addr)
            20'h31100, 20'h31120, 20'h31130, 20'h31140, 20'h31150: return 32'h000fffff;
            20'h31160: return '1;
            20'h31170: return 32'h0fffffff;
            20'h31180: return 32'h007fffff;
            20'h32000: return 32'h00000003;
            20'h32004: return 32'h0038d7ff;
            20'h32038: return 32'h00000001;
            default: return '0;
        endcase
    endfunction

    logic [31:0] cfg_status, cfg_value;
    always_comb begin
        cfg_status = '0;
        cfg_status[21] = stall_i.pbus;
        cfg_status[20:19] = {core_done_o, core_error_halt_o};
        cfg_status[15:14] = {stall_i.mcd, stall_i.scd};
        cfg_status[12] = stall_i.ms;
        cfg_status[10] = stall_i.ss;
        cfg_status[9:2] = {stall_i.lock, stall_i.mem};
        cfg_status[1:0] = {phase_expected_q != RUN, run_expected};
        case (cfg_addr_i)
            20'h31100: cfg_value = {12'b0, last_issue_pc_q};
            20'h31120: cfg_value = {12'b0, sp_i};
            20'h31130: cfg_value = {12'b0, lr_i};
            20'h31140: cfg_value = {12'b0, zol_o.ls};
            20'h31150: cfg_value = {12'b0, zol_o.le};
            20'h31160: cfg_value = zol_o.lc;
            20'h31170: cfg_value = {4'b0, cr_i};
            20'h31180: cfg_value = {9'b0, sr_i};
            20'h32000: cfg_value = {30'b0, reset_field_q, enable_expected_q};
            20'h32004: cfg_value = cfg_status;
            20'h32038: cfg_value = {31'b0, pbus_expected_q};
            default: cfg_value = '0;
        endcase
    end

    wire data_response = cfg_ack_o && cfg_ack_expected_q && cfg_read_pending_q;
    wire [31:0] readable_bits = cfg_mask(cfg_addr_pending_q);
    wire [31:0] value_bits = readable_bits & (cfg_addr_pending_q == 20'h32004 ? ~32'd1 : '1);
    always @(posedge clk) begin
        prev_cfg_ack_q <= rst_n && cfg_ack_o;
        if (!rst_n) begin
            pbus_expected_q <= 1'b0;
            cfg_read_pending_q <= 1'b0;
            cfg_addr_pending_q <= '0;
            cfg_wdata_pending_q <= '0;
            cfg_read_model_q <= '0;
        end else if (cfg_accepted) begin
            cfg_read_pending_q <= !cfg_we_i;
            cfg_addr_pending_q <= cfg_addr_i;
            cfg_wdata_pending_q <= cfg_wdata_i;
            cfg_read_model_q <= cfg_value;
            if (cfg_we_i && cfg_addr_i == 20'h32038)
                pbus_expected_q <= cfg_wdata_i[0];
        end
        if (defined) begin
            if (prev_cfg_ack_q && !reset_q)
                CFG_ONCE: assert (!cfg_ack_o);
            if (data_response) begin
                CTRL_CFG_VAL: assert ((cfg_rdata_o & value_bits) == (cfg_read_model_q & value_bits));
                CFG_RAZ_WI: assert ((cfg_rdata_o & ~readable_bits) == 0);
                if (cfg_addr_pending_q == 20'h32004)
                    CTRL_RUN: assert (cfg_rdata_o[0] == cfg_read_model_q[0]);
            end else begin
                CFG_RDATA: assert (cfg_rdata_o == 0);
            end
        end
    end

    function automatic logic [4:0] packet_length(input logic [3:0] prefix);
        casez (prefix)
            4'b???0: return 5'd16;
            4'b?101: return 5'd6;
            4'b0001: return 5'd2;
            4'b1001: return 5'd4;
            4'b0011: return 5'd8;
            4'b1011: return 5'd10;
            4'b0111: return 5'd12;
            default: return 5'd14;
        endcase
    endfunction

    function automatic logic zero_padding(input ct_dpkt_t pkt);
        case (pkt.len)
            5'd2: return pkt.bits[127:16] == 0;
            5'd4: return pkt.bits[127:32] == 0;
            5'd6: return pkt.bits[127:48] == 0;
            5'd8: return pkt.bits[127:64] == 0;
            5'd10: return pkt.bits[127:80] == 0;
            5'd12: return pkt.bits[127:96] == 0;
            5'd14: return pkt.bits[127:112] == 0;
            default: return pkt.len == 5'd16;
        endcase
    endfunction

    logic fetch_started_q, flush_previous_q, jump_previous_q, fetch_hold_q;
    logic fetch_first_packet_q;
    logic [19:0] fetch_first_pc_q;
    logic link_pending_q, link_hold_q;
    logic [19:0] held_link_pc_q;
    logic [3:0] link_wait_q;
    logic decode_seen_q, decode_consistent;
    ct_dpkt_t previous_packet_q;
    ct_sys_ctl_t previous_sys_q;
    ct_iev_t previous_iev_q;

    ct_ctrl_decode_control decode_control (
        .bits_i(d_pkt_i.bits), .len_i(d_pkt_i.len),
        .br_i, .sys_i, .iev_i, .consistent_o(decode_consistent)
    );

    always @(posedge clk) begin
        // IF_RST is synchronous. A flush permits refill after its mandatory
        // empty cycle. A buffered D packet cannot be replaced while held.
        if (!rst_n || !core_rst_n_o) begin
            fetch_started_q <= 1'b0;
            flush_previous_q <= 1'b0;
            jump_previous_q <= 1'b0;
            fetch_hold_q <= 1'b0;
            fetch_first_packet_q <= 1'b0;
            link_pending_q <= 1'b0;
            link_hold_q <= 1'b0;
            link_wait_q <= '0;
            decode_seen_q <= 1'b0;
        end else if (defined) begin
            fetch_started_q <= fetch_started_q || fcmd_o.flush;
            flush_previous_q <= fcmd_o.flush;
            jump_previous_q <= fcmd_o.jump;
            fetch_hold_q <= d_pkt_i.valid && !pipe_o.iss && !fcmd_o.flush;
            if (d_pkt_i.valid) begin
                previous_packet_q <= d_pkt_i;
                previous_sys_q <= sys_i;
                previous_iev_q <= iev_i;
                decode_seen_q <= 1'b1;
                fetch_first_packet_q <= 1'b0;
            end
            if (fcmd_o.flush) begin
                fetch_first_pc_q <= fcmd_o.pc;
                fetch_first_packet_q <= 1'b1;
            end
            if (fcmd_o.jump || fcmd_o.flush)
                link_pending_q <= fcmd_o.jump;
            link_hold_q <= link_valid_i && !fcmd_o.jump && !fcmd_o.flush;
            held_link_pc_q <= link_pc_i;
            if (!link_pending_q || fcmd_o.jump || fcmd_o.flush || link_valid_i)
                link_wait_q <= '0;
            else if (link_wait_q != 4'd8)
                link_wait_q <= link_wait_q + 1'b1;
        end

        if (!rst_n || !core_rst_n_o || phase_expected_q == RESET) begin
            env_hold_q <= 1'b0;
        end else if (defined) begin
            env_hold_q <= e1_q.valid && !pipe_o.step;
            env_a_q <= a_i;
            env_bp_q <= bp_i;
            env_lr_q <= lr_i;
            env_wr_q <= e1_writes;
        end

`ifndef NO_ENV_ASSUME
`ifndef NO_FETCH_DECODE_OPND_ASSUME
        if (defined) begin
            CTRL_ENV_FETCH: assume (
                ((fetch_started_q && !flush_previous_q) || !d_pkt_i.valid) &&
                (!fetch_hold_q || d_pkt_i == previous_packet_q) &&
                (!d_pkt_i.valid || (d_pkt_i.len == packet_length(d_pkt_i.bits[3:0]) &&
                     zero_padding(d_pkt_i) &&
                     (!fetch_first_packet_q || d_pkt_i.pc == fetch_first_pc_q))) &&
                ((link_pending_q && !jump_previous_q && !flush_previous_q) || !link_valid_i) &&
                (!link_hold_q || (link_valid_i && link_pc_i == held_link_pc_q)));
            if (d_pkt_i.valid)
                CTRL_ENV_DEC: assume (decode_consistent &&
                    (!decode_seen_q || previous_packet_q.bits != d_pkt_i.bits ||
                     (previous_sys_q.err == sys_i.err &&
                      (sys_i.err || ({previous_sys_q, previous_iev_q} == {sys_i, iev_i})))));
            if (rst_n && core_rst_n_o && phase_expected_q != RESET)
                CTRL_ENV_OPND: assume (
                    (e1_q.valid || !writes_zol) &&
                    (!env_hold_q || pipe_o.step ||
                     {a_i, bp_i, lr_i, e1_writes} == {env_a_q, env_bp_q, env_lr_q, env_wr_q}));
        end
`endif
`endif
    end

    logic [1:0] soft_clear_in_quiesce_q;
    always @(posedge clk) begin
        if (!rst_n || soft_reset_start) begin
            soft_clear_in_quiesce_q <= '0;
        end else if (defined && soft_reset_active_q && phase_expected_q == QUIESCE &&
                     control_write && !cfg_wdata_i[1]) begin
            soft_clear_in_quiesce_q[quiesce_previous_q] <= 1'b1;
        end

        if (defined && rst_n) begin
            if (soft_reset_active_q && phase_expected_q == RUN && !reset_field_q &&
                core_rst_n_o && !quiesce_o) begin
                CTRL_SOFT_RST_1_CLEAR_FIRST: cover (soft_clear_in_quiesce_q[0]);
                CTRL_SOFT_RST_1_CLEAR_LATER: cover (soft_clear_in_quiesce_q[1]);
            end
            CTRL_RST_1_TILE_ONLY: cover (
                $past(reset_q) && $past(rst_n) &&
                !$past(cfg_req_i, 2) && !$past(cfg_req_i) && !cfg_req_i &&
                !soft_reset_active_q && !core_rst_n_o && quiesce_o);
            CTRL_RST_1_SOFT_INTERRUPTED: cover (
                $past(defined && !rst_n && soft_reset_active_q &&
                      phase_expected_q == QUIESCE) &&
                !soft_reset_active_q && !core_rst_n_o && quiesce_o);
        end
    end

    logic [3:0] phase_age_q;
    logic [3:0] reset_set_age_q;
    logic any_packet_seen_q;
    logic [3:0] drain_wait_q;
    logic [2:0] soft_origin_q;
    logic [2:0] start_origin_q;
    logic [7:0] pause_origin_q;
    logic [3:0] pause_drain_age_q;
    logic paused_q, soft_restarted_q;
    logic [1:0] bubble_age_q, event_wait_q;
    logic prior_e1_wrote_lc_q, crossed_slot_line_q;
    logic [2:0] e1_done_tail_q, consecutive_writers_q;
    logic [3:0] refetch_row_q;
    logic refetch_stall_q, refetch_blocked_error_q;
    logic [3:0] done_cases_q;
    logic drain_idle_early_q, drain_idle_late_q;
    logic [1:0] link_arrival_q;
    logic link_ready_previous_q;
    logic [3:0] prev_seq_q;
    logic [3:0] previous_instruction_event_q;

    wire cover_live = defined && rst_n;
    wire e1_held = e1_q.valid && !pipe_o.step;
    wire both_stall_cycles = stall_any && prev_stall_q && !prev_step_q;
    wire [6:0] issue_conditions = {run_expected, !stall_any, !link_wait, d_pkt_i.valid,
                                   refetch_q == 0, !draining_q, !sys_i.err};
    wire call_link_rises = link_at_e4 && link_valid_i && !link_ready_previous_q;
    wire halt_visible = core_done_o || core_error_halt_o;
    wire write_lc_now = left_e1 && (|write_lc_ports);
    wire stable_core_reset = phase_expected_q == RESET && !core_rst_n_o &&
                             !pipe_o.step && !pipe_o.iss && pipe_o.seq == 0;

    always @(posedge clk) begin
        if (!rst_n) begin
            soft_origin_q <= '0;
            start_origin_q <= '0;
            soft_restarted_q <= 1'b0;
            phase_age_q <= '0;
        end else if (defined) begin
            if (phase_expected_q != phase_next)
                phase_age_q <= '0;
            else if (phase_age_q != 15)
                phase_age_q <= phase_age_q + 1'b1;
            if (soft_reset_start) begin
                soft_origin_q <= {run_expected, halted_expected_q,
                                  started_expected_q && !enable_expected_q && !halted_expected_q};
                soft_restarted_q <= seq_expected_q != 0;
            end
            if (start_now && soft_reset_active_q)
                soft_origin_q <= '0;
            if (pipe_o.iss)
                soft_restarted_q <= 1'b0;
            if (control_write && !started_expected_q && cfg_wdata_i[0] && !cfg_wdata_i[1]) begin
                start_origin_q <= {reset_field_q && !enable_expected_q,
                                   !reset_field_q && !enable_expected_q && phase_expected_q == RUN,
                                   phase_expected_q == RESET && enable_expected_q && reset_field_q};
            end
            if (start_due_q)
                start_origin_q <= '0;
        end

        if (!rst_n || phase_next == RESET) begin
            pause_origin_q <= '0;
            pause_drain_age_q <= '0;
            paused_q <= 1'b0;
            bubble_age_q <= '0;
            event_wait_q <= '0;
            prior_e1_wrote_lc_q <= 1'b0;
            crossed_slot_line_q <= 1'b0;
            e1_done_tail_q <= '0;
            consecutive_writers_q <= '0;
            refetch_row_q <= '0;
            refetch_stall_q <= 1'b0;
            refetch_blocked_error_q <= 1'b0;
            done_cases_q <= '0;
            drain_idle_early_q <= 1'b0;
            drain_idle_late_q <= 1'b0;
            drain_wait_q <= '0;
            link_arrival_q <= '0;
            link_ready_previous_q <= 1'b0;
            prev_seq_q <= '0;
            previous_instruction_event_q <= '0;
        end else if (defined) begin
            if (control_write && run_expected && !cfg_wdata_i[0] && !cfg_wdata_i[1]) begin
                pause_origin_q <= {e1_q.valid && branch_taken && !pipe_o.step,
                                   branch_now, branch_due_q, refetch_now, refetch_q[0],
                                   refetch_q[1], draining_q, stall_any};
                paused_q <= 1'b0;
            end else if (!enable_expected_q && pause_origin_q != 0 && !pipe_o.step &&
                         pipe_o.seq == prev_seq_q) begin
                if (!paused_q)
                    pause_drain_age_q <= drain_age_q;
                paused_q <= 1'b1;
            end else if (run_expected && pipe_o.step) begin
                paused_q <= 1'b0;
                pause_origin_q <= '0;
            end
            if (run_expected && !draining_q && !d_pkt_i.valid && !pipe_o.step && !fcmd_o.flush) begin
                if (prev_iss_q || bubble_age_q == 1)
                    bubble_age_q <= bubble_age_q + 1'b1;
            end else
                bubble_age_q <= '0;
            if (e1_held && e1_q.evt != 0 && stall_any) begin
                if (event_wait_q != 3)
                    event_wait_q <= event_wait_q + 1'b1;
            end else
                event_wait_q <= '0;
            if (pipe_o.step) begin
                prior_e1_wrote_lc_q <= write_lc_now;
                e1_done_tail_q <= pipe_o.iss ? done_left_q : 3'd0;
                if (!left_e1 || !writes_zol)
                    consecutive_writers_q <= '0;
                else if (consecutive_writers_q != 3)
                    consecutive_writers_q <= consecutive_writers_q + 1'b1;
            end
            if (branch_now)
                crossed_slot_line_q <= 1'b0;
            if (pipe_o.iss && (legal_branch_now || (next_slot_q != 0 && sequential_slots_q && sequential_successor)) &&
                (5'(d_pkt_i.pc[3:0]) + d_pkt_i.len > 5'd16))
                crossed_slot_line_q <= 1'b1;

            if (refetch_q[0]) begin
                refetch_stall_q <= stall_any;
                if (!e1_q.valid)
                    refetch_row_q <= 0;
                else if (e1_q.slot != 0)
                    refetch_row_q <= {1'b0, e1_q.slot};
                else if (end_of_loop)
                    refetch_row_q <= 6;
                else
                    refetch_row_q <= 7;
            end
            if (refetch_q != 0 && d_pkt_i.valid && sys_i.err)
                refetch_blocked_error_q <= 1'b1;
            if (pipe_o.iss)
                refetch_blocked_error_q <= 1'b0;
            if (e1_done_tail_q != 0 && legal_branch_now)
                done_cases_q[0] <= 1'b1;
            if (e1_done_tail_q != 0 && left_e1 && end_of_loop)
                done_cases_q[1] <= 1'b1;
            if (pipe_o.iss && done_left_q != 0 && sys_i.done)
                done_cases_q[2] <= 1'b1;
            if (draining_q && !error_cause_q && drain_age_q == 0 && d_pkt_i.valid && sys_i.err)
                done_cases_q[3] <= 1'b1;
            if (draining_q && drain_age_q == 0 && (&idle_i))
                drain_idle_early_q <= 1'b1;
            if (draining_q && drain_age_q == 11 && !(&idle_i) && drain_wait_q != 15)
                drain_wait_q <= drain_wait_q + 1'b1;
            if (draining_q && drain_wait_q >= 4 && (&idle_i))
                drain_idle_late_q <= 1'b1;
            if (!link_at_e4 || pipe_o.step)
                link_arrival_q <= '0;
            else if (!link_valid_i && !stall_any && run_expected && !draining_q)
                link_arrival_q[0] <= 1'b1;
            else if (link_valid_i && stall_any && run_expected && !draining_q)
                link_arrival_q[1] <= 1'b1;
            link_ready_previous_q <= link_at_e4 && link_valid_i;
            prev_seq_q <= pipe_o.seq;
            previous_instruction_event_q <= cevt_o.instr;
        end
    end

    always @(posedge clk) begin
        if (cover_live) begin
            CTRL_ENV_FETCH_1: cover (pipe_o.iss && $past(pipe_o.iss) && $past(pipe_o.iss, 2) && pipe_o.seq >= 2);
            CTRL_ENV_FETCH_2: cover (pipe_o.iss && bubble_age_q != 0);
            CTRL_ENV_FETCH_3: cover (link_wait_q == 8 && link_valid_i && legal_link_pipe_q[2]);
            CTRL_ENV_OPND_1: cover (e1_held && both_stall_cycles && env_hold_q &&
                {a_i, bp_i, lr_i, e1_writes} == {env_a_q, env_bp_q, env_lr_q, env_wr_q});
            CTRL_ENV_STALL_2: cover (run_expected && (|stall_i.mem) && (|stall_i.lock));
            CTRL_PHASE_1_RESET_RUN: cover (phase_expected_q == RESET && phase_next == RUN);
            CTRL_PHASE_1_RUN_QUIESCE: cover (phase_expected_q == RUN && phase_next == QUIESCE);
            CTRL_PHASE_1_QUIESCE_RESET: cover (phase_expected_q == QUIESCE && phase_next == RESET);
            CTRL_PHASE_2: cover (phase_expected_q == RESET && reset_field_q && reset_set_age_q >= 8);
            CTRL_PHASE_3_EARLIEST: cover (phase_expected_q == QUIESCE && phase_next == RESET && phase_age_q == 1);
            CTRL_PHASE_3_LATE: cover (phase_expected_q == QUIESCE && phase_next == RESET && phase_age_q >= 8);
            CTRL_RST_OUT_1_RESET: cover (phase_expected_q == RESET && !core_rst_n_o && quiesce_o);
            CTRL_RST_OUT_1_RUN: cover (phase_expected_q == RUN && core_rst_n_o && !quiesce_o);
            CTRL_RST_OUT_1_QUIESCE: cover (phase_expected_q == QUIESCE && core_rst_n_o && quiesce_o);
            CTRL_SOFT_RST_2_RUNNING: cover (soft_reset_active_q && start_now && soft_origin_q[2]);
            CTRL_SOFT_RST_2_HALTED: cover (soft_reset_active_q && start_now && soft_origin_q[1]);
            CTRL_SOFT_RST_2_PAUSED: cover (soft_reset_active_q && start_now && soft_origin_q[0]);
            CTRL_START_1: cover (start_due_q && fcmd_o.flush && start_origin_q[2]);
            CTRL_START_2: cover (start_due_q && fcmd_o.flush && start_origin_q[1]);
            CTRL_START_3: cover (start_due_q && fcmd_o.flush && start_origin_q[0]);
            CTRL_STEP_1_STALLED: cover (draining_q && run_expected && stall_any && !pipe_o.step && drain_age_q < 11);
            CTRL_STEP_1_MOVING: cover (draining_q && pipe_o.step && !stall_any);
            CTRL_BUBBLE_1_SINGLE: cover (pipe_o.iss && bubble_age_q == 1);
            CTRL_BUBBLE_1_MULTIPLE: cover (pipe_o.iss && bubble_age_q == 2);
            CTRL_SEQ_1: cover (prev_iss_q && prev_seq_q == 15 && pipe_o.seq == 0);
            CTRL_SEQ_2: cover (draining_q && pipe_o.step && pipe_o.seq == prev_seq_q && !prev_iss_q);
            CTRL_SEQ_3: cover (soft_restarted_q && pipe_o.iss && pipe_o.seq == 0);
            CTRL_LINK_1_DIRECT: cover (lr_wr_o.we && legal_link_pipe_q[2] && immediate_link_pipe_q[3]);
            CTRL_LINK_1_INDIRECT: cover (lr_wr_o.we && legal_link_pipe_q[2] && !immediate_link_pipe_q[3]);
            CTRL_LINK_2: cover (lr_wr_o.we && legal_link_pipe_q[2] && crossed_slot_line_q);
            CTRL_LINK_HOLD_1_EARLY: cover (legal_link_pipe_q[2] && pipe_o.step && link_valid_i &&
                link_arrival_q[1] && !link_arrival_q[0]);
            CTRL_LINK_HOLD_1_READY: cover (legal_link_pipe_q[2] && call_link_rises && pipe_o.step &&
                !link_arrival_q[0] && !link_arrival_q[1]);
            CTRL_LINK_HOLD_1_LATE: cover (legal_link_pipe_q[2] && pipe_o.step && link_valid_i && link_arrival_q[0]);
            CTRL_LINK_HOLD_2: cover (legal_link_pipe_q[2] && draining_q && !link_valid_i && pipe_o.step && !lr_wr_o.we);
            CTRL_ZOL_WR_2: cover (e1_held && both_stall_cycles && writes_zol && zol_o == zol_expected_q);
            CTRL_ZOL_DEC_2: cover (e1_held && both_stall_cycles && end_of_loop);
            CTRL_ZOL_DEC_3: cover (left_e1 && end_of_loop && prior_e1_wrote_lc_q);
            CTRL_ZOL_REFETCH_1_EMPTY: cover (refetch_q[1] && fcmd_o.flush && refetch_row_q == 0 && !fcmd_o.jump);
            CTRL_ZOL_REFETCH_1_SLOT5: cover (refetch_q[1] && refetch_pc_defined_q &&
                refetch_slots_q && fcmd_o.flush && refetch_row_q == 5 && !fcmd_o.jump);
            CTRL_ZOL_REFETCH_1_SLOT: cover (refetch_q[1] && refetch_pc_defined_q &&
                refetch_slots_q && fcmd_o.flush && refetch_row_q inside {[1:4]} && fcmd_o.jump);
            CTRL_ZOL_REFETCH_1_LOOP: cover (refetch_q[1] && refetch_pc_defined_q &&
                fcmd_o.flush && refetch_row_q == 6 && !fcmd_o.jump);
            CTRL_ZOL_REFETCH_1_NEXT: cover (refetch_q[1] && refetch_pc_defined_q &&
                fcmd_o.flush && refetch_row_q == 7 && !fcmd_o.jump);
            CTRL_ZOL_REFETCH_3: cover (legal_branch_due_q && refetch_q[0] && fcmd_o.jump && !fcmd_o.flush);
            CTRL_ZOL_REFETCH_4_TWO: cover (consecutive_writers_q == 2 && refetch_q[1] && fcmd_o.flush);
            CTRL_ZOL_REFETCH_4_THREE: cover (consecutive_writers_q == 3 && refetch_q[1] && fcmd_o.flush);
            CTRL_ZOL_REFETCH_5_FIRST: cover (refetch_q[1] && fcmd_o.flush && refetch_stall_q);
            CTRL_ZOL_REFETCH_5_SECOND: cover (refetch_q[1] && fcmd_o.flush && stall_any);
            CTRL_ZOL_REFETCH_5_BOTH: cover (refetch_q[1] && fcmd_o.flush && refetch_stall_q && stall_any);
            CTRL_ZOL_REFETCH_6: cover (refetch_q[1] && fcmd_o.flush && draining_q);
            CTRL_CMD_IDLE_1_RUN: cover (run_expected && !start_due_q && !branch_due_q &&
                !refetch_q[1] && !fcmd_o.flush && !fcmd_o.jump);
            CTRL_CMD_IDLE_1_RESET: cover (phase_expected_q == RESET && !fcmd_o.flush && !fcmd_o.jump);
            CTRL_CMD_IDLE_1_QUIESCE: cover (phase_expected_q == QUIESCE &&
                !refetch_q[1] && !fcmd_o.flush && !fcmd_o.jump);
            CTRL_DONE_1_JUMP: cover (core_done_o && done_cases_q[0]);
            CTRL_DONE_1_LOOP: cover (core_done_o && done_cases_q[1]);
            CTRL_DONE_1_SECOND_DONE: cover (core_done_o && done_cases_q[2]);
            CTRL_DONE_2: cover (core_done_o && done_cases_q[3]);
            CTRL_ERR_1: cover (begin_error && seq_expected_q == 0 && !any_packet_seen_q);
            CTRL_ERR_2: cover (begin_error && sequential_slots_q && next_slot_q != 0);
            CTRL_ERR_4: cover (refetch_blocked_error_q && pipe_o.iss && !draining_q && !halt_visible);
            CTRL_HALT_1_EARLY_IDLE: cover (halt_visible && drain_idle_early_q);
            CTRL_HALT_1_LATE_IDLE: cover (halt_visible && drain_idle_late_q);
            CTRL_HALT_2_DONE: cover (core_done_o && !core_error_halt_o);
            CTRL_HALT_2_ERR: cover (core_error_halt_o && !core_done_o);
            CTRL_LONG_WAIT_2_MEM: cover ($past(defined && rst_n && stall_i == ct_stall_t'(15'h4000)) && !long_wait_o);
            CTRL_LONG_WAIT_2_VEC: cover ($past(defined && rst_n && stall_i == ct_stall_t'(15'h0001)) && !long_wait_o);
            CTRL_EVT_STALL_2: cover ($past(defined && rst_n && started_expected_q && !enable_expected_q && stall_any) &&
                {cevt_o.stall_mem, cevt_o.stall_lock, cevt_o.stall_strm, cevt_o.stall_casc} == 0);
            CTRL_EVT_RUN_1_START: cover (cevt_o.active && $past(start_due_q) && !$past(cevt_o.active));
            CTRL_EVT_RUN_1_PAUSE: cover (cevt_o.disabled && $past(cevt_o.active) && started_expected_q && !enable_expected_q);
            CTRL_EVT_RUN_1_HALT: cover (cevt_o.disabled && $past(cevt_o.active) && halt_visible);
            CTRL_EVT_PKT_1: cover ($past(left_e1 && event_wait_q >= 2) && cevt_o.instr != 0 &&
                previous_instruction_event_q == 0 && $past(cevt_o.instr, 2) == 0);
            CTRL_EVT_PKT_3_LAST_IN_RANGE: cover ($past(defined && rst_n && left_e1 && e1_is_target_q &&
                e1_q.pc == 20'h3ffe) && !cevt_o.pm_oor);
            CTRL_EVT_PKT_3_FIRST_OOR: cover ($past(defined && rst_n && left_e1 && e1_is_target_q &&
                e1_q.pc == 20'h4000) && cevt_o.pm_oor);
            CTRL_STALL_OUT_1_STALL: cover (core_stall_o && $past(defined && rst_n && run_expected && stall_any));
            CTRL_STALL_OUT_1_NO_STALL: cover (!core_stall_o && $past(defined && rst_n && run_expected && !stall_any));
            CTRL_STALL_OUT_1_DISABLED: cover (!core_stall_o && $past(defined && rst_n && !run_expected && stall_any));
            CTRL_EN_OUT_1_DISABLE_CORE: cover (cfg_ack_expected_q && cfg_addr_pending_q == 20'h32000 && !cfg_read_pending_q && !core_enable_o);
            CTRL_EN_OUT_1_ENABLE_CORE: cover (cfg_ack_expected_q && cfg_addr_pending_q == 20'h32000 && !cfg_read_pending_q && core_enable_o);
            CTRL_EN_OUT_1_DISABLE_PBUS: cover (cfg_ack_expected_q && cfg_addr_pending_q == 20'h32038 && !cfg_read_pending_q && !pbus_en_o);
            CTRL_EN_OUT_1_ENABLE_PBUS: cover (cfg_ack_expected_q && cfg_addr_pending_q == 20'h32038 && !cfg_read_pending_q && pbus_en_o);
            CTRL_CORE_RST_1: cover (stable_core_reset && soft_reset_active_q && $past(stable_core_reset) && phase_age_q >= 3);

            if (pipe_o.iss && e1_q.valid && e1_q.slot == 0 && e1_q.pc != zol_o.le) begin
                // CT_BR_ALWAYS has no untaken case.
                CTRL_BR_COND_1_ALWAYS: cover (e1_q.branch.kind == CT_BR_ALWAYS);
                CTRL_BR_COND_1_Z_TAKEN: cover (e1_q.branch.kind == CT_BR_Z && a_i == 0);
                CTRL_BR_COND_1_Z_NOT_TAKEN: cover (e1_q.branch.kind == CT_BR_Z && a_i != 0);
                CTRL_BR_COND_1_NZ_TAKEN: cover (e1_q.branch.kind == CT_BR_NZ && a_i != 0);
                CTRL_BR_COND_1_NZ_NOT_TAKEN: cover (e1_q.branch.kind == CT_BR_NZ && a_i == 0);
                CTRL_BR_COND_2_HIGH_BIT: cover (e1_q.branch.kind == CT_BR_NZ && a_i == 32'h80000000);
                CTRL_BR_TARGET_1_IMM: cover (legal_branch_now && e1_q.branch.tsel == CT_BRT_IMM);
                CTRL_BR_TARGET_1_P: cover (legal_branch_now && e1_q.branch.tsel == CT_BRT_P);
                CTRL_BR_TARGET_1_LR: cover (legal_branch_now && e1_q.branch.tsel == CT_BRT_LR);
            end
        end
        if (defined && !rst_n) begin
            CTRL_RST_1_RESET: cover (phase_expected_q == RESET);
            CTRL_RST_1_RUN: cover (phase_expected_q == RUN);
            CTRL_RST_1_QUIESCE: cover (phase_expected_q == QUIESCE);
        end
    end

    localparam logic [127:0] NOP_PACKAGE = 128'h0001;
    localparam logic [127:0] DONE_PACKAGE = 128'h10000819;
    logic [1:0] replay_run_q;
    logic [2:0] replay_words_q;
    logic replay_valid_q;
    wire replay_entry = d_pkt_i.pc == 20'(START_PC) && d_pkt_i.bits == NOP_PACKAGE;
    wire replay_next = d_pkt_i.pc == 20'(START_PC + 2) && d_pkt_i.bits == DONE_PACKAGE;
    wire replay_tail = d_pkt_i.pc == 20'(START_PC + 2) + (20'(replay_words_q) << 1) &&
                       d_pkt_i.bits == NOP_PACKAGE;

    always @(posedge clk) begin
        if (!rst_n) begin
            replay_run_q <= '0;
            reset_set_age_q <= '0;
        end else if (defined) begin
            if (phase_expected_q != RESET || !reset_field_q)
                reset_set_age_q <= '0;
            else if (reset_set_age_q != 15)
                reset_set_age_q <= reset_set_age_q + 1'b1;
            if (soft_reset_start && replay_valid_q && replay_words_q == 6)
                replay_run_q <= 2'd1;
            if (soft_reset_active_q && stable_core_reset && replay_run_q == 1)
                replay_run_q <= 2'd2;
        end
        if (!rst_n || phase_next == RESET) begin
            any_packet_seen_q <= 1'b0;
            replay_words_q <= '0;
            replay_valid_q <= 1'b1;
        end else if (defined && pipe_o.iss) begin
            any_packet_seen_q <= 1'b1;
            if (replay_words_q < 6)
                replay_words_q <= replay_words_q + 1'b1;
            if ((replay_words_q == 0 && !replay_entry) || (replay_words_q == 1 && !replay_next) ||
                (replay_words_q inside {[2:5]} && !replay_tail))
                replay_valid_q <= 1'b0;
        end
        CTRL_SOFT_RST_3: cover (cover_live && replay_run_q == 2 && replay_valid_q && replay_words_q == 6 && core_done_o);
    end

    // Representative machine encodings for the instruction-class event bits.
    // Call and return use the decoded controls, which the decoder checks.
    ct_iev_t class_example, class_in_e1_q, class_advanced_q;
    always_comb begin
        class_example = '0;
        class_example.call = br_i.link;
        class_example.ret = br_i.kind == CT_BR_ALWAYS && br_i.tsel == CT_BRT_LR;
        case (d_pkt_i.bits)
            128'h180c06d9: class_example.vec = 1'b1;    // vmov x0, x0
            128'h00028059: class_example.load = 1'b1;   // lda r0, [p0, #0]
            128'h08028019: class_example.store = 1'b1;  // st r0, [p0, #0]
            128'h00018019: class_example.sget = 1'b1;   // mov r0, SS
            128'h081e0019: class_example.sput = 1'b1;   // mov MS, r0
            128'h00000099: class_example.cget = 1'b1;   // vmov x0, SCD
            128'h087c0099: class_example.cput = 1'b1;   // vmov MCD, x0
            128'h10020219: class_example.acq = 1'b1;    // acq #0, r0
            128'h10000219: class_example.rel = 1'b1;    // rel #0, r0
            default: begin end
        endcase
    end

    always @(posedge clk) begin
        if (!rst_n || phase_next == RESET) begin
            class_in_e1_q <= '0;
            class_advanced_q <= '0;
        end else if (defined) begin
            if (pipe_o.step)
                class_in_e1_q <= pipe_o.iss ? class_example : '0;
            class_advanced_q <= left_e1 ? class_in_e1_q : '0;
        end
    end

    localparam int CFG_REG_COUNT = 11;
    localparam logic [CFG_REG_COUNT-1:0][19:0] CFG_REGISTERS = {
        20'h32038, 20'h32004, 20'h32000, 20'h31180, 20'h31170, 20'h31160,
        20'h31150, 20'h31140, 20'h31130, 20'h31120, 20'h31100
    };
    logic [3:0] cfg_snapshot_index_q;
    logic [CFG_REG_COUNT-1:0][31:0] cfg_snapshot_q, cfg_current_values;
    logic snapshot_active_q, ever_ran_q;
    logic [1:0] cfg_idle_age_q;
    logic [19:0] cfg_last_addr_q;
    logic [31:0] cfg_last_write_q;
    logic cfg_last_was_write_q;
    logic read_after_write_q;

    always_comb begin
        cfg_current_values = {
            {31'b0, pbus_expected_q}, cfg_status, {30'b0, reset_field_q, enable_expected_q},
            {9'b0, sr_i}, {4'b0, cr_i}, zol_o.lc, {12'b0, zol_o.le}, {12'b0, zol_o.ls},
            {12'b0, lr_i}, {12'b0, sp_i}, {12'b0, last_issue_pc_q}
        };
    end

    always @(posedge clk) begin
        if (!rst_n || phase_next == RESET) begin
            snapshot_active_q <= 1'b0;
            ever_ran_q <= 1'b0;
            cfg_snapshot_index_q <= '0;
        end else if (defined) begin
            ever_ran_q <= ever_ran_q || run_expected;
            if (enable_expected_q || !started_expected_q || !ever_ran_q) begin
                snapshot_active_q <= 1'b0;
                cfg_snapshot_index_q <= '0;
            end else if (!snapshot_active_q || cfg_current_values != cfg_snapshot_q) begin
                snapshot_active_q <= 1'b1;
                cfg_snapshot_q <= cfg_current_values;
                cfg_snapshot_index_q <= '0;
            end else if (data_response && cfg_snapshot_index_q < 4'(CFG_REG_COUNT) &&
                         cfg_addr_pending_q == CFG_REGISTERS[cfg_snapshot_index_q] &&
                         cfg_rdata_o == cfg_snapshot_q[cfg_snapshot_index_q]) begin
                cfg_snapshot_index_q <= cfg_snapshot_index_q + 1'b1;
            end
        end
        if (!rst_n) begin
            cfg_idle_age_q <= '0;
            cfg_last_addr_q <= '0;
            cfg_last_write_q <= '0;
            cfg_last_was_write_q <= 1'b0;
            read_after_write_q <= 1'b0;
        end else if (defined) begin
            read_after_write_q <= cfg_accepted && !cfg_we_i && prev_cfg_ack_q &&
                cfg_last_was_write_q && cfg_last_addr_q == cfg_addr_i && cfg_addr_i == 20'h32038;
            if (cfg_ack_o) begin
                cfg_idle_age_q <= 2'd1;
                cfg_last_addr_q <= cfg_addr_pending_q;
                cfg_last_write_q <= cfg_wdata_pending_q;
                cfg_last_was_write_q <= !cfg_read_pending_q;
            end else if (!cfg_req_i && cfg_idle_age_q inside {1, 2})
                cfg_idle_age_q <= cfg_idle_age_q + 1'b1;
            else if (cfg_req_i)
                cfg_idle_age_q <= '0;
        end
        if (cover_live) begin
            CTRL_CFG_LAT_1: cover (read_after_write_q && data_response && cfg_rdata_o == cfg_read_model_q);
            CTRL_CFG_VAL_2: cover (snapshot_active_q && !enable_expected_q &&
                cfg_snapshot_index_q == 4'(CFG_REG_COUNT) && cfg_current_values == cfg_snapshot_q);
            CFG_ENV_HOLD_1_WAIT: cover (cfg_accepted && !cfg_ack_o);
            CFG_ENV_HOLD_1_ACK: cover (cfg_ack_expected_q && cfg_ack_o && cfg_req_i &&
                {cfg_we_i, cfg_addr_i, cfg_wdata_i} == {!cfg_read_pending_q, cfg_addr_pending_q, cfg_wdata_pending_q});
            CFG_ENV_ADDR_1_RANGE0_FIRST: cover (cfg_accepted && cfg_addr_i == 20'h30000);
            CFG_ENV_ADDR_1_RANGE0_LAST: cover (cfg_accepted && cfg_addr_i == 20'h314fc);
            CFG_ENV_ADDR_1_RANGE1_FIRST: cover (cfg_accepted && cfg_addr_i == 20'h31600);
            CFG_ENV_ADDR_1_RANGE1_LAST: cover (cfg_accepted && cfg_addr_i == 20'h32ffc);
            CFG_ACK_1: cover (cfg_ack_expected_q && cfg_ack_o && !prev_cfg_ack_q);
            CFG_ONCE_1_DIFFERENT: cover (cfg_accepted && prev_cfg_ack_q && cfg_addr_i != cfg_last_addr_q);
            CFG_ONCE_1_IDENTICAL: cover (cfg_accepted && prev_cfg_ack_q &&
                {cfg_we_i, cfg_addr_i, cfg_wdata_i} == {cfg_last_was_write_q, cfg_last_addr_q, cfg_last_write_q});
            CFG_ONCE_3: cover (cfg_idle_age_q == 3 && !cfg_ack_o && !cfg_req_i);
            CFG_RDATA_1: cover (data_response && cfg_rdata_o != 0);
            CFG_RDATA_2: cover (cfg_ack_expected_q && cfg_ack_o && !cfg_read_pending_q && cfg_rdata_o == 0);
        end
        if (defined && !rst_n && $past(defined && rst_n)) begin
            CFG_ENV_HOLD_2: cover (cfg_ack_expected_q && cfg_ack_o && !cfg_req_i);
            CFG_ONCE_2: cover (prev_cfg_ack_q && cfg_req_i && $past(cfg_req_i) && !cfg_ack_o);
            CFG_RDATA_3: cover (data_response && cfg_rdata_o != 0);
        end
    end

`ifdef COVER_SNAPSHOT_SEQUENCE
    // Exercise an ordered read of the whole register group after pausing two NOPs.
    logic [5:0] debug_cycle_q = '0;
    wire debug_start = debug_cycle_q inside {1, 2};
    wire debug_pause = debug_cycle_q inside {9, 10};
    wire debug_reads = debug_cycle_q inside {[11:32]};
    wire [3:0] debug_register = 4'((debug_cycle_q - 6'd11) >> 1);
    always @(posedge clk) begin
        if (debug_cycle_q != 6'd35)
            debug_cycle_q <= debug_cycle_q + 1'b1;
        assume (rst_n == (debug_cycle_q != 0));
        assume (cfg_req_i == (debug_start || debug_pause || debug_reads));
        if (debug_start || debug_pause)
            assume (cfg_we_i && cfg_addr_i == 20'h32000 && cfg_wdata_i == (debug_start ? 32'd1 : '0));
        if (debug_reads)
            assume (!cfg_we_i && cfg_addr_i == CFG_REGISTERS[debug_register] && cfg_wdata_i == 0);
        assume (d_pkt_i.valid == (debug_cycle_q inside {8, 9}));
        if (d_pkt_i.valid)
            assume (d_pkt_i.bits == NOP_PACKAGE && d_pkt_i.pc == (debug_cycle_q == 8 ? 20'd0 : 20'd2));
        assume (stall_i == '0 && wr_i == '0);
    end
`endif

    // NOT_COVERED CFG_ACK_2: CTRL_CFG_LAT fixes the response to the next cycle.
    // NOT_COVERED CFG_ACK_3: the first cycle after acceptance already carries ACK, even when reset is asserted.

    wire [3:0] run_conditions = {phase_expected_q == RUN, enable_expected_q, started_expected_q, !halted_expected_q};

    always @(posedge clk) begin
        if (cover_live && paused_q && run_expected && pipe_o.step) begin
            CTRL_PAUSE_1_STALL: cover (pause_origin_q[0]);
            CTRL_PAUSE_1_DRAIN: cover (pause_origin_q[1]);
            CTRL_PAUSE_1_REFETCH_COMMAND: cover (pause_origin_q[2]);
            CTRL_PAUSE_1_REFETCH_BLOCK: cover (pause_origin_q[3]);
            CTRL_PAUSE_1_REFETCH_WRITER: cover (pause_origin_q[4]);
            CTRL_PAUSE_1_JUMP_COMMAND: cover (pause_origin_q[5]);
            CTRL_PAUSE_1_JUMP_E1: cover (pause_origin_q[6]);
            CTRL_PAUSE_1_JUMP_WAITING: cover (pause_origin_q[7]);
        end
        if (cover_live && paused_q && run_expected && pipe_o.step && pause_origin_q[1]) begin
            CTRL_PAUSE_1_DRAIN_01: cover (pause_drain_age_q == 4'd0);
            CTRL_PAUSE_1_DRAIN_02: cover (pause_drain_age_q == 4'd1);
            CTRL_PAUSE_1_DRAIN_03: cover (pause_drain_age_q == 4'd2);
            CTRL_PAUSE_1_DRAIN_04: cover (pause_drain_age_q == 4'd3);
            CTRL_PAUSE_1_DRAIN_05: cover (pause_drain_age_q == 4'd4);
            CTRL_PAUSE_1_DRAIN_06: cover (pause_drain_age_q == 4'd5);
            CTRL_PAUSE_1_DRAIN_07: cover (pause_drain_age_q == 4'd6);
            CTRL_PAUSE_1_DRAIN_08: cover (pause_drain_age_q == 4'd7);
            CTRL_PAUSE_1_DRAIN_09: cover (pause_drain_age_q == 4'd8);
            CTRL_PAUSE_1_DRAIN_10: cover (pause_drain_age_q == 4'd9);
            CTRL_PAUSE_1_DRAIN_11: cover (pause_drain_age_q == 4'd10);
        end
        if (cover_live && !pipe_o.iss) begin
            CTRL_ISS_1_ERROR: cover (issue_conditions == 7'b1111110);
            CTRL_ISS_1_DRAIN: cover (issue_conditions == 7'b1111101);
            CTRL_ISS_1_REFETCH: cover (issue_conditions == 7'b1111011);
            CTRL_ISS_1_BUBBLE: cover (issue_conditions == 7'b1110111);
            CTRL_ISS_1_LINK: cover (issue_conditions == 7'b1101111);
            CTRL_ISS_1_STALL: cover (issue_conditions == 7'b1011111);
            CTRL_ISS_1_RUN: cover (issue_conditions == 7'b0111111);
        end
        if (cover_live && cfg_ack_expected_q && data_response && cfg_addr_pending_q == 20'h32004) begin
            CTRL_RUN_1_PHASE: cover ($past(run_conditions) == 4'b0111 && !cfg_rdata_o[0]);
            CTRL_RUN_1_ENABLE: cover ($past(run_conditions) == 4'b1011 && !cfg_rdata_o[0]);
            CTRL_RUN_1_STARTED: cover ($past(run_conditions) == 4'b1101 && !cfg_rdata_o[0]);
            CTRL_RUN_1_HALTED: cover ($past(run_conditions) == 4'b1110 && !cfg_rdata_o[0]);
        end
        if (cover_live && phase_expected_q == QUIESCE && quiesce_previous_q) begin
            CTRL_ENV_IDLE_1_LSU: cover (!idle_previous_q[0] && idle_i[0]);
            CTRL_ENV_IDLE_1_LOCKQ: cover (!idle_previous_q[1] && idle_i[1]);
            CTRL_ENV_IDLE_1_STREAM: cover (!idle_previous_q[2] && idle_i[2]);
            CTRL_ENV_IDLE_1_CASCADE: cover (!idle_previous_q[3] && idle_i[3]);
            CTRL_ENV_IDLE_1_PBUS: cover (!idle_previous_q[4] && idle_i[4]);
        end
        if (cover_live && run_expected) begin
            CTRL_ENV_STALL_1_VEC: cover (stall_i == ct_stall_t'(15'h0001));
            CTRL_ENV_STALL_1_PBUS: cover (stall_i == ct_stall_t'(15'h0002));
            CTRL_ENV_STALL_1_LOCKQ: cover (stall_i == ct_stall_t'(15'h0004));
            CTRL_ENV_STALL_1_MCD: cover (stall_i == ct_stall_t'(15'h0008));
            CTRL_ENV_STALL_1_SCD: cover (stall_i == ct_stall_t'(15'h0010));
            CTRL_ENV_STALL_1_MS: cover (stall_i == ct_stall_t'(15'h0020));
            CTRL_ENV_STALL_1_SS: cover (stall_i == ct_stall_t'(15'h0040));
            CTRL_ENV_STALL_1_LOCK0: cover (stall_i == ct_stall_t'(15'h0080));
            CTRL_ENV_STALL_1_LOCK1: cover (stall_i == ct_stall_t'(15'h0100));
            CTRL_ENV_STALL_1_LOCK2: cover (stall_i == ct_stall_t'(15'h0200));
            CTRL_ENV_STALL_1_LOCK3: cover (stall_i == ct_stall_t'(15'h0400));
            CTRL_ENV_STALL_1_MEM0: cover (stall_i == ct_stall_t'(15'h0800));
            CTRL_ENV_STALL_1_MEM1: cover (stall_i == ct_stall_t'(15'h1000));
            CTRL_ENV_STALL_1_MEM2: cover (stall_i == ct_stall_t'(15'h2000));
            CTRL_ENV_STALL_1_MEM3: cover (stall_i == ct_stall_t'(15'h4000));
        end
        if (cover_live && long_wait_o) begin
            CTRL_LONG_WAIT_1_PBUS: cover ($past(defined && rst_n && stall_i == ct_stall_t'(15'h0002)));
            CTRL_LONG_WAIT_1_LOCKQ: cover ($past(defined && rst_n && stall_i == ct_stall_t'(15'h0004)));
            CTRL_LONG_WAIT_1_MCD: cover ($past(defined && rst_n && stall_i == ct_stall_t'(15'h0008)));
            CTRL_LONG_WAIT_1_SCD: cover ($past(defined && rst_n && stall_i == ct_stall_t'(15'h0010)));
            CTRL_LONG_WAIT_1_MS: cover ($past(defined && rst_n && stall_i == ct_stall_t'(15'h0020)));
            CTRL_LONG_WAIT_1_SS: cover ($past(defined && rst_n && stall_i == ct_stall_t'(15'h0040)));
            CTRL_LONG_WAIT_1_LOCK0: cover ($past(defined && rst_n && stall_i == ct_stall_t'(15'h0080)));
            CTRL_LONG_WAIT_1_LOCK1: cover ($past(defined && rst_n && stall_i == ct_stall_t'(15'h0100)));
            CTRL_LONG_WAIT_1_LOCK2: cover ($past(defined && rst_n && stall_i == ct_stall_t'(15'h0200)));
            CTRL_LONG_WAIT_1_LOCK3: cover ($past(defined && rst_n && stall_i == ct_stall_t'(15'h0400)));
        end
        if (cover_live) begin
            CTRL_EVT_STALL_1_MEM: cover (cevt_o.stall_mem);
            CTRL_EVT_STALL_1_LOCK: cover (cevt_o.stall_lock);
            CTRL_EVT_STALL_1_STRM: cover (cevt_o.stall_strm);
            CTRL_EVT_STALL_1_CASC: cover (cevt_o.stall_casc);
        end
        if (cover_live && left_e1 && e1_q.pc == zol_o.le && !writes_zol) begin
            CTRL_ZOL_DEC_1_ZERO: cover (zol_o.lc == 0);
            CTRL_ZOL_DEC_1_ONE: cover (zol_o.lc == 1);
            CTRL_ZOL_DEC_1_TWO: cover (zol_o.lc == 2);
            CTRL_ZOL_DEC_1_LARGE: cover (zol_o.lc[31]);
        end
        if (cover_live && draining_q && run_expected && stall_any && !pipe_o.step) begin
            CTRL_DRAIN_1_ADVANCE_01: cover (drain_age_q == 4'd0);
            CTRL_DRAIN_1_ADVANCE_02: cover (drain_age_q == 4'd1);
            CTRL_DRAIN_1_ADVANCE_03: cover (drain_age_q == 4'd2);
            CTRL_DRAIN_1_ADVANCE_04: cover (drain_age_q == 4'd3);
            CTRL_DRAIN_1_ADVANCE_05: cover (drain_age_q == 4'd4);
            CTRL_DRAIN_1_ADVANCE_06: cover (drain_age_q == 4'd5);
            CTRL_DRAIN_1_ADVANCE_07: cover (drain_age_q == 4'd6);
            CTRL_DRAIN_1_ADVANCE_08: cover (drain_age_q == 4'd7);
            CTRL_DRAIN_1_ADVANCE_09: cover (drain_age_q == 4'd8);
            CTRL_DRAIN_1_ADVANCE_10: cover (drain_age_q == 4'd9);
            CTRL_DRAIN_1_ADVANCE_11: cover (drain_age_q == 4'd10);
        end
        if (cover_live && begin_error) begin
            CTRL_ERR_3_TAIL_1: cover (done_left_q == 3'd4);
            CTRL_ERR_3_TAIL_2: cover (done_left_q == 3'd3);
            CTRL_ERR_3_TAIL_3: cover (done_left_q == 3'd2);
            CTRL_ERR_3_TAIL_4: cover (done_left_q == 3'd1);
        end
        if (cover_live && left_e1 && e1_q.pc != zol_o.le) begin
            CTRL_ZOL_WR_1_NONE_NONE_LS: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b100_000_000);
            CTRL_ZOL_WR_1_NONE_NONE_LE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b000_100_000);
            CTRL_ZOL_WR_1_NONE_NONE_LC: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b000_000_100);
            CTRL_ZOL_WR_1_NONE_LS_NONE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b010_000_000);
            CTRL_ZOL_WR_1_NONE_LS_LE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b010_100_000);
            CTRL_ZOL_WR_1_NONE_LS_LC: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b010_000_100);
            CTRL_ZOL_WR_1_NONE_LE_NONE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b000_010_000);
            CTRL_ZOL_WR_1_NONE_LE_LS: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b100_010_000);
            CTRL_ZOL_WR_1_NONE_LE_LC: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b000_010_100);
            CTRL_ZOL_WR_1_NONE_LC_NONE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b000_000_010);
            CTRL_ZOL_WR_1_NONE_LC_LS: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b100_000_010);
            CTRL_ZOL_WR_1_NONE_LC_LE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b000_100_010);
            CTRL_ZOL_WR_1_LS_NONE_NONE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b001_000_000);
            CTRL_ZOL_WR_1_LS_NONE_LE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b001_100_000);
            CTRL_ZOL_WR_1_LS_NONE_LC: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b001_000_100);
            CTRL_ZOL_WR_1_LS_LE_NONE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b001_010_000);
            CTRL_ZOL_WR_1_LS_LE_LC: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b001_010_100);
            CTRL_ZOL_WR_1_LS_LC_NONE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b001_000_010);
            CTRL_ZOL_WR_1_LS_LC_LE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b001_100_010);
            CTRL_ZOL_WR_1_LE_NONE_NONE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b000_001_000);
            CTRL_ZOL_WR_1_LE_NONE_LS: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b100_001_000);
            CTRL_ZOL_WR_1_LE_NONE_LC: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b000_001_100);
            CTRL_ZOL_WR_1_LE_LS_NONE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b010_001_000);
            CTRL_ZOL_WR_1_LE_LS_LC: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b010_001_100);
            CTRL_ZOL_WR_1_LE_LC_NONE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b000_001_010);
            CTRL_ZOL_WR_1_LE_LC_LS: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b100_001_010);
            CTRL_ZOL_WR_1_LC_NONE_NONE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b000_000_001);
            CTRL_ZOL_WR_1_LC_NONE_LS: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b100_000_001);
            CTRL_ZOL_WR_1_LC_NONE_LE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b000_100_001);
            CTRL_ZOL_WR_1_LC_LS_NONE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b010_000_001);
            CTRL_ZOL_WR_1_LC_LS_LE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b010_100_001);
            CTRL_ZOL_WR_1_LC_LE_NONE: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b000_010_001);
            CTRL_ZOL_WR_1_LC_LE_LS: cover (
                {write_ls_ports, write_le_ports, write_lc_ports} == 9'b100_010_001);
        end
        if (cover_live && d_pkt_i.valid && !sys_i.err) begin
            CTRL_ENV_DEC_1_NOP: cover (d_pkt_i.bits == NOP_PACKAGE &&
                br_i.kind == CT_BR_NONE && !br_i.link && sys_i == '0 && iev_i == '0);
            CTRL_ENV_DEC_1_NO_BRANCH: cover (br_i.kind == CT_BR_NONE && !br_i.link);
            CTRL_ENV_DEC_1_J: cover (br_i.kind == CT_BR_ALWAYS && br_i.tsel == CT_BRT_IMM && !br_i.link);
            CTRL_ENV_DEC_1_JL: cover (br_i.kind == CT_BR_ALWAYS && br_i.tsel == CT_BRT_IMM && br_i.link);
            CTRL_ENV_DEC_1_JZ: cover (br_i.kind == CT_BR_Z);
            CTRL_ENV_DEC_1_JNZ: cover (br_i.kind == CT_BR_NZ && br_i.tsel == CT_BRT_IMM);
            CTRL_ENV_DEC_1_J_REG: cover (br_i.kind == CT_BR_ALWAYS && br_i.tsel == CT_BRT_P && !br_i.link);
            CTRL_ENV_DEC_1_JL_REG: cover (br_i.kind == CT_BR_ALWAYS && br_i.tsel == CT_BRT_P && br_i.link);
            CTRL_ENV_DEC_1_JNZD: cover (br_i.kind == CT_BR_NZ && br_i.tsel == CT_BRT_P);
            CTRL_ENV_DEC_1_RET: cover (br_i.kind == CT_BR_ALWAYS && br_i.tsel == CT_BRT_LR);
            CTRL_ENV_DEC_1_DONE: cover (sys_i.done);
            CTRL_ENV_DEC_1_EVENT_0: cover (sys_i.evt[0]);
            CTRL_ENV_DEC_1_EVENT_1: cover (sys_i.evt[1]);
            CTRL_ENV_DEC_1_EVENT_2: cover (sys_i.evt[2]);
            CTRL_ENV_DEC_1_EVENT_3: cover (sys_i.evt[3]);
            CTRL_ENV_DEC_1_IEV_CALL: cover (class_example.call && iev_i.call);
            CTRL_ENV_DEC_1_IEV_RET: cover (class_example.ret && iev_i.ret);
            CTRL_ENV_DEC_1_IEV_VEC: cover (class_example.vec && iev_i.vec);
            CTRL_ENV_DEC_1_IEV_LOAD: cover (class_example.load && iev_i.load);
            CTRL_ENV_DEC_1_IEV_STORE: cover (class_example.store && iev_i.store);
            CTRL_ENV_DEC_1_IEV_SGET: cover (class_example.sget && iev_i.sget);
            CTRL_ENV_DEC_1_IEV_SPUT: cover (class_example.sput && iev_i.sput);
            CTRL_ENV_DEC_1_IEV_CGET: cover (class_example.cget && iev_i.cget);
            CTRL_ENV_DEC_1_IEV_CPUT: cover (class_example.cput && iev_i.cput);
            CTRL_ENV_DEC_1_IEV_ACQ: cover (class_example.acq && iev_i.acq);
            CTRL_ENV_DEC_1_IEV_REL: cover (class_example.rel && iev_i.rel);
        end
        if (cover_live && d_pkt_i.valid) begin
            CTRL_ENV_DEC_1_ERROR: cover (sys_i.err && d_pkt_i.bits == 0 && d_pkt_i.len == 5'd16);
        end
        if (cover_live) begin
            CTRL_EVT_PKT_2_EVENT_0: cover (cevt_o.instr[0]);
            CTRL_EVT_PKT_2_EVENT_1: cover (cevt_o.instr[1]);
            CTRL_EVT_PKT_2_EVENT_2: cover (cevt_o.instr[2]);
            CTRL_EVT_PKT_2_EVENT_3: cover (cevt_o.instr[3]);
            CTRL_EVT_PKT_2_IEV_CALL: cover (class_advanced_q.call && cevt_o.iev.call);
            CTRL_EVT_PKT_2_IEV_RET: cover (class_advanced_q.ret && cevt_o.iev.ret);
            CTRL_EVT_PKT_2_IEV_VEC: cover (class_advanced_q.vec && cevt_o.iev.vec);
            CTRL_EVT_PKT_2_IEV_LOAD: cover (class_advanced_q.load && cevt_o.iev.load);
            CTRL_EVT_PKT_2_IEV_STORE: cover (class_advanced_q.store && cevt_o.iev.store);
            CTRL_EVT_PKT_2_IEV_SGET: cover (class_advanced_q.sget && cevt_o.iev.sget);
            CTRL_EVT_PKT_2_IEV_SPUT: cover (class_advanced_q.sput && cevt_o.iev.sput);
            CTRL_EVT_PKT_2_IEV_CGET: cover (class_advanced_q.cget && cevt_o.iev.cget);
            CTRL_EVT_PKT_2_IEV_CPUT: cover (class_advanced_q.cput && cevt_o.iev.cput);
            CTRL_EVT_PKT_2_IEV_ACQ: cover (class_advanced_q.acq && cevt_o.iev.acq);
            CTRL_EVT_PKT_2_IEV_REL: cover (class_advanced_q.rel && cevt_o.iev.rel);
        end
        if (cover_live && data_response) begin
            CTRL_CFG_VAL_1_PC: cover (cfg_addr_pending_q == 20'h31100 && cfg_rdata_o[19:0] != 0);
            CTRL_CFG_VAL_1_SP: cover (cfg_addr_pending_q == 20'h31120 && cfg_rdata_o[19:0] != 0);
            CTRL_CFG_VAL_1_LR: cover (cfg_addr_pending_q == 20'h31130 && cfg_rdata_o[19:0] != 0);
            CTRL_CFG_VAL_1_LS: cover (cfg_addr_pending_q == 20'h31140 && cfg_rdata_o[19:0] != 0);
            CTRL_CFG_VAL_1_LE: cover (cfg_addr_pending_q == 20'h31150 && cfg_rdata_o[19:0] != 0);
            CTRL_CFG_VAL_1_LC: cover (cfg_addr_pending_q == 20'h31160 && cfg_rdata_o != 0);
            CTRL_CFG_VAL_1_CR: cover (cfg_addr_pending_q == 20'h31170 && cfg_rdata_o[27:0] != 0);
            CTRL_CFG_VAL_1_SR: cover (cfg_addr_pending_q == 20'h31180 && cfg_rdata_o[22:0] != 0);
            CTRL_CFG_VAL_1_RESET: cover (cfg_addr_pending_q == 20'h32000 && cfg_rdata_o[1]);
            CTRL_CFG_VAL_1_ENABLE: cover (cfg_addr_pending_q == 20'h32000 && cfg_rdata_o[0]);
            CTRL_CFG_VAL_1_PBUS: cover (cfg_addr_pending_q == 20'h32038 && cfg_rdata_o[0]);
            CTRL_CFG_VAL_1_PBUS_STALL: cover (cfg_addr_pending_q == 20'h32004 && cfg_rdata_o[21] != 0);
            CTRL_CFG_VAL_1_CORE_DONE: cover (cfg_addr_pending_q == 20'h32004 && cfg_rdata_o[20] != 0);
            CTRL_CFG_VAL_1_ERROR_HALT: cover (cfg_addr_pending_q == 20'h32004 && cfg_rdata_o[19] != 0);
            CTRL_CFG_VAL_1_CASC_MCD: cover (cfg_addr_pending_q == 20'h32004 && cfg_rdata_o[15] != 0);
            CTRL_CFG_VAL_1_CASC_SCD: cover (cfg_addr_pending_q == 20'h32004 && cfg_rdata_o[14] != 0);
            CTRL_CFG_VAL_1_STREAM_MS: cover (cfg_addr_pending_q == 20'h32004 && cfg_rdata_o[12] != 0);
            CTRL_CFG_VAL_1_STREAM_SS: cover (cfg_addr_pending_q == 20'h32004 && cfg_rdata_o[10] != 0);
            CTRL_CFG_VAL_1_LOCK_STALL: cover (cfg_addr_pending_q == 20'h32004 && cfg_rdata_o[9:6] != 0);
            CTRL_CFG_VAL_1_MEM_STALL: cover (cfg_addr_pending_q == 20'h32004 && cfg_rdata_o[5:2] != 0);
            CTRL_CFG_VAL_1_STATUS_RESET: cover (cfg_addr_pending_q == 20'h32004 && cfg_rdata_o[1] != 0);
            CTRL_CFG_VAL_1_RUNNING: cover (cfg_addr_pending_q == 20'h32004 && cfg_rdata_o[0] != 0);
        end
        if (cover_live && data_response && cfg_rdata_o == 0 && cfg_last_was_write_q && cfg_last_write_q == 32'hffffffff && cfg_addr_pending_q == cfg_last_addr_q) begin
            CFG_RAZ_WI_1_GAP_01: cover (cfg_addr_pending_q == 20'h30000);
            CFG_RAZ_WI_1_GAP_02: cover (cfg_addr_pending_q == 20'h31104);
            CFG_RAZ_WI_1_GAP_03: cover (cfg_addr_pending_q == 20'h31124);
            CFG_RAZ_WI_1_GAP_04: cover (cfg_addr_pending_q == 20'h31134);
            CFG_RAZ_WI_1_GAP_05: cover (cfg_addr_pending_q == 20'h31144);
            CFG_RAZ_WI_1_GAP_06: cover (cfg_addr_pending_q == 20'h31154);
            CFG_RAZ_WI_1_GAP_07: cover (cfg_addr_pending_q == 20'h31164);
            CFG_RAZ_WI_1_GAP_08: cover (cfg_addr_pending_q == 20'h31174);
            CFG_RAZ_WI_1_GAP_09: cover (cfg_addr_pending_q == 20'h31184);
            CFG_RAZ_WI_1_GAP_10: cover (cfg_addr_pending_q == 20'h31600);
            CFG_RAZ_WI_1_GAP_11: cover (cfg_addr_pending_q == 20'h32008);
            CFG_RAZ_WI_1_GAP_12: cover (cfg_addr_pending_q == 20'h3203c);
        end
        if (cover_live && data_response && cfg_last_was_write_q && cfg_last_write_q == 32'hffffffff && cfg_addr_pending_q == cfg_last_addr_q && (cfg_rdata_o & ~readable_bits) == 0) begin
            CFG_RAZ_WI_2_PC: cover (cfg_addr_pending_q == 20'h31100);
            CFG_RAZ_WI_2_SP: cover (cfg_addr_pending_q == 20'h31120);
            CFG_RAZ_WI_2_LR: cover (cfg_addr_pending_q == 20'h31130);
            CFG_RAZ_WI_2_LS: cover (cfg_addr_pending_q == 20'h31140);
            CFG_RAZ_WI_2_LE: cover (cfg_addr_pending_q == 20'h31150);
            CFG_RAZ_WI_2_CR: cover (cfg_addr_pending_q == 20'h31170);
            CFG_RAZ_WI_2_SR: cover (cfg_addr_pending_q == 20'h31180);
            CFG_RAZ_WI_2_CONTROL: cover (cfg_addr_pending_q == 20'h32000);
            CFG_RAZ_WI_2_STATUS: cover (cfg_addr_pending_q == 20'h32004);
            CFG_RAZ_WI_2_PBUS: cover (cfg_addr_pending_q == 20'h32038);
        end
    end

endmodule

bind ct_ctrl ct_ctrl_checks #(.CORE_RST_CYCLES(CORE_RST_CYCLES), .START_PC(START_PC)) checks (.*);
/* verilator lint_on UNUSEDSIGNAL */
