module ct_align (
    input logic [255:0] win_i,
    input logic [1:0] vld_i,
    input logic [2:0] ofs_i,
    output logic ok_o,
    output logic [4:0] len_o,
    output logic [127:0] pkt_o
);
    function automatic logic [4:0] packet_length(input logic [3:0] prefix);
        begin
            case (prefix)
                4'h0, 4'h2, 4'h4, 4'h6, 4'h8, 4'ha, 4'hc, 4'he: packet_length = 5'd16;
                4'h1: packet_length = 5'd2;
                4'h3: packet_length = 5'd8;
                4'h5, 4'hd: packet_length = 5'd6;
                4'h7: packet_length = 5'd12;
                4'h9: packet_length = 5'd4;
                4'hb: packet_length = 5'd10;
                4'hf: packet_length = 5'd14;
                default: packet_length = 5'd16;
            endcase
        end
    endfunction

    logic [3:0] prefix;
    logic [255:0] shifted;
    logic [127:0] packet;
    logic [4:0] packet_len;
    integer start_bit;
    integer bit_no;

    always_comb begin
        start_bit = 16 * ofs_i;
        prefix = win_i[start_bit +: 4];
        packet_len = packet_length(prefix);
        shifted = win_i >> start_bit;
        packet = '0;
        for (bit_no = 0; bit_no < 128; bit_no = bit_no + 1)
            if (bit_no < packet_len * 8)
                packet[bit_no] = shifted[bit_no];

        len_o = packet_len;
        pkt_o = packet;
        ok_o = vld_i[0] && ((start_bit + packet_len * 8 <= 128) || vld_i[1]);

`ifdef BUG_LEN_PREFIX1
        if (prefix == 4'h1)
            len_o = 5'd4;
`elsif BUG_LEN_PREFIX9
        if (prefix == 4'h9)
            len_o = 5'd6;
`endif

`ifdef BUG_OK_VLD0
        if (!vld_i[0] && ofs_i == 3'd0 && prefix == 4'h1)
            ok_o = 1'b1;
`elsif BUG_OK_CROSS
        if (vld_i == 2'b01 && ofs_i == 3'd7 && prefix == 4'hf)
            ok_o = 1'b1;
`endif

`ifdef BUG_PKT_SHIFT1
        if (ofs_i == 3'd1 && prefix == 4'h1)
            pkt_o = win_i >> 16;
`elsif BUG_PKT_MASK
        if (prefix == 4'hf && ofs_i == 3'd0)
            for (bit_no = 112; bit_no < 128; bit_no = bit_no + 1)
                pkt_o[bit_no] = shifted[bit_no];
`elsif BUG_PKT_PREFIX11
        if (prefix == 4'hb && ofs_i == 3'd2)
            pkt_o[79] = ~pkt_o[79];
`elsif BUG_PKT_OFFSET7
        if (ofs_i == 3'd7 && prefix == 4'h9)
            pkt_o = win_i >> 96;
`endif

`ifdef BUG_INVALID_HIGH
        if (vld_i[0] && ofs_i == 3'd0 && prefix == 4'h1)
            pkt_o[0] = win_i[128];
`elsif BUG_INVALID_VLD1
        if (vld_i[0] && !vld_i[1] && ofs_i == 3'd0 && prefix == 4'h1)
            ok_o = 1'b0;
`elsif BUG_INVALID_DATA
        if (vld_i[0] && ofs_i == 3'd1 && prefix == 4'h3)
            pkt_o[8] = win_i[128];
`elsif BUG_INVALID_LEN
        if (vld_i[0] && ofs_i == 3'd2 && prefix == 4'h7)
            len_o = 5'd14;
`endif
    end
endmodule
