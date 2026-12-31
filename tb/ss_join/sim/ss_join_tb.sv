// Connects ss_join to plain vectors with the names of its ports.
module ss_join_tb import noc_pkg::*; #(
    parameter int NUM_S = 25,
    parameter int NUM_M = 23
) (
    // The bench drives clk to delimit samples. The DUT is combinational.
    /* verilator lint_off UNUSEDSIGNAL */
    input logic clk,
    /* verilator lint_on UNUSEDSIGNAL */
    input logic [NUM_S-1:0] head_valid_i,
    input logic [NUM_S*$bits(noc_scfg_t)-1:0] scfg_i,
    input logic [NUM_M*$bits(noc_mcfg_t)-1:0] mcfg_i,
    input logic [NUM_M-1:0] m_ready_i,
    input logic [6*2-1:0] msel_i,
    output logic [NUM_S-1:0] circ_adv_o,
    output logic [6*4-1:0] sub_o,
    output logic [5:0] arb_ready_o
);
    ss_join #(.NUM_S(NUM_S), .NUM_M(NUM_M)) dut (
        .head_valid_i(head_valid_i),
        .scfg_i(scfg_i),
        .mcfg_i(mcfg_i),
        .m_ready_i(m_ready_i),
        .msel_i(msel_i),
        .circ_adv_o(circ_adv_o),
        .sub_o(sub_o),
        .arb_ready_o(arb_ready_o)
    );
endmodule
