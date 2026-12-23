// Sixteen 6-bit counting semaphores shared by eight request ports and the
// configuration port. The behavior is specified in docs/spec/ct/ct_lock.md. Rule
// names from that document mark the code that implements them.
//
// Each requester evaluates its operation against the lock it names, once and
// independently of the other requesters. Each lock then selects one requester
// whose condition holds and loads the result that requester has computed, so the
// addition runs in parallel with the arbitration.
module ct_lock import oxd_pkg::*, ct_lock_pkg::*; (
    input  logic                clk,
    input  logic                rst_n,
    input  oxd_lock_req_t [7:0] lk_req_i,
    output logic          [7:0] lk_gnt_o,
    output logic          [7:0] lk_pend_o,
    input  logic                cfg_req_i,
    input  logic                cfg_we_i,
    input  logic         [19:0] cfg_addr_i,
    input  logic         [31:0] cfg_wdata_i,
    output logic                cfg_ack_o,
    output logic         [31:0] cfg_rdata_o,
    output logic                lk_err_o
);
    localparam int unsigned NUM_LOCKS = LOCKN_VALUE_COUNT;
    localparam int unsigned NUM_PORTS = 8;
    // Requesters 0 to 7 are the request ports. The lock request window is the last.
    localparam int unsigned NUM_REQUESTERS = NUM_PORTS + 1;
    localparam int unsigned WIN = NUM_PORTS;

    typedef struct packed {
        logic              valid;
        logic        [3:0] id;
        logic              acq;
        logic signed [6:0] val;
    } lock_op_t;

    // State of the specification. lock_q[n] is L[n].
    logic [NUM_LOCKS-1:0][5:0] lock_q, lock_d;
    logic [NUM_LOCKS-1:0][3:0] first_q, first_d;
    logic [NUM_PORTS-1:0]      done_q, done_d;
    logic [NUM_LOCKS-1:0]      ovf_q, ovf_d, unf_q, unf_d;

    // Output registers
    logic [NUM_PORTS-1:0] gnt_q, pend_q, pend_d;
    logic                 cfg_ack_q, cfg_ack_d;
    logic [15:0]          cfg_rdata_q, cfg_rdata_d;

    // Per requester
    lock_op_t [NUM_REQUESTERS-1:0]      op;
    logic     [NUM_REQUESTERS-1:0]      cand;
    logic     [NUM_REQUESTERS-1:0][5:0] result;
    logic     [NUM_REQUESTERS-1:0]      sets_ovf, sets_unf;
    logic     [NUM_REQUESTERS-1:0]      executed;

    // Per lock: the requester that executes, one-hot or zero
    logic [NUM_LOCKS-1:0][NUM_REQUESTERS-1:0] exec;

    // ---------------------------------------------------------------------------
    // Configuration port decode
    // ---------------------------------------------------------------------------
    localparam logic [19:0] VALUE_BASE  = 20'(LOCKN_VALUE_OFFSET);
    localparam logic [19:0] WINDOW_BASE = 20'(LOCK_REQUEST_OFFSET);

    logic                 cfg_active, cfg_rd, cfg_wr;
    logic                 sel_value, sel_ovf, sel_unf, sel_window;
    logic [3:0]           value_id;
    logic [NUM_LOCKS-1:0] ovf_clear, unf_clear;

    // CFG_ONCE: the request seen during the acknowledge belongs to the finished
    // access. A window read that lost the rotation needs no state of its own. The
    // master holds it (CFG_ENV_HOLD), so it is decoded again in the next cycle.
    assign cfg_active = cfg_req_i && !cfg_ack_q;
    assign cfg_rd     = cfg_active && !cfg_we_i;
    assign cfg_wr     = cfg_active && cfg_we_i;

    // LOCK_RAZ_WI: an offset that matches none of these reads 0 and ignores writes.
    assign sel_value  = cfg_addr_i[19:8] == VALUE_BASE[19:8] && cfg_addr_i[3:0] == '0;
    assign sel_ovf    = cfg_addr_i == 20'(LOCKS_OVERFLOW_OFFSET);
    assign sel_unf    = cfg_addr_i == 20'(LOCKS_UNDERFLOW_OFFSET);
    assign sel_window = cfg_addr_i[19:14] == WINDOW_BASE[19:14];

    assign value_id  = cfg_addr_i[7:4];
    assign ovf_clear = {NUM_LOCKS{cfg_wr && sel_ovf}} & cfg_wdata_i[NUM_LOCKS-1:0];
    assign unf_clear = {NUM_LOCKS{cfg_wr && sel_unf}} & cfg_wdata_i[NUM_LOCKS-1:0];

    // ---------------------------------------------------------------------------
    // Operations and their results, one copy per requester
    // ---------------------------------------------------------------------------
    for (genvar i = 0; i < NUM_PORTS; i++) begin : gen_port_op
        // LOCK_CANCEL, LOCK_ONCE: only a live request that has not executed yet.
        assign op[i].valid = lk_req_i[i].req && !done_q[i];
        assign op[i].id    = lk_req_i[i].id;
        assign op[i].acq   = lk_req_i[i].op == OXD_LOCK_ACQ;
        assign op[i].val   = lk_req_i[i].val;
    end

    // LOCK_WIN_WR: a write to the window is not an operation.
    assign op[WIN].valid = cfg_rd && sel_window;
    assign op[WIN].id  = cfg_addr_i[LOCK_REQUEST_ADDR_ID_MSB:LOCK_REQUEST_ADDR_ID_LSB];
    assign op[WIN].acq = cfg_addr_i[LOCK_REQUEST_ADDR_ACQ_MSB:LOCK_REQUEST_ADDR_ACQ_LSB];
    assign op[WIN].val = cfg_addr_i[LOCK_REQUEST_ADDR_VAL_MSB:LOCK_REQUEST_ADDR_VAL_LSB];

    // LOCK_OP_RESULT
    for (genvar i = 0; i < NUM_REQUESTERS; i++) begin : gen_eval
        logic [5:0]        value;
        logic              acq_equal;
        logic signed [7:0] addend, sum;
        logic              met;

        assign value     = lock_q[op[i].id];
        assign acq_equal = op[i].acq && op[i].val >= 0;

        // The sum ranges from -64 to 126, which 8 signed bits hold exactly.
        assign addend = acq_equal ? 8'sd0 : 8'(op[i].val);
        assign sum    = signed'({2'b00, value}) + addend;

        always_comb begin
            if (!op[i].acq)
                met = 1'b1;
            else if (acq_equal)
                met = value == op[i].val[5:0];
            else
                met = sum >= 0;
        end

        assign cand[i]     = op[i].valid && met;
        assign result[i]   = sum[5:0];
        assign sets_ovf[i] = !op[i].acq && sum > 63;
        assign sets_unf[i] = !op[i].acq && sum < 0;
    end

    // ---------------------------------------------------------------------------
    // Arbitration and update, one copy per lock (LOCK_PARALLEL)
    // ---------------------------------------------------------------------------
    function automatic logic [NUM_REQUESTERS-1:0] lowest_set(
        input logic [NUM_REQUESTERS-1:0] bits
    );
        return bits & (~bits + 1'b1);
    endfunction

    for (genvar n = 0; n < NUM_LOCKS; n++) begin : gen_lock
        logic [NUM_REQUESTERS-1:0] lock_cand, upper_cand, winner;
        logic                      value_wr;

        assign value_wr = cfg_wr && sel_value && value_id == 4'(n);

        // upper_cand holds the candidates that the search meets before it wraps.
        for (genvar i = 0; i < NUM_REQUESTERS; i++) begin : gen_cand
            assign lock_cand[i]  = cand[i] && op[i].id == 4'(n);
            assign upper_cand[i] = lock_cand[i] && first_q[n] <= 4'(i);
        end

        // LOCK_RR, LOCK_ONE_OP
        assign winner = (upper_cand != '0) ? lowest_set(upper_cand) : lowest_set(lock_cand);

        // LOCK_WR_PRIO
        assign exec[n] = value_wr ? '0 : winner;

        // LOCK_UPDATE. The reset row is in the state registers.
        always_comb begin
            lock_d[n]  = lock_q[n];
            first_d[n] = first_q[n];
            if (value_wr) begin
                lock_d[n] = cfg_wdata_i[LOCKN_VALUE_VALUE_MSB:LOCKN_VALUE_VALUE_LSB];
            end else if (lock_cand != '0) begin
                // One-hot selection by the winner
                lock_d[n]  = '0;
                first_d[n] = '0;
                for (int unsigned i = 0; i < NUM_REQUESTERS; i++) begin
                    if (winner[i]) begin
                        lock_d[n]  |= result[i];
                        first_d[n] |= (i == WIN) ? 4'd0 : 4'(i + 1);
                    end
                end
            end
        end

        // LOCK_W1C: a release that sets a bit wins over a write that clears it.
        assign ovf_d[n] = (ovf_q[n] && !ovf_clear[n]) || (exec[n] & sets_ovf) != '0;
        assign unf_d[n] = (unf_q[n] && !unf_clear[n]) || (exec[n] & sets_unf) != '0;
    end

    // ---------------------------------------------------------------------------
    // Responses
    // ---------------------------------------------------------------------------
    // A requester names a single lock, so at most one term of each OR is set.
    always_comb begin
        executed = '0;
        for (int unsigned n = 0; n < NUM_LOCKS; n++)
            executed |= exec[n];
    end

    // LOCK_PEND, LOCK_ONCE
    for (genvar i = 0; i < NUM_PORTS; i++) begin : gen_port_state
        assign pend_d[i] = lk_req_i[i].req;
        assign done_d[i] = lk_req_i[i].req && (done_q[i] || executed[i]);
    end

    // LOCK_WIN_RD: only a window read whose condition holds can lose the rotation,
    // and only then is the acknowledge withheld.
    assign cfg_ack_d = cfg_active && !(cand[WIN] && !executed[WIN]);

    // CFG_RDATA, LOCK_REG_RD: the registers return their value before this update.
    always_comb begin
        cfg_rdata_d = '0;
        if (cfg_rd) begin
            if (sel_value)
                cfg_rdata_d[LOCKN_VALUE_VALUE_MSB:LOCKN_VALUE_VALUE_LSB] = lock_q[value_id];
            else if (sel_ovf)
                cfg_rdata_d = ovf_q;
            else if (sel_unf)
                cfg_rdata_d = unf_q;
            else if (sel_window)
                cfg_rdata_d[LOCK_REQUEST_OK_LSB] = executed[WIN];
        end
    end

    // LOCK_RST: a reset cycle loads only reset values, so nothing executes and no
    // access is accepted. LOCK_RST_MID: the outputs of the first reset cycle were
    // registered at its start.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            lock_q      <= '0;
            first_q     <= '0;
            done_q      <= '0;
            ovf_q       <= '0;
            unf_q       <= '0;
            gnt_q       <= '0;
            pend_q      <= '0;
            cfg_ack_q   <= '0;
            cfg_rdata_q <= '0;
        end else begin
            lock_q      <= lock_d;
            first_q     <= first_d;
            done_q      <= done_d;
            ovf_q       <= ovf_d;
            unf_q       <= unf_d;
            gnt_q       <= executed[NUM_PORTS-1:0]; // LOCK_GNT
            pend_q      <= pend_d;
            cfg_ack_q   <= cfg_ack_d;
            cfg_rdata_q <= cfg_rdata_d;
        end
    end

    // LOCK_REG_OUT. No register defines a bit above 15, so the upper half is constant.
    assign lk_gnt_o    = gnt_q;
    assign lk_pend_o   = pend_q;
    assign cfg_ack_o   = cfg_ack_q;
    assign cfg_rdata_o = {16'b0, cfg_rdata_q};

    // LOCK_ERR
    assign lk_err_o = (ovf_q | unf_q) != '0;

    // Inputs that must not affect anything: tags (LOCK_TAG) and the write data
    // bits that no register defines.
    logic [NUM_PORTS:0] unused_inputs;
    for (genvar i = 0; i < NUM_PORTS; i++) begin : gen_unused_tag
        assign unused_inputs[i] = ^lk_req_i[i].tag;
    end
    assign unused_inputs[NUM_PORTS] = ^cfg_wdata_i[31:NUM_LOCKS];
endmodule
