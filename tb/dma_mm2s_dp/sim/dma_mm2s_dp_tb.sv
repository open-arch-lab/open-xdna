// Connects dma_mm2s_dp to plain vectors with the names of its ports.
module dma_mm2s_dp_tb import oxd_pkg::*, dma_pkg::*; #(
    parameter int DMA_ROWS = 6
) (
    input logic clk,
    input logic rst_n,
    input logic [6:0] col_i,
    input logic [4:0] row_i,
    input logic flush_i,
    input logic close_i,
    input logic load_i,
    input logic [1:0] load_rec_i,
    input logic [$bits(dma_bd_t)-1:0] bd_i,
    input logic [$bits(dma_seg_t)-1:0] seg_i,
    output logic seg_ready_o,
    output logic [$bits(oxd_bank_req_t)-1:0] mem_req_o,
    input logic [$bits(oxd_bank_rsp_t)-1:0] mem_rsp_i,
    output logic seg_done_o,
    output logic [1:0] seg_rec_o,
    output logic [$bits(oxd_axis32_t)-1:0] out_o,
    input logic out_ready_i,
    output logic strm_done_o,
    output logic [1:0] strm_rec_o,
    output logic idle_o,
    output logic blocked_o,
    output logic starve_o
);
    dma_mm2s_dp #(.DMA_ROWS(DMA_ROWS)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .col_i(col_i),
        .row_i(row_i),
        .flush_i(flush_i),
        .close_i(close_i),
        .load_i(load_i),
        .load_rec_i(load_rec_i),
        .bd_i(bd_i),
        .seg_i(seg_i),
        .seg_ready_o(seg_ready_o),
        .mem_req_o(mem_req_o),
        .mem_rsp_i(mem_rsp_i),
        .seg_done_o(seg_done_o),
        .seg_rec_o(seg_rec_o),
        .out_o(out_o),
        .out_ready_i(out_ready_i),
        .strm_done_o(strm_done_o),
        .strm_rec_o(strm_rec_o),
        .idle_o(idle_o),
        .blocked_o(blocked_o),
        .starve_o(starve_o)
    );
endmodule
