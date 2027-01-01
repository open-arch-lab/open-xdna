// Connects ct_vmv to plain vectors with the names of its ports.
module ct_vmv_tb import ct_pkg::*; #(
    parameter int TIER2 = 1
) (
    input logic clk,
    input logic rst_n,
    input logic [$bits(ct_pipe_t)-1:0] pipe_i,
    input logic [$bits(ct_t2_t)-1:0] t2_i,
    input logic [$bits(ct_vop_t)-1:0] op_i,
    input logic [$bits(ct_op_t)-1:0] sop_i,
    input logic [$bits(ct_cr_t)-1:0] cr_i,
    output logic [$bits(ct_vwr_t)-1:0] vwr_m_o,
    output logic [$bits(ct_vwr_t)-1:0] vwr_c_o,
    output logic [2*$bits(ct_swr_t)-1:0] swr_o,
    output logic [$bits(ct_t2flag_t)-1:0] flag_o
);
    ct_vmv #(.TIER2(TIER2)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .pipe_i(pipe_i),
        .t2_i(t2_i),
        .op_i(op_i),
        .sop_i(sop_i),
        .cr_i(cr_i),
        .vwr_m_o(vwr_m_o),
        .vwr_c_o(vwr_c_o),
        .swr_o(swr_o),
        .flag_o(flag_o)
    );
endmodule
