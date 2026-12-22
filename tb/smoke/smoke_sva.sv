module smoke_sva import smoke_pkg::*; #(
    parameter int N = 4
) (
    input logic clk,
    input logic rst_n,
    input req_t req_i [N],
    input logic [N-1:0] gnt_o
);
    for (genvar k = 0; k < N; k++) begin : gen_check
        a_requested: assert property (@(posedge clk) disable iff (!rst_n)
            1'b1 |=> !gnt_o[k] || $past(req_i[k].valid))
            else $fatal(1, "SVA grant without request on lane %0d", k);
    end
    a_exclusive: assert property (@(posedge clk) disable iff (!rst_n)
        $onehot0(gnt_o));
endmodule

bind smoke smoke_sva #(.N(N)) checks (.*);
