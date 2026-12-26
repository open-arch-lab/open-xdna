module oxd_starve_tb #(
    parameter int LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic wait_i,
    input logic served_i,
    output logic force_o,
    output logic [63:0] assertion_hits,
    output logic [31:0] assertion_errors
);
    oxd_starve #(.LIMIT(LIMIT)) dut (.*);

    assign assertion_hits = dut.pin_checks.hits;
    assign assertion_errors = dut.pin_checks.errors;
endmodule
