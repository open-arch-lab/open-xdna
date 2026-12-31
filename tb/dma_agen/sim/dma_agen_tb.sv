// Connects dma_agen to plain vectors with the names of its ports.
module dma_agen_tb import dma_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic clr_i,
    input logic load_i,
    input logic [$bits(dma_bd_t)-1:0] bd_i,
    input logic [1:0] rec_i,
    input logic run_i,
    output logic [$bits(dma_seg_t)-1:0] seg_o,
    input logic seg_ready_i
);
    dma_agen dut (
        .clk(clk),
        .rst_n(rst_n),
        .clr_i(clr_i),
        .load_i(load_i),
        .bd_i(bd_i),
        .rec_i(rec_i),
        .run_i(run_i),
        .seg_o(seg_o),
        .seg_ready_i(seg_ready_i)
    );
endmodule
