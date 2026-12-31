// Connects dma_s2mm_dp to plain vectors with the names of its ports.
module dma_s2mm_dp_tb import oxd_pkg::*, dma_pkg::*; #(
    parameter int DMA_ROWS = 6
) (
    input logic clk,
    input logic rst_n,
    input logic flush_i,
    input logic [$bits(dma_seg_t)-1:0] seg_i,
    output logic seg_ready_o,
    input logic [$bits(oxd_axis32_t)-1:0] in_i,
    output logic in_ready_o,
    output logic [$bits(oxd_bank_req_t)-1:0] mem_req_o,
    input logic [$bits(oxd_bank_rsp_t)-1:0] mem_rsp_i,
    output logic seg_done_o,
    output logic [1:0] seg_rec_o,
    output logic idle_o,
    output logic [13:0] count_o,
    output logic starve_o,
    output logic blocked_o
);
    dma_s2mm_dp #(.DMA_ROWS(DMA_ROWS)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .flush_i(flush_i),
        .seg_i(seg_i),
        .seg_ready_o(seg_ready_o),
        .in_i(in_i),
        .in_ready_o(in_ready_o),
        .mem_req_o(mem_req_o),
        .mem_rsp_i(mem_rsp_i),
        .seg_done_o(seg_done_o),
        .seg_rec_o(seg_rec_o),
        .idle_o(idle_o),
        .count_o(count_o),
        .starve_o(starve_o),
        .blocked_o(blocked_o)
    );
endmodule
