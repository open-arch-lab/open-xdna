module oxd_perf_tb #(
    parameter int NUM_CNT = 4,
    parameter int NUM_EVT = 128,
    parameter int SEL_W = 7
) (
    input logic clk,
    input logic rst_n,
    input logic [NUM_EVT-1:0] evt_i,
    output logic [NUM_CNT-1:0] match_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic [31:0] assertion_cfg_ack_expected,
    output logic [31:0] assertion_cfg_ack_not_expected,
    output logic [31:0] assertion_cfg_rdata_write,
    output logic [31:0] assertion_cfg_rdata_no_ack,
    output logic [31:0] assertion_cfg_hold,
    output logic [31:0] assertion_cfg_addr,
    output logic [31:0] assertion_perf_evt0,
    output logic [31:0] violation_cfg_hold,
    output logic [31:0] violation_cfg_addr,
    output logic [31:0] violation_perf_evt0
);
    oxd_perf #(.NUM_CNT(NUM_CNT), .NUM_EVT(NUM_EVT), .SEL_W(SEL_W)) dut (.*);
    assign assertion_cfg_ack_expected = dut.pin_checks.cfg_checks.hit_ack_expected;
    assign assertion_cfg_ack_not_expected = dut.pin_checks.cfg_checks.hit_ack_not_expected;
    assign assertion_cfg_rdata_write = dut.pin_checks.cfg_checks.hit_rdata_write;
    assign assertion_cfg_rdata_no_ack = dut.pin_checks.cfg_checks.hit_rdata_no_ack;
    assign assertion_cfg_hold = dut.pin_checks.cfg_checks.hit_hold;
    assign assertion_cfg_addr = dut.pin_checks.cfg_checks.hit_addr;
    assign assertion_perf_evt0 = dut.pin_checks.hit_evt;
    assign violation_cfg_hold = dut.pin_checks.cfg_checks.violation_hold;
    assign violation_cfg_addr = dut.pin_checks.cfg_checks.violation_addr;
    assign violation_perf_evt0 = dut.pin_checks.violation_evt;
endmodule
