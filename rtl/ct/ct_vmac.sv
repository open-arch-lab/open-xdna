// Placeholder for the matrix multiplication and the accumulator operations of the vec slot, which belong to tier2.
// Without tier2 every output is constant (VMAC_OFF), and only the ports matter.
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
module ct_vmac import ct_pkg::*; #(
    parameter int TIER2 = 0
) (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_t2_t t2_i,
    input ct_vop_t op_i,
    input logic [31:0] conf_i,
    input ct_cr_t cr_i,
    output ct_vwr_t vwr_o,
    output ct_t2flag_t flag_o,
    output logic stall_o
);
    if (TIER2 != 0) begin : gen_invalid_tier2
        $fatal(1, "TIER2 must be one of 0");
    end

    assign vwr_o = '0;
    assign flag_o = '0;
    assign stall_o = '0;
endmodule
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
