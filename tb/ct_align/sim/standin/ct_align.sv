module ct_align(
    input logic [255:0] win_i,
    input logic [1:0] vld_i,
    input logic [2:0] ofs_i,
    output logic ok_o,
    output logic [4:0] len_o,
    output logic [127:0] pkt_o
);
    integer i;
    integer shift;
    logic [3:0] prefix;
    logic [4:0] length;
    logic complete;

    function automatic bit fault_active(input integer number);
`ifdef CT_ALIGN_FAULT_BANK
        integer selected_number;
        fault_active = $value$plusargs("fault=%d", selected_number) &&
                       selected_number == number;
`else
        fault_active = (number < 0);
`endif
    endfunction

    function automatic [4:0] lookup_length(input logic [3:0] value);
        if (!value[0])
            lookup_length = 5'd16;
        else if (value[2:0] == 3'b101)
            lookup_length = 5'd6;
        else begin
            case (value)
                4'h1: lookup_length = 5'd2;
                4'h3: lookup_length = 5'd8;
                4'h7: lookup_length = 5'd12;
                4'h9: lookup_length = 5'd4;
                4'hb: lookup_length = 5'd10;
                default: lookup_length = 5'd14;
            endcase
        end
    endfunction

    always_comb begin
        shift = 16 * ofs_i;
        prefix = win_i[shift +: 4];
        length = lookup_length(prefix);

        if (fault_active(1) && prefix == 4'h1)
            length = 5'd4;
        if (fault_active(2) && prefix == 4'h7 && ofs_i == 3'd0)
            length = 5'd10;

        complete = vld_i[0] && ((2 * ofs_i + length <= 16) || vld_i[1]);
        ok_o = complete;
        if (fault_active(3) && prefix == 4'h1 && !vld_i[0])
            ok_o = 1'b1;
        if (fault_active(4) && prefix == 4'h2 && ofs_i == 3'd7 &&
            vld_i == 2'b01)
            ok_o = 1'b1;

        if (ok_o) begin
            len_o = length;
            pkt_o = '0;
            for (i = 0; i < 128; i = i + 1) begin
                if (i < 8 * length)
                    pkt_o[i] = win_i[shift + i];
            end
            if (fault_active(5) && prefix == 4'h3 && ofs_i == 3'd0)
                pkt_o[127] = 1'b1;
            if (fault_active(6) && prefix == 4'h5 && ofs_i == 3'd0)
                pkt_o[0] = ~pkt_o[0];
            if (fault_active(7) && prefix == 4'h9 && ofs_i == 3'd0)
                pkt_o[32] = 1'b1;
            if (fault_active(8) && prefix == 4'h0 && ofs_i == 3'd0 &&
                !vld_i[1] && win_i[128])
                pkt_o[0] = ~pkt_o[0];
            if (fault_active(9) && prefix == 4'h1 && ofs_i == 3'd0 &&
                vld_i[0] && vld_i[1] && win_i[128])
                ok_o = 1'b0;
            if (fault_active(10) && prefix == 4'h2 && ofs_i == 3'd2 &&
                vld_i[1] && win_i[128])
                pkt_o[0] = win_i[16 * ofs_i + 16];
            if (fault_active(11) && prefix == 4'h4 && ofs_i == 3'd0 &&
                vld_i[1] && win_i[128])
                pkt_o[127:120] = 8'h00;
            if (fault_active(12) && prefix == 4'h6 && ofs_i == 3'd7 &&
                vld_i[1] && win_i[128])
                pkt_o[0] = ~pkt_o[0];
        end else begin
            len_o = 5'h1f;
            pkt_o = {128{1'b1}};
        end
    end
endmodule
