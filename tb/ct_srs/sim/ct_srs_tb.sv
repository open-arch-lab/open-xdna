// Connects ct_srs to plain vectors with the names of its ports.
module ct_srs_tb import ct_pkg::*; #(
    parameter int SRC_W = 1024,
    parameter int RES_W = 512
) (
    input logic clk,
    input logic en_i,
    input logic [$bits(ct_srs_e)-1:0] mode_i,
    input logic sign_i,
    input logic [1:0] sat_i,
    input logic [3:0] rnd_i,
    input logic [5:0] sh_i,
    input logic [SRC_W-1:0] src_i,
    output logic of_o,
    output logic [RES_W-1:0] res_o
);
    ct_srs #(.SRC_W(SRC_W), .RES_W(RES_W)) dut (
        .clk(clk),
        .en_i(en_i),
        .mode_i(ct_srs_e'(mode_i)),
        .sign_i(sign_i),
        .sat_i(sat_i),
        .rnd_i(rnd_i),
        .sh_i(sh_i),
        .src_i(src_i),
        .of_o(of_o),
        .res_o(res_o)
    );
endmodule
