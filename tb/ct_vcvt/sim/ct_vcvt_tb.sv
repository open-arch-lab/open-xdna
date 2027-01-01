// Connects ct_vcvt to plain vectors with the names of its ports.
module ct_vcvt_tb import ct_pkg::*; #(
    parameter int TIER2 = 1
) (
    input logic clk,
    input logic rst_n,
    input logic [$bits(ct_pipe_t)-1:0] pipe_i,
    input logic [$bits(ct_t2_t)-1:0] t2_i,
    input logic [$bits(ct_vop_t)-1:0] op_i,
    input logic [5:0] s1_i,
    input logic [5:0] s7_i,
    input logic [$bits(ct_cr_t)-1:0] cr_i,
    input logic [255:0] raw_a_i,
    output logic [255:0] cv4_o,
    output logic [255:0] cv6_o,
    output logic [$bits(ct_vwr_t)-1:0] vwr_a_o,
    output logic [$bits(ct_vwr_t)-1:0] vwr_u_o,
    output logic [$bits(ct_t2flag_t)-1:0] flag_o
);
    ct_vcvt #(.TIER2(TIER2)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .pipe_i(pipe_i),
        .t2_i(t2_i),
        .op_i(op_i),
        .s1_i(s1_i),
        .s7_i(s7_i),
        .cr_i(cr_i),
        .raw_a_i(raw_a_i),
        .cv4_o(cv4_o),
        .cv6_o(cv6_o),
        .vwr_a_o(vwr_a_o),
        .vwr_u_o(vwr_u_o),
        .flag_o(flag_o)
    );
endmodule
