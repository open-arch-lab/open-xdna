// Placeholder for the format conversions of the load and store slots, which belong to tier2.
// Without tier2 every output is constant (VCVT_OFF), and only the ports matter.
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
module ct_vcvt import ct_pkg::*; #(
    parameter int TIER2 = 0
) (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_t2_t t2_i,
    input ct_vop_t op_i,
    input logic [5:0] s1_i,
    input logic [5:0] s7_i,
    input ct_cr_t cr_i,
    input logic [255:0] raw_a_i,
    input logic [255:0] raw_b_i,
    output logic [255:0] cv4_o,
    output logic [255:0] cv6_o,
    output ct_vwr_t vwr_a_o,
    output ct_vwr_t vwr_b_o,
    output ct_vwr_t vwr_u_o,
    output ct_t2flag_t flag_o,
    output logic stall_o
);
    if (TIER2 != 0) begin : gen_invalid_tier2
        $fatal(1, "TIER2 must be one of 0");
    end

    assign cv4_o = '0;
    assign cv6_o = '0;
    assign vwr_a_o = '0;
    assign vwr_b_o = '0;
    assign vwr_u_o = '0;
    assign flag_o = '0;
    assign stall_o = '0;
endmodule
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
