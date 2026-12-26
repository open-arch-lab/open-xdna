/* Port-only FIFO contract. */
/* verilator lint_off DECLFILENAME */
// Each task proves or reaches only its own part, see run.sby
`ifdef FIFO_CONTROL_TASK
`define FIFO_HISTORY
`elsif FIFO_COVER_TASK
`define FIFO_HISTORY
`endif
module oxd_fifo_checks #(
    parameter int WIDTH = 33,
    parameter int DEPTH = 2,
    parameter int LAT = 1,
    parameter int CNT_W = 5
) (
    input logic clk, rst_n, clr_i, in_valid_i,
    input logic in_ready_o,
    input logic [WIDTH-1:0] in_data_i,
    input logic out_valid_o,
    input logic out_ready_i,
    input logic [WIDTH-1:0] out_data_o,
    input logic [CNT_W-1:0] count_o
);
    localparam logic [CNT_W-1:0] DEPTH_VALUE = CNT_W'(DEPTH);
    logic defined;
    oxd_formal_reset_history rh(.clk(clk), .rst_n(rst_n), .defined_o(defined));

    logic [CNT_W-1:0] cnt_q;
    logic last_push_q, prev_rst_q;
    logic push, pop;
    logic [CNT_W-1:0] cnt_d;
    logic last_push_d;
    logic hold_valid_q;
`ifdef FIFO_DATA_TASK
`ifdef FIFO_PART0
    localparam int PART = 0;
`elsif FIFO_PART1
    localparam int PART = 1;
`elsif FIFO_PART2
    localparam int PART = 2;
`else
    localparam int PART = -1;  // any bit, used by negative.py
`endif
    logic [4:0] w_q, w_d;
    logic trk_q, trk_d;
    logic [CNT_W-1:0] pos_q, pos_d;
    logic d_q, d_d;
    localparam int BIT_W = (WIDTH <= 2) ? 1 : $clog2(WIDTH);
    logic [BIT_W-1:0] bit_q;
    logic [BIT_W-1:0] track_index;
    logic [4:0] pick_q;
    logic hold_data_q;
    assign track_index = (WIDTH != 512 || PART < 0) ? bit_q :
        BIT_W'((PART == 0) ? 0 : (PART == 1) ? 255 : 511);
`endif
`ifdef FIFO_HISTORY
    logic hold_clr_q;
    logic [CNT_W-1:0] full_writes_q;
    logic full_mode_q;
    logic [6:0] rate_q;
    localparam logic [6:0] RATE_MAX = 7'd63;
`endif

    assign push = in_valid_i && in_ready_o;
    assign pop = out_valid_o && out_ready_i;

    always_comb begin
        cnt_d = cnt_q + push - pop;
        last_push_d = push;
        if (!rst_n || clr_i) begin
            cnt_d = '0;
            last_push_d = 1'b0;
        end
    end
`ifdef FIFO_DATA_TASK
    always_comb begin
        w_d = w_q;
        trk_d = trk_q;
        pos_d = pos_q;
        d_d = d_q;
        if (!rst_n || clr_i) begin
            w_d = '0;
            trk_d = 1'b0;
            pos_d = '0;
        end else begin
            if (pop && trk_q && pos_q != 0)
                pos_d = pos_q - 1'b1;
            if (pop && trk_q && pos_q == 0)
                trk_d = 1'b0;
            if (push) begin
                if (!trk_q && w_q == pick_q) begin
                    trk_d = 1'b1;
                    pos_d = cnt_q - pop;
                    d_d = in_data_i[track_index];
                end
                w_d = w_q + 1'b1;
            end
        end
    end
`endif

    always_ff @(posedge clk) begin
        if (defined) begin
