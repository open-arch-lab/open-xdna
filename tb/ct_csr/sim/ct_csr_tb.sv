module ct_csr_tb import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [5:0] pipe_bits,
    input logic [91:0] wr_bits,
    input logic [1:0] carry_bits,
    input logic [1:0] ms0_bits,
    input logic [2:0] ss0_bits,
    input logic [56:0] flag_bits,
    output logic [27:0] cr_bits,
    output logic [22:0] sr_bits,
    output logic [127:0] assertion_hits,
    output logic [63:0] env_errors
);
    ct_pipe_t pipe_i;
    ct_swr_t [1:0] wr_i;
    ct_bitu_t carry_i;
    ct_bitu_t ms0_i;
    ct_ssu_t ss0_i;
    ct_t2flag_t [2:0] flag_i;
    ct_cr_t cr_o;
    ct_sr_t sr_o;

    assign pipe_i = pipe_bits;
    assign wr_i = wr_bits;
    assign carry_i = carry_bits;
    assign ms0_i = ms0_bits;
    assign ss0_i = ss0_bits;
    assign flag_i = flag_bits;
    assign cr_bits = cr_o;
    assign sr_bits = sr_o;
    assign assertion_hits = dut.pin_checks.hits;
    assign env_errors = dut.pin_checks.errors;

    ct_csr dut (.*);
endmodule
