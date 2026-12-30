// Connects ct_dm_arb to plain vectors with the names of its ports.
module ct_dm_arb_tb import oxd_pkg::*; #(
    parameter int STARVE_LIMIT = 16,
    parameter int DM_ROWS = 512
) (
    input logic clk,
    input logic rst_n,
    input logic [12*$bits(oxd_dm_req_t)-1:0] core_req_i,
    output logic [12*$bits(oxd_dm_rsp_t)-1:0] core_rsp_o,
    input logic [4*$bits(oxd_bank_req_t)-1:0] dma_req_i,
    output logic [4*$bits(oxd_bank_rsp_t)-1:0] dma_rsp_o,
    output logic [7:0] sram_ce_o,
    output logic [7:0] sram_we_o,
    output logic [8*9-1:0] sram_addr_o,
    output logic [8*4-1:0] sram_wmask_o,
    output logic [8*128-1:0] sram_wdata_o,
    input logic [8*128-1:0] sram_rdata_i,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic [7:0] conf_o
);
    ct_dm_arb #(.STARVE_LIMIT(STARVE_LIMIT), .DM_ROWS(DM_ROWS)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .core_req_i(core_req_i),
        .core_rsp_o(core_rsp_o),
        .dma_req_i(dma_req_i),
        .dma_rsp_o(dma_rsp_o),
        .sram_ce_o(sram_ce_o),
        .sram_we_o(sram_we_o),
        .sram_addr_o(sram_addr_o),
        .sram_wmask_o(sram_wmask_o),
        .sram_wdata_o(sram_wdata_o),
        .sram_rdata_i(sram_rdata_i),
        .cfg_req_i(cfg_req_i),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(cfg_ack_o),
        .cfg_rdata_o(cfg_rdata_o),
        .conf_o(conf_o)
    );
endmodule
