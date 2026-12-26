// Synthesizable reference stand-in for formal environment regression.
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
    logic [IDX_W-1:0] ptr_q;
    integer winner;
    integer candidate;

    always_comb begin
        any_o = |req_i;
        gnt_o = '0;
        idx_o = '0;
        winner = -1;
        for (int offset = 0; offset < N; offset++) begin
            candidate = int'(ptr_q) + offset;
            if (candidate >= N)
                candidate = candidate - N;
            if (winner < 0 && req_i[candidate]) begin
                winner = candidate;
                gnt_o[candidate] = 1'b1;
                idx_o = IDX_W'(candidate);
            end
        end
`ifdef BUG_ANY
        any_o = 1'b0;
`endif
`ifdef BUG_PICK
        gnt_o = '0;
        if (|req_i) begin
            for (int k = 0; k < N; k++)
                if (req_i[k]) begin
                    gnt_o[k] = 1'b1;
                    idx_o = IDX_W'(k);
                    break;
                end
        end
`endif
`ifdef BUG_IDX
        if (winner >= 0)
            idx_o = IDX_W'(winner + 1);
`endif
`ifdef BUG_ENV_REQ
        if (adv_i && !(|req_i)) begin
            gnt_o[0] = 1'b1;
            idx_o = '0;
        end
`elsif BUG_ENV_ONEHOT
        if (adv_i && !(|req_i)) begin
            gnt_o = '1;
            idx_o = '0;
        end
`endif
    end

    always @(posedge clk) begin
        if (!rst_n) begin
`ifdef BUG_PTR_RESET
            ptr_q <= ptr_q;
`else
            ptr_q <= '0;
`endif
`ifdef BUG_NO_ADV
        end else if (|req_i) begin
`else
        end else if (adv_i && |req_i) begin
`endif
`ifdef BUG_PTR
            ptr_q <= IDX_W'(winner);
`elsif BUG_FAIR
            ptr_q <= ptr_q;
`elsif BUG_LAST_PTR
            if (winner == N - 1)
                ptr_q <= IDX_W'(N - 1);
            else
                ptr_q <= IDX_W'(winner + 1);
`else
            if (winner == N - 1)
                ptr_q <= '0;
            else
                ptr_q <= IDX_W'(winner + 1);
`endif
        end
    end
endmodule
