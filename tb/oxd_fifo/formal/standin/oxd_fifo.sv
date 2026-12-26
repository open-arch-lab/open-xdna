module oxd_fifo #(
    parameter int WIDTH = 33,
    parameter int DEPTH = 2,
    parameter int LAT = 1,
    parameter int CNT_W = 5
) (
    input logic clk,
    input logic rst_n,
    input logic clr_i,
    input logic in_valid_i,
    input logic [WIDTH-1:0] in_data_i,
    output logic in_ready_o,
    output logic out_valid_o,
    input logic out_ready_i,
    output logic [WIDTH-1:0] out_data_o,
    output logic [CNT_W-1:0] count_o
);
    localparam int AGE_W = $clog2(DEPTH + LAT + 2);
    localparam int IDX_W = (DEPTH <= 2) ? 1 : $clog2(DEPTH);
    logic [WIDTH-1:0] data_q [0:DEPTH-1];
    logic [AGE_W-1:0] age_q [0:DEPTH-1];
    logic [CNT_W-1:0] count_q;
    logic [IDX_W-1:0] append_index;
    integer j;
    logic push, pop;
    logic [CNT_W-1:0] count_next;
    logic [AGE_W-1:0] head_age_next;
`ifdef BUG_RATE
    logic [5:0] rate_bad_q;
`endif
`ifdef BUG_HOLD
    logic hold_bad_q;
`endif

    always_comb begin
        append_index = IDX_W'(count_q);
        if (pop)
            append_index = IDX_W'(count_q - CNT_W'(1));
    end

    always_comb begin
        count_next = count_q + push - pop;
        if (pop) begin
            if (count_q > CNT_W'(1))
                head_age_next = age_q[1] + AGE_W'(1);
            else if (push)
                head_age_next = AGE_W'(1);
            else
                head_age_next = '0;
        end else if (count_q != 0) begin
            head_age_next = age_q[0] + AGE_W'(1);
        end else if (push) begin
            head_age_next = AGE_W'(1);
        end else begin
            head_age_next = '0;
        end
    end

    assign push = in_valid_i && in_ready_o;
    assign pop = out_valid_o && out_ready_i;
    always_comb begin
        out_data_o = data_q[0];
        count_o = count_q;
`ifdef BUG_DATA
        out_data_o = '0;
        out_data_o[0] = data_q[DEPTH-1];
`endif
`ifdef BUG_HOLD
        if (hold_bad_q) begin
            out_data_o = '0;
            out_data_o[0] = ~data_q[0];
        end
`endif
`ifdef BUG_UNACCEPTED_DATA
        if (in_valid_i && !in_ready_o)
            out_data_o[0] = ~out_data_o[0];
`endif
    end

    always_ff @(posedge clk) begin
        if (!rst_n || clr_i) begin
            count_q <= '0;
`ifdef BUG_CLR_PUSH
            if (rst_n && push)
                count_q <= CNT_W'(1);
`endif
            in_ready_o <= rst_n;
`ifdef BUG_CLR_READY
            in_ready_o <= 1'b0;
`endif
            out_valid_o <= 1'b0;
`ifdef BUG_HOLD_CLR
            out_valid_o <= rst_n && out_valid_o;
`endif
`ifdef BUG_RATE
            rate_bad_q <= '0;
`endif
`ifdef BUG_HOLD
            hold_bad_q <= 1'b0;
`endif
            for (j = 0; j < DEPTH; j = j + 1) begin
                data_q[j] <= '0;
                age_q[j] <= '0;
            end
        end else begin
            in_ready_o <= count_next < CNT_W'(DEPTH);
            out_valid_o <= (count_next != 0) && (head_age_next >= AGE_W'(LAT));
`ifdef BUG_RATE
            if (in_valid_i && out_ready_i)
                rate_bad_q <= rate_bad_q + 1'b1;
            else
                rate_bad_q <= '0;
            if (rate_bad_q >= 6'd4)
                in_ready_o <= 1'b0;
`endif
`ifdef BUG_DEPTH_LIMIT
            if (count_next >= CNT_W'(DEPTH-1))
                in_ready_o <= 1'b0;
`endif
`ifdef BUG_WAIT_VALID
            if (out_valid_o && !out_ready_i)
                out_valid_o <= 1'b0;
`endif
`ifdef BUG_READY
            in_ready_o <= rst_n;
`endif
`ifdef BUG_FULL
            if (count_q == DEPTH)
                in_ready_o <= rst_n;
`endif
`ifdef BUG_VALID
            out_valid_o <= (count_next != 0) && (head_age_next >= AGE_W'(LAT + 1));
`endif
`ifdef BUG_LAT_EARLY
            out_valid_o <= (count_next != 0) && (head_age_next >= AGE_W'(LAT - 1));
`endif
`ifdef BUG_HOLD
            hold_bad_q <= out_valid_o && !out_ready_i;
`endif
            if (pop) begin
                for (j = 0; j < DEPTH - 1; j = j + 1) begin
                    data_q[j] <= data_q[j + 1];
                    age_q[j] <= (age_q[j + 1] >= AGE_W'(LAT)) ? age_q[j + 1] : age_q[j + 1] + 1'b1;
                end
                data_q[DEPTH-1] <= '0;
                age_q[DEPTH-1] <= '0;
            end else begin
                for (j = 0; j < DEPTH; j = j + 1)
                    if (j < count_q)
                        age_q[j] <= (age_q[j] >= AGE_W'(LAT)) ? age_q[j] : age_q[j] + 1'b1;
            end
            if (push) begin
`ifdef BUG_HIGH_BIT
                data_q[append_index] <= {1'b0, in_data_i[WIDTH-2:0]};
`else
                data_q[append_index] <= in_data_i;
`endif
                age_q[append_index] <= AGE_W'(1);
            end
            count_q <= count_next;
`ifdef BUG_DEEP_SWAP
            if (push && pop && count_q > CNT_W'(1))
                data_q[0] <= in_data_i;
`endif
`ifdef BUG_UPDATE
            if (push && !pop)
                count_q <= count_q;
`endif
`ifdef BUG_COUNT
            count_q <= count_q + push - pop + 1'b1;
`endif
        end
    end

endmodule
