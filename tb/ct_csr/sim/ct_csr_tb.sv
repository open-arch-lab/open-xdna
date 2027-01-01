// Connects ct_csr to plain vectors with the names of its ports.
module ct_csr_tb import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [$bits(ct_pipe_t)-1:0] pipe_i,
    input logic [2*$bits(ct_swr_t)-1:0] wr_i,
    input logic [$bits(ct_bitu_t)-1:0] carry_i,
    input logic [$bits(ct_bitu_t)-1:0] ms0_i,
    input logic [$bits(ct_ssu_t)-1:0] ss0_i,
    input logic [4*$bits(ct_t2flag_t)-1:0] flag_i,
    output logic [$bits(ct_cr_t)-1:0] cr_o,
    output logic [$bits(ct_sr_t)-1:0] sr_o
);
    ct_csr dut (
        .clk(clk),
        .rst_n(rst_n),
        .pipe_i(pipe_i),
        .wr_i(wr_i),
        .carry_i(carry_i),
        .ms0_i(ms0_i),
        .ss0_i(ss0_i),
        .flag_i(flag_i),
        .cr_o(cr_o),
        .sr_o(sr_o)
    );
endmodule
