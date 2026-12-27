/* Port-only formal checks for the ct_pm storage-port contract. */
`ifdef CT_PM_CONTROL_TASK
/* verilator lint_off DECLFILENAME */
module ct_pm_checks #(
    parameter int PM_DEPTH = 1024,
    parameter int STARVE_LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic pm_req_i,
    input logic [9:0] pm_addr_i,
    input logic pm_rdy_o,
    input logic pm_rvalid_o,
    input logic [127:0] pm_rdata_o,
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
    input logic [127:0] sram_wdata_o,
    input logic [127:0] sram_rdata_i
);
    localparam logic [19:0] PM_FIRST = 20'h20000;
    localparam logic [19:0] PM_LAST = 20'h23fff;
    localparam logic [19:0] MC_FIRST = 20'h36070;
    localparam logic [19:0] MC_LAST = 20'h36073;
    localparam logic [9:0] LAST_ROW = 10'(PM_DEPTH - 1);
    localparam int WAIT_W = $clog2(STARVE_LIMIT + 3);

    logic defined;
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    function automatic logic [31:0] line_word(input logic [127:0] line,
                                               input logic [1:0] word);
        case (word)
            2'd0: line_word = line[31:0];
            2'd1: line_word = line[63:32];
            2'd2: line_word = line[95:64];
            default: line_word = line[127:96];
        endcase
    endfunction

    function automatic logic [127:0] word_data(input logic [31:0] value,
                                               input logic [1:0] word);
        word_data = '0;
        case (word)
            2'd0: word_data[31:0] = value;
            2'd1: word_data[63:32] = value;
            2'd2: word_data[95:64] = value;
            default: word_data[127:96] = value;
        endcase
    endfunction

    logic prev_rst_q, zero_q;
    logic [9:0] zero_row_q;
    logic cfg_pending_q, cfg_used_q;
    logic cfg_we_q, cfg_program_q;
    logic [19:0] cfg_addr_q;
    logic [31:0] cfg_wdata_q;
    logic [2:0] cfg_due_q;
    logic [WAIT_W-1:0] cfg_wait_q;
    logic cfg_rd_use_q;
    logic [127:0] cfg_rd_data_q;
    logic [1:0] cfg_rd_word_q;
    logic mc_read_zero_q;

    logic pm_rdy_prev_q, pm_valid_prev_q, fetch_prev_q;
    logic cfg_ack_prev_q;
    logic [31:0] cfg_rdata_prev_q;

    wire cfg_addr_program = (cfg_addr_i >= PM_FIRST) && (cfg_addr_i <= PM_LAST);
    wire cfg_addr_mc = (cfg_addr_i >= MC_FIRST) && (cfg_addr_i <= MC_LAST);
    wire cfg_ack_ref = cfg_due_q == 3'd1;
    wire cfg_accept_ref = rst_n && cfg_req_i && !cfg_pending_q && !cfg_ack_ref;
    wire cfg_eff = cfg_pending_q || cfg_accept_ref;
    wire cfg_eff_we = cfg_pending_q ? cfg_we_q : cfg_we_i;
    wire [19:0] cfg_eff_addr = cfg_pending_q ? cfg_addr_q : cfg_addr_i;
    wire [31:0] cfg_eff_wdata = cfg_pending_q ? cfg_wdata_q : cfg_wdata_i;
    wire cfg_eff_program = cfg_pending_q ? cfg_program_q :
                           (cfg_accept_ref && cfg_addr_program);
    wire force_ref = cfg_pending_q && cfg_program_q &&
                     cfg_wait_q >= WAIT_W'(STARVE_LIMIT);
    wire pm_rdy_ref = prev_rst_q && !zero_q && !force_ref;
    wire fetch_ref = rst_n && pm_req_i && pm_rdy_ref;
    wire cfg_use_ref = rst_n && !zero_q && cfg_eff_program && !fetch_ref &&
                       (!cfg_pending_q || !cfg_used_q);
    wire [9:0] cfg_eff_row = cfg_eff_addr[13:4];
    wire [1:0] cfg_eff_word = cfg_eff_addr[3:2];
    wire [31:0] cfg_rd_ref = line_word(cfg_rd_data_q, cfg_rd_word_q);
    wire mc_rd_ref = cfg_ack_ref && !cfg_program_q && !cfg_we_q;
    wire cfg_program_rd_ref = cfg_ack_ref && cfg_program_q && !cfg_we_q;
    wire cfg_program_wr_ref = cfg_ack_ref && cfg_program_q && cfg_we_q;
    wire cfg_hold_ok = !rst_n || !cfg_pending_q ||
                       (cfg_req_i && cfg_we_i == cfg_we_q &&
                        cfg_addr_i == cfg_addr_q && cfg_wdata_i == cfg_wdata_q);
    wire cfg_addr_ok = !rst_n || !cfg_req_i ||
                       (((cfg_addr_i >= PM_FIRST) && (cfg_addr_i <= PM_LAST)) ||
                        ((cfg_addr_i >= MC_FIRST) && (cfg_addr_i <= MC_LAST))) &&
                       cfg_addr_i[1:0] == 2'b00;

    /* This history-only tracker is independent of the reference scheduler. */
    logic hist_pending_q, hist_used_q, hist_program_q;
    logic [19:0] hist_addr_q;
    logic [5:0] hist_wait_q;
    wire hist_fetch = rst_n && pm_req_i && pm_rdy_o && sram_ce_o && !sram_we_o;
    wire hist_zero = rst_n && sram_ce_o && sram_we_o &&
                     sram_wmask_o == 4'b1111 && sram_wdata_o == '0;
    wire hist_cfg_grant = rst_n && hist_pending_q && hist_program_q &&
                          sram_ce_o && !hist_fetch &&
                          sram_addr_o == hist_addr_q[13:4];
    wire hist_accept = rst_n && cfg_req_i && !hist_pending_q && !cfg_ack_o;
    wire hist_force = hist_pending_q && !hist_used_q &&
                      hist_wait_q >= 6'(STARVE_LIMIT);
    logic loss_seen_q;
    logic [5:0] loss_gap_q;
    wire loss_low = rst_n && prev_rst_q && !pm_rdy_o && !hist_zero;

    logic bound_pending_q;
    logic [5:0] bound_age_q;

    always @(posedge clk) begin
        if (defined || !rst_n) begin
            if (rst_n) begin
                CFG_ENV_HOLD: assume (cfg_hold_ok);
                CFG_ENV_ADDR: assume (cfg_addr_ok);
            end

`ifdef CT_PM_COVER_ZERO
            if (defined && !zero_q && !cfg_pending_q) begin
                PM_ZERO_COVER_START_ENV: assume (rst_n && cfg_req_i &&
                    cfg_we_i && cfg_addr_i == MC_FIRST && cfg_wdata_i[0]);
            end
            if (defined && zero_q) begin
                PM_ZERO_COVER_ENV: assume (rst_n && !pm_req_i && !cfg_req_i &&
                                           sram_rdata_i == '0);
            end
`endif

`ifndef CT_PM_COVER_TASK
            PM_GRANT: assert (
                sram_ce_o == (rst_n && (zero_q || fetch_ref || cfg_use_ref)) &&
                (!rst_n || !zero_q ||
                    (sram_we_o && sram_addr_o == zero_row_q &&
                     sram_wmask_o == 4'b1111 && sram_wdata_o == '0)) &&
                (!fetch_ref || (!sram_we_o && sram_addr_o == pm_addr_i)) &&
                (!cfg_use_ref ||
                    (sram_we_o == cfg_eff_we && sram_addr_o == cfg_eff_row &&
                     (!cfg_eff_we || sram_wmask_o == (4'b0001 << cfg_eff_word)) &&
                     (!cfg_eff_we ||
                      line_word(sram_wdata_o, cfg_eff_word) == cfg_eff_wdata))));

            PM_RDY: assert (!defined || !rst_n || (pm_rdy_o == pm_rdy_ref));

            if (rst_n && prev_rst_q && !zero_q) begin
                if (hist_force) begin
                    PM_STARVE_FORCE: assert (!pm_rdy_o && hist_cfg_grant);
                end else if (hist_pending_q && !hist_used_q && pm_req_i) begin
                    PM_STARVE_BEFORE: assert (pm_rdy_o);
                end
            end

            PM_FETCH: assert (!defined || (pm_rvalid_o ==
                (rst_n ? fetch_prev_q : (prev_rst_q ? fetch_prev_q : 1'b0))));
            if (defined && pm_rvalid_o)
                    PM_FETCH_DATA: assert (pm_rdata_o == sram_rdata_i);

            if (defined && cfg_program_wr_ref) begin
                PM_CFG_WR: assert (cfg_ack_o && cfg_rdata_o == 32'b0);
            end
            if (defined && cfg_program_rd_ref) begin
                PM_CFG_RD: assert (cfg_ack_o && cfg_rdata_o == cfg_rd_ref);
            end
            if (defined && (mc_rd_ref || (cfg_ack_ref && !cfg_program_q && cfg_we_q))) begin
                PM_ZERO_REG: assert (cfg_ack_o &&
                    (cfg_we_q || cfg_rdata_o == {31'b0, mc_read_zero_q}));
            end

            if (defined && zero_q && cfg_pending_q && cfg_program_q) begin
                PM_ZERO_WAIT: assert (!cfg_ack_o &&
                    !(sram_ce_o && !(sram_we_o && sram_wmask_o == 4'b1111 &&
                                      sram_wdata_o == '0)));
            end
            if (defined && cfg_pending_q && cfg_used_q && cfg_program_q && rst_n) begin
                CFG_ONCE: assert (!(sram_ce_o && !hist_fetch &&
                    sram_addr_o == cfg_addr_q[13:4]));
            end

            if (defined && bound_pending_q && !zero_q && bound_age_q >= 6'(STARVE_LIMIT + 2)) begin
                PM_CFG_BOUND: assert (cfg_ack_o);
            end

            if (defined && loss_low && loss_seen_q) begin
                PM_FETCH_LOSS: assert (loss_gap_q >= 6'd18);
            end

            CFG_ACK: assert (!defined || (cfg_ack_o ==
                (rst_n ? cfg_ack_ref : (prev_rst_q ? cfg_ack_ref : 1'b0))));
            CFG_RDATA: assert (!defined || (cfg_rdata_o ==
                    (rst_n ? ((cfg_program_rd_ref ? cfg_rd_ref :
                           (mc_rd_ref ? {31'b0, mc_read_zero_q} : 32'b0))) :
                          (prev_rst_q ? (cfg_program_rd_ref ? cfg_rd_ref :
                           (mc_rd_ref ? {31'b0, mc_read_zero_q} : 32'b0)) : 32'b0))));

            if (defined && cfg_ack_ref && !cfg_program_q && cfg_we_q) begin
                CFG_RAZ_WI: assert (cfg_rdata_o == 32'b0);
            end
            if (defined && cfg_ack_ref && !cfg_program_q && !cfg_we_q) begin
                CFG_RAZ_WI_BITS: assert (cfg_rdata_o[31:1] == '0);
            end

            if (!rst_n && defined && prev_rst_q) begin
                PM_RST: assert (!sram_ce_o);
                    PM_RST_MID: assert (pm_rdy_o == pm_rdy_ref &&
                        pm_rvalid_o == fetch_prev_q &&
                        cfg_ack_o == cfg_ack_ref &&
                        cfg_rdata_o == (cfg_program_rd_ref ? cfg_rd_ref :
                            (mc_rd_ref ? {31'b0, mc_read_zero_q} : 32'b0)));
            end

            if (rst_n && zero_q) begin
                PM_ZERO: assert (sram_ce_o && sram_we_o &&
                    sram_addr_o == zero_row_q && sram_wmask_o == 4'b1111 &&
                    sram_wdata_o == '0);
            end
`endif

`ifdef CT_PM_COVER_GRANT
            PM_GRANT_COVER_FETCH: cover (defined && rst_n && fetch_ref &&
                                         sram_ce_o && !sram_we_o &&
                                         sram_addr_o == pm_addr_i);
            PM_GRANT_COVER_CFG: cover (defined && rst_n && cfg_use_ref &&
                                       sram_ce_o && sram_addr_o == cfg_eff_row);
`endif
`ifdef CT_PM_COVER_RDY
            PM_RDY_COVER_NORMAL: cover (defined && rst_n && prev_rst_q &&
                                        !zero_q && !force_ref && pm_rdy_o);
            PM_RDY_COVER_FIRST: cover (defined && rst_n && !prev_rst_q &&
                                       !pm_rdy_o);
            PM_RDY_COVER_RESET: cover (defined && !rst_n && prev_rst_q &&
                                       pm_rdy_o == pm_rdy_ref);
`endif
`ifdef CT_PM_COVER_STARVE
            PM_STARVE_COVER_BEFORE: cover (defined && rst_n && prev_rst_q &&
                !zero_q && hist_pending_q && !hist_used_q &&
                hist_wait_q == 6'(STARVE_LIMIT - 1) && pm_req_i && pm_rdy_o);
            PM_STARVE_COVER_FORCE: cover (defined && rst_n && prev_rst_q &&
                !zero_q && hist_force && !pm_rdy_o && hist_cfg_grant);
`endif
`ifdef CT_PM_COVER_FETCH
            PM_FETCH_COVER_RETURN: cover (defined && fetch_prev_q &&
                                          pm_rvalid_o);
`endif
`ifdef CT_PM_COVER_CFG_WR
            PM_CFG_WR_COVER_ACK: cover (defined && cfg_program_wr_ref &&
                                        cfg_ack_o && cfg_rdata_o == 32'b0);
`endif
`ifdef CT_PM_COVER_CFG_RD
            PM_CFG_RD_COVER_ACK: cover (defined && cfg_program_rd_ref &&
                                        cfg_ack_o && cfg_rdata_o == cfg_rd_ref);
`endif
`ifdef CT_PM_COVER_ZERO
            PM_ZERO_COVER_START: cover (defined && rst_n && zero_q &&
                                        zero_row_q == 10'd0 && sram_ce_o &&
                                        sram_we_o && sram_wmask_o == 4'b1111);
            PM_ZERO_COVER_MIDDLE: cover (defined && rst_n && zero_q &&
                                         zero_row_q == LAST_ROW / 2 &&
                                         sram_ce_o && sram_we_o &&
                                         sram_wmask_o == 4'b1111);
            PM_ZERO_COVER_LAST: cover (defined && rst_n && zero_q &&
                                       zero_row_q == LAST_ROW && sram_ce_o &&
                                       sram_we_o && sram_wmask_o == 4'b1111);
`endif
`ifdef CT_PM_COVER_ZERO_REG
            PM_ZERO_REG_COVER_READ: cover (defined && mc_rd_ref &&
                                           cfg_ack_o &&
                                           cfg_rdata_o == {31'b0, mc_read_zero_q});
            PM_ZERO_REG_COVER_WRITE: cover (defined && cfg_ack_ref &&
                                            !cfg_program_q && cfg_we_q &&
                                            cfg_ack_o && cfg_rdata_o == 32'b0);
`endif
`ifdef CT_PM_COVER_ZERO_WAIT
            PM_ZERO_WAIT_COVER: cover (defined && rst_n && zero_q &&
                cfg_pending_q && cfg_program_q && !cfg_ack_o && sram_ce_o &&
                sram_we_o && sram_wmask_o == 4'b1111 && sram_wdata_o == '0);
`endif
`ifdef CT_PM_COVER_CFG_ONCE
            CFG_ONCE_COVER: cover (defined && rst_n && cfg_pending_q &&
                                   cfg_used_q && cfg_program_q &&
                                   !hist_fetch && !sram_ce_o);
`endif
`ifdef CT_PM_COVER_CFG_RDATA
            CFG_RDATA_COVER: cover (defined && cfg_program_rd_ref &&
                                    cfg_ack_o && cfg_rdata_o == cfg_rd_ref);
`endif
`ifdef CT_PM_COVER_RST
            PM_RST_COVER: cover (!rst_n && defined && prev_rst_q &&
                                 !sram_ce_o);
`endif
`ifdef CT_PM_COVER_RST_MID
            PM_RST_MID_COVER_FETCH: cover (!rst_n && defined && prev_rst_q &&
                !sram_ce_o && fetch_prev_q && pm_rvalid_o);
            PM_RST_MID_COVER_CFG: cover (!rst_n && defined && prev_rst_q &&
                !sram_ce_o && cfg_pending_q && !cfg_ack_ref && !cfg_ack_o);
`endif
        end

        pm_rdy_prev_q <= pm_rdy_o;
        pm_valid_prev_q <= pm_rvalid_o;
        fetch_prev_q <= fetch_ref;
        cfg_ack_prev_q <= cfg_ack_o;
        cfg_rdata_prev_q <= cfg_rdata_o;

        if (!rst_n) begin
            prev_rst_q <= 1'b0;
            zero_q <= 1'b0;
            zero_row_q <= '0;
            cfg_pending_q <= 1'b0;
            cfg_used_q <= 1'b0;
            cfg_due_q <= '0;
            cfg_wait_q <= '0;
            cfg_rd_use_q <= 1'b0;
            cfg_rd_data_q <= '0;
            cfg_rd_word_q <= '0;
            mc_read_zero_q <= 1'b0;
            bound_pending_q <= 1'b0;
            bound_age_q <= '0;
            hist_pending_q <= 1'b0;
            hist_used_q <= 1'b0;
            hist_program_q <= 1'b0;
            hist_addr_q <= '0;
            hist_wait_q <= '0;
            loss_seen_q <= 1'b0;
            loss_gap_q <= '0;
            fetch_prev_q <= 1'b0;
        end else begin
            prev_rst_q <= 1'b1;

            if (cfg_rd_use_q)
                cfg_rd_data_q <= sram_rdata_i;
            cfg_rd_use_q <= cfg_use_ref && !cfg_eff_we;
            if (cfg_use_ref && !cfg_eff_we)
                cfg_rd_word_q <= cfg_eff_word;

            if (zero_q) begin
                if (zero_row_q == LAST_ROW)
                    zero_q <= 1'b0;
                else
                    zero_row_q <= zero_row_q + 1'b1;
            end
            if (cfg_accept_ref && !cfg_eff_program && cfg_eff_we &&
                cfg_eff_wdata[0] && !zero_q) begin
                zero_q <= 1'b1;
                zero_row_q <= '0;
            end

            if (cfg_eff && !cfg_eff_program && !cfg_eff_we && cfg_accept_ref)
                mc_read_zero_q <= zero_q;

            if (cfg_accept_ref) begin
                cfg_pending_q <= 1'b1;
                cfg_used_q <= cfg_use_ref;
                cfg_we_q <= cfg_we_i;
                cfg_program_q <= cfg_addr_program;
                cfg_addr_q <= cfg_addr_i;
                cfg_wdata_q <= cfg_wdata_i;
                cfg_due_q <= cfg_addr_mc ? 3'd1 : (cfg_use_ref ? 3'd2 : 3'd0);
                cfg_wait_q <= (cfg_addr_program && fetch_ref) ? 1 : 0;
            end else if (cfg_pending_q) begin
                if (cfg_due_q == 3'd1) begin
                    cfg_pending_q <= 1'b0;
                    cfg_used_q <= 1'b0;
                    cfg_due_q <= '0;
                end else if (cfg_due_q != 0) begin
                    cfg_due_q <= cfg_due_q - 1'b1;
                end else if (cfg_use_ref) begin
                    cfg_used_q <= 1'b1;
                    cfg_due_q <= 3'd2;
                    cfg_wait_q <= '0;
                end else if (cfg_program_q && fetch_ref &&
                             cfg_wait_q < WAIT_W'(STARVE_LIMIT + 1)) begin
                    cfg_wait_q <= cfg_wait_q + 1'b1;
                end
            end

            if (bound_pending_q) begin
                if (cfg_ack_ref)
                    bound_pending_q <= 1'b0;
                else if (zero_q)
                    bound_age_q <= '0;
                else if (bound_age_q < 6'd63)
                    bound_age_q <= bound_age_q + 1'b1;
            end else if (cfg_accept_ref && cfg_addr_program) begin
                bound_pending_q <= 1'b1;
                bound_age_q <= '0;
            end

            if (hist_accept) begin
                hist_pending_q <= cfg_addr_program;
                hist_program_q <= cfg_addr_program;
                hist_addr_q <= cfg_addr_i;
                hist_used_q <= hist_cfg_grant;
                hist_wait_q <= hist_fetch ? 1 : 0;
            end else if (hist_pending_q) begin
                if (cfg_ack_o)
                    hist_pending_q <= 1'b0;
                else if (hist_cfg_grant)
                    hist_used_q <= 1'b1;
                else if (hist_fetch && hist_wait_q < 6'(STARVE_LIMIT))
                    hist_wait_q <= hist_wait_q + 1'b1;
            end

            if (loss_low) begin
                if (loss_seen_q)
                    loss_gap_q <= '0;
                else begin
                    loss_seen_q <= 1'b1;
                    loss_gap_q <= '0;
                end
            end else if (loss_seen_q && loss_gap_q < 6'd63) begin
                loss_gap_q <= loss_gap_q + 1'b1;
            end
        end
    end

endmodule
/* verilator lint_on DECLFILENAME */

bind ct_pm ct_pm_checks #(.PM_DEPTH(PM_DEPTH), .STARVE_LIMIT(STARVE_LIMIT)) contract (.*);
`endif

`ifdef CT_PM_COVER_ZERO
/* Port-only clear sweep coverage.  The tracker follows the observed SRAM port. */
/* verilator lint_off DECLFILENAME */
module ct_pm_zero_cover #(
    parameter int PM_DEPTH = 1024
) (
    input logic clk,
    input logic rst_n,
    input logic sram_ce_o,
    input logic sram_we_o,
    input logic [9:0] sram_addr_o,
    input logic [3:0] sram_wmask_o,
    input logic [127:0] sram_wdata_o
);
    localparam logic [9:0] LAST_ROW = 10'(PM_DEPTH - 1);
    logic defined;
    logic zero_seen_q;
    logic [9:0] zero_row_q;
    wire zero_port = rst_n && sram_ce_o && sram_we_o &&
                     sram_wmask_o == 4'b1111 && sram_wdata_o == '0;

    oxd_formal_reset_history zero_reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    always @(posedge clk) begin
        PM_ZERO_COVER_START: cover (defined && zero_port &&
                                    sram_addr_o == 10'd0);
        PM_ZERO_COVER_MIDDLE: cover (defined && zero_seen_q && zero_port &&
                                     zero_row_q == LAST_ROW / 2 &&
                                     sram_addr_o == zero_row_q);
        PM_ZERO_COVER_LAST: cover (defined && zero_seen_q && zero_port &&
                                   zero_row_q == LAST_ROW &&
                                   sram_addr_o == zero_row_q);

        if (!rst_n) begin
            zero_seen_q <= 1'b0;
            zero_row_q <= '0;
        end else if (zero_port) begin
            if (!zero_seen_q) begin
                zero_seen_q <= sram_addr_o == 10'd0;
                zero_row_q <= sram_addr_o + 1'b1;
            end else if (sram_addr_o == zero_row_q) begin
                zero_row_q <= zero_row_q + 1'b1;
            end else begin
                zero_seen_q <= 1'b0;
                zero_row_q <= '0;
            end
        end else begin
            zero_seen_q <= 1'b0;
            zero_row_q <= '0;
        end
    end
endmodule
/* verilator lint_on DECLFILENAME */

bind ct_pm ct_pm_zero_cover #(.PM_DEPTH(PM_DEPTH)) zero_contract (
    .clk(clk), .rst_n(rst_n), .sram_ce_o(sram_ce_o), .sram_we_o(sram_we_o),
    .sram_addr_o(sram_addr_o), .sram_wmask_o(sram_wmask_o),
    .sram_wdata_o(sram_wdata_o)
);
`endif

`ifdef CT_PM_CONTENT_TASK
/* One arbitrary row and word are tracked through the SRAM port contract. */
/* verilator lint_off DECLFILENAME */
module ct_pm_content_checks #(
    parameter int PM_DEPTH = 1024,
    parameter int STARVE_LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic pm_req_i,
    input logic [9:0] pm_addr_i,
    input logic pm_rdy_o,
    input logic pm_rvalid_o,
    input logic [127:0] pm_rdata_o,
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
    input logic [127:0] sram_wdata_o,
    input logic [127:0] sram_rdata_i
);
    localparam logic [19:0] PM_FIRST = 20'h20000;
    localparam logic [19:0] PM_LAST = 20'h23fff;
    localparam logic [19:0] MC_FIRST = 20'h36070;
    localparam logic [19:0] MC_LAST = 20'h36073;
    localparam logic [9:0] LAST_ROW = 10'(PM_DEPTH - 1);
    localparam int WAIT_W = $clog2(STARVE_LIMIT + 3);

    logic defined;
    oxd_formal_reset_history content_reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    /* These two registers are intentionally unconstrained constants. */
    logic [9:0] tracked_row_q;
    logic [1:0] tracked_word_q;
    logic tracked_known_q;
    logic [31:0] tracked_value_q;

    logic prev_rst_q, zero_q;
    logic [9:0] zero_row_q;
    logic cfg_pending_q, cfg_used_q;
    logic cfg_we_q, cfg_program_q;
    logic [19:0] cfg_addr_q;
    logic [31:0] cfg_wdata_q;
    logic [2:0] cfg_due_q;
    logic [WAIT_W-1:0] cfg_wait_q;
    logic cfg_rd_use_q;
    logic [1:0] cfg_rd_word_q;
    logic [9:0] cfg_rd_row_q;
    logic cfg_rd_known_q;
    logic [31:0] cfg_rd_value_q;
    logic fetch_prev_q, fetch_known_q;
    logic [9:0] fetch_row_q;
    logic [31:0] fetch_value_q;

    wire cfg_addr_program = (cfg_addr_i >= PM_FIRST) && (cfg_addr_i <= PM_LAST);
    wire cfg_addr_mc = (cfg_addr_i >= MC_FIRST) && (cfg_addr_i <= MC_LAST);
    wire cfg_ack_ref = cfg_due_q == 3'd1;
    wire cfg_accept_ref = rst_n && cfg_req_i && !cfg_pending_q && !cfg_ack_ref;
    wire cfg_eff = cfg_pending_q || cfg_accept_ref;
    wire cfg_eff_we = cfg_pending_q ? cfg_we_q : cfg_we_i;
    wire [19:0] cfg_eff_addr = cfg_pending_q ? cfg_addr_q : cfg_addr_i;
    wire cfg_eff_program = cfg_pending_q ? cfg_program_q :
                           (cfg_accept_ref && cfg_addr_program);
    wire force_ref = cfg_pending_q && cfg_program_q &&
                     cfg_wait_q >= WAIT_W'(STARVE_LIMIT);
    wire pm_rdy_ref = prev_rst_q && !zero_q && !force_ref;
    wire fetch_ref = rst_n && pm_req_i && pm_rdy_ref;
    wire cfg_use_ref = rst_n && !zero_q && cfg_eff_program && !fetch_ref &&
                       (!cfg_pending_q || !cfg_used_q);
    wire [9:0] cfg_eff_row = cfg_eff_addr[13:4];
    wire [1:0] cfg_eff_word = cfg_eff_addr[3:2];
    wire write_ref = zero_q || (cfg_use_ref && cfg_eff_we);
    wire [9:0] write_row_ref = zero_q ? zero_row_q : cfg_eff_row;
    wire [1:0] write_word_ref = cfg_eff_word;
    wire [31:0] write_value_ref = zero_q ? 32'b0 : cfg_wdata_i;
    wire write_selected_ref = write_ref &&
                              (write_row_ref == tracked_row_q) &&
                              (zero_q || cfg_eff_word == tracked_word_q);

    always @(posedge clk) begin
        tracked_row_q <= tracked_row_q;
        tracked_word_q <= tracked_word_q;
        if (defined) begin
            if (fetch_prev_q && fetch_row_q == tracked_row_q && pm_rvalid_o)
                CT_PM_CONTENT_FETCH: assert
                    (pm_rdata_o[tracked_word_q*32 +: 32] ==
                     sram_rdata_i[tracked_word_q*32 +: 32]);
            if (cfg_rd_use_q && cfg_rd_known_q && cfg_rd_row_q == tracked_row_q &&
                cfg_rd_word_q == tracked_word_q)
                SRAM_RD_TRACK: assume
                    (sram_rdata_i[tracked_word_q*32 +: 32] == cfg_rd_value_q);
            if (fetch_prev_q && fetch_known_q && fetch_row_q == tracked_row_q &&
                tracked_word_q == tracked_word_q)
                SRAM_RD_FETCH_TRACK: assume
                    (sram_rdata_i[tracked_word_q*32 +: 32] == fetch_value_q);
        end

        if (write_selected_ref) begin
            tracked_known_q <= 1'b1;
            tracked_value_q <= write_value_ref;
        end

        if (!rst_n) begin
            prev_rst_q <= 1'b0;
            zero_q <= 1'b0;
            zero_row_q <= '0;
            cfg_pending_q <= 1'b0;
            cfg_used_q <= 1'b0;
            cfg_due_q <= '0;
            cfg_wait_q <= '0;
            cfg_rd_use_q <= 1'b0;
            cfg_rd_known_q <= 1'b0;
            cfg_rd_value_q <= '0;
            fetch_prev_q <= 1'b0;
            fetch_known_q <= 1'b0;
        end else begin
            prev_rst_q <= 1'b1;
            fetch_prev_q <= fetch_ref;
            if (fetch_ref) begin
                fetch_row_q <= pm_addr_i;
                fetch_known_q <= tracked_known_q && tracked_row_q == pm_addr_i;
                fetch_value_q <= tracked_value_q;
            end

            cfg_rd_use_q <= cfg_use_ref && !cfg_eff_we;
            if (cfg_use_ref && !cfg_eff_we) begin
                cfg_rd_row_q <= cfg_eff_row;
                cfg_rd_word_q <= cfg_eff_word;
                cfg_rd_known_q <= tracked_known_q && tracked_row_q == cfg_eff_row;
                cfg_rd_value_q <= tracked_value_q;
            end

            if (zero_q) begin
                if (zero_row_q == LAST_ROW)
                    zero_q <= 1'b0;
                else
                    zero_row_q <= zero_row_q + 1'b1;
            end
            if (cfg_accept_ref && !cfg_eff_program && cfg_eff_we && cfg_wdata_i[0] && !zero_q) begin
                zero_q <= 1'b1;
                zero_row_q <= '0;
            end

            if (cfg_accept_ref) begin
                cfg_pending_q <= 1'b1;
                cfg_used_q <= cfg_use_ref;
                cfg_we_q <= cfg_we_i;
                cfg_program_q <= cfg_addr_program;
                cfg_addr_q <= cfg_addr_i;
                cfg_wdata_q <= cfg_wdata_i;
                cfg_due_q <= cfg_addr_mc ? 3'd1 : (cfg_use_ref ? 3'd2 : 3'd0);
                cfg_wait_q <= (cfg_addr_program && fetch_ref) ? 1 : 0;
            end else if (cfg_pending_q) begin
                if (cfg_due_q == 3'd1) begin
                    cfg_pending_q <= 1'b0;
                    cfg_used_q <= 1'b0;
                    cfg_due_q <= '0;
                end else if (cfg_due_q != 0) begin
                    cfg_due_q <= cfg_due_q - 1'b1;
                end else if (cfg_use_ref) begin
                    cfg_used_q <= 1'b1;
                    cfg_due_q <= 3'd2;
                    cfg_wait_q <= '0;
                end else if (cfg_program_q && fetch_ref &&
                             cfg_wait_q < WAIT_W'(STARVE_LIMIT + 1)) begin
                    cfg_wait_q <= cfg_wait_q + 1'b1;
                end
            end
        end
    end
endmodule
/* verilator lint_on DECLFILENAME */

bind ct_pm ct_pm_content_checks #(.PM_DEPTH(PM_DEPTH), .STARVE_LIMIT(STARVE_LIMIT)) content_contract (.*);
`endif
