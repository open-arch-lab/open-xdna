// Reference model and assertions on the ports.
/* verilator lint_off UNUSEDSIGNAL */
module ct_dm_arb_checks import oxd_pkg::*; #(
    parameter int STARVE_LIMIT = 16,
    parameter int DM_ROWS = 512
) (
    input logic clk,
    input logic rst_n,
    input oxd_dm_req_t [11:0] core_req_i,
    input oxd_dm_rsp_t [11:0] core_rsp_o,
    input oxd_bank_req_t [3:0] dma_req_i,
    input oxd_bank_rsp_t [3:0] dma_rsp_o,
    input logic [7:0] sram_ce_o,
    input logic [7:0] sram_we_o,
    input logic [7:0][8:0] sram_addr_o,
    input logic [7:0][3:0] sram_wmask_o,
    input logic [7:0][127:0] sram_wdata_o,
    input logic [7:0][127:0] sram_rdata_i,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o,
    input logic [7:0] conf_o
);
    // 1 after the first cycle in which every reset is active.
    logic defined;
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    // Outputs that come from registers have their reset values after such a cycle.
    logic reset_q = 1'b0;
    always @(posedge clk) begin
        reset_q <= !rst_n;
        if (reset_q)
            DMARB_RST_PORTS: assert (
                cfg_ack_o == '0 &&
                cfg_rdata_o == '0 &&
                conf_o == '0);
    end

    // End-of-cycle samples for a request presented in cycle t:
    // t: core req/we/wide/addr/wmask/tag/wdata, DMA request and configuration
    //    acceptance fields; DMA grant is already visible.
    // t+1: core commit/ctag, core grant/tag, DMA write completion and SRAM command.
    // t+2: SRAM data and core/DMA read response. Configuration captures the word
    //      here, then responds at t+3, relative to configuration arbitration.
    // rst_n is sampled each cycle. Registered responses due on a reset cycle
    // are still visible. Commands and new grants are suppressed on that cycle.

    localparam logic [19:0] CONTROL = 20'h16010;
    localparam int WAIT_W = $clog2(STARVE_LIMIT + 1);
    localparam int AGE_W = $clog2(STARVE_LIMIT + 5);

    localparam int CFG_FIRST [0:1] = '{0, 32'h16010};
    localparam int CFG_LAST [0:1] = '{32'hfffc, 32'h16010};

    logic accepted;
    oxd_cfg_port_checks #(
        .FIXED_ACK(0), .NUM_RANGE(2),
        .ADDR_FIRST(CFG_FIRST), .ADDR_LAST(CFG_LAST)
    ) cfg_port (
        .clk, .rst_n, .defined, .cfg_req_i, .cfg_we_i, .cfg_addr_i,
        .cfg_wdata_i, .cfg_ack_o, .cfg_rdata_o, .accepted_o(accepted)
    );

    logic [15:0] req, wide, we, granted, executed;
    logic [15:0][11:0] addr, addr_q;
    logic [15:0] req_q, wide_q, we_q, rd_q;
    logic [15:12] dma_grant_q;
    logic [15:0][11:0] rd_addr_q;
    logic [11:0][5:0] tag_q, rtag_q;
    logic [3:0] dma_wdone_q;

    // An arbitrary bit in a physical-bank row, and an arbitrary SRAM location.
    logic [6:0] watch_bit;
    logic [2:0] watch_bank;
    logic [8:0] watch_row;
    always_ff @(posedge clk) begin
        watch_bit <= watch_bit;
        watch_bank <= watch_bank;
        watch_row <= watch_row;
    end

    logic [15:0][7:0] mask, mask_q;
    for (genvar i = 0; i < 16; i++) begin : gen_request
        if (i < 12) begin : gen_core
            assign req[i] = core_req_i[i].req;
            assign wide[i] = core_req_i[i].wide;
            assign we[i] = core_req_i[i].we;
            assign addr[i] = core_req_i[i].addr;
            assign mask[i] = core_req_i[i].wmask;
            assign granted[i] = core_rsp_o[i].gnt;
            assign executed[i] = rst_n && granted[i] && core_req_i[i].commit &&
                (core_req_i[i].ctag == tag_q[i]);
            always_ff @(posedge clk) begin
                tag_q[i] <= core_req_i[i].tag;
                rtag_q[i] <= tag_q[i];
                if (defined) begin
                    DMARB_ENV_CORE: assume (!rst_n || !req[i] || !wide[i] || !addr[i][0]);
                    if (!reset_q)
                        DMARB_ENV_CORE_COMMIT: assume (req_q[i] || !core_req_i[i].commit);
                end
            end
        end else begin : gen_dma
            localparam int C = i - 12;
            assign req[i] = dma_req_i[C].req;
            assign wide[i] = 1'b0;
            assign we[i] = dma_req_i[C].we;
            assign addr[i] = dma_req_i[C].addr;
            assign mask[i] = {2{dma_req_i[C].wmask}};
            assign granted[i] = dma_grant_q[i];
            assign executed[i] = rst_n && granted[i];
            always_ff @(posedge clk) begin
                dma_grant_q[i] <= rst_n && dma_rsp_o[C].gnt;
                dma_wdone_q[C] <= rst_n && dma_rsp_o[C].gnt && we[i];
                if (defined) begin
                    DMARB_DMA_GNT_IDLE: assert (!dma_rsp_o[C].gnt || (rst_n && req[i]));
                    DMARB_WDONE: assert (dma_rsp_o[C].wdone == dma_wdone_q[C]);
                end
            end
        end
    end

    logic clear_pending_q, first_clear_row_q, zero_busy;
    logic [8:0] last_observed_row_q;
    logic stopped, last_clear, clearing, start_clear, observed_clear;
    logic [8:0] zero_row;
    logic control, control_q, new_memory, waiting_q, cfg_waiting, cfg_offered_q, cfg_claimed;
    logic [2:0] cfg_bank, cfg_picked_bank_q;
    logic [1:0] cfg_picked_word_q;
    logic cfg_picked_we_q, cfg_picked_bit_q;
    logic [8:0] cfg_picked_row_q;
    logic cfg_exec, cfg_ret_q, cfg_read_q, cfg_ack_q;
    logic [7:0][15:0] bank_granted;
    logic cfg_return_bit_q, cfg_return_read_q, reg_read_q, reg_busy_q;
    logic [WAIT_W-1:0] waited_q, waited;
    logic forced, forced_q;
    logic [15:0] force_other_narrow, force_other_q, force_bank_q;
    always_comb begin
        for (int i = 0; i < 16; i++)
            force_other_narrow[i] = req[i] && !wide[i] &&
                addr[i][11:10] == cfg_bank[2:1] && addr[i][0] != cfg_bank[0];
    end
    logic [15:0] conflict_requests;
    logic cfg_conflict, conf_q;
    for (genvar i = 0; i < 16; i++) begin : gen_conflict_request
        assign conflict_requests[i] = req[i] && addr[i][11:10] == watch_bank[2:1] &&
            (wide[i] || addr[i][0] == watch_bank[0]);
    end
    assign cfg_conflict = cfg_waiting && cfg_bank == watch_bank;
    logic last_clear_q;

    // The last row still writes while arbitration is already enabled.
