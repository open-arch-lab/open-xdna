// No hierarchy below the port list is visible to the checker.
module ct_lock_checks import oxd_pkg::*; (
    input logic clk, rst_n,
    input oxd_lock_req_t [7:0] lk_req_i,
    input logic [7:0] lk_gnt_o, lk_pend_o,
    input logic cfg_req_i, cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o,
    input logic lk_err_o
);
    logic defined = 0;
    logic sampled = 0;
    logic live_q, cfg_hold_q, ack_q, wr_q, cfg_q;
    logic [19:0] addr_q;
    logic [31:0] wdata_q;
    oxd_lock_req_t [7:0] prev;
    logic [7:0] req, req_q, hold_ok, op_ok, neg64_q;
    logic addr_ok, cfg_ok;
    wire [49:0] outputs = {lk_gnt_o, lk_pend_o, cfg_ack_o, cfg_rdata_o, lk_err_o};

    always_comb begin
        for (int p = 0; p < 8; p++) begin
            req[p] = lk_req_i[p].req;
            req_q[p] = live_q && prev[p].req;
            hold_ok[p] = !rst_n || !req[p] || !req_q[p] || !sampled || lk_req_i[p] == prev[p];
            op_ok[p] = !rst_n || !req[p] || lk_req_i[p].op inside {OXD_LOCK_ACQ, OXD_LOCK_REL};
            neg64_q[p] = req_q[p] && prev[p].op == OXD_LOCK_ACQ && prev[p].val == 7'h40;
        end
        addr_ok = !rst_n || !cfg_req_i || (cfg_addr_i[1:0] == 0 &&
            (cfg_addr_i inside {[20'h1f000:20'h1f12f], [20'h40000:20'h43fff]}));
        cfg_ok = !rst_n || !defined || !cfg_hold_q || (cfg_req_i &&
            {cfg_we_i, cfg_addr_i, cfg_wdata_i} == {wr_q, addr_q, wdata_q});
    end

    always @(posedge clk) begin
        sampled <= 1;
        live_q <= rst_n;
        prev <= lk_req_i;
        cfg_q <= cfg_req_i;
        cfg_hold_q <= rst_n && cfg_req_i && !cfg_ack_o;
        ack_q <= cfg_ack_o;
        wr_q <= cfg_we_i;
        addr_q <= cfg_addr_i;
        wdata_q <= cfg_wdata_i;
        defined <= !rst_n || (defined && (&hold_ok) && (&op_ok) && addr_ok && cfg_ok);
`ifdef MONITOR_ENV
        LOCK_ENV_HOLD: assert (&hold_ok);
        LOCK_ENV_OP: assert (&op_ok);
        CFG_ENV_ADDR: assert (addr_ok);
        CFG_ENV_HOLD: assert (cfg_ok);
`else
        LOCK_ENV_HOLD: assume (&hold_ok);
        LOCK_ENV_OP: assume (&op_ok);
        CFG_ENV_ADDR: assume (addr_ok);
        CFG_ENV_HOLD: assume (cfg_ok);
