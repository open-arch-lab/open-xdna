module oxd_evt #(
    parameter int NUM_EVT = 128,
    parameter int USER_BASE = 124
) (
    input logic clk,
    input logic rst_n,
    input logic [NUM_EVT-1:0] src_i,
    output logic [NUM_EVT-1:0] evt_o,
    output logic [63:0] timer_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o
);
`ifdef OXD_EVT_FAULT
    localparam int FAULT = `OXD_EVT_FAULT;
`elsif OXD_EVT_FAULT_BANK
    integer FAULT;
    initial if (!$value$plusargs("fault=%d", FAULT)) FAULT = 0;
`else
    localparam int FAULT = 0;
`endif
    logic [63:0] timer_q;
    logic [63:0] trig_q;
    logic [31:0] shadow_q;
    logic [7:0] rst_evt_q;
    logic [NUM_EVT-1:0] evt_q;
    logic [NUM_EVT-1:0] sticky_q;
    logic pending_q;
    logic pending_we_q;
    logic [19:0] pending_addr_q;
    logic [31:0] pending_data_q;
    logic invalid_q;
    logic cfg_ack_q;
    logic [31:0] cfg_rdata_q;
    logic fault21_seen_q;
    logic fault22_hold_q;
    logic [11:0] cfg_addr;
    logic cfg_accept;
    logic cfg_write;
    logic cfg_read;
    logic [NUM_EVT-1:0] clear_mask;
    logic [NUM_EVT-1:0] generated_mask;
    logic [NUM_EVT-1:0] evt_next;
    logic generated_valid;
    logic [31:0] read_value;
    logic timer_control_reset;
    logic event_clear;
    logic timer_match;
    logic env_violation;

    assign cfg_addr = cfg_addr_i[11:0] | ({4'b0, cfg_addr_i[19:12]} & 12'b0);
    assign cfg_accept = rst_n && cfg_req_i
                        && (!pending_q || (FAULT == 10 && pending_q));
    assign cfg_write = cfg_accept && cfg_we_i;
    assign cfg_read = cfg_accept && !cfg_we_i;
    assign timer_control_reset = cfg_write && cfg_addr == 12'h000
                                 && cfg_wdata_i[31];
    assign event_clear = rst_evt_q != 0 && rst_evt_q < 8'd128
                         && evt_q[rst_evt_q[6:0]];
    assign timer_match = trig_q != 0 && timer_q == trig_q;
    assign env_violation = rst_n &&
                           ((cfg_req_i && cfg_addr_i[1:0] != 2'b0) ||
                            (pending_q &&
                             {cfg_req_i, cfg_we_i, cfg_addr_i, cfg_wdata_i} !=
                             {1'b1, pending_we_q, pending_addr_q, pending_data_q}));

    always_comb begin
        clear_mask = '0;
        if (cfg_write && cfg_addr >= 12'h200 && cfg_addr < 12'h210) begin
            if (cfg_addr[1:0] == 2'b0) begin
                case (cfg_addr[3:2])
                    2'd0: if (!(FAULT == 17 && cfg_addr == 12'h204))
                        clear_mask[31:0] = cfg_wdata_i;
                    2'd1: if (!(FAULT == 17 && cfg_addr == 12'h204))
                        clear_mask[63:32] = cfg_wdata_i;
                    2'd2: if (!(FAULT == 17 && cfg_addr == 12'h204))
                        clear_mask[95:64] = cfg_wdata_i;
                    2'd3: if (!(FAULT == 17 && cfg_addr == 12'h204))
                        clear_mask[127:96] = cfg_wdata_i;
                endcase
            end
        end

        generated_mask = '0;
        generated_valid = cfg_write && cfg_addr == 12'h008
                          && cfg_wdata_i[7:0] >= USER_BASE[7:0]
                          && cfg_wdata_i[7:0] < USER_BASE[7:0] + 8'd4;
        if (generated_valid)
            generated_mask[cfg_wdata_i[6:0]] = 1'b1;

        evt_next = '0;
        evt_next[1] = 1'b1;
        for (int e = 0; e < NUM_EVT; e++) begin
            if (e != 0 && e != 1 && e != 3 && e != 4
                    && !(e >= USER_BASE && e < USER_BASE + 4))
                evt_next[e] = src_i[e];
        end
        if (timer_match)
            evt_next[4] = 1'b1;
        evt_next = evt_next | generated_mask;
        if (FAULT == 1 && src_i == ({{(NUM_EVT-1){1'b0}}, 1'b1} << 2))
            evt_next[2] = 1'b0;
        if (FAULT == 2 && generated_valid && cfg_wdata_i[7:0] == 8'd126) begin
            evt_next[126] = 1'b0;
            evt_next[127] = 1'b1;
        end
        if (FAULT == 13 && timer_match && timer_q[0])
            evt_next[4] = 1'b0;
        if (FAULT == 14 && cfg_read && cfg_addr == 12'h008
                && cfg_wdata_i[7:0] >= USER_BASE[7:0]
                && cfg_wdata_i[7:0] < USER_BASE[7:0] + 8'd4)
            evt_next[cfg_wdata_i[6:0]] = 1'b1;
    end

    always_comb begin
        read_value = 32'b0;
        if (cfg_addr == 12'h000)
            read_value = {16'b0, rst_evt_q, 8'b0};
        else if (cfg_addr == 12'h0F0)
            read_value = trig_q[31:0];
        else if (cfg_addr == 12'h0F4)
            read_value = trig_q[63:32];
        else if (cfg_addr == 12'h0F8)
            read_value = timer_q[31:0];
        else if (cfg_addr == 12'h0FC)
            read_value = shadow_q[31:0];
        else if (cfg_addr >= 12'h200 && cfg_addr < 12'h210
                 && cfg_addr[1:0] == 2'b0) begin
            case (cfg_addr[3:2])
                2'd0: read_value = sticky_q[31:0];
                2'd1: read_value = sticky_q[63:32];
                2'd2: read_value = sticky_q[95:64];
                2'd3: read_value = sticky_q[127:96];
            endcase
        end
        if (FAULT == 8 && cfg_addr == 12'h200)
            read_value[2] = 1'b0;
        if (FAULT == 18 && cfg_addr == 12'h0F0 && !cfg_we_i
                && trig_q[31:0] == 32'hABCDEF01)
            read_value = ~read_value;
        if (FAULT == 19 && cfg_addr == 12'h0F8 && cfg_read)
            read_value = timer_q[31:0] + 32'd1;
        if (FAULT == 6 && cfg_addr == 12'h0FC && cfg_read)
            read_value = timer_q[63:32];
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            timer_q <= 64'b0;
            trig_q <= 64'b0;
            shadow_q <= 32'b0;
            rst_evt_q <= 8'b0;
            evt_q <= 1 << 1;
            sticky_q <= (FAULT == 15 && src_i[2])
                        ? {{(NUM_EVT-3){1'b0}}, 3'b100} : '0;
            pending_q <= 1'b0;
            pending_we_q <= 1'b0;
            pending_addr_q <= 20'b0;
            pending_data_q <= 32'b0;
            invalid_q <= 1'b0;
            cfg_ack_q <= 1'b0;
            cfg_rdata_q <= 32'b0;
            fault21_seen_q <= 1'b0;
            fault22_hold_q <= 1'b0;
        end else begin
            cfg_ack_q <= cfg_accept && !(FAULT == 9 && cfg_addr == 12'h0F0
                                         && !cfg_we_i && timer_q[0])
                         && !(FAULT == 21 && !fault21_seen_q);
            if (cfg_accept && cfg_read)
                cfg_rdata_q <= read_value;
            else if (FAULT == 22 && fault22_hold_q)
                cfg_rdata_q <= cfg_rdata_q;
            else if (cfg_accept && cfg_write && FAULT == 11
                     && cfg_addr == 12'h000 && cfg_wdata_i[31])
                cfg_rdata_q <= 32'h1;
            else
                cfg_rdata_q <= 32'b0;

            pending_q <= cfg_accept;
            if (cfg_accept && FAULT == 21)
                fault21_seen_q <= 1'b1;
            fault22_hold_q <= FAULT == 22 && cfg_accept && cfg_read
                              && cfg_addr == 12'h0F4;
            if (cfg_accept) begin
                pending_we_q <= cfg_we_i;
                pending_addr_q <= cfg_addr_i;
                pending_data_q <= cfg_wdata_i;
            end
            if (env_violation)
                invalid_q <= 1'b1;
            evt_q <= evt_next;
            for (int e = 0; e < NUM_EVT; e++) begin
                if (FAULT == 3 && e == 2 && evt_q[e] && clear_mask[e])
                    sticky_q[e] <= 1'b0;
                else
                    sticky_q[e] <= evt_q[e] | (sticky_q[e] & ~clear_mask[e]);
            end

            if ((timer_control_reset
                 && !(FAULT == 4 && timer_q[0])) || event_clear)
                timer_q <= 64'b0;
            else if (FAULT == 16 && timer_q[31:0] == 32'hFFFFFFFF)
                timer_q <= {timer_q[63:32], 32'b0};
            else
                timer_q <= timer_q + 64'd1;

            if (cfg_write && cfg_addr == 12'h000)
                rst_evt_q <= cfg_wdata_i[15:8];
            if (cfg_write && cfg_addr == 12'h0F0
                    && !(FAULT == 7 && cfg_wdata_i[0]))
                trig_q[31:0] <= cfg_wdata_i;
            if (cfg_write && cfg_addr == 12'h0F4)
                trig_q[63:32] <= cfg_wdata_i;
            if (cfg_write && cfg_addr == 12'h004 && FAULT == 12)
                trig_q[31:0] <= cfg_wdata_i;
            if (cfg_read && cfg_addr == 12'h0F8)
                shadow_q <= timer_q[63:32]
                             ^ ((FAULT == 20 && timer_q[31:0] == 32'hFFFFFFFF)
                                ? 32'h1 : 32'b0);
        end
    end

    assign evt_o = invalid_q ? ~evt_q : evt_q;
    assign timer_o = invalid_q ? ~(FAULT == 5 ? timer_q + 64'd1 : timer_q)
                               : (FAULT == 5 ? timer_q + 64'd1 : timer_q);
    assign cfg_ack_o = invalid_q ? ~cfg_ack_q : cfg_ack_q;
    assign cfg_rdata_o = invalid_q ? ~cfg_rdata_q : cfg_rdata_q;
endmodule
