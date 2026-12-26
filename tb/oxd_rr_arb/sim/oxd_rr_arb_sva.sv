module oxd_rr_arb_sva #(
    parameter int N = 4,
    parameter int IDX_W = 5
) (
    input logic clk,
    input logic rst_n,
    input logic [N-1:0] req_i,
    input logic adv_i,
    input logic any_o,
    input logic [N-1:0] gnt_o,
    input logic [IDX_W-1:0] idx_o
);
    logic defined_q;
    logic [95:0] hits;
    logic [31:0] errors;
    logic [N-1:0] fair_active;
    logic [N-1:0][N-1:0] fair_seen;
    logic [N-1:0] adopted;
    logic fair_bad;
    logic fair_fire;
    logic idx_gnt_ok;
    logic poison_q;
    logic pick_ok;
    wire env_fire = rst_n && adv_i;
    wire any_fire = defined_q;

    initial begin
        defined_q = 1'b0;
        hits = '0;
        errors = '0;
        fair_active = '0;
        fair_seen = '0;
        poison_q = 1'b0;
    end

    always_comb begin
        idx_gnt_ok = 1'b0;
        for (int k = 0; k < N; k++)
            if (idx_o == IDX_W'(k))
                idx_gnt_ok = gnt_o[k];
        pick_ok = $onehot0(gnt_o) && ((gnt_o & ~req_i) == '0);
        adopted = adv_i ? gnt_o : '0;
        fair_bad = 1'b0;
        fair_fire = 1'b0;
        for (int i = 0; i < N; i++) begin
            if (rst_n && !poison_q && req_i[i] && (adopted[i] || fair_active[i])) begin
                if (adopted[i])
                    fair_fire = 1'b1;
                for (int j = 0; j < N; j++)
                    if (j != i && adopted[j] && fair_seen[i][j])
                        fair_bad = 1'b1;
            end
        end
    end

    always_ff @(posedge clk) begin
        if (any_fire)
            hits[31:0] <= hits[31:0] + 1;
        if (fair_fire)
            hits[63:32] <= hits[63:32] + 1;
        if (env_fire)
            hits[95:64] <= hits[95:64] + 1;
        if (!rst_n) begin
            defined_q <= 1'b1;
            poison_q <= 1'b0;
            fair_active <= '0;
            fair_seen <= '0;
        end else begin
            if (!poison_q && adv_i && !any_o)
                poison_q <= 1'b1;
            for (int i = 0; i < N; i++) begin
                if (!req_i[i] || adopted[i]) begin
                    fair_active[i] <= 1'b0;
                    fair_seen[i] <= '0;
                end else begin
                    fair_active[i] <= 1'b1;
                    for (int j = 0; j < N; j++)
                        if (adopted[j] && j != i)
                            fair_seen[i][j] <= 1'b1;
                end
            end
        end
    end

    a_RR_ENV_ADV: assert property (@(posedge clk) (rst_n && adv_i) |-> any_o)
        else begin
            $display("SVA ERROR RR_ENV_ADV adv_i asserted without any_o");
            errors <= errors + 1;
        end

    a_RR_ANY: assert property (@(posedge clk) defined_q |-> (any_o == (|req_i)))
        else begin
            $display("SVA RR_ANY any_o does not equal req_i reduction");
            $fatal(1, "SVA RR_ANY any_o does not equal req_i reduction");
        end

    a_RR_PICK: assert property (@(posedge clk) defined_q |-> pick_ok)
        else begin
            $display("SVA RR_PICK gnt_o is not one-hot or selects no request");
            $fatal(1, "SVA RR_PICK gnt_o is not one-hot or selects no request");
        end

    a_RR_PICK_IDX: assert property (@(posedge clk)
        (defined_q && !poison_q && any_o) |-> idx_gnt_ok)
        else begin
            $display("SVA RR_PICK idx_o does not identify gnt_o");
            $fatal(1, "SVA RR_PICK idx_o does not identify gnt_o");
        end

    a_RR_FAIR: assert property (@(posedge clk) fair_fire |-> !fair_bad)
        else begin
            $display("SVA RR_FAIR request was bypassed by a repeated other winner");
            $fatal(1, "SVA RR_FAIR request was bypassed by a repeated other winner");
        end
endmodule

bind oxd_rr_arb oxd_rr_arb_sva #(.N(N), .IDX_W(IDX_W)) pin_checks (.*);
