/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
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

    localparam int COUNT_W = $clog2(LOCK_Q_DEPTH + 1);
    localparam logic [COUNT_W-1:0] CAPACITY = COUNT_W'(LOCK_Q_DEPTH);

    typedef struct packed {
        logic [3:0] stage;
        logic [1:0] dir;
        logic rel;
    } entry_t;

    ct_lk_ctl_t e1_q;
    localparam int SLOT_W = $clog2(LOCK_Q_DEPTH);
    logic [3:0] tag_q;
    typedef struct packed {
        logic [3:0] id;
        logic [6:0] val;
        logic [3:0] tag;
    } payload_t;
    payload_t [LOCK_Q_DEPTH-1:0] payload_q;
    payload_t head_payload;
    logic [3:0] request_id_q;
    logic [6:0] request_val_q;
    oxd_lock_op_e request_op_q;
    logic [SLOT_W-1:0] read_slot_q, write_slot_q;
    logic [3:0] grants_for_request;
    entry_t [LOCK_Q_DEPTH-1:0] queue_q, queue_d;
    entry_t new_entry, head;
    logic [COUNT_W-1:0] size_q, size_d;
    logic launched_q, had_req_q, was_quiesce_q;
    logic enqueue, retire, unavailable, available_head, may_launch;
    logic [5:0] lock_id;
    logic [3:0] available;

    assign available = {1'b1, nbr_i};
    assign lock_id = e1_q.id_reg ? a_i : e1_q.id;
    assign enqueue = pipe_i.step && e1_q.valid && (!e1_q.cond || r26_i);
    assign new_entry = {4'd2, lock_id[5:4], e1_q.rel};
    assign head = queue_q[0];
    assign head_payload = payload_q[read_slot_q];
    assign unavailable = !available[head.dir];
    assign available_head = size_q != 0 && !unavailable;
    for (genvar dir = 0; dir < 4; dir++) begin : gen_grant
        assign grants_for_request[dir] = lk_req_o[dir].req && lk_gnt_i[dir];
    end
    assign retire = size_q != 0 && (unavailable || (|grants_for_request));

    always_comb begin
        may_launch = available_head;
        for (int stage = 2; stage <= 11; stage++) begin
            if (head.rel && int'(head.stage) <= stage && st_pend_i[stage-2])
                may_launch = 1'b0;
        end

        queue_d = queue_q;
        if (pipe_i.step) begin
            for (int slot = 0; slot < LOCK_Q_DEPTH; slot++) begin
                if (queue_q[slot].stage != 4'd12)
                    queue_d[slot].stage = queue_q[slot].stage + 1'b1;
            end
        end
        if (retire)
            queue_d = queue_d >> $bits(entry_t);
        size_d = size_q - COUNT_W'(retire);
        if (enqueue && size_d < CAPACITY) begin
            queue_d[size_d[$clog2(LOCK_Q_DEPTH)-1:0]] = new_entry;
            size_d = size_d + 1'b1;
        end
    end

    always_comb begin
        lk_req_o = '0;
        if (launched_q) begin
            lk_req_o[head.dir].req = 1'b1;
            lk_req_o[head.dir].id = request_id_q;
            lk_req_o[head.dir].op = request_op_q;
            lk_req_o[head.dir].val = signed'(request_val_q);
            lk_req_o[head.dir].tag = head_payload.tag;
        end

        stall_o = '0;
        for (int slot = 0; slot < LOCK_Q_DEPTH; slot++) begin
            if (slot < int'(size_q) && queue_q[slot].stage == 4'd8 && !queue_q[slot].rel)
                stall_o[queue_q[slot].dir] = 1'b1;
        end
    end

    assign full_o = e1_q.valid && size_q == CAPACITY;
    assign idle_o = !had_req_q && ((size_q == 0 && !e1_q.valid) || was_quiesce_q);

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            e1_q <= '0;
            tag_q <= '0;
            payload_q <= '0;
            request_id_q <= '0;
            request_val_q <= '0;
            request_op_q <= OXD_LOCK_REL;
            read_slot_q <= '0;
            write_slot_q <= '0;
            queue_q <= '0;
            size_q <= '0;
            launched_q <= 1'b0;
            had_req_q <= 1'b0;
            was_quiesce_q <= 1'b0;
            evt_unavail_o <= 1'b0;
        end else begin
            if (pipe_i.step) begin
                e1_q <= pipe_i.iss ? ctl_i : '0;
                tag_q <= pipe_i.seq;
            end
            if (retire)
                read_slot_q <= read_slot_q == SLOT_W'(LOCK_Q_DEPTH-1) ? '0 : read_slot_q + 1'b1;
            if (enqueue) begin
                payload_q[write_slot_q] <= {lock_id[3:0], b_i, tag_q};
                write_slot_q <= write_slot_q == SLOT_W'(LOCK_Q_DEPTH-1) ? '0 : write_slot_q + 1'b1;
            end
            queue_q <= queue_d;
            size_q <= size_d;
            launched_q <= !quiesce_i && !retire && (may_launch || launched_q);
            if (!launched_q && may_launch) begin
                request_id_q <= head_payload.id;
                request_val_q <= head_payload.val;
                request_op_q <= head.rel ? OXD_LOCK_REL : OXD_LOCK_ACQ;
            end
            had_req_q <= launched_q;
            was_quiesce_q <= quiesce_i;
            evt_unavail_o <= enqueue && !available[lock_id[5:4]];
        end
    end
endmodule
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
