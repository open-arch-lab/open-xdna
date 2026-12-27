module ct_alu_tb import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [5:0] pipe_bits,
    input logic [25:0] ctl_bits,
    input logic [31:0] a_i,
    input logic [31:0] b_i,
    input logic [31:0] r27_i,
    input logic [31:0] r31_i,
    input logic carry_i,
    output logic [45:0] wr_o,
    output logic [45:0] wr31_o,
    output logic [45:0] mul_o,
    output logic [1:0] carry_o,
    output logic [127:0] assertion_hits,
    output logic [95:0] env_errors
);
    ct_pipe_t pipe_i;
    ct_alu_ctl_t ctl_i;
    ct_swr_t wr;
    ct_swr_t wr31;
    ct_swr_t mul;
    ct_bitu_t carry;

    assign pipe_i = pipe_bits;
    assign ctl_i = ctl_bits;
    assign wr_o = wr;
    assign wr31_o = wr31;
    assign mul_o = mul;
    assign carry_o = carry;
    assign assertion_hits = dut.pin_checks.hits;
    assign env_errors = dut.pin_checks.errors;

    ct_alu dut (
        .clk(clk),
        .rst_n(rst_n),
        .pipe_i(pipe_i),
        .ctl_i(ctl_i),
        .a_i(a_i),
        .b_i(b_i),
        .r27_i(r27_i),
        .r31_i(r31_i),
        .carry_i(carry_i),
        .wr_o(wr),
        .wr31_o(wr31),
        .mul_o(mul),
        .carry_o(carry)
    );
endmodule
