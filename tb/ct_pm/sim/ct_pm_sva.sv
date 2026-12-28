/* Pin-only safety checks for ct_pm.  No DUT implementation state is used. */
module ct_pm_sva #(
    parameter int STARVE_LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic pm_req_i,
    input logic [9:0] pm_addr_i,
    input logic pm_rdy_o,
    input logic pm_rvalid_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o,
    input logic sram_ce_o,
    input logic sram_we_o,
    input logic [9:0] sram_addr_o,
    input logic [3:0] sram_wmask_o,
    input logic [127:0] sram_wdata_o
);
    localparam logic [19:0] PROGRAM_BASE = 20'h20000;
    localparam logic [19:0] PROGRAM_LAST = 20'h23fff;
    localparam logic [19:0] MEMORY_CONTROL = 20'h36070;

    string selected_sva;
    logic defined_q;
    logic prev_rst_n_q;
    logic [1:0] cfg_due_q;
    logic reset_sample_q;
    logic prev_fetch_q;
    logic prev_cfg_rd_q;
    logic prev2_cfg_rd_q;
    logic prev_zero_req_q;
    logic cfg_outstanding_q;
    logic saved_we_q;
    logic [19:0] saved_addr_q;
    logic [31:0] saved_data_q;
    logic [4:0] starve_wait_q;
    logic starve_valid_q;
    logic starve_we_q;
    logic [19:0] starve_addr_q;
    logic [31:0] hits_grant;
    logic [31:0] hits_rdy;
    logic [31:0] hits_starve;
    logic [31:0] hits_fetch;
    logic [31:0] hits_cfg_wr;
    logic [31:0] hits_cfg_rd;
    logic [31:0] hits_zero;
    logic [31:0] hits_zero_reg;
    logic [31:0] hits_zero_wait;
    logic [31:0] hits_rst;
    logic [31:0] hits_rst_mid;
    logic [31:0] hits_cfg_env;
    logic [31:0] hits_cfg_addr;
    logic [31:0] hits_cfg_once;
    logic [31:0] hits_cfg_rdata;
    logic prev_ack_q;
    logic [4:0] bound_age_q;
    logic bound_valid_q;
    logic [5:0] loss_age_q;
    logic loss_valid_q;
    logic [31:0] hits_bound;
    logic [31:0] hits_loss;
    /* verilator lint_off WIDTHTRUNC */
    localparam logic [4:0] STARVE_LIMIT_W = STARVE_LIMIT;
    /* verilator lint_on WIDTHTRUNC */

    wire program_addr = (cfg_addr_i >= PROGRAM_BASE) &&
                        (cfg_addr_i <= PROGRAM_LAST) &&
                        (cfg_addr_i[1:0] == 2'b00);
    wire control_addr = cfg_addr_i == MEMORY_CONTROL;
    wire [1:0] cfg_word = cfg_addr_i[3:2];
    wire [9:0] cfg_row = 10'((cfg_addr_i - PROGRAM_BASE) >> 4);
    wire fetch_grant = rst_n && sram_ce_o && !sram_we_o && pm_req_i &&
                       !cfg_rd_grant;
    wire cfg_wr_grant = rst_n && sram_ce_o && sram_we_o && cfg_req_i &&
                        program_addr && !zero_grant;
    wire cfg_rd_grant = rst_n && sram_ce_o && !sram_we_o && cfg_req_i &&
                        program_addr && (!pm_req_i || !pm_rdy_o);
    wire zero_grant = rst_n && sram_ce_o && sram_we_o &&
                      sram_wmask_o == 4'hf && sram_wdata_o == '0;
    wire zero_control_grant = zero_grant && cfg_req_i && control_addr;
    wire zero_wait = rst_n && cfg_req_i && program_addr &&
                     sram_ce_o && sram_we_o && sram_wmask_o == 4'hf &&
                     sram_wdata_o == '0;
    // A loss sample is a continuous-fetch cycle where the held program
    // request owns the arbitration and fetch does not receive the SRAM.
    wire loss_rejected_fetch = rst_n && pm_req_i && cfg_req_i &&
                               program_addr && !zero_grant &&
                               !fetch_grant;
    wire cfg_accept = rst_n && cfg_req_i && !cfg_ack_o &&
                      !cfg_outstanding_q &&
                      (cfg_wr_grant || cfg_rd_grant);

    function automatic logic enabled(input string rule);
        enabled = (selected_sva == "") || (selected_sva == rule);
    endfunction

    initial begin
        selected_sva = "";
        void'($value$plusargs("sva=%s", selected_sva));
        defined_q = 1'b0;
        prev_rst_n_q = 1'b0;
        cfg_due_q = '0;
        reset_sample_q = 1'b0;
        prev_fetch_q = 1'b0;
        prev_cfg_rd_q = 1'b0;
        prev2_cfg_rd_q = 1'b0;
        prev_zero_req_q = 1'b0;
        cfg_outstanding_q = 1'b0;
        saved_we_q = 1'b0;
        saved_addr_q = '0;
        saved_data_q = '0;
        starve_wait_q = '0;
        starve_valid_q = 1'b0;
        starve_we_q = 1'b0;
        starve_addr_q = '0;
        hits_grant = '0;
        hits_rdy = '0;
        hits_starve = '0;
        hits_fetch = '0;
        hits_cfg_wr = '0;
        hits_cfg_rd = '0;
        hits_zero = '0;
        hits_zero_reg = '0;
        hits_zero_wait = '0;
        hits_rst = '0;
        hits_rst_mid = '0;
        hits_cfg_env = '0;
        hits_cfg_addr = '0;
        hits_cfg_once = '0;
        hits_cfg_rdata = '0;
        hits_bound = '0;
        hits_loss = '0;
        bound_age_q = '0;
        bound_valid_q = 1'b0;
        loss_age_q = '0;
        loss_valid_q = 1'b0;
        prev_ack_q = 1'b0;
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            defined_q <= 1'b1;
            reset_sample_q <= 1'b1;
            if (prev_rst_n_q && enabled("PM_RST_MID"))
                hits_rst_mid <= hits_rst_mid + 1'b1;
            prev_rst_n_q <= 1'b0;
            prev_fetch_q <= 1'b0;
            prev_cfg_rd_q <= 1'b0;
            prev2_cfg_rd_q <= 1'b0;
            prev_zero_req_q <= 1'b0;
            cfg_outstanding_q <= 1'b0;
            starve_wait_q <= '0;
            starve_valid_q <= 1'b0;
            bound_age_q <= '0;
            bound_valid_q <= 1'b0;
            loss_age_q <= '0;
            loss_valid_q <= 1'b0;
            if (enabled("PM_RST")) hits_rst <= hits_rst + 1'b1;
        end else begin
            if (defined_q && enabled("PM_GRANT") && sram_ce_o)
                hits_grant <= hits_grant + 1'b1;
            if (defined_q && enabled("PM_RDY") && fetch_grant)
                hits_rdy <= hits_rdy + 1'b1;
            if (defined_q && enabled("PM_STARVE") &&
                starve_wait_q >= STARVE_LIMIT_W)
                hits_starve <= hits_starve + 1'b1;
            if (defined_q && enabled("PM_FETCH") && prev_fetch_q)
                hits_fetch <= hits_fetch + 1'b1;
            if (defined_q && enabled("PM_CFG_WR") && cfg_wr_grant)
                hits_cfg_wr <= hits_cfg_wr + 1'b1;
            if (defined_q && enabled("PM_CFG_RD") && cfg_rd_grant)
                hits_cfg_rd <= hits_cfg_rd + 1'b1;
            if (defined_q && enabled("PM_ZERO") && zero_grant)
                hits_zero <= hits_zero + 1'b1;
            if (defined_q && enabled("PM_ZERO_REG") && prev_zero_req_q)
                hits_zero_reg <= hits_zero_reg + 1'b1;
            if (defined_q && enabled("PM_ZERO_WAIT") && zero_wait)
                hits_zero_wait <= hits_zero_wait + 1'b1;
            if (defined_q && enabled("CFG_ENV_HOLD") && cfg_outstanding_q)
                hits_cfg_env <= hits_cfg_env + 1'b1;
            if (defined_q && enabled("CFG_ENV_ADDR") && rst_n && cfg_req_i &&
                (program_addr || control_addr))
                hits_cfg_addr <= hits_cfg_addr + 1'b1;
            if (defined_q && enabled("CFG_ONCE") && cfg_ack_o)
                hits_cfg_once <= hits_cfg_once + 1'b1;
            if (defined_q && enabled("CFG_RDATA") && cfg_ack_o && cfg_we_i)
                hits_cfg_rdata <= hits_cfg_rdata + 1'b1;
            prev_rst_n_q <= 1'b1;
            reset_sample_q <= 1'b0;
            prev_fetch_q <= fetch_grant;
            prev2_cfg_rd_q <= prev_cfg_rd_q;
            prev_cfg_rd_q <= cfg_rd_grant;
            prev_zero_req_q <= zero_control_grant;
            prev_ack_q <= cfg_ack_o;

            if (cfg_outstanding_q && cfg_ack_o)
                cfg_outstanding_q <= 1'b0;
            if (cfg_accept) begin
                cfg_outstanding_q <= 1'b1;
                saved_we_q <= cfg_we_i;
                saved_addr_q <= cfg_addr_i;
                saved_data_q <= cfg_wdata_i;
            end
            if (cfg_accept)
                cfg_due_q <= 2'd2;
            else if (cfg_ack_o)
                cfg_due_q <= 2'd0;
            else if (cfg_due_q != 0)
                cfg_due_q <= cfg_due_q - 1'b1;
            if (cfg_outstanding_q && cfg_req_i &&
                (cfg_we_i != saved_we_q || cfg_addr_i != saved_addr_q ||
                 cfg_wdata_i != saved_data_q))
                $display("SVA ERROR CFG_ENV_HOLD");

            /* Pin-only bounded-latency monitors.  They start on the first
               valid request and stop on its observed response or reset. */
            if (enabled("PM_CFG_BOUND")) begin
                if (!bound_valid_q && rst_n && cfg_req_i && program_addr &&
                    !zero_grant && !cfg_outstanding_q) begin
                    bound_valid_q <= 1'b1;
                    bound_age_q <= '0;
                end else if (bound_valid_q) begin
                    if (cfg_ack_o) begin
                        if (bound_age_q > STARVE_LIMIT_W + 2)
                            begin $display("SVA ERROR PM_CFG_BOUND"); $fatal(1, "SVA PM_CFG_BOUND"); end
                        bound_valid_q <= 1'b0;
                        hits_bound <= hits_bound + 1'b1;
                    end else if (bound_age_q >= STARVE_LIMIT_W + 2) begin
                        $display("SVA ERROR PM_CFG_BOUND");
                        $fatal(1, "SVA PM_CFG_BOUND");
                    end else begin
                        bound_age_q <= bound_age_q + 1'b1;
                    end
                end
            end
            if (enabled("PM_FETCH_LOSS")) begin
                // Record each rejected fetch sample.  The next rejected
                // sample must be at least STARVE_LIMIT+3 clocks later.
                if (loss_rejected_fetch) begin
                    if (loss_valid_q) begin
                        if ((loss_age_q + 1'b1) < (STARVE_LIMIT_W + 3)) begin
                            $display("SVA ERROR PM_FETCH_LOSS");
                            $fatal(1, "SVA PM_FETCH_LOSS interval");
                        end
                        hits_loss <= hits_loss + 1'b1;
                    end
                    loss_valid_q <= 1'b1;
                    loss_age_q <= '0;
                end else if (loss_valid_q) begin
                    if (!rst_n || !pm_req_i || !cfg_req_i || !program_addr) begin
                        loss_valid_q <= 1'b0;
                        loss_age_q <= '0;
                    end else if (loss_age_q != 6'h3f) begin
                        loss_age_q <= loss_age_q + 1'b1;
                    end
                end
            end

            if (cfg_req_i && program_addr) begin
                if (!starve_valid_q || cfg_we_i != starve_we_q ||
                    cfg_addr_i != starve_addr_q) begin
                    starve_valid_q <= 1'b1;
                    starve_we_q <= cfg_we_i;
                    starve_addr_q <= cfg_addr_i;
                    starve_wait_q <= (pm_req_i && fetch_grant) ? 5'd1 : '0;
                end else if (pm_req_i && fetch_grant) begin
                    if (starve_wait_q != 5'h1f)
                        starve_wait_q <= starve_wait_q + 1'b1;
                end else if (cfg_wr_grant || cfg_rd_grant) begin
                    starve_valid_q <= 1'b0;
                    starve_wait_q <= '0;
                end
            end else begin
                starve_valid_q <= 1'b0;
                starve_wait_q <= '0;
            end
        end
    end

    a_PM_GRANT: assert property (@(posedge clk)
        defined_q && enabled("PM_GRANT") && rst_n && sram_ce_o |->
        ((fetch_grant && sram_addr_o == pm_addr_i) ||
         ((cfg_wr_grant || cfg_rd_grant) &&
        sram_addr_o == cfg_row) ||
         (zero_grant && sram_wmask_o == 4'hf && sram_wdata_o == '0)))
        else begin $display("SVA ERROR PM_GRANT"); $fatal(1, "SVA PM_GRANT"); end

    a_PM_RDY: assert property (@(posedge clk)
        defined_q && enabled("PM_RDY") && rst_n && fetch_grant |-> pm_rdy_o)
        else begin $display("SVA ERROR PM_RDY"); $fatal(1, "SVA PM_RDY"); end

    a_PM_RDY_RESET: assert property (@(posedge clk)
        defined_q && enabled("PM_RDY") && reset_sample_q && rst_n |-> !pm_rdy_o)
        else begin $display("SVA ERROR PM_RDY"); $fatal(1, "SVA PM_RDY"); end

    a_PM_STARVE: assert property (@(posedge clk)
        defined_q && enabled("PM_STARVE") && rst_n &&
        starve_wait_q >= STARVE_LIMIT_W |->
        (cfg_wr_grant || cfg_rd_grant) && !fetch_grant)
        else begin $display("SVA ERROR PM_STARVE"); $fatal(1, "SVA PM_STARVE"); end

    a_PM_FETCH: assert property (@(posedge clk)
        defined_q && enabled("PM_FETCH") && prev_fetch_q |-> pm_rvalid_o)
        else begin $display("SVA ERROR PM_FETCH"); $fatal(1, "SVA PM_FETCH"); end

    a_PM_CFG_WR: assert property (@(posedge clk)
        defined_q && enabled("PM_CFG_WR") && cfg_wr_grant |->
        (sram_wmask_o == (4'b0001 << cfg_word) &&
         sram_wdata_o[32*cfg_word +: 32] == cfg_wdata_i))
        else begin $display("SVA ERROR PM_CFG_WR"); $fatal(1, "SVA PM_CFG_WR"); end

    a_PM_CFG_RD: assert property (@(posedge clk)
        defined_q && enabled("PM_CFG_RD") && prev2_cfg_rd_q |-> cfg_ack_o)
        else begin $display("SVA ERROR PM_CFG_RD"); $fatal(1, "SVA PM_CFG_RD"); end

    a_PM_ZERO: assert property (@(posedge clk)
        defined_q && enabled("PM_ZERO") && zero_grant |->
        (sram_we_o && sram_wmask_o == 4'hf && sram_wdata_o == '0))
        else begin $display("SVA ERROR PM_ZERO"); $fatal(1, "SVA PM_ZERO"); end

    a_PM_ZERO_REG: assert property (@(posedge clk)
        defined_q && enabled("PM_ZERO_REG") && rst_n && prev_zero_req_q && cfg_req_i |->
        (cfg_ack_o || sram_ce_o))
        else begin $display("SVA ERROR PM_ZERO_REG"); $fatal(1, "SVA PM_ZERO_REG"); end

    a_PM_ZERO_WAIT: assert property (@(posedge clk)
        defined_q && enabled("PM_ZERO_WAIT") && zero_wait |->
        !pm_rdy_o)
        else begin $display("SVA ERROR PM_ZERO_WAIT"); $fatal(1, "SVA PM_ZERO_WAIT"); end

    a_PM_RST: assert property (@(posedge clk)
        enabled("PM_RST") && !rst_n |-> !sram_ce_o)
        else begin $display("SVA ERROR PM_RST"); $fatal(1, "SVA PM_RST"); end

    a_PM_RST_MID: assert property (@(posedge clk)
        defined_q && enabled("PM_RST_MID") && !rst_n && prev_rst_n_q |->
        (!sram_ce_o && (!prev_fetch_q || pm_rvalid_o) &&
         (cfg_due_q <= 1 || !cfg_ack_o)))
        else begin $display("SVA ERROR PM_RST_MID"); $fatal(1, "SVA PM_RST_MID"); end

    a_CFG_ENV_HOLD: assert property (@(posedge clk)
        defined_q && enabled("CFG_ENV_HOLD") && rst_n && cfg_outstanding_q && !cfg_ack_o |->
        (cfg_req_i && cfg_we_i == saved_we_q && cfg_addr_i == saved_addr_q &&
         cfg_wdata_i == saved_data_q))
        else begin $display("SVA ERROR CFG_ENV_HOLD"); $fatal(1, "SVA CFG_ENV_HOLD"); end

    a_CFG_ONCE: assert property (@(posedge clk)
        defined_q && enabled("CFG_ONCE") && cfg_ack_o |-> !prev_ack_q)
        else begin $display("SVA ERROR CFG_ONCE"); $fatal(1, "SVA CFG_ONCE"); end

    a_CFG_ENV_ADDR: assert property (@(posedge clk)
        defined_q && enabled("CFG_ENV_ADDR") && rst_n && cfg_req_i |->
        ((program_addr || control_addr) && cfg_addr_i[1:0] == 2'b00))
        else begin $display("SVA ERROR CFG_ENV_ADDR"); $fatal(1, "SVA CFG_ENV_ADDR"); end

    a_CFG_RDATA: assert property (@(posedge clk)
        defined_q && enabled("CFG_RDATA") && cfg_ack_o && cfg_we_i |->
        cfg_rdata_o == 0)
        else begin $display("SVA ERROR CFG_RDATA"); $fatal(1, "SVA CFG_RDATA"); end

    a_CFG_RDATA_IDLE: assert property (@(posedge clk)
        defined_q && enabled("CFG_RDATA") && rst_n &&
        (!cfg_ack_o || cfg_we_i) |-> cfg_rdata_o == 32'b0)
        else begin $display("SVA ERROR CFG_RDATA"); $fatal(1, "SVA CFG_RDATA"); end

    a_PM_CFG_BOUND: assert property (@(posedge clk)
        defined_q && enabled("PM_CFG_BOUND") && bound_valid_q |->
        bound_age_q <= STARVE_LIMIT_W + 2)
        else begin $display("SVA ERROR PM_CFG_BOUND"); $fatal(1, "SVA PM_CFG_BOUND"); end

    a_PM_FETCH_LOSS: assert property (@(posedge clk)
        defined_q && enabled("PM_FETCH_LOSS") && loss_valid_q &&
        loss_rejected_fetch |->
        (loss_age_q + 1'b1) >= (STARVE_LIMIT_W + 3))
        else begin $display("SVA ERROR PM_FETCH_LOSS"); $fatal(1, "SVA PM_FETCH_LOSS"); end

    a_PM_RST_CONSEC: assert property (@(posedge clk)
        defined_q && enabled("PM_RST") && !rst_n && !prev_rst_n_q |->
        (!sram_ce_o && !pm_rdy_o && !pm_rvalid_o && !cfg_ack_o &&
         cfg_rdata_o == 32'b0))
        else begin $display("SVA ERROR PM_RST_CONSEC"); $fatal(1, "SVA PM_RST_CONSEC"); end

    a_PM_RST_POST: assert property (@(posedge clk)
        defined_q && enabled("PM_RST") && rst_n && reset_sample_q |->
        (!pm_rvalid_o && !cfg_ack_o && cfg_rdata_o == 32'b0))
        else begin $display("SVA ERROR PM_RST_POST"); $fatal(1, "SVA PM_RST_POST"); end

    final begin
        if (enabled("PM_GRANT") && hits_grant == 0) $fatal(1, "SVA PM_GRANT unseen");
        if (enabled("PM_RDY") && hits_rdy == 0) $fatal(1, "SVA PM_RDY unseen");
        if (enabled("PM_STARVE") && hits_starve == 0) $fatal(1, "SVA PM_STARVE unseen");
        if (enabled("PM_FETCH") && hits_fetch == 0) $fatal(1, "SVA PM_FETCH unseen");
        if (enabled("PM_CFG_WR") && hits_cfg_wr == 0) $fatal(1, "SVA PM_CFG_WR unseen");
        if (enabled("PM_CFG_RD") && hits_cfg_rd == 0) $fatal(1, "SVA PM_CFG_RD unseen");
        if (enabled("PM_ZERO") && hits_zero == 0) $fatal(1, "SVA PM_ZERO unseen");
        if (enabled("PM_ZERO_REG") && hits_zero_reg == 0) $fatal(1, "SVA PM_ZERO_REG unseen");
        if (enabled("PM_ZERO_WAIT") && hits_zero_wait == 0) $fatal(1, "SVA PM_ZERO_WAIT unseen");
        if (enabled("PM_RST") && hits_rst == 0) $fatal(1, "SVA PM_RST unseen");
        if (enabled("PM_RST_MID") && hits_rst_mid == 0) $fatal(1, "SVA PM_RST_MID unseen");
        if (enabled("CFG_ENV_HOLD") && hits_cfg_env == 0) $fatal(1, "SVA CFG_ENV_HOLD unseen");
        if (enabled("CFG_ENV_ADDR") && hits_cfg_addr == 0) $fatal(1, "SVA CFG_ENV_ADDR unseen");
        if (enabled("CFG_ONCE") && hits_cfg_once == 0) $fatal(1, "SVA CFG_ONCE unseen");
        if (enabled("CFG_RDATA") && hits_cfg_rdata == 0) $fatal(1, "SVA CFG_RDATA unseen");
        if (enabled("PM_CFG_BOUND") && hits_bound == 0) $fatal(1, "SVA PM_CFG_BOUND unseen");
        if (enabled("PM_FETCH_LOSS") && hits_loss == 0) $fatal(1, "SVA PM_FETCH_LOSS unseen");
    end
endmodule

bind ct_pm ct_pm_sva #(.STARVE_LIMIT(STARVE_LIMIT)) pin_checks (
    .clk(clk), .rst_n(rst_n), .pm_req_i(pm_req_i), .pm_addr_i(pm_addr_i),
    .pm_rdy_o(pm_rdy_o), .pm_rvalid_o(pm_rvalid_o),
    .cfg_req_i(cfg_req_i), .cfg_we_i(cfg_we_i), .cfg_addr_i(cfg_addr_i),
    .cfg_wdata_i(cfg_wdata_i), .cfg_ack_o(cfg_ack_o), .cfg_rdata_o(cfg_rdata_o),
    .sram_ce_o(sram_ce_o), .sram_we_o(sram_we_o), .sram_addr_o(sram_addr_o),
    .sram_wmask_o(sram_wmask_o), .sram_wdata_o(sram_wdata_o));