`ifdef FIFO_CONTROL_TASK
            FIFO_COUNT: assert (count_o == cnt_q);
            FIFO_READY: assert (in_ready_o == (prev_rst_q && cnt_q < DEPTH_VALUE));
            FIFO_VALID: assert (out_valid_o == ((LAT == 1) ?
                (cnt_q != 0) : ((cnt_q - last_push_q) != 0)));
            if (full_mode_q && full_writes_q < DEPTH_VALUE && prev_rst_q)
                FIFO_FULL_ROOM: assert (in_ready_o);
            if (full_mode_q && full_writes_q >= DEPTH_VALUE)
                FIFO_FULL_LIMIT: assert (!in_ready_o);
            if (hold_valid_q)
                FIFO_HOLD_VALID: assert (out_valid_o);
            if (hold_clr_q)
                FIFO_HOLD_CLR: assert (!out_valid_o);
            if (rate_q >= 7'(LAT + 1) && rst_n && !clr_i &&
                in_valid_i && out_ready_i)
                FIFO_RATE: assert (in_ready_o && out_valid_o);
`endif
`ifdef FIFO_DATA_TASK
            if (trk_q && pos_q == 0 && out_valid_o)
                FIFO_DATA: assert (out_data_o[track_index] == d_q);
            if (hold_valid_q)
                FIFO_HOLD_DATA: assert (out_data_o[track_index] == hold_data_q);
`endif
        end
        cnt_q <= cnt_d;
        last_push_q <= last_push_d;
        prev_rst_q <= rst_n;
        hold_valid_q <= out_valid_o && !out_ready_i && !clr_i && rst_n;
`ifdef FIFO_DATA_TASK
        w_q <= w_d;
        trk_q <= trk_d;
        pos_q <= pos_d;
        d_q <= d_d;
        if (out_valid_o && !out_ready_i)
            hold_data_q <= out_data_o[track_index];
`endif
`ifdef FIFO_HISTORY
        hold_clr_q <= clr_i || !rst_n;
        if (!rst_n || clr_i) begin
            full_writes_q <= '0;
            full_mode_q <= 1'b1;
        end else begin
            if (push && full_mode_q && full_writes_q < DEPTH_VALUE)
                full_writes_q <= full_writes_q + 1'b1;
            if (pop)
                full_mode_q <= 1'b0;
        end
        if (rst_n && !clr_i && in_valid_i && out_ready_i)
            rate_q <= rate_q == RATE_MAX ? rate_q : rate_q + 1'b1;
        else
            rate_q <= '0;
`endif
    end

    initial begin
        cnt_q = '0;
        last_push_q = 1'b0;
        prev_rst_q = 1'b0;
        hold_valid_q = 1'b0;
`ifdef FIFO_DATA_TASK
        w_q = '0;
        trk_q = 1'b0;
        pos_q = '0;
        d_q = 1'b0;
        hold_data_q = 1'b0;
`endif
`ifdef FIFO_HISTORY
        hold_clr_q = 1'b0;
        full_writes_q = '0;
        full_mode_q = 1'b1;
        rate_q = '0;
`endif
    end

`ifdef FIFO_DATA_TASK
    // Arbitrary but constant: which write and which data bit are followed
    always_ff @(posedge clk) begin
        bit_q <= bit_q;
        pick_q <= pick_q;
        assume_bit: assume (int'(bit_q) < WIDTH && (PART < 0 || int'(bit_q) % 3 == PART));
    end
`endif

