module oxd_perf_checks #(
    parameter int NUM_CNT = 4,
    parameter int NUM_EVT = 128,
    parameter int SEL_W = 7
) (
    input logic clk,
    input logic rst_n,
    input logic [NUM_EVT-1:0] evt_i,
    input logic [NUM_CNT-1:0] match_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o
);
    logic defined;
    logic accepted_o;

    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    oxd_cfg_port_checks #(
        .FIXED_ACK(1'b1), .DECODE_BITS(8), .NUM_RANGE(1),
        .ADDR_FIRST('{0}), .ADDR_LAST('{32'(8'hfc)})
    ) cfg_check (
        .clk(clk), .rst_n(rst_n), .defined(defined),
        .cfg_req_i(cfg_req_i), .cfg_we_i(cfg_we_i), .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i), .cfg_ack_o(cfg_ack_o), .cfg_rdata_o(cfg_rdata_o),
        .accepted_o(accepted_o)
    );

    always_ff @(posedge clk) begin
        if (defined && rst_n)
            PERF_ENV_EVT0: assume (!evt_i[0]);
    end

`ifdef PERF_PORT_TASK
    logic [31:0] raz_mask_d, raz_mask_q;
    logic raz_pending_q;

    always_comb begin
        raz_mask_d = 32'b0;
        if (cfg_addr_i[7:0] == 8'h00)
            raz_mask_d = 32'h8080_8080;
        else if (cfg_addr_i[7:0] == 8'h04)
            raz_mask_d = (NUM_CNT <= 2) ? 32'hffff_ffff : 32'h8080_8080;
        else if (cfg_addr_i[7:0] == 8'h08)
            raz_mask_d = (NUM_CNT <= 2) ? 32'hffff_8080 : 32'h8080_8080;
        else if (cfg_addr_i[7:0] >= 8'h20 && cfg_addr_i[7:0] < 8'h30 &&
                 ((32'(cfg_addr_i[7:0]) - 32'h20) % 32'd4) == 0 &&
                 ((32'(cfg_addr_i[7:0]) - 32'h20) / 32'd4) >= NUM_CNT)
            raz_mask_d = 32'hffff_ffff;
        else if (cfg_addr_i[7:0] >= 8'h80 && cfg_addr_i[7:0] < 8'h90 &&
                 ((32'(cfg_addr_i[7:0]) - 32'h80) % 32'd4) == 0 &&
                 ((32'(cfg_addr_i[7:0]) - 32'h80) / 32'd4) >= NUM_CNT)
            raz_mask_d = 32'hffff_ffff;
        else if (!((cfg_addr_i[7:0] == 8'h00) ||
                   (cfg_addr_i[7:0] == 8'h04) ||
                   (cfg_addr_i[7:0] == 8'h08) ||
                   (cfg_addr_i[7:0] >= 8'h20 && cfg_addr_i[7:0] < 8'h30 &&
                    ((cfg_addr_i[7:0] - 8'h20) % 4) == 0) ||
                   (cfg_addr_i[7:0] >= 8'h80 && cfg_addr_i[7:0] < 8'h90 &&
                    ((cfg_addr_i[7:0] - 8'h80) % 4) == 0)))
            raz_mask_d = 32'hffff_ffff;
    end

    always_ff @(posedge clk) begin
        if (defined && raz_pending_q)
            CFG_RAZ_WI: assert ((cfg_rdata_o & raz_mask_q) == 32'b0);
        raz_pending_q <= 1'b0;
        if (!rst_n) begin
            raz_pending_q <= 1'b0;
            raz_mask_q <= 32'b0;
        end else if (accepted_o && !cfg_we_i) begin
            raz_pending_q <= 1'b1;
            raz_mask_q <= raz_mask_d;
        end
    end
`endif

`ifdef PERF_COUNTER_TASK
`ifdef PERF_INDEX
    localparam int IDX = `PERF_INDEX;
`else
    localparam int IDX = 0;
