// A registered round-robin grant and tag for testing the toolchain.
module smoke import smoke_pkg::*; #(
    parameter int N = 4,
    parameter int FAULT = 0
) (
    input  logic         clk,
    input  logic         rst_n,
    input  req_t         req_i [N],
    output logic [N-1:0] gnt_o,
    output logic [3:0]   tag_o
);
    if (N < 2 || N > 8) begin : gen_invalid
        $fatal(1, "smoke requires 2 <= N <= 8");
    end

    localparam int W = (N >= 2) ? $clog2(N) : 1;
    logic [W-1:0] first_q, first_d;
    logic [N-1:0] grant;
    logic [3:0] tag;

    always_comb begin
        grant = '0;
        tag = '0;
        first_d = first_q;
        for (int i = 0; i < N; i++) begin
            int index;
            index = (int'(first_q) + i) % N;
            if (grant == '0 && req_i[index].valid) begin
                grant[index] = 1'b1;
                tag = req_i[index].tag;
                first_d = W'((index + 1) % N);
            end
        end
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            first_q <= '0;
            gnt_o <= '0;
            tag_o <= '0;
        end else begin
            // Fault 1 freezes priority. Fault 2 grants a nonexistent request.
            first_q <= (FAULT == 1) ? '0 : first_d;
            gnt_o <= (FAULT == 2 && grant == '0) ? N'(1) : grant;
            tag_o <= tag;
        end
    end

`ifdef BAD_LINT
    logic stray_grant;
    assign stray_grant = |grant;
`endif
endmodule
