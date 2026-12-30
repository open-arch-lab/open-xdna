// Connects oxd_starve to plain vectors with the names of its ports.
module oxd_starve_tb #(
    parameter int LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic wait_i,
    input logic served_i,
    output logic force_o
);
    oxd_starve #(.LIMIT(LIMIT)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .wait_i(wait_i),
        .served_i(served_i),
        .force_o(force_o)
    );
endmodule
