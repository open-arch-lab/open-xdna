module oxd_fifo_tb #(
    parameter int WIDTH = 33,
    parameter int DEPTH = 2,
    parameter int LAT = 1,
    parameter int CNT_W = 5
) (
    input logic clk,
    input logic rst_n,
    input logic clr_i,
    input logic in_valid_i,
    output logic in_ready_o,
    input logic [WIDTH-1:0] in_data_i,
    output logic out_valid_o,
    input logic out_ready_i,
    output logic [WIDTH-1:0] out_data_o,
    output logic [CNT_W-1:0] count_o,
    output logic [255:0] assertion_hits,
    output logic [31:0] assertion_errors
);
    oxd_fifo #(.WIDTH(WIDTH), .DEPTH(DEPTH), .LAT(LAT), .CNT_W(CNT_W)) dut (.*);

    assign assertion_hits = dut.pin_checks.hits;
    assign assertion_errors = dut.pin_checks.errors;
endmodule
