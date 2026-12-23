// Disposable exercise target. Keep all checker state and code outside this file.
module ct_lock import oxd_pkg::*; (
    input logic clk,
    input logic rst_n,
    input oxd_lock_req_t [7:0] lk_req_i,
    output logic [7:0] lk_gnt_o,
    output logic [7:0] lk_pend_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic lk_err_o
);
    logic unused_data;
    assign unused_data = ^cfg_wdata_i[31:16];
    logic [15:0][5:0] count, count_d;
    // Bit i is set for indices at or above the rotation point.
    logic [15:0][8:0] high, high_d;
    logic [15:0] overrun, underrun, set_hi, set_lo, clr_hi, clr_lo;
    logic [7:0] lockout, pulse, valid;
    logic [31:0] data;
    logic ack, ready, is_count, window, read_op, win, store;
    logic [8:0] active, acquire;
    logic [8:0][3:0] target;
    logic [8:0][6:0] operand;
    assign ready = cfg_req_i && !cfg_ack_o;
    assign window = cfg_addr_i[19:14] == 6'h10;
    assign is_count = {cfg_addr_i[19:8], cfg_addr_i[3:0]} == 16'h1f00;
    assign store = ready && is_count && cfg_we_i;
    assign read_op = ready && window && !cfg_we_i;
    assign clr_hi = ready && cfg_we_i && cfg_addr_i == 'h1f120 ? cfg_wdata_i[15:0] : '0;
    assign clr_lo = ready && cfg_we_i && cfg_addr_i == 'h1f128 ? cfg_wdata_i[15:0] : '0;

    always_comb begin
        for (int p = 0; p < 8; p++) begin
            valid[p] = lk_req_i[p].req;
            active[p] = valid[p] && !lockout[p];
            target[p] = lk_req_i[p].id;
            acquire[p] = lk_req_i[p].op == OXD_LOCK_ACQ;
            operand[p] = lk_req_i[p].val;
        end
`ifdef BUG_LOCK_ONCE
        active[2] = valid[2];
`endif
`ifdef BUG_LOCK_TAG
        if (lk_req_i[4].tag == 13) active[4] = 0;
`endif
        active[8] = read_op;
