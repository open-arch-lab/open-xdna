// Connects ct_mov to plain vectors with the names of its ports.
module ct_mov_tb import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [$bits(ct_pipe_t)-1:0] pipe_i,
    input logic [$bits(ct_mov_ctl_t)-1:0] ctl_i,
    input logic [$bits(ct_mova_ctl_t)-1:0] mova_i,
    input logic [31:0] src_i,
    input logic [$bits(ct_cr_t)-1:0] cr_i,
    input logic [$bits(ct_sr_t)-1:0] sr_i,
    input logic [$bits(ct_zol_t)-1:0] zol_i,
    input logic [31:0] core_id_i,
    input logic [63:0] cntr_i,
    input logic [2*$bits(ct_swr_t)-1:0] vx_i,
    output logic [$bits(ct_swr_t)-1:0] mova_o,
    output logic [$bits(ct_swr_t)-1:0] wr_o,
    output logic [$bits(ct_swr_t)-1:0] wrh_o,
    output logic conflict_o
);
    ct_mov dut (
        .clk(clk),
        .rst_n(rst_n),
        .pipe_i(pipe_i),
        .ctl_i(ctl_i),
        .mova_i(mova_i),
        .src_i(src_i),
        .cr_i(cr_i),
        .sr_i(sr_i),
        .zol_i(zol_i),
        .core_id_i(core_id_i),
        .cntr_i(cntr_i),
        .vx_i(vx_i),
        .mova_o(mova_o),
        .wr_o(wr_o),
        .wrh_o(wrh_o),
        .conflict_o(conflict_o)
    );
endmodule
