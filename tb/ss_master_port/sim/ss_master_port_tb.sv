// Connects ss_master_port to plain vectors with the names of its ports.
module ss_master_port_tb import oxd_pkg::*, noc_pkg::*; #(
    parameter int NUM_S = 25,
    parameter int DEPTH = 5,
    parameter int LAT = 2
) (
    input logic clk,
    input logic rst_n,
    input logic [$bits(noc_mcfg_t)-1:0] cfg_i,
    input logic [NUM_S-1:0] circ_adv_i,
    input logic [NUM_S*$bits(oxd_axis32_t)-1:0] head_i,
    input logic [5:0] arb_adv_i,
    input logic [6*2-1:0] arb_msel_i,
    input logic [6*$bits(oxd_axis32_t)-1:0] arb_word_i,
    output logic buf_ready_o,
    output logic [$bits(oxd_axis32_t)-1:0] out_o,
    input logic out_ready_i
);
    ss_master_port #(.NUM_S(NUM_S), .DEPTH(DEPTH), .LAT(LAT)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .cfg_i(cfg_i),
        .circ_adv_i(circ_adv_i),
        .head_i(head_i),
        .arb_adv_i(arb_adv_i),
        .arb_msel_i(arb_msel_i),
        .arb_word_i(arb_word_i),
        .buf_ready_o(buf_ready_o),
        .out_o(out_o),
        .out_ready_i(out_ready_i)
    );
endmodule
