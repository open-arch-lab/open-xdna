// Self-composition. All non-tag inputs are shared. Each tag stream is
// constrained independently by the environment in the bound checker.
module tags import oxd_pkg::*; (
    input logic clk, restart_n,
    input oxd_lock_req_t [7:0] lk_req_i,
    input logic [7:0][3:0] other_tags,
    input logic cfg_req_i, cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i
);
    oxd_lock_req_t [7:0] varied;
    logic [1:0][49:0] out;
    logic live = 0;
    wire rst_n = live && restart_n;
    always_comb begin
        varied = lk_req_i;
        for (int p = 0; p < 8; p++)
            varied[p].tag = other_tags[p];
    end
    for (genvar m = 0; m < 2; m++) begin : pair
        ct_lock dut (.lk_req_i(m ? varied : lk_req_i), .lk_gnt_o(out[m][7:0]),
            .lk_pend_o(out[m][15:8]), .cfg_ack_o(out[m][16]),
            .cfg_rdata_o(out[m][48:17]), .lk_err_o(out[m][49]), .*);
    end
    always @(posedge clk) begin
        live <= live || !rst_n;
        if (live) LOCK_TAG: assert (out[0] == out[1]);
    end
endmodule
