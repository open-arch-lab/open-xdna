// Arbiter of the data memory: twelve core channels, four DMA channels and the
// configuration port share eight single-port SRAMs outside this module. The behavior
// is specified in docs/spec/ct/ct_dm_arb.md. Rule names from that document mark the
// code that implements them.
//
// Requests are arbitrated in cycle t. The accesses that win are stored per physical
// bank and use the SRAM in t + 1, when a core still can void its own. Read data goes
// from the SRAM to the requester in t + 2.
//
// The core requests arrive late in the cycle, the commit bits and tags early. So the
// search order, which depends on the commits, is worked out in full beside the
// requests, and a request then meets all earlier ones in a single step.
module ct_dm_arb import oxd_pkg::*, ct_dm_arb_pkg::*; #(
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

    localparam int unsigned NUM_CORE  = 12;
    localparam int unsigned NUM_DMA   = 4;
    localparam int unsigned NUM_PORTS = NUM_CORE + NUM_DMA; // Take part in the rotation
    localparam int unsigned NUM_LOG   = 4;                  // Logical banks
    localparam int unsigned NUM_PHYS  = 2 * NUM_LOG;        // Physical banks
    localparam int unsigned ROW_W     = $clog2(DM_ROWS);

    // One bit per requester of the rotation. Numbers 0 to 11 are core_req_i, 12 to 15 the
    // DMA channels.
    typedef logic [NUM_PORTS-1:0] ports_t;

    // Address in units of 16 B
    typedef struct packed {
        logic [1:0]       bank;
        logic [ROW_W-1:0] row;
        logic             half;
    } dm_addr_t;

    // Access of one physical bank
    typedef struct packed {
        logic             we;
        logic [ROW_W-1:0] row;
        logic [3:0]       wmask;
        logic [127:0]     wdata;
    } access_t;

    // State of the specification. ptr[b] marks the requesters at or after the position, and
    // is 0 for position 0, where the search never wraps. ptr_q is ptr of the cycle before.
    // win_q[b] is win[b], one-hot or zero.
    ports_t [NUM_LOG-1:0] ptr_q, ptr;
    ports_t [NUM_LOG-1:0] win_q, win_d;

    // acc[k] of the specification. acc_port_q[k] is the requester, one-hot or zero. The
    // configuration access and the zeroisation need no commit and share acc_sure_q[k].
    ports_t  [NUM_PHYS-1:0] acc_port_q;
    logic    [NUM_PHYS-1:0] acc_sure_q;
    access_t [NUM_PHYS-1:0] acc_q, acc_d;

    // Responses
    ports_t              granted; // In this cycle
    ports_t              rd_q;    // A read was granted in the previous cycle
    ports_t              rvalid_q, rvalid_d;
    logic [NUM_CORE-1:0] gnt_q;
    logic [NUM_DMA-1:0]  wdone_q;

    logic [NUM_CORE-1:0][5:0]         gtag_q, rtag_q;
    logic [NUM_CORE-1:0][NUM_LOG-1:0] core_rsel_q; // Logical bank of the read data
    logic [NUM_DMA-1:0][NUM_PHYS-1:0] dma_rsel_q;  // Physical bank of the read data

    logic [NUM_PHYS-1:0] conf_q, conf_d;

    // ---------------------------------------------------------------------------
    // Configuration port
    // ---------------------------------------------------------------------------
    // A memory access is granted in cycle u, uses the SRAM in u + 1, takes the read data
    // in u + 2 and is acknowledged in u + 3. The master holds it until then
    // (CFG_ENV_HOLD), so its address, direction and data are never stored here.
    logic        cfg_acc_q;  // The access uses the SRAM
    logic        cfg_ret_q;  // The SRAM returns the read data
    logic        cfg_ack_q, cfg_ack_d;
    logic [31:0] cfg_rdata_q, cfg_rdata_d;

    logic     cfg_active, cfg_ctrl, cfg_waiting, cfg_granted;
    dm_addr_t cfg_dm_addr;

    logic zero_q, zero_busy;

    // CFG_ONCE: the request seen during the acknowledge belongs to the finished access.
    assign cfg_active = cfg_req_i && !cfg_ack_q;

    // The bit above the offsets of DATA_MEMORY is 1 in MEMORY_CONTROL, and there are no
    // other addresses (CFG_ENV_ADDR). MEMORY_CONTROL is acknowledged in the next cycle,
    // so cfg_ctrl is 1 only in the cycle that accepts the access.
    localparam int unsigned CTRL_BIT = $clog2(DATA_MEMORY_SIZE);

    assign cfg_ctrl    = cfg_active && cfg_addr_i[CTRL_BIT];
    assign cfg_waiting = cfg_active && !cfg_addr_i[CTRL_BIT] && !cfg_acc_q && !cfg_ret_q;
    assign cfg_dm_addr = cfg_addr_i[CTRL_BIT-1:4];

    // CFG_ACK, DMARB_CFG, DMARB_CFG_REG
    assign cfg_ack_d = cfg_ret_q || cfg_ctrl;

    // CFG_RDATA, CFG_RAZ_WI, DMARB_CFG, DMARB_CFG_REG
    logic [127:0] cfg_line;

    assign cfg_line = sram_rdata_i[{cfg_dm_addr.bank, cfg_dm_addr.half}];
    always_comb begin
        cfg_rdata_d = '0;
        if (cfg_ret_q && !cfg_we_i)
            cfg_rdata_d = cfg_line[32*cfg_addr_i[3:2]+:32];
        else if (cfg_ctrl && !cfg_we_i)
            cfg_rdata_d[MEMORY_CONTROL_ZEROISATION_LSB] = zero_busy;
    end

    assign cfg_ack_o   = cfg_ack_q;
    assign cfg_rdata_o = cfg_rdata_q;

    // ---------------------------------------------------------------------------
    // Zeroisation (DMARB_ZERO)
    // ---------------------------------------------------------------------------
    // zero_q stops the grants for DM_ROWS cycles. Each of them prepares the write of one
    // row, so the last write follows after zero_q and still belongs to the zeroisation.
    logic             zero_start, zero_d;
    logic             zero_acc_q; // A row is being written
    logic [ROW_W-1:0] zero_row_q, zero_row_d;

    assign zero_busy  = zero_q || zero_acc_q;
    assign zero_start = cfg_ctrl && cfg_we_i && cfg_wdata_i[MEMORY_CONTROL_ZEROISATION_LSB] &&
                        !zero_busy;
    assign zero_d     = zero_start || (zero_q && zero_row_q != ROW_W'(DM_ROWS - 1));
    assign zero_row_d = (zero_q && zero_d) ? zero_row_q + 1'b1 : '0;

    // ---------------------------------------------------------------------------
    // Requests
    // ---------------------------------------------------------------------------
    logic                          grant_en; // 0 when the specification stops the grants
    logic                          cfg_req, cfg_force;
    ports_t                        req, wide, we;
    dm_addr_t [NUM_PORTS-1:0]      addr;
    access_t  [NUM_PORTS-1:0][1:0] access; // In a bank with half = 0 and with half = 1
    access_t                       cfg_access, zero_access;

    assign grant_en = rst_n && !zero_q;
    assign cfg_req  = grant_en && cfg_waiting;

    for (genvar i = 0; i < NUM_CORE; i++) begin : gen_core_req
        assign req[i]  = grant_en && core_req_i[i].req;
        assign we[i]   = core_req_i[i].we;
        assign wide[i] = core_req_i[i].wide;
        assign addr[i] = core_req_i[i].addr;

        // DMARB_ACC: a bank takes its half of the line, for narrow and wide accesses.
        for (genvar h = 0; h < 2; h++) begin : gen_half
            assign access[i][h] = '{
                we:    core_req_i[i].we,
                row:   addr[i].row,
                wmask: core_req_i[i].wmask[4*h+:4],
                wdata: core_req_i[i].wdata[128*h+:128]
            };
        end
    end

    for (genvar c = 0; c < NUM_DMA; c++) begin : gen_dma_req
        localparam int unsigned I = NUM_CORE + c;

        assign req[I]  = grant_en && dma_req_i[c].req;
        assign we[I]   = dma_req_i[c].we;
        assign wide[I] = 1'b0;
        assign addr[I] = dma_req_i[c].addr;

        assign access[I] = {2{access_t'{
            we:    dma_req_i[c].we,
            row:   addr[I].row,
            wmask: dma_req_i[c].wmask,
            wdata: dma_req_i[c].wdata
        }}};
    end

    // DMARB_CFG: a write changes one word.
    assign cfg_access = '{
        we:    cfg_we_i,
        row:   cfg_dm_addr.row,
        wmask: 4'b1 << cfg_addr_i[3:2],
        wdata: {4{cfg_wdata_i}}
    };

    // All bits are 0 without a zeroisation, as is zero_row_q.
    assign zero_access = '{
        we:    zero_q,
        row:   zero_row_q,
        wmask: {4{zero_q}},
        wdata: '0
    };

    // DMARB_FORCE: the cycles of the zeroisation do not count as waiting.
    oxd_starve #(
        .LIMIT(STARVE_LIMIT)
    ) u_starve (
        .clk,
        .rst_n,
        .wait_i(cfg_req),
        .served_i(cfg_granted),
        .force_o(cfg_force)
    );

    // ---------------------------------------------------------------------------
    // Accesses granted in the previous cycle
    // ---------------------------------------------------------------------------
    // DMARB_ACC: whether an access granted to this requester executes. Only a core can
    // void it.
    ports_t commit;

    for (genvar i = 0; i < NUM_CORE; i++) begin : gen_core_commit
        assign commit[i] = core_req_i[i].commit && core_req_i[i].ctag == gtag_q[i];
    end
    assign commit[NUM_PORTS-1:NUM_CORE] = '1;

    // ---------------------------------------------------------------------------
    // Arbitration, one copy per logical bank
    // ---------------------------------------------------------------------------
    // The candidate that the search meets first. ahead[i] marks the requesters before i.
    function automatic ports_t first_of(input ports_t cand, input ports_t [NUM_PORTS-1:0] ahead);
        ports_t first;
        for (int unsigned i = 0; i < NUM_PORTS; i++)
            first[i] = cand[i] && (cand & ahead[i]) == '0;
        return first;
    endfunction

    ports_t [NUM_PHYS-1:0] grant;
    logic   [NUM_PHYS-1:0] cfg_grant;

    for (genvar b = 0; b < NUM_LOG; b++) begin : gen_log
        ports_t                 after_win; // Requesters after the last first winner
        ports_t [NUM_PORTS-1:0] ahead;
        ports_t                 hit;       // Requests for this logical bank
        ports_t                 wide_win;  // The first winner if it is wide
        logic                   forced;

        // DMARB_PTR. After requester 15 the mask is 0, which is position 0.
        always_comb begin
            after_win = '0;
            for (int unsigned i = 1; i < NUM_PORTS; i++)
                after_win[i] = after_win[i-1] || win_q[b][i-1];
        end
        assign ptr[b] = ((win_q[b] & commit) != '0) ? after_win : ptr_q[b];

        // The requesters in ptr come first. Within each of the two groups the lower number
        // comes first.
        always_comb begin
            for (int unsigned i = 0; i < NUM_PORTS; i++) begin
                for (int unsigned j = 0; j < NUM_PORTS; j++)
                    ahead[i][j] = (ptr[b][i] == ptr[b][j]) ? j < i : ptr[b][j];
            end
        end

        for (genvar i = 0; i < NUM_PORTS; i++) begin : gen_hit
            assign hit[i] = req[i] && addr[i].bank == 2'(b);
        end

        // DMARB_PICK step 1, DMARB_FORCE: a forced configuration access leaves no first
        // winner.
        assign forced   = cfg_force && cfg_dm_addr.bank == 2'(b);
        assign win_d[b] = forced ? '0 : first_of(hit, ahead);
        assign wide_win = win_d[b] & wide;

        for (genvar h = 0; h < 2; h++) begin : gen_phys
            localparam int unsigned K = 2 * b + h;

            ports_t             narrow, needs;
            logic               cfg_needs;
            logic [NUM_PORTS:0] all_needs;

            for (genvar i = 0; i < NUM_PORTS; i++) begin : gen_needs
                assign narrow[i] = hit[i] && !wide[i] && addr[i].half == 1'(h);
                assign needs[i]  = hit[i] && (wide[i] || addr[i].half == 1'(h));
            end
            assign cfg_needs = cfg_req && cfg_dm_addr.bank == 2'(b) && cfg_dm_addr.half == 1'(h);

            // DMARB_PICK steps 2 and 3. A narrow first winner is also the first narrow
            // request for its own bank, so both banks follow the same rule.
            always_comb begin
                if (wide_win != '0)
                    grant[K] = wide_win;
                else if (cfg_force && cfg_needs)
                    grant[K] = '0;
                else
                    grant[K] = first_of(narrow, ahead);
            end

            // DMARB_PICK step 4, DMARB_FORCE
            assign cfg_grant[K] = cfg_needs && (cfg_force || (wide_win == '0 && narrow == '0));

            // DMARB_CONF: at least two bits are set.
            assign all_needs = {cfg_needs, needs};
            assign conf_d[K] = (all_needs & (all_needs - 1'b1)) != '0;

            // Nothing is granted during the zeroisation, and only then is zero_access set.
            always_comb begin
                acc_d[K] = zero_access | ({$bits(access_t){cfg_grant[K]}} & cfg_access);
                for (int unsigned i = 0; i < NUM_PORTS; i++)
                    acc_d[K] |= {$bits(access_t){grant[K][i]}} & access[i][h];
            end
        end
    end

    // A requester uses a single logical bank, so its grants in several physical banks
    // belong to the same access.
    always_comb begin
        granted = '0;
        for (int unsigned k = 0; k < NUM_PHYS; k++)
            granted |= grant[k];
    end
    assign cfg_granted = cfg_grant != '0;

    // ---------------------------------------------------------------------------
    // SRAM access
    // ---------------------------------------------------------------------------
    // DMARB_ACC, DMARB_RST: a reset cycle does not access the SRAM.
    for (genvar k = 0; k < NUM_PHYS; k++) begin : gen_sram
        assign sram_ce_o[k]    = rst_n && (acc_sure_q[k] || (acc_port_q[k] & commit) != '0);
        assign sram_we_o[k]    = acc_q[k].we;
        assign sram_addr_o[k]  = acc_q[k].row;
        assign sram_wmask_o[k] = acc_q[k].wmask;
        assign sram_wdata_o[k] = acc_q[k].wdata;
    end

    // ---------------------------------------------------------------------------
    // Responses
    // ---------------------------------------------------------------------------
    // DMARB_RD: only an access that executes returns data.
    assign rvalid_d = rd_q & commit;

    for (genvar i = 0; i < NUM_CORE; i++) begin : gen_core_rsp
        logic [255:0] rdata;

        always_comb begin
            rdata = '0;
            for (int unsigned b = 0; b < NUM_LOG; b++)
                rdata |= {256{core_rsel_q[i][b]}} & sram_rdata_i[2*b+:2];
        end

        // DMARB_GNT, DMARB_RD
        assign core_rsp_o[i] = '{
            gnt:    gnt_q[i],
            gtag:   gtag_q[i],
            rvalid: rvalid_q[i],
            rtag:   rtag_q[i],
            rdata:  rdata
        };
    end

    for (genvar c = 0; c < NUM_DMA; c++) begin : gen_dma_rsp
        logic [127:0] rdata;

        always_comb begin
            rdata = '0;
            for (int unsigned k = 0; k < NUM_PHYS; k++)
                rdata |= {128{dma_rsel_q[c][k]}} & sram_rdata_i[k];
        end

        // DMARB_DMA_GNT, DMARB_WDONE, DMARB_RD
        assign dma_rsp_o[c] = '{
            gnt:    granted[NUM_CORE+c],
            wdone:  wdone_q[c],
            rvalid: rvalid_q[NUM_CORE+c],
            rdata:  rdata
        };
    end

    assign conf_o = conf_q;

    // ---------------------------------------------------------------------------
    // Registers
    // ---------------------------------------------------------------------------
    // DMARB_RST: an access granted before the first reset cycle is dropped and the
    // zeroisation stops. The responses of that cycle were registered at its start.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            ptr_q       <= '0;
            win_q       <= '0;
            acc_port_q  <= '0;
            acc_sure_q  <= '0;
            gnt_q       <= '0;
            wdone_q     <= '0;
            rd_q        <= '0;
            rvalid_q    <= '0;
            conf_q      <= '0;
            cfg_acc_q   <= 1'b0;
            cfg_ret_q   <= 1'b0;
            cfg_ack_q   <= 1'b0;
            cfg_rdata_q <= '0;
            zero_q      <= 1'b0;
            zero_acc_q  <= 1'b0;
            zero_row_q  <= '0;
        end else begin
            ptr_q       <= ptr;
            win_q       <= win_d;
            acc_port_q  <= grant;
            acc_sure_q  <= cfg_grant | {NUM_PHYS{zero_q}};
            gnt_q       <= granted[NUM_CORE-1:0];
            wdone_q     <= granted[NUM_PORTS-1:NUM_CORE] & we[NUM_PORTS-1:NUM_CORE];
            rd_q        <= granted & ~we;
            rvalid_q    <= rvalid_d;
            conf_q      <= conf_d;
            cfg_acc_q   <= cfg_granted;
            cfg_ret_q   <= cfg_acc_q;
            cfg_ack_q   <= cfg_ack_d;
            cfg_rdata_q <= cfg_rdata_d;
            zero_q      <= zero_d;
            zero_acc_q  <= zero_q;
            zero_row_q  <= zero_row_d;
        end
    end

    // Only used together with a valid bit from above.
    always_ff @(posedge clk) begin
        acc_q <= acc_d;
        for (int unsigned i = 0; i < NUM_CORE; i++) begin
            gtag_q[i] <= core_req_i[i].tag;
            rtag_q[i] <= gtag_q[i];
            for (int unsigned b = 0; b < NUM_LOG; b++)
                core_rsel_q[i][b] <= acc_port_q[2*b][i] || acc_port_q[2*b+1][i];
        end
        for (int unsigned c = 0; c < NUM_DMA; c++) begin
            for (int unsigned k = 0; k < NUM_PHYS; k++)
                dma_rsel_q[c][k] <= acc_port_q[k][NUM_CORE+c];
        end
    end

    // Address bits that have the same value in both ranges or select a byte
    logic unused_addr;
    assign unused_addr = ^{cfg_addr_i[19:CTRL_BIT+1], cfg_addr_i[1:0]};
endmodule
