// Synthesizable black-box substitute for pin-level simulation and fault tests.
module oxd_starve #(
    parameter int LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic wait_i,
    input logic served_i,
    output logic force_o
);
`ifdef OXD_STARVE_FAULT
    localparam int FAULT = `OXD_STARVE_FAULT;
`elsif OXD_STARVE_FAULT_BANK
    integer FAULT;
    initial if (!$value$plusargs("fault=%d", FAULT)) FAULT = 0;
`else
    localparam int FAULT = 0;
`endif

    localparam int CW = $clog2(LIMIT + 1);
    localparam logic [CW-1:0] LIMIT_W = CW'(LIMIT);
    localparam logic [CW-1:0] LIMIT_M1 = CW'(LIMIT - 1);
    logic [CW-1:0] cnt_q, cnt_d;
    logic force_d;

    always_comb begin
        cnt_d = cnt_q;
        if (!rst_n) begin
            // Fault 4 ignores reset, leaving the old count in place.
            cnt_d = (FAULT == 4) ? cnt_q : '0;
        end else if (!wait_i || served_i) begin
            // Fault 1 never clears on withdrawal. Fault 2 misses only count 15.
            if (FAULT == 1 && !served_i)
                cnt_d = cnt_q;
            else if (FAULT == 2 && cnt_q == LIMIT_M1)
                cnt_d = cnt_q;
            else
                cnt_d = '0;
        end else if (cnt_q == LIMIT_W) begin
            // Fault 3 wraps at the saturation point instead of holding it.
            cnt_d = (FAULT == 3) ? cnt_q + 1'b1 : cnt_q;
        end else begin
            cnt_d = cnt_q + 1'b1;
        end
        if (FAULT == 5)
            force_d = cnt_d == LIMIT_M1;       // one beat early
        else if (FAULT == 6)
            force_d = cnt_q == LIMIT_W;        // one beat late
        else if (FAULT == 7)
            force_d = (cnt_d == LIMIT_W) && !force_o; // one-cycle pulse
        else
            force_d = cnt_d == LIMIT_W;
        if (!rst_n && FAULT != 4)
            force_d = 1'b0;
    end

    always_ff @(posedge clk) begin
        cnt_q <= cnt_d;
        force_o <= force_d;
    end
endmodule
