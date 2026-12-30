// Reference model and assertions on the ports.
/* verilator lint_off UNUSEDSIGNAL */
module oxd_starve_checks #(
    parameter int LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic wait_i,
    input logic served_i,
    input logic force_o
);
    // 1 after the first cycle in which every reset is active.
    logic defined;
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    // Outputs that come from registers have their reset values after such a cycle.
    logic reset_q = 1'b0;
    always @(posedge clk) begin
        reset_q <= !rst_n;
        if (reset_q)
            STARVE_RST_PORTS: assert (force_o == '0);
    end

    localparam int W = $clog2(LIMIT + 1);

    // STARVE_COUNT: the number of cycles that the request has waited.
    logic [W-1:0] count_q = '0;
    // STARVE_FORCE in other words: it waited in each of the last LIMIT cycles.
    logic [LIMIT-1:0] waited_q = '0;
    logic [2:0] forced_q = '0;      // cycles in which force_o has been 1, up to 7
    logic served_q = 1'b0;
    always @(posedge clk) begin
        if (!rst_n || !wait_i || served_i)
            count_q <= '0;
        else if (count_q != W'(LIMIT))
            count_q <= count_q + 1'b1;
        waited_q <= {waited_q[LIMIT-2:0], rst_n && wait_i && !served_i};
        forced_q <= !force_o ? '0 : forced_q + 3'(forced_q != '1);
        served_q <= defined && rst_n && wait_i && served_i;

        if (defined) begin
            // They hold without the environment rule, see section 7 of the spec.
            STARVE_COUNT: assert (force_o == (count_q == W'(LIMIT)));
            STARVE_FORCE: assert (force_o == &waited_q);
        end
`ifndef NO_ENV_ASSUME
        if (rst_n)
            STARVE_ENV_SERVED: assume (!served_i || wait_i);
`endif

        if (defined && rst_n && wait_i && served_i) begin
            STARVE_ENV_SERVED_1_FIRST: cover (count_q == '0);
            STARVE_ENV_SERVED_1_BEFORE_LIMIT: cover (count_q == W'(LIMIT - 2));
            STARVE_ENV_SERVED_1_FORCED: cover (force_o);
            STARVE_COUNT_1_SERVED: cover (count_q != '0);
        end
        STARVE_COUNT_1_RESET: cover (defined && !rst_n && count_q != '0);
        STARVE_COUNT_1_WITHDRAWN: cover (defined && rst_n && !wait_i && count_q != '0);
        if (defined && rst_n && wait_i && !served_i) begin
            STARVE_COUNT_1_LIMIT: cover (count_q == W'(LIMIT));
            STARVE_COUNT_1_OTHER: cover (count_q == W'(LIMIT - 1));
            STARVE_COUNT_2: cover (forced_q >= 3);
            STARVE_COUNT_3: cover (served_q);
        end
        STARVE_FORCE_1: cover (defined && force_o && forced_q == '0);
        STARVE_FORCE_2: cover (defined && rst_n && !wait_i && count_q == W'(LIMIT - 1));
    end
endmodule

bind oxd_starve oxd_starve_checks #(.LIMIT(LIMIT)) checks (.*);
/* verilator lint_on UNUSEDSIGNAL */
