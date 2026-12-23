module ct_lock_tb import oxd_pkg::*; (
    input  logic clk,
    input  logic rst_n,
    input  logic [143:0] req_bits,
    input  logic [19:0] cfg_addr_i,
    input  logic [31:0] cfg_wdata_i,
    input  logic cfg_req_i,
    input  logic cfg_we_i,
    output logic [7:0] lk_gnt_o,
    output logic [7:0] lk_pend_o,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic lk_err_o,
    output logic [319:0] assertion_hits,
    output logic [127:0] env_errors
);
    oxd_lock_req_t [7:0] lk_req_i;
    assign lk_req_i = req_bits;
    ct_lock dut (.*);

    // Only instrumentation in the bound checker is exported to the test.
    assign assertion_hits = dut.pin_checks.hits;
    assign env_errors = dut.pin_checks.errors;
endmodule
