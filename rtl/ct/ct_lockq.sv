// Queue of the lock instructions acq and rel. The behavior is specified in
// docs/spec/ct/ct_lockq.md and docs/spec/ct/pipeline.md. Rule names from these documents
// mark the code that implements them.
//
// The queue is a shift register with the head in slot 0, so the request fields come
// straight from registers. The packets move on while their instructions wait here. One bit
// per stage follows them and tells which stage the head is in, for the stores that a
// release waits for, and whether the acquire in E8 has completed.
//
// pipe_i.step arrives late and depends on stall_o and full_o. Both outputs are therefore
// registers, and every next state is prepared for both values of step.
module ct_lockq import oxd_pkg::*, ct_pkg::*; #(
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
    output oxd_lock_req_t [3:0] lk_req_o,
    input logic [3:0] lk_gnt_i,
    output logic [3:0] stall_o,
    output logic full_o,
    output logic evt_unavail_o,
    output logic idle_o
);
    if (LOCK_Q_DEPTH != 7 && LOCK_Q_DEPTH != 8) begin : gen_invalid_lock_q_depth
        $fatal(1, "LOCK_Q_DEPTH must be one of 7, 8");
    end

    localparam int unsigned WAIT_STAGE = 8;  // An acquire holds the pipeline here
    localparam int unsigned LAST_STAGE = 11;
    localparam int unsigned LAST_SLOT  = LOCK_Q_DEPTH - 1;

    typedef struct packed {
        logic       rel;
        logic [1:0] dir;
        logic [3:0] id;
        logic [6:0] val;
        logic [3:0] tag;
    } slot_t;

    // Lock instruction of the packet in E1
    ct_lk_ctl_t e1_q;
    logic [3:0] e1_tag_q;

    // Queue. The used slots are 0 to n - 1, oldest first. The packets of the oldest ones
    // may have left E11 already, which past_q marks.
    slot_t [LAST_SLOT:0] slot_q;
    logic  [LAST_SLOT:0] used_q, used_kept, used_d;
    logic  [LAST_SLOT:0] past_q, past_kept, past_d;

    // Contents of the stages, indexed by the number of the stage
    logic [LAST_STAGE:2]        open_q, open_kept, open_d; // In the queue, not completed
    logic [WAIT_STAGE-1:2]      acq_q;
    logic [WAIT_STAGE-1:2][1:0] dir_q;

    // Output registers. req_q and stall_q are one-hot or zero.
    logic [3:0] req_q, req_d;
    logic [3:0] stall_q, stall_d;
    logic       full_q, full_d;
    logic       evt_q;

    logic req_last_q; // There was a request in the previous cycle
    logic quiesce_q;  // quiesce_i in the previous cycle

    // Directions that have a lock module. The local one always exists.
    logic [3:0] present;
    assign present = {1'b1, nbr_i};

    // ---------------------------------------------------------------------------
    // Instruction in E1
    // ---------------------------------------------------------------------------
    logic       e1_valid;
    logic [5:0] e1_id;
    slot_t      e1_slot;

    // LKQ_COND
    assign e1_valid = e1_q.valid && (!e1_q.cond || r26_i);

    // LKQ_ID, LKQ_VAL
    assign e1_id       = e1_q.id_reg ? a_i : e1_q.id;
    assign e1_slot.rel = e1_q.rel;
    assign e1_slot.dir = e1_id[5:4];
    assign e1_slot.id  = e1_id[3:0];
    assign e1_slot.val = b_i;
    assign e1_slot.tag = e1_tag_q;

    // ---------------------------------------------------------------------------
    // Head of the queue
    // ---------------------------------------------------------------------------
    slot_t               head;
    logic                head_present;
    logic [LAST_STAGE:2] st_pend;
    logic [LAST_STAGE:2] older_open; // An older stage has an open instruction
    logic                ready, done;

    assign head         = slot_q[0];
    assign head_present = present[head.dir];
    assign st_pend      = st_pend_i;

    always_comb begin
        older_open = '0;
        for (int unsigned k = LAST_STAGE - 1; k >= 2; k--)
            older_open[k] = older_open[k+1] || open_q[k+1];
    end

    // LKQ_READY. The head is in the oldest stage with an open instruction, unless its
    // packet has left E11. Its own stage and the older ones have no older_open.
    assign ready = !head.rel || past_q[0] || (st_pend & ~older_open) == '0;

    // LKQ_DONE, LKQ_UNAVAIL. LKQ_QUIESCE: an answer that comes after the request has been
    // withdrawn finds req_q at 0 and is ignored.
    assign done = (req_q & lk_gnt_i) != '0 || (used_q[0] && !head_present);

    // LKQ_REQ, LKQ_QUIESCE. LKQ_GAP: req_q is 0 in the cycle after the answer, and only then
    // is the next head looked at.
    always_comb begin
        req_d = '0;
        if (!quiesce_i && !done) begin
            if (req_q != '0)
                req_d = req_q;
            else if (used_q[0] && ready)
                req_d[head.dir] = 1'b1;
        end
    end

    // ---------------------------------------------------------------------------
    // Completion and advance
    // ---------------------------------------------------------------------------
    // What is left when the head completes. Only the oldest open stage has no older_open.
    assign used_kept = done ? used_q >> 1 : used_q;
    assign past_kept = done ? past_q >> 1 : past_q;
    assign open_kept = (done && !past_q[0]) ? open_q & older_open : open_q;

    // PIPE_STEP
    always_comb begin
        used_d  = used_kept;
        past_d  = past_kept;
        open_d  = open_kept;
        stall_d = open_kept[WAIT_STAGE] ? stall_q : '0;
        full_d  = e1_q.valid && used_kept[LAST_SLOT];
        if (pipe_i.step) begin
            // LKQ_ENQ. LKQ_FULL keeps E1 from advancing while the last slot is used.
            if (e1_valid)
                used_d = {used_kept[LAST_SLOT-1:0], 1'b1};
            if (open_kept[LAST_STAGE])
                past_d = {past_kept[LAST_SLOT-1:0], 1'b1};
            open_d = {open_kept[LAST_STAGE-1:2], e1_valid};
            // LKQ_STALL
            stall_d = '0;
            stall_d[dir_q[WAIT_STAGE-1]] = open_kept[WAIT_STAGE-1] && acq_q[WAIT_STAGE-1];
            // LKQ_FULL
            full_d = pipe_i.iss && ctl_i.valid && used_d[LAST_SLOT];
        end
    end

    // LKQ_RST, PIPE_RST
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            e1_q       <= '0;
            used_q     <= '0;
            past_q     <= '0;
            open_q     <= '0;
            req_q      <= '0;
            stall_q    <= '0;
            full_q     <= 1'b0;
            evt_q      <= 1'b0;
            req_last_q <= 1'b0;
            quiesce_q  <= 1'b0;
        end else begin
            // PIPE_CTL
            if (pipe_i.step) begin
                e1_q       <= ctl_i;
                e1_q.valid <= pipe_i.iss && ctl_i.valid;
            end
            used_q     <= used_d;
            past_q     <= past_d;
            open_q     <= open_d;
            req_q      <= req_d;
            stall_q    <= stall_d;
            full_q     <= full_d;
            evt_q      <= pipe_i.step && e1_valid && !present[e1_slot.dir]; // LKQ_EVT
            req_last_q <= req_q != '0;
            quiesce_q  <= quiesce_i;
        end
    end

    // The rest has no effect without the bits above and needs no reset. The instruction in
    // E1 enters all free slots, because only used_q makes one of them count. This keeps
    // pipe_i.step away from the slots.
    slot_t [LAST_SLOT:0] slot_shift;
    logic  [LAST_SLOT:0] used_shift;

    assign slot_shift = {e1_slot, slot_q[LAST_SLOT:1]};
    assign used_shift = used_q >> 1;

    always_ff @(posedge clk) begin
        if (pipe_i.step) begin
            e1_tag_q <= pipe_i.seq;
            acq_q    <= {acq_q[WAIT_STAGE-2:2], !e1_q.rel};
            dir_q    <= {dir_q[WAIT_STAGE-2:2], e1_slot.dir};
        end
        for (int unsigned i = 0; i <= LAST_SLOT; i++) begin
            if (done || (e1_q.valid && !used_q[i]))
                slot_q[i] <= used_shift[i] ? slot_shift[i] : e1_slot;
        end
    end

    // ---------------------------------------------------------------------------
    // Outputs (LKQ_COMB)
    // ---------------------------------------------------------------------------
    // LKQ_REQ_VALID: all directions share the fields, and only req tells them apart.
    for (genvar d = 0; d < 4; d++) begin : gen_lk_req
        assign lk_req_o[d].req = req_q[d];
        assign lk_req_o[d].id  = head.id;
        assign lk_req_o[d].op  = head.rel ? OXD_LOCK_REL : OXD_LOCK_ACQ;
        assign lk_req_o[d].val = head.val;
        assign lk_req_o[d].tag = head.tag;
    end

    assign stall_o       = stall_q;
    assign full_o        = full_q;
    assign evt_unavail_o = evt_q;

    // LKQ_IDLE
    assign idle_o = !req_last_q && (quiesce_q || (!used_q[0] && !e1_q.valid));
endmodule
