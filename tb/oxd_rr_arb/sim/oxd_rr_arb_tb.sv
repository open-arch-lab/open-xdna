module oxd_rr_arb_tb #(
    parameter int N = 4,
    parameter int IDX_W = 5
) (
    input logic clk,
    input logic rst_n,
    input logic [N-1:0] req_i,
    input logic adv_i,
    output logic any_o,
    output logic [N-1:0] gnt_o,
    output logic [IDX_W-1:0] idx_o,
    output logic [95:0] assertion_hits,
    output logic [31:0] assertion_errors
);
    oxd_rr_arb #(.N(N), .IDX_W(IDX_W)) dut (.*);
    assign assertion_hits = dut.pin_checks.hits;
    assign assertion_errors = dut.pin_checks.errors;
endmodule
