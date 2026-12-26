// Synthesizable oxd_evt stand-in used by the formal contract regression.
/* verilator lint_off UNUSEDSIGNAL */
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
`ifdef TIMER_TASK
    localparam logic [19:0] A_TIMER_CONTROL = 20'h00000;
    localparam logic [19:0] A_TIMER_LOW = 20'h000f8;
    localparam logic [19:0] A_TIMER_HIGH = 20'h000fc;
    logic timer_busy_q;
    logic [31:0] timer_shadow_q;
    logic [7:0] timer_rst_evt_q;
    logic timer_accept;
    assign timer_accept = rst_n && cfg_req_i && !timer_busy_q && !cfg_ack_o &&
        (cfg_addr_i[11:0] <= 12'hffc) && (cfg_addr_i[1:0] == 0);
    always @(posedge clk) begin
        if (!rst_n) begin
            timer_busy_q <= 1'b0;
            timer_shadow_q <= '0;
            timer_rst_evt_q <= '0;
            evt_o <= '0;
            evt_o[1] <= 1'b1;
            timer_o <= '0;
            cfg_ack_o <= 1'b0;
            cfg_rdata_o <= '0;
        end else begin
            timer_busy_q <= timer_accept;
            cfg_ack_o <= timer_accept;
            cfg_rdata_o <= 32'b0;
            if (timer_accept && cfg_we_i && cfg_addr_i[11:0] == A_TIMER_CONTROL[11:0])
                timer_rst_evt_q <= cfg_wdata_i[15:8];
            if (timer_accept && !cfg_we_i && cfg_addr_i[11:0] == A_TIMER_LOW[11:0]) begin
                cfg_rdata_o <= timer_o[31:0];
                timer_shadow_q <= timer_o[63:32];
`ifdef BUG_EVT_TIMER_OUT
                cfg_rdata_o <= timer_o[31:0];
`elsif BUG_EVT_TIMER_RD_LOW
                cfg_rdata_o <= timer_o[31:0] + 32'd1;
`elsif BUG_EVT_TIMER_RD_SHADOW
                timer_shadow_q <= 32'b0;
`endif
            end else if (timer_accept && !cfg_we_i && cfg_addr_i[11:0] == A_TIMER_HIGH[11:0])
                cfg_rdata_o <= timer_shadow_q;
`ifdef BUG_EVT_TIMER_RD_SHADOW
            if (timer_accept && !cfg_we_i && cfg_addr_i[11:0] == A_TIMER_HIGH[11:0])
                cfg_rdata_o <= 32'h1;
`endif
            if (timer_accept && cfg_we_i && cfg_addr_i[11:0] == A_TIMER_CONTROL[11:0] && cfg_wdata_i[31]) begin
`ifdef BUG_EVT_TIMER_CTRL
                timer_o <= timer_o + 64'd1;
