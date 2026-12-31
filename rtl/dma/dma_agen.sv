// Address generation of one DMA channel: walks the words of a BD in up to three
// dimensions and joins up to four words of one row into a segment. The behavior is
// specified in docs/spec/dma/dma_agen.md. Rule names from that document mark the code
// that implements them.
//
// A line is the W0 words of dimension 0, a plane is W1 lines. Instead of computing the
// address from the word number k, the state holds the address of word k, the addresses
// at which its line and its plane start, and how many words or lines are left. Every
// segment then needs a single addition: it either moves on within the line, or steps
// from the start of the line or plane to the next one.
module dma_agen import dma_pkg::*; (
    input  logic       clk,
    input  logic       rst_n,
    input  logic       clr_i,
    input  logic       load_i,
    input  dma_bd_t    bd_i,
    input  logic [1:0] rec_i,
    input  logic       run_i,
    output dma_seg_t   seg_o,
    input  logic       seg_ready_i
);
    // State of the specification. Only the BD fields that affect a segment are stored.
    logic        act_q, act_d;
    logic [1:0]  rec_q;
    logic [12:0] s0_q, s1_q, s2_q;
    logic [7:0]  w0_q, w1_q;

    // Position of word k, in place of the counter k
    logic        first_q;       // k = 0
    logic [13:0] words_left_q;  // L - k
    logic [7:0]  line_words_q;  // W0 - i0, not used if W0 is 0
    logic [7:0]  plane_lines_q; // W1 - i1, not used if W0 or W1 is 0
    logic [13:0] addr_q;        // Address of word k
    logic [13:0] line_addr_q;   // Address of the first word of its line
    logic [13:0] plane_addr_q;  // Address of the first word of its plane

    logic [2:0]  seg_len;
    logic        valid, last, taken;
    logic        line_end, plane_end;
    logic [13:0] base, next_addr;
    logic [12:0] step;
    logic [2:0]  step_words;

    // ---------------------------------------------------------------------------
    // Current segment
    // ---------------------------------------------------------------------------
    function automatic logic [2:0] at_most_4(input logic [13:0] words);
        return words > 14'd4 ? 3'd4 : words[2:0];
    endfunction

    // AGEN_LEN: seg_len is n. The step fields hold the step minus 1.
    always_comb begin
        seg_len = 3'd4 - 3'(addr_q[1:0]);
        if (at_most_4(words_left_q) < seg_len)
            seg_len = at_most_4(words_left_q);
        if (w0_q != '0 && at_most_4(14'(line_words_q)) < seg_len)
            seg_len = at_most_4(14'(line_words_q));
        if (s0_q != '0)
            seg_len = 3'd1;
    end

    assign last = words_left_q == 14'(seg_len);

    // AGEN_SEG. Without a BD the other fields are not defined.
    assign valid       = act_q && run_i;
    assign seg_o.valid = valid;
    assign seg_o.row   = addr_q[13:2];
    assign seg_o.lane  = addr_q[1:0];
    assign seg_o.len   = seg_len;
    assign seg_o.rec   = rec_q;
    assign seg_o.first = first_q;
    assign seg_o.last  = last;

    // ---------------------------------------------------------------------------
    // Address of the word after the segment
    // ---------------------------------------------------------------------------
    // AGEN_ADDR: a segment never crosses the end of a line, so a line ends exactly
    // when the segment takes the rest of it. A wrap of 0 never ends.
    assign line_end  = w0_q != '0 && line_words_q == 8'(seg_len);
    assign plane_end = w1_q != '0 && plane_lines_q == 8'd1;

    always_comb begin
        if (!line_end) begin
            base = addr_q;
            step = s0_q;
        end else if (!plane_end) begin
            base = line_addr_q;
            step = s1_q;
        end else begin
            base = plane_addr_q;
            step = s2_q;
        end
    end

    // The 1 that the step field leaves out. Within a line seg_len takes its place: it
    // counts the words if the step is 1, and is 1 for any other step.
    assign step_words = line_end ? 3'd1 : seg_len;

    // All operands have 14 bits, so the sum wraps at 2^14.
    assign next_addr = base + 14'(step) + 14'(step_words);

    // ---------------------------------------------------------------------------
    // State
    // ---------------------------------------------------------------------------
    assign taken = valid && seg_ready_i;

    always_comb begin
        act_d = act_q;
        if (clr_i)              // AGEN_CLR
            act_d = 1'b0;
        else if (load_i)        // AGEN_LOAD
            act_d = 1'b1;
        else if (taken && last) // AGEN_STEP
            act_d = 1'b0;
    end

    always_ff @(posedge clk) begin
        if (!rst_n)
            act_q <= 1'b0;
        else
            act_q <= act_d;
    end

    // Not used unless act_q is 1, and act_q only becomes 1 together with a load, so
    // these registers need neither the reset nor clr_i.
    always_ff @(posedge clk) begin
        if (load_i) begin // AGEN_LOAD
            rec_q         <= rec_i;
            s0_q          <= bd_i.s0;
            s1_q          <= bd_i.s1;
            s2_q          <= bd_i.s2;
            w0_q          <= bd_i.w0;
            w1_q          <= bd_i.w1;
            first_q       <= 1'b1;
            words_left_q  <= bd_i.len;
            line_words_q  <= bd_i.w0;
            plane_lines_q <= bd_i.w1;
            addr_q        <= bd_i.addr;
            line_addr_q   <= bd_i.addr;
            plane_addr_q  <= bd_i.addr;
        end else if (taken) begin // AGEN_STEP
            first_q      <= 1'b0;
            words_left_q <= words_left_q - 14'(seg_len);
            line_words_q <= line_end ? w0_q : line_words_q - 8'(seg_len);
            addr_q       <= next_addr;
            if (line_end) begin
                line_addr_q   <= next_addr;
                plane_lines_q <= plane_end ? w1_q : plane_lines_q - 8'd1;
                if (plane_end)
                    plane_addr_q <= next_addr;
            end
        end
    end

    // The packet, chain and lock fields belong to other modules, and AGEN_ENV_LOAD
    // keeps bad at 0.
    logic unused_inputs;
    assign unused_inputs = ^{bd_i.bad, bd_i.pkt, bd_i.ooo_id, bd_i.pkt_id, bd_i.pkt_type,
                             bd_i.no_tlast, bd_i.chain, bd_i.next, bd_i.rel_val, bd_i.rel_id,
                             bd_i.acq, bd_i.acq_val, bd_i.acq_id};
endmodule
