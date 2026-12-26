// Shared synchronous-reset history for clocked formal checkers.
/* verilator lint_off DECLFILENAME */
module oxd_formal_reset_history (
    input  logic clk,
    input  logic rst_n,
    output logic defined_o
);
    initial begin
        defined_o = 1'b0;
    end

    always @(posedge clk) begin
        defined_o <= defined_o || !rst_n;
    end
endmodule
/* verilator lint_on DECLFILENAME */
