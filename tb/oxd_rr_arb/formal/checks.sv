// Port-only formal contract for oxd_rr_arb.
/* verilator lint_off DECLFILENAME */
module oxd_rr_arb_checks #(
    parameter int N = 4,
    parameter int IDX_W = 5
) (
    input logic clk,
    input logic rst_n,
    input logic [N-1:0] req_i,
    input logic adv_i,
    input logic any_o,
    input logic [N-1:0] gnt_o,
    input logic [IDX_W-1:0] idx_o
);
    localparam logic [IDX_W-1:0] N_VALUE = IDX_W'(N);
    logic defined;
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    logic [IDX_W-1:0] ptr_q, next_ptr;
    logic [IDX_W-1:0] observed_ptr_q, observed_next_ptr;
    logic [N-1:0] expected_gnt;
    logic [IDX_W-1:0] expected_idx;
    logic expected_any;
    integer selected;

    always_comb begin
        expected_any = |req_i;
        expected_gnt = '0;
        expected_idx = '0;
        selected = -1;
        for (int offset = 0; offset < N; offset++) begin
            int candidate;
            candidate = int'(ptr_q) + offset;
            if (candidate >= N)
                candidate = candidate - N;
            if (selected < 0 && req_i[candidate]) begin
                selected = candidate;
                expected_gnt[candidate] = 1'b1;
                expected_idx = IDX_W'(candidate);
            end
        end
        next_ptr = ptr_q;
        if (!rst_n)
            next_ptr = '0;
        else if (adv_i && expected_any) begin
            if (selected == N - 1)
                next_ptr = '0;
            else
                next_ptr = IDX_W'(selected + 1);
        end
    end

    function automatic [N-1:0] pick_for_ptr(
        input logic [IDX_W-1:0] start,
        input logic [N-1:0] requests
    );
        integer winner;
        integer candidate;
        begin
            pick_for_ptr = '0;
            winner = -1;
            for (int offset = 0; offset < N; offset++) begin
                candidate = int'(start) + offset;
                if (candidate >= N)
                    candidate = candidate - N;
                if (winner < 0 && requests[candidate]) begin
                    winner = candidate;
                    pick_for_ptr[candidate] = 1'b1;
                end
            end
        end
    endfunction

    function automatic [IDX_W-1:0] index_for_gnt(input logic [N-1:0] grant);
        begin
            index_for_gnt = '0;
            for (int k = 0; k < N; k++)
                if (grant[k])
                    index_for_gnt = IDX_W'(k);
        end
    endfunction

    function automatic logic grant_has_idx(
        input logic [N-1:0] grant,
        input logic [IDX_W-1:0] index
    );
        begin
            grant_has_idx = 1'b0;
            for (int k = 0; k < N; k++)
                if (index == IDX_W'(k))
                    grant_has_idx = grant[k];
        end
    endfunction

    always_comb begin
        observed_next_ptr = observed_ptr_q;
        if (!rst_n)
            observed_next_ptr = '0;
        else if (adv_i && |gnt_o) begin
            if (index_for_gnt(gnt_o) == IDX_W'(N - 1))
                observed_next_ptr = '0;
            else
                observed_next_ptr = index_for_gnt(gnt_o) + 1'b1;
        end
    end

    always @(posedge clk) begin
`ifndef COVER_ONLY
`ifndef FAIR_ONLY
        if (defined) begin
            RR_ANY: assert (any_o == expected_any);
            RR_PICK_ONEHOT: assert ((gnt_o & (gnt_o - 1'b1)) == '0);
            RR_PICK_REQ: assert ((gnt_o & ~req_i) == '0);
`ifndef SAFETY_ONLY
            RR_PICK: assert (gnt_o == expected_gnt && (!any_o || idx_o == expected_idx));
            RR_PTR: assert (gnt_o == pick_for_ptr(observed_ptr_q, req_i));
            RR_PICK_IDX: if (any_o)
                assert (idx_o < N_VALUE && grant_has_idx(gnt_o, idx_o));
`endif
`endif
        end
`endif
`ifdef MONITOR_ENV
        if (rst_n)
            RR_ENV_ADV: assert (!adv_i || any_o);
`else
`ifndef NO_ENV_ASSUME
        if (rst_n)
            RR_ENV_ADV: assume (!adv_i || any_o);
`endif
`endif
        ptr_q <= next_ptr;
        observed_ptr_q <= observed_next_ptr;
    end

    initial begin
        ptr_q = '0;
        observed_ptr_q = '0;
    end

`ifndef NO_FAIR
    // Track each ordered pair directly so RR_FAIR covers every pair without
    // relying on solver treatment of symbolic constants.
    for (genvar fair_a = 0; fair_a < N; fair_a++) begin : fair_requester
        for (genvar fair_b = 0; fair_b < N; fair_b++) begin : fair_other
            if (fair_a != fair_b) begin : pair
                logic fair_wait_q, fair_used_q;
                always @(posedge clk) begin
`ifndef COVER_ONLY
`ifndef SAFETY_ONLY
                    if (defined)
                        RR_FAIR: assert (!(fair_wait_q && req_i[fair_a] &&
                            !gnt_o[fair_a] && adv_i && gnt_o[fair_b] && fair_used_q));
`endif
`endif
                    if (!rst_n || !req_i[fair_a] || (adv_i && gnt_o[fair_a])) begin
                        fair_wait_q <= 1'b0;
                        fair_used_q <= 1'b0;
                    end else if (!fair_wait_q) begin
                        fair_wait_q <= 1'b1;
                        fair_used_q <= adv_i && gnt_o[fair_b];
                    end else if (adv_i && gnt_o[fair_b]) begin
                        fair_used_q <= 1'b1;
                    end
                end
                initial begin
                    fair_wait_q = 1'b0;
                    fair_used_q = 1'b0;
                end
            end
        end
    end
`endif

    logic [5:0] steps;
    logic [N-1:0] fair_seq_seen_q, wait_req_q;
    logic [6:0] fair_seq_count_q;
    logic wait_active_q, wait_seen_q, ptr_last_q;
    initial begin
        steps = '0;
        fair_seq_seen_q = '0;
        fair_seq_count_q = '0;
        wait_req_q = '0;
        wait_active_q = 1'b0;
        wait_seen_q = 1'b0;
        ptr_last_q = 1'b0;
    end
    always @(posedge clk) begin
        steps <= steps + 1'b1;
        rr_cover_reset_any: cover (!rst_n && steps != 0);
        rr_cover_env_adv: cover (defined && rst_n && any_o && adv_i);
        rr_cover_env_hold: cover (defined && rst_n && any_o && !adv_i);
        rr_cover_any_none: cover (defined && rst_n && req_i == '0);
        rr_cover_any_one: cover (defined && rst_n && (|req_i) &&
            (req_i & (req_i - 1'b1)) == '0);
        rr_cover_any_all: cover (defined && rst_n && &req_i);
        rr_cover_ptr_last: cover (defined && rst_n && ptr_last_q && expected_any);
        rr_cover_ptr_wait_then_adv: cover (defined && rst_n && wait_seen_q &&
            any_o && adv_i && req_i == wait_req_q);
        if (N <= 5)
            rr_cover_fair_done: cover (defined && rst_n && &req_i && adv_i &&
                |gnt_o && fair_seq_count_q == N - 1 &&
                !(|(fair_seq_seen_q & gnt_o)));
        if (!rst_n) begin
            fair_seq_seen_q <= '0;
            fair_seq_count_q <= '0;
            wait_req_q <= '0;
            wait_active_q <= 1'b0;
            wait_seen_q <= 1'b0;
            ptr_last_q <= 1'b0;
        end else begin
            ptr_last_q <= defined && expected_any && adv_i &&
                expected_idx == IDX_W'(N - 1);
            if (any_o && !adv_i) begin
                if (wait_active_q && req_i == wait_req_q)
                    wait_seen_q <= 1'b1;
                else begin
                    wait_req_q <= req_i;
                    wait_active_q <= 1'b1;
                    wait_seen_q <= 1'b0;
                end
            end else begin
                wait_req_q <= '0;
                wait_active_q <= 1'b0;
                wait_seen_q <= 1'b0;
            end
            if (&req_i && adv_i && |gnt_o && !(|(fair_seq_seen_q & gnt_o))) begin
                fair_seq_seen_q <= fair_seq_seen_q | gnt_o;
                fair_seq_count_q <= fair_seq_count_q + 1'b1;
            end else if (!(&req_i) || !adv_i) begin
                fair_seq_seen_q <= '0;
                fair_seq_count_q <= '0;
            end
        end
    end

    if (N <= 5) begin : small_pair_covers
        for (genvar p = 0; p < N; p++) begin : cover_ptr
            for (genvar w = 0; w < N; w++) begin : cover_winner
                always @(posedge clk)
                    rr_cover_ptr_winner: cover (defined && rst_n && expected_any &&
                        ptr_q == IDX_W'(p) && expected_idx == IDX_W'(w));
            end
        end
    end else begin : large_separate_covers
        for (genvar p = 0; p < N; p++) begin : cover_ptr
            always @(posedge clk)
                rr_cover_ptr_value: cover (defined && rst_n && ptr_q == IDX_W'(p));
        end
        for (genvar w = 0; w < N; w++) begin : cover_winner
            always @(posedge clk)
                rr_cover_winner_value: cover (defined && rst_n && expected_any &&
                    expected_idx == IDX_W'(w));
        end
    end
endmodule
/* verilator lint_on DECLFILENAME */

bind oxd_rr_arb oxd_rr_arb_checks #(.N(N), .IDX_W(IDX_W)) contract (.*);