`ifdef FIFO_COVER_TASK
    logic full_prev, req_prev;
    logic [CNT_W-1:0] count_prev;
    logic write_prev, write_prev2;
    logic pop_prev;
    logic [CNT_W-1:0] write_total_q;
    logic cover_data_prev;
    logic gap_q;
    logic [2:0] hold_run_q;
    initial begin
        full_prev=0; req_prev=0; count_prev='0; write_prev=0;
        write_prev2=0; pop_prev=0; write_total_q='0; cover_data_prev=0; gap_q=0; hold_run_q='0;
    end
    always_ff @(posedge clk) begin
        // §8 reset: reset is asserted while count is nonzero and both requests are present.
        fifo_cover_reset: cover (!rst_n && count_o != 0 && in_valid_i && out_ready_i);
        // §8 clear/update: clear, write and read occur in one cycle.
        fifo_cover_clear_update: cover (defined && rst_n && clr_i && push && pop);
        // §8 hold/clear: clear is asserted while the head is valid and not removed.
        fifo_cover_hold_clear: cover (defined && rst_n && clr_i && out_valid_o && !out_ready_i);
        // §8 full data: two consecutive full requests carry different data bits.
        fifo_cover_full_data: cover (defined && full_prev && req_prev && count_o == DEPTH_VALUE &&
            in_valid_i && in_data_i[0] != cover_data_prev);
        // §8 full cancel: a full request is withdrawn while the FIFO remains full.
        fifo_cover_full_cancel: cover (defined && full_prev && req_prev && count_o == DEPTH_VALUE && !in_valid_i);
        // §8 ready after pop: the previous full cycle removed one item.
        fifo_cover_ready_pop: cover (defined && full_prev && pop_prev && in_ready_o);
        // §8 ready after reset: reset was asserted in the previous cycle and ready is low now.
        fifo_cover_ready_after_reset: cover (defined && !prev_rst_q && rst_n && !in_ready_o);
        // §8 valid age: after removing the head, a one/two-cycle-old replacement is exposed.
        if (LAT == 2) begin
            fifo_cover_valid_age_one: cover (defined && pop_prev && count_prev == 1 && write_prev && !write_prev2);
            fifo_cover_valid_age_two: cover (defined && pop_prev && count_prev == 2 && write_prev && write_prev2);
        end
        // §8 full continuous: filling from empty writes every cycle through the full cycle.
        fifo_cover_full_continuous: cover (defined && full_mode_q && !gap_q && write_prev &&
            count_o == DEPTH_VALUE && count_prev == DEPTH_VALUE - 1'b1);
        // §8 full interval: filling from empty has an intervening cycle without a write.
        fifo_cover_full_interval: cover (defined && full_mode_q && gap_q && write_prev &&
            count_o == DEPTH_VALUE && count_prev == DEPTH_VALUE - 1'b1);
        // §8 rate: the sustained input window reaches 32 cycles.
        fifo_cover_rate: cover (defined && rate_q >= 32);
        // §8 valid transitions and a head held for at least three cycles.
        fifo_cover_valid_rise: cover (defined && count_prev == 0 && count_o != 0 && rst_n && !clr_i);
        fifo_cover_valid_fall: cover (defined && pop_prev && count_prev != 0 && count_o == 0);
        fifo_cover_hold: cover (defined && hold_run_q >= 3);
        full_prev <= (count_o == DEPTH_VALUE);
        req_prev <= in_valid_i;
        count_prev <= count_o;
        write_prev2 <= write_prev;
        write_prev <= push && rst_n && !clr_i;
        pop_prev <= pop && rst_n && !clr_i;
        cover_data_prev <= in_data_i[0];
        if (!rst_n || clr_i) begin
            write_total_q <= '0;
            gap_q <= 1'b0;
            hold_run_q <= '0;
        end else begin
            if (push && write_total_q == DEPTH_VALUE - 1'b1) write_total_q <= '0;
            else if (push) write_total_q <= write_total_q + 1'b1;
            if (write_prev && !push) gap_q <= 1'b1;
            if (out_valid_o && !out_ready_i) hold_run_q <= hold_run_q == 7 ? hold_run_q : hold_run_q + 1'b1;
            else hold_run_q <= '0;
        end
    end
    // §8 count: every value.
    for (genvar k = 0; k <= DEPTH; k++) begin : gen_count
        always_ff @(posedge clk)
            fifo_cover_count: cover (defined && rst_n && count_o == CNT_W'(k));
    end
    // §8 update: the four request combinations at 0, 1, DEPTH-1 and DEPTH items.
    for (genvar k = 0; k <= DEPTH; k++) begin : gen_req
        if (k <= 1 || k >= DEPTH-1) begin : gen_edge
            always_ff @(posedge clk) begin
                fifo_cover_req_v0r0: cover (defined && rst_n && count_o == CNT_W'(k) && !in_valid_i && !out_ready_i);
                fifo_cover_req_v0r1: cover (defined && rst_n && count_o == CNT_W'(k) && !in_valid_i && out_ready_i);
                fifo_cover_req_v1r0: cover (defined && rst_n && count_o == CNT_W'(k) && in_valid_i && !out_ready_i);
                fifo_cover_req_v1r1: cover (defined && rst_n && count_o == CNT_W'(k) && in_valid_i && out_ready_i);
            end
        end
    end
    // §8 data: full and drained after a number of writes with every remainder by DEPTH.
    for (genvar v = 0; v < DEPTH; v++) begin : gen_residue
        always_ff @(posedge clk) begin
            fifo_cover_full_at: cover (defined && count_o == DEPTH_VALUE && write_total_q == v);
            fifo_cover_empty_at: cover (defined && pop_prev && count_prev == 1 && count_o == 0 && write_total_q == v);
        end
    end
`endif
endmodule
/* verilator lint_on DECLFILENAME */
bind oxd_fifo oxd_fifo_checks #(.WIDTH(WIDTH), .DEPTH(DEPTH), .LAT(LAT), .CNT_W(CNT_W)) contract (.*);