`ifdef DMARB_DIRECT_RESUME
    // The driver first raises this control write on an idle configuration port.
    // Count the sweep from that request through the enabled final row.
    localparam int SWEEP_AGE_W = $clog2(DM_ROWS + 2);
    localparam logic [SWEEP_AGE_W-1:0] LAST_SWEEP_AGE = SWEEP_AGE_W'(DM_ROWS + 1);
    logic [SWEEP_AGE_W-1:0] sweep_age_q;
    logic clear_request, clear_request_q;
    assign clear_request = rst_n && cfg_req_i && cfg_addr_i == CONTROL &&
        cfg_we_i && cfg_wdata_i[0];
    always_ff @(posedge clk) begin
        clear_request_q <= clear_request;
        if (!rst_n || last_clear)
            sweep_age_q <= '0;
        else if (zero_busy)
            sweep_age_q <= sweep_age_q + 1'b1;
        else if (clear_request && !clear_request_q)
            sweep_age_q <= SWEEP_AGE_W'(1);
    end
    assign last_clear = sweep_age_q == LAST_SWEEP_AGE;
    assign zero_busy = sweep_age_q != 0;
`elsif DMARB_FORCE_SEQUENCE
    // This directed test only presents data-memory configuration requests.
    assign last_clear = 1'b0;
    assign zero_busy = 1'b0;
