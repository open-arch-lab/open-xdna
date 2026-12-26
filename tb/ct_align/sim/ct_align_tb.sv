module ct_align_tb(
    input logic clk,
    input logic [255:0] win_i,
    input logic [1:0] vld_i,
    input logic [2:0] ofs_i,
    output logic ok_o,
    output logic [4:0] len_o,
    output logic [127:0] pkt_o,
    output logic [31:0] align_len_hits,
    output logic [31:0] align_ok_hits,
    output logic [31:0] align_pkt_hits
);
    assign align_len_hits = dut.checks.hit_align_len;
    assign align_ok_hits = dut.checks.hit_align_ok;
    assign align_pkt_hits = dut.checks.hit_align_pkt;

    ct_align dut (
        .win_i(win_i),
        .vld_i(vld_i),
        .ofs_i(ofs_i),
        .ok_o(ok_o),
        .len_o(len_o),
        .pkt_o(pkt_o)
    );

endmodule
