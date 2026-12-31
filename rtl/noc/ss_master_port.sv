// Master port of the stream switch. The behavior is specified in
// docs/spec/noc/ss_master_port.md. Rule names from that document mark the code that
// implements them.
//
// The configuration alone is decoded into one-hot selects, which pick the word of the
// source. The late advance inputs do not touch the data. They only become the write
// enable of the buffer and the last selection in front of hdr.
module ss_master_port import oxd_pkg::*, noc_pkg::*; #(
    parameter int NUM_S = 25,
    parameter int DEPTH = 5,
    parameter int LAT = 2
) (
    input logic clk,
    input logic rst_n,
    input noc_mcfg_t cfg_i,
    input logic [NUM_S-1:0] circ_adv_i,
    input oxd_axis32_t [NUM_S-1:0] head_i,
    input logic [5:0] arb_adv_i,
    input logic [5:0][1:0] arb_msel_i,
    input oxd_axis32_t [5:0] arb_word_i,
    output logic buf_ready_o,
    output oxd_axis32_t out_o,
    input logic out_ready_i
);
    if (NUM_S != 25) begin : gen_invalid_num_s
        $fatal(1, "NUM_S must be one of 25");
    end
    if (DEPTH != 3 && DEPTH != 5) begin : gen_invalid_depth
        $fatal(1, "DEPTH must be one of 3, 5");
    end
    if (LAT != 1 && LAT != 2) begin : gen_invalid_lat
        $fatal(1, "LAT must be one of 1, 2");
    end
    if (!((DEPTH == 5) == (LAT == 2))) begin : gen_invalid_set_0
        $fatal(1, "parameters must satisfy (DEPTH == 5) == (LAT == 2)");
    end

    localparam int unsigned NUM_ARB = 6;

    // A word without tvalid, which is what the buffer stores
    typedef struct packed {
        logic        tlast;
        logic [31:0] tdata;
    } word_t;

    // ---------------------------------------------------------------------------
    // Configuration decode
    // ---------------------------------------------------------------------------
    logic               circ_en, pkt_en;
    logic [4:0]         src;      // S
    logic [2:0]         arb;      // A
    logic [3:0]         msel_en;  // E
    logic [NUM_S-1:0]   circ_sel; // One-hot or zero
    logic [NUM_ARB-1:0] arb_sel;  // One-hot or zero

    assign circ_en = cfg_i.en && !cfg_i.pkt;
    assign pkt_en  = cfg_i.en && cfg_i.pkt;
    assign src     = cfg_i.sel[4:0];
    assign arb     = cfg_i.sel[2:0];
    assign msel_en = cfg_i.sel[6:3];

    // SMP_TAKE: an S or A without a source matches no select, so nothing is received.
    for (genvar s = 0; s < NUM_S; s++) begin : gen_circ_sel
        assign circ_sel[s] = circ_en && 32'(src) == s;
    end
    for (genvar a = 0; a < NUM_ARB; a++) begin : gen_arb_sel
        assign arb_sel[a] = pkt_en && 32'(arb) == a;
    end

    // ---------------------------------------------------------------------------
    // Reception
    // ---------------------------------------------------------------------------
    word_t      word;
    logic [1:0] msel;                // Of the packet in the selected arbiter
    logic       circ_take, pkt_take; // A word is received, by mode

    always_comb begin
        word = '0;
        msel = '0;
        for (int unsigned s = 0; s < NUM_S; s++)
            word |= {head_i[s].tlast, head_i[s].tdata} & {$bits(word_t){circ_sel[s]}};
        for (int unsigned a = 0; a < NUM_ARB; a++) begin
            word |= {arb_word_i[a].tlast, arb_word_i[a].tdata} & {$bits(word_t){arb_sel[a]}};
            msel |= arb_msel_i[a] & {2{arb_sel[a]}};
        end
    end

    // SMP_TAKE
    assign circ_take = (circ_adv_i & circ_sel) != '0;
    assign pkt_take  = (arb_adv_i & arb_sel) != '0 && msel_en[msel];

    // ---------------------------------------------------------------------------
    // Header tracking
    // ---------------------------------------------------------------------------
    logic hdr_q, hdr_d;
    logic buf_wr;

    // SMP_HDR. The reset is in the register.
    always_comb begin
        if (!pkt_en)
            hdr_d = 1'b1;
        else if (pkt_take)
            hdr_d = word.tlast;
        else
            hdr_d = hdr_q;
    end

    always_ff @(posedge clk) begin
        if (!rst_n)
            hdr_q <= 1'b1;
        else
            hdr_q <= hdr_d;
    end

    // SMP_DROP: drop has no effect on circuit switching.
    assign buf_wr = circ_take || (pkt_take && !(cfg_i.drop && hdr_q));

    // ---------------------------------------------------------------------------
    // Output buffer
    // ---------------------------------------------------------------------------
    logic [4:0] unused_count;

    // SMP_BUF. SMP_DRAIN: the configuration only reaches the write side.
    oxd_fifo #(
        .WIDTH ($bits(word_t)),
        .DEPTH (DEPTH),
        .LAT   (LAT)
    ) u_buf (
        .clk         (clk),
        .rst_n       (rst_n),
        .clr_i       (1'b0),
        .in_valid_i  (buf_wr),
        .in_ready_o  (buf_ready_o),
        .in_data_i   (word),
        .out_valid_o (out_o.tvalid),
        .out_ready_i (out_ready_i),
        .out_data_o  ({out_o.tlast, out_o.tdata}),
        .count_o     (unused_count)
    );

    // The advance inputs already imply a valid word (SMP_ENV_WORD).
    logic [NUM_S-1:0]   unused_head_valid;
    logic [NUM_ARB-1:0] unused_arb_valid;
    for (genvar s = 0; s < NUM_S; s++) begin : gen_unused_head_valid
        assign unused_head_valid[s] = head_i[s].tvalid;
    end
    for (genvar a = 0; a < NUM_ARB; a++) begin : gen_unused_arb_valid
        assign unused_arb_valid[a] = arb_word_i[a].tvalid;
    end
endmodule
