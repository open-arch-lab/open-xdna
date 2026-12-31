// Connects ss_arb to plain vectors with the names of its ports.
module ss_arb_tb import oxd_pkg::*; #(
    parameter int NUM_S = 25
) (
    input logic clk,
    input logic rst_n,
    input logic [NUM_S-1:0] req_i,
    input logic [NUM_S*2-1:0] msel_i,
    input logic [NUM_S*$bits(oxd_axis32_t)-1:0] head_i,
    input logic sub_ready_i,
    output logic [NUM_S-1:0] gnt_o,
    output logic [1:0] msel_o,
    output logic [$bits(oxd_axis32_t)-1:0] word_o,
    output logic adv_o
);
    ss_arb #(.NUM_S(NUM_S)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .req_i(req_i),
        .msel_i(msel_i),
        .head_i(head_i),
        .sub_ready_i(sub_ready_i),
        .gnt_o(gnt_o),
        .msel_o(msel_o),
        .word_o(word_o),
        .adv_o(adv_o)
    );
endmodule
