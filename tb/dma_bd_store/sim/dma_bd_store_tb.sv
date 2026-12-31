// Connects dma_bd_store to plain vectors with the names of its ports.
module dma_bd_store_tb import dma_pkg::*; #(
    parameter int NUM_CH = 4,
    parameter int N_BD = 16
) (
    input logic clk,
    input logic rst_n,
    input logic [NUM_CH-1:0] req_i,
    input logic [NUM_CH*4-1:0] id_i,
    output logic [NUM_CH-1:0] gnt_o,
    output logic [NUM_CH-1:0] valid_o,
    output logic [$bits(dma_bd_t)-1:0] bd_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o
);
    dma_bd_store #(.NUM_CH(NUM_CH), .N_BD(N_BD)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .req_i(req_i),
        .id_i(id_i),
        .gnt_o(gnt_o),
        .valid_o(valid_o),
        .bd_o(bd_o),
        .cfg_req_i(cfg_req_i),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(cfg_ack_o),
        .cfg_rdata_o(cfg_rdata_o)
    );
endmodule
