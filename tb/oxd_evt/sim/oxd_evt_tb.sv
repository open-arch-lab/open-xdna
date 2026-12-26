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
    output logic [31:0] cfg_rdata_o
);
    oxd_evt #(.NUM_EVT(NUM_EVT), .USER_BASE(USER_BASE)) dut (.*);
endmodule
