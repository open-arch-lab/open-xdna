module ct_rf_scalar_tb import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [5:0] pipe_bits,
    input logic [52:0] rd_bits,
    input logic [17:0] agrd_bits,
    input logic [459:0] wr_bits,
    input logic [209:0] agwr_bits,
    output logic [487:0] op_bits,
    output logic [539:0] agop_bits,
    output logic wb_conflict,
    output logic [31:0] sva_conflict_hits,
    output logic [31:0] sva_opnd_hold_hits,
    output logic [31:0] sva_env_step_hits,
    output logic [31:0] sva_env_step_errors,
    output logic [31:0] sva_env_wr_hits,
    output logic [31:0] sva_env_wr_errors
);
    ct_pipe_t pipe_i;
    ct_rd_t rd_i;
    ct_agrd_t [2:0] agrd_i;
    ct_swr_t [9:0] wr_i;
    ct_agwr_t [2:0] agwr_i;
    ct_op_t op_o;
    ct_agop_t [2:0] agop_o;

    assign pipe_i = pipe_bits;
    assign rd_i = rd_bits;
    assign agrd_i = agrd_bits;
    assign wr_i = wr_bits;
    assign agwr_i = agwr_bits;
    assign op_bits = op_o;
    assign agop_bits = agop_o;
    assign sva_conflict_hits = dut.pin_checks.rfs_conflict_hits;
    assign sva_opnd_hold_hits = dut.pin_checks.pipe_opnd_hold_hits;
    assign sva_env_step_hits = dut.pin_checks.pipe_env_step_hits;
    assign sva_env_step_errors = dut.pin_checks.pipe_env_step_errors;
    assign sva_env_wr_hits = dut.pin_checks.rfs_env_wr_hits;
    assign sva_env_wr_errors = dut.pin_checks.rfs_env_wr_errors;

    ct_rf_scalar dut (.clk(clk), .rst_n(rst_n), .pipe_i(pipe_i), .rd_i(rd_i),
                     .agrd_i(agrd_i), .wr_i(wr_i), .agwr_i(agwr_i),
                     .op_o(op_o), .agop_o(agop_o),
                     .wb_conflict_o(wb_conflict));
endmodule
