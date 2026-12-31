// Reference model and assertions on the ports.
/* verilator lint_off UNUSEDSIGNAL */
module ct_lockq_checks import oxd_pkg::*, ct_pkg::*; #(
    parameter int LOCK_Q_DEPTH = 8
) (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input logic [2:0] nbr_i,
    input ct_lk_ctl_t ctl_i,
    input logic [5:0] a_i,
    input logic [6:0] b_i,
    input logic r26_i,
    input logic [9:0] st_pend_i,
    input logic quiesce_i,
    input oxd_lock_req_t [3:0] lk_req_o,
    input logic [3:0] lk_gnt_i,
    input logic [3:0] stall_o,
    input logic full_o,
    input logic evt_unavail_o,
    input logic idle_o
);
    // 1 after the first cycle in which every reset is active.
    logic defined;
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    // Sample at the end of cycle t. All reference registers describe cycle t
    // before the edge.
    // rst_n                 t: clear state for t+1, retain checks on t
    // pipe_i.step           t: move E1..E11 for t+1
    // pipe_i.iss, seq, ctl_i t: load D into E1 for t+1, if issued
    // a_i, b_i, r26_i       t: operands of the E1 packet leaving at this edge
    // st_pend_i             t: release readiness of the current head
    // lk_gnt_i              t: current request completes at this edge
    // quiesce_i             t: inhibit requests in t+1, even with a late grant
    // nbr_i                 t: may differ from t-1 only after a reset cycle

    localparam int COUNT_W = $clog2(LOCK_Q_DEPTH + 1);
    localparam int SLOT_W = $clog2(LOCK_Q_DEPTH);
    localparam logic [COUNT_W-1:0] CAPACITY = COUNT_W'(LOCK_Q_DEPTH);

    logic [3:0] req;
    for (genvar d = 0; d < 4; d++) begin : gen_req
        assign req[d] = lk_req_o[d].req;
    end

    logic reset_q = 1'b0;
    logic step_q, pause_q, quiesce_q, quiesce_start_q, idle_q;
    logic [3:0] req_q, grant_seen_q;
    logic [2:0] nbr_q;
    logic [3:0] issue_seq_q;
    logic [2:0] reset_cycles_q;
    logic [11:1] packet_q;
    logic [9:0] pend_q;
    logic [5:0] a_q;
    logic [6:0] b_q;
    logic r26_q;

    logic gnt_legal, pend_legal, operands_legal;
    assign gnt_legal = (lk_gnt_i & ~req_q) == 0 &&
                       (lk_gnt_i & grant_seen_q) == 0;

    // The port exposes pending stores, not the LSU's decoded operations.
    // A packet cannot gain a pending store after E2. A pending store can
    // clear after an access cycle or on entry to E6 or E10 when a younger
    // packet can contend. The youngest request stage, E4, cannot lose to
    // another store. A contender may be unavailable and have no pending bit.
    localparam logic [9:0] WRITE_STAGE = 10'b1000101000;   // E11, E7, E5
    logic [9:0] prior_pending, pending_may_clear, drop_on_entry;
    assign prior_pending = step_q ? {pend_q[8:0], packet_q[2]} : pend_q;
    assign drop_on_entry = {1'b0, (packet_q[4] || packet_q[6]), 3'b0, packet_q[4], 4'b0};
    assign pending_may_clear = step_q ?
        (drop_on_entry | (WRITE_STAGE << 1) | 10'b0000000001) : WRITE_STAGE;
    assign pend_legal = (st_pend_i & ~packet_q[11:2]) == 0 &&
                       (st_pend_i & ~prior_pending) == 0 &&
                       (prior_pending & ~st_pend_i & ~pending_may_clear) == 0;

    ct_lk_ctl_t e1_q;
    logic [3:0] e1_tag_q;
    // r26 is a fixed register-file output. The addressed read ports are
    // relevant only for an E1 lock that uses those operands.
    assign operands_legal = (r26_i == r26_q) &&
                            (!e1_q.valid || (e1_q.cond && !r26_q) ||
                             ((!e1_q.id_reg || a_i == a_q) && b_i == b_q));

    always @(posedge clk) begin
        reset_q <= !rst_n;
        step_q <= pipe_i.step;
        pause_q <= rst_n && !reset_q && !step_q && !pipe_i.step;
        quiesce_q <= quiesce_i;
        quiesce_start_q <= defined && quiesce_i && !quiesce_q;
        idle_q <= idle_o;
        req_q <= req;
        grant_seen_q <= req & (defined ? (grant_seen_q | lk_gnt_i) : 4'b0);
        nbr_q <= nbr_i;
        pend_q <= rst_n ? st_pend_i : '0;
        a_q <= a_i;
        b_q <= b_i;
        r26_q <= r26_i;

        if (!defined || !quiesce_i)
            reset_cycles_q <= !rst_n && quiesce_i ? 3'd1 : 3'd0;
        else if (!rst_n && reset_cycles_q < 3'd4)
            reset_cycles_q <= reset_cycles_q + 1'b1;

        if (!rst_n) begin
            packet_q <= '0;
            e1_q <= '0;
            e1_tag_q <= '0;
            issue_seq_q <= '0;
        end else begin
            if (pipe_i.step) begin
                packet_q <= {packet_q[10:1], pipe_i.iss};
                e1_q <= pipe_i.iss ? ctl_i : '0;
                e1_tag_q <= pipe_i.seq;
            end
            if (pipe_i.iss)
                issue_seq_q <= issue_seq_q + 1'b1;
        end

        // The controller receives full_o as its lockq stall bit. Before
        // reset, the input-only parts of the rule are still meaningful.
        PIPE_ENV_STEP: assume ((!pipe_i.step ||
                               (!quiesce_i && (!defined || (stall_o == 0 && !full_o)))) &&
                              (!pipe_i.iss || (pipe_i.step &&
                               (!defined || pipe_i.seq == issue_seq_q))));

        if (defined) begin
`ifndef NO_ENV_GNT
            LKQ_ENV_GNT: assume (gnt_legal);
`endif
            LKQ_ENV_NBR: assume (reset_q || nbr_i == nbr_q);
            LKQ_ENV_PEND: assume (pend_legal);
            PIPE_ENV_QUIESCE: assume ((!quiesce_q || quiesce_i || (reset_cycles_q == 3'd4 && rst_n)) &&
                                      (rst_n || reset_q || !(quiesce_q || quiesce_i) ||
                                       (quiesce_q && idle_q)));
            if (rst_n && !reset_q && !step_q)
                PIPE_ENV_OPND: assume (operands_legal);
        end
        // PIPE_ENV_CTL has no predicate on these ports. Every meaningful
        // lock control field combination is encodable. Invalid words and
        // the immediate field for a register-sourced ID are don't-cares.
    end

    typedef struct packed {
        logic [3:0] stage;
        logic [1:0] dir;
        logic rel;
    } order_t;
    order_t [LOCK_Q_DEPTH-1:0] order_q, order_d;
    logic [COUNT_W-1:0] count_q, count_d;
    logic [3:0] head_stage;
    logic [3:0] e8_mask;

    logic [1:0] enq_dir;
    logic effective, push, pop, ack, head_unavailable, head_ready;
    logic reported_event_q, skipped_q, start_q, hold_q, ack_q;
    logic final_ack_q, grant_drained_q;
    logic [3:0] stall_q, late_stall, late_stall_q;
    logic first_head_q;
    logic [3:0] head_request, expected_stall;
    logic [3:0] directions;

    assign directions = {1'b1, nbr_i};
    assign enq_dir = e1_q.id_reg ? a_i[5:4] : e1_q.id[5:4];
    assign effective = e1_q.valid && (!e1_q.cond || r26_i);
    assign push = pipe_i.step && effective;
    assign head_unavailable = !directions[order_q[0].dir];
    assign head_request = 4'b0001 << order_q[0].dir;
    assign head_stage = order_q[0].stage;
    // A grant on the cycle that starts quiesce still retires the head.
    // The following cycle cancels the request and ignores its late grant.
    assign ack = !quiesce_q && (|(req & lk_gnt_i));
    assign pop = count_q != 0 && (head_unavailable || ack);

    // Keep only control metadata. Saturate the stage once the packet exits
    // E11. Readiness uses the stage order, including the head's own stage.
    always_comb begin
        head_ready = !order_q[0].rel || (st_pend_i >> (head_stage - 4'd2)) == 0;
        order_d = order_q;
        e8_mask = '0;
        for (int slot = 0; slot < LOCK_Q_DEPTH; slot++) begin
            if (pipe_i.step && order_q[slot].stage != 4'd12)
                order_d[slot].stage = order_q[slot].stage + 1'b1;
            if (slot < int'(count_q) && order_q[slot].stage == 4'd8 && !order_q[slot].rel)
                e8_mask |= 4'b0001 << order_q[slot].dir;
        end
        if (pop)
            order_d = order_d >> $bits(order_t);
        count_d = count_q - COUNT_W'(pop);
        if (push && count_d < CAPACITY) begin
            order_d[count_d[SLOT_W-1:0]] = {4'd2, enq_dir, e1_q.rel};
            count_d = count_d + 1'b1;
        end
    end

    assign expected_stall = e8_mask;

    // The late response can only belong to the request from the start
    // cycle. Keep that cycle's E8 stall through the response edge.
    assign late_stall = quiesce_start_q && !reset_q ? stall_q & req_q & lk_gnt_i : 4'b0;

    always @(posedge clk) begin
        if (!rst_n) begin
            order_q <= '0;
            count_q <= '0;
            reported_event_q <= 1'b0;
            skipped_q <= 1'b0;
            start_q <= 1'b0;
            hold_q <= 1'b0;
            ack_q <= 1'b0;
            final_ack_q <= 1'b0;
            grant_drained_q <= 1'b0;
            stall_q <= '0;
            late_stall_q <= '0;
            first_head_q <= 1'b1;
        end else begin
            order_q <= order_d;
            count_q <= count_d;
            reported_event_q <= push && !directions[enq_dir];
            skipped_q <= pipe_i.step && e1_q.valid && !effective;
            start_q <= count_q != 0 && !pop && head_ready;
            hold_q <= (|req) && !ack;
            ack_q <= ack;
            final_ack_q <= ack && count_q == 1 && !push;
            grant_drained_q <= final_ack_q && !e1_q.valid && !(pipe_i.iss && ctl_i.valid);
            stall_q <= stall_o;
            late_stall_q <= late_stall;
            first_head_q <= pop || count_q == 0;
        end
    end

    logic [6:0] immediate_acq_q;
    logic [1:0] immediate_dir_q;
    always @(posedge clk) begin
        if (!rst_n) begin
            immediate_acq_q <= '0;
            immediate_dir_q <= '0;
        end else begin
            immediate_acq_q <= {immediate_acq_q[5:0], push && count_q == 0 &&
                                !e1_q.rel && directions[enq_dir]};
            if (!pipe_i.step)
                immediate_acq_q <= '0;
            else if (immediate_acq_q[2])
                immediate_acq_q[3] <= lk_gnt_i[immediate_dir_q];
            if (push && count_q == 0 && !e1_q.rel)
                immediate_dir_q <= enq_dir;
        end
    end

    logic [3:0] paused_acquire_q, paused_request_q;
    always @(posedge clk) begin
        if (!rst_n) begin
            paused_acquire_q <= '0;
            paused_request_q <= '0;
        end else begin
            // Check an isolated acquire held in E1 using the held operand.
            // Its first request is due two cycles after E1 advances.
            paused_acquire_q <= '0;
            if (pause_q && push && count_q == 0 && !e1_q.rel && e1_q.id_reg &&
                directions[a_q[5:4]])
                paused_acquire_q <= 4'b0001 << a_q[5:4];
            paused_request_q <= quiesce_i ? '0 : paused_acquire_q;
        end
    end

    logic [SLOT_W-1:0] chosen_slot_q, head_slot_q, write_slot_q;
    logic [1:0] chosen_tag_bit_q;
    logic tag_bit_q;
    logic [1:0] chosen_dir_q;
    logic [3:0] chosen_payload_bit_q;
    logic [12:0] payload;
    logic payload_bit, payload_bit_q;
    logic [3:0] tag_q;
    assign payload = lk_req_o[chosen_dir_q][16:4];
    assign payload_bit = payload[chosen_payload_bit_q];
    always @(posedge clk) begin
        // Every occupied write slot can be chosen. A slot cannot be written
        // again until its entry has left the queue.
        chosen_slot_q <= chosen_slot_q;
        chosen_tag_bit_q <= chosen_tag_bit_q;
        chosen_dir_q <= chosen_dir_q;
        chosen_payload_bit_q <= chosen_payload_bit_q;
        payload_bit_q <= payload_bit;
        tag_q <= lk_req_o[chosen_dir_q].tag;
        if (!rst_n) begin
            head_slot_q <= '0;
            write_slot_q <= '0;
            tag_bit_q <= 1'b0;
        end else begin
            if (pop)
                head_slot_q <= head_slot_q == SLOT_W'(LOCK_Q_DEPTH-1) ? '0 : head_slot_q + 1'b1;
            if (push) begin
                write_slot_q <= write_slot_q == SLOT_W'(LOCK_Q_DEPTH-1) ? '0 : write_slot_q + 1'b1;
                if (write_slot_q == chosen_slot_q)
                    tag_bit_q <= e1_tag_q[chosen_tag_bit_q];
            end
        end
    end

    always @(posedge clk) begin
        // The request payload is invalid when req is zero, including after reset.
        if (reset_q)
            LKQ_RST_PORTS: assert (req == 0 && stall_o == 0 && !full_o &&
                                   !evt_unavail_o && idle_o);
        if (defined) begin
            LKQ_FULL: assert (full_o == (e1_q.valid && count_q == CAPACITY));
            if (skipped_q)
                LKQ_COND_EVENT: assert (!evt_unavail_o);
            else
                LKQ_EVT: assert (evt_unavail_o == reported_event_q);

            if (quiesce_q)
                LKQ_QUIESCE_REQUESTS: assert (req == 0);
            else if (count_q == 0)
                PIPE_NO_SPEC: assert (req == 0);
            else if (head_unavailable)
                LKQ_UNAVAIL_REQUEST: assert (req == 0);
            else if (!hold_q && !ack_q) begin
                if (order_q[0].rel)
                    LKQ_READY_RELEASE: assert ((req != 0) == start_q);
                else
                    LKQ_READY_ACQUIRE: assert ((req != 0) == !first_head_q);
            end

            if (hold_q && !quiesce_q)
                LKQ_REQ_HOLD: assert (req == req_q);

            if (req != 0) begin
                LKQ_ENQ_FIFO: assert (req == head_request);
                LKQ_REQ_OP: assert (lk_req_o[order_q[0].dir].op ==
                                    (order_q[0].rel ? OXD_LOCK_REL : OXD_LOCK_ACQ));
            end
            if (ack_q)
                LKQ_GAP: assert (req == 0);

            if (expected_stall != 0)
                LKQ_STALL_PENDING: assert (stall_o == expected_stall);
            else if (!packet_q[8])
                PIPE_EMPTY: assert (stall_o == 0);
            else
                PIPE_STALL_CLEAR: assert (stall_o == 0);

            if (grant_drained_q)
                LKQ_DONE: assert (idle_o);
            if (!reset_q && !step_q && stall_q == 0)
                PIPE_ONCE: assert (stall_o == 0);
            if ((late_stall | late_stall_q) != 0)
                LKQ_QUIESCE_LATE: assert ((stall_o & (late_stall | late_stall_q)) ==
                                          (late_stall | late_stall_q));
            if (paused_request_q != 0)
                PIPE_OPND_HOLD_REQ: assert (req == paused_request_q);
            if (immediate_acq_q[6])
                LKQ_NO_STALL: assert (stall_o == 0);

            if (!reset_q) begin
                if (req_q != 0 || quiesce_q)
                    LKQ_IDLE: assert (idle_o == (req_q == 0 && quiesce_q));
                else if (e1_q.valid && e1_q.cond && !r26_i && count_q == 0)
                    LKQ_COND_E1: assert (!idle_o);
                else
                    PIPE_IDLE: assert (idle_o == (count_q == 0 && !e1_q.valid));

                if (quiesce_q && idle_q)
                    PIPE_QUIESCE: assert (idle_o);
                if (step_q && !packet_q[1] && req_q == 0 && !quiesce_q && count_q == 0)
                    PIPE_CTL: assert (idle_o && !full_o);
                if (!step_q && e1_q.valid && !quiesce_q)
                    PIPE_STEP: assert (!idle_o);
                if (!step_q && !packet_q[1] && count_q == 0 && !quiesce_q)
                    PIPE_ISS: assert (!full_o && !evt_unavail_o);
            end

            if (req[order_q[0].dir] && req_q == 0 && chosen_slot_q == head_slot_q)
                LKQ_REQ_TAG: assert (lk_req_o[order_q[0].dir].tag[chosen_tag_bit_q] == tag_bit_q);
        end
        // If the core resets while the peer is still running, a late grant
        // cannot generate a post-reset transaction or an event.
        if (defined && !reset_q && $past(reset_q) && $past(gnt_legal))
            PIPE_RST_EMPTY: assert (req == 0 && stall_o == 0 && !full_o && !evt_unavail_o);
    end

    always @(posedge clk) begin
        if (defined && !reset_q && chosen_payload_bit_q < 4'd13 &&
            req[chosen_dir_q] && req_q[chosen_dir_q])
            LKQ_REQ_VALID_HOLD: assert (payload_bit == payload_bit_q);
        if (defined && !reset_q && req[chosen_dir_q] && req_q[chosen_dir_q])
            LKQ_REQ_TAG_HOLD: assert (lk_req_o[chosen_dir_q].tag == tag_q);
    end

    logic [3:0] replacement_head_q, replacement_req_q;
    logic done_at_e8_q;
    always @(posedge clk) begin
        if (!rst_n) begin
            replacement_head_q <= '0;
            replacement_req_q <= '0;
            done_at_e8_q <= 1'b0;
        end else begin
            replacement_head_q <= '0;
            if (count_q == 1 && ack && push && !e1_q.rel && directions[enq_dir])
                replacement_head_q <= 4'b0001 << enq_dir;
            replacement_req_q <= quiesce_i ? '0 : replacement_head_q;
            done_at_e8_q <= ack && count_q != 0 && head_stage == 4'd8 &&
                            !order_q[0].rel && !pipe_i.step;
        end

        if (defined && replacement_req_q != 0)
            LKQ_ENQ_REPLACE: assert (req == replacement_req_q);
        if (defined && done_at_e8_q)
            LKQ_DONE_E8: assert (stall_o == 0);
        if (defined && !reset_q && idle_q && !$past(pipe_i.iss && ctl_i.valid))
            PIPE_IDLE_NO_RESTART: assert (idle_o && req == 0);
    end

    logic [3:0] chosen_operand_bit_q;
    logic watch_operand_q, expected_operand_bit_q;
    logic [10:0] held_operands, requested_operands;
    assign held_operands = {a_q[3:0], b_q};
    assign requested_operands = {lk_req_o[order_q[0].dir].id, lk_req_o[order_q[0].dir].val};

    always @(posedge clk) begin
        chosen_operand_bit_q <= chosen_operand_bit_q;
        if (!rst_n) begin
            watch_operand_q <= 1'b0;
            expected_operand_bit_q <= 1'b0;
        end else if (push && write_slot_q == chosen_slot_q) begin
            // Observe the operand before the resuming edge, including a
            // release which waits in the queue before making its request.
            watch_operand_q <= !step_q && !reset_q &&
                               (chosen_operand_bit_q < 4'd7 ||
                                (e1_q.id_reg && chosen_operand_bit_q < 4'd11));
            expected_operand_bit_q <= held_operands[chosen_operand_bit_q];
        end
        if (defined && watch_operand_q && req[order_q[0].dir] && req_q == 0 &&
            chosen_slot_q == head_slot_q)
            PIPE_OPND_HOLD_PAYLOAD: assert (requested_operands[chosen_operand_bit_q] ==
                                           expected_operand_bit_q);
    end

    logic last_issue_f_q, wrapped_e1_q, wrapped_acquire_q, wrapped_request_q;
    logic [1:0] wrapped_dir_q;
    always @(posedge clk) begin
        if (!rst_n) begin
            last_issue_f_q <= 1'b0;
            wrapped_e1_q <= 1'b0;
            wrapped_acquire_q <= 1'b0;
            wrapped_request_q <= 1'b0;
            wrapped_dir_q <= '0;
        end else begin
            if (pipe_i.iss)
                last_issue_f_q <= pipe_i.seq == 4'hf;
            if (pipe_i.step)
                wrapped_e1_q <= pipe_i.iss && last_issue_f_q && pipe_i.seq == 0;
            wrapped_acquire_q <= push && count_q == 0 && !e1_q.rel &&
                                 wrapped_e1_q && directions[enq_dir];
            if (push && count_q == 0 && !e1_q.rel)
                wrapped_dir_q <= enq_dir;
            wrapped_request_q <= wrapped_acquire_q && !quiesce_i;
        end
        if (defined && wrapped_request_q && req[wrapped_dir_q])
            LKQ_REQ_TAG_WRAP: assert (lk_req_o[wrapped_dir_q].tag == 0);
    end

`ifdef BOUNDED_WITNESSES
    logic release_head, release_check, release_starts;
    logic own_store, older_store, younger_store;
    logic pending_acquire, clear_e8, grant_at_e8, tag_start_matches;
    logic full_retired_q, full_gap_q;

    assign release_head = count_q != 0 && !head_unavailable && order_q[0].rel;
    assign release_check = defined && release_head && !quiesce_q && !hold_q && !ack_q;
    assign release_starts = release_check && start_q && req != 0;
    assign own_store = (st_pend_i & (10'b1 << (head_stage - 4'd2))) != 0;
    assign older_store = (st_pend_i >> (head_stage - 4'd1)) != 0;
    assign younger_store = (st_pend_i & ((10'b1 << (head_stage - 4'd2)) - 10'b1)) != 0;

    assign pending_acquire = defined && expected_stall != 0 && stall_o == expected_stall;
    assign clear_e8 = defined && packet_q[8] && expected_stall == 0 && stall_o == 0;
    assign grant_at_e8 = pending_acquire && head_stage == 4'd8 && ack;
    assign tag_start_matches = defined && count_q != 0 && req[order_q[0].dir] &&
                               req_q == 0 && chosen_slot_q == head_slot_q &&
                               lk_req_o[order_q[0].dir].tag[chosen_tag_bit_q] == tag_bit_q;

    always @(posedge clk) begin
        LKQ_READY_1_own: cover (release_check && !start_q && req == 0 &&
                              $past(release_head && !pop && own_store && !older_store));
        LKQ_READY_1_older: cover (release_check && !start_q && req == 0 &&
                                $past(release_head && !pop && older_store && !own_store));
        LKQ_READY_1_younger: cover (release_starts &&
                                  $past(release_head && !pop && younger_store &&
                                        !own_store && !older_store));
        LKQ_READY_3_past_e11: cover (release_starts &&
                                   $past(release_head && !pop && count_q == CAPACITY &&
                                         head_stage == 4'd12 && st_pend_i != 0) &&
                                   $past(release_head && !pop && count_q == CAPACITY &&
                                         head_stage == 4'd11 && st_pend_i[9] && pipe_i.step, 2));
        LKQ_READY_4_stopped: cover (release_starts &&
                                   $past(release_head && !pop && !pipe_i.step &&
                                         stall_o != 0 && head_ready) &&
                                   $past(release_head && !pop && !pipe_i.step &&
                                         stall_o != 0 && !head_ready, 2));
        if (release_starts && $past(release_head && !pop)) begin
            LKQ_READY_2_e2: cover ($past(head_stage) == 4'd2);
            LKQ_READY_2_e3: cover ($past(head_stage) == 4'd3);
            LKQ_READY_2_e4: cover ($past(head_stage) == 4'd4);
            LKQ_READY_2_e5: cover ($past(head_stage) == 4'd5);
            LKQ_READY_2_e6: cover ($past(head_stage) == 4'd6);
            LKQ_READY_2_e7: cover ($past(head_stage) == 4'd7);
            LKQ_READY_2_e8: cover ($past(head_stage) == 4'd8);
            LKQ_READY_2_e9: cover ($past(head_stage) == 4'd9);
            LKQ_READY_2_e10: cover ($past(head_stage) == 4'd10);
            LKQ_READY_2_e11: cover ($past(head_stage) == 4'd11);
        end

        LKQ_STALL_1_before_e8: cover (clear_e8 && immediate_acq_q[6]);
        LKQ_STALL_1_exact_e8: cover (grant_at_e8 && step_q);
        LKQ_STALL_1_late_e8: cover (grant_at_e8 && !step_q && stall_q != 0);
        LKQ_STALL_2_release: cover (clear_e8 && count_q != 0 &&
                                    head_stage == 4'd8 && order_q[0].rel);
        LKQ_STALL_3_older: cover (pending_acquire && head_stage > 4'd8);
        LKQ_STALL_3_full_past_e11: cover (pending_acquire && head_stage == 4'd12 &&
                                        count_q == CAPACITY);
        PIPE_STALL_2_resume: cover (clear_e8 && pipe_i.step && $past(grant_at_e8));
        if (pending_acquire && !pipe_i.step) begin
            PIPE_STALL_1_south: cover (stall_o == 4'b0001);
            PIPE_STALL_1_west: cover (stall_o == 4'b0010);
            PIPE_STALL_1_north: cover (stall_o == 4'b0100);
            PIPE_STALL_1_local: cover (stall_o == 4'b1000);
        end

        if (!rst_n) begin
            full_retired_q <= 1'b0;
            full_gap_q <= 1'b0;
        end else begin
            full_retired_q <= defined && count_q == CAPACITY && head_stage == 4'd12 && ack &&
                              $past(count_q == CAPACITY && head_stage == 4'd11 && pipe_i.step && !pop);
            full_gap_q <= full_retired_q && req == 0 && count_q != 0;
        end
        LKQ_REQ_1_tag_after_full: cover (defined && ack && $past(full_gap_q && tag_start_matches));
    end

    for (genvar b = 0; b < 4; b++) begin : gen_tag_bit
        always @(posedge clk) begin
            LKQ_REQ_1_tag_zero: cover (defined && ack && $past(tag_start_matches &&
                                                            chosen_tag_bit_q == 2'(b) && !tag_bit_q));
            LKQ_REQ_1_tag_one: cover (defined && ack && $past(tag_start_matches &&
                                                           chosen_tag_bit_q == 2'(b) && tag_bit_q));
        end
    end
    `include "coverage.svh"
`endif
endmodule

bind ct_lockq ct_lockq_checks #(.LOCK_Q_DEPTH(LOCK_Q_DEPTH)) checks (.*);
/* verilator lint_on UNUSEDSIGNAL */
