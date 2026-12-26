/* verilator lint_off WIDTHEXPAND */
/* verilator lint_off UNUSEDPARAM */
/* verilator lint_off UNUSEDSIGNAL */
module oxd_fifo_sva #(
    parameter int WIDTH = 33,
    parameter int DEPTH = 2,
    parameter int LAT = 1,
    parameter int CNT_W = 5
) (
    input logic clk,
    input logic rst_n,
    input logic clr_i,
    input logic in_valid_i,
    input logic in_ready_o,
    input logic [WIDTH-1:0] in_data_i,
    input logic out_valid_o,
    input logic out_ready_i,
    input logic [WIDTH-1:0] out_data_o,
    input logic [CNT_W-1:0] count_o
);
    localparam int CW = CNT_W + 8;
    /* verilator lint_off WIDTHTRUNC */
    localparam logic [CW-1:0] DEPTH_C = DEPTH;
    /* verilator lint_on WIDTHTRUNC */

    logic defined_q, previous_rst_q;
    logic [CW-1:0] accepted_q, popped_q, visible_q;
    logic push_delay_q;
    logic [CW-1:0] full_count_q;
    logic full_from_empty_q;
    logic [7:0] rate_run_q;
    logic hold_q, clear_hold_q;
    logic [WIDTH-1:0] hold_data_q;
    logic [255:0] hits;
    logic [31:0] errors;

    wire push_now = in_valid_i && in_ready_o;
    wire pop_now = out_valid_o && out_ready_i;
    wire [CW-1:0] count_expected = accepted_q - popped_q;
    wire valid_expected = (visible_q > popped_q);
    wire ready_expected = previous_rst_q && (count_expected < DEPTH_C);
    wire rate_active = rst_n && !clr_i && in_valid_i && out_ready_i;
    string selected_sva;

    function automatic logic enabled(input string rule);
        enabled = (selected_sva == "") || (selected_sva == rule);
    endfunction

    initial begin
        defined_q = 1'b0;
        previous_rst_q = 1'b0;
        accepted_q = '0;
        popped_q = '0;
        visible_q = '0;
        push_delay_q = 1'b0;
        full_count_q = '0;
        full_from_empty_q = 1'b1;
        rate_run_q = '0;
        hold_q = 1'b0;
        clear_hold_q = 1'b0;
        hold_data_q = '0;
        hits = '0;
        errors = '0;
    end

    always_ff @(posedge clk) begin
        if (defined_q) begin
            if (ready_expected)
                hits[31:16] <= hits[31:16] + 1'b1;
            else
                hits[15:0] <= hits[15:0] + 1'b1;
            if (valid_expected)
                hits[63:48] <= hits[63:48] + 1'b1;
            else if (count_expected != 0)
                hits[47:32] <= hits[47:32] + 1'b1;
            if (count_expected <= DEPTH_C)
                hits[95:64] <= hits[95:64] | (32'b1 << count_expected);
            if (hold_q)
                hits[111:96] <= hits[111:96] + 1'b1;
            if (clear_hold_q)
                hits[127:112] <= hits[127:112] + 1'b1;
            if (full_from_empty_q && full_count_q < DEPTH_C)
                hits[143:128] <= hits[143:128] + 1'b1;
            else if (full_from_empty_q)
                hits[159:144] <= hits[159:144] + 1'b1;
            if (rate_run_q >= LAT + 1)
                hits[191:160] <= hits[191:160] + 1'b1;
        end

        if (!rst_n || clr_i) begin
            accepted_q <= '0;
            popped_q <= '0;
            visible_q <= '0;
            push_delay_q <= 1'b0;
            full_count_q <= '0;
            full_from_empty_q <= 1'b1;
            rate_run_q <= '0;
        end
        else begin
            accepted_q <= accepted_q + push_now;
            popped_q <= popped_q + pop_now;
            if (LAT == 1)
                visible_q <= visible_q + push_now;
            else
                visible_q <= visible_q + push_delay_q;
            push_delay_q <= push_now;
            if (pop_now) begin
                full_count_q <= '0;
                full_from_empty_q <= (count_expected == 1 && !push_now);
            end
            else if (full_from_empty_q && push_now)
                full_count_q <= full_count_q + 1'b1;
            if (rate_active)
                rate_run_q <= rate_run_q + 1'b1;
            else
                rate_run_q <= '0;
        end
        if (!rst_n)
            defined_q <= 1'b1;
        previous_rst_q <= rst_n;
        hold_q <= rst_n && out_valid_o && !out_ready_i && !clr_i;
        clear_hold_q <= rst_n && out_valid_o && !out_ready_i && clr_i;
        hold_data_q <= out_data_o;
    end

    initial begin
        selected_sva = "";
        void'($value$plusargs("sva=%s", selected_sva));
    end

    a_FIFO_READY: assert property (@(posedge clk)
        enabled("FIFO_READY") && defined_q
        |-> (in_ready_o == ready_expected))
        else begin $display("SVA FIFO_READY"); $fatal(1, "SVA FIFO_READY"); end

    a_FIFO_VALID: assert property (@(posedge clk)
        enabled("FIFO_VALID") && defined_q |-> (out_valid_o == valid_expected))
        else begin $display("SVA FIFO_VALID"); $fatal(1, "SVA FIFO_VALID"); end

    a_FIFO_COUNT: assert property (@(posedge clk)
        enabled("FIFO_COUNT") && defined_q |-> (count_o == count_expected))
        else begin $display("SVA FIFO_COUNT"); $fatal(1, "SVA FIFO_COUNT"); end

    a_FIFO_HOLD: assert property (@(posedge clk)
        enabled("FIFO_HOLD") && hold_q |-> (out_valid_o && (out_data_o == hold_data_q)))
        else begin $display("SVA FIFO_HOLD"); $fatal(1, "SVA FIFO_HOLD"); end

    a_FIFO_CLEAR_HOLD: assert property (@(posedge clk)
        enabled("FIFO_HOLD") && clear_hold_q |-> !out_valid_o)
        else begin $display("SVA FIFO_HOLD"); $fatal(1, "SVA FIFO_HOLD"); end

    a_FIFO_FULL: assert property (@(posedge clk)
        enabled("FIFO_FULL") && defined_q && full_from_empty_q
        |-> (in_ready_o == (previous_rst_q && full_count_q < DEPTH_C)))
        else begin $display("SVA FIFO_FULL"); $fatal(1, "SVA FIFO_FULL"); end

    a_FIFO_RATE: assert property (@(posedge clk)
        enabled("FIFO_RATE") && defined_q && rate_run_q >= LAT + 1
        |-> (in_ready_o && out_valid_o))
        else begin $display("SVA FIFO_RATE"); $fatal(1, "SVA FIFO_RATE"); end
endmodule

bind oxd_fifo oxd_fifo_sva #(.WIDTH(WIDTH), .DEPTH(DEPTH), .LAT(LAT), .CNT_W(CNT_W))
    pin_checks (.*);
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on WIDTHEXPAND */