`endif
    end

    // These safety checks need no arithmetic or model assumptions. The observed
    // ack phase, never this cycle's id, identifies an operation in the last cycle.
    logic [7:0] duplicate_id, replied;
    wire win_q = addr_q[19:14] == 6'h10;
    wire polling_q = live_q && cfg_q && !ack_q && !wr_q && win_q;
    logic [7:0] window_clash;
    always_comb begin
        for (int p = 0; p < 8; p++)
            window_clash[p] = lk_gnt_o[p] && prev[p].id == addr_q[13:10];
    end
    wire minus64_q = polling_q && addr_q[9:2] == 8'hc0;
    always_comb begin
        duplicate_id = 0;
        for (int i = 0; i < 8; i++)
            for (int j = 0; j < i; j++)
                if (lk_gnt_o[i] && lk_gnt_o[j] && prev[i].id == prev[j].id)
                    duplicate_id[i] = 1;
    end
    always @(posedge clk) begin
        replied <= (replied | lk_gnt_o) & req_q;
        if (defined) begin
            LOCK_RST: assert (live_q || outputs == '0);
            LOCK_PEND: assert (lk_pend_o == req_q);
            LOCK_CANCEL: assert ((lk_gnt_o & ~req_q) == 0);
            LOCK_ONE_OP: assert (duplicate_id == '0 &&
                !(polling_q && cfg_ack_o && cfg_rdata_o[0] && |window_clash));
            LOCK_GNT_EXCL: assert (duplicate_id == '0);
            LOCK_ACQ_NEG64: assert ((lk_gnt_o & neg64_q) == '0 &&
                (!minus64_q || (cfg_ack_o && cfg_rdata_o == '0)));
            CFG_RDATA: assert ((cfg_ack_o && !wr_q) || cfg_rdata_o == 0);
            CFG_ACK: assert (polling_q || cfg_ack_o == (cfg_hold_q && live_q));
            LOCK_ONCE: assert ((lk_gnt_o & replied & req_q) == '0);
        end
    end

`ifndef LOCAL_ONLY
    // Count elapsed unsuccessful attempts. A response due now still counts
    // when the client drops req or asserts reset on this edge.
    logic [7:0][3:0] wait_rel, fair_steps;
    logic [7:0] wait_win;
    logic [7:0] release_due;
    wire store_q = cfg_hold_q && wr_q && (addr_q & 20'hfff0f) == 20'h1f000;
    always_comb begin
        for (int p = 0; p < 8; p++)
            release_due[p] = req_q[p] && prev[p].op == OXD_LOCK_REL && !replied[p] &&
                (wait_rel[p] == 15 || (fair_steps[p] == 8 &&
                    !(store_q && addr_q[7:4] == prev[p].id)));
    end
    always @(posedge clk) begin
        for (int p = 0; p < 8; p++) begin
            if (!req_q[p] || prev[p].op != OXD_LOCK_REL || replied[p] || lk_gnt_o[p]) begin
                wait_rel[p] <= 0;
                fair_steps[p] <= 0;
            end else begin
                wait_rel[p] <= wait_rel[p] + 1'b1;
                if (!store_q || addr_q[7:4] != prev[p].id)
                    fair_steps[p] <= fair_steps[p] + 1'b1;
            end
        end
        wait_win <= polling_q && !cfg_ack_o ? {wait_win[6:0], 1'b1} : 0;
`ifdef LANE
        if (defined && release_due[`LANE])
            LOCK_REL_BOUND: assert (lk_gnt_o[`LANE]);
`else
        if (defined && |release_due)
            LOCK_REL_BOUND: assert ((release_due & ~lk_gnt_o) == '0);
`endif
        if (defined && polling_q && wait_win[7])
            LOCK_WIN_BOUND: assert (cfg_ack_o);
    end

    // Reference state. All sixteen entries participate at once. In particular
    // the shared response and error outputs can expose cross-lock corruption.
    logic [15:0][5:0] value, next_value;
    logic [15:0][3:0] first, next_first;
    logic [15:0] ovf, unf, next_ovf, next_unf;
    logic [7:0] done;
    logic [8:0] available, acq, can_run, execute;
    logic [8:0][3:0] id;
    logic [8:0][6:0] delta;
    logic [8:0][7:0] total;
    logic [15:0][8:0] candidates;
    logic [15:0] written;
    logic expected_ack, next_ack;
    logic [31:0] expected_data, next_data;
    logic [7:0] expected_gnt;
    wire visit = rst_n && cfg_req_i && !expected_ack;
    wire window = cfg_addr_i inside {[20'h40000:20'h43fff]};
    wire val_reg = (cfg_addr_i & 20'hfff0f) == 20'h1f000;
    wire hi_reg = cfg_addr_i == 20'h1f120;
    wire lo_reg = cfg_addr_i == 20'h1f128;
    wire regs = val_reg || hi_reg || lo_reg;
    wire direct = visit && cfg_we_i && val_reg;
    wire win_read = visit && !cfg_we_i && window;
    wire [3:0] index = cfg_addr_i[7:4];

    always_comb begin
        available = {win_read, req & ~done & {8{rst_n}}};
        for (int p = 0; p < 8; p++) begin
            id[p] = lk_req_i[p].id;
            acq[p] = lk_req_i[p].op == OXD_LOCK_ACQ;
            delta[p] = lk_req_i[p].val;
        end
        id[8] = cfg_addr_i[13:10];
        acq[8] = cfg_addr_i[9];
        delta[8] = cfg_addr_i[8:2];
        for (int p = 0; p < 9; p++) begin
            total[p] = {2'b0, value[id[p]]} + {delta[p][6], delta[p]};
            can_run[p] = available[p] && (!acq[p] ||
                (delta[p][6] ? $signed(total[p]) >= 0 : {1'b0, value[id[p]]} == delta[p]));
        end
    end

    always_comb begin
        execute = 0;
        next_value = value;
        next_first = first;
        next_ovf = ovf;
        next_unf = unf;
        if (visit && cfg_we_i && hi_reg) next_ovf &= ~cfg_wdata_i[15:0];
        if (visit && cfg_we_i && lo_reg) next_unf &= ~cfg_wdata_i[15:0];
        for (int n = 0; n < 16; n++) begin
            logic [3:0] head, tail, pick;
            head = 15;
            tail = 15;
            written[n] = direct && index == 4'(n);
            // Search the two ordered ranges separately. Lower indices replace
            // higher ones, then the range starting at first wins over wrap.
            for (int p = 8; p >= 0; p--) begin
                candidates[n][p] = can_run[p] && id[p] == 4'(n);
                if (candidates[n][p]) begin
                    if (p >= first[n]) head = 4'(p);
                    else tail = 4'(p);
                end
            end
            pick = head <= 8 ? head : tail;
            if (written[n]) next_value[n] = cfg_wdata_i[5:0];
            else if (pick <= 8) begin
                execute[pick] = 1;
                next_first[n] = pick == 8 ? 0 : pick + 1'b1;
                if (!acq[pick] || delta[pick][6]) next_value[n] = total[pick][5:0];
                if (!acq[pick]) begin
                    if ($signed(total[pick]) > 8'sd63) next_ovf[n] = 1;
                    if ($signed(total[pick]) < 0) next_unf[n] = 1;
                end
            end
        end
        next_ack = visit && (!can_run[8] || execute[8]);
        next_data = 0;
        if (visit && !cfg_we_i) begin
            if (val_reg) next_data[5:0] = value[index];
            if (hi_reg) next_data[15:0] = ovf;
            if (lo_reg) next_data[15:0] = unf;
            if (window) next_data[0] = execute[8];
        end
    end
    always @(posedge clk) begin
        value <= rst_n ? next_value : '0;
        first <= rst_n ? next_first : '0;
        ovf <= rst_n ? next_ovf : '0;
        unf <= rst_n ? next_unf : '0;
        done <= rst_n ? req & (done | execute[7:0]) : 0;
        expected_gnt <= execute[7:0];
        expected_ack <= next_ack;
        expected_data <= next_data;
    end

    // Delayed stimulus and persistent history for checks that require a later
    // observable consequence (e.g. a read or a contested arbitration).
    logic read_q, write_q, lookup_q, past_response;
    logic first_q, aborted, touched, stored, cleared, skipped, ignored, blocked;
    wire config_match = cfg_ack_o == expected_ack && cfg_rdata_o == expected_data;
    wire match_gnt = lk_gnt_o == expected_gnt;
    wire status_match = lk_err_o == (|ovf || |unf);
    wire match_all = match_gnt && config_match && status_match && lk_pend_o == req_q;

    always @(posedge clk) begin
        read_q <= visit && !cfg_we_i && regs;
        write_q <= direct;
        past_response <= rst_n && (past_response || expected_ack);
        lookup_q <= win_read;
        first_q <= rst_n && !live_q;
        aborted <= !rst_n ? defined && live_q && polling_q && !expected_ack : aborted;
        touched <= rst_n && (touched || |execute);
        stored <= rst_n && (stored || direct);
        cleared <= rst_n && (cleared || (visit && cfg_we_i && (hi_reg || lo_reg)));
        skipped <= rst_n && (skipped || (visit && window && cfg_we_i));
        ignored <= rst_n && (ignored || (visit && !window && !regs));
        blocked <= rst_n && (blocked || |(available & ~can_run));
        if (defined) begin
            LOCK_GNT: assert (match_gnt);
            LOCK_ERR: assert (status_match);

            // The reference is completely independent of tag.
            LOCK_TAG: assert (match_all);
            LOCK_UPDATE: assert (match_gnt && config_match && status_match);
            if (touched) LOCK_OP_RESULT: assert (match_all);
            if (live_q && (|req_q || lookup_q)) begin
                LOCK_RR: assert (match_gnt && (!lookup_q || config_match));
                LOCK_PARALLEL: assert (match_gnt && config_match && status_match);
            end
            if (write_q) LOCK_WR_PRIO: assert (match_gnt);
            if (read_q) LOCK_REG_RD: assert (config_match);
            if (stored) LOCK_REG_WR: assert (match_all);
            if (cleared) LOCK_W1C: assert (match_all);
            if (lookup_q) LOCK_WIN_RD: assert (config_match && match_gnt);
            if (skipped) LOCK_WIN_WR: assert (match_all);
            if (ignored) begin
                LOCK_RAZ_WI: assert (match_all);
                CFG_RAZ_WI: assert (match_all);
            end
            if (blocked) LOCK_ACQ_NO_BLOCK: assert (match_all);
            if (past_response) CFG_ONCE: assert (match_all && (!ack_q || !cfg_ack_o));
            if (first_q) LOCK_RST_FIRST: assert (match_all);
            if (!rst_n || aborted) LOCK_RST_MID: assert (match_all);
        end
    end
`endif
`ifdef RESET_COVER
    // Exercise arbitrary reset placement under the actual four assumptions.
    logic [4:0] tick = 0;
    always @(posedge clk) begin
        tick <= tick + 1'b1;
        power_up_free: cover (tick == 10 && !defined && rst_n);
        reset_while_busy: cover (defined && !rst_n && polling_q && !cfg_ack_o);
        reset_on_reply: cover (defined && !rst_n && cfg_ack_o && !cfg_req_i && |lk_gnt_o);
        reset_twice: cover (defined && !rst_n && !live_q);
        immediate_restart: cover (defined && !live_q && rst_n && cfg_req_i && &req);
    end
    for (genvar t = 0; t < 25; t++) begin : placement
        always @(posedge clk) begin
            at_step: cover (tick == t && !rst_n && (t == 0 || live_q));
        end
    end
`endif
endmodule

bind ct_lock ct_lock_checks contract (.*);
