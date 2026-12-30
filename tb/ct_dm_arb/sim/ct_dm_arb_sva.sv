// Assertions on the ports. The macros are described in tb/lib/sim/oxd_sva_pkg.sv.
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
module ct_dm_arb_sva import oxd_pkg::*; #(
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
    localparam logic [19:0] CONTROL = 20'h16010;
    bit failed;
    bit defined;
    bit have_requests;
    logic [11:0] previously_requested;
    bit cfg_pending;
    logic [52:0] cfg_saved;

    logic [11:0] core_bad;
    wire [52:0] cfg_payload = {cfg_we_i, cfg_addr_i, cfg_wdata_i};
    wire hold_bad = rst_n && cfg_pending && (!cfg_req_i || cfg_payload != cfg_saved);
    wire addr_bad = rst_n && cfg_req_i &&
                    (cfg_addr_i[1:0] != 0 || (cfg_addr_i >= 20'h10000 && cfg_addr_i != CONTROL));

    initial begin
        failed = 1'b0;
        defined = 1'b0;
        have_requests = 1'b0;
        cfg_pending = 1'b0;
    end

    for (genvar c = 0; c < 12; c++) begin : gen_core
        assign core_bad[c] = (core_req_i[c].req && core_req_i[c].wide && core_req_i[c].addr[0]) ||
                             (have_requests && !previously_requested[c] && core_req_i[c].commit);
        always_ff @(posedge clk)
            previously_requested[c] <= core_req_i[c].req;
    end

    logic [7:0] sram_bad;
    for (genvar k = 0; k < 8; k++) begin : gen_sram_rd
        logic [127:0] memory [DM_ROWS];
        bit [3:0] written [DM_ROWS];
        bit [3:0] check_word;
        logic [127:0] read_data;
        logic [3:0] wrong_word;

        initial begin
            check_word = '0;
            for (int row = 0; row < DM_ROWS; row++)
                written[row] = '0;
        end

        for (genvar w = 0; w < 4; w++) begin : gen_word
            assign wrong_word[w] =
                check_word[w] && sram_rdata_i[k][32*w+:32] != read_data[32*w+:32];
        end
        assign sram_bad[k] = |wrong_word;

        always @(posedge clk) begin
            check_word <= '0;
            if (sram_ce_o[k]) begin
                if (sram_we_o[k]) begin
                    for (int w = 0; w < 4; w++) begin
                        if (sram_wmask_o[k][w]) begin
                            written[sram_addr_o[k]][w] <= 1'b1;
                            memory[sram_addr_o[k]][32*w+:32] <= sram_wdata_o[k][32*w+:32];
                        end
                    end
                end else begin
                    check_word <= written[sram_addr_o[k]];
                    read_data <= memory[sram_addr_o[k]];
                end
            end
        end
    end

    always_ff @(posedge clk) begin
        have_requests <= rst_n;
        if (!rst_n) begin
            defined <= 1'b1;
            cfg_pending <= 1'b0;
        end else begin
            if ((|core_bad) || (|sram_bad) || hold_bad || addr_bad)
                defined <= 1'b0;
            if (cfg_ack_o)
                cfg_pending <= 1'b0;
            else if (!cfg_pending && cfg_req_i) begin
                cfg_pending <= 1'b1;
                cfg_saved <= cfg_payload;
            end
        end
    end

    // Decode the input history into request footprints and an inclusive round-robin
    // search mask per logical bank. Isolating the lowest set bit implements the
    // priority choice without selecting or carrying any transaction payload.
    localparam int CLEAR_W = $clog2(DM_ROWS + 2);
    localparam int WAIT_W = $clog2(STARVE_LIMIT + 1);
    localparam int BOUND = STARVE_LIMIT + 3;
    localparam logic [CLEAR_W-1:0] LAST_CLEAR = CLEAR_W'(DM_ROWS + 1);
    localparam logic [WAIT_W-1:0] WAIT_MAX = WAIT_W'(STARVE_LIMIT);

    logic [15:0] requested, wide;
    logic [15:0][2:0] home;
    logic [7:0][15:0] demand, past_demand;
    logic [11:0][5:0] past_tag;
    logic [11:0] committed_now;
    logic [3:0][15:0] scan_q, scan, first_q, first;
    logic [15:0] executed_owner;

    logic [CLEAR_W-1:0] clear_age;
    logic cfg_busy, cfg_wait, cfg_read;
    logic [2:0] cfg_saved_bank;
    logic [1:0] cfg_word;
    logic [WAIT_W-1:0] cfg_wait_cycles;
    logic [2:0] cfg_grant_pipe;
    logic cfg_reg_ack;
    logic stopped_q;
    logic [31:0] read_expected, cfg_word_data;
    logic [7:0] conflict_expected;
    wire ack_due = cfg_reg_ack || cfg_grant_pipe[2];
    wire cfg_start = rst_n && cfg_req_i && !cfg_busy;
    wire cfg_start_mem = cfg_start && cfg_addr_i != CONTROL;
    wire cfg_start_reg = cfg_start && cfg_addr_i == CONTROL;
    wire cfg_waiting = cfg_wait || cfg_start_mem;
    wire [2:0] cfg_target = cfg_wait ? cfg_saved_bank : {cfg_addr_i[15:14], cfg_addr_i[4]};
    wire stopped = !rst_n || (clear_age != 0 && clear_age != LAST_CLEAR);
    wire force_slot = cfg_waiting && cfg_wait_cycles == WAIT_MAX;
    logic cfg_grant;

    for (genvar i = 0; i < 16; i++) begin : gen_footprint
        if (i < 12) begin : gen_core_pins
            assign requested[i] = core_req_i[i].req;
            assign home[i] = {core_req_i[i].addr[11:10], core_req_i[i].addr[0]};
            assign wide[i] = core_req_i[i].wide;
            assign committed_now[i] = core_req_i[i].commit && core_req_i[i].ctag == past_tag[i];
            always_ff @(posedge clk)
                past_tag[i] <= core_req_i[i].tag;
        end else begin : gen_dma_pins
            assign requested[i] = dma_req_i[i-12].req;
            assign home[i] = {dma_req_i[i-12].addr[11:10], dma_req_i[i-12].addr[0]};
            assign wide[i] = 1'b0;
        end
        for (genvar k = 0; k < 8; k++) begin : gen_bank
            assign demand[k][i] = requested[i] &&
                (home[i] == 3'(k) || (wide[i] && home[i] == (3'(k) ^ 3'b001)));
        end
    end
    assign executed_owner = {4'hF, committed_now};

    for (genvar b = 0; b < 4; b++) begin : gen_scan
        logic [15:0] candidates, suffix, selected;
        always_comb begin
            scan[b] = scan_q[b];
            for (int i = 0; i < 16; i++)
                if (first_q[b][i] && executed_owner[i])
                    scan[b] = 16'hFFFF << (i + 1);
        end
        assign candidates = demand[2*b] | demand[2*b+1];
        assign suffix = candidates & scan[b];
        assign selected = (suffix != 0) ? suffix : candidates;
        assign first[b] = (stopped || (force_slot && cfg_target[2:1] == 2'(b))) ?
                          16'b0 : selected & (~selected + 1'b1);
    end

    // With an ordinary priority, any narrow request to the target half occupies
    // it unless a wide first winner already does. Force reserves the target half.
    assign cfg_grant = cfg_waiting && !stopped &&
                       (force_slot || ((demand[cfg_target] & ~wide) == 0 &&
                                       (first[cfg_target[2:1]] & wide) == 0));

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            clear_age <= '0;
            cfg_busy <= 1'b0;
            cfg_wait <= 1'b0;
            cfg_read <= 1'b0;
            cfg_saved_bank <= '0;
            cfg_word <= '0;
            cfg_wait_cycles <= '0;
            cfg_grant_pipe <= '0;
            cfg_reg_ack <= 1'b0;
            stopped_q <= 1'b1;
            scan_q <= '1;
            first_q <= '0;
            past_demand <= '0;
            conflict_expected <= '0;
            read_expected <= '0;
            cfg_word_data <= '0;
        end else begin
            past_demand <= demand;
            for (int k = 0; k < 8; k++)
                conflict_expected[k] <= !stopped &&
                    ($countones(demand[k]) + int'(cfg_waiting && cfg_target == 3'(k))) >= 2;
            scan_q <= scan;
            first_q <= first;
            cfg_grant_pipe <= {cfg_grant_pipe[1:0], cfg_grant};
            cfg_reg_ack <= cfg_start_reg;
            stopped_q <= stopped;
            if (ack_due)
                cfg_busy <= 1'b0;
            if (cfg_start) begin
                cfg_busy <= 1'b1;
                cfg_saved_bank <= cfg_target;
                cfg_word <= cfg_addr_i[3:2];
                cfg_read <= !cfg_we_i;
            end
            if (cfg_start_reg)
                read_expected <= cfg_we_i ? 32'b0 : {31'b0, clear_age != 0};
            else
                read_expected <= '0;
            if (cfg_grant_pipe[1] && cfg_read)
                cfg_word_data <= sram_rdata_i[cfg_saved_bank][32*cfg_word+:32];
            else
                cfg_word_data <= '0;
            cfg_wait <= cfg_waiting && !cfg_grant;
            if (!cfg_waiting || cfg_grant)
                cfg_wait_cycles <= '0;
            else if (!stopped && cfg_wait_cycles != WAIT_MAX)
                cfg_wait_cycles <= cfg_wait_cycles + 1'b1;

            if (clear_age != 0)
                clear_age <= (clear_age == LAST_CLEAR) ? '0 : clear_age + 1'b1;
            else if (cfg_start_reg && cfg_we_i && cfg_wdata_i[0])
                clear_age <= 1;
        end
    end

    logic [11:0] granted_core;
    logic [3:0] granted_dma, prior_dma, wrote_dma, done_dma;
    for (genvar i = 0; i < 12; i++) begin : gen_core_grant
        assign granted_core[i] = core_rsp_o[i].gnt;
    end
    for (genvar i = 0; i < 4; i++) begin : gen_dma_grant
        assign granted_dma[i] = dma_rsp_o[i].gnt;
        assign done_dma[i] = dma_rsp_o[i].wdone;
        always_ff @(posedge clk) begin
            prior_dma[i] <= rst_n && dma_req_i[i].req && dma_rsp_o[i].gnt;
            wrote_dma[i] <= rst_n && dma_req_i[i].req && dma_req_i[i].we && dma_rsp_o[i].gnt;
        end
    end

    logic [7:0] unique_access, claimed, clear_write_ok;
    wire [15:0] observed = {prior_dma, granted_core};
    for (genvar k = 0; k < 8; k++) begin : gen_unique_access
        wire [17:0] claims = {clear_age >= 2,
            cfg_grant_pipe[0] && cfg_saved_bank == 3'(k),
            observed & executed_owner & past_demand[k]};
        assign unique_access[k] = $onehot0(claims);
        assign claimed[k] = |claims;
        assign clear_write_ok[k] = sram_ce_o[k] && sram_we_o[k] &&
            sram_addr_o[k] == (9'(clear_age) - 9'd2) &&
            sram_wmask_o[k] == 4'hf && sram_wdata_o[k] == 128'b0;
    end

    logic [15:0] alone;
    logic [11:0] core_rate_due;
    for (genvar i = 0; i < 16; i++) begin : gen_alone
        localparam logic [15:0] SELF = 16'b1 << i;
        logic [15:0] rivals;
        assign rivals = demand[home[i]] | (wide[i] ? demand[home[i] ^ 3'b001] : 16'b0);
        assign alone[i] = !stopped && requested[i] && (rivals & ~SELF) == 0 &&
                          !(cfg_waiting && demand[cfg_target][i]);
    end

    // At the first-winner checkpoint the current request must get a grant.
    // An earlier filler grant may belong to a different request on this port.
    logic [15:0] reached, fair_due;
    for (genvar i = 0; i < 16; i++) begin : gen_fair
        assign reached[i] = first[home[i][2:1]][i];
    end

    localparam int BOUND_W = $clog2(BOUND + 1);
    logic [BOUND_W-1:0] remaining;
    logic bound_waiting;
    always_ff @(posedge clk) begin
        core_rate_due <= alone[11:0];
        fair_due <= rst_n ? reached : '0;

        if (!rst_n || cfg_ack_o) begin
            remaining <= '0;
            bound_waiting <= 1'b0;
        end else if (cfg_start_mem) begin
            remaining <= BOUND_W'(stopped ? BOUND : BOUND - 1);
            bound_waiting <= 1'b1;
        end else if (bound_waiting && !stopped && remaining != 0) begin
            remaining <= remaining - 1'b1;
        end
    end

    `OXD_ASSERT(DMARB_WDONE, 1'b1, done_dma == wrote_dma)
    `OXD_ASSERT(DMARB_ONE, rst_n && !(|core_bad), (&unique_access) && sram_ce_o == claimed)
    `OXD_ASSERT(DMARB_FULL_RATE, (|core_rate_due) || (|alone[15:12]),
        ((granted_core & core_rate_due) == core_rate_due) &&
        ((|core_bad) || hold_bad || addr_bad || (granted_dma & alone[15:12]) == alone[15:12]))
    `OXD_ASSERT(DMARB_FAIR, |fair_due, (observed & fair_due) == fair_due)
    `OXD_ASSERT(DMARB_CFG_BOUND, rst_n && bound_waiting && remaining == 0, cfg_ack_o)
    `OXD_ASSERT(DMARB_CONF, 1'b1, conf_o == conflict_expected)
    `OXD_ASSERT(DMARB_RST, !rst_n && !(|core_bad) && !hold_bad && !addr_bad,
        (sram_ce_o == 0) && (granted_dma == 0))
    `OXD_ASSERT(DMARB_ZERO, rst_n && clear_age >= 2 && !(|core_bad), &clear_write_ok)
    `OXD_ASSERT(DMARB_ZERO_STOP, stopped && !(|core_bad) && !hold_bad && !addr_bad,
        granted_dma == 0)
    `OXD_ASSERT(DMARB_ZERO_STOP_CORE, stopped_q, granted_core == 0)
    `OXD_ASSERT(CFG_ACK, 1'b1, cfg_ack_o == ack_due)
    `OXD_ASSERT(CFG_RDATA, 1'b1, cfg_rdata_o == (read_expected | cfg_word_data))

    `OXD_ENV(DMARB_ENV_CORE, 1'b1, !(|core_bad))
    `OXD_ENV(DMARB_ENV_SRAM, 1'b1, !(|sram_bad))
    `OXD_ENV(CFG_ENV_HOLD, rst_n && cfg_pending, !hold_bad)
    `OXD_ENV(CFG_ENV_ADDR, rst_n && cfg_req_i, !addr_bad)
endmodule

bind ct_dm_arb ct_dm_arb_sva #(.STARVE_LIMIT(STARVE_LIMIT), .DM_ROWS(DM_ROWS)) sva (.*);
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