`else
                timer_o <= '0;
`endif
            end else if (timer_rst_evt_q == 8'd1) begin
`ifdef BUG_EVT_TIMER_EVENT
                timer_o <= timer_o + 64'd1;
`else
                timer_o <= '0;
`endif
            end else
                timer_o <= timer_o + 64'd1;
`ifdef BUG_EVT_TIMER_OUT
            timer_o <= timer_o + 64'd2;
`endif
`ifdef BUG_EVT_TIMER_OUT_HOLD
            if (timer_o != 0)
                timer_o <= timer_o;
`endif
            evt_o <= '0;
            evt_o[1] <= 1'b1;
        end
    end
`else
    localparam logic [19:0] A_TIMER_CONTROL = 20'h00000;
    localparam logic [19:0] A_EVENT_GENERATE = 20'h00008;
    localparam logic [19:0] A_TRIG_LOW = 20'h000f0;
    localparam logic [19:0] A_TRIG_HIGH = 20'h000f4;
    localparam logic [19:0] A_TIMER_LOW = 20'h000f8;
    localparam logic [19:0] A_TIMER_HIGH = 20'h000fc;
    localparam logic [19:0] A_STATUS_BASE = 20'h00200;

    logic busy_q;
    logic [NUM_EVT-1:0] sticky_q;
    logic [NUM_EVT-1:0] event_d;
    logic [NUM_EVT-1:0] sticky_d;
    logic [63:0] trig_q;
    logic [63:0] trig_d;
    logic [7:0] rst_evt_q;
    logic [31:0] shadow_q;
    logic [31:0] shadow_d;
    logic [7:0] rst_evt_d;
    logic [31:0] read_d;
    logic accept;
    logic clear_valid;
    logic [NUM_EVT-1:0] clear_mask;
    logic timer_clear;
    logic event_timer;
    logic [63:0] timer_d;
`ifdef BUG_CFG_ACK_RESET
    logic bug_reset_q;
`endif

    assign accept = rst_n && cfg_req_i && !busy_q && !cfg_ack_o &&
        (cfg_addr_i[11:0] <= 12'hffc) && (cfg_addr_i[1:0] == 0)
`ifdef BUG_EVT_REG_BASE
        && (!cfg_we_i || cfg_addr_i[19:12] == 0)
`endif
`ifdef BUG_CFG_ONCE
        || (rst_n && cfg_req_i && cfg_ack_o)
`endif
        ;

    always_comb begin
        event_d = src_i;
        clear_mask = '0;
        trig_d = trig_q;
        rst_evt_d = rst_evt_q;
        shadow_d = shadow_q;
        event_d[0] = 1'b0;
        event_d[1] = 1'b1;
        event_d[3] = 1'b0;
        event_d[4] = (trig_q != 0) && (timer_o == trig_q);
        for (int k = 0; k < 4; k++) begin
            if (USER_BASE + k < NUM_EVT)
                event_d[USER_BASE + k] = accept && cfg_we_i &&
                    cfg_addr_i[11:0] == A_EVENT_GENERATE[11:0] &&
                    cfg_wdata_i[7:0] == 8'(USER_BASE + k);
        end

        clear_valid = accept && cfg_we_i &&
            cfg_addr_i[11:0] >= 12'h200 && cfg_addr_i[11:0] < 12'h218;
        if (clear_valid) begin
            for (int b = 0; b < 32; b++) begin
                if (32 * ((int'(cfg_addr_i[11:0]) - 32'h200) >> 2) + b < NUM_EVT)
                    clear_mask[32 * ((int'(cfg_addr_i[11:0]) - 32'h200) >> 2) + b] =
                        cfg_wdata_i[b];
            end
        end
        sticky_d = evt_o | (sticky_q & ~clear_mask);

        timer_clear = accept && cfg_we_i && cfg_addr_i[11:0] == A_TIMER_CONTROL[11:0] &&
            cfg_wdata_i[31];
        event_timer = (rst_evt_q != 0) && (int'(rst_evt_q) < NUM_EVT) &&
            evt_o[rst_evt_q[6:0]];
        timer_d = timer_o + 64'd1;
        if (!rst_n || timer_clear || event_timer)
            timer_d = 64'b0;

        read_d = 32'b0;
        if (accept && !cfg_we_i) begin
            if (cfg_addr_i[11:0] == A_TIMER_CONTROL[11:0])
                read_d = {16'b0, rst_evt_q, 8'b0};
            else if (cfg_addr_i[11:0] == A_TRIG_LOW[11:0])
                read_d = trig_q[31:0];
            else if (cfg_addr_i[11:0] == A_TRIG_HIGH[11:0])
                read_d = trig_q[63:32];
            else if (cfg_addr_i[11:0] == A_TIMER_LOW[11:0])
                read_d = timer_o[31:0];
            else if (cfg_addr_i[11:0] == A_TIMER_HIGH[11:0])
                read_d = shadow_q;
            else if (cfg_addr_i[11:0] >= A_STATUS_BASE[11:0] &&
                     cfg_addr_i[11:0] < A_STATUS_BASE[11:0] + 12'h18) begin
                for (int b = 0; b < 32; b++) begin
                    if (32 * ((int'(cfg_addr_i[11:0]) - 32'h200) >> 2) + b < NUM_EVT)
                        read_d[b] = sticky_q[32 * ((int'(cfg_addr_i[11:0]) - 32'h200) >> 2) + b];
                end
            end
        end
`ifdef BUG_EVT_STATUS_CLEAR
        if (accept && !cfg_we_i && cfg_addr_i[11:0] >= A_STATUS_BASE[11:0] &&
            cfg_addr_i[11:0] < A_STATUS_BASE[11:0] + 12'h18)
            read_d[0] = ~read_d[0];
`elsif BUG_EVT_STATUS_EVENT
        if (accept && !cfg_we_i && cfg_addr_i[11:0] >= A_STATUS_BASE[11:0] &&
            cfg_addr_i[11:0] < A_STATUS_BASE[11:0] + 12'h18)
            read_d[0] = ~read_d[0];
`endif
`ifdef BUG_EVT_REG_CTRL_READ
        if (accept && !cfg_we_i && cfg_addr_i[11:0] == A_TIMER_CONTROL[11:0] &&
            rst_evt_q[7])
            read_d[15] = 1'b0;
`endif
`ifdef BUG_EVT_REG_BASE
        if (accept && !cfg_we_i && cfg_addr_i[19:12] != 0)
            read_d = 32'h1;
`endif
        if (accept && cfg_we_i && cfg_addr_i[11:0] == A_TIMER_CONTROL[11:0])
            rst_evt_d = cfg_wdata_i[15:8];
        if (accept && cfg_we_i && cfg_addr_i[11:0] == A_TRIG_LOW[11:0])
            trig_d[31:0] = cfg_wdata_i;
        if (accept && cfg_we_i && cfg_addr_i[11:0] == A_TRIG_HIGH[11:0])
            trig_d[63:32] = cfg_wdata_i;
        if (accept && !cfg_we_i && cfg_addr_i[11:0] == A_TIMER_LOW[11:0])
            shadow_d = timer_o[63:32];

`ifdef BUG_EVT_OUT_SRC
        event_d[9] = ~src_i[9];
`elsif BUG_EVT_OUT_FIXED
        event_d[4] = 1'b0;
`endif
`ifdef BUG_EVT_GEN_BAD
        if (accept && cfg_we_i && cfg_addr_i[11:0] == A_EVENT_GENERATE[11:0] &&
            cfg_wdata_i[7:0] == USER_BASE)
            event_d[USER_BASE] = 1'b0;
`elsif BUG_EVT_GEN_RESERVED
        if (accept && cfg_we_i && cfg_addr_i[11:0] == A_EVENT_GENERATE[11:0] &&
            cfg_wdata_i[7:0] == USER_BASE + 1)
            event_d[USER_BASE + 1] = 1'b0;
`endif
`ifdef BUG_EVT_STATUS_CLEAR
        if (clear_valid)
            sticky_d = sticky_q & ~clear_mask;
`endif
`ifdef BUG_EVT_STATUS_EVENT
        if (rst_n)
            sticky_d = sticky_q & ~clear_mask;
`endif
`ifdef BUG_EVT_TIMER_CTRL
        if (timer_clear)
            timer_d = timer_o + 64'd1;
`elsif BUG_EVT_TIMER_EVENT
        if (event_timer)
            timer_d = timer_o + 64'd1;
`endif
`ifdef BUG_EVT_TIMER_RD_LOW
        if (accept && !cfg_we_i && cfg_addr_i[11:0] == A_TIMER_LOW[11:0])
            read_d = timer_o[31:0] + 32'd1;
`elsif BUG_EVT_TIMER_RD_SHADOW
        if (accept && !cfg_we_i && cfg_addr_i[11:0] == A_TIMER_LOW[11:0])
            shadow_d = 32'b0;
`endif
`ifdef BUG_EVT_REG_WRITE
        if (accept && cfg_we_i && cfg_addr_i[11:0] == A_TRIG_LOW[11:0])
            trig_d[31:0] = cfg_wdata_i ^ 32'h1;
`endif
`ifdef BUG_EVT_REG_RAZ
        if (accept && !cfg_we_i && cfg_addr_i[11:0] == 12'h100)
            read_d = 32'h1;
`endif
`ifdef BUG_EVT_STATUS_RD_SAME
        if (accept && !cfg_we_i && cfg_addr_i[11:0] >= A_STATUS_BASE[11:0] &&
            cfg_addr_i[11:0] < A_STATUS_BASE[11:0] + 12'h18) begin
            for (int b = 0; b < 32; b++) begin
                if (32 * ((cfg_addr_i[11:0] - A_STATUS_BASE[11:0]) >> 2) + b < NUM_EVT)
                    read_d[b] = sticky_q[32 * ((cfg_addr_i[11:0] - A_STATUS_BASE[11:0]) >> 2) + b] |
                        event_d[32 * ((cfg_addr_i[11:0] - A_STATUS_BASE[11:0]) >> 2) + b];
            end
        end
`elsif BUG_EVT_STATUS_RD_INDEX
        if (accept && !cfg_we_i && cfg_addr_i[11:0] >= A_STATUS_BASE[11:0] &&
            cfg_addr_i[11:0] < A_STATUS_BASE[11:0] + 12'h18)
            read_d[0] = sticky_q[1];
`endif
    end

    always @(posedge clk) begin
        if (!rst_n) begin
            busy_q <= 1'b0;
            sticky_q <= '0;
            trig_q <= '0;
            rst_evt_q <= '0;
            shadow_q <= '0;
            evt_o <= '0;
            evt_o[1] <= 1'b1;
            timer_o <= '0;
            cfg_ack_o <= 1'b0;
            cfg_rdata_o <= '0;
`ifdef BUG_CFG_ACK_RESET
            bug_reset_q <= 1'b1;
`endif
        end else begin
            busy_q <= accept;
            sticky_q <= sticky_d;
            trig_q <= trig_d;
            rst_evt_q <= rst_evt_d;
            shadow_q <= shadow_d;
            evt_o <= event_d;
            timer_o <= timer_d;
            cfg_ack_o <= accept;
            cfg_rdata_o <= (!cfg_we_i && accept) ? read_d : 32'b0;
`ifdef BUG_CFG_ACK_RESET
            bug_reset_q <= 1'b0;
`endif
`ifdef BUG_EVT_TIMER_OUT
            timer_o <= timer_d + 64'd1;
`elsif BUG_EVT_TIMER_OUT_HOLD
            if (timer_o != 0)
                timer_o <= timer_o;
`endif
`ifdef BUG_CFG_ACK
            if (accept && cfg_addr_i[11:0] == 12'h100)
                cfg_ack_o <= 1'b0;
`endif
`ifdef BUG_CFG_ACK_IDLE
            if (!cfg_req_i)
                cfg_ack_o <= 1'b1;
`endif
`ifdef BUG_CFG_ACK_RESET
            if (bug_reset_q)
                cfg_ack_o <= 1'b1;
`endif
`ifdef BUG_CFG_RDATA
            if (cfg_ack_o && cfg_we_i)
                cfg_rdata_o <= 32'h1;
`elsif BUG_CFG_RDATA_NEXT
            if (cfg_ack_o)
                cfg_rdata_o <= 32'h1;
`endif
`ifdef BUG_CFG_ONCE
            if (cfg_ack_o)
                cfg_ack_o <= 1'b1;
`endif
        end
    end
`endif
endmodule
/* verilator lint_on UNUSEDSIGNAL */
