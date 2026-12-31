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

    typedef struct packed {
        logic [1:0] direction;
        logic [3:0] id;
        logic [6:0] val;
        logic [3:0] tag;
        logic rel;
        logic [3:0] stage;
    } entry_t;

    localparam int COUNT_W = $clog2(LOCK_Q_DEPTH + 1);

    entry_t queue_q [LOCK_Q_DEPTH];
    entry_t queue_d [LOCK_Q_DEPTH];
    logic [COUNT_W-1:0] count_q, count_d;
    ct_lk_ctl_t e1_q;
    logic [3:0] seq_q;
    logic [3:0] waiting_q [2:8];
    logic [3:0] waiting_d [2:8];
    logic requesting_q, prior_req_q, prior_quiesce_q;
    logic requesting_d;
    logic event_d;
    logic complete;
    logic [5:0] lock_id;
    logic older_pending;
    entry_t head;

    function automatic logic unavailable(input logic [1:0] direction);
        case (direction)
            2'd0: return !nbr_i[0];
            2'd1: return !nbr_i[1];
            2'd2: return !nbr_i[2];
            default: return 1'b0;
        endcase
    endfunction

    assign head = queue_q[0];
    assign full_o = e1_q.valid && count_q == COUNT_W'(LOCK_Q_DEPTH);
    assign stall_o = waiting_q[8];
    assign idle_o = !prior_req_q && (prior_quiesce_q || (count_q == 0 && !e1_q.valid));

    always_comb begin
        for (int d = 0; d < 4; d++) begin
            // Request payload is undefined when req is low.
            lk_req_o[d] = 18'h1ffff;
        end
        if (requesting_q) begin
            lk_req_o[head.direction] = '{
                req: 1'b1, id: head.id, op: head.rel ? OXD_LOCK_REL : OXD_LOCK_ACQ,
                val: head.val, tag: head.tag
            };
        end
    end

    always_comb begin
        complete = count_q != 0 &&
            (unavailable(head.direction) || (requesting_q && lk_gnt_i[head.direction]));
        older_pending = 1'b0;
        for (int n = 2; n <= 11; n++) begin
            older_pending |= (4'(n) >= head.stage) && st_pend_i[n-2];
        end

        requesting_d = count_q != 0 && !complete && !quiesce_i &&
            (requesting_q || !head.rel || !older_pending);
        count_d = count_q;
        queue_d = queue_q;
        waiting_d = waiting_q;
        event_d = 1'b0;
        lock_id = e1_q.id_reg ? a_i : e1_q.id;

        if (complete) begin
            count_d = count_q - 1'b1;
            for (int n = 0; n < LOCK_Q_DEPTH - 1; n++) begin
                queue_d[n] = queue_q[n+1];
            end
            for (int n = 2; n <= 8; n++) begin
                if (head.stage == 4'(n))
                    waiting_d[n] = '0;
            end
        end
        if (pipe_i.step) begin
            for (int n = 0; n < LOCK_Q_DEPTH; n++) begin
                if (queue_d[n].stage < 4'd12)
                    queue_d[n].stage = queue_d[n].stage + 1'b1;
            end
            for (int n = 8; n > 2; n--) begin
                waiting_d[n] = waiting_d[n-1];
            end
            waiting_d[2] = '0;
            if (e1_q.valid && (!e1_q.cond || r26_i)) begin
                if (count_d < COUNT_W'(LOCK_Q_DEPTH)) begin
                    queue_d[count_d[$clog2(LOCK_Q_DEPTH)-1:0]] = '{
                        direction: lock_id[5:4], id: lock_id[3:0], val: b_i,
                        tag: seq_q, rel: e1_q.rel, stage: 4'd2
                    };
                    count_d = count_d + 1'b1;
                end
                if (!e1_q.rel)
                    waiting_d[2][lock_id[5:4]] = 1'b1;
                event_d = unavailable(lock_id[5:4]);
            end
        end
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            count_q <= '0;
            e1_q <= '0;
            seq_q <= '0;
            for (int n = 2; n <= 8; n++) begin
                waiting_q[n] <= '0;
            end
            requesting_q <= 1'b0;
            prior_req_q <= 1'b0;
            prior_quiesce_q <= 1'b0;
            evt_unavail_o <= 1'b0;
        end else begin
            count_q <= count_d;
            queue_q <= queue_d;
            waiting_q <= waiting_d;
            requesting_q <= requesting_d;
            prior_req_q <= requesting_q;
            prior_quiesce_q <= quiesce_i;
            evt_unavail_o <= event_d;
            if (pipe_i.step) begin
                e1_q <= pipe_i.iss ? ctl_i : '0;
                if (pipe_i.iss)
                    seq_q <= pipe_i.seq;
            end
        end
    end
endmodule
