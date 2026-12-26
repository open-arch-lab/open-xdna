// A full queue of releases has arbitrary operands. The lock address is
// chosen at the start. A concurrent configuration window must follow all
// eight ports. Check the sum, individual flags and subsequent acquires.
module stream import oxd_pkg::*; (
    input logic clk,
    input logic [3:0] id_i,
    input logic [8:0][6:0] operand_i,
    input logic [5:0] initial_i,
    input logic [6:0] compare_i,
    input logic [31:0] tags_i
);
    logic [4:0] tick = 0;
    logic [3:0] id;
    logic [8:0][6:0] operand;
    logic [5:0] base;
    logic [6:0] compare;
    logic [31:0] tags;
    wire rst_n = tick != 0;
    logic cfg_req_i, cfg_we_i;
    logic [19:0] cfg_addr_i;
    logic [31:0] cfg_wdata_i;
    oxd_lock_req_t [7:0] lk_req_i;
    logic [7:0] lk_gnt_o, lk_pend_o;
    logic cfg_ack_o, lk_err_o;
    logic [31:0] cfg_rdata_o;
    ct_lock dut (.*);

    always @(posedge clk) begin
        tick <= tick + 1'b1;
        if (tick == 0) begin
            id <= id_i;
            operand <= operand_i;
            base <= initial_i;
            compare <= compare_i;
            tags <= tags_i;
        end
    end
    always_comb begin
        lk_req_i = '0;
        for (int p = 0; p < 8; p++) begin
            lk_req_i[p].req = tick >= 3 && tick <= 13;
            lk_req_i[p].id = id;
            lk_req_i[p].op = OXD_LOCK_REL;
            lk_req_i[p].val = operand[p];
            lk_req_i[p].tag = tags[4*p+:4];
        end
        cfg_req_i = tick >= 1 && tick <= 22;
        cfg_we_i = tick <= 2;
        cfg_wdata_i = {26'b0, base};
        cfg_addr_i = {12'h1f0, id, 4'b0};
        case (tick)
            3,4,5,6,7,8,9,10,11,12: cfg_addr_i = {6'h10, id, 1'b0, operand[8], 2'b0};
            15,16: cfg_addr_i = 20'h1f120;
            17,18: cfg_addr_i = 20'h1f128;
            19,20: cfg_addr_i = {6'h10, id, 1'b1, compare, 2'b0};
            default: ;
        endcase
    end
endmodule
