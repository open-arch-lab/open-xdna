// Synthesizable round-robin substitute for pin-level simulation and fault tests.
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
`ifdef OXD_RR_ARB_FAULT
    localparam int FAULT = `OXD_RR_ARB_FAULT;
`elsif OXD_RR_ARB_FAULT_BANK
    integer FAULT;
    initial if (!$value$plusargs("fault=%d", FAULT)) FAULT = 0;
`else
    localparam int FAULT = 0;
`endif
    localparam logic [IDX_W-1:0] N_M1 = IDX_W'(N - 1);
    logic [IDX_W-1:0] ptr_q, ptr_d;
    logic poison_q, poison_d;
    logic found;
    integer candidate;

    always_comb begin
        any_o = |req_i;
        if (FAULT == 4)
            any_o = ~any_o;
        gnt_o = '0;
        idx_o = '0;
        found = 1'b0;
        for (int unsigned off = 0; off < N; off++) begin
            candidate = int'(ptr_q) + off;
            if (candidate >= N)
                candidate = candidate - N;
            if (FAULT == 1 && off == 0)
                candidate = (candidate + 1 >= N) ? 0 : candidate + 1;
            if (!found && req_i[candidate]) begin
                found = 1'b1;
                gnt_o[candidate] = 1'b1;
                idx_o = candidate[IDX_W-1:0];
            end
        end
        ptr_d = ptr_q;
        poison_d = poison_q;
        if (!rst_n) begin
            ptr_d = '0;
            poison_d = 1'b0;
        end
        else if (adv_i && any_o && (|gnt_o)) begin
            if (FAULT == 2)
                ptr_d = ptr_q;
            else if (FAULT == 3 && idx_o == N_M1)
                ptr_d = idx_o;
            else
                ptr_d = (idx_o == N_M1) ? '0 : idx_o + 1'b1;
        end
        if (rst_n && !poison_q && adv_i && !(|req_i)) begin
            poison_d = 1'b1;
            ptr_d = (ptr_q == N_M1) ? '0 : ptr_q + 1'b1;
        end
        if (FAULT == 5 && adv_i && any_o)
            ptr_d = '0;
        if (FAULT == 6 && adv_i && any_o)
            gnt_o = req_i;
    end

    always_ff @(posedge clk) begin
        ptr_q <= ptr_d;
        poison_q <= poison_d;
    end
endmodule
