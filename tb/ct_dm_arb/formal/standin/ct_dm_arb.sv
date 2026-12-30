/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
module ct_dm_arb import oxd_pkg::*; #(
    parameter int STARVE_LIMIT = 16,
    parameter int DM_ROWS = 512
) (
    input logic clk,
    input logic rst_n,
    input oxd_dm_req_t [11:0] core_req_i,
    output oxd_dm_rsp_t [11:0] core_rsp_o,
    input oxd_bank_req_t [3:0] dma_req_i,
    output oxd_bank_rsp_t [3:0] dma_rsp_o,
    output logic [7:0] sram_ce_o,
    output logic [7:0] sram_we_o,
    output logic [7:0][8:0] sram_addr_o,
    output logic [7:0][3:0] sram_wmask_o,
    output logic [7:0][127:0] sram_wdata_o,
    input logic [7:0][127:0] sram_rdata_i,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic [7:0] conf_o
);
    if (STARVE_LIMIT != 16) begin : gen_invalid_starve_limit
        $fatal(1, "STARVE_LIMIT must be one of 16");
    end
    if (DM_ROWS != 512) begin : gen_invalid_dm_rows
        $fatal(1, "DM_ROWS must be one of 512");
    end

    localparam logic [19:0] CONTROL = 20'h16010;
    localparam int ZERO_W = $clog2(DM_ROWS + 2);
    localparam int WAIT_W = $clog2(STARVE_LIMIT + 1);

    typedef struct packed {
        logic we;
        logic [8:0] row;
        logic [3:0] mask;
        logic [127:0] data;
    } bank_command_t;

    logic [15:0] requesting, wide, writing, permitted, executing;
    logic [15:0][11:0] address;
    logic [3:0][3:0] pointer_q, start;
    logic [3:0][15:0] first;
    logic [3:0][3:0] winner_q;
    logic [3:0] winner_valid_q;
    logic [7:0][15:0] owners, bank_grants;
    logic [15:0] grants, grants_q;
    logic [15:0][11:0] address_q;
    logic [15:0] writing_q, wide_q;
    logic [15:0][7:0] mask, mask_q;
    logic [15:0][255:0] payload, payload_q;
    logic [11:0][5:0] gtag_q, rtag_q;
    logic [15:0] read_q;
    logic [15:0][2:0] read_bank_q;
    logic [3:0] done_q;
    bank_command_t [7:0] command;
    logic [7:0] conflict;
    logic cfg_busy_q;
    logic cfg_waiting_q, cfg_offer_q, cfg_execute, cfg_return_q;
    logic [2:0] cfg_bank_q, cfg_return_bank_q;
    logic [1:0] cfg_word_q, cfg_return_word_q;
    logic [8:0] cfg_row_q;
    logic [31:0] cfg_write_data_q;
    logic cfg_write_q, cfg_return_read_q;
    logic [WAIT_W-1:0] wait_q, missed;
    logic [ZERO_W-1:0] age_q;
    logic cfg_new, cfg_control, cfg_waiting, cfg_force;
    logic [2:0] cfg_bank;
    logic stopped, clearing, cfg_claimed;
    logic [8:0] clear_row;

    function automatic logic [15:0] find_first(
        input logic [15:0] candidates, input logic [15:0] above
    );
        logic [15:0] eligible;
        eligible = (|(candidates & above)) ? candidates & above : candidates;
        return eligible & (16'b0 - eligible);
    endfunction

    assign cfg_new = rst_n && cfg_req_i && !cfg_ack_o && !cfg_busy_q;
    assign cfg_control = cfg_new && cfg_addr_i == CONTROL;
    assign cfg_waiting = (cfg_new && cfg_addr_i[19:16] == 0) ||
        (cfg_waiting_q && !cfg_execute);
    assign cfg_claimed = |bank_grants[cfg_bank_q];
    assign cfg_execute = cfg_offer_q && !cfg_claimed;
    assign missed = (!rst_n || !cfg_offer_q || !cfg_claimed) ? '0 :
        wait_q + WAIT_W'(wait_q != WAIT_W'(STARVE_LIMIT));
    assign cfg_bank = {cfg_addr_i[15:14], cfg_addr_i[4]};
    assign cfg_force = cfg_waiting && missed == WAIT_W'(STARVE_LIMIT);
    assign stopped = !rst_n || (age_q != 0 && age_q != ZERO_W'(DM_ROWS + 1));
    assign clearing = age_q >= 2;
    assign clear_row = 9'(age_q - 2);
    assign executing = rst_n ? grants_q & permitted : '0;

    for (genvar i = 0; i < 16; i++) begin : gen_request
        if (i < 12) begin : gen_core
            assign requesting[i] = core_req_i[i].req;
            assign writing[i] = core_req_i[i].we;
            assign wide[i] = core_req_i[i].wide;
            assign address[i] = core_req_i[i].addr;
            assign mask[i] = core_req_i[i].wmask;
            assign payload[i] = core_req_i[i].wdata;
            assign permitted[i] = core_req_i[i].commit && core_req_i[i].ctag == gtag_q[i];
            assign core_rsp_o[i].gnt = grants_q[i];
            assign core_rsp_o[i].gtag = gtag_q[i];
            assign core_rsp_o[i].rvalid = read_q[i];
            assign core_rsp_o[i].rtag = rtag_q[i];
            assign core_rsp_o[i].rdata[127:0] = sram_rdata_i[{read_bank_q[i][2:1], 1'b0}];
            assign core_rsp_o[i].rdata[255:128] = sram_rdata_i[{read_bank_q[i][2:1], 1'b1}];
        end else begin : gen_dma
            localparam int C = i - 12;
            assign requesting[i] = dma_req_i[C].req;
            assign writing[i] = dma_req_i[C].we;
            assign wide[i] = 1'b0;
            assign address[i] = dma_req_i[C].addr;
            assign mask[i] = {2{dma_req_i[C].wmask}};
            assign payload[i] = {2{dma_req_i[C].wdata}};
            assign permitted[i] = 1'b1;
            assign dma_rsp_o[C].gnt = grants[i];
            assign dma_rsp_o[C].wdone = done_q[C];
            assign dma_rsp_o[C].rvalid = read_q[i];
            assign dma_rsp_o[C].rdata = sram_rdata_i[read_bank_q[i]];
        end
    end

    for (genvar b = 0; b < 4; b++) begin : gen_arbiter
        logic [15:0] candidates, narrow_even, narrow_odd, above, first_even, first_odd;
        logic force_here, first_is_wide;
        always_comb begin
            start[b] = (winner_valid_q[b] && executing[winner_q[b]]) ?
                winner_q[b] + 1'b1 : pointer_q[b];
            above = 16'hffff << start[b];
            for (int i = 0; i < 16; i++) begin
                candidates[i] = requesting[i] && address[i][11:10] == 2'(b);
                narrow_even[i] = candidates[i] && !wide[i] && !address[i][0];
                narrow_odd[i] = candidates[i] && !wide[i] && address[i][0];
            end
            force_here = cfg_force && cfg_bank[2:1] == 2'(b);
            first[b] = (!stopped && !force_here) ? find_first(candidates, above) : '0;
            first_is_wide = |(first[b] & wide);
            first_even = first[b] & narrow_even;
            first_odd = first[b] & narrow_odd;
            owners[2*b] = '0;
            owners[2*b+1] = '0;
            if (!stopped) begin
                if (first_is_wide) begin
                    owners[2*b] = first[b];
                    owners[2*b+1] = first[b];
                end else begin
                    if (!force_here || cfg_bank[0])
                        owners[2*b] = (|first_even) ? first_even : find_first(narrow_even, above);
                    if (!force_here || !cfg_bank[0])
                        owners[2*b+1] = (|first_odd) ? first_odd : find_first(narrow_odd, above);
                end
            end
        end
        always_ff @(posedge clk) begin
            winner_valid_q[b] <= |first[b];
            for (int i = 0; i < 16; i++)
                if (first[b][i])
                    winner_q[b] <= 4'(i);
        end
    end

    always_comb begin
        grants = '0;
        for (int k = 0; k < 8; k++)
            grants |= owners[k];
    end

    for (genvar k = 0; k < 8; k++) begin : gen_bank
        localparam bit ODD = (k % 2) != 0;
        logic cfg_here;
        logic seen, collided;
        assign cfg_here = cfg_execute && cfg_bank_q == 3'(k);
        for (genvar i = 0; i < 16; i++) begin : gen_granted
            assign bank_grants[k][i] = grants_q[i] && address_q[i][11:10] == 2'(k/2) &&
                (wide_q[i] || address_q[i][0] == ODD);
        end
        always_comb begin
            seen = cfg_waiting && cfg_bank == 3'(k);
            collided = 1'b0;
            for (int i = 0; i < 16; i++) begin
                if (requesting[i] && address[i][11:10] == 2'(k/2) &&
                    (wide[i] || address[i][0] == ODD)) begin
                    collided |= seen;
                    seen = 1'b1;
                end
            end
            conflict[k] = !stopped && collided;
            command[k] = '0;
            for (int i = 0; i < 16; i++) begin
                if (bank_grants[k][i]) begin
                    command[k].we |= writing_q[i];
                    command[k].row |= address_q[i][9:1];
                    command[k].mask |= mask_q[i][4*int'(ODD)+:4];
                    command[k].data |= payload_q[i][128*int'(ODD)+:128];
                end
            end
            if (cfg_here) begin
                command[k].we = cfg_write_q;
                command[k].row = cfg_row_q;
                command[k].mask = 4'b0001 << cfg_word_q;
                command[k].data = {4{cfg_write_data_q}};
            end
        end

        assign sram_ce_o[k] = rst_n && (clearing || cfg_here || |(bank_grants[k] & permitted));
        assign sram_we_o[k] = clearing || command[k].we;
        assign sram_addr_o[k] = clearing ? clear_row : command[k].row;
        assign sram_wmask_o[k] = clearing ? '1 : command[k].mask;
        assign sram_wdata_o[k] = clearing ? '0 : command[k].data;
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            pointer_q <= '0;
            gtag_q <= '0;
            rtag_q <= '0;
            read_q <= '0;
            done_q <= '0;
            conf_o <= '0;
            cfg_busy_q <= 1'b0;
            cfg_waiting_q <= 1'b0;
            cfg_return_q <= 1'b0;
            cfg_ack_o <= 1'b0;
            cfg_rdata_o <= '0;
            wait_q <= '0;
            age_q <= '0;
        end else begin
            pointer_q <= start;
            conf_o <= conflict;
            cfg_ack_o <= cfg_control || cfg_return_q;
            cfg_rdata_o <= '0;
            if (cfg_control && !cfg_we_i) begin
                cfg_rdata_o[0] <= age_q != 0;
            end
            if (cfg_return_q && cfg_return_read_q)
                cfg_rdata_o <= sram_rdata_i[cfg_return_bank_q][32*cfg_return_word_q+:32];
            cfg_return_q <= cfg_execute;
            cfg_waiting_q <= cfg_waiting;
            if (cfg_new)
                cfg_busy_q <= 1'b1;
            else if (cfg_ack_o)
                cfg_busy_q <= 1'b0;
            wait_q <= missed;

            if (age_q == ZERO_W'(DM_ROWS + 1))
                age_q <= '0;
            else if (age_q != 0)
                age_q <= age_q + 1'b1;
            else if (cfg_control && cfg_we_i && cfg_wdata_i[0])
                age_q <= ZERO_W'(1);

            read_q <= executing & ~writing_q;
            done_q <= grants[15:12] & writing[15:12];
            for (int i = 0; i < 12; i++) begin
                gtag_q[i] <= core_req_i[i].tag;
                rtag_q[i] <= gtag_q[i];
            end
        end
        grants_q <= rst_n ? grants : '0;
        address_q <= address;
        writing_q <= writing;
        for (int i = 0; i < 16; i++)
            read_bank_q[i] <= {address_q[i][11:10], address_q[i][0]};
        wide_q <= wide;
        mask_q <= mask;
        payload_q <= payload;
        cfg_offer_q <= !stopped && cfg_waiting;
        cfg_bank_q <= cfg_bank;
        cfg_word_q <= cfg_addr_i[3:2];
        cfg_row_q <= cfg_addr_i[13:5];
        cfg_write_data_q <= cfg_wdata_i;
        cfg_write_q <= cfg_we_i;
        cfg_return_bank_q <= cfg_bank_q;
        cfg_return_word_q <= cfg_word_q;
        cfg_return_read_q <= !cfg_write_q;
    end
endmodule
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
