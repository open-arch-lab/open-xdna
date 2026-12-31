// Connects ss_slave_port to plain vectors with the names of its ports.
module ss_slave_port_tb import oxd_pkg::*, noc_pkg::*; #(
    parameter int DEPTH = 5,
    parameter int LAT = 2
) (
    input logic clk,
    input logic rst_n,
    input logic [$bits(noc_scfg_t)-1:0] cfg_i,
    input logic [4*$bits(noc_slot_t)-1:0] slot_i,
    input logic [$bits(oxd_axis32_t)-1:0] in_i,
    output logic in_ready_o,
    output logic [$bits(oxd_axis32_t)-1:0] head_o,
    output logic [5:0] req_o,
    output logic [1:0] msel_o,
    input logic [6*4-1:0] sub_i,
    input logic [5:0] gnt_i,
    input logic [5:0] arb_adv_i,
    input logic circ_adv_i
);
    ss_slave_port #(.DEPTH(DEPTH), .LAT(LAT)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .cfg_i(cfg_i),
        .slot_i(slot_i),
        .in_i(in_i),
        .in_ready_o(in_ready_o),
        .head_o(head_o),
        .req_o(req_o),
        .msel_o(msel_o),
        .sub_i(sub_i),
        .gnt_i(gnt_i),
        .arb_adv_i(arb_adv_i),
        .circ_adv_i(circ_adv_i)
    );
endmodule
