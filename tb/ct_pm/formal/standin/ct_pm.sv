/* Synthesizable port-level stand-in for ct_pm. */
`ifndef CT_PM_COVER_ZERO_FAST
module ct_pm #(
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
    localparam logic [19:0] PM_FIRST = 20'h20000;
    localparam logic [19:0] PM_LAST = 20'h23fff;
    localparam logic [19:0] MC_ADDR = 20'h36070;
    localparam logic [9:0] LAST_ROW = 10'(PM_DEPTH - 1);
    localparam int WAIT_W = $clog2(STARVE_LIMIT + 3);

`ifdef FORMAL
    logic formal_defined;
    oxd_formal_reset_history standin_reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(formal_defined)
    );
`else
    wire formal_defined = 1'b0;
`endif
    logic prev_rst_q;
    logic zero_q;
    logic [9:0] zero_row_q;
    logic cfg_pending_q, cfg_used_q;
    logic cfg_we_q, cfg_program_q;
    logic [13:0] cfg_offset_q;
    logic [31:0] cfg_wdata_q;
    logic [2:0] cfg_due_q;
    logic [WAIT_W-1:0] cfg_wait_q;
    logic [1:0] cfg_rd_word_q;
    logic [127:0] cfg_rd_data_q;
    logic cfg_rd_use_q;
    logic cfg_mc_read_zero_q;

    function automatic logic [31:0] line_word(input logic [127:0] line,
                                               input logic [1:0] word);
        case (word)
            2'd0: line_word = line[31:0];
            2'd1: line_word = line[63:32];
            2'd2: line_word = line[95:64];
            default: line_word = line[127:96];
        endcase
    endfunction

    function automatic logic [127:0] put_word(input logic [127:0] line,
                                               input logic [1:0] word,
                                               input logic [31:0] value);
        put_word = line;
        case (word)
            2'd0: put_word[31:0] = value;
            2'd1: put_word[63:32] = value;
            2'd2: put_word[95:64] = value;
            default: put_word[127:96] = value;
        endcase
    endfunction

    wire cfg_addr_program = (cfg_addr_i >= PM_FIRST) && (cfg_addr_i <= PM_LAST);
    wire cfg_addr_mc = (cfg_addr_i >= MC_ADDR) &&
                       (cfg_addr_i <= MC_ADDR + 20'h3);
    logic cfg_ack_state;
    wire cfg_accept = rst_n && cfg_req_i && !cfg_pending_q && !cfg_ack_state;
    wire cfg_eff_we = cfg_pending_q ? cfg_we_q : cfg_we_i;
    wire [31:0] cfg_eff_wdata = cfg_pending_q ? cfg_wdata_q : cfg_wdata_i;
    wire [9:0] cfg_eff_row = cfg_pending_q ? cfg_offset_q[13:4] : cfg_addr_i[13:4];
    wire [1:0] cfg_eff_word = cfg_pending_q ? cfg_offset_q[3:2] : cfg_addr_i[3:2];
    wire [1:0] cfg_eff_low = cfg_pending_q ? cfg_offset_q[1:0] : cfg_addr_i[1:0];
    wire cfg_eff_program = cfg_pending_q ? cfg_program_q :
                           (cfg_accept && cfg_addr_program);
    wire force_cfg = cfg_pending_q && cfg_program_q &&
                     (cfg_wait_q >= WAIT_W'(STARVE_LIMIT));
    wire fetch_use = rst_n && pm_req_i && prev_rst_q && !zero_q && !force_cfg;
    wire cfg_can_use = rst_n && !zero_q && cfg_eff_program &&
                       (cfg_eff_low == 2'b00) && !cfg_used_q && !fetch_use;
    wire reset_first = !rst_n && !formal_defined;
    wire reset_mid = !rst_n && formal_defined && prev_rst_q;

    always_comb begin
        cfg_ack_state = (cfg_due_q == 3'd1);
        if (!rst_n)
            pm_rdy_o = reset_mid ? (!zero_q && !force_cfg) : 1'b0;
        else if (!formal_defined)
            pm_rdy_o = 1'b0;
        else
            pm_rdy_o = prev_rst_q && !zero_q && !force_cfg;

        sram_ce_o = 1'b0;
        sram_we_o = 1'b0;
        sram_addr_o = '0;
        sram_wmask_o = '0;
        sram_wdata_o = '0;
        if (rst_n) begin
            if (zero_q) begin
                sram_ce_o = 1'b1;
                sram_we_o = 1'b1;
                sram_addr_o = zero_row_q;
                sram_wmask_o = 4'b1111;
                sram_wdata_o = '0;
            end else if (pm_req_i && pm_rdy_o) begin
                sram_ce_o = 1'b1;
                sram_addr_o = pm_addr_i;
            end else if (cfg_can_use) begin
                sram_ce_o = 1'b1;
                sram_we_o = cfg_eff_we;
                sram_addr_o = cfg_eff_row;
                sram_wmask_o = cfg_eff_we ? (4'b0001 << cfg_eff_word) : '0;
                if (cfg_eff_we)
                    sram_wdata_o = put_word('0, cfg_eff_word, cfg_eff_wdata);
            end
        end

`ifdef BUG_RDY_RESET
        if (rst_n && !formal_defined)
            pm_rdy_o = 1'b1;
`endif
`ifdef BUG_RDY_FORCE
        if (force_cfg)
            pm_rdy_o = 1'b1;
`endif
`ifdef BUG_STARVE_EARLY
        if (cfg_pending_q && cfg_program_q &&
            cfg_wait_q == WAIT_W'(STARVE_LIMIT - 1))
            pm_rdy_o = 1'b0;
`endif
`ifdef BUG_STARVE_ZERO_EARLY
        if (cfg_pending_q && cfg_program_q && !zero_q &&
            cfg_wait_q == WAIT_W'(STARVE_LIMIT - 1))
            pm_rdy_o = 1'b0;
`endif
`ifdef BUG_STARVE_LATE
        if (force_cfg)
            pm_rdy_o = 1'b1;
`endif
`ifdef BUG_LOSS_EXTRA
        if (rst_n && pm_req_i && !cfg_pending_q)
            pm_rdy_o = 1'b0;
`endif
`ifdef BUG_LOSS_GAP
        if (rst_n && pm_req_i && cfg_pending_q && cfg_program_q)
            pm_rdy_o = 1'b0;
`endif
`ifdef BUG_LOSS_REPEAT
        if (rst_n && pm_req_i && cfg_pending_q && cfg_program_q &&
            cfg_wait_q == WAIT_W'(10))
            pm_rdy_o = 1'b0;
`endif
`ifdef BUG_GRANT_CE
        if (cfg_eff_program && !cfg_used_q && !pm_req_i && !zero_q)
            sram_ce_o = 1'b0;
`endif
`ifdef BUG_GRANT_ADDR
        if (sram_ce_o)
            sram_addr_o = sram_addr_o + 1'b1;
`endif
`ifdef BUG_GRANT_WE
        if (sram_ce_o)
            sram_we_o = !sram_we_o;
`endif
`ifdef BUG_GRANT_MASK
        if (sram_ce_o)
            sram_wmask_o = 4'b1111;
`endif
`ifdef BUG_ZERO_WAIT_GRANT
        if (zero_q && cfg_pending_q && cfg_program_q) begin
            sram_ce_o = 1'b1;
            sram_we_o = cfg_we_q;
            sram_addr_o = cfg_offset_q[13:4];
            sram_wmask_o = cfg_we_q ? (4'b0001 << cfg_offset_q[3:2]) : '0;
        end
`endif
`ifdef BUG_ZERO_ADDR
        if (zero_q)
            sram_addr_o = zero_row_q + 1'b1;
`endif
`ifdef BUG_CONTENT_LASTROW
        if (cfg_can_use && cfg_eff_program && cfg_eff_we &&
            cfg_eff_addr[13:4] == LAST_ROW)
            sram_addr_o = '0;
`endif
`ifdef BUG_RST_CE
        if (!rst_n)
            sram_ce_o = 1'b1;
`endif
`ifdef BUG_RST_SECOND_CE
        if (!rst_n && formal_defined && !prev_rst_q)
            sram_ce_o = 1'b1;
`endif
`ifdef BUG_RAZ_WRITE
        if (cfg_pending_q && !cfg_program_q && cfg_we_q && !zero_q) begin
            sram_ce_o = 1'b1;
            sram_we_o = 1'b1;
        end
`endif
`ifdef BUG_CFG_ONCE_TWICE
        if (cfg_pending_q && cfg_used_q && cfg_program_q) begin
            sram_ce_o = 1'b1;
            sram_we_o = cfg_we_q;
            sram_addr_o = cfg_offset_q[13:4];
            sram_wmask_o = cfg_we_q ? (4'b0001 << cfg_offset_q[3:2]) : '0;
        end
`endif
`ifdef BUG_CFG_ONCE_RETRY
        if (cfg_pending_q && cfg_program_q && cfg_used_q && !pm_req_i) begin
            sram_ce_o = 1'b1;
            sram_we_o = cfg_we_q;
            sram_addr_o = cfg_offset_q[13:4];
            sram_wmask_o = cfg_we_q ? (4'b0001 << cfg_offset_q[3:2]) : '0;
        end
`endif
`ifdef BUG_ZERO_GRANT
        if (zero_q)
            sram_ce_o = 1'b0;
`endif
`ifdef BUG_CFG_ACK_MISS
        cfg_ack_state = 1'b0;
`endif
`ifdef BUG_CFG_ACK_EXTRA
        if (!cfg_pending_q)
            cfg_ack_state = 1'b1;
`endif
`ifdef BUG_ZERO_REG_ACK
        if (cfg_pending_q && !cfg_program_q && cfg_due_q == 3'd1)
            cfg_ack_state = 1'b0;
`endif
`ifdef BUG_BOUND_NOACK
        if (cfg_ack_state && cfg_pending_q)
            cfg_ack_state = 1'b0;
`endif
`ifdef BUG_BOUND_DELAY
        if (cfg_ack_state && cfg_pending_q)
            cfg_ack_state = 1'b0;
`endif
`ifdef BUG_ZERO_WAIT_ACK
        if (cfg_pending_q && cfg_program_q && zero_q)
            cfg_ack_state = 1'b1;
`endif
`ifdef BUG_RST_MID_NOACK
        if (reset_mid)
            cfg_ack_state = 1'b0;
`endif
`ifdef BUG_RDY_SECOND
        if (!rst_n && formal_defined && !prev_rst_q)
            pm_rdy_o = 1'b1;
`endif
        pm_rdata_o = pm_rvalid_o ? sram_rdata_i : '0;
`ifdef BUG_RST_MID_DROP_DATA
        if (reset_mid)
            pm_rdata_o = '0;
`endif
        cfg_ack_o = (rst_n || reset_first || reset_mid) && cfg_ack_state;
        cfg_rdata_o = '0;
        if (cfg_ack_o && cfg_program_q && !cfg_we_q)
            cfg_rdata_o = line_word(cfg_rd_data_q, cfg_rd_word_q);
        else if (cfg_ack_o && !cfg_program_q && !cfg_we_q)
            cfg_rdata_o = {31'b0, cfg_mc_read_zero_q};
`ifdef BUG_RAZ_WRITE
        if (cfg_ack_o && !cfg_program_q && cfg_we_q)
            cfg_rdata_o = 32'h1;
`endif
`ifdef BUG_RST_MID_DROP_DATA
        if (reset_mid)
            cfg_rdata_o = 32'h1;
`endif
`ifdef BUG_CFG_WR_MASK
        if (cfg_ack_o && cfg_program_q && cfg_we_q)
            cfg_rdata_o = 32'h1;
`endif
`ifdef BUG_CFG_WR_LASTROW
        if (cfg_ack_o && cfg_program_q && cfg_we_q &&
            cfg_offset_q[13:4] == LAST_ROW)
            cfg_rdata_o = 32'h1;
`endif
`ifdef BUG_CFG_WR_REPEAT
        if (cfg_ack_o && cfg_program_q && cfg_we_q && cfg_used_q)
            cfg_rdata_o = 32'h1;
`endif
`ifdef BUG_CFG_WR_DEPTH1024
        if (cfg_ack_o && cfg_program_q && cfg_we_q &&
            cfg_offset_q[13:4] == 10'h3ff)
            cfg_rdata_o = 32'h1;
`endif
`ifdef BUG_FETCH_DATA
        if (pm_rvalid_o)
            pm_rdata_o[0] = ~sram_rdata_i[0];
`endif
`ifdef BUG_CFG_RD_DATA
        if (cfg_ack_o && cfg_program_q && !cfg_we_q)
            cfg_rdata_o = ~cfg_rdata_o;
`endif
`ifdef BUG_CFG_RD_LASTROW
        if (cfg_ack_o && cfg_program_q && !cfg_we_q &&
            cfg_offset_q[13:4] == LAST_ROW)
            cfg_rdata_o = ~cfg_rdata_o;
`endif
`ifdef BUG_CFG_RD_REPEAT
        if (cfg_ack_o && cfg_program_q && !cfg_we_q && cfg_used_q)
            cfg_rdata_o = ~cfg_rdata_o;
`endif
`ifdef BUG_CFG_RD_ACK
        if (cfg_ack_o && cfg_program_q && !cfg_we_q)
            cfg_ack_o = 1'b0;
`endif
`ifdef BUG_ZERO_REG_RDATA
        if (cfg_ack_o && !cfg_program_q && !cfg_we_q)
            cfg_rdata_o[1] = 1'b1;
`endif
`ifdef BUG_RAZ_DATA
        if (cfg_ack_o && !cfg_program_q)
            cfg_rdata_o[2] = 1'b1;
`endif
`ifdef BUG_CFG_RDATA_WRITE
        if (cfg_ack_o && cfg_we_q)
            cfg_rdata_o = 32'h1;
`endif
`ifdef BUG_CFG_RDATA_IDLE
        if (!cfg_ack_o)
            cfg_rdata_o = 32'h1;
`endif
    end

    always_ff @(posedge clk) begin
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
            cfg_mc_read_zero_q <= 1'b0;
            cfg_rd_word_q <= '0;
            pm_rvalid_o <= 1'b0;
        end else begin
            prev_rst_q <= 1'b1;
`ifdef BUG_FETCH_VALID
            pm_rvalid_o <= 1'b0;
`elsif BUG_FETCH_LASTROW
            pm_rvalid_o <= prev_rst_q && pm_req_i && pm_rdy_o &&
                           (pm_addr_i != LAST_ROW);
`else
            pm_rvalid_o <= prev_rst_q && pm_req_i && pm_rdy_o;
`endif

            cfg_rd_use_q <= cfg_can_use && !cfg_eff_we;
            if (cfg_rd_use_q)
                cfg_rd_data_q <= sram_rdata_i;
            if (cfg_can_use && !cfg_eff_we)
                cfg_rd_word_q <= cfg_eff_word;

            if (zero_q) begin
                if (zero_row_q == LAST_ROW)
                    zero_q <= 1'b0;
                else
                    zero_row_q <= zero_row_q + 1'b1;
            end
            if (cfg_accept && cfg_addr_mc && cfg_we_i && cfg_wdata_i[0] && !zero_q) begin
                zero_q <= 1'b1;
                zero_row_q <= '0;
            end

            if (cfg_accept) begin
                cfg_pending_q <= 1'b1;
                cfg_used_q <= cfg_addr_program && !zero_q && !fetch_use;
                cfg_we_q <= cfg_we_i;
                cfg_program_q <= cfg_addr_program;
                cfg_offset_q <= cfg_addr_i[13:0];
                cfg_wdata_q <= cfg_wdata_i;
                cfg_mc_read_zero_q <= cfg_addr_mc && !cfg_we_i && zero_q;
                cfg_due_q <= cfg_addr_mc ? 3'd1 :
                             (cfg_addr_program && !zero_q && !fetch_use ? 3'd2 : 3'd0);
                cfg_wait_q <= (cfg_addr_program && !zero_q && pm_req_i) ? 1 : 0;
            end else if (cfg_pending_q) begin
                if (cfg_due_q == 3'd1) begin
                    cfg_pending_q <= 1'b0;
                    cfg_used_q <= 1'b0;
                    cfg_due_q <= '0;
                end else if (cfg_due_q != 0) begin
                    cfg_due_q <= cfg_due_q - 1'b1;
                end else if (cfg_can_use) begin
                    cfg_used_q <= 1'b1;
                    cfg_due_q <= 3'd2;
                    cfg_wait_q <= '0;
                end else if (cfg_program_q && !zero_q && fetch_use &&
                             cfg_wait_q < WAIT_W'(STARVE_LIMIT + 1)) begin
                    cfg_wait_q <= cfg_wait_q + 1'b1;
                end
            end
        end
    end
endmodule
`else
/* The clear-sweep cover is a separate port-level stand-in partition.  It
   retains the request/acknowledge and one-row-per-cycle interface while
   omitting unrelated fetch/configuration state from this deep cover query. */
module ct_pm #(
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
    localparam logic [19:0] MC_ADDR = 20'h36070;
    localparam logic [9:0] LAST_ROW = 10'(PM_DEPTH - 1);
    logic prev_rst_q, zero_q, cfg_pending_q;
    logic [9:0] zero_row_q;
    wire cfg_accept = rst_n && cfg_req_i && !cfg_pending_q;
    wire clear_accept = cfg_accept && cfg_we_i &&
                        cfg_addr_i == MC_ADDR && cfg_wdata_i[0] && !zero_q;

`ifdef FORMAL
    logic formal_defined;
    oxd_formal_reset_history standin_reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(formal_defined)
    );
`endif

    always_comb begin
        pm_rdy_o = prev_rst_q && !zero_q;
        pm_rvalid_o = 1'b0;
        pm_rdata_o = '0;
        cfg_ack_o = cfg_pending_q;
        cfg_rdata_o = '0;
        sram_ce_o = zero_q;
        sram_we_o = zero_q;
        sram_addr_o = zero_q ? zero_row_q : '0;
        sram_wmask_o = zero_q ? 4'b1111 : '0;
        sram_wdata_o = '0;
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            prev_rst_q <= 1'b0;
            zero_q <= 1'b0;
            zero_row_q <= '0;
            cfg_pending_q <= 1'b0;
        end else begin
            prev_rst_q <= 1'b1;
            cfg_pending_q <= 1'b0;
            if (clear_accept) begin
                zero_q <= 1'b1;
                zero_row_q <= '0;
                cfg_pending_q <= 1'b1;
            end else if (zero_q) begin
                if (zero_row_q == LAST_ROW)
                    zero_q <= 1'b0;
                else
                    zero_row_q <= zero_row_q + 1'b1;
            end
        end
    end
endmodule
`endif
