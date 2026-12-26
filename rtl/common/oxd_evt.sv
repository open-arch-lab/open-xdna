// Event status registers, a 64-bit timer and events triggered by software. The behavior
// is specified in docs/spec/common/oxd_evt.md. Rule names from that document mark the
// code that implements them.
module oxd_evt import oxd_evt_pkg::*; #(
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
    if (NUM_EVT != 128) begin : gen_invalid_num_evt
        $fatal(1, "NUM_EVT must be one of 128");
    end
    if (USER_BASE != 124) begin : gen_invalid_user_base
        $fatal(1, "USER_BASE must be one of 124");
    end

    // Events generated here, besides the software events
    localparam int unsigned NO_EVENT    = 0;
    localparam int unsigned TRUE_EVENT  = 1;
    localparam int unsigned SYNC_EVENT  = 3;
    localparam int unsigned TIMER_EVENT = 4;
    localparam int unsigned NUM_USER    = 4;

    // Width of an event number in the registers
    localparam int unsigned ID_W = 8;
    // Words of the status registers that are implemented
    localparam int unsigned NUM_WORD = NUM_EVT / 32;

    // State of the specification
    logic [63:0]        timer_q, timer_d;
    logic [63:0]        trig_q;
    logic [ID_W-1:0]    rst_evt_q;
    logic [NUM_EVT-1:0] sticky_q, sticky_d;

    logic [NUM_EVT-1:0] evt_q, evt_d;
    logic [31:0]        timer_high_q;
    logic               cfg_ack_q;
    logic [31:0]        cfg_rdata_q, cfg_rdata_d;

    // EVT_REG. Every access is acknowledged in the next cycle. The request seen during
    // the acknowledge belongs to the finished access (CFG_ONCE).
    logic        cfg_active, cfg_rd, cfg_wr;
    logic [11:0] offset;

    assign cfg_active = cfg_req_i && !cfg_ack_q;
    assign cfg_rd     = cfg_active && !cfg_we_i;
    assign cfg_wr     = cfg_active && cfg_we_i;
    assign offset     = cfg_addr_i[11:0];

    logic                at_control, at_generate, at_trig_low, at_trig_high;
    logic                at_timer_low, at_timer_high;
    logic [NUM_WORD-1:0] at_status;

    assign at_control    = offset == 12'(TIMER_CONTROL_OFFSET);
    assign at_generate   = offset == 12'(EVENT_GENERATE_OFFSET);
    assign at_trig_low   = offset == 12'(TIMER_TRIG_EVENT_LOW_VALUE_OFFSET);
    assign at_trig_high  = offset == 12'(TIMER_TRIG_EVENT_HIGH_VALUE_OFFSET);
    assign at_timer_low  = offset == 12'(TIMER_LOW_OFFSET);
    assign at_timer_high = offset == 12'(TIMER_HIGH_OFFSET);

    for (genvar w = 0; w < NUM_WORD; w++) begin : gen_at_status
        assign at_status[w] = offset == 12'(EVENT_STATUS_N_OFFSET + w * EVENT_STATUS_N_STRIDE);
    end

    // EVT_OUT, EVT_GEN
    logic [ID_W-1:0] user_evt;

    assign user_evt = cfg_wdata_i[EVENT_GENERATE_EVENT_MSB:EVENT_GENERATE_EVENT_LSB];

    always_comb begin
        evt_d              = src_i;
        evt_d[NO_EVENT]    = 1'b0;
        evt_d[TRUE_EVENT]  = 1'b1;
        evt_d[SYNC_EVENT]  = 1'b0;
        evt_d[TIMER_EVENT] = timer_q == trig_q && trig_q != '0;
        for (int unsigned u = 0; u < NUM_USER; u++)
            evt_d[USER_BASE + u] = cfg_wr && at_generate && user_evt == ID_W'(USER_BASE + u);
    end

    // EVT_STATUS. The two events that never occur need no register.
    always_comb begin
        sticky_d = sticky_q;
        for (int unsigned w = 0; w < NUM_WORD; w++) begin
            if (cfg_wr && at_status[w])
                sticky_d[w*32+:32] = sticky_q[w*32+:32] & ~cfg_wdata_i;
        end
        sticky_d |= evt_q;
        sticky_d[NO_EVENT]   = 1'b0;
        sticky_d[SYNC_EVENT] = 1'b0;
    end

    // Selection in two one-hot stages, which takes less area than a multiplexer tree
    localparam int unsigned COL_W = 3;
    localparam int unsigned ROW_W = ID_W - COL_W;

    function automatic logic pick_event(
        input logic [2**ID_W-1:0] events,
        input logic [ID_W-1:0]    sel
    );
        logic [2**COL_W-1:0] col;
        logic [2**ROW_W-1:0] row;
        for (int unsigned c = 0; c < 2**COL_W; c++)
            col[c] = sel[COL_W-1:0] == COL_W'(c);
        for (int unsigned r = 0; r < 2**ROW_W; r++)
            row[r] = sel[ID_W-1:COL_W] == ROW_W'(r)
                     && (events[r * 2**COL_W +: 2**COL_W] & col) != '0;
        return row != '0;
    endfunction

    // EVT_TIMER. The selection never finds event 0 or an event from NUM_EVT on, because
    // these read as inactive.
    logic timer_clear;

    assign timer_clear = (cfg_wr && at_control && cfg_wdata_i[TIMER_CONTROL_RESET_LSB])
                         || pick_event((2**ID_W)'(evt_q), rst_evt_q);
    assign timer_d     = timer_clear ? '0 : timer_q + 64'd1;

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            timer_q      <= '0;
            timer_high_q <= '0;
            trig_q       <= '0;
            rst_evt_q    <= '0;
            sticky_q     <= '0;
            evt_q        <= NUM_EVT'(1) << TRUE_EVENT;
        end else begin
            timer_q  <= timer_d;
            sticky_q <= sticky_d;
            evt_q    <= evt_d;
            if (cfg_wr && at_control)
                rst_evt_q <= cfg_wdata_i[TIMER_CONTROL_RESET_EVENT_MSB
                                         :TIMER_CONTROL_RESET_EVENT_LSB];
            if (cfg_wr && at_trig_low)
                trig_q[31:0] <= cfg_wdata_i;
            if (cfg_wr && at_trig_high)
                trig_q[63:32] <= cfg_wdata_i;
            // EVT_TIMER_RD: the high half belongs to the low half that is being read
            if (cfg_rd && at_timer_low)
                timer_high_q <= timer_q[63:32];
        end
    end

    // CFG_RDATA, EVT_STATUS_RD. Whatever is not assigned here reads 0 (CFG_RAZ_WI).
    always_comb begin
        cfg_rdata_d = '0;
        if (cfg_rd) begin
            if (at_control)
                cfg_rdata_d[TIMER_CONTROL_RESET_EVENT_MSB:TIMER_CONTROL_RESET_EVENT_LSB]
                    = rst_evt_q;
            if (at_trig_low)
                cfg_rdata_d = trig_q[31:0];
            if (at_trig_high)
                cfg_rdata_d = trig_q[63:32];
            if (at_timer_low)
                cfg_rdata_d = timer_q[31:0];
            if (at_timer_high)
                cfg_rdata_d = timer_high_q;
            for (int unsigned w = 0; w < NUM_WORD; w++) begin
                if (at_status[w])
                    cfg_rdata_d = sticky_q[w*32+:32];
            end
        end
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            cfg_ack_q   <= 1'b0;
            cfg_rdata_q <= '0;
        end else begin
            cfg_ack_q   <= cfg_active;
            cfg_rdata_q <= cfg_rdata_d;
        end
    end

    // EVT_TIMER_OUT
    assign timer_o     = timer_q;
    assign evt_o       = evt_q;
    assign cfg_ack_o   = cfg_ack_q;
    assign cfg_rdata_o = cfg_rdata_q;

    // Only the low 12 bits of the address are decoded.
    logic unused_addr;
    assign unused_addr = ^cfg_addr_i[19:12];
endmodule