`else
    assign last_clear = clearing && sram_addr_o[0] == 9'(DM_ROWS - 1);
    assign zero_busy = clear_pending_q || clearing;
`endif
    assign stopped = !rst_n || (zero_busy && !last_clear);
    // Configuration can access only one bank. All eight banks active in the
    // absence of a core or DMA grant is a sweep command.
    assign observed_clear = (&sram_ce_o) && !(|granted);
    // The start request anchors the sequence. The observed command must
    // advance one row from the previous command, independently of its bank.
    // A missing, unexpected, or early last command fails on the same cycle.
    assign zero_row = first_clear_row_q ? 9'd0 : last_observed_row_q + 9'd1;
    assign control = accepted && cfg_addr_i == CONTROL;
    assign new_memory = accepted && cfg_addr_i[19:16] == 0;
    assign start_clear = control && cfg_we_i && cfg_wdata_i[0] && !zero_busy;
    assign cfg_bank = {cfg_addr_i[15:14], cfg_addr_i[4]};
    // Decode only the target bank. This is occupation at arbitration, even
    // when the core grant is later cancelled at execution.
    logic [15:0] cfg_bank_grants;
    for (genvar i = 0; i < 16; i++) begin : gen_cfg_claim
        assign cfg_bank_grants[i] = granted[i] && addr_q[i][11:10] == cfg_picked_bank_q[2:1] &&
            (wide_q[i] || addr_q[i][0] == cfg_picked_bank_q[0]);
    end
    assign cfg_claimed = |cfg_bank_grants;
    assign cfg_exec = cfg_offered_q && !cfg_claimed;
    assign cfg_waiting = new_memory || (waiting_q && !cfg_exec);
    // Count a miss from grant history. The configuration bank was occupied
    // even if a core grant was voided at execution. No request can accumulate
    // wait credit before a serialized configuration start-of-clear command.
    assign waited = (!rst_n || !cfg_offered_q || !cfg_claimed) ? '0 :
        waited_q + WAIT_W'(waited_q != WAIT_W'(STARVE_LIMIT));
`ifdef DMARB_DIRECT_RESUME
    // The directed clear begins before any memory request, and the five
    // checked cycles at the end of the sweep cannot accumulate 16 misses.
    assign forced = 1'b0;
`elsif DMARB_FORCE_SEQUENCE
    // The directed prefix blocks the configuration bank for STARVE_LIMIT
    // cycles. Anchor the forced decision to its request, not to DUT grants.
    logic [STARVE_LIMIT-1:0] force_schedule_q;
    always_ff @(posedge clk)
        force_schedule_q <= rst_n ?
            {force_schedule_q[STARVE_LIMIT-2:0], cfg_req_i && !$past(cfg_req_i)} : '0;
    assign forced = force_schedule_q[STARVE_LIMIT-1];
