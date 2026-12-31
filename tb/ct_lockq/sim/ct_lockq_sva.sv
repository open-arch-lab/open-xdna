// Assertions on the ports. The macros are described in tb/lib/sim/oxd_sva_pkg.sv.
module ct_lockq_sva import oxd_pkg::*, ct_pkg::*; #(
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
    bit failed /* verilator public_flat_rd */ = 1'b0;
    bit defined;
    initial defined = 1'b0;

    // Number E1 departures of effective locks in issue order. The outstanding
    // range of departure numbers is contiguous, since only the oldest retires.
    // The numbering period exceeds the queue depth plus the pipeline length, so
    // an already retired acquire still in E8 cannot alias an outstanding lock.
    typedef logic [4:0] lock_number_t;
    typedef struct packed {
        logic is_release;
        logic missing;
        logic [1:0] direction;
        logic [3:0] tag;
        logic [9:0] store_mask;
    } departure_t;
    typedef struct packed {
        logic acquire;
        lock_number_t number;
        logic [1:0] direction;
    } stage_lock_t;

    ct_lk_ctl_t e1;
    logic [3:0] issue_index, e1_tag;
    logic [10:0] real_packet;
    stage_lock_t e2_to_e8 [2:8];
    departure_t departure [2**$bits(lock_number_t)];
    lock_number_t departures, completions;
    wire lock_number_t occupancy = departures - completions;
    wire departure_t oldest = departure[completions];
    wire stage_lock_t e8 = e2_to_e8[8];
    wire lock_number_t e8_offset = e8.number - completions;

    wire logic [1:0] e1_direction = e1.id_reg ? a_i[5:4] : e1.id[5:4];
    wire logic [3:0] neighbors = {1'b1, nbr_i};
    wire e1_missing = !neighbors[e1_direction];
    wire leaving_e1 = pipe_i.step && e1.valid;
    wire record_departure = leaving_e1 && (!e1.cond || r26_i);
    wire has_oldest = occupancy != 0;
    wire missing_head = has_oldest && oldest.missing;
    wire release_head = has_oldest && !oldest.missing && oldest.is_release;
    wire stores_clear = (oldest.store_mask & st_pend_i) == '0;
    wire eligible_head = has_oldest && !oldest.missing && (!oldest.is_release || stores_clear);

    logic [3:0] expected_req, previous_expected_req;
    wire grant_completes = |(expected_req & lk_gnt_i);
    wire retire_head = missing_head || grant_completes;
    wire e8_is_head = e8.acquire && has_oldest && e8_offset == 0;
    wire [3:0] expected_stall = (e8.acquire && e8_offset < occupancy)
        ? (4'b0001 << e8.direction) : '0;
    wire expected_full = e1.valid && (occupancy == lock_number_t'(LOCK_Q_DEPTH));
    logic expected_event;
    bit previous_quiesce;
    wire expected_idle = previous_expected_req == '0 &&
        ((!has_oldest && !e1.valid) || previous_quiesce);

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            e1 <= '0;
            issue_index <= '0;
            e1_tag <= '0;
            real_packet <= '0;
            e2_to_e8 <= '{default: '0};
            departure <= '{default: '0};
            departures <= '0;
            completions <= '0;
            expected_req <= '0;
            previous_expected_req <= '0;
            expected_event <= 1'b0;
        end else begin
            previous_expected_req <= expected_req;
            expected_event <= record_departure && e1_missing;
            // Eligibility is sampled one cycle ahead of the new request.
            // A grant retires the current head even on entry to quiesce.
            if (quiesce_i || retire_head)
                expected_req <= '0;
            else if (eligible_head)
                expected_req <= 4'b0001 << oldest.direction;

            if (retire_head)
                completions <= completions + 1'b1;

            if (pipe_i.step) begin
                real_packet <= {real_packet[9:0], pipe_i.iss};
                e1 <= pipe_i.iss ? ctl_i : '0;
                if (pipe_i.iss) begin
                    e1_tag <= issue_index;
                    issue_index <= issue_index + 1'b1;
                end

                for (int stage = 8; stage > 2; stage--)
                    e2_to_e8[stage] <= e2_to_e8[stage-1];
                e2_to_e8[2] <= '{record_departure && !e1.rel, departures, e1_direction};

                // E2 starts with every store bit in scope. Each advance drops
                // one younger stage from that set, including the E11 exit.
                for (int n = 0; n < $size(departure); n++) begin
                    if (record_departure && lock_number_t'(n) == departures)
                        departure[n] <= '{e1.rel, e1_missing, e1_direction, e1_tag, '1};
                    else
                        departure[n].store_mask <= departure[n].store_mask << 1;
                end
                if (record_departure)
                    departures <= departures + 1'b1;
            end
        end
    end

    logic [3:0] req;
    oxd_lock_req_t [3:0] previous_payload;
    logic valid_request_fields, request_fields_held, request_tags_match;
    always_comb begin
        valid_request_fields = 1'b1;
        request_fields_held = 1'b1;
        request_tags_match = 1'b1;
        for (int d = 0; d < 4; d++) begin
            req[d] = lk_req_o[d].req;
            if (expected_req[d]) begin
                valid_request_fields &= req[d] && !$isunknown(lk_req_o[d]) &&
                    lk_req_o[d].op == (oldest.is_release ? OXD_LOCK_REL : OXD_LOCK_ACQ);
                request_tags_match &= lk_req_o[d].tag == oldest.tag;
                if (previous_expected_req[d])
                    request_fields_held &= lk_req_o[d] == previous_payload[d];
            end
        end
    end

    bit previous_reset_released, previous_step, previous_defined, previous_idle;
    logic [2:0] previous_nbr;
    logic [9:0] previous_pending;
    logic [5:0] previous_a;
    logic [6:0] previous_b;
    logic previous_r26;
    logic [3:0] previous_req, grants_in_run;
    bit [2:0] quiesce_reset_cycles;

    // The partner can grant a request sampled in the first reset cycle. Its
    // physical request run remains relevant until the request is actually low.
    wire grant_ok = (lk_gnt_i & (~previous_req | grants_in_run)) == '0;
    // LSU controls are outside this interface. A pending bit requires a real
    // packet and cannot reappear for that packet after it has gone low.
    wire [9:0] possible_pending = previous_step ? {previous_pending[8:0], 1'b1} : previous_pending;
    wire pend_ok = (st_pend_i & ~(real_packet[10:1] & possible_pending)) == '0;
    wire nbr_ok = nbr_i == previous_nbr;
    wire step_ok = (!pipe_i.step || (!quiesce_i && stall_o == '0 && !full_o)) &&
        (!pipe_i.iss || (pipe_i.step && pipe_i.seq == issue_index));
    // All binary encodings of the meaningful fields are supported. The
    // immediate field is irrelevant in register mode, as are the fields of NOP.
    wire ctl_ok = !$isunknown(ctl_i.valid) && (!ctl_i.valid ||
        (!$isunknown({ctl_i.rel, ctl_i.cond, ctl_i.id_reg}) &&
         (ctl_i.id_reg || !$isunknown(ctl_i.id))));
    wire held_operands = rst_n && previous_reset_released && !previous_step && e1.valid;
    wire operands_ok = (b_i === previous_b) && (!e1.id_reg || a_i === previous_a) &&
        (!e1.cond || r26_i === previous_r26);
    wire quiesce_release = previous_quiesce && !quiesce_i;
    // An already active quiesce identifies the start of the soft-reset phase.
    // The reset input by itself does not distinguish hard reset from soft reset.
    wire soft_reset_start = previous_quiesce && quiesce_i &&
        previous_reset_released && !rst_n && quiesce_reset_cycles == 0;
    wire quiesce_ok = (!quiesce_release || (rst_n && quiesce_reset_cycles == 4)) &&
        (!soft_reset_start || previous_idle);
    wire violated = (previous_defined && !grant_ok) || !pend_ok ||
        (previous_reset_released && !nbr_ok) || (rst_n && !step_ok) ||
        (rst_n && pipe_i.iss && !ctl_ok) || (held_operands && !operands_ok) || !quiesce_ok;

    always_ff @(posedge clk) begin
        if (!rst_n)
            defined <= 1'b1;
        else if (violated)
            defined <= 1'b0;

        previous_reset_released <= rst_n;
        previous_quiesce <= quiesce_i;
        previous_step <= pipe_i.step;
        previous_defined <= defined;
        previous_idle <= idle_o;
        previous_nbr <= nbr_i;
        previous_pending <= rst_n ? st_pend_i : '0;
        previous_a <= a_i;
        previous_b <= b_i;
        previous_r26 <= r26_i;
        previous_req <= req;
        previous_payload <= lk_req_o;
        grants_in_run <= defined ? (req & (grants_in_run | lk_gnt_i)) : '0;

        if (!quiesce_i)
            quiesce_reset_cycles <= '0;
        else if (!rst_n && quiesce_reset_cycles < 4)
            quiesce_reset_cycles <= quiesce_reset_cycles + 1'b1;
    end

    `OXD_ENV(LKQ_ENV_PEND, 1'b1, pend_ok)
    `OXD_ENV(LKQ_ENV_GNT, previous_defined && |lk_gnt_i, grant_ok)
    `OXD_ENV(LKQ_ENV_NBR, previous_reset_released, nbr_ok)
    `OXD_ENV(PIPE_ENV_STEP, rst_n, step_ok)
    `OXD_ENV(PIPE_ENV_CTL, rst_n && pipe_i.iss, ctl_ok)
    `OXD_ENV(PIPE_ENV_OPND, held_operands, operands_ok)
    `OXD_ENV(PIPE_ENV_QUIESCE, previous_quiesce, quiesce_ok)

    // Windows are derived from the input history, including when a faulty DUT
    // omits the output entirely. Grant provenance above uses the wire protocol.
    `OXD_ASSERT(LKQ_REQ, 1'b1, (|req) == (|expected_req))
    `OXD_ASSERT(LKQ_REQ_VALID, |expected_req, valid_request_fields)
    `OXD_ASSERT(LKQ_ID_DIRECTION, |expected_req, req == expected_req)
    `OXD_ASSERT(LKQ_COND, $past(rst_n && leaving_e1 && e1.cond && !r26_i), !evt_unavail_o)
    `OXD_ASSERT(LKQ_ENQ, $past(rst_n && record_departure), !idle_o)
    `OXD_ASSERT(LKQ_FULL, 1'b1, full_o == expected_full)
    `OXD_ASSERT(LKQ_UNAVAIL, missing_head, req == '0)
    `OXD_ASSERT(LKQ_UNAVAIL_E8_DONE, $past(rst_n && missing_head && e8_is_head), stall_o == '0)
    `OXD_ASSERT(LKQ_READY, $past(rst_n && release_head && expected_req == '0 && !quiesce_i),
        req == ($past(stores_clear) ? (4'b0001 << $past(oldest.direction)) : '0))
    `OXD_ASSERT(LKQ_DONE, $past(rst_n && grant_completes),
        (req & $past(expected_req)) == '0 && (!$past(e8_is_head) || stall_o == '0))
    `OXD_ASSERT(LKQ_GAP, 1'b1, $onehot0(req) &&
        (!previous_defined || previous_req == '0 || req == '0 || req == previous_req) &&
        (!$past(rst_n && grant_completes) || req == '0))
    `OXD_ASSERT(LKQ_STALL, 1'b1, stall_o == expected_stall)
    `OXD_ASSERT(LKQ_EVT, 1'b1, evt_unavail_o == expected_event)
    `OXD_ASSERT(LKQ_QUIESCE, previous_quiesce, req == '0 && stall_o == expected_stall)
    `OXD_ASSERT(LKQ_IDLE, 1'b1, idle_o == expected_idle)
    `OXD_ASSERT(LKQ_RST, !previous_reset_released,
        req == '0 && stall_o == '0 && !full_o && !evt_unavail_o && idle_o)

    `OXD_ASSERT(PIPE_STEP, !previous_step && previous_reset_released,
        !evt_unavail_o && stall_o == expected_stall)
    // D validity is hidden. Check the visible effect of an advance without issue.
    `OXD_ASSERT(PIPE_ISS, previous_reset_released && $past(pipe_i.step && !pipe_i.iss), !full_o)
    `OXD_ASSERT(PIPE_SEQ, |expected_req, req == expected_req && request_tags_match)
    `OXD_ASSERT(PIPE_CTL, !real_packet[0] && previous_reset_released,
        !full_o && evt_unavail_o == expected_event)
    `OXD_ASSERT(PIPE_EMPTY, !real_packet[7], stall_o == '0)
    `OXD_ASSERT(PIPE_OPND_HOLD, |(expected_req & previous_expected_req), request_fields_held)
    `OXD_ASSERT(PIPE_ONCE, !has_oldest, req == '0)
    `OXD_ASSERT(PIPE_NO_SPEC, !has_oldest && !e1.valid, req == '0 && !full_o && !evt_unavail_o)
    `OXD_ASSERT(PIPE_STALL, expected_stall == '0 && !expected_full, stall_o == '0 && !full_o)
    `OXD_ASSERT(PIPE_IDLE, expected_idle, idle_o && req == '0)
    `OXD_ASSERT(PIPE_RST, !previous_reset_released, stall_o == '0 && !evt_unavail_o)
    `OXD_ASSERT(PIPE_QUIESCE, previous_quiesce, idle_o == (previous_expected_req == '0) && !evt_unavail_o)
endmodule

bind ct_lockq ct_lockq_sva #(.LOCK_Q_DEPTH(LOCK_Q_DEPTH)) sva (.*);