`endif
    logic [31:0] cnt_ref_q, cmp_ref_q;
    logic [SEL_W-1:0] start_ref_q, stop_ref_q, clr_ref_q;
    logic run_ref_q;
    logic match_ref_q;
    logic rd_pending_q, rd_count_q, rd_reg_q;
    logic [1:0] rd_kind_q;
    logic [31:0] rd_expected_q, rd_count_expected_q, rd_mask_q;
    logic [31:0] rd_expected_d, rd_mask_d;
    logic inc_evt_now, clear_evt_now;
    logic count_write, control_write, cmp_write;
    logic [31:0] cnt_next;
    logic run_next, match_next;
    logic inc_seen_q, span_seen_q;

    assign inc_evt_now = (start_ref_q == stop_ref_q) ?
        evt_i[start_ref_q] : run_ref_q;
    assign clear_evt_now = evt_i[clr_ref_q];
    assign count_write = accepted_o && cfg_we_i &&
        cfg_addr_i[7:0] == (8'h20 + 8'(IDX * 4));
    assign control_write = accepted_o && cfg_we_i &&
        ((IDX < 2 && cfg_addr_i[7:0] == 8'h00) ||
         (IDX >= 2 && cfg_addr_i[7:0] == 8'h04));
    assign cmp_write = accepted_o && cfg_we_i &&
        cfg_addr_i[7:0] == (8'h80 + 8'(IDX * 4));

    always_comb begin
        cnt_next = cnt_ref_q;
        run_next = run_ref_q;
        match_next = 1'b0;
        if (!rst_n) begin
            cnt_next = 32'b0;
            run_next = 1'b0;
        end else begin
            if (control_write)
                run_next = 1'b0;
            else if (start_ref_q == stop_ref_q)
                run_next = 1'b0;
            else if (evt_i[stop_ref_q])
                run_next = 1'b0;
            else if (evt_i[start_ref_q])
                run_next = 1'b1;
            if (count_write)
                cnt_next = cfg_wdata_i;
            else if (clear_evt_now)
                cnt_next = 32'b0;
            else if (inc_evt_now)
                cnt_next = cnt_ref_q + 32'd1;
            if (!count_write && !clear_evt_now && inc_evt_now &&
                ((cnt_ref_q + 32'd1) == cmp_ref_q))
                match_next = 1'b1;
        end
    end
    function automatic [31:0] read_reg(input logic [7:0] addr);
        begin
            read_reg = 32'b0;
            if (addr == 8'h00) begin
                if (IDX == 0) begin
                    read_reg[6:0] = start_ref_q;
                    read_reg[14:8] = stop_ref_q;
                end else if (IDX == 1) begin
                    read_reg[22:16] = start_ref_q;
                    read_reg[30:24] = stop_ref_q;
                end
            end else if (addr == 8'h04) begin
                if (IDX == 2) begin
                    read_reg[6:0] = start_ref_q;
                    read_reg[14:8] = stop_ref_q;
                end else if (IDX == 3) begin
                    read_reg[22:16] = start_ref_q;
                    read_reg[30:24] = stop_ref_q;
                end
            end else if (addr == 8'h08) begin
                if (IDX == 0) read_reg[6:0] = clr_ref_q;
                else if (IDX == 1) read_reg[14:8] = clr_ref_q;
                else if (IDX == 2) read_reg[22:16] = clr_ref_q;
                else if (IDX == 3) read_reg[30:24] = clr_ref_q;
            end else if (addr == (8'h20 + 8'(IDX * 4))) begin
                read_reg = cnt_ref_q;
            end else if (addr == (8'h80 + 8'(IDX * 4))) begin
                read_reg = cmp_ref_q;
            end
        end
    endfunction

    always_comb begin
        rd_expected_d = read_reg(cfg_addr_i[7:0]);
        rd_mask_d = 32'b0;
        if (cfg_addr_i[7:0] == 8'h00 && IDX == 0)
            rd_mask_d = 32'h0000_7f7f;
        else if (cfg_addr_i[7:0] == 8'h00 && IDX == 1)
            rd_mask_d = 32'h7f7f_0000;
        else if (cfg_addr_i[7:0] == 8'h04 && IDX == 2)
            rd_mask_d = 32'h0000_7f7f;
        else if (cfg_addr_i[7:0] == 8'h04 && IDX == 3)
            rd_mask_d = 32'h7f7f_0000;
        else if (cfg_addr_i[7:0] == 8'h08 && IDX == 0)
            rd_mask_d = 32'h0000_007f;
        else if (cfg_addr_i[7:0] == 8'h08 && IDX == 1)
            rd_mask_d = 32'h0000_7f00;
        else if (cfg_addr_i[7:0] == 8'h08 && IDX == 2)
            rd_mask_d = 32'h007f_0000;
        else if (cfg_addr_i[7:0] == 8'h08 && IDX == 3)
            rd_mask_d = 32'h7f00_0000;
        else if (cfg_addr_i[7:0] == (8'h20 + 8'(IDX * 4)) ||
                 cfg_addr_i[7:0] == (8'h80 + 8'(IDX * 4)))
            rd_mask_d = 32'hffff_ffff;
    end

    always_ff @(posedge clk) begin
        if (defined) begin
            PERF_MATCH: assert (match_o[IDX] == match_ref_q);
            if (rd_pending_q && rd_count_q) begin
                if (rd_kind_q == 2'd0)
                    PERF_COUNT: assert (cfg_rdata_o == rd_count_expected_q);
                else if (rd_kind_q == 2'd1)
                    PERF_INC: assert (cfg_rdata_o == rd_count_expected_q);
                else
                    PERF_RUN: assert (cfg_rdata_o == rd_count_expected_q);
            end
            if (rd_pending_q && rd_reg_q)
                PERF_REG: assert ((cfg_rdata_o & rd_mask_q) ==
                                  (rd_expected_q & rd_mask_q));
        end

        if (!rst_n) begin
            cnt_ref_q <= 32'b0;
            cmp_ref_q <= 32'b0;
            start_ref_q <= '0;
            stop_ref_q <= '0;
            clr_ref_q <= '0;
            run_ref_q <= 1'b0;
            match_ref_q <= 1'b0;
            inc_seen_q <= 1'b0;
            span_seen_q <= 1'b0;
            rd_pending_q <= 1'b0;
            rd_count_q <= 1'b0;
            rd_reg_q <= 1'b0;
            rd_kind_q <= 2'b0;
            rd_expected_q <= 32'b0;
            rd_count_expected_q <= 32'b0;
            rd_mask_q <= 32'b0;
        end else begin
            cnt_ref_q <= cnt_next;
            run_ref_q <= run_next;
            match_ref_q <= match_next;
            if (count_write || clear_evt_now) begin
                inc_seen_q <= 1'b0;
                span_seen_q <= 1'b0;
            end else if (inc_evt_now) begin
                inc_seen_q <= 1'b1;
                if (start_ref_q != stop_ref_q)
                    span_seen_q <= 1'b1;
            end
            if (accepted_o && cfg_we_i) begin
                if (control_write) begin
                    if (IDX == 0) begin
                        start_ref_q <= cfg_wdata_i[6:0];
                        stop_ref_q <= cfg_wdata_i[14:8];
                    end else if (IDX == 1) begin
                        start_ref_q <= cfg_wdata_i[22:16];
                        stop_ref_q <= cfg_wdata_i[30:24];
                    end else if (IDX == 2) begin
                        start_ref_q <= cfg_wdata_i[6:0];
                        stop_ref_q <= cfg_wdata_i[14:8];
                    end else if (IDX == 3) begin
                        start_ref_q <= cfg_wdata_i[22:16];
                        stop_ref_q <= cfg_wdata_i[30:24];
                    end
                end
                if (cfg_addr_i[7:0] == 8'h08) begin
                    if (IDX == 0) clr_ref_q <= cfg_wdata_i[6:0];
                    else if (IDX == 1) clr_ref_q <= cfg_wdata_i[14:8];
                    else if (IDX == 2) clr_ref_q <= cfg_wdata_i[22:16];
                    else if (IDX == 3) clr_ref_q <= cfg_wdata_i[30:24];
                end
            end
            if (cmp_write)
                cmp_ref_q <= cfg_wdata_i;

            rd_pending_q <= cfg_ack_o;
            rd_count_q <= 1'b0;
            rd_reg_q <= 1'b0;
            if (accepted_o && !cfg_we_i) begin
                rd_pending_q <= 1'b1;
                rd_expected_q <= rd_expected_d;
                rd_mask_q <= rd_mask_d;
                rd_count_expected_q <= cnt_ref_q;
                if (cfg_addr_i[7:0] == (8'h20 + 8'(IDX * 4))) begin
                    rd_count_q <= 1'b1;
                    if (!inc_seen_q)
                        rd_kind_q <= 2'd0;
                    else if (!span_seen_q)
                        rd_kind_q <= 2'd1;
                    else
                        rd_kind_q <= 2'd2;
                end else if (rd_mask_d != 32'b0) begin
                    rd_reg_q <= 1'b1;
                end
            end
        end
    end
`endif

