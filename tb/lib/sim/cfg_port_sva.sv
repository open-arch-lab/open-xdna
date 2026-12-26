/*
 * Assertions for a module configuration port, to be bound to the module under test.
 *
 * With FIXED_ACK=1 the acknowledge must come one cycle after the request is
 * accepted. With FIXED_ACK=0 it may come at any later cycle, and the module's own
 * assertions must check the latest one. CFG_ONCE side effects and CFG_RAZ_WI are
 * also left to the module.
 *
 * DECODE_BITS is the number of decoded address bits. The first NUM_RANGE entries of
 * ADDR_FIRST and ADDR_LAST are the inclusive address ranges in those bits. By default
 * the whole range is allowed. The arrays always have 16 entries, because Verilator
 * does not size an array parameter with another overridden parameter:
 *
 *   bind dut cfg_port_sva #(
 *       .FIXED_ACK(1'b0), .DECODE_BITS(12), .NUM_RANGE(2),
 *       .ADDR_FIRST('{0: 32'h000, 1: 32'h100, default: 0}),
 *       .ADDR_LAST('{0: 32'h0fc, 1: 32'h1fc, default: 0})
 *   ) u_cfg_sva (.*, .other_violation_i(1'b0), .env_violation_o());
 *
 * other_violation_i reports a violation of any other environment assumption of the
 * module, and env_violation_o a violation of the assumptions checked here. After either
 * one the module is not checked until the next reset. Read the hit_* and violation_*
 * counters after a clock edge or in a final block.
 */
