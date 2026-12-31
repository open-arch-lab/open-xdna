// Connects ct_ifetch to plain vectors with the names of its ports.
module ct_ifetch_tb import ct_pkg::*; #(
    parameter int FQ_DEPTH = 2
) (
    input logic clk,
    input logic rst_n,
    input logic [$bits(ct_fcmd_t)-1:0] fcmd_i,
    input logic [19:0] ls_i,
    input logic [19:0] le_i,
    input logic iss_i,
    output logic [$bits(ct_dpkt_t)-1:0] d_pkt_o,
    output logic link_valid_o,
    output logic [19:0] link_pc_o,
    output logic pm_req_o,
    output logic [9:0] pm_addr_o,
    input logic pm_rdy_i,
    input logic pm_rvalid_i,
    input logic [127:0] pm_rdata_i
);
    ct_ifetch #(.FQ_DEPTH(FQ_DEPTH)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .fcmd_i(fcmd_i),
        .ls_i(ls_i),
        .le_i(le_i),
        .iss_i(iss_i),
        .d_pkt_o(d_pkt_o),
        .link_valid_o(link_valid_o),
        .link_pc_o(link_pc_o),
        .pm_req_o(pm_req_o),
        .pm_addr_o(pm_addr_o),
        .pm_rdy_i(pm_rdy_i),
        .pm_rvalid_i(pm_rvalid_i),
        .pm_rdata_i(pm_rdata_i)
    );
endmodule
