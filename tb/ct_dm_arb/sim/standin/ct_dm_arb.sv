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

    localparam int CFG_ID = 16;
    localparam logic [19:0] CONTROL = 20'h16010;
    localparam int COUNT_W = $clog2(STARVE_LIMIT + 1);
    localparam int CLEAR_W = $clog2(DM_ROWS + 2);
    localparam logic [CLEAR_W-1:0] LAST_CLEAR = CLEAR_W'(DM_ROWS + 1);
    localparam logic [COUNT_W-1:0] LIMIT = COUNT_W'(STARVE_LIMIT);

    typedef struct packed {
        logic req, we, wide;
        logic [11:0] addr;
        logic [7:0] mask;
        logic [5:0] tag;
        logic [255:0] data;
    } request_t;

    typedef struct packed {
        logic valid, we;
        logic [4:0] owner;
        logic [5:0] tag;
        logic [8:0] row;
        logic [3:0] mask;
        logic [127:0] data;
    } bank_access_t;

    typedef enum logic [1:0] {CFG_IDLE, CFG_WAIT, CFG_ACCESS, CFG_RETURN} cfg_phase_t;

    logic [3:0][3:0] position_q, position_used, winner_q, winner_d;
    logic [3:0] winner_valid_q, winner_valid_d;
    request_t [CFG_ID:0] request;
    logic [CFG_ID:0] granted;
    bank_access_t [7:0] access_q, access_d;
    logic [7:0] conflicts;
    logic [11:0] core_gnt_q, core_return_q;
    logic [11:0][5:0] core_gtag_q, core_rtag_q;
    logic [11:0][7:0] core_read_bank_d, core_read_bank_q;
    logic [3:0] dma_done_q, dma_return_q;
    logic [3:0][2:0] dma_read_bank_d, dma_read_bank_q;
    logic [3:0] dma_read_d;
    logic [COUNT_W-1:0] waited_q;
    logic [CLEAR_W-1:0] clear_q;
    cfg_phase_t cfg_phase_q;
    logic cfg_write_q;
    logic [19:0] cfg_address_q;
    logic [31:0] cfg_data_q;
    logic cfg_accept, stopped, clearing_row;
    logic [19:0] cfg_address;
    logic [31:0] cfg_data;
    logic cfg_write;
    logic [2:0] cfg_bank;

    function automatic logic committed(input int owner, input logic [5:0] tag);
        return (owner >= 12) || (core_req_i[owner].commit && core_req_i[owner].ctag == tag);
    endfunction

    function automatic logic [1:0] footprint(input request_t req);
        return req.wide ? 2'b11 : (2'b01 << req.addr[0]);
    endfunction

    function automatic bank_access_t bank_access(input request_t req, input int owner, input bit odd);
        bit upper;
        upper = odd && (owner < 12);
        return '{valid: 1'b1, owner: 5'(owner), we: req.we, tag: req.tag,
                 row: req.addr[9:1], mask: req.mask[4*upper+:4], data: req.data[128*upper+:128]};
    endfunction

    assign stopped = !rst_n || (clear_q != 0 && clear_q < LAST_CLEAR);
    assign clearing_row = clear_q >= 2;
    assign cfg_accept = rst_n && cfg_req_i && !cfg_ack_o && cfg_phase_q == CFG_IDLE;
    assign cfg_address = cfg_phase_q == CFG_IDLE ? cfg_addr_i : cfg_address_q;
    assign cfg_write = cfg_phase_q == CFG_IDLE ? cfg_we_i : cfg_write_q;
    assign cfg_data = cfg_phase_q == CFG_IDLE ? cfg_wdata_i : cfg_data_q;
    assign cfg_bank = {cfg_address_q[15:14], cfg_address_q[4]};

    for (genvar i = 0; i < 12; i++) begin : gen_core_request
        assign request[i] = '{req: core_req_i[i].req, we: core_req_i[i].we, wide: core_req_i[i].wide,
                             addr: core_req_i[i].addr, mask: core_req_i[i].wmask,
                             tag: core_req_i[i].tag, data: core_req_i[i].wdata};
    end
    for (genvar i = 0; i < 4; i++) begin : gen_dma_request
        assign request[i+12] = '{req: dma_req_i[i].req, we: dma_req_i[i].we, wide: 1'b0,
                                addr: dma_req_i[i].addr, mask: {4'b0, dma_req_i[i].wmask},
                                tag: '0, data: {128'b0, dma_req_i[i].wdata}};
    end
    assign request[CFG_ID] = '{req: (cfg_phase_q == CFG_WAIT || cfg_accept) && cfg_address != CONTROL,
                              we: cfg_write, wide: 1'b0, addr: cfg_address[15:4],
                              mask: 8'h01 << cfg_address[3:2], tag: '0,
                              data: {224'b0, cfg_data} << (32 * cfg_address[3:2])};

    always_comb begin
        position_used = position_q;
        winner_valid_d = '0;
        winner_d = '0;
        access_d = '0;
        granted = '0;
        conflicts = '0;
        for (int b = 0; b < 4; b++) begin
            logic [1:0] used, needed, seen;
            logic cfg_here, force_cfg;
            int idx;
            used = '0;
            needed = '0;
            seen = '0;
            idx = 0;
            cfg_here = request[CFG_ID].req && request[CFG_ID].addr[11:10] == 2'(b);
            force_cfg = cfg_here && waited_q == LIMIT;
            if (winner_valid_q[b] && committed(int'(winner_q[b]), request_tag(b, winner_q[b])))
                position_used[b] = winner_q[b] + 1'b1;

            if (!stopped) begin
                if (force_cfg)
                    used = footprint(request[CFG_ID]);
                for (int n = 0; n < 16; n++) begin
                    idx = (int'(position_used[b]) + n) & 15;
                    if (request[idx].req && request[idx].addr[11:10] == 2'(b)) begin
                        needed = footprint(request[idx]);
                        conflicts[2*b+:2] = conflicts[2*b+:2] | (seen & needed);
                        seen = seen | needed;
                        if ((used & needed) == 0) begin
                            if (used == 0) begin
                                winner_valid_d[b] = 1'b1;
                                winner_d[b] = 4'(idx);
                            end
                            used = used | needed;
                            granted[idx] = 1'b1;
                            for (int h = 0; h < 2; h++)
                                if (needed[h])
                                    access_d[2*b+h] = bank_access(request[idx], idx, 1'(h));
                        end
                    end
                end
                if (cfg_here) begin
                    needed = footprint(request[CFG_ID]);
                    conflicts[2*b+:2] = conflicts[2*b+:2] | (seen & needed);
                    if (force_cfg || (used & needed) == 0) begin
                        granted[CFG_ID] = 1'b1;
                        access_d[2*b+int'(request[CFG_ID].addr[0])] =
                            bank_access(request[CFG_ID], CFG_ID, 1'b0);
                    end
                end
            end
        end
    end

    function automatic logic [5:0] request_tag(input int b, input logic [3:0] winner);
        return (access_q[2*b].valid && access_q[2*b].owner == {1'b0, winner})
            ? access_q[2*b].tag : access_q[2*b+1].tag;
    endfunction

    for (genvar k = 0; k < 8; k++) begin : gen_sram
        assign sram_ce_o[k] = rst_n && (clearing_row ||
            (access_q[k].valid && committed(int'(access_q[k].owner), access_q[k].tag)));
        assign sram_we_o[k] = clearing_row || access_q[k].we;
        assign sram_addr_o[k] = clearing_row ? 9'(clear_q - 2) : access_q[k].row;
        assign sram_wmask_o[k] = clearing_row ? 4'hF : access_q[k].mask;
        assign sram_wdata_o[k] = clearing_row ? '0 : access_q[k].data;
    end

    always_comb begin
        core_read_bank_d = '0;
        dma_read_d = '0;
        dma_read_bank_d = '0;
        for (int k = 0; k < 8; k++) begin
            if (sram_ce_o[k] && !sram_we_o[k]) begin
                if (access_q[k].owner < 12)
                    core_read_bank_d[access_q[k].owner[3:0]][k] = 1'b1;
                else if (access_q[k].owner < 16) begin
                    dma_read_d[access_q[k].owner[1:0]] = 1'b1;
                    dma_read_bank_d[access_q[k].owner[1:0]] = 3'(k);
                end
            end
        end
    end

    for (genvar i = 0; i < 12; i++) begin : gen_core_response
        logic [255:0] returned;
        always_comb begin
            returned = '1;
            for (int k = 0; k < 8; k++)
                if (core_read_bank_q[i][k])
                    returned[128*(k%2)+:128] = sram_rdata_i[k];
        end
        assign core_rsp_o[i] = '{gnt: core_gnt_q[i], gtag: core_gtag_q[i],
                                 rvalid: core_return_q[i], rtag: core_rtag_q[i], rdata: returned};
    end
    for (genvar i = 0; i < 4; i++) begin : gen_dma_response
        assign dma_rsp_o[i] = '{gnt: granted[12+i], wdone: dma_done_q[i],
                                rvalid: dma_return_q[i], rdata: sram_rdata_i[dma_read_bank_q[i]]};
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            position_q <= '0;
            winner_valid_q <= '0;
            winner_q <= '0;
            access_q <= '0;
            core_gnt_q <= '0;
            core_gtag_q <= '0;
            core_return_q <= '0;
            core_rtag_q <= '0;
            core_read_bank_q <= '0;
            dma_done_q <= '0;
            dma_return_q <= '0;
            dma_read_bank_q <= '0;
            conf_o <= '0;
            cfg_phase_q <= CFG_IDLE;
            cfg_ack_o <= 1'b0;
            cfg_rdata_o <= '0;
            cfg_write_q <= 1'b0;
            cfg_address_q <= '0;
            cfg_data_q <= '0;
            clear_q <= '0;
            waited_q <= '0;
        end else begin
            position_q <= position_used;
            winner_valid_q <= winner_valid_d;
            winner_q <= winner_d;
            access_q <= access_d;
            conf_o <= conflicts;
            core_gnt_q <= granted[11:0];
            core_read_bank_q <= core_read_bank_d;
            dma_read_bank_q <= dma_read_bank_d;
            dma_return_q <= dma_read_d;
            for (int i = 0; i < 12; i++) begin
                core_gtag_q[i] <= core_req_i[i].tag;
                core_return_q[i] <= |core_read_bank_d[i];
                core_rtag_q[i] <= core_gtag_q[i];
            end
            for (int i = 0; i < 4; i++)
                dma_done_q[i] <= granted[12+i] && dma_req_i[i].we;

            cfg_ack_o <= 1'b0;
            cfg_rdata_o <= '0;
            if (clear_q != 0)
                clear_q <= clear_q == LAST_CLEAR ? '0 : clear_q + 1'b1;

            case (cfg_phase_q)
                CFG_IDLE: if (cfg_accept) begin
                    cfg_address_q <= cfg_addr_i;
                    cfg_write_q <= cfg_we_i;
                    cfg_data_q <= cfg_wdata_i;
                    if (cfg_addr_i == CONTROL) begin
                        cfg_ack_o <= 1'b1;
                        if (!cfg_we_i)
                            cfg_rdata_o <= {31'b0, clear_q != 0};
                        if (cfg_we_i && cfg_wdata_i[0] && clear_q == 0)
                            clear_q <= 1;
                    end else begin
                        cfg_phase_q <= granted[CFG_ID] ? CFG_ACCESS : CFG_WAIT;
                    end
                end
                CFG_WAIT: if (granted[CFG_ID])
                    cfg_phase_q <= CFG_ACCESS;
                CFG_ACCESS: cfg_phase_q <= CFG_RETURN;
                CFG_RETURN: begin
                    cfg_phase_q <= CFG_IDLE;
                    cfg_ack_o <= 1'b1;
                    if (!cfg_write_q)
                        cfg_rdata_o <= sram_rdata_i[cfg_bank][32*cfg_address_q[3:2]+:32];
                end
                default: cfg_phase_q <= CFG_IDLE;
            endcase
            if (!request[CFG_ID].req || granted[CFG_ID])
                waited_q <= '0;
            else if (!stopped && waited_q < LIMIT)
                waited_q <= waited_q + 1'b1;
        end
    end
endmodule
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
