// Connects ss_cfg to plain vectors with the names of its ports.
module ss_cfg_tb import noc_pkg::*; #(
    parameter int NUM_S = 25,
    parameter int NUM_M = 23,
    parameter int NUM_SLOT = 100
) (
    input logic clk,
    input logic rst_n,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic [NUM_S*$bits(noc_scfg_t)-1:0] scfg_o,
    output logic [100*$bits(noc_slot_t)-1:0] slot_o,
    output logic [NUM_M*$bits(noc_mcfg_t)-1:0] mcfg_o,
    output logic [8*$bits(noc_esel_t)-1:0] esel_o
);
    ss_cfg #(.NUM_S(NUM_S), .NUM_M(NUM_M), .NUM_SLOT(NUM_SLOT)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .cfg_req_i(cfg_req_i),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(cfg_ack_o),
        .cfg_rdata_o(cfg_rdata_o),
        .scfg_o(scfg_o),
        .slot_o(slot_o),
        .mcfg_o(mcfg_o),
        .esel_o(esel_o)
    );
endmodule
