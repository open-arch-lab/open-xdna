// Performance counters started, stopped and cleared by events. The behavior is
// specified in docs/spec/common/oxd_perf.md. Rule names from that document mark the
// code that implements them.
module oxd_perf import oxd_perf_pkg::*; #(
    parameter int NUM_CNT = 4,
    parameter int NUM_EVT = 128,
    parameter int SEL_W = 7
) (
    input logic clk,
    input logic rst_n,
    input logic [NUM_EVT-1:0] evt_i,
    output logic [NUM_CNT-1:0] match_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o
);
    if (NUM_CNT != 2 && NUM_CNT != 4) begin : gen_invalid_num_cnt
        $fatal(1, "NUM_CNT must be one of 2, 4");
    end
    if (NUM_EVT != 128) begin : gen_invalid_num_evt
        $fatal(1, "NUM_EVT must be one of 128");
    end
    if (SEL_W != 7) begin : gen_invalid_sel_w
        $fatal(1, "SEL_W must be one of 7");
    end

    // Where the register block keeps the fields of counter n
    localparam int unsigned CONTROL_OFFSET [4] = '{
        PERFORMANCE_CONTROL0_OFFSET, PERFORMANCE_CONTROL0_OFFSET,
        PERFORMANCE_CONTROL1_OFFSET, PERFORMANCE_CONTROL1_OFFSET
    };
    localparam int unsigned START_LSB [4] = '{
        PERFORMANCE_CONTROL0_CNT0_START_LSB, PERFORMANCE_CONTROL0_CNT1_START_LSB,
        PERFORMANCE_CONTROL1_CNT2_START_LSB, PERFORMANCE_CONTROL1_CNT3_START_LSB
    };
    localparam int unsigned STOP_LSB [4] = '{
        PERFORMANCE_CONTROL0_CNT0_STOP_LSB, PERFORMANCE_CONTROL0_CNT1_STOP_LSB,
        PERFORMANCE_CONTROL1_CNT2_STOP_LSB, PERFORMANCE_CONTROL1_CNT3_STOP_LSB
    };
    localparam int unsigned CLR_LSB [4] = '{
        PERFORMANCE_CONTROL2_CNT0_RESET_LSB, PERFORMANCE_CONTROL2_CNT1_RESET_LSB,
        PERFORMANCE_CONTROL2_CNT2_RESET_LSB, PERFORMANCE_CONTROL2_CNT3_RESET_LSB
    };

    // Unused selections, if NUM_EVT is not a power of two, read as an inactive event.
    logic [2**SEL_W-1:0] evt;
    assign evt = (2**SEL_W)'(evt_i);

    // Selection in two one-hot stages, which takes less area than a multiplexer tree
    localparam int unsigned COL_W = 3;
    localparam int unsigned ROW_W = SEL_W - COL_W;

    function automatic logic pick_event(
        input logic [2**SEL_W-1:0] events,
        input logic [SEL_W-1:0]    sel
    );
        logic [2**COL_W-1:0] col;
        logic [2**ROW_W-1:0] row;
        for (int unsigned c = 0; c < 2**COL_W; c++)
            col[c] = sel[COL_W-1:0] == COL_W'(c);
        for (int unsigned r = 0; r < 2**ROW_W; r++)
            row[r] = sel[SEL_W-1:COL_W] == ROW_W'(r)
                     && (events[r * 2**COL_W +: 2**COL_W] & col) != '0;
        return row != '0;
    endfunction

    // PERF_REG. Every access is acknowledged in the next cycle. The request seen during
    // the acknowledge belongs to the finished access (CFG_ONCE).
    logic               cfg_active, cfg_rd, cfg_wr;
    logic [7:0]         offset;
    logic               cfg_ack_q;
    logic [31:0]        cfg_rdata_q, cfg_rdata_d;
    logic [NUM_CNT-1:0] match_q, match_d;

    assign cfg_active = cfg_req_i && !cfg_ack_q;
    assign cfg_rd     = cfg_active && !cfg_we_i;
    assign cfg_wr     = cfg_active && cfg_we_i;
    assign offset     = cfg_addr_i[7:0];

    // The part of the addressed register that belongs to counter n, 0 if there is none
    logic [NUM_CNT-1:0][31:0] reg_part;

    for (genvar n = 0; n < NUM_CNT; n++) begin : gen_cnt
        // State of the specification
        logic [31:0]      cnt_q, cnt_d, cmp_q;
        logic [SEL_W-1:0] start_q, stop_q, clr_q;
        logic             run_q, run_d;

        logic at_control, at_clr, at_cnt, at_cmp;

        assign at_control = offset == 8'(CONTROL_OFFSET[n]);
        assign at_clr     = offset == 8'(PERFORMANCE_CONTROL2_OFFSET);
        assign at_cnt     = offset == 8'(PERFORMANCE_COUNTERN_OFFSET
                                         + n * PERFORMANCE_COUNTERN_STRIDE);
        assign at_cmp     = offset == 8'(PERFORMANCE_COUNTERN_EVENT_VALUE_OFFSET
                                         + n * PERFORMANCE_COUNTERN_EVENT_VALUE_STRIDE);

        logic evt_start, evt_stop, evt_clr;

        assign evt_start = pick_event(evt, start_q);
        assign evt_stop  = pick_event(evt, stop_q);
        assign evt_clr   = pick_event(evt, clr_q);

        logic same_evt;

        assign same_evt = start_q == stop_q;

        // PERF_RUN
        always_comb begin
            if ((cfg_wr && at_control) || same_evt || evt_stop)
                run_d = 1'b0;
            else if (evt_start)
                run_d = 1'b1;
            else
                run_d = run_q;
        end

        // PERF_INC
        logic        inc;
        logic [31:0] cnt_sum;

        assign inc     = same_evt ? evt_start : run_q;
        assign cnt_sum = cnt_q + 32'(inc);

        // PERF_COUNT, PERF_MATCH: only an increment can produce a match.
        always_comb begin
            match_d[n] = 1'b0;
            if (cfg_wr && at_cnt) begin
                cnt_d = cfg_wdata_i;
            end else if (evt_clr) begin
                cnt_d = '0;
            end else begin
                cnt_d      = cnt_sum;
                match_d[n] = inc && cnt_sum == cmp_q;
            end
        end

        always_ff @(posedge clk) begin
            if (!rst_n) begin
                cnt_q   <= '0;
                cmp_q   <= '0;
                start_q <= '0;
                stop_q  <= '0;
                clr_q   <= '0;
                run_q   <= 1'b0;
            end else begin
                cnt_q <= cnt_d;
                run_q <= run_d;
                if (cfg_wr && at_cmp)
                    cmp_q <= cfg_wdata_i;
                if (cfg_wr && at_control) begin
                    start_q <= cfg_wdata_i[START_LSB[n]+:SEL_W];
                    stop_q  <= cfg_wdata_i[STOP_LSB[n]+:SEL_W];
                end
                if (cfg_wr && at_clr)
                    clr_q <= cfg_wdata_i[CLR_LSB[n]+:SEL_W];
            end
        end

        always_comb begin
            reg_part[n] = '0;
            if (at_control) begin
                reg_part[n][START_LSB[n]+:SEL_W] = start_q;
                reg_part[n][STOP_LSB[n]+:SEL_W]  = stop_q;
            end
            if (at_clr)
                reg_part[n][CLR_LSB[n]+:SEL_W] = clr_q;
            if (at_cnt)
                reg_part[n] = cnt_q;
            if (at_cmp)
                reg_part[n] = cmp_q;
        end
    end

    // CFG_RDATA. An offset that no counter implements reads 0 (CFG_RAZ_WI).
    always_comb begin
        cfg_rdata_d = '0;
        if (cfg_rd) begin
            for (int unsigned n = 0; n < NUM_CNT; n++)
                cfg_rdata_d |= reg_part[n];
        end
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            match_q     <= '0;
            cfg_ack_q   <= 1'b0;
            cfg_rdata_q <= '0;
        end else begin
            match_q     <= match_d;
            cfg_ack_q   <= cfg_active;
            cfg_rdata_q <= cfg_rdata_d;
        end
    end

    // PERF_NO_LOOP
    assign match_o     = match_q;
    assign cfg_ack_o   = cfg_ack_q;
    assign cfg_rdata_o = cfg_rdata_q;

    // Only the low 8 bits of the address are decoded.
    logic unused_addr;
    assign unused_addr = ^cfg_addr_i[19:8];
endmodule
