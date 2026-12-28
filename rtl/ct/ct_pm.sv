// Program memory controller. Instruction fetch, the configuration port and the
// zeroisation share the single port of an SRAM outside this module. The behavior is
// specified in docs/spec/ct/ct_pm.md. Rule names from that document mark the code that
// implements them.
//
// A configuration access uses the SRAM in cycle t, takes the read data in t + 1 and is
// acknowledged in t + 2. The master holds the access until then (CFG_ENV_HOLD), so its
// address, direction and data are never stored here.
module ct_pm import ct_pm_pkg::*; #(
    parameter int PM_DEPTH = 1024,
    parameter int STARVE_LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic pm_req_i,
    input logic [9:0] pm_addr_i,
    output logic pm_rdy_o,
    output logic pm_rvalid_o,
    output logic [127:0] pm_rdata_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic sram_ce_o,
    output logic sram_we_o,
    output logic [9:0] sram_addr_o,
    output logic [3:0] sram_wmask_o,
    output logic [127:0] sram_wdata_o,
    input logic [127:0] sram_rdata_i
);
    if (PM_DEPTH != 1024) begin : gen_invalid_pm_depth
        $fatal(1, "PM_DEPTH must be one of 1024");
    end
    if (STARVE_LIMIT != 16) begin : gen_invalid_starve_limit
        $fatal(1, "STARVE_LIMIT must be one of 16");
    end

    logic        after_rst_q;    // The previous cycle was a reset cycle
    logic        zero_q, zero_d; // The zeroisation is in progress
    logic [9:0]  row_q, row_d;   // Row that it clears
    logic        used_q, used_d; // The access used the SRAM in the previous cycle
    logic        rvalid_q;
    logic        ack_q, ack_d;
    logic [31:0] rdata_q, rdata_d;

    // ---------------------------------------------------------------------------
    // Configuration port decode
    // ---------------------------------------------------------------------------
    logic cfg_active, cfg_ctrl, cfg_waiting;

    // CFG_ONCE: the request seen during the acknowledge belongs to the finished access.
    assign cfg_active = cfg_req_i && !ack_q;

    // Bit 16 is 0 in all of PROGRAM_MEMORY and 1 in MEMORY_CONTROL, and there are no
    // other addresses (CFG_ENV_ADDR). MEMORY_CONTROL is acknowledged in the next cycle,
    // so cfg_ctrl is 1 only in the cycle that accepts the access.
    assign cfg_ctrl    = cfg_active && cfg_addr_i[16];
    assign cfg_waiting = cfg_active && !cfg_addr_i[16] && !used_q;

    // ---------------------------------------------------------------------------
    // Use of the SRAM (PM_GRANT)
    // ---------------------------------------------------------------------------
    logic fetch;
    logic cfg_eligible; // The waiting access may use the SRAM unless a fetch does

    // pm_rdy_o is 0 during the zeroisation, so a fetch excludes it.
    assign fetch        = pm_req_i && pm_rdy_o;
    assign cfg_eligible = cfg_waiting && !zero_q;
    assign used_d       = cfg_eligible && !fetch;

    // PM_RST: a reset cycle does not access the SRAM.
    assign sram_ce_o = rst_n && (zero_q || fetch || cfg_waiting);
    assign sram_we_o = zero_q || (!fetch && cfg_we_i);

    always_comb begin
        if (zero_q)
            sram_addr_o = row_q;
        else if (fetch)
            sram_addr_o = pm_addr_i;
        else
            sram_addr_o = cfg_addr_i[13:4];
    end

    // PM_CFG_WR, PM_ZERO
    assign sram_wmask_o = zero_q ? '1 : 4'b1 << cfg_addr_i[3:2];
    assign sram_wdata_o = zero_q ? '0 : {4{cfg_wdata_i}};

    // ---------------------------------------------------------------------------
    // Zeroisation (PM_ZERO)
    // ---------------------------------------------------------------------------
    // PM_ZERO_REG: a write of 1 has no effect up to and including the last row.
    logic zero_start;

    assign zero_start = cfg_ctrl && cfg_we_i && cfg_wdata_i[MEMORY_CONTROL_ZEROISATION_LSB] &&
                        !zero_q;
    assign zero_d     = zero_start || (zero_q && row_q != 10'(PM_DEPTH - 1));
    assign row_d      = (zero_q && zero_d) ? row_q + 1'b1 : '0;

    // ---------------------------------------------------------------------------
    // Fetch
    // ---------------------------------------------------------------------------
    logic force_cfg;

    // PM_STARVE. PM_ZERO_WAIT: the cycles of the zeroisation do not count as waiting.
    oxd_starve #(
        .LIMIT(STARVE_LIMIT)
    ) u_starve (
        .clk,
        .rst_n,
        .wait_i(cfg_eligible),
        .served_i(used_d),
        .force_o(force_cfg)
    );

    // PM_RDY
    assign pm_rdy_o = !zero_q && !force_cfg && !after_rst_q;

    // PM_FETCH
    assign pm_rvalid_o = rvalid_q;
    assign pm_rdata_o  = sram_rdata_i;

    // ---------------------------------------------------------------------------
    // Configuration port response
    // ---------------------------------------------------------------------------
    assign ack_d = used_q || cfg_ctrl;

    // CFG_RDATA, PM_CFG_RD, PM_ZERO_REG
    always_comb begin
        rdata_d = '0;
        if (used_q && !cfg_we_i)
            rdata_d = sram_rdata_i[32*cfg_addr_i[3:2]+:32];
        else if (cfg_ctrl && !cfg_we_i)
            rdata_d[MEMORY_CONTROL_ZEROISATION_LSB] = zero_q;
    end

    assign cfg_ack_o   = ack_q;
    assign cfg_rdata_o = rdata_q;

    // PM_RST, PM_RST_MID: a reset cycle stops the zeroisation and drops the access that
    // has not been acknowledged.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            after_rst_q <= 1'b1;
            zero_q      <= 1'b0;
            row_q       <= '0;
            used_q      <= 1'b0;
            rvalid_q    <= 1'b0;
            ack_q       <= 1'b0;
            rdata_q     <= '0;
        end else begin
            after_rst_q <= 1'b0;
            zero_q      <= zero_d;
            row_q       <= row_d;
            used_q      <= used_d;
            rvalid_q    <= fetch;
            ack_q       <= ack_d;
            rdata_q     <= rdata_d;
        end
    end

    // Address bits that have the same value in both ranges or select a byte
    logic unused_addr;
    assign unused_addr = ^{cfg_addr_i[19:17], cfg_addr_i[15:14], cfg_addr_i[1:0]};
endmodule
