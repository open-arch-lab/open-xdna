// Holds the pending task completion token of one DMA channel and presents it as a
// packet of a single word. The behavior is specified in docs/spec/dma/dma_token.md.
// Rule names from that document mark the code that implements them.
//
// The word is assembled when the token is set and stored as a whole, so tok_o comes
// from registers alone. DTOK_ENV_STATIC keeps the static inputs unchanged from then
// until the token is gone, so the stored fields equal the inputs while it is pending.
module dma_token import oxd_pkg::*; (
    input  logic        clk,
    input  logic        rst_n,
    input  logic [6:0]  col_i,
    input  logic [4:0]  row_i,
    input  logic        mm2s_i,
    input  logic        ch_i,
    input  logic        set_i,
    input  logic [7:0]  cid_i,
    output oxd_axis32_t tok_o,
    input  logic        tok_ready_i,
    output logic        pend_o,
    output logic        done_o
);
    // State of the specification. word_q[7:0] is cid.
    logic        pend_q, pend_d;
    logic [31:0] word_q, word_d;

    logic [31:0] new_word;
    logic        taken;

    // DTOK_WORD: the table
    always_comb begin
        new_word        = '0;
        new_word[27:21] = col_i;
        new_word[20:16] = row_i;
        new_word[9]     = ch_i;
        new_word[8]     = mm2s_i;
        new_word[7:0]   = cid_i;
        new_word[31]    = ~^new_word[30:0]; // Odd number of ones in the whole word
    end

    assign taken = pend_q && tok_ready_i;

    // DTOK_PEND. The reset row is in the state registers.
    always_comb begin
        pend_d = pend_q;
        word_d = word_q;
        if (set_i) begin
            pend_d = 1'b1;
            word_d = new_word;
        end else if (taken) begin
            pend_d = 1'b0;
        end
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            pend_q <= 1'b0;
            word_q <= '0;
        end else begin
            pend_q <= pend_d;
            word_q <= word_d;
        end
    end

    // DTOK_WORD: tdata is 0 while no token is pending. HS_HOLD and HS_NO_WAIT follow,
    // because the state of a pending token only changes when the word is taken.
    assign tok_o.tvalid = pend_q;
    assign tok_o.tlast  = pend_q;
    assign tok_o.tdata  = pend_q ? word_q : '0;

    assign pend_o = pend_q; // DTOK_PEND
    assign done_o = taken;  // DTOK_DONE
endmodule
