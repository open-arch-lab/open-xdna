    // Cycle 0 is the first reset. A clocked cover for cycle n is reported
    // at SBY step n+1. All histories used below are qualified by reset.
    logic [2:0] live_q = '0;
    logic [3:0][15:0] cover_first_q;
    logic [7:0][15:0] selected_q;
    logic [15:0] granted_q;
    always_ff @(posedge clk) begin
        live_q <= rst_n ? {live_q[1:0], defined} : '0;
        cover_first_q <= first;
        selected_q <= selected;
        granted_q <= granted;
    end

    logic [15:0] all_bank_zero, kept_request;
    for (genvar i = 0; i < 16; i++) begin : gen_cover_request
        assign all_bank_zero[i] = req[i] && addr[i][11:10] == 0;
        assign kept_request[i] = req[i] && req_q[i] &&
            addr[i] == addr_q[i] && wide[i] == wide_q[i] && we[i] == we_q[i];
        logic solo_q, solo_qq;
        always_ff @(posedge clk) begin
            solo_q <= rst_n && !cfg_waiting && req == (16'b1 << i);
            solo_qq <= solo_q;
            if (live_q[0] && rst_n)
                DMARB_PICK_1_FIRST: cover ((cover_first_q[0][i] || cover_first_q[1][i] ||
                    cover_first_q[2][i] || cover_first_q[3][i]) && granted[i]);
            if (live_q[1])
                DMARB_FULL_RATE_1_SOLO: cover (solo_q && solo_qq && granted[i] && granted_q[i]);
        end
        if (i < 12) begin : gen_core
            always_ff @(posedge clk)
                if (live_q[0])
                    DMARB_GNT_1_CORE: cover (core_rsp_o[i].gnt);
        end else begin : gen_dma
            localparam int C = i - 12;
            always_ff @(posedge clk) begin
                if (defined && rst_n && live_q[0])
                    DMARB_DMA_GNT_1_CONTINUOUS: cover (dma_now[C] && granted[i]);
                if (defined && rst_n && live_q[1])
                    DMARB_DMA_GNT_1_INTERMITTENT: cover (dma_now[C] && !granted[i] && granted_q[i]);
            end
        end
    end

    logic [15:0] first_any, selected_odd, selected_even;
    logic [7:0] two_narrow, wide_and_narrow, cfg_and_one;
    logic [3:0] active_logical, supplement;
    logic [7:0][15:0] wants, wants_narrow;
    always_comb begin
        first_any = first[0] | first[1] | first[2] | first[3];
        selected_even = selected[0] | selected[2] | selected[4] | selected[6];
        selected_odd = selected[1] | selected[3] | selected[5] | selected[7];
        for (int k = 0; k < 8; k++) begin
            for (int i = 0; i < 16; i++) begin
                wants[k][i] = req[i] && addr[i][11:10] == 2'(k/2) &&
                    (wide[i] || addr[i][0] == 1'(k));
                wants_narrow[k][i] = wants[k][i] && !wide[i];
            end
            two_narrow[k] = (wants_narrow[k] & (wants_narrow[k] - 16'd1)) != 0;
            wide_and_narrow[k] = (|(wants[k] & wide)) && (|wants_narrow[k]);
            cfg_and_one[k] = cfg_waiting && cfg_bank == 3'(k) && (|wants[k]) &&
                (wants[k] & (wants[k] - 16'd1)) == 0;
        end
        for (int b = 0; b < 4; b++) begin
            active_logical[b] = |(wants[2*b] | wants[2*b+1]);
            supplement[b] = (|first[b]) &&
                (|((selected[2*b] | selected[2*b+1]) & ~first[b]));
        end
    end

    always_ff @(posedge clk) begin
        if (defined && rst_n && !stopped) begin
            // Single-cycle arbitration and contention witnesses can start at t=1.
            DMARB_PICK_2_WIDE: cover (|(first_any & wide));
            DMARB_PICK_2_NARROW: cover (|(first_any & ~wide));
            DMARB_PICK_3_WITH: cover (|supplement);
            DMARB_PICK_3_WITHOUT: cover ((|first_any) && !(|supplement));
            DMARB_PICK_4_BLOCKED: cover ((|(first[0] & ~wide)) &&
                (|(wide & req & (wants[0] | wants[1]) & ~pick)));
            DMARB_ONE_1_ALL: cover ((&req) && cfg_waiting);
            DMARB_FAIR_2_WIDE_AGAINST_NARROW: cover (
                (|(wide & wants[0] & ~pick)) && (|wants_narrow[0]) && (|wants_narrow[1]));
        end
        if (defined && rst_n && live_q[1])
            DMARB_FAIR_1_SUSTAINED: cover ((&all_bank_zero) && (&kept_request) &&
                $past(&kept_request) && (|(granted_q & ~granted)) &&
                (|(granted & ~granted_q)));
        if (defined && rst_n && cfg_exec && !forced_q)
            DMARB_PICK_5_CFG_IDLE_BANK: cover (sram_ce_o[cfg_picked_bank_q]);
        if (defined && live_q[0]) begin
            DMARB_CONF_2_NARROW: cover (|(conf_o & $past(two_narrow)));
            DMARB_CONF_3_WIDE_NARROW: cover (|(conf_o & $past(wide_and_narrow)));
            DMARB_CONF_4_CFG: cover (|(conf_o & $past(cfg_and_one)));
        end
    end
    for (genvar k = 0; k < 8; k++) begin : gen_cover_conf
        always_ff @(posedge clk)
            if (defined && live_q[0])
                DMARB_CONF_1_BANK: cover (conf_o[k]);
    end

    logic [15:0] owner_first_q;
    assign owner_first_q = cover_first_q[0] | cover_first_q[1] | cover_first_q[2] | cover_first_q[3];
    logic [11:0] commit_now, tag_matches;
    for (genvar i = 0; i < 12; i++) begin : gen_cover_commit
        assign commit_now[i] = core_req_i[i].commit;
        assign tag_matches[i] = core_req_i[i].ctag == tag_q[i];
    end
    always_ff @(posedge clk) begin
        // The prior request is a functional cycle at t=2 or later.
        if (live_q[0] && rst_n) begin
            DMARB_ENV_CORE_1_COMMIT: cover (req_q[0] && commit_now[0] && tag_matches[0]);
            DMARB_ENV_CORE_1_NO_COMMIT: cover (req_q[0] && !commit_now[0]);
            DMARB_ENV_CORE_1_TAG: cover (req_q[0] && commit_now[0] && !tag_matches[0]);
            DMARB_ENV_CORE_1_WITHDRAW: cover (req_q[0] && !req[0]);
            DMARB_PTR_1_EXECUTE: cover (|(owner_first_q & executed));
            DMARB_PTR_1_NO_COMMIT: cover (|(owner_first_q[11:0] & granted[11:0] & ~commit_now));
            DMARB_PTR_1_BAD_TAG: cover (|(owner_first_q[11:0] & granted[11:0] &
                commit_now & ~tag_matches));
            DMARB_PTR_1_NO_FIRST: cover (normal_q && !(|cover_first_q[0]) &&
                (|first[0]) && position[0] == $past(position[0]));
            DMARB_PTR_2_FILL_EXECUTES: cover ((|(cover_first_q[0] & granted & ~executed)) &&
                (|((selected_q[0] | selected_q[1]) & ~cover_first_q[0] & executed)));
            DMARB_PTR_3_WRAP: cover (cover_first_q[0][15] && executed[15] &&
                position[0] == 0 && first[0][0]);
            DMARB_ACC_3_NO_COMMIT: cover (|(granted[11:0] & ~commit_now));
            DMARB_ACC_4_BAD_TAG: cover (|(granted[11:0] & commit_now & ~tag_matches));
            DMARB_ACC_1_WIDE_READ: cover (|(executed & wide_q & ~we_q));
            DMARB_ACC_1_WIDE_WRITE: cover (|(executed & wide_q & we_q));
            DMARB_ACC_1_NARROW_READ: cover (|(executed & ~wide_q & ~we_q));
            DMARB_ACC_1_NARROW_WRITE: cover (|(executed & ~wide_q & we_q));
            DMARB_ACC_2_ODD: cover (|(executed & ~wide_q & $past(selected_odd)));
            DMARB_ACC_2_EVEN: cover (|(executed & ~wide_q & $past(selected_even)));
        end
        if (live_q[1] && rst_n)
            DMARB_ENV_CORE_1_CHANGE: cover (req[0] && req_q[0] && $past(req_q[0]) &&
                addr[0] != addr_q[0] && addr_q[0] != $past(addr_q[0]));
        if (live_q[1] && rst_n)
            DMARB_WDONE_1_CONTINUOUS: cover (|(dma_wdone_q & $past(dma_wdone_q)));
        if (defined && !rst_n && live_q[0]) begin
            DMARB_RST_1_CORE: cover (|granted[11:0]);
            DMARB_RST_1_DMA_WRITE: cover (|dma_wdone_q);
            DMARB_RST_1_RD: cover (live_q[1] && (|rd_q));
        end
    end

    // At t=4 the second successive DMA read can return from a different bank.
    logic [3:0] rd_dma_actual;
    for (genvar c = 0; c < 4; c++) begin : gen_cover_read
        assign rd_dma_actual[c] = dma_rsp_o[c].rvalid;
        always_ff @(posedge clk)
            if (defined && live_q[2])
                DMARB_RD_1_CHANGE_BANK: cover (rd_dma_actual[c] && $past(rd_dma_actual[c]) &&
                    {rd_addr_q[c+12][11:10], rd_addr_q[c+12][0]} !=
                    $past({rd_addr_q[c+12][11:10], rd_addr_q[c+12][0]}));
    end

    logic bank_write, bank_read, recent_write_q, adjacent_rd_q;
    logic [8:0] recent_row_q;
    assign bank_write = sram_ce_o[watch_bank] && sram_we_o[watch_bank] &&
        sram_wmask_o[watch_bank][watch_bit[6:5]];
    assign bank_read = sram_ce_o[watch_bank] && !sram_we_o[watch_bank];
    always_ff @(posedge clk) begin
        recent_write_q <= defined && rst_n && bank_write;
        recent_row_q <= sram_addr_o[watch_bank];
        adjacent_rd_q <= recent_write_q && rst_n && bank_read &&
            sram_addr_o[watch_bank] == recent_row_q && (|bank_exec[watch_bank]);
        if (defined && live_q[2] && adjacent_rd_q)
            DMARB_RD_2_WRITE_THEN_READ: cover (|rd_q);
    end
`ifdef DMARB_SRAM_MODEL
    always_ff @(posedge clk) begin
        if (defined && live_q[2]) begin
            DMARB_ENV_SRAM_1_ZERO: cover (ordered_read_q && cell_read_q && !cell_return_q);
            DMARB_ENV_SRAM_1_ONE: cover (ordered_read_q && cell_read_q && cell_return_q);
            DMARB_ORDER_1_DIFFERENT: cover (ordered_read_q && adjacent_rd_q && (|last_writer_q) &&
                (|(ordered_reader_q & ~last_writer_q)));
        end
    end
`endif

    logic [19:0] cover_cfg_addr_q;
    logic [52:0] cfg_fields, ack_fields_q;
    logic reg_write_zero_q, reg_write_ones_q, reg_ones_seen_q;
    logic hold_pending_q, held_ack_q;
    assign cfg_fields = {cfg_we_i, cfg_addr_i, cfg_wdata_i};
    always_ff @(posedge clk) begin
        if (accepted)
            cover_cfg_addr_q <= cfg_addr_i;
        ack_fields_q <= cfg_fields;
        reg_write_zero_q <= control && cfg_we_i && !cfg_wdata_i[0] && !zero_busy;
        reg_write_ones_q <= control && cfg_we_i && (&cfg_wdata_i);
        if (!rst_n)
            reg_ones_seen_q <= 1'b0;
        else if (reg_write_ones_q && cfg_ack_o)
            reg_ones_seen_q <= 1'b1;
        else if (reg_read_q)
            reg_ones_seen_q <= 1'b0;
        hold_pending_q <= rst_n && cfg_req_i && !cfg_ack_o && (accepted || hold_pending_q);
        held_ack_q <= rst_n && cfg_req_i && cfg_ack_o;

        // Register acknowledgement can occur at t=2; memory at t=4.
        if (defined && rst_n && cfg_req_i) begin
            CFG_ENV_ADDR_1_FIRST: cover (cfg_addr_i == 20'h00000);
            CFG_ENV_ADDR_1_LAST: cover (cfg_addr_i == 20'h0fffc);
            CFG_ENV_ADDR_1_CONTROL: cover (cfg_addr_i == CONTROL);
            CFG_ENV_HOLD_1_WAIT: cover (hold_pending_q && !cfg_ack_o);
            CFG_ENV_HOLD_1_ACK: cover (hold_pending_q && cfg_ack_o);
        end
        if (defined) begin
            CFG_ENV_HOLD_2_RST: cover (!rst_n && !cfg_req_i && cfg_ack_o && hold_pending_q);
            CFG_ACK_1_REG: cover (control_q && cfg_ack_o);
            CFG_ACK_2_MEM: cover (cfg_ack_q && cfg_ack_o && cfg_age_q > AGE_W'(3));
            CFG_ACK_3_ABORT: cover (!rst_n && hold_pending_q && !cfg_ack_o);
            CFG_ONCE_1_IDENTICAL: cover (held_ack_q && accepted && cfg_fields == ack_fields_q);
            CFG_ONCE_1_DIFFERENT: cover (held_ack_q && accepted && cfg_fields != ack_fields_q);
            CFG_ONCE_2_RST: cover (held_ack_q && !rst_n && cfg_req_i && cfg_fields == ack_fields_q);
            CFG_ONCE_3_IDLE: cover (live_q[2] && $past(cfg_ack_o, 3) &&
                rst_n && !cfg_req_i && !cfg_ack_o &&
                $past(!cfg_req_i && !cfg_ack_o) && $past(!cfg_req_i && !cfg_ack_o, 2));
            CFG_RDATA_1_NONZERO: cover (cfg_ack_o && (|cfg_rdata_o) &&
                (reg_read_q || (cfg_ack_q && $past(cfg_read_q))));
            CFG_RDATA_2_WRITE: cover (cfg_ack_o && cfg_rdata_o == 0 &&
                ((control_q && !reg_read_q) || (cfg_ack_q && !$past(cfg_read_q))));
            CFG_RDATA_3_RST: cover (!rst_n && cfg_ack_o && cfg_rdata_o != 0 &&
                (reg_read_q || (cfg_ack_q && $past(cfg_read_q))));
            CFG_RAZ_WI_2_RESERVED: cover (reg_ones_seen_q && reg_read_q &&
                cfg_ack_o && cfg_rdata_o[31:1] == 0);
            DMARB_CFG_REG_2_WRITE_ZERO: cover (reg_write_zero_q && cfg_ack_o && !zero_busy);
            DMARB_CFG_2_FIRST: cover (cfg_ack_q && cfg_ack_o && cover_cfg_addr_q == 20'h00000);
            DMARB_CFG_2_LAST: cover (cfg_ack_q && cfg_ack_o && cover_cfg_addr_q == 20'h0fffc);
            DMARB_CFG_3_READ: cover (cfg_ack_q && cfg_ack_o && $past(cfg_read_q));
            DMARB_CFG_3_WRITE: cover (cfg_ack_q && cfg_ack_o && !$past(cfg_read_q));
        end
    end

    for (genvar w = 0; w < 4; w++) begin : gen_cover_word
        always_ff @(posedge clk)
            if (defined && rst_n)
                DMARB_CFG_1_WORD: cover (cfg_ack_q && cfg_ack_o && cover_cfg_addr_q[3:2] == 2'(w));
    end

    // NOT_COVERED CFG_RAZ_WI_1: Every aligned offset within the declared ranges is implemented.

    logic force_wide_waiter, only_wide_q, full_cfg_q, multiple_busy_q;
    always_comb begin
        force_wide_waiter = 1'b0;
        for (int i = 0; i < 12; i++)
            if (req[i] && wide[i] && addr[i][11:10] == cfg_bank[2:1])
                force_wide_waiter = 1'b1;
    end
    always_ff @(posedge clk) begin
        only_wide_q <= force_wide_waiter && !(|force_other_narrow);
        multiple_busy_q <= (active_logical & (active_logical - 4'd1)) != 0;
        if (!rst_n || cfg_ack_o)
            full_cfg_q <= 1'b0;
        else if (new_memory)
            full_cfg_q <= &req;
        else
            full_cfg_q <= full_cfg_q && (&req);

        // With t=1 acceptance, forced arbitration is no earlier than t=17,
        // its SRAM command t=18, and its acknowledgement t=20.
        if (defined && rst_n) begin
            DMARB_FORCE_1_LIMIT: cover (forced_q && cfg_exec && sram_ce_o[cfg_picked_bank_q]);
            DMARB_FORCE_2_NARROW: cover (forced_q && cfg_exec && (|(granted & force_other_q)));
            DMARB_FORCE_2_WIDE_ONLY: cover (forced_q && cfg_exec &&
                only_wide_q && !(|(granted & force_bank_q)));
            DMARB_FORCE_2_NARROW_CONTEST: cover (forced_q && cfg_exec &&
                (force_other_q & (force_other_q - 16'd1)) != 0 &&
                (|(granted & force_other_q)));
            DMARB_FORCE_3_MULTIPLE: cover (forced_q && cfg_exec &&
                multiple_busy_q && (|(granted & ~force_bank_q)));
            DMARB_CFG_BOUND_1_ALL: cover (full_cfg_q && (&req) && cfg_ack_o &&
                cfg_age_q == AGE_W'(STARVE_LIMIT + 3));
        end
    end

`ifdef DMARB_DIRECT_RESUME
    always_ff @(posedge clk) begin
        if (defined && resume_cfg_pending_q[1]) begin
            DMARB_ZERO_3_CFG_RESUME_GRANTED: cover (resume_cfg_ack_q[1] && cfg_ack_o);
            DMARB_ZERO_3_CFG_RESUME_BLOCKED: cover (!resume_cfg_ack_q[1] && !cfg_ack_o);
        end
    end
`endif