`ifdef PERF_COVER_TASK
    // Coverage uses the reference model selected by PERF_COUNTER_TASK.
    logic cover_evt_prev_q, cover_evt_prev2_q;
    logic [1:0] cover_same_streak_q;
    logic cover_match_pulse_q, cover_match_wrap_q;
    logic cover_match_write_wait_q, cover_match_clear_wait_q;
    logic cover_match_no_pulse_q;
    logic cover_match_stable_q, cover_match_read_q;
    logic cover_match_read_write_q, cover_match_read_clear_q;
    logic [31:0] cover_match_snapshot_q;
    logic cover_accept_prev_q, cover_write_prev_q, cover_ack_prev_q;
    logic cover_busy_prev_q;
    logic cover_idle_after_ack_q;
    logic [2:0] cover_idle_q;
    logic cover_prev_we_q;
    logic [19:0] cover_prev_addr_q;
    logic [31:0] cover_prev_wdata_q;
    logic cover_last_write_all1_q;
    logic [7:0] cover_last_write_addr_q;
    logic cover_reg_read_q;
    logic [7:0] cover_reg_read_addr_q;
    logic cover_raz_read_q;
    logic [31:0] cover_raz_mask_q;
    logic cover_once_reset_pending_q;

    function automatic logic cover_valid_reg(input logic [7:0] addr);
        begin
            cover_valid_reg = (addr == 8'h00) || (addr == 8'h08) ||
                ((NUM_CNT > 2) && (addr == 8'h04)) ||
                ((addr >= 8'h20) && (addr < (8'h20 + 8'(NUM_CNT * 4))) &&
                 ((addr - 8'h20) % 4) == 0) ||
                ((addr >= 8'h80) && (addr < (8'h80 + 8'(NUM_CNT * 4))) &&
                 ((addr - 8'h80) % 4) == 0);
        end
    endfunction

    function automatic logic [31:0] cover_raz_mask(input logic [7:0] addr);
        begin
            cover_raz_mask = 32'b0;
            if (addr == 8'h00 || addr == 8'h08)
                cover_raz_mask = 32'h8080_8080;
            else if (addr == 8'h04)
                cover_raz_mask = (NUM_CNT > 2) ? 32'h8080_8080 : 32'hffff_ffff;
            else if (addr >= 8'h20 && addr < 8'h30 &&
                     ((32'(addr) - 32'h20) % 32'd4) == 0 &&
                     ((32'(addr) - 32'h20) / 32'd4) >= NUM_CNT)
                cover_raz_mask = 32'hffff_ffff;
            else if (addr >= 8'h80 && addr < 8'h90 &&
                     ((32'(addr) - 32'h80) % 32'd4) == 0 &&
                     ((32'(addr) - 32'h80) / 32'd4) >= NUM_CNT)
                cover_raz_mask = 32'hffff_ffff;
        end
    endfunction

    // PERF_RUN table rows. Each row excludes an earlier applicable row.
    always_ff @(posedge clk) begin
        if (defined && !rst_n) PERF_RUN_RESET: cover (1'b1);
        if (defined && rst_n && control_write) PERF_RUN_CONTROL_WRITE: cover (1'b1);
        if (defined && rst_n && !control_write && start_ref_q == stop_ref_q)
            PERF_RUN_SAME_EVENT: cover (1'b1);
        if (defined && rst_n && !control_write && start_ref_q != stop_ref_q &&
            evt_i[stop_ref_q]) PERF_RUN_STOP: cover (1'b1);
        if (defined && rst_n && !control_write && start_ref_q != stop_ref_q &&
            !evt_i[stop_ref_q] && evt_i[start_ref_q]) PERF_RUN_START: cover (1'b1);
        if (defined && rst_n && !control_write && start_ref_q != stop_ref_q &&
            !evt_i[stop_ref_q] && !evt_i[start_ref_q] && run_ref_q)
            PERF_RUN_OTHER_RUNNING: cover (1'b1);
        if (defined && rst_n && !control_write && start_ref_q != stop_ref_q &&
            !evt_i[stop_ref_q] && !evt_i[start_ref_q] && !run_ref_q)
            PERF_RUN_OTHER_IDLE: cover (1'b1);
        if (defined && rst_n && !control_write && start_ref_q != stop_ref_q &&
            evt_i[stop_ref_q] && evt_i[start_ref_q])
            PERF_RUN_START_STOP_SAME_CYCLE: cover (1'b1);
        if (defined && rst_n && run_ref_q && control_write)
            PERF_RUN_REWRITE_RUNNING: cover (1'b1);
    end

    // PERF_INC conditions from the selected counter's history.
    always_ff @(posedge clk) begin
        if (defined && rst_n && cover_same_streak_q >= 2 &&
            start_ref_q == stop_ref_q && evt_i[start_ref_q])
            PERF_INC_CONTINUOUS: cover (1'b1);
        if (defined && rst_n && cover_evt_prev_q && !cover_evt_prev2_q &&
            start_ref_q == stop_ref_q && !evt_i[start_ref_q])
            PERF_INC_SINGLE: cover (1'b1);
        if (defined && rst_n && start_ref_q != stop_ref_q && run_ref_q &&
            !clear_evt_now)
            PERF_INC_SPAN: cover (1'b1);
    end

    // PERF_COUNT table rows and simultaneous priority inputs.
    always_ff @(posedge clk) begin
        if (defined && !rst_n) PERF_COUNT_RESET: cover (1'b1);
        if (defined && rst_n && count_write) PERF_COUNT_WRITE: cover (1'b1);
        if (defined && rst_n && !count_write && clear_evt_now)
            PERF_COUNT_CLEAR: cover (1'b1);
        if (defined && rst_n && !count_write && !clear_evt_now && inc_evt_now)
            PERF_COUNT_INC: cover (1'b1);
        if (defined && rst_n && !count_write && !clear_evt_now && !inc_evt_now)
            PERF_COUNT_OTHER: cover (1'b1);
        if (defined && rst_n && count_write && clear_evt_now && inc_evt_now)
            PERF_COUNT_WRITE_CLEAR_INC: cover (1'b1);
        if (defined && rst_n && cnt_ref_q == 32'hffff_ffff &&
            !count_write && !clear_evt_now && inc_evt_now)
            PERF_COUNT_WRAP: cover (1'b1);
    end

    // PERF_MATCH pulse cases and stable readback after a write or clear.
    always_ff @(posedge clk) begin
        if (defined && cover_match_pulse_q && match_o[IDX])
            PERF_MATCH_INCREMENT: cover (1'b1);
        if (defined && cover_match_wrap_q && match_o[IDX])
            PERF_MATCH_WRAP_ZERO: cover (1'b1);
        if (defined && cover_match_read_q && rd_pending_q && rd_count_q &&
            !match_o[IDX] && cover_match_stable_q &&
            cfg_rdata_o == cover_match_snapshot_q && cover_match_read_write_q &&
            cover_match_no_pulse_q)
            PERF_MATCH_WRITE_NO_PULSE: cover (1'b1);
        if (defined && cover_match_read_q && rd_pending_q && rd_count_q &&
            !match_o[IDX] && cover_match_stable_q &&
            cfg_rdata_o == cover_match_snapshot_q && cover_match_read_clear_q &&
            cover_match_no_pulse_q)
            PERF_MATCH_CLEAR_NO_PULSE: cover (1'b1);
    end

    // Every implemented register is written all ones and read without another write.
    always_ff @(posedge clk) begin
        if (defined && cover_reg_read_q &&
            cover_reg_read_addr_q == 8'h00) PERF_REG_CONTROL0: cover (1'b1);
        if (defined && cover_reg_read_q &&
            cover_reg_read_addr_q == 8'h08) PERF_REG_CONTROL2: cover (1'b1);
        if (defined && NUM_CNT > 2 && cover_reg_read_q &&
            cover_reg_read_addr_q == 8'h04) PERF_REG_CONTROL1: cover (1'b1);
    end
    generate
        for (genvar n = 0; n < 4; n++) begin : gen_perf_reg_count
            if (n < NUM_CNT) begin : gen_valid_counter
                always_ff @(posedge clk) begin
                    if (defined && cover_reg_read_q &&
                        cover_reg_read_addr_q == (8'h20 + 8'(n * 4)))
                        PERF_REG_COUNTER: cover (1'b1);
                    if (defined && cover_reg_read_q &&
                        cover_reg_read_addr_q == (8'h80 + 8'(n * 4)))
                        PERF_REG_COMPARE: cover (1'b1);
                end
            end
            if (NUM_CNT == 2 && n >= 2) begin : gen_invalid_counter
                always_ff @(posedge clk) begin
                    if (defined && rd_pending_q && cover_raz_read_q &&
                        cover_reg_read_addr_q == (8'h20 + 8'(n * 4))) begin
                        CFG_RAZ_WI_NUM2_COUNTER_READ: cover (1'b1);
                    end
                    if (defined && rd_pending_q && cover_raz_read_q &&
                        cover_reg_read_addr_q == (8'h80 + 8'(n * 4))) begin
                        CFG_RAZ_WI_NUM2_COMPARE_READ: cover (1'b1);
                    end
                end
            end
        end
    endgenerate

    // The three counter assertions are checked only on the selected read response.
    always_ff @(posedge clk) begin
        if (defined && rd_pending_q && rd_count_q && rd_kind_q == 2'd0)
            PERF_COUNT_TRIGGER: cover (1'b1);
        if (defined && rd_pending_q && rd_count_q && rd_kind_q == 2'd1)
            PERF_INC_TRIGGER: cover (1'b1);
        if (defined && rd_pending_q && rd_count_q && rd_kind_q == 2'd2)
            PERF_RUN_TRIGGER: cover (1'b1);
        if (defined && rd_pending_q && rd_reg_q)
            PERF_REG_TRIGGER: cover (1'b1);
    end

    always_ff @(posedge clk) begin
        cover_evt_prev_q <= (start_ref_q == stop_ref_q) && evt_i[start_ref_q];
        cover_evt_prev2_q <= cover_evt_prev_q;
        if ((start_ref_q == stop_ref_q) && evt_i[start_ref_q]) begin
            if (cover_same_streak_q != 2'd3)
                cover_same_streak_q <= cover_same_streak_q + 1'b1;
        end else begin
            cover_same_streak_q <= 2'b0;
        end
        cover_match_pulse_q <= match_next;
        cover_match_wrap_q <= cnt_ref_q == 32'hffff_ffff && cmp_ref_q == 32'b0 &&
            !count_write && !clear_evt_now && inc_evt_now;
        if (count_write && cfg_wdata_i == cmp_ref_q) begin
            cover_match_write_wait_q <= 1'b1;
            cover_match_clear_wait_q <= 1'b0;
            cover_match_stable_q <= 1'b1;
            cover_match_snapshot_q <= cfg_wdata_i;
            cover_match_no_pulse_q <= 1'b1;
        end
        if (!count_write && clear_evt_now && cmp_ref_q == 32'b0) begin
            cover_match_clear_wait_q <= 1'b1;
            cover_match_write_wait_q <= 1'b0;
            cover_match_stable_q <= 1'b1;
            cover_match_snapshot_q <= 32'b0;
            cover_match_no_pulse_q <= 1'b1;
        end
        if (cover_match_no_pulse_q && match_o[IDX])
            cover_match_no_pulse_q <= 1'b0;
        if ((cover_match_write_wait_q || cover_match_clear_wait_q) &&
            (cnt_next != cover_match_snapshot_q || cmp_ref_q != cover_match_snapshot_q))
            cover_match_stable_q <= 1'b0;
        cover_match_read_q <= 1'b0;
        if (accepted_o && !cfg_we_i &&
            cfg_addr_i[7:0] == (8'h20 + 8'(IDX * 4)) &&
            (cover_match_write_wait_q || cover_match_clear_wait_q)) begin
            cover_match_read_q <= 1'b1;
            cover_match_read_write_q <= cover_match_write_wait_q;
            cover_match_read_clear_q <= cover_match_clear_wait_q;
        end
        if (cover_match_read_q && rd_pending_q && rd_count_q) begin
            cover_match_write_wait_q <= 1'b0;
            cover_match_clear_wait_q <= 1'b0;
        end
        cover_accept_prev_q <= accepted_o;
        cover_write_prev_q <= accepted_o && cfg_we_i;
        cover_ack_prev_q <= cfg_ack_o;
        cover_busy_prev_q <= accepted_o;
        if (accepted_o && cfg_req_i) begin
            cover_prev_we_q <= cfg_we_i;
            cover_prev_addr_q <= cfg_addr_i;
            cover_prev_wdata_q <= cfg_wdata_i;
        end
        if (accepted_o && cfg_we_i) begin
            cover_last_write_all1_q <= (cfg_wdata_i == 32'hffff_ffff) &&
                cover_valid_reg(cfg_addr_i[7:0]);
            cover_last_write_addr_q <= cfg_addr_i[7:0];
        end
        cover_reg_read_q <= accepted_o && !cfg_we_i && cover_last_write_all1_q &&
            cfg_addr_i[7:0] == cover_last_write_addr_q;
        if (accepted_o && !cfg_we_i) begin
            cover_reg_read_addr_q <= cfg_addr_i[7:0];
            cover_raz_read_q <= cover_raz_mask(cfg_addr_i[7:0]) != 32'b0;
            cover_raz_mask_q <= cover_raz_mask(cfg_addr_i[7:0]);
        end else begin
            cover_raz_read_q <= 1'b0;
        end
        if (!accepted_o)
            cover_idle_q <= (cover_idle_q == 3'd7) ? 3'd7 : cover_idle_q + 1'b1;
        else
            cover_idle_q <= 3'b0;
        if (cfg_ack_o)
            cover_idle_after_ack_q <= 1'b1;
        if (accepted_o)
            cover_idle_after_ack_q <= 1'b0;
        if (cover_ack_prev_q && !rst_n && cfg_req_i)
            cover_once_reset_pending_q <= 1'b1;
        if (rst_n && cover_once_reset_pending_q)
            cover_once_reset_pending_q <= 1'b0;
        if (!rst_n) begin
            cover_evt_prev_q <= 1'b0;
            cover_evt_prev2_q <= 1'b0;
            cover_same_streak_q <= 2'b0;
            cover_match_pulse_q <= 1'b0;
            cover_match_wrap_q <= 1'b0;
            cover_match_write_wait_q <= 1'b0;
            cover_match_clear_wait_q <= 1'b0;
            cover_match_no_pulse_q <= 1'b0;
            cover_match_stable_q <= 1'b0;
            cover_match_read_q <= 1'b0;
            cover_match_read_write_q <= 1'b0;
            cover_match_read_clear_q <= 1'b0;
            cover_match_snapshot_q <= 32'b0;
            cover_accept_prev_q <= 1'b0;
            cover_write_prev_q <= 1'b0;
            cover_ack_prev_q <= 1'b0;
            cover_busy_prev_q <= 1'b0;
            cover_idle_after_ack_q <= 1'b0;
            cover_idle_q <= 3'b0;
            cover_prev_we_q <= 1'b0;
            cover_prev_addr_q <= '0;
            cover_prev_wdata_q <= '0;
            cover_last_write_all1_q <= 1'b0;
            cover_last_write_addr_q <= '0;
            cover_reg_read_q <= 1'b0;
            cover_reg_read_addr_q <= '0;
            cover_raz_read_q <= 1'b0;
            cover_raz_mask_q <= '0;
            if (defined && cover_ack_prev_q && cfg_req_i)
                cover_once_reset_pending_q <= 1'b1;
            else if (!defined || !cfg_req_i)
                cover_once_reset_pending_q <= 1'b0;
        end
    end

`ifdef PERF_COVER_PORT_TASK
    generate
        if (IDX == 0) begin : gen_cover_port
            // PERF_ENV_EVT0 and CFG_* coverage belongs to cover0 only.
            always_ff @(posedge clk) begin
                if (defined && rst_n && accepted_o && cfg_we_i &&
                    cfg_addr_i[7:0] == 8'h00 && cfg_wdata_i[6:0] == '0 && |evt_i[NUM_EVT-1:1])
                    PERF_ENV_EVT0_START: cover (1'b1);
                if (defined && rst_n && accepted_o && cfg_we_i &&
                    cfg_addr_i[7:0] == 8'h00 && cfg_wdata_i[14:8] == '0 && |evt_i[NUM_EVT-1:1])
                    PERF_ENV_EVT0_STOP: cover (1'b1);
                if (defined && rst_n && accepted_o && cfg_we_i &&
                    cfg_addr_i[7:0] == 8'h08 && cfg_wdata_i[6:0] == '0 && |evt_i[NUM_EVT-1:1])
                    PERF_ENV_EVT0_CLEAR: cover (1'b1);
                if (defined && cover_accept_prev_q && cfg_ack_o)
                    CFG_ACK_FIXED: cover (1'b1);
                if (defined && !rst_n && cover_busy_prev_q)
                    CFG_ACK_RESET_WAIT: cover (1'b1);
                if (defined && cover_ack_prev_q && accepted_o && cfg_req_i &&
                    {cfg_we_i, cfg_addr_i, cfg_wdata_i} ==
                    {cover_prev_we_q, cover_prev_addr_q, cover_prev_wdata_q})
                    CFG_ONCE_SAME_NEXT: cover (1'b1);
                if (defined && cover_ack_prev_q && accepted_o && cfg_req_i &&
                    {cfg_we_i, cfg_addr_i, cfg_wdata_i} !=
                    {cover_prev_we_q, cover_prev_addr_q, cover_prev_wdata_q})
                    CFG_ONCE_NEW_NEXT: cover (1'b1);
                if (defined && rst_n && accepted_o && cover_once_reset_pending_q)
                    CFG_ONCE_RESET_NEXT: cover (1'b1);
                if (defined && cover_idle_after_ack_q && cover_idle_q >= 3'd2 && accepted_o)
                    CFG_ONCE_IDLE_GAP: cover (1'b1);
                if (defined && cfg_ack_o && cfg_rdata_o != 32'b0)
                    CFG_RDATA_NONZERO: cover (1'b1);
                if (defined && cfg_ack_o && cover_write_prev_q)
                    CFG_RDATA_WRITE_ACK: cover (1'b1);
                if (defined && !rst_n && cfg_ack_o)
                    CFG_RDATA_RESET_ACK: cover (1'b1);
                if (defined && cover_busy_prev_q && !rst_n && !cfg_req_i)
                    CFG_ENV_HOLD_RESET_RELEASE: cover (1'b1);
                if (defined && rst_n && cfg_req_i && cfg_addr_i[7:0] == 8'h00)
                    CFG_ENV_ADDR_FIRST: cover (1'b1);
                if (defined && rst_n && cfg_req_i && cfg_addr_i[7:0] == 8'hfc)
                    CFG_ENV_ADDR_LAST: cover (1'b1);
                if (defined && cover_reg_read_q && cover_raz_read_q && rd_pending_q &&
                    rd_reg_q && ((cfg_rdata_o & cover_raz_mask_q) == 32'b0))
                    CFG_RAZ_WI_RESERVED: cover (1'b1);
            end

            always_ff @(posedge clk) begin
                if (defined && rst_n && accepted_o && cfg_addr_i[7:0] == 8'h0c && !cfg_we_i)
                    CFG_RAZ_WI_GAP0_READ: cover (1'b1);
                if (defined && rst_n && accepted_o && cfg_addr_i[7:0] == 8'h0c && cfg_we_i)
                    CFG_RAZ_WI_GAP0_WRITE: cover (1'b1);
                if (defined && rst_n && accepted_o && cfg_addr_i[7:0] == 8'h30 && !cfg_we_i)
                    CFG_RAZ_WI_GAP1_READ: cover (1'b1);
                if (defined && rst_n && accepted_o && cfg_addr_i[7:0] == 8'h30 && cfg_we_i)
                    CFG_RAZ_WI_GAP1_WRITE: cover (1'b1);
                if (defined && rst_n && accepted_o && cfg_addr_i[7:0] == 8'h90 && !cfg_we_i)
                    CFG_RAZ_WI_GAP2_READ: cover (1'b1);
                if (defined && rst_n && accepted_o && cfg_addr_i[7:0] == 8'h90 && cfg_we_i)
                    CFG_RAZ_WI_GAP2_WRITE: cover (1'b1);
                if (defined && NUM_CNT == 2 && rst_n && accepted_o &&
                    cfg_addr_i[7:0] == 8'h04 && !cfg_we_i)
                    CFG_RAZ_WI_CONTROL1_READ: cover (1'b1);
                if (defined && NUM_CNT == 2 && rst_n && accepted_o &&
                    cfg_addr_i[7:0] == 8'h04 && cfg_we_i)
                    CFG_RAZ_WI_CONTROL1_WRITE: cover (1'b1);
                if (defined && NUM_CNT == 2 && rst_n && accepted_o &&
                    cfg_addr_i[7:0] == 8'h28 && cfg_we_i)
                    CFG_RAZ_WI_NUM2_COUNTER2_WRITE: cover (1'b1);
                if (defined && NUM_CNT == 2 && rst_n && accepted_o &&
                    cfg_addr_i[7:0] == 8'h2c && cfg_we_i)
                    CFG_RAZ_WI_NUM2_COUNTER3_WRITE: cover (1'b1);
                if (defined && NUM_CNT == 2 && rst_n && accepted_o &&
                    cfg_addr_i[7:0] == 8'h88 && cfg_we_i)
                    CFG_RAZ_WI_NUM2_COMPARE2_WRITE: cover (1'b1);
                if (defined && NUM_CNT == 2 && rst_n && accepted_o &&
                    cfg_addr_i[7:0] == 8'h8c && cfg_we_i)
                    CFG_RAZ_WI_NUM2_COMPARE3_WRITE: cover (1'b1);
            end
        end
    endgenerate
`endif
`endif
endmodule

bind oxd_perf oxd_perf_checks #(.NUM_CNT(NUM_CNT), .NUM_EVT(NUM_EVT), .SEL_W(SEL_W)) contract (.*);
