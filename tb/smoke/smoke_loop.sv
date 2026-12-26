// A stand-in for smoke with a combinational loop. Synthesis must reject it.
module smoke #(
    parameter int N = 4
) (
    input logic clk,
    input logic rst_n,
    input logic [1:0] sel_i,
    input logic a_i,
    output logic y_o
);
    logic held;
    /* verilator lint_off LATCH */
    always @* begin
        case (sel_i)
            2'd0: held = a_i;
            2'd1: held = !a_i;
            default: held = held;
        endcase
    end
    always_ff @(posedge clk) y_o <= rst_n && held && (N > 0);
endmodule
