// Assertions on the ports. The macros are described in tb/lib/sim/oxd_sva_pkg.sv.
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
module oxd_starve_sva #(
    parameter int LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic wait_i,
    input logic served_i,
    input logic force_o
);
    bit failed = 1'b0;
    // The outputs are defined from the first reset on, until the stimulus breaks a rule.
    bit defined;
    initial defined = 1'b0;
    wire violated = 1'b0;   // A broken environment rule leaves every output defined.
    always @(posedge clk) begin
        if (!rst_n)
            defined <= 1'b1;
        else if (violated)
            defined <= 1'b0;
    end

    // One bit for each of the last LIMIT cycles: the request waited and was not served.
    bit [LIMIT-1:0] waited;
    initial waited = '0;
    always @(posedge clk)
        waited <= {waited[LIMIT-2:0], rst_n && wait_i && !served_i};

    `OXD_ASSERT(STARVE_FORCE, 1'b1, force_o == &waited)
    `OXD_ENV(STARVE_ENV_SERVED, rst_n && served_i, wait_i)
endmodule

bind oxd_starve oxd_starve_sva #(.LIMIT(LIMIT)) sva (.*);
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
