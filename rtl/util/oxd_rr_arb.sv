// Round-robin arbiter with a combinational result. The behavior is specified in
// docs/spec/util/oxd_rr_arb.md. Rule names from that document mark the code that
// implements them.
//
// The winner is found in a binary tree. Every node compares its two halves from the
// requests below it alone, so no decision waits for another one, and the grant is
// the path of these decisions from the root to a leaf.
module oxd_rr_arb #(
    parameter int N = 4,
    parameter int IDX_W = 5
) (
    input logic clk,
    input logic rst_n,
    input logic [N-1:0] req_i,
    input logic adv_i,
    output logic any_o,
    output logic [N-1:0] gnt_o,
    output logic [IDX_W-1:0] idx_o
);
    if (N != 3 && N != 4 && N != 5 && N != 25) begin : gen_invalid_n
        $fatal(1, "N must be one of 3, 4, 5, 25");
    end
    if (IDX_W != 5) begin : gen_invalid_idx_w
        $fatal(1, "IDX_W must be one of 5");
    end

    // Node 1 is the root, and node k has the children 2k and 2k + 1. Requester i is
    // leaf LEAVES + i. The leaves above N - 1 never request.
    localparam int unsigned LEAVES = 2 ** $clog2(N);

    logic [IDX_W-1:0] ptr_q, ptr_d;

    logic [2*LEAVES-1:1] req;   // The subtree has a request
    logic [2*LEAVES-1:1] ahead; // The subtree has a request at or after ptr
    logic [LEAVES-1:1]   low;   // The winner of the subtree is in its lower half
    logic [2*LEAVES-1:1] sel;   // The node is on the path to the overall winner

    // RR_PICK: the requests at or after ptr come first, in ascending order, then
    // the others in ascending order.
    always_comb begin
        req   = '0;
        ahead = '0;
        for (int unsigned i = 0; i < N; i++) begin
            req[LEAVES+i]   = req_i[i];
            ahead[LEAVES+i] = req_i[i] && IDX_W'(i) >= ptr_q;
        end
        for (int unsigned k = LEAVES - 1; k > 0; k--) begin
            req[k]   = req[2*k] || req[2*k+1];
            ahead[k] = ahead[2*k] || ahead[2*k+1];
            low[k]   = ahead[2*k] || (req[2*k] && !ahead[2*k+1]);
        end
    end

    // A single path leads down from the root, so at most one leaf is selected,
    // whatever the value of ptr.
    always_comb begin
        sel    = '0;
        sel[1] = 1'b1;
        for (int unsigned k = 1; k < LEAVES; k++) begin
            sel[2*k]   = sel[k] && low[k];
            sel[2*k+1] = sel[k] && !low[k];
        end
    end

    // RR_ANY
    assign any_o = req[1];

    // Without a request the path ends at the last leaf, which is a requester when N
    // is a power of two.
    assign gnt_o = sel[LEAVES+:N] & req_i;

    always_comb begin
        idx_o = '0;
        for (int unsigned i = 0; i < N; i++) begin
            if (sel[LEAVES+i])
                idx_o |= IDX_W'(i);
        end
    end

    // RR_PTR
    assign ptr_d = (idx_o == IDX_W'(N - 1)) ? '0 : idx_o + 1'b1;

    always_ff @(posedge clk) begin
        if (!rst_n)
            ptr_q <= '0;
        else if (adv_i)
            ptr_q <= ptr_d;
    end
endmodule
