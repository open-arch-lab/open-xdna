module oxd_perf #(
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
`ifdef OXD_PERF_FAULT_BANK
    logic [4:0] fault;
    initial if (!$value$plusargs("fault=%d", fault)) fault = 0;
`else
    localparam int fault = 0;
`endif
    logic [31:0] cnt_q [0:3];
    logic [31:0] cmp_q [0:3];
    logic [SEL_W-1:0] start_q [0:3];
    logic [SEL_W-1:0] stop_q [0:3];
    logic [SEL_W-1:0] clr_q [0:3];
    logic [NUM_CNT-1:0] run_q;
    logic [NUM_CNT-1:0] match_q;
    logic ack_q;
    logic pending_q;
    logic read_q;
    logic [31:0] read_data_q;
    logic fault9_seen_q;
    logic fault17_seen_q;
    logic last_counter_valid_q;
    logic [19:0] last_counter_addr_q;
    logic [31:0] last_counter_data_q;
    logic violation_q;
    logic [19:0] saved_addr_q;
    logic saved_we_q;
    logic [31:0] saved_data_q;

    function automatic logic [SEL_W-1:0] event_sel(input logic [31:0] d, input logic [4:0] lo);
        event_sel = d[lo +: SEL_W];
    endfunction
    function automatic logic event_bit(input logic [NUM_EVT-1:0] e, input logic [SEL_W-1:0] s);
        int unsigned index;
        index = int'(s);
        event_bit = (index < NUM_EVT) ? e[index] : 1'b0;
    endfunction
    function automatic logic valid_addr(input logic [7:0] a);
        valid_addr = a == 0 || a == 4 || a == 8 ||
                     (a >= 8'h20 && a <= 8'h2c && a[1:0] == 0) ||
                     (a >= 8'h80 && a <= 8'h8c && a[1:0] == 0);
    endfunction
    function automatic logic [31:0] read_reg(input logic [7:0] a);
        read_reg = 0;
        if (a == 0) begin
            read_reg = {25'b0, start_q[0]} | ({25'b0, stop_q[0]} << 8);
            if (NUM_CNT > 1)
                read_reg |= ({25'b0, start_q[1]} << 16) | ({25'b0, stop_q[1]} << 24);
        end else if (a == 4 && NUM_CNT > 2) begin
            read_reg = {25'b0, start_q[2]} | ({25'b0, stop_q[2]} << 8) |
                       ({25'b0, start_q[3]} << 16) | ({25'b0, stop_q[3]} << 24);
        end else if (a == 8) begin
            for (int n = 0; n < NUM_CNT; n++)
                read_reg |= ({25'b0, clr_q[n]} << (n * 8));
        end else if (a >= 8'h20 && a <= 8'h2c && a[1:0] == 0 &&
                     ((int'(a)-32)/4 < NUM_CNT)) begin
            read_reg = cnt_q[(int'(a)-32)/4];
        end else if (a >= 8'h80 && a <= 8'h8c && a[1:0] == 0 &&
                     ((int'(a)-128)/4 < NUM_CNT)) begin
            read_reg = cmp_q[(int'(a)-128)/4];
        end
    endfunction

    always_comb begin
        cfg_ack_o = violation_q ? ~ack_q : ack_q;
        // Fault 9 acknowledges exactly the first reset beat.
        if (fault == 9 && !rst_n && fault9_seen_q !== 1'b1)
            cfg_ack_o = 1'b1;
        match_o = violation_q ? ~match_q : match_q;
        // Fault 10 makes a write response carry read data.
        if (ack_q && (read_q || fault == 10))
            cfg_rdata_o = read_data_q;
        // Fault 17 makes one post-reset no-ack beat carry nonzero data.
        else if (fault == 17 && fault17_seen_q && !ack_q)
            cfg_rdata_o = ~read_data_q;
        else
            cfg_rdata_o = 0;
        if (violation_q)
            cfg_rdata_o = ~cfg_rdata_o;
    end
    always_ff @(posedge clk) begin
        logic accepted;
        logic ctrl_write;
        logic counter_write;
        logic cmp_write;
        logic [31:0] old_count;
        logic [31:0] next_count;
        logic violation_now;
        int unsigned offset;
        if (!rst_n) begin
            match_q <= '0;
            for (int n = 0; n < NUM_CNT; n++) begin
                // Fault 16 retains a nonzero counter on the first reset after a write.
                cnt_q[n] <= (fault == 16 && n == 0 && cnt_q[n] != 0) ? cnt_q[n] : 0;
                cmp_q[n] <= 0;
                start_q[n] <= 0;
                stop_q[n] <= 0;
                clr_q[n] <= 0;
            end
            run_q <= '0;
            ack_q <= 0;
            pending_q <= 0;
            read_q <= 0;
            read_data_q <= 0;
            fault9_seen_q <= (fault == 9);
            fault17_seen_q <= 0;
            last_counter_valid_q <= 0;
            last_counter_addr_q <= 0;
            last_counter_data_q <= 0;
            violation_q <= 0;
            saved_addr_q <= 0;
            saved_we_q <= 0;
            saved_data_q <= 0;
        end else begin
            if (fault == 9)
                fault9_seen_q <= 0;
            offset = int'(cfg_addr_i[7:0]);
            violation_now = evt_i[0] || (cfg_req_i && cfg_addr_i[1:0] != 0) ||
                            (pending_q && (!cfg_req_i || cfg_we_i != saved_we_q ||
                             cfg_addr_i != saved_addr_q || cfg_wdata_i != saved_data_q));
            if (violation_now)
                violation_q <= 1;
            accepted = cfg_req_i && !pending_q && !ack_q;
            if (accepted) begin
                saved_addr_q <= cfg_addr_i;
                saved_we_q <= cfg_we_i;
                saved_data_q <= cfg_wdata_i;
            end
            ctrl_write = accepted && cfg_we_i && (cfg_addr_i[7:0] inside {8'h00,8'h04,8'h08});
            counter_write = accepted && cfg_we_i && cfg_addr_i[7:0] >= 8'h20 &&
                            cfg_addr_i[7:0] <= 8'h2c && cfg_addr_i[1:0] == 0 &&
                            ((offset-32)/4 < NUM_CNT);
            cmp_write = accepted && cfg_we_i && cfg_addr_i[7:0] >= 8'h80 &&
                        cfg_addr_i[7:0] <= 8'h8c && cfg_addr_i[1:0] == 0 &&
                        ((offset-128)/4 < NUM_CNT);
            match_q <= '0;
            for (int n = 0; n < NUM_CNT; n++) begin
                old_count = cnt_q[n];
                next_count = old_count + 1'b1;
                // Fault 13 loses a counter write when its clear event is simultaneous.
                if (counter_write && ((offset-32)/4 == n) &&
                    !(fault == 13 && n == 0 && event_bit(evt_i, clr_q[n]))) begin
                    // Fault 20 changes only a duplicate access on the beat after its response.
                    if (fault == 20 && last_counter_valid_q &&
                        cfg_addr_i == last_counter_addr_q &&
                        cfg_wdata_i == last_counter_data_q)
                        cnt_q[n] <= cfg_wdata_i + 1'b1;
                    else
                        cnt_q[n] <= (fault == 6 && n == 0 && cfg_wdata_i == 9) ?
                                    cfg_wdata_i + 1'b1 : cfg_wdata_i;
                end
                else if (event_bit(evt_i, clr_q[n])) begin
                    // Fault 4 lets clear at count five increment instead.
                    if (fault == 4 && n == 0 && old_count == 5)
                        cnt_q[n] <= next_count;
                    else
                        cnt_q[n] <= 0;
                    if (fault == 4 && n == 0 && old_count == 5) match_q[n] <= 1'b1;
                end else if ((start_q[n] == stop_q[n] ?
                              event_bit(evt_i, start_q[n]) : run_q[n])) begin
                    // Fault 15 misses the first same-event increment on counter zero.
                    if (fault == 15 && n == 0 && old_count == 0 &&
                        start_q[n] == stop_q[n] && event_bit(evt_i, start_q[n]))
                        cnt_q[n] <= old_count;
                    // Fault 5 misses one increment at count nine on counter one.
                    else if (!(fault == 5 && n == 1 && old_count == 9))
                        cnt_q[n] <= next_count;
                    // Fault 7 suppresses a nonzero increment match on counter zero.
                    if (!(fault == 7 && n == 0 && next_count == cmp_q[n] &&
                          next_count != 0))
                        if (next_count == cmp_q[n]) match_q[n] <= 1'b1;
                end
                if (ctrl_write && ((cfg_addr_i[7:0] == 0 && n < 2) ||
                                   (cfg_addr_i[7:0] == 4 && n >= 2)))
                    run_q[n] <= 0;
                else if (start_q[n] == stop_q[n] &&
                         !(fault == 15 && n == 0 &&
                           event_bit(evt_i, start_q[n])))
                    run_q[n] <= 0;
                else if (event_bit(evt_i, stop_q[n]))
                    run_q[n] <= 0;
                // Fault 1 misses a start event while a stopped counter is at zero.
                else if (event_bit(evt_i, start_q[n]) &&
                         !(fault == 1 && n == 0 && start_q[n] != stop_q[n] &&
                           old_count == 0))
                    run_q[n] <= 1;
                // Fault 2 ignores one stop event on counter one.
                if (fault == 2 && n == 1 && event_bit(evt_i, stop_q[n]) &&
                    start_q[n] != stop_q[n])
                    run_q[n] <= 1;
                // Fault 3 keeps counter zero running during its selection write.
                if (fault == 3 && n == 0 && ctrl_write &&
                    cfg_addr_i[7:0] == 0 && run_q[n])
                    run_q[n] <= 1;
            end
            if (ctrl_write && cfg_addr_i[7:0] == 0) begin
                start_q[0] <= event_sel(cfg_wdata_i, 0);
                stop_q[0] <= event_sel(cfg_wdata_i, 8);
                if (NUM_CNT > 1) begin
                    start_q[1] <= event_sel(cfg_wdata_i, 16);
                    stop_q[1] <= event_sel(cfg_wdata_i, 24);
                end
            end else if (ctrl_write && cfg_addr_i[7:0] == 4 && NUM_CNT > 2) begin
                start_q[2] <= event_sel(cfg_wdata_i, 0);
                stop_q[2] <= event_sel(cfg_wdata_i, 8);
                start_q[3] <= event_sel(cfg_wdata_i, 16);
                stop_q[3] <= event_sel(cfg_wdata_i, 24);
            end else if (ctrl_write && cfg_addr_i[7:0] == 8) begin
                for (int n = 0; n < NUM_CNT; n++) clr_q[n] <= event_sel(cfg_wdata_i, 5'(n * 8));
            end
            if (cmp_write) cmp_q[(offset-128)/4] <= cfg_wdata_i;
            if (counter_write) begin
                last_counter_valid_q <= 1;
                last_counter_addr_q <= cfg_addr_i;
                last_counter_data_q <= cfg_wdata_i;
            end
            // Fault 6 increments a counter write of value nine on counter zero.
            // Fault 12 writes an unimplemented counter register for NUM_CNT=2.
            if (fault == 12 && NUM_CNT == 2 && accepted && cfg_we_i &&
                cfg_addr_i[7:0] == 8'h0c)
                cnt_q[0] <= cfg_wdata_i ^ 32'h1;
            // Fault 14 creates a match on a compare write instead of an increment.
            if (fault == 14 && cmp_write && cfg_addr_i[7:0] < 8'h84 &&
                cfg_wdata_i == cnt_q[(offset-128)/4])
                match_q[(offset-128)/4] <= 1'b1;
            // Fault 18 incorrectly clears a running counter on CONTROL2 writes.
            if (fault == 18 && ctrl_write && cfg_addr_i[7:0] == 8)
                run_q[0] <= 0;
            if (accepted && !cfg_we_i) begin
                read_data_q <= read_reg(cfg_addr_i[7:0]);
                // Fault 11 returns a complemented value for counter-one reads.
                if (fault == 11 && cfg_addr_i[7:0] == 8'h24)
                    read_data_q <= ~cnt_q[1];
                // Fault 19 returns nonzero data for an unimplemented read for NUM_CNT=2.
                if (fault == 19 && NUM_CNT == 2 && cfg_addr_i[7:0] == 8'h0c)
                    read_data_q <= 32'h1;
            end
            // Fault 21 corrupts an all-ones compare write for counter zero.
            if (fault == 21 && cmp_write && cfg_addr_i[7:0] == 8'h80 &&
                cfg_wdata_i == 32'hffffffff)
                cmp_q[0] <= 32'h0;
            // Fault 10 returns nonzero data on a write acknowledgement.
            if (accepted && cfg_we_i && fault == 10 && cfg_addr_i[7:0] == 8)
                read_data_q <= 32'hffffffff;
        // Fault 17 emits nonzero data on the second idle beat after reset.
        if (fault == 17 && !ack_q && !fault17_seen_q)
            read_data_q <= ~read_data_q;
            if (fault == 8 && accepted && cfg_we_i && cfg_addr_i[7:0] == 8)
                ack_q <= 0;
            else
                ack_q <= accepted;
            pending_q <= accepted;
            read_q <= accepted && !cfg_we_i;
            if (pending_q) begin pending_q <= 0; read_q <= 0; end
            if (fault == 17 && !ack_q && !fault17_seen_q)
                fault17_seen_q <= 1;
        end
    end
endmodule
