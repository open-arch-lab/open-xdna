/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
module ct_cfg #(
    parameter int NUM_T = 13
) (
    input logic clk,
    input logic rst_n,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic cfg_err_o,
    input logic cp_req_i,
    input logic cp_we_i,
    input logic [19:0] cp_addr_i,
    input logic [31:0] cp_wdata_i,
    output logic cp_ack_o,
    output logic [31:0] cp_rdata_o,
    output logic cp_err_o,
    input logic bus_req_i,
    input logic bus_we_i,
    input logic [19:0] bus_addr_i,
    input logic [31:0] bus_wdata_i,
    output logic bus_ack_o,
    output logic [31:0] bus_rdata_o,
    output logic [NUM_T-1:0] t_req_o,
    output logic t_we_o,
    output logic [19:0] t_addr_o,
    output logic [31:0] t_wdata_o,
    input logic [NUM_T-1:0] t_ack_i,
    input logic [NUM_T-1:0][31:0] t_rdata_i
);
    if (NUM_T != 13) begin : gen_invalid_num_t
        $fatal(1, "NUM_T must be one of 13");
    end

`ifdef CT_CFG_FAULT_BANK
    int fault;
    initial if (!$value$plusargs("fault=%d", fault)) fault = 0;
`else
    localparam int fault = 0;
