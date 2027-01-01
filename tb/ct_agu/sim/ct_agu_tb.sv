// Connects ct_agu to plain vectors with the names of its ports.
module ct_agu_tb import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [$bits(ct_pipe_t)-1:0] pipe_i,
    input logic [$bits(ct_agu_ctl_t)-1:0] ctl_i,
    input logic [$bits(ct_agop_t)-1:0] op_i,
    input logic skip_i,
    output logic [19:0] addr_o,
    output logic [$bits(ct_agwr_t)-1:0] wr_o
);
    ct_agu dut (
        .clk(clk),
        .rst_n(rst_n),
        .pipe_i(pipe_i),
        .ctl_i(ctl_i),
        .op_i(op_i),
        .skip_i(skip_i),
        .addr_o(addr_o),
        .wr_o(wr_o)
    );
endmodule
