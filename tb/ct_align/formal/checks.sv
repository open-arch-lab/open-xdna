module ct_align_checks (
    input logic [255:0] win_i,
    input logic [1:0] vld_i,
    input logic [2:0] ofs_i,
    input logic ok_o,
    input logic [4:0] len_o,
    input logic [127:0] pkt_o
);
    function automatic int prefix_length(input logic [3:0] prefix);
        begin
            case (prefix)
                4'h0, 4'h2, 4'h4, 4'h6, 4'h8, 4'ha, 4'hc, 4'he: prefix_length = 16;
                4'h1: prefix_length = 2;
                4'h3: prefix_length = 8;
                4'h5, 4'hd: prefix_length = 6;
                4'h7: prefix_length = 12;
                4'h9: prefix_length = 4;
                4'hb: prefix_length = 10;
                4'hf: prefix_length = 14;
                default: prefix_length = 16;
            endcase
        end
    endfunction

    logic [3:0] prefix;
    logic [4:0] ref_len;
    logic ref_ok;
    logic [127:0] ref_pkt;
    logic [255:0] shifted;
    int start_bit;
    int length_bytes;

    always_comb begin
        start_bit = 16 * ofs_i;
        prefix = win_i[start_bit +: 4];
        length_bytes = prefix_length(prefix);
        ref_len = 5'(length_bytes);
        ref_ok = vld_i[0] && ((start_bit + length_bytes * 8 <= 128) || vld_i[1]);
        shifted = win_i >> start_bit;
        ref_pkt = '0;
        for (int bit_no = 0; bit_no < 128; bit_no++) begin
            if (bit_no < length_bytes * 8)
                ref_pkt[bit_no] = shifted[bit_no];
        end

        if (ref_ok) begin
            ALIGN_LEN: assert (len_o == ref_len);
            ALIGN_PKT: assert (pkt_o == ref_pkt);
        end
        ALIGN_OK: assert (ok_o == ref_ok);
        if (vld_i[0] && start_bit + length_bytes * 8 <= 128) begin
            // A packet contained in block 0 cannot depend on block 1 contents or validity.
            ALIGN_INVALID: assert (ok_o && len_o == ref_len && pkt_o == ref_pkt);
        end
    end

`ifdef CT_ALIGN_COVER_OK
    generate
        for (genvar p = 0; p < 16; p++) begin : gen_ok_prefix
            for (genvar o = 0; o < 8; o++) begin : gen_ok_offset
                for (genvar v = 0; v < 4; v++) begin : gen_ok_valid
                    localparam int P_LEN = prefix_length(4'(p));
                    localparam int P_START = 16 * o;
                    localparam bit P_FITS = (P_START + P_LEN * 8 <= 128);
                    localparam bit EXPECTED_OK = (v[0] != 1'b0) && (P_FITS || v[1]);
                    if (o == `CT_ALIGN_COVER_OFFSET) begin : gen_selected_offset
                        always_comb begin
                            ALIGN_COVER_OK: cover (
                                ofs_i == 3'(o) && win_i[P_START +: 4] == 4'(p) &&
                                vld_i == 2'(v) && ok_o == EXPECTED_OK);
                        end
                    end
                end
            end
        end
    endgenerate

`ifdef CT_ALIGN_COVER_END
    always_comb begin
        ALIGN_COVER_END_BLOCK: cover (ok_o && vld_i[0] &&
            (16 * ofs_i + 8 * len_o) == 128);
    end
`endif
`ifdef CT_ALIGN_COVER_OVER
    always_comb begin
        ALIGN_COVER_OVER_2B: cover (ok_o && vld_i == 2'b11 &&
            (16 * ofs_i + 8 * len_o) == 144);
    end
`endif
`endif

`ifdef CT_ALIGN_COVER_PKT
    generate
        for (genvar p = 0; p < 16; p++) begin : gen_pkt_prefix
            for (genvar o = 0; o < 8; o++) begin : gen_pkt_offset
                localparam int P_LEN = prefix_length(4'(p));
                localparam int P_START = 16 * o;
                if (P_LEN < 16) begin : gen_short_packet
                    always_comb begin
                        ALIGN_COVER_PKT_TAIL: cover (
                            ofs_i == 3'(o) && win_i[P_START +: 4] == 4'(p) &&
                            vld_i == 2'b11 && ok_o &&
                            win_i[P_START + P_LEN * 8 +: 16] != 16'b0 &&
                            pkt_o[P_LEN * 8 +: 16] == 16'b0);
                    end
                end
            end
        end
    endgenerate
`endif

`ifdef CT_ALIGN_COVER_INVALID
    always_comb begin
        ALIGN_COVER_INVALID_BLOCK0_ALL1: cover (
            vld_i == 2'b10 && win_i[127:0] == '1 && !ok_o);
        ALIGN_COVER_INVALID_BLOCK0_MIXED: cover (
            vld_i == 2'b10 && win_i[127:0] != 128'b0 &&
            win_i[127:0] != '1 && !ok_o);
        ALIGN_COVER_INVALID_BLOCK1_ALL1: cover (
            vld_i == 2'b01 && (16 * ofs_i + 8 * len_o <= 128) &&
            win_i[255:128] == '1 && ok_o);
        ALIGN_COVER_INVALID_BLOCK1_MIXED: cover (
            vld_i == 2'b01 && (16 * ofs_i + 8 * len_o <= 128) &&
            win_i[255:128] != 128'b0 && win_i[255:128] != '1 && ok_o);
    end
`endif

endmodule
bind ct_align ct_align_checks contract (.*);
