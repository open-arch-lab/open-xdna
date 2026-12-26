module ct_align_sva(
    input logic clk,
    input logic [255:0] win_i,
    input logic [1:0] vld_i,
    input logic [2:0] ofs_i,
    input logic ok_o,
    input logic [4:0] len_o,
    input logic [127:0] pkt_o
);
    integer hit_align_len;
    integer hit_align_ok;
    integer hit_align_pkt;

    initial begin
        hit_align_len = 0;
        hit_align_ok = 0;
        hit_align_pkt = 0;
    end

    function automatic bit selected(input string rule);
        if (!$test$plusargs("sva="))
            selected = 1'b1;
        else
            selected = $test$plusargs({"sva=", rule});
    endfunction

    function automatic [4:0] expected_length(input logic [3:0] prefix);
        if (!prefix[0])
            expected_length = 5'd16;
        else if (prefix[2:0] == 3'b101)
            expected_length = 5'd6;
        else if (prefix == 4'h1)
            expected_length = 5'd2;
        else if (prefix == 4'h3)
            expected_length = 5'd8;
        else if (prefix == 4'h7)
            expected_length = 5'd12;
        else if (prefix == 4'h9)
            expected_length = 5'd4;
        else if (prefix == 4'hb)
            expected_length = 5'd10;
        else
            expected_length = 5'd14;
    endfunction

    wire [3:0] prefix = win_i[16 * ofs_i +: 4];
    wire [4:0] expected_len = expected_length(prefix);
    wire [127:0] high_mask = ~((128'h1 << (8 * len_o)) - 1'b1);
    wire unused_vld1 = vld_i[1];

    always @(posedge clk) begin
        if (selected("ALIGN_LEN") && ok_o) begin
            hit_align_len <= hit_align_len + 1;
            a_ALIGN_LEN: assert (len_o == expected_len)
                else $fatal(1, "SVA ALIGN_LEN");
        end
        if (selected("ALIGN_OK") &&
            !vld_i[0]) begin
            hit_align_ok <= hit_align_ok + 1;
            a_ALIGN_OK: assert (!ok_o)
                else $fatal(1, "SVA ALIGN_OK");
        end
        if (selected("ALIGN_PKT") && ok_o) begin
            hit_align_pkt <= hit_align_pkt + 1;
            a_ALIGN_PKT: assert ((pkt_o & high_mask) == 0)
                else $fatal(1, "SVA ALIGN_PKT");
        end
    end
endmodule
bind ct_align ct_align_sva checks (
    .clk(ct_align_tb.clk),
    .win_i(win_i),
    .vld_i(vld_i),
    .ofs_i(ofs_i),
    .ok_o(ok_o),
    .len_o(len_o),
    .pkt_o(pkt_o)
);
