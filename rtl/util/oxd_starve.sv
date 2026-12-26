// Starvation counter for the requester with the lowest priority. The behavior is
// specified in docs/spec/util/oxd_starve.md. Rule names from that document mark the
// code that implements them.
module oxd_starve #(
    parameter int LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic wait_i,
    input logic served_i,
    output logic force_o
);
    if (LIMIT != 16) begin : gen_invalid_limit
        $fatal(1, "LIMIT must be one of 16");
    end

    localparam int unsigned CNT_W = $clog2(LIMIT + 1);
    localparam logic [CNT_W-1:0] CNT_MAX = CNT_W'(LIMIT);

    logic [CNT_W-1:0] cnt_q, cnt_d;
    logic             force_q;

    // STARVE_COUNT. Reset is in the registers.
    always_comb begin
        if (!wait_i || served_i)
            cnt_d = '0;
        else if (cnt_q == CNT_MAX)
            cnt_d = CNT_MAX;
        else
            cnt_d = cnt_q + 1'b1;
    end

    // STARVE_FORCE: force_q is 1 exactly when cnt_q is LIMIT. It is decoded from the
    // next count, so the output comes straight from a register.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            cnt_q   <= '0;
            force_q <= 1'b0;
        end else begin
            cnt_q   <= cnt_d;
            force_q <= cnt_d == CNT_MAX;
        end
    end

    assign force_o = force_q;
endmodule
