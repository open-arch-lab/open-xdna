// Connects ct_dcmp to plain vectors with the names of its ports.
module ct_dcmp_tb import ct_pkg::*; #(
    parameter int TIER2 = 1
) (
    input logic clk,
    input logic rst_n,
    input logic [$bits(ct_pipe_t)-1:0] pipe_i,
    input logic [$bits(ct_t2_t)-1:0] t2_i,
    input logic [19:0] addr_i,
    input logic [255:0] raw_b6_i,
    input logic [255:0] raw_b_i,
    input logic [255:0] ru_i,
    input logic unpack_sign_i,
    input logic [19:0] dp_i,
    output logic skip_o,
    output logic stall_o,
    output logic [$bits(ct_t2flag_t)-1:0] flag_o,
    output logic [$bits(ct_swr_t)-1:0] dp_wr_o,
    output logic [$bits(ct_vwr_t)-1:0] vwr_b_o,
    output logic [$bits(ct_qhwr_t)-1:0] qwr_o
);
    ct_dcmp #(.TIER2(TIER2)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .pipe_i(pipe_i),
        .t2_i(t2_i),
        .addr_i(addr_i),
        .raw_b6_i(raw_b6_i),
        .raw_b_i(raw_b_i),
        .ru_i(ru_i),
        .unpack_sign_i(unpack_sign_i),
        .dp_i(dp_i),
        .skip_o(skip_o),
        .stall_o(stall_o),
        .flag_o(flag_o),
        .dp_wr_o(dp_wr_o),
        .vwr_b_o(vwr_b_o),
        .qwr_o(qwr_o)
    );
endmodule
