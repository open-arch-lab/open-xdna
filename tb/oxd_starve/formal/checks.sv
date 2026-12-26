// Port-only formal contract for oxd_starve.
/* verilator lint_off DECLFILENAME */
module oxd_starve_checks #(
    parameter int LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic wait_i,
    input logic served_i,
    input logic force_o
);
    localparam int COUNT_W = $clog2(LIMIT + 1);
    localparam logic [COUNT_W-1:0] LIMIT_VALUE = COUNT_W'(LIMIT);
    localparam logic [COUNT_W-1:0] LIMIT_MINUS1 = LIMIT_VALUE - 1'b1;
    localparam logic [COUNT_W-1:0] LIMIT_MINUS2 = LIMIT_VALUE - COUNT_W'(2);

    logic defined;
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    // The model is deliberately independent of the DUT hierarchy. It follows
    // STARVE_COUNT from the sampled port values and compares the old state at
    // each edge with the outputs visible during that cycle.
    logic [COUNT_W-1:0] count_q;
    logic [COUNT_W-1:0] next_count;
    logic expected_force;
    initial count_q = '0;

    always_comb begin
        if (!rst_n || !wait_i || served_i)
            next_count = '0;
        else if (count_q >= LIMIT_VALUE)
            next_count = LIMIT_VALUE;
        else
            next_count = count_q + 1'b1;
        expected_force = (count_q == LIMIT_VALUE);
    end

    // An independent sliding window expresses STARVE_FORCE without reusing
    // the reference counter expression from STARVE_COUNT.
    logic [LIMIT-1:0] eligible_q;
    logic [LIMIT-1:0] eligible_d;
    initial eligible_q = '0;
    always_comb begin
        eligible_d = {eligible_q[LIMIT-2:0], rst_n && wait_i && !served_i};
    end

    always @(posedge clk) begin
        if (defined) begin
            STARVE_COUNT: assert (force_o == expected_force);
            STARVE_FORCE: assert (force_o == (&eligible_q));
        end
`ifdef MONITOR_ENV
        if (rst_n)
            STARVE_ENV_SERVED: assert (!served_i || wait_i);
`elsif BUG_STARVE_ENV
        if (rst_n)
            STARVE_ENV_SERVED: assert (!served_i || wait_i);
`elsif NO_ENV_ASSUME
        // The behavior proof intentionally leaves all environment inputs free.
`else
        if (rst_n)
            STARVE_ENV_SERVED: assume (!served_i || wait_i);
`endif
        count_q <= next_count;
        eligible_q <= eligible_d;
    end

    // Coverage required by section 8 and the three STARVE_COUNT cases.
    logic [5:0] steps;
    logic [1:0] saturated_q;
    logic service_q;
    initial steps = '0;
    initial begin
        saturated_q = '0;
        service_q = 1'b0;
    end
    always @(posedge clk) begin
        steps <= steps + 1'b1;
        starve_cover_reset_any: cover (!rst_n && (steps != 0));
        starve_cover_env_first_service: cover
            (defined && rst_n && wait_i && served_i && count_q == 0);
        starve_cover_env_limit_minus_one_service: cover
            (defined && rst_n && wait_i && served_i && count_q == LIMIT_MINUS2);
        starve_cover_env_force_service: cover
            (defined && rst_n && force_o && wait_i && served_i);
        starve_cover_count_reset: cover (!rst_n && count_q != 0 && next_count == 0);
        starve_cover_count_revoke: cover
            (defined && rst_n && !wait_i && count_q != 0 && next_count == 0);
        starve_cover_count_service: cover
            (defined && rst_n && wait_i && served_i && count_q != 0 && next_count == 0);
        starve_cover_count_saturate: cover
            (defined && rst_n && saturated_q >= 2'd2 && count_q == LIMIT_VALUE &&
                wait_i && !served_i);
        starve_cover_service_restart: cover
            (defined && rst_n && service_q && wait_i && !served_i && count_q == 0);
        starve_cover_force_exact: cover
            (defined && rst_n && count_q == LIMIT_VALUE && force_o);
        starve_cover_revoke_before_force: cover
            (defined && rst_n && count_q == LIMIT_MINUS1 && !wait_i);
        if (count_q == LIMIT_VALUE && wait_i && !served_i) begin
            if (saturated_q != 2'd3)
                saturated_q <= saturated_q + 1'b1;
        end else begin
            saturated_q <= '0;
        end
        service_q <= rst_n && wait_i && served_i;
    end
endmodule
/* verilator lint_on DECLFILENAME */

bind oxd_starve oxd_starve_checks #(.LIMIT(LIMIT)) contract (.*);
