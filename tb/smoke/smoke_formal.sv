// The synthesis frontend supports clocked immediate assertions.
module smoke_formal import smoke_pkg::*; #(parameter int N = 4) (
    input logic clk,
    input logic rst_n,
    input req_t req_i [N],
    input logic [N-1:0] gnt_o
);
    // The first register value is unconstrained. Check every subsequent cycle.
    logic sampled = 1'b0;
    logic [N-1:0] requested_q;
    always @(posedge clk) begin
        sampled <= 1'b1;
        for (int i = 0; i < N; i++)
            requested_q[i] <= rst_n && req_i[i].valid;
        if (sampled)
            assert ((gnt_o & (gnt_o - 1'b1)) == '0 && (gnt_o & ~requested_q) == '0);
    end
endmodule

bind smoke smoke_formal #(.N(N)) checks (.*);
