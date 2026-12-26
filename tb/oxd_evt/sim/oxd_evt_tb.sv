module oxd_evt_tb #(
    parameter int NUM_EVT = 128,
    parameter int USER_BASE = 124
) (
    input logic clk,
    input logic rst_n,
    input logic [NUM_EVT-1:0] src_i,
    output logic [NUM_EVT-1:0] evt_o,
    output logic [63:0] timer_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic [31:0] sva_low_hits,
    output logic [31:0] sva_high_hits,
    output logic [31:0] sva_increment_hits,
    output logic [31:0] sva_reset_hits,
    output logic [31:0] sva_low_errors,
    output logic [31:0] sva_high_errors,
    output logic [31:0] sva_increment_errors,
    output logic [31:0] sva_reset_errors,
    output logic [31:0] cfg_hit_ack_expected,
    output logic [31:0] cfg_hit_ack_not_expected,
    output logic [31:0] cfg_hit_rdata_write,
    output logic [31:0] cfg_hit_rdata_no_ack,
    output logic [31:0] cfg_hit_hold,
    output logic [31:0] cfg_hit_addr,
    output logic [31:0] cfg_violation_hold,
    output logic [31:0] cfg_violation_addr
);
    oxd_evt #(.NUM_EVT(NUM_EVT), .USER_BASE(USER_BASE)) dut (.*);
    assign sva_low_hits = dut.pin_checks.low_hits;
    assign sva_high_hits = dut.pin_checks.high_hits;
    assign sva_increment_hits = dut.pin_checks.increment_hits;
    assign sva_reset_hits = dut.pin_checks.reset_hits;
    assign sva_low_errors = dut.pin_checks.low_errors;
    assign sva_high_errors = dut.pin_checks.high_errors;
    assign sva_increment_errors = dut.pin_checks.increment_errors;
    assign sva_reset_errors = dut.pin_checks.reset_errors;
    assign cfg_hit_ack_expected = dut.pin_checks.cfg_checks.hit_ack_expected;
    assign cfg_hit_ack_not_expected = dut.pin_checks.cfg_checks.hit_ack_not_expected;
    assign cfg_hit_rdata_write = dut.pin_checks.cfg_checks.hit_rdata_write;
    assign cfg_hit_rdata_no_ack = dut.pin_checks.cfg_checks.hit_rdata_no_ack;
    assign cfg_hit_hold = dut.pin_checks.cfg_checks.hit_hold;
    assign cfg_hit_addr = dut.pin_checks.cfg_checks.hit_addr;
    assign cfg_violation_hold = dut.pin_checks.cfg_checks.violation_hold;
    assign cfg_violation_addr = dut.pin_checks.cfg_checks.violation_addr;
endmodule
