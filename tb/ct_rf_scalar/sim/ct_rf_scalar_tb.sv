// Connects ct_rf_scalar to plain vectors with the names of its ports.
module ct_rf_scalar_tb import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [$bits(ct_pipe_t)-1:0] pipe_i,
    input logic [$bits(ct_rd_t)-1:0] rd_i,
    input logic [3*$bits(ct_agrd_t)-1:0] agrd_i,
    input logic [11*$bits(ct_swr_t)-1:0] wr_i,
    input logic [3*$bits(ct_agwr_t)-1:0] agwr_i,
    output logic [$bits(ct_op_t)-1:0] op_o,
    output logic [3*$bits(ct_agop_t)-1:0] agop_o,
    output logic wb_conflict_o
);
    ct_rf_scalar dut (
        .clk(clk),
        .rst_n(rst_n),
        .pipe_i(pipe_i),
        .rd_i(rd_i),
        .agrd_i(agrd_i),
        .wr_i(wr_i),
        .agwr_i(agwr_i),
        .op_o(op_o),
        .agop_o(agop_o),
        .wb_conflict_o(wb_conflict_o)
    );
endmodule
