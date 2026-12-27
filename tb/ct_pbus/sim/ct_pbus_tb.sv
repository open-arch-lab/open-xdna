/* verilator lint_off IMPORTSTAR */
import ct_pkg::*;
/* verilator lint_on IMPORTSTAR */

module ct_pbus_tb(
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_tm_ctl_t ctl_i,
    input logic [19:0] addr_a_i,
    input logic [19:0] addr_s_i,
    input logic [31:0] data_i,
    input logic en_i,
    input logic quiesce_i,
    output logic bus_req_o,
    output logic bus_we_o,
    output logic [19:0] bus_addr_o,
    output logic [31:0] bus_wdata_o,
    input logic bus_ack_i,
    input logic [31:0] bus_rdata_i,
    output ct_swr_t wr_o,
    output logic stall_o,
    output logic idle_o
);
    ct_pbus dut (
        .clk(clk), .rst_n(rst_n), .pipe_i(pipe_i), .ctl_i(ctl_i),
        .addr_a_i(addr_a_i), .addr_s_i(addr_s_i), .data_i(data_i),
        .en_i(en_i), .quiesce_i(quiesce_i), .bus_req_o(bus_req_o),
        .bus_we_o(bus_we_o), .bus_addr_o(bus_addr_o),
        .bus_wdata_o(bus_wdata_o), .bus_ack_i(bus_ack_i),
        .bus_rdata_i(bus_rdata_i), .wr_o(wr_o), .stall_o(stall_o),
        .idle_o(idle_o)
    );
endmodule
