// Common checker for a tile configuration port.
// FIXED_ACK selects one-cycle responses. With FIXED_ACK=0 this checker does
// not impose a latest-response bound. The using module proves that bound.
// CHECK_RULES enables the CFG_ACK, CFG_RDATA and CFG_ONCE assertions.
// DECODE_BITS selects the offset bits. The base is the arbitrary high address
// value from the first access and is held until the next reset.
// ADDR_FIRST and ADDR_LAST hold the inclusive aligned ranges in those bits.
// With FIXED_ACK=0 this module checks no early, duplicate, or idle response.
/* verilator lint_off DECLFILENAME */
module oxd_cfg_port_checks #(
    parameter bit FIXED_ACK = 1'b1,
    parameter bit CHECK_RULES = 1'b1,
    parameter int DECODE_BITS = 20,
    parameter int NUM_RANGE = 1,
    parameter int ADDR_FIRST [0:NUM_RANGE-1] = '{default: 0},
    parameter int ADDR_LAST [0:NUM_RANGE-1] = '{default: (1 << DECODE_BITS) - 1}
) (
    input logic clk,
    input logic rst_n,
    input logic defined,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o,
    output logic accepted_o
);
    logic busy_q, read_q, ack_q;
    logic held_we_q;
    logic [19:0] held_addr_q;
    logic [31:0] held_wdata_q;
    logic [19:0] base_q;
    logic base_valid_q;
    logic addr_low_ok;
    logic base_ok;
    logic addr_ok;

    always_comb begin
        addr_low_ok = 1'b0;
        for (int n = 0; n < NUM_RANGE; n++) begin
            if (int'(cfg_addr_i[DECODE_BITS-1:0]) >= ADDR_FIRST[n] &&
                int'(cfg_addr_i[DECODE_BITS-1:0]) <= ADDR_LAST[n])
                addr_low_ok = 1'b1;
        end
        if (DECODE_BITS >= 20)
            base_ok = 1'b1;
        else
            base_ok = !base_valid_q || (cfg_addr_i >> DECODE_BITS) == base_q;
        addr_ok = addr_low_ok && (cfg_addr_i[1:0] == 2'b00) && base_ok;
        accepted_o = rst_n && cfg_req_i && !busy_q && !cfg_ack_o;
    end

    initial begin
        busy_q = 1'b0;
        read_q = 1'b0;
        ack_q = 1'b0;
        held_we_q = 1'b0;
        held_addr_q = '0;
        held_wdata_q = '0;
        base_q = '0;
        base_valid_q = 1'b0;
    end

    always @(posedge clk) begin
        if (defined) begin
`ifdef MONITOR_ENV
            if (rst_n && cfg_req_i)
                CFG_ENV_ADDR: assert (addr_ok);
            if (busy_q && rst_n)
                CFG_ENV_HOLD: assert (cfg_req_i &&
                    {cfg_we_i, cfg_addr_i, cfg_wdata_i} ==
                    {held_we_q, held_addr_q, held_wdata_q});
`else
            if (rst_n && cfg_req_i)
                CFG_ENV_ADDR: assume (addr_ok);
            if (busy_q && rst_n)
                CFG_ENV_HOLD: assume (cfg_req_i &&
                    {cfg_we_i, cfg_addr_i, cfg_wdata_i} ==
                    {held_we_q, held_addr_q, held_wdata_q});
`endif
            if (CHECK_RULES) begin
                CFG_ACK: assert (FIXED_ACK ? cfg_ack_o == busy_q :
                    (!cfg_ack_o || busy_q));
                CFG_RDATA: assert ((cfg_ack_o && busy_q && read_q) ||
                    cfg_rdata_o == 32'b0);
                CFG_ONCE: assert (!ack_q || !cfg_ack_o);
            end
        end

        ack_q <= cfg_ack_o;
        if (!rst_n) begin
            busy_q <= 1'b0;
            read_q <= 1'b0;
            base_valid_q <= 1'b0;
        end else begin
            if (!base_valid_q && cfg_req_i) begin
                base_valid_q <= 1'b1;
                if (DECODE_BITS < 20)
                    base_q <= cfg_addr_i >> DECODE_BITS;
            end
            if (accepted_o) begin
                busy_q <= 1'b1;
                read_q <= !cfg_we_i;
                held_we_q <= cfg_we_i;
                held_addr_q <= cfg_addr_i;
                held_wdata_q <= cfg_wdata_i;
            end else if (cfg_ack_o && busy_q) begin
                busy_q <= 1'b0;
                read_q <= 1'b0;
            end
        end
    end
endmodule
/* verilator lint_on DECLFILENAME */
