// Connects ss_evt to plain vectors with the names of its ports.
module ss_evt_tb import oxd_pkg::*, noc_pkg::*; #(
    parameter int NUM_S = 25,
    parameter int NUM_M = 23
) (
    input logic clk,
    input logic rst_n,
    input logic [8*$bits(noc_esel_t)-1:0] sel_i,
    input logic [NUM_S*$bits(oxd_axis32_t)-1:0] s_word_i,
    input logic [NUM_S-1:0] s_ready_i,
    input logic [NUM_M*$bits(oxd_axis32_t)-1:0] m_word_i,
    input logic [NUM_M-1:0] m_ready_i,
    output logic [8*$bits(noc_pevt_t)-1:0] evt_o
);
    ss_evt #(.NUM_S(NUM_S), .NUM_M(NUM_M)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .sel_i(sel_i),
        .s_word_i(s_word_i),
        .s_ready_i(s_ready_i),
        .m_word_i(m_word_i),
        .m_ready_i(m_ready_i),
        .evt_o(evt_o)
    );
endmodule
