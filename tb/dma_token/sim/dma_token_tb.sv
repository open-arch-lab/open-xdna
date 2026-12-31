// Connects dma_token to plain vectors with the names of its ports.
module dma_token_tb import oxd_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [6:0] col_i,
    input logic [4:0] row_i,
    input logic mm2s_i,
    input logic ch_i,
    input logic set_i,
    input logic [7:0] cid_i,
    output logic [$bits(oxd_axis32_t)-1:0] tok_o,
    input logic tok_ready_i,
    output logic pend_o,
    output logic done_o
);
    dma_token dut (
        .clk(clk),
        .rst_n(rst_n),
        .col_i(col_i),
        .row_i(row_i),
        .mm2s_i(mm2s_i),
        .ch_i(ch_i),
        .set_i(set_i),
        .cid_i(cid_i),
        .tok_o(tok_o),
        .tok_ready_i(tok_ready_i),
        .pend_o(pend_o),
        .done_o(done_o)
    );
endmodule
