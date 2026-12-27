module ct_pm #(
    parameter int PM_DEPTH = 1024,
    parameter int STARVE_LIMIT = 16
) (
    input  logic         clk,
    input  logic         rst_n,
    input  logic         pm_req_i,
    input  logic [9:0]   pm_addr_i,
    output logic         pm_rdy_o,
    output logic         pm_rvalid_o,
    output logic [127:0] pm_rdata_o,
    input  logic         cfg_req_i,
    input  logic         cfg_we_i,
    input  logic [19:0]  cfg_addr_i,
    input  logic [31:0]  cfg_wdata_i,
    output logic         cfg_ack_o,
    output logic [31:0]  cfg_rdata_o,
    output logic         sram_ce_o,
    output logic         sram_we_o,
    output logic [9:0]   sram_addr_o,
    output logic [3:0]   sram_wmask_o,
    output logic [127:0] sram_wdata_o,
    input  logic [127:0] sram_rdata_i
);
`ifdef CT_PM_FAULT_BANK
    integer FAULT;
    initial if (!$value$plusargs("fault=%d", FAULT)) FAULT = 0;
`elsif CT_PM_FAULT
    localparam integer FAULT = `CT_PM_FAULT;
`else
    localparam integer FAULT = 0;
`endif
    localparam logic [19:0] PROGRAM_BASE = 20'h20000;
    localparam logic [19:0] PROGRAM_LAST = 20'h23fff;
    /* verilator lint_off WIDTHTRUNC */
    localparam logic [4:0] STARVE_LIMIT_W = STARVE_LIMIT;
    localparam logic [9:0] LAST_ROW = PM_DEPTH - 1;
    /* verilator lint_on WIDTHTRUNC */

    logic known_q;
    logic after_reset_q;
    logic zeroizing_q;
    logic [9:0] zero_row_q;

    logic cfg_valid_q;
    logic cfg_pm_q;
    logic cfg_we_q;
    logic [19:0] cfg_addr_q;
    logic [31:0] cfg_wdata_q;
    logic cfg_used_q;
    logic [4:0] cfg_wait_q;

    logic cfg_ack_q;
    logic [31:0] cfg_rdata_q;
    logic [1:0] ack_due_q;
    logic [31:0] ack_data_q;

    logic fetch_valid_q;

    logic cand_valid;
    logic cand_pm;
    logic cand_we;
    logic [19:0] cand_addr;
    logic [31:0] cand_wdata;
    logic cand_used;
    logic [4:0] cand_wait;
    logic cfg_new;
    logic forced;
    logic fetch_grant;
    logic cfg_grant;
    logic pm_rdy_int;

    function automatic logic valid_program_address(input logic [19:0] addr);
        valid_program_address = (addr >= PROGRAM_BASE) &&
                                (addr <= PROGRAM_LAST) && (addr[1:0] == 2'b00);
    endfunction

    /* verilator lint_off WIDTHTRUNC */
    /* verilator lint_off WIDTHEXPAND */
    function automatic logic [9:0] program_row(input logic [19:0] addr);
        program_row = (addr - PROGRAM_BASE) / 20'd16;
    endfunction

    function automatic logic [1:0] program_word(input logic [19:0] addr);
        program_word = ((addr - PROGRAM_BASE) >> 2) & 2'b11;
    endfunction
    /* verilator lint_on WIDTHEXPAND */
    /* verilator lint_on WIDTHTRUNC */

    always_comb begin
        cand_valid = cfg_valid_q;
        cand_pm = cfg_pm_q;
        cand_we = cfg_we_q;
        cand_addr = cfg_addr_q;
        cand_wdata = cfg_wdata_q;
        cand_used = cfg_used_q;
        cand_wait = cfg_wait_q;
        cfg_new = 1'b0;
        if (!cfg_valid_q && known_q && rst_n && cfg_req_i && !cfg_ack_q) begin
            cand_valid = 1'b1;
            cand_pm = valid_program_address(cfg_addr_i);
            cand_we = cfg_we_i;
            cand_addr = cfg_addr_i;
            cand_wdata = cfg_wdata_i;
            cand_used = 1'b0;
            cand_wait = 5'd0;
            cfg_new = 1'b1;
        end
        forced = cand_valid && cand_pm && !cand_used && !zeroizing_q &&
                 (cand_wait >= STARVE_LIMIT_W);
        pm_rdy_int = known_q && !after_reset_q && !zeroizing_q && !forced;
        fetch_grant = rst_n && !zeroizing_q && pm_req_i && pm_rdy_int;
        cfg_grant = rst_n && !zeroizing_q && cand_valid && cand_pm &&
                    !cand_used && !fetch_grant;

        pm_rdy_o = pm_rdy_int;
        pm_rvalid_o = fetch_valid_q;
        pm_rdata_o = sram_rdata_i;
        cfg_ack_o = cfg_ack_q;
        cfg_rdata_o = cfg_rdata_q;
        sram_ce_o = 1'b0;
        sram_we_o = 1'b0;
        sram_addr_o = 10'b0;
        sram_wmask_o = 4'b0;
        sram_wdata_o = 128'b0;
        if (rst_n && zeroizing_q) begin
            sram_ce_o = 1'b1;
            sram_we_o = 1'b1;
            sram_addr_o = zero_row_q;
            sram_wmask_o = 4'hf;
            sram_wdata_o = 128'b0;
        end else if (rst_n && fetch_grant) begin
            sram_ce_o = 1'b1;
            sram_we_o = 1'b0;
            sram_addr_o = pm_addr_i;
        end else if (rst_n && cfg_grant) begin
            sram_ce_o = 1'b1;
            sram_we_o = cand_we;
            sram_addr_o = program_row(cand_addr);
            sram_wmask_o = cand_we ? (4'b0001 << program_word(cand_addr)) : 4'b0;
            sram_wdata_o = {96'b0, cand_wdata} << (32 * program_word(cand_addr));
        end

        /* Fault-bank overrides are confined to the synthesizable stand-in. */
        if (FAULT == 1 || FAULT == 27)
            sram_ce_o = 1'b0;
        if (FAULT == 2 || FAULT == 28)
            if (sram_ce_o && !sram_we_o) sram_addr_o = sram_addr_o + 1'b1;
        if (FAULT == 3 || FAULT == 24)
            if (rst_n && after_reset_q) pm_rdy_o = 1'b1;
        if (FAULT == 4 || FAULT == 29)
            if (rst_n) pm_rdy_o = ~pm_rdy_o;
        if (FAULT == 35)
            if (!rst_n) pm_rdy_o = 1'b0;
        if (FAULT == 5)
            if (cfg_valid_q && cfg_pm_q && cfg_wait_q == STARVE_LIMIT_W - 1'b1)
                sram_we_o = ~sram_we_o;
        if (FAULT == 6 || FAULT == 30)
            if (cfg_valid_q && cfg_pm_q && cfg_wait_q >= STARVE_LIMIT_W - 1'b1)
                sram_we_o = ~sram_we_o;
        if (FAULT == 7 || FAULT == 8 || FAULT == 31)
            if (pm_rvalid_o) pm_rvalid_o = 1'b0;
        if (FAULT == 9 || FAULT == 10 || FAULT == 32)
            if (cfg_grant && cand_we) begin
                if (FAULT == 9 || FAULT == 32) sram_wmask_o = 4'b0000;
                else sram_wdata_o = '0;
            end
        if (FAULT == 11 || FAULT == 12)
            if (cfg_ack_o) cfg_ack_o = 1'b0;
        if (FAULT == 13 || FAULT == 14)
            if (sram_ce_o && sram_we_o && sram_wmask_o == 4'hf) begin
                if (FAULT == 13) sram_wmask_o = 4'h1;
                else sram_wdata_o = '1;
            end
        if (FAULT == 15 || FAULT == 16)
            if (sram_ce_o && sram_we_o && sram_wmask_o == 4'hf &&
                cfg_req_i && cfg_addr_i == 20'h36070)
                sram_ce_o = 1'b0;
        if (FAULT == 17 || FAULT == 18)
            if (sram_ce_o && sram_we_o && sram_wmask_o == 4'hf &&
                cfg_req_i && valid_program_address(cfg_addr_i))
                pm_rdy_o = 1'b1;
        if (FAULT == 19 || FAULT == 20)
            if (cfg_req_i) cfg_ack_o = 1'b1;
        if (FAULT == 21 || FAULT == 22)
            if (cfg_ack_o) cfg_rdata_o = 32'h1;
        if (FAULT == 33)
            if (cfg_ack_o) cfg_rdata_o = 32'h1;
        if ((FAULT == 23 || FAULT == 24 || FAULT == 34) && !rst_n)
            sram_ce_o = 1'b1;
        if (FAULT == 25 && !rst_n) pm_rvalid_o = 1'b0;
        if (FAULT == 26 && !rst_n) cfg_ack_o = 1'b1;
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            known_q <= 1'b1;
            after_reset_q <= 1'b1;
            zeroizing_q <= 1'b0;
            zero_row_q <= 10'b0;
            cfg_valid_q <= 1'b0;
            cfg_pm_q <= 1'b0;
            cfg_we_q <= 1'b0;
            cfg_addr_q <= 20'b0;
            cfg_wdata_q <= 32'b0;
            cfg_used_q <= 1'b0;
            cfg_wait_q <= 5'b0;
            cfg_ack_q <= 1'b0;
            cfg_rdata_q <= 32'b0;
            ack_due_q <= 2'b0;
            ack_data_q <= 32'b0;
            fetch_valid_q <= 1'b0;
        end else begin
            known_q <= 1'b1;
            after_reset_q <= 1'b0;
            fetch_valid_q <= fetch_grant;
            cfg_ack_q <= 1'b0;
            cfg_rdata_q <= 32'b0;

            if (cfg_ack_q) begin
                cfg_valid_q <= 1'b0;
            end else if (ack_due_q != 0) begin
                if (ack_due_q == 1) begin
                    cfg_ack_q <= 1'b1;
                    ack_due_q <= 2'b0;
                    if (cfg_valid_q && !cfg_we_q) begin
                        if (cfg_pm_q)
                            cfg_rdata_q <= sram_rdata_i[
                                32 * program_word(cfg_addr_q) +: 32];
                        else
                            cfg_rdata_q <= ack_data_q;
                    end
                end else begin
                    ack_due_q <= ack_due_q - 1'b1;
                end
            end

            if (cfg_new) begin
                cfg_valid_q <= 1'b1;
                cfg_pm_q <= valid_program_address(cfg_addr_i);
                cfg_we_q <= cfg_we_i;
                cfg_addr_q <= cfg_addr_i;
                cfg_wdata_q <= cfg_wdata_i;
                cfg_used_q <= 1'b0;
                cfg_wait_q <= 5'b0;
                if (!valid_program_address(cfg_addr_i)) begin
                    if (cfg_we_i && cfg_wdata_i[0] && !zeroizing_q) begin
                        zeroizing_q <= 1'b1;
                        zero_row_q <= 10'b0;
                    end
                    ack_data_q <= (!cfg_we_i && zeroizing_q) ? 32'd1 : 32'd0;
                    cfg_ack_q <= 1'b1;
                    cfg_rdata_q <= (!cfg_we_i && zeroizing_q) ? 32'd1 : 32'd0;
                    ack_due_q <= 2'd0;
                end
            end

            if (cfg_grant) begin
                cfg_used_q <= 1'b1;
                ack_due_q <= 2'd1;
            end

            if (zeroizing_q) begin
                if (zero_row_q == LAST_ROW) begin
                    zeroizing_q <= 1'b0;
                    zero_row_q <= 10'b0;
                end else begin
                    zero_row_q <= zero_row_q + 1'b1;
                end
            end

            if (cand_valid && cand_pm && !cand_used) begin
                if (zeroizing_q)
                    cfg_wait_q <= 5'b0;
                else if (fetch_grant)
                    cfg_wait_q <= cfg_new ? 5'd1 : cfg_wait_q + 1'b1;
            end
        end
    end
endmodule
