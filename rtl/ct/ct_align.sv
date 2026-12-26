// Cuts one instruction packet out of two adjacent 16-byte blocks. The behavior is
// specified in docs/spec/ct/ct_align.md. Rule names from that document mark the code
// that implements them.
//
// Packets start and end on 2-byte boundaries, so everything here counts in
// halfwords. The window is shifted first, which brings the length prefix to a fixed
// place, and the halfwords after the end of the packet are cleared last.
module ct_align (
    input logic [255:0] win_i,
    input logic [1:0] vld_i,
    input logic [2:0] ofs_i,
    output logic ok_o,
    output logic [4:0] len_o,
    output logic [127:0] pkt_o
);
    localparam int unsigned BLOCK_HW = 8; // Halfwords in a block and in the longest packet

    logic [2*BLOCK_HW-1:0][15:0] win;
    logic [BLOCK_HW-1:0]         start;   // The packet starts at this halfword, one-hot
    logic [BLOCK_HW-1:0][15:0]   shifted; // The window from the start of the packet on
    logic [3:0]                  len_hw;  // Packet length in halfwords, 1 to 8
    logic [BLOCK_HW-1:0]         keep;    // The halfword belongs to the packet
    logic                        spans;   // The packet continues in block 1

    assign win = win_i;

    // The start positions as a one-hot AND-OR selection, which is smaller and faster
    // here than a multiplexer with an encoded select.
    always_comb begin
        shifted = '0;
        for (int unsigned s = 0; s < BLOCK_HW; s++) begin
            start[s] = ofs_i == 3'(s);
            for (int unsigned i = 0; i < BLOCK_HW; i++)
                shifted[i] |= {16{start[s]}} & win[s+i];
        end
    end

    // ALIGN_LEN: the prefix is in the first halfword of the packet, which is always in
    // block 0.
    always_comb begin
        case (shifted[0][3:0])
            4'b0001:          len_hw = 4'd1;
            4'b1001:          len_hw = 4'd2;
            4'b0101, 4'b1101: len_hw = 4'd3;
            4'b0011:          len_hw = 4'd4;
            4'b1011:          len_hw = 4'd5;
            4'b0111:          len_hw = 4'd6;
            4'b1111:          len_hw = 4'd7;
            default:          len_hw = 4'd8; // The eight prefixes with bit 0 clear
        endcase
    end

    // ALIGN_PKT
    for (genvar i = 0; i < BLOCK_HW; i++) begin : gen_pkt
        assign keep[i]         = len_hw > 4'(i);
        assign pkt_o[16*i+:16] = shifted[i] & {16{keep[i]}};
    end
    assign len_o = {len_hw, 1'b0};

    // A packet that starts at halfword s reaches block 1 if it keeps its halfword
    // BLOCK_HW - s, the first one there. With s = 0 even the longest packet does not.
    always_comb begin
        spans = 1'b0;
        for (int unsigned s = 1; s < BLOCK_HW; s++)
            spans |= start[s] && keep[BLOCK_HW-s];
    end

    // ALIGN_OK, ALIGN_INVALID
    assign ok_o = vld_i[0] && (!spans || vld_i[1]);

    // The longest packet from the last start ends one halfword before the end of the
    // window, so no packet contains the last halfword.
    logic unused_win;
    assign unused_win = ^win[2*BLOCK_HW-1];
endmodule