`endif

    typedef enum logic [1:0] {IDLE, WAIT, NONE} state_t;
    state_t state;
    logic [1:0] owner, next_start;
    logic [2:0] ack, eligible;
    logic [2:0] writes;
    logic [2:0][19:0] addresses;
    logic [2:0][31:0] payloads, replies;
    logic [1:0] grant;
    logic [19:0] aligned;
    logic [NUM_T-1:0] decoded;
    logic [31:0] selected_rdata;
    logic [31:0] gap_data;

    function automatic logic [1:0] advance(input logic [1:0] source);
        return source == 2'd2 ? 2'd0 : source + 2'd1;
    endfunction

    function automatic logic [NUM_T-1:0] decode(input logic [19:0] addr);
        logic [NUM_T-1:0] mask;
        mask = '0;
        case (1'b1)
            (addr <= 20'h0ffff || addr == 20'h16010): mask[0] = 1'b1;
            (addr >= 20'h1f000 && addr <= 20'h1f12f ||
             addr >= 20'h40000 && addr <= 20'h43fff): mask[1] = 1'b1;
            (addr >= 20'h1d000 && addr <= 20'h1d1ff): mask[2] = 1'b1;
            (addr >= 20'h1d200 && addr <= 20'h1dfff): mask[3] = 1'b1;
            (addr >= 20'h20000 && addr <= 20'h23fff || addr == 20'h36070): mask[4] = 1'b1;
            (addr >= 20'h31500 && addr <= 20'h315ff): mask[8] = 1'b1;
            (addr >= 20'h30000 && addr <= 20'h32fff): mask[5] = 1'b1;
            (addr == 20'h36060): mask[6] = 1'b1;
            (addr >= 20'h34000 && addr <= 20'h34fff): mask[7] = 1'b1;
            (addr >= 20'h14000 && addr <= 20'h14fff): mask[9] = 1'b1;
            (addr >= 20'h11000 && addr <= 20'h110ff): mask[10] = 1'b1;
            (addr == 20'h3ff30): mask[12] = 1'b1;
            (addr >= 20'h3f000 && addr <= 20'h3ffff): mask[11] = 1'b1;
            default: ;
        endcase
        return mask;
    endfunction

    assign {bus_ack_o, cp_ack_o, cfg_ack_o} = ack;
    assign {bus_rdata_o, cp_rdata_o, cfg_rdata_o} = replies;
    assign cfg_err_o = 1'b0;
    // Fault 7 signals an error on a completed CP write.
    assign cp_err_o = fault == 7 && cp_ack_o && t_we_o;
    // Fault 14 lets the lock-window request enter again on its own ack.
    assign eligible = {bus_req_i, cp_req_i, cfg_req_i} &
                      ((fault == 14 && t_addr_o == 20'h40000 && !t_we_o) ? 3'b111 : ~ack);
    assign writes = {bus_we_i, cp_we_i, cfg_we_i};
    assign addresses = {bus_addr_i, cp_addr_i, cfg_addr_i};
    assign payloads = {bus_wdata_i, cp_wdata_i, cfg_wdata_i};

    always_comb begin
        grant = next_start;
        if (!eligible[grant])
            grant = advance(grant);
        if (!eligible[grant])
            grant = advance(grant);
        // Fault 2 skips the CP port when all sources are competing.
        if (fault == 2 && (&eligible) && next_start == 2'd1)
            grant = 2'd2;
        aligned = {addresses[grant][19:2], 2'b00};
        // Fault 1 drops only the last word of the lock register region.
        decoded = (fault == 1 && aligned == 20'h1f12c) ? '0 : decode(aligned);

        selected_rdata = '0;
        for (int target = 0; target < NUM_T; target++) begin
            if (t_req_o[target])
                selected_rdata |= t_rdata_i[target];
        end
    end

    always_ff @(posedge clk) begin
        ack <= '0;
        replies <= '0;
        if (!rst_n) begin
            state <= IDLE;
            owner <= '0;
            // Fault 12 keeps the arbitration pointer across a cancelled wait.
            if (!(fault == 12 && state == WAIT && t_req_o[6] && !t_ack_i[6] && cfg_req_i))
                next_start <= '0;
            t_req_o <= '0;
            t_we_o <= '0;
            t_addr_o <= '0;
            t_wdata_o <= '0;
            gap_data <= '0;
            // Fault 13 leaks a target response across reset.
            if (fault == 13 && state == WAIT && t_req_o[6] && t_ack_i[6])
                ack[owner] <= 1'b1;
        end else begin
            case (state)
                IDLE: if (|eligible) begin
                    owner <= grant;
                    next_start <= advance(grant);
                    if (|decoded) begin
                        state <= WAIT;
                        t_req_o <= decoded;
                        t_we_o <= writes[grant];
                        t_addr_o <= aligned;
                        t_wdata_o <= payloads[grant];
                        // Fault 3 corrupts the payload of a misaligned lock read.
                        if (fault == 3 && aligned == 20'h40000 &&
                            !writes[grant] && addresses[grant][1:0] == 2'd2)
                            t_wdata_o[17] <= ~payloads[grant][17];
                        // Fault 9 activates a second lane under three-way contention.
                        if (fault == 9 && (&eligible) && decoded[6])
                            t_req_o[4] <= 1'b1;
                        // Fault 11 drops an identical second BD write.
                        if (fault == 11 && decoded[2] && writes[grant] && t_we_o &&
                            aligned == t_addr_o && payloads[grant] == t_wdata_o)
                            t_req_o <= '0;
                        // Fault 17 leaks a byte offset onto the packet target.
                        if (fault == 17 && decoded[12] && addresses[grant][1:0] == 2'd3)
                            t_addr_o[0] <= 1'b1;
                    end else begin
                        state <= NONE;
                        // Fault 8 lets a targetless write disturb the retained data.
                        if (fault == 8 && writes[grant])
                            t_wdata_o <= payloads[grant];
                    end
                end
                WAIT: if (|(t_req_o & t_ack_i)) begin
                    state <= IDLE;
                    t_req_o <= '0;
                    // Fault 10 lets CFG overtake an already waiting BUS a second time.
                    if (fault == 10 && owner == 2'd2 && t_addr_o == 20'h40000 && cfg_req_i && cp_req_i)
                        ack[0] <= 1'b1;
                    else
                        ack[owner] <= 1'b1;
                    // Fault 6 also acknowledges the next source on a lock response.
                    if (fault == 6 && t_req_o[1] && eligible[advance(owner)])
                        ack[advance(owner)] <= 1'b1;
                    if (!t_we_o) begin
                        // Fault 4 returns the adjacent lane for a CP packet read.
                        if (fault == 4 && owner == 2'd1 && t_req_o[12])
                            replies[owner] <= t_rdata_i[11];
                        else
                            replies[owner] <= selected_rdata;
                    end else if (fault == 15 && t_addr_o == 20'h1d000) begin
                        // Fault 15 echoes the write payload on a BD write response.
                        replies[owner] <= t_wdata_o;
                    end
                end
                NONE: begin
                    state <= IDLE;
                    // Fault 5 loses only BUS targetless writes.
                    if (!(fault == 5 && owner == 2'd2 && bus_we_i))
                        ack[owner] <= 1'b1;
                    // Fault 16 makes an address gap behave as a writable word.
                    if (fault == 16 && (addresses[owner] & 20'hffffc) == 20'h107fc) begin
                        if (writes[owner])
                            gap_data <= payloads[owner];
                        else
                            replies[owner] <= gap_data;
                    end
                end
                default: state <= IDLE;
            endcase
        end
    end
endmodule
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
