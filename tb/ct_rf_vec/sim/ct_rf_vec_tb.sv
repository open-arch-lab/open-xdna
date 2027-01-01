// Connects ct_rf_vec to plain vectors with the names of its ports.
module ct_rf_vec_tb import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [$bits(ct_pipe_t)-1:0] pipe_i,
    input logic [$bits(ct_vrd_t)-1:0] rd_i,
    input logic [$bits(ct_vmov_ctl_t)-1:0] vmov_i,
    input logic [9*$bits(ct_vwr_t)-1:0] wr_i,
    input logic [$bits(ct_qhwr_t)-1:0] qwr_i,
    output logic [$bits(ct_vop_t)-1:0] op_o,
    output logic [255:0] r4_o,
    output logic wb_conflict_o,
    output logic rd_conflict_o
);
    ct_rf_vec dut (
        .clk(clk),
        .rst_n(rst_n),
        .pipe_i(pipe_i),
        .rd_i(rd_i),
        .vmov_i(vmov_i),
        .wr_i(wr_i),
        .qwr_i(qwr_i),
        .op_o(op_o),
        .r4_o(r4_o),
        .wb_conflict_o(wb_conflict_o),
        .rd_conflict_o(rd_conflict_o)
    );
endmodule