`ifdef BUG_LOCK_WIN_WR
        active[8] = ready && window;
`endif
        target[8] = cfg_addr_i[13:10];
        acquire[8] = cfg_addr_i[9];
        operand[8] = cfg_addr_i[8:2];
    end

    logic [8:0] eligible;
    always_comb begin
        for (int i = 0; i < 9; i++) begin
            logic [6:0] amount;
            amount = {1'b0, count[target[i]]};
            eligible[i] = active[i] && (!acquire[i] ||
                (operand[i][6] ? amount >= (~operand[i] + 7'd1) : amount == operand[i]));
`ifdef BUG_LOCK_ACQ_NEG64
            if (operand[i] == 64) eligible[i] = active[i];
`endif
        end
    end

    always_comb begin
        count_d = count;
        high_d = high;
        set_lo = '0;
        set_hi = '0;
        pulse = '0;
        win = 0;
        for (int n = 0; n < 16; n++) begin
            logic [8:0] options, pool, take;
            logic [6:0] addend, sum;
            logic is_acq;
            for (int i = 0; i < 9; i++)
                options[i] = eligible[i] && target[i] == 4'(n);
            pool = |(options & high[n]) ? options & high[n] : options;
            take = pool & (~pool + 9'd1);
`ifdef BUG_LOCK_RR
            if (n == 15) take = options & (~options + 9'd1);
`endif
`ifdef BUG_LOCK_ONE_OP
            if (options[8] && options[1]) take[8] = 1;
`endif
`ifdef BUG_LOCK_GNT_EXCL
            if (&options[1:0]) take[1:0] = '1;
`endif
`ifdef BUG_LOCK_ACQ_NO_BLOCK
            if (active[0] && target[0] == 4'(n) && !eligible[0]) take = '0;
`endif
`ifdef BUG_LOCK_PARALLEL
            if (store && cfg_addr_i[7:4] != 4'(n)) take = '0;
`endif
`ifdef BUG_LOCK_REL_BOUND
            if (options[7] && n == 15) take = '0;
`endif
`ifdef BUG_LOCK_WIN_BOUND
            if (options[8] && n == 15) take = '0;
`endif
            addend = '0;
            is_acq = 0;
            for (int i = 0; i < 9; i++) begin
                if (take[i]) begin
                    addend = operand[i];
                    is_acq = acquire[i];
                end
            end
            // In modulo-128 arithmetic bit 6 indicates an excursion in either direction.
            sum = {1'b0, count[n]} + addend;
            if (store && cfg_addr_i[7:4] == 4'(n)) begin
                count_d[n] = cfg_wdata_i[5:0];
`ifdef BUG_LOCK_REG_WR
                if (n == 15) count_d[n][5] = cfg_wdata_i[6];
`endif
`ifdef BUG_LOCK_WR_PRIO
                pulse |= take[7:0];
`endif
            end else if (|take) begin
                pulse |= take[7:0];
                win |= take[8];
                high_d[n] = take[8] ? '1 : ~(take | (take - 9'd1));
`ifdef BUG_LOCK_UPDATE
                if (!is_acq && !addend) high_d[n] = high[n];
`endif
                if (!is_acq || addend[6]) count_d[n] = sum[5:0];
                set_hi[n] = !is_acq && sum[6] && !addend[6];
                set_lo[n] = !is_acq && sum[6] && addend[6];
`ifdef BUG_LOCK_OP_RESULT
                if (sum == 7'd64 && n == 15) set_hi[n] = 0;
`endif
            end
        end
    end

    always_comb begin
        ack = ready && (!eligible[8] || win);
        data = 0;
        if (ready && !cfg_we_i) begin
            if (window) data[0] = win;
            else if (is_count) data[5:0] = count[cfg_addr_i[7:4]];
            else if (cfg_addr_i == 'h1f120) data[15:0] = overrun;
            else if (cfg_addr_i == 'h1f128) data[15:0] = underrun;
`ifdef BUG_LOCK_REG_RD
            if (is_count) data[5:0] = count_d[cfg_addr_i[7:4]];
`endif
`ifdef BUG_LOCK_WIN_RD
            if (read_op && !eligible[8]) data[0] = 1;
`endif
`ifdef BUG_LOCK_RAZ_WI
            if (cfg_addr_i == 'h1f0fc) data = 1;
`endif
`ifdef BUG_CFG_RAZ_WI
            if (cfg_addr_i == 'h1f124) data = 1;
`endif
        end
`ifdef BUG_CFG_ONCE
        if (cfg_ack_o && cfg_req_i) ack = 1;
`endif
`ifdef BUG_CFG_RDATA
        if (cfg_we_i && ack) data[0] = cfg_wdata_i[0];
`endif
`ifdef BUG_CFG_ACK
        if (cfg_addr_i == 'h1f128) ack = 0;
`endif
    end

`ifdef BUG_LOCK_RST_FIRST
    logic just_reset;
    always_ff @(posedge clk) just_reset <= !rst_n;
`endif
`ifdef BUG_LOCK_RST_MID
    logic stale, waiting;
    always_ff @(posedge clk) begin
        waiting <= rst_n && read_op && eligible[8] && !win;
        stale <= !rst_n && waiting;
    end
`endif
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            count <= '0;
            high <= '1;
            overrun <= '0;
            underrun <= '0;
            lockout <= '0;
            lk_gnt_o <= '0;
            lk_pend_o <= '0;
            cfg_ack_o <= 0;
            cfg_rdata_o <= '0;
`ifdef BUG_LOCK_RST
            lk_pend_o[5] <= valid[5];
`endif
        end else begin
            count <= count_d;
            high <= high_d;
            overrun <= (overrun & ~clr_hi) | set_hi;
            underrun <= (underrun & ~clr_lo) | set_lo;
            lockout <= (valid & lockout) | pulse;
            lk_gnt_o <= pulse;
            lk_pend_o <= valid;
            cfg_ack_o <= ack;
            cfg_rdata_o <= data;
`ifdef BUG_LOCK_GNT
            if (target[3] == 15) lk_gnt_o[3] <= 0;
`endif
`ifdef BUG_LOCK_PEND
            lk_pend_o[2] <= valid[2] && !lockout[2];
`endif
`ifdef BUG_LOCK_CANCEL
            if (!valid[0] && lk_pend_o[0] && !lockout[0]) lk_gnt_o[0] <= 1;
`endif
`ifdef BUG_LOCK_W1C
            overrun <= (overrun | set_hi) & ~clr_hi;
`endif
`ifdef BUG_LOCK_RST_FIRST
            if (just_reset) lk_gnt_o[0] <= 0;
`endif
`ifdef BUG_LOCK_RST_MID
            if (stale && !cfg_req_i) cfg_ack_o <= 1;
`endif
        end
    end
`ifdef BUG_LOCK_ERR
    assign lk_err_o = |overrun || |underrun[14:0];
`else
    assign lk_err_o = |overrun || |underrun;
`endif
endmodule
