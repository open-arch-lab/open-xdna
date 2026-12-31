// Packet arbiter of the stream switch. The behavior is specified in
// docs/spec/noc/ss_arb.md. Rule names from that document mark the code that
// implements them.
//
// The grant is a one-hot register. It selects the word of the granted slave port
// without a decoder, and it is zero for the one cycle in which the next packet is
// chosen. The late sub_ready_i only enters the last gate of adv_o.
module ss_arb import oxd_pkg::*; #(
    parameter int NUM_S = 25
) (
    input logic clk,
    input logic rst_n,
    input logic [NUM_S-1:0] req_i,
    input logic [NUM_S-1:0][1:0] msel_i,
    input oxd_axis32_t [NUM_S-1:0] head_i,
    input logic sub_ready_i,
    output logic [NUM_S-1:0] gnt_o,
    output logic [1:0] msel_o,
    output oxd_axis32_t word_o,
    output logic adv_o
);
    if (NUM_S != 25) begin : gen_invalid_num_s
        $fatal(1, "NUM_S must be one of 25");
    end

    // State of the specification. gnt_q is one-hot or zero, ptr is inside the arbiter.
    logic [NUM_S-1:0] gnt_q, gnt_d;
    logic [1:0]       msel_q;

    logic             idle;
    logic             any_req;
    logic             pick;
    logic [NUM_S-1:0] winner;      // One-hot, zero without a request
    logic [1:0]       winner_msel;
    logic             pkt_done;    // The last word of the packet leaves
    logic [4:0]       unused_idx;

    // ---------------------------------------------------------------------------
    // Selection of the next packet
    // ---------------------------------------------------------------------------
    assign idle = gnt_q == '0;

    // SARB_PICK: every selection made while idle is used. SARB_HOLD: no other one is,
    // so requests and ptr have no effect during a packet.
    assign pick = idle && any_req;

    oxd_rr_arb #(.N(NUM_S)) u_arb (
        .clk   (clk),
        .rst_n (rst_n),
        .req_i (req_i),
        .adv_i (pick),
        .any_o (any_req),
        .gnt_o (winner),
        .idx_o (unused_idx)
    );

    always_comb begin
        winner_msel = '0;
        for (int unsigned s = 0; s < NUM_S; s++)
            winner_msel |= msel_i[s] & {2{winner[s]}};
    end

    // ---------------------------------------------------------------------------
    // Forwarding
    // ---------------------------------------------------------------------------
    // SARB_WORD: without a grant the whole word is 0, and so is tvalid.
    always_comb begin
        word_o = '0;
        for (int unsigned s = 0; s < NUM_S; s++)
            word_o |= head_i[s] & {$bits(oxd_axis32_t){gnt_q[s]}};
    end

    // SARB_ADV
    assign adv_o = word_o.tvalid && sub_ready_i;

    // ---------------------------------------------------------------------------
    // State
    // ---------------------------------------------------------------------------
    assign pkt_done = adv_o && word_o.tlast;

    // SARB_GAP: the release leads to an idle cycle, and only that one selects again.
    always_comb begin
        gnt_d = gnt_q;
        if (idle)
            gnt_d = winner; // SARB_PICK
        else if (pkt_done)
            gnt_d = '0;     // SARB_REL
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            gnt_q  <= '0;
            msel_q <= '0;
        end else begin
            gnt_q <= gnt_d;
            if (pick)
                msel_q <= winner_msel;
        end
    end

    // SARB_OUT
    assign gnt_o  = gnt_q;
    assign msel_o = msel_q;
endmodule
