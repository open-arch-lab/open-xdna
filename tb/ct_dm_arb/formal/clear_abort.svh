    // Interrupt the sweep at its boundaries or midpoint and probe a row on
    // the first live cycle. The previous ACK can be due on the reset cycle.
    logic clear_reset, abort_probe, abort_status_read, abort_read_due, abort_return_due;
    logic [10:0] abort_cycle;
    logic [8:0] abort_row;
    logic [7:0] abort_bank_enable;
    always_comb begin
        case (resident_q[2:0])
            3'd0: abort_cycle = 11'(START + 1);
            3'd1: abort_cycle = 11'(FIRST_ROW);
            3'd2: abort_cycle = 11'(MID_RESET);
            3'd3: abort_cycle = 11'(LAST_ROW - 1);
            default: abort_cycle = 11'(LAST_ROW);
        endcase
    end
    assign abort_row = {seed_q[0], seed_q[1], seed_q[2][0]};
    assign clear_reset = cycle_q == abort_cycle;
    assign abort_probe = cycle_q == abort_cycle + 11'd1;
    assign abort_status_read = abort_probe || cycle_q == abort_cycle + 11'd2;
    assign abort_read_due = cycle_q == abort_cycle + 11'd2;
    assign abort_return_due = cycle_q == abort_cycle + 11'd3;
    assign abort_bank_enable = 8'b1 << force_bank_q;

    if (1) begin : gen_clear_abort
        always_ff @(posedge clk) begin
            if (cycle_q >= abort_cycle && cycle_q <= abort_cycle + 11'd5) begin
                DMARB_RST_CLEAR_CFG: assert (cfg_ack_o ==
                    (cycle_q == 11'(START + 1) || abort_read_due) && cfg_rdata_o == 0);
                DMARB_ZERO_ABORT_DMA: assert (dma_rsp_o[0].gnt == abort_probe);
                DMARB_RST_CLEAR_CE: assert (sram_ce_o ==
                    (abort_read_due ? abort_bank_enable : 8'b0));
                if (abort_read_due && sram_ce_o[force_bank_q])
                    DMARB_RST_CLEAR_READ: assert (!sram_we_o[force_bank_q] &&
                        sram_addr_o[force_bank_q] == abort_row);
                DMARB_RST_CLEAR_RETURN: assert (dma_rsp_o[0].rvalid == abort_return_due);
            end
        end
    end
