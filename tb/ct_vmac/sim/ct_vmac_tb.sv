// Connects ct_vmac to plain vectors with the names of its ports.
module ct_vmac_tb import ct_pkg::*; #(
    parameter int TIER2 = 1
) (
    input logic clk,
    input logic rst_n,
    input logic [$bits(ct_pipe_t)-1:0] pipe_i,
    input logic [$bits(ct_t2_t)-1:0] t2_i,
    input logic [$bits(ct_vop_t)-1:0] op_i,
    input logic [31:0] conf_i,
    input logic [$bits(ct_cr_t)-1:0] cr_i,
    output logic [$bits(ct_vwr_t)-1:0] vwr_o,
    output logic [$bits(ct_t2flag_t)-1:0] flag_o
);
    ct_vmac #(.TIER2(TIER2)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .pipe_i(pipe_i),
        .t2_i(t2_i),
        .op_i(op_i),
        .conf_i(conf_i),
        .cr_i(cr_i),
        .vwr_o(vwr_o),
        .flag_o(flag_o)
    );
endmodule
