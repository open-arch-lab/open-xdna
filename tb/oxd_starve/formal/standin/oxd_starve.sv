// Synthesizable reference stand-in for formal environment regression.
module oxd_starve #(
    parameter int LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic wait_i,
    input logic served_i,
    output logic force_o
);
    localparam int COUNT_W = $clog2(LIMIT + 1);
    localparam logic [COUNT_W-1:0] LIMIT_VALUE = COUNT_W'(LIMIT);
    logic [COUNT_W-1:0] cnt_q;
    logic [COUNT_W-1:0] cnt_d;

    always_comb begin
        if (!rst_n) begin
`ifdef BUG_RESET
            cnt_d = cnt_q;
`else
            cnt_d = '0;
`endif
        end else if (!wait_i) begin
`ifdef BUG_COUNT_WAIT0_SERVED
            if (served_i)
                cnt_d = COUNT_W'(1);
            else
                cnt_d = '0;
`elsif BUG_REVOKE
            cnt_d = cnt_q;
`else
            cnt_d = '0;
`endif
        end else if (served_i) begin
`ifdef BUG_CANCEL
            cnt_d = cnt_q;
`else
            cnt_d = '0;
`endif
        end else if (cnt_q == COUNT_W'(5)) begin
`ifdef BUG_VALUE
            cnt_d = cnt_q;
`else
            cnt_d = cnt_q + 1'b1;
`endif
        end else if (cnt_q >= LIMIT_VALUE) begin
`ifdef BUG_WRAP
            cnt_d = '0;
`else
            cnt_d = LIMIT_VALUE;
`endif
        end else begin
            cnt_d = cnt_q + 1'b1;
        end
    end

    always @(posedge clk) begin
        if (!rst_n) begin
`ifdef BUG_RESET
            cnt_q <= cnt_q;
`else
            cnt_q <= '0;
`endif
            force_o <= 1'b0;
        end else begin
`ifdef BUG_STARVE_COUNT
            // Service must restart the count, but this mutant keeps counting.
            if (!wait_i)
                cnt_q <= '0;
            else if (cnt_q >= LIMIT_VALUE)
                cnt_q <= LIMIT_VALUE;
            else
                cnt_q <= cnt_q + 1'b1;
`else
            cnt_q <= cnt_d;
`endif
`ifdef BUG_FORCE_EARLY
            force_o <= (cnt_d == LIMIT_VALUE - 1'b1);
`elsif BUG_FORCE_LATE
            force_o <= (cnt_q == LIMIT_VALUE);
`elsif BUG_FORCE_ONE
            force_o <= (cnt_d == LIMIT_VALUE) && !force_o;
`else
            force_o <= (cnt_d == LIMIT_VALUE);
`endif
        end
    end
endmodule
