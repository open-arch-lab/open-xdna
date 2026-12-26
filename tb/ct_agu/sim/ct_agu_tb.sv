module ct_agu_tb import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [5:0] pipe_bits,
    input logic [29:0] ctl_bits,
    input logic [179:0] op_bits,
    output logic [19:0] addr_o,
    output logic [69:0] wr_o,
    output logic [31:0] pipe_env_step_hits,
    output logic [31:0] pipe_env_step_errors,
    output logic [31:0] pipe_env_ctl_hits,
    output logic [31:0] pipe_env_ctl_errors,
    output logic [31:0] pipe_env_opnd_hits,
    output logic [31:0] pipe_env_opnd_errors
);
    ct_pipe_t pipe_i;
    ct_agu_ctl_t ctl_i;
    ct_agop_t op_i;

    assign pipe_i = pipe_bits;
    assign ctl_i = ctl_bits;
    assign op_i = op_bits;
    ct_agu dut (.*);
    assign pipe_env_step_hits = dut.pin_checks.pipe_env_step_hits;
    assign pipe_env_step_errors = dut.pin_checks.pipe_env_step_errors;
    assign pipe_env_ctl_hits = dut.pin_checks.pipe_env_ctl_hits;
    assign pipe_env_ctl_errors = dut.pin_checks.pipe_env_ctl_errors;
    assign pipe_env_opnd_hits = dut.pin_checks.pipe_env_opnd_hits;
    assign pipe_env_opnd_errors = dut.pin_checks.pipe_env_opnd_errors;
endmodule