module cfg_port_sva #(
    parameter bit FIXED_ACK = 1'b1,
    parameter int DECODE_BITS = 20,
    parameter int NUM_RANGE = 1,
    parameter int ADDR_FIRST [0:15] = '{default: 0},
    parameter int ADDR_LAST [0:15] = '{0: (1 << DECODE_BITS) - 1, default: 0}
) (
    input logic clk,
    input logic rst_n,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o,
    input logic other_violation_i,
    output logic env_violation_o
);
    logic defined_q;
    logic outstanding_q;
    logic read_q;
    logic [19:0] saved_addr_q;
    logic saved_we_q;
    logic [31:0] saved_data_q;
    logic base_valid_q;
    logic [19:0] base_q;
    logic bad_q;
    string selected_sva;

    logic [31:0] hit_ack_expected;
    logic [31:0] hit_ack_not_expected;
    logic [31:0] hit_rdata_write;
    logic [31:0] hit_rdata_no_ack;
    logic [31:0] hit_hold;
    logic [31:0] hit_addr;
    logic [31:0] violation_hold;
    logic [31:0] violation_addr;

    function automatic logic enabled(input string rule);
        enabled = (selected_sva == "") || (selected_sva == rule);
    endfunction

    function automatic logic in_range(input logic [DECODE_BITS-1:0] offset);
        int offset_value;
        in_range = 1'b0;
        offset_value = int'(offset);
        for (int index = 0; index < NUM_RANGE; index++) begin
            if (offset_value >= ADDR_FIRST[index] && offset_value <= ADDR_LAST[index])
                in_range = 1'b1;
        end
    endfunction

    wire [DECODE_BITS-1:0] address_offset = cfg_addr_i[DECODE_BITS-1:0];
    wire [19:0] address_base = cfg_addr_i >> DECODE_BITS;
    wire accepted_now = rst_n && cfg_req_i && !cfg_ack_o && !outstanding_q;
    wire expected_ack = outstanding_q;
    wire expected_read = outstanding_q && read_q && cfg_ack_o;
    wire held_mismatch = outstanding_q && rst_n &&
                         (!cfg_req_i || cfg_we_i != saved_we_q ||
                          cfg_addr_i != saved_addr_q || cfg_wdata_i != saved_data_q);
    wire address_bad = rst_n && cfg_req_i &&
                       (cfg_addr_i[1:0] != 0 || !in_range(address_offset) ||
                        (base_valid_q && address_base != base_q));
    wire defined_now = defined_q && !bad_q;
    wire env_defined = defined_q && rst_n && !bad_q;
    assign env_violation_o = held_mismatch || address_bad;

    initial begin
        defined_q = 1'b0;
        outstanding_q = 1'b0;
        read_q = 1'b0;
        saved_addr_q = '0;
        saved_we_q = 1'b0;
        saved_data_q = '0;
        base_valid_q = 1'b0;
        base_q = '0;
        bad_q = 1'b0;
        hit_ack_expected = '0;
        hit_ack_not_expected = '0;
        hit_rdata_write = '0;
        hit_rdata_no_ack = '0;
        hit_hold = '0;
        hit_addr = '0;
        violation_hold = '0;
        violation_addr = '0;
        selected_sva = "";
        void'($value$plusargs("sva=%s", selected_sva));
    end

    always_ff @(posedge clk) begin
        if (defined_now && enabled("CFG_ACK") && expected_ack)
            hit_ack_expected <= hit_ack_expected + 1'b1;
        if (defined_now && enabled("CFG_ACK") && !expected_ack)
            hit_ack_not_expected <= hit_ack_not_expected + 1'b1;
        if (defined_now && enabled("CFG_RDATA") && expected_ack && !read_q && cfg_ack_o)
            hit_rdata_write <= hit_rdata_write + 1'b1;
        if (defined_now && enabled("CFG_RDATA") && !cfg_ack_o)
            hit_rdata_no_ack <= hit_rdata_no_ack + 1'b1;
        if (env_defined && enabled("CFG_ENV_HOLD") && outstanding_q)
            hit_hold <= hit_hold + 1'b1;
        if (env_defined && enabled("CFG_ENV_ADDR") && cfg_req_i)
            hit_addr <= hit_addr + 1'b1;
        if (!bad_q && held_mismatch)
            violation_hold <= violation_hold + 1'b1;
        if (!bad_q && address_bad)
            violation_addr <= violation_addr + 1'b1;
        if (!rst_n) begin
            defined_q <= 1'b1;
            outstanding_q <= 1'b0;
            read_q <= 1'b0;
            base_valid_q <= 1'b0;
            bad_q <= 1'b0;
        end else begin
            if (held_mismatch || address_bad || other_violation_i)
                bad_q <= 1'b1;
            if (outstanding_q && cfg_ack_o)
                outstanding_q <= 1'b0;
            if (accepted_now) begin
                outstanding_q <= 1'b1;
                read_q <= !cfg_we_i;
                saved_addr_q <= cfg_addr_i;
                saved_we_q <= cfg_we_i;
                saved_data_q <= cfg_wdata_i;
                if (!base_valid_q) begin
                    base_valid_q <= 1'b1;
                    base_q <= address_base;
                end
            end else if (!outstanding_q) begin
                read_q <= 1'b0;
            end
        end
    end

    generate
        if (FIXED_ACK) begin : g_fixed_ack
            a_CFG_ACK_EXPECTED: assert property (@(posedge clk)
                defined_now && enabled("CFG_ACK") && expected_ack |-> cfg_ack_o)
                else begin $display("SVA CFG_ACK"); $fatal(1, "SVA CFG_ACK"); end
        end
    endgenerate

    a_CFG_ACK_NOT_EXPECTED: assert property (@(posedge clk)
        defined_now && enabled("CFG_ACK") && !expected_ack |-> !cfg_ack_o)
        else begin $display("SVA CFG_ACK"); $fatal(1, "SVA CFG_ACK"); end

    a_CFG_RDATA: assert property (@(posedge clk)
        defined_now && enabled("CFG_RDATA") && !expected_read |-> cfg_rdata_o == 0)
        else begin $display("SVA CFG_RDATA"); $fatal(1, "SVA CFG_RDATA"); end

    a_CFG_ENV_HOLD: assert property (@(posedge clk)
        env_defined && enabled("CFG_ENV_HOLD") && outstanding_q |-> !held_mismatch)
        else begin $display("SVA ERROR CFG_ENV_HOLD"); end

    a_CFG_ENV_ADDR: assert property (@(posedge clk)
        env_defined && enabled("CFG_ENV_ADDR") && cfg_req_i |-> !address_bad)
        else begin $display("SVA ERROR CFG_ENV_ADDR"); end
endmodule
