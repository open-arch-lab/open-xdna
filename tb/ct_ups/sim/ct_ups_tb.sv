// Connects ct_ups to plain vectors with the names of its ports.
module ct_ups_tb import ct_pkg::*; #(
    parameter int SRC_W = 512
) (
    input logic clk,
    input logic [$bits(ct_ups_e)-1:0] mode_i,
    input logic sign_i,
    input logic sat_i,
    input logic [5:0] sh_i,
    input logic [SRC_W-1:0] src_i,
    output logic [1023:0] res_o,
    output logic of_o
);
    ct_ups #(.SRC_W(SRC_W)) dut (
        .mode_i(ct_ups_e'(mode_i)),
        .sign_i(sign_i),
        .sat_i(sat_i),
        .sh_i(sh_i),
        .src_i(src_i),
        .res_o(res_o),
        .of_o(of_o)
    );

    // The bench uses clk only to schedule samples of the combinational DUT.
    wire unused_clk = clk;
endmodule