`else
    assign forced = cfg_waiting && waited == WAIT_W'(STARVE_LIMIT);
`endif

    always_ff @(posedge clk) begin
        req_q <= req;
        we_q <= we;
        wide_q <= wide;
        addr_q <= addr;
        mask_q <= mask;
        rd_q <= executed & ~we_q;
        rd_addr_q <= addr_q;
        clear_pending_q <= start_clear;
        first_clear_row_q <= rst_n && clear_pending_q;
        clearing <= rst_n && (clear_pending_q ||
            (observed_clear && sram_addr_o[0] != 9'(DM_ROWS - 1)));
        last_observed_row_q <= sram_addr_o[0];

        last_clear_q <= rst_n && last_clear;
        waiting_q <= rst_n && cfg_waiting;
        cfg_offered_q <= !stopped && cfg_waiting;
        cfg_picked_we_q <= cfg_we_i;
        cfg_picked_bank_q <= cfg_bank;
        cfg_picked_word_q <= cfg_addr_i[3:2];
        cfg_picked_row_q <= cfg_addr_i[13:5];
        cfg_picked_bit_q <= cfg_wdata_i[watch_bit[4:0]];
        cfg_ret_q <= rst_n && cfg_exec;
        cfg_read_q <= rst_n && cfg_exec && !cfg_picked_we_q;
        cfg_ack_q <= rst_n && cfg_ret_q;
        reg_read_q <= control && !cfg_we_i;
        reg_busy_q <= zero_busy;
        conf_q <= !stopped && ((cfg_conflict && (|conflict_requests)) ||
            ((conflict_requests & (conflict_requests - 16'd1)) != '0));
        forced_q <= !stopped && forced;
        force_other_q <= force_other_narrow;
        for (int i = 0; i < 16; i++)
            force_bank_q[i] <= addr[i][11:10] == cfg_bank[2:1];

        waited_q <= waited;

        if (defined) begin
            DMARB_RST: assert (rst_n || sram_ce_o == '0);
            DMARB_CFG_ACK: assert (!cfg_ack_q || cfg_ack_o);
            DMARB_CFG_ACK_WAIT: assert (!waiting_q || !cfg_ack_o);
            if (reg_read_q)
                CFG_RAZ_WI: assert (cfg_rdata_o[31:1] == '0);
        end
    end

    // On a data-memory read ACK, the SRAM word was available one cycle
    // earlier. The requester still held the address on that cycle, even
    // when the ACK itself falls on the first reset cycle. ACK timing and
    // the identity of the SRAM command are checked in separate tasks.
    always_ff @(posedge clk) begin
        cfg_return_read_q <= rst_n && cfg_req_i && !cfg_we_i && cfg_addr_i[19:16] == 0 &&
            cfg_bank == watch_bank && cfg_addr_i[3:2] == watch_bit[6:5];
        cfg_return_bit_q <= sram_rdata_i[watch_bank][watch_bit];
        if (defined && cfg_ack_o && cfg_return_read_q)
            DMARB_CFG_RDATA: assert (cfg_rdata_o[watch_bit[4:0]] == cfg_return_bit_q);
    end

    logic [3:0][3:0] base_q, position;
    logic [3:0][15:0] first;
    logic [3:0][3:0] winner_q;
    logic [3:0] winner_valid_q;
    logic [7:0][15:0] selected;
    logic [15:0] pick, pick_q;
    logic [3:0] dma_now, expected_dma;
    logic resume_cfg_pick_q, resume_cfg_offer_q;
    logic resume_cfg_waiting;
    logic [15:0] pointer_executed;
    logic [1:0] resume_cfg_ack_q, resume_cfg_pending_q;
`ifdef DMARB_DIRECT_RESUME
    assign resume_cfg_waiting = cfg_req_i && cfg_addr_i[19:16] == 0;
`else
    assign resume_cfg_waiting = cfg_waiting;
`endif
`ifdef DMARB_REFERENCE_COMMIT
    // Seed winners advance the reference pointer using the input commit and
    // the expected grant and tag.
    for (genvar i = 0; i < 12; i++) begin : gen_reference_commit
        assign pointer_executed[i] = rst_n && pick_q[i] && core_req_i[i].commit &&
            core_req_i[i].ctag == tag_q[i];
    end
    assign pointer_executed[15:12] = rst_n ? pick_q[15:12] : '0;
`else
    assign pointer_executed = executed;
`endif
    logic [2:0] stopped_cfg_q = '0;

    function automatic logic [15:0] first_from(
        input logic [15:0] candidates, input logic [15:0] upper
    );
        logic [15:0] segment;
        segment = (|(candidates & upper)) ? candidates & upper : candidates;
        return segment & (16'b0 - segment);
    endfunction

    for (genvar b = 0; b < 4; b++) begin : gen_pick
        logic [15:0] candidates, narrow_even, narrow_odd, upper, first_even, first_odd;
        logic force_here, wide_first;
        always_comb begin
            position[b] = (winner_valid_q[b] && pointer_executed[winner_q[b]]) ?
                winner_q[b] + 1'b1 : base_q[b];
            upper = 16'hffff << position[b];
            for (int i = 0; i < 16; i++) begin
                candidates[i] = req[i] && addr[i][11:10] == 2'(b);
                narrow_even[i] = candidates[i] && !wide[i] && !addr[i][0];
                narrow_odd[i] = candidates[i] && !wide[i] && addr[i][0];
            end
            force_here = forced && cfg_bank[2:1] == 2'(b);
            first[b] = (!stopped && !force_here) ? first_from(candidates, upper) : '0;
            wide_first = |(first[b] & wide);
            first_even = first[b] & narrow_even;
            first_odd = first[b] & narrow_odd;
            selected[2*b] = '0;
            selected[2*b+1] = '0;
            if (!stopped) begin
                if (wide_first) begin
                    selected[2*b] = first[b];
                    selected[2*b+1] = first[b];
                end else begin
                    if (!force_here || cfg_bank[0])
                        selected[2*b] = (|first_even) ? first_even : first_from(narrow_even, upper);
                    if (!force_here || !cfg_bank[0])
                        selected[2*b+1] = (|first_odd) ? first_odd : first_from(narrow_odd, upper);
                end
            end
        end
        always_ff @(posedge clk) begin
            base_q[b] <= rst_n ? position[b] : '0;
            winner_valid_q[b] <= |first[b];
            for (int i = 0; i < 16; i++)
                if (first[b][i])
                    winner_q[b] <= 4'(i);
        end
    end

    always_comb begin
        pick = '0;
        for (int k = 0; k < 8; k++)
            pick |= selected[k];
    end
    assign expected_dma = pick[15:12];

    for (genvar c = 0; c < 4; c++) begin : gen_dma_output
        assign dma_now[c] = dma_rsp_o[c].gnt;
    end

    logic normal_q, zero_stopped_q;
`ifdef DMARB_RESUME_FOLLOWUP
    logic first_after_sweep_q;
    always_ff @(posedge clk) begin
        first_after_sweep_q <= rst_n && last_clear_q;
        if (defined && last_clear_q)
            DMARB_ZERO_RESUME_NEXT_DMA: assert (dma_now == expected_dma);
        if (defined && first_after_sweep_q)
            DMARB_ZERO_RESUME_NEXT_CORE: assert (granted[11:0] == pick_q[11:0]);
    end
`endif
    always_ff @(posedge clk) begin
        pick_q <= pick;
        resume_cfg_offer_q <= last_clear && rst_n && resume_cfg_waiting;
        resume_cfg_pick_q <= last_clear && rst_n && resume_cfg_waiting && !(|selected[cfg_bank]);
        resume_cfg_ack_q <= {rst_n && resume_cfg_ack_q[0], rst_n && resume_cfg_pick_q};
        resume_cfg_pending_q <= {rst_n && resume_cfg_pending_q[0], rst_n && resume_cfg_offer_q};
        stopped_cfg_q <= {stopped_cfg_q[1:0], defined && rst_n && stopped};
        normal_q <= !stopped;
        zero_stopped_q <= rst_n && stopped;
        if (defined) begin
            if (zero_stopped_q)
                DMARB_ZERO_STOP_CORE: assert (granted[11:0] == '0);
            if (rst_n && stopped)
                DMARB_ZERO_STOP_DMA: assert (dma_now == '0);
            if (stopped_cfg_q[2] && !control_q)
                DMARB_ZERO_STOP_CFG: assert (!cfg_ack_o);
            if (last_clear)
                DMARB_ZERO_RESUME_DMA: assert (dma_now == expected_dma);
            if (last_clear_q)
                DMARB_ZERO_RESUME_CORE: assert (granted[11:0] == pick_q[11:0]);
            if (resume_cfg_pending_q[1])
                DMARB_ZERO_RESUME_CFG_ACK: assert (cfg_ack_o == resume_cfg_ack_q[1]);
            DMARB_PICK_REQUEST: assert (!(|(granted & ~req_q)) && (!reset_q || granted == '0));
            DMARB_CONF: assert (conf_o[watch_bank] == conf_q);
        end
    end

    for (genvar i = 0; i < 16; i++) begin : gen_response
        logic alone, single;
        always_comb begin
            alone = req[i];
            for (int j = 0; j < 16; j++)
                if (i != j && req[j] && addr[j][11:10] == addr[i][11:10] &&
                    (wide[i] || wide[j] || addr[i][0] == addr[j][0]))
                    alone = 1'b0;
            single = alone && !stopped;
            if (cfg_waiting && cfg_bank[2:1] == addr[i][11:10] &&
                (wide[i] || cfg_bank[0] == addr[i][0]))
                single = 1'b0;
        end
        logic single_q;
        always_ff @(posedge clk) begin
            single_q <= single;
            if (defined && single_q)
                DMARB_FULL_RATE: assert (granted[i]);
        end
        if (i < 12) begin : gen_core
            always_ff @(posedge clk) begin
                if (defined) begin
                    if (granted[i])
                        DMARB_GNT_TAG: assert (core_rsp_o[i].gtag == tag_q[i]);
                    DMARB_RD_CORE: assert (core_rsp_o[i].rvalid == rd_q[i]);
                    if (rd_q[i])
                        DMARB_RD_TAG: assert (core_rsp_o[i].rtag == rtag_q[i]);
                end
            end
            for (genvar h = 0; h < 2; h++) begin : gen_half
                always_ff @(posedge clk) begin
                    if (defined && rd_q[i] && ($past(wide_q[i]) || rd_addr_q[i][0] == 1'(h)))
                        DMARB_RD_CORE_DATA: assert (
                            core_rsp_o[i].rdata[{1'(h), watch_bit}] ==
                            sram_rdata_i[{rd_addr_q[i][11:10], 1'(h)}][watch_bit]);
                end
            end
        end else begin : gen_dma
            localparam int C = i - 12;
            always_ff @(posedge clk) begin
                if (defined) begin
                    DMARB_RD_DMA: assert (dma_rsp_o[C].rvalid == rd_q[i]);
                    if (rd_q[i])
                        DMARB_RD_DMA_DATA: assert (dma_rsp_o[C].rdata[watch_bit] ==
                            sram_rdata_i[{rd_addr_q[i][11:10], rd_addr_q[i][0]}][watch_bit]);
                end
            end
        end
    end

    logic [7:0][15:0] bank_exec;
    logic [7:0] ordinary_we, clear_data_bits;
    logic [7:0][8:0] ordinary_row;
    logic [7:0][3:0] ordinary_mask;
    for (genvar k = 0; k < 8; k++) begin : gen_sram
        localparam bit ODD = (k % 2) != 0;
        logic cfg_here;
        logic [17:0] slot_users;
        assign cfg_here = cfg_exec && cfg_picked_bank_q == 3'(k);
        assign slot_users = {clearing, cfg_here, bank_exec[k]};
        assign clear_data_bits[k] = sram_we_o[k] && sram_wmask_o[k][watch_bit[6:5]] &&
            sram_wdata_o[k][watch_bit];
        if (k != 0) begin : gen_clear_row
            always_ff @(posedge clk)
                if (defined && rst_n && observed_clear)
                    DMARB_ZERO_SAME_ROW: assert (sram_addr_o[k] == sram_addr_o[0]);
        end
        always_comb begin
            ordinary_we[k] = 1'b0;
            ordinary_row[k] = '0;
            ordinary_mask[k] = '0;
            for (int i = 0; i < 16; i++) begin
                bank_granted[k][i] = granted[i] && addr_q[i][11:10] == 2'(k/2) &&
                    (wide_q[i] || addr_q[i][0] == ODD);
                bank_exec[k][i] = bank_granted[k][i] && executed[i];
                if (bank_granted[k][i]) begin
                    ordinary_we[k] |= we_q[i];
                    ordinary_row[k] |= addr_q[i][9:1];
                    ordinary_mask[k] |= mask_q[i][4*int'(ODD)+:4];
                end
            end
        end
        always_ff @(posedge clk) begin
            if (defined)
                DMARB_ONE: assert ((!rst_n || (slot_users & (slot_users - 18'd1)) == '0) &&
                    (bank_granted[k] & (bank_granted[k] - 16'd1)) == '0);
            if (defined && rst_n) begin
                if (!clearing)
                    DMARB_ACC_IDLE: assert (!sram_ce_o[k] || cfg_here || (|bank_exec[k]));
                if (observed_clear) begin
                    DMARB_ZERO_COMMAND: assert (sram_we_o[k] && sram_wmask_o[k] == 4'hf);
                end
                if (|bank_exec[k]) begin
                    DMARB_ACC_ENABLE: assert (sram_ce_o[k]);
                    if (sram_ce_o[k]) begin
                        DMARB_ACC_COMMAND: assert (sram_we_o[k] == ordinary_we[k] &&
                            sram_addr_o[k] == ordinary_row[k]);
                        if (sram_we_o[k] && ordinary_we[k])
                            DMARB_ACC_MASK: assert (sram_wmask_o[k] == ordinary_mask[k]);
                    end
                end
                if (cfg_here) begin
                    DMARB_CFG_ENABLE: assert (sram_ce_o[k]);
                    if (sram_ce_o[k]) begin
                        DMARB_CFG_COMMAND: assert (sram_we_o[k] == cfg_picked_we_q &&
                            sram_addr_o[k] == cfg_picked_row_q);
                        if (sram_we_o[k] && cfg_picked_we_q) begin
                            DMARB_CFG_MASK: assert (sram_wmask_o[k] == (4'b1 << cfg_picked_word_q));
                            if (watch_bit[6:5] == cfg_picked_word_q && watch_bank == 3'(k) &&
                                sram_wmask_o[k][cfg_picked_word_q])
                                DMARB_CFG_WDATA: assert (sram_wdata_o[k][watch_bit] == cfg_picked_bit_q);
                        end
                    end
                end
            end
        end
    end

    logic resume_cfg_ce, resume_cfg_fields_valid;
    assign resume_cfg_ce = sram_ce_o[cfg_picked_bank_q];
    assign resume_cfg_fields_valid = resume_cfg_pick_q && resume_cfg_ce;
    always_ff @(posedge clk) begin
        if (defined && rst_n) begin
            if (resume_cfg_offer_q)
                DMARB_ZERO_RESUME_CFG_COMMAND: assert (
                    resume_cfg_ce == (resume_cfg_pick_q || (|bank_exec[cfg_picked_bank_q])) &&
                    (!resume_cfg_fields_valid || (sram_we_o[cfg_picked_bank_q] == cfg_picked_we_q &&
                        sram_addr_o[cfg_picked_bank_q] == cfg_picked_row_q)));
            // Each sweep row follows one stopped arbitration cycle. The saved
            // DMA grant and registered core grant describe that preceding cycle.
            // By DMARB_COMB they are independent of this cycle's rst_n, which
            // may suppress the SRAM command on the first reset cycle.
            DMARB_ZERO_SWEEP: assert (observed_clear == clearing);
            if (clearing)
                DMARB_ZERO_ROW: assert (sram_addr_o[0] == zero_row);
            if (observed_clear)
                DMARB_ZERO_DATA: assert (clear_data_bits == '0);
        end
    end

    // Pause the deadline during arbitration stops. A request accepted while
    // stopped is pending with zero eligible cycles elapsed.
    logic [AGE_W-1:0] cfg_age_q;
    logic bound_due;
    assign bound_due = cfg_age_q == AGE_W'(STARVE_LIMIT + 3);
    always_ff @(posedge clk) begin
        control_q <= control;
        if (!rst_n || cfg_ack_o)
            cfg_age_q <= '0;
        else if (new_memory)
            cfg_age_q <= AGE_W'(!stopped);
        else if ((waiting_q || cfg_age_q != 0) && !stopped && !bound_due)
            cfg_age_q <= cfg_age_q + 1'b1;

        if (defined) begin
            DMARB_CFG_REG: assert (!control_q || cfg_ack_o);
            if (reg_read_q)
                DMARB_CFG_REG_BUSY: assert (cfg_rdata_o[0] == reg_busy_q);
            CFG_ACK_SCHEDULE: assert (!cfg_ack_o || cfg_ack_q || control_q);
            if (forced_q) begin
                if (rst_n)
                    DMARB_FORCE: assert (!cfg_claimed && sram_ce_o[cfg_picked_bank_q]);
                DMARB_FORCE_OTHER: assert (!(|(granted & force_bank_q & ~force_other_q)) &&
                    ((|(granted & force_other_q)) == (|force_other_q)));
            end
            if (forced_q || $past(forced_q))
                DMARB_FORCE_PRIORITY: assert (granted == pick_q);
            if (bound_due)
                DMARB_CFG_BOUND: assert (cfg_ack_o);
        end
    end

    for (genvar b = 0; b < 4; b++) begin : gen_priority
        logic [15:0] blocked_wide_q;
        logic [11:0] core_target_q;
        logic [3:0] dma_target;
        for (genvar i = 0; i < 12; i++) begin : gen_core_target
            always_ff @(posedge clk)
                core_target_q[i] <= addr[i][11:10] == 2'(b);
        end
        for (genvar c = 0; c < 4; c++) begin : gen_dma_target
            assign dma_target[c] = addr[c+12][11:10] == 2'(b);
        end
        always_ff @(posedge clk) begin
            for (int i = 0; i < 16; i++)
                blocked_wide_q[i] <= req[i] && wide[i] && addr[i][11:10] == 2'(b) &&
                    (|first[b]) && !(|(first[b] & wide));
            if (defined) begin
                DMARB_PICK: assert (!(|(blocked_wide_q & granted)));
                if (!last_clear)
                    DMARB_DMA_GNT: assert ((dma_now & dma_target) == (expected_dma & dma_target));
                if (!last_clear_q && (normal_q || reset_q))
                    DMARB_GNT: assert ((granted[11:0] & core_target_q) ==
                        (pick_q[11:0] & core_target_q));
            end
        end
    end

    logic [3:0] watched_requester;
    logic watched_write_bit_q;
    logic [15:0] write_bits;
    for (genvar i = 0; i < 16; i++) begin : gen_write_bit
        if (i < 12) begin : gen_core
            assign write_bits[i] = core_req_i[i].wdata[{watch_bank[0], watch_bit}];
        end else begin : gen_dma
            assign write_bits[i] = dma_req_i[i-12].wdata[watch_bit];
        end
    end
    always_ff @(posedge clk) begin
        watched_write_bit_q <= write_bits[watched_requester];
        if (defined && bank_exec[watch_bank][watched_requester] &&
            we_q[watched_requester] && sram_ce_o[watch_bank] && sram_we_o[watch_bank] &&
            sram_wmask_o[watch_bank][watch_bit[6:5]] && mask_q[watched_requester][{watch_bank[0], watch_bit[6:5]}])
            DMARB_ACC_DATA: assert (sram_wdata_o[watch_bank][watch_bit] == watched_write_bit_q);
    end

    logic [3:0] distance, distance_q, watched_position, watched_position_q;
    logic [15:0] prior_candidates, prior_first, crossed;
    logic [1:0] watched_logical_bank;
    logic leads, leads_q;
    assign watched_logical_bank = addr[watched_requester][11:10];
    assign watched_position = position[watched_logical_bank];
    assign distance = watched_requester - watched_position;
    always_comb begin
        leads = req[watched_requester] && !stopped &&
            !(forced && cfg_bank[2:1] == watched_logical_bank);
        for (int i = 0; i < 16; i++) begin
            if (req[i] && addr[i][11:10] == watched_logical_bank &&
                (4'(i) - watched_position) < distance)
                leads = 1'b0;
            prior_candidates[i] = granted[i] &&
                addr_q[i][11:10] == addr_q[watched_requester][11:10];
        end
        prior_first = first_from(prior_candidates, 16'hffff << watched_position_q);
        for (int i = 0; i < 16; i++)
            crossed[i] = prior_first[i] && executed[i] &&
                (4'(i) - watched_position_q) >= distance_q;
    end
    always_ff @(posedge clk) begin
        watched_requester <= watched_requester;
        leads_q <= leads;
        distance_q <= distance;
        watched_position_q <= watched_position;
        if (defined && leads_q)
            DMARB_PTR: assert (granted[watched_requester]);
        if (defined && rst_n && !reset_q && req[watched_requester] && req_q[watched_requester] &&
            addr[watched_requester] == addr_q[watched_requester] &&
            wide[watched_requester] == wide_q[watched_requester] && !granted[watched_requester] &&
            !(forced_q && force_bank_q[watched_requester]))
            DMARB_FAIR: assert (!(|crossed));
    end

`ifdef DMARB_SRAM_MODEL
    logic cell_known_q = 1'b0;
    logic cell_bit_q, cell_read_q, cell_return_q;
    logic cell_address, cell_read;
    logic ordered_read_q;
    logic [15:0] last_writer_q, ordered_reader_q;

    assign cell_address = sram_ce_o[watch_bank] && sram_addr_o[watch_bank] == watch_row;
    assign cell_read = cell_address && !sram_we_o[watch_bank];

    always_ff @(posedge clk) begin
        if (cell_address && sram_we_o[watch_bank] && sram_wmask_o[watch_bank][watch_bit[6:5]]) begin
            cell_known_q <= 1'b1;
            cell_bit_q <= sram_wdata_o[watch_bank][watch_bit];
        end
        cell_read_q <= cell_read && cell_known_q;
        cell_return_q <= cell_bit_q;
        if (cell_read_q)
            DMARB_ENV_SRAM: assume (sram_rdata_i[watch_bank][watch_bit] == cell_return_q);

        if (cell_address && sram_we_o[watch_bank] &&
            sram_wmask_o[watch_bank][watch_bit[6:5]])
            last_writer_q <= bank_exec[watch_bank];
        ordered_read_q <= defined && cell_read && cell_known_q && (|bank_exec[watch_bank]);
        ordered_reader_q <= bank_exec[watch_bank];
    end
    for (genvar i = 0; i < 12; i++) begin : gen_order_core
        always_ff @(posedge clk)
            if (defined && ordered_read_q && ordered_reader_q[i])
                DMARB_ORDER_CORE: assert (core_rsp_o[i].rvalid &&
                    core_rsp_o[i].rdata[{watch_bank[0], watch_bit}] == cell_return_q);
    end
    for (genvar c = 0; c < 4; c++) begin : gen_order_dma
        always_ff @(posedge clk)
            if (defined && ordered_read_q && ordered_reader_q[c+12])
                DMARB_ORDER_DMA: assert (dma_rsp_o[c].rvalid &&
                    dma_rsp_o[c].rdata[watch_bit] == cell_return_q);
    end
    logic [1:0] cfg_cell_read_q, cfg_cell_bit_q;
    always_ff @(posedge clk) begin
        cfg_cell_read_q <= rst_n ? {cfg_cell_read_q[0],
            cell_read && cell_known_q && cfg_exec && !cfg_picked_we_q &&
            cfg_picked_bank_q == watch_bank && cfg_picked_row_q == watch_row &&
            cfg_picked_word_q == watch_bit[6:5]} : '0;
        cfg_cell_bit_q <= {cfg_cell_bit_q[0], cell_bit_q};
        // DMARB_CFG_RDATA proves the remaining step from this SRAM sample
        // to the port. Check that its sample and selector are the ones
        // belonging to the ordered read, including after a reset or sweep.
        if (defined && cfg_cell_read_q[1])
            DMARB_ORDER_CFG: assert (cfg_ack_o && cfg_return_read_q &&
                cfg_return_bit_q == cfg_cell_bit_q[1]);
    end
`endif
`ifdef DMARB_COVERAGE
`include "coverage.svh"
`endif
endmodule

bind ct_dm_arb ct_dm_arb_checks #(.STARVE_LIMIT(STARVE_LIMIT), .DM_ROWS(DM_ROWS)) checks (.*);
/* verilator lint_on UNUSEDSIGNAL */
