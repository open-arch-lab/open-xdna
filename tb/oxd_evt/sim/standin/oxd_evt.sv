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
    logic [63:0] timer_q;
    logic [63:0] trig_q;
    logic [31:0] shadow_q;
    logic [7:0] rst_evt_q;
    logic [NUM_EVT-1:0] evt_q;
    logic [NUM_EVT-1:0] sticky_q;
    logic pending_q;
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

    assign cfg_addr = cfg_addr_i[11:0] | ({4'b0, cfg_addr_i[19:12]} & 12'b0);
    assign cfg_accept = rst_n && cfg_req_i && !pending_q;
    assign cfg_write = cfg_accept && cfg_we_i;
    assign cfg_read = cfg_accept && !cfg_we_i;
    assign timer_control_reset = cfg_write && cfg_addr == 12'h000
                                 && cfg_wdata_i[31];
    assign event_clear = rst_evt_q != 0 && rst_evt_q < 8'd128
                         && evt_q[rst_evt_q[6:0]];
    assign timer_match = trig_q != 0 && timer_q == trig_q;

    always_comb begin
        clear_mask = '0;
        if (cfg_write && cfg_addr >= 12'h200 && cfg_addr < 12'h210) begin
            clear_mask[(cfg_addr - 12'h200) * 8 +: 32] = cfg_wdata_i;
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
        else if (cfg_addr >= 12'h200 && cfg_addr < 12'h210)
            read_value = sticky_q[(cfg_addr - 12'h200) * 8 +: 32];
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            timer_q <= 64'b0;
            trig_q <= 64'b0;
            shadow_q <= 32'b0;
            rst_evt_q <= 8'b0;
            evt_q <= 1 << 1;
            sticky_q <= '0;
            pending_q <= 1'b0;
            cfg_ack_o <= 1'b0;
            cfg_rdata_o <= 32'b0;
        end else begin
            cfg_ack_o <= cfg_accept;
            cfg_rdata_o <= cfg_accept && cfg_read ? read_value : 32'b0;

            pending_q <= cfg_accept;
            evt_q <= evt_next;
            for (int e = 0; e < NUM_EVT; e++) begin
                sticky_q[e] <= evt_q[e] | (sticky_q[e] & ~clear_mask[e]);
            end

            if (timer_control_reset || event_clear)
                timer_q <= 64'b0;
            else
                timer_q <= timer_q + 64'd1;

            if (cfg_write && cfg_addr == 12'h000)
                rst_evt_q <= cfg_wdata_i[15:8];
            if (cfg_write && cfg_addr == 12'h0F0)
                trig_q[31:0] <= cfg_wdata_i;
            if (cfg_write && cfg_addr == 12'h0F4)
                trig_q[63:32] <= cfg_wdata_i;
            if (cfg_read && cfg_addr == 12'h0F8)
                shadow_q <= timer_q[63:32];
        end
    end

    assign evt_o = evt_q;
    assign timer_o = timer_q;
endmodule
