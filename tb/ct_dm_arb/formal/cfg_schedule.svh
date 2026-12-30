    // Present one access at any miss count through the force boundary, then
    // another at the first opportunity. The second always needs a fresh
    // STARVE_LIMIT misses. The long profile accepts the first during a sweep.
`ifdef DMARB_CFG_PIPE_SWEEP
    localparam bit WITH_SWEEP = 1'b1;
`else
    localparam bit WITH_SWEEP = 1'b0;
`endif
    localparam int FIRST_ACCEPT = WITH_SWEEP ? START + 2 : START;
    localparam int FIRST_ELIGIBLE = WITH_SWEEP ? LAST_ROW : FIRST_ACCEPT;
    logic [10:0] first_grant, first_ack, second_accept, second_grant, second_ack;
    logic [10:0] interrupt_cycle;
    logic interrupt_first, first_request, second_request, clear_control, sweep_cycle;
    logic dma_request, dma_grant_due, dma_exec_q, conflict_q;
    logic first_cfg_grant, second_cfg_grant, cfg_grant, cfg_exec_q, cfg_ack_due;
    logic first_fields, second_write, cfg_command_we_q;
    logic [8:0] first_row, dma_row, cfg_row, cfg_command_row_q;
    logic [1:0] first_word, cfg_word, cfg_command_word_q;
    logic [31:0] cfg_payload, cfg_command_data_q, sampled_read_q, expected_read;
    logic [7:0] bank_enable;

    assign first_grant = 11'(FIRST_ELIGIBLE) +
        (force_all_q ? 11'(STARVE_LIMIT) : 11'(seed_q[0]));
    assign first_ack = first_grant + 11'd3;
    assign interrupt_first = !WITH_SWEEP && resident_q[2:0] inside {[3'd1:3'd5]};
    always_comb begin
        case (resident_q[2:0])
            3'd1: interrupt_cycle = 11'(FIRST_ACCEPT + 1);
            3'd2: interrupt_cycle = first_grant;
            3'd3: interrupt_cycle = first_grant + 11'd1;
            3'd4: interrupt_cycle = first_grant + 11'd2;
            default: interrupt_cycle = first_ack;
        endcase
    end
    assign second_accept = 11'd1 + (interrupt_first ? interrupt_cycle : first_ack);
    assign second_grant = second_accept + 11'(STARVE_LIMIT);
    assign second_ack = second_grant + 11'd3;
    assign first_request = cycle_q >= 11'(FIRST_ACCEPT) && cycle_q <= first_ack &&
        (!interrupt_first || cycle_q < interrupt_cycle);
    assign second_request = cycle_q >= second_accept && cycle_q <= second_ack;
    assign clear_control = WITH_SWEEP && (cycle_q == 11'(START) || cycle_q == 11'(START + 1));
    assign sweep_cycle = WITH_SWEEP && cycle_q >= 11'(FIRST_ROW) && cycle_q <= 11'(LAST_ROW);

    assign first_cfg_grant = first_request && cycle_q == first_grant;
    assign second_cfg_grant = second_request && cycle_q == second_grant;
    assign cfg_grant = first_cfg_grant || second_cfg_grant;
    // The DMA stays on the configuration bank except for one release before
    // the force threshold. At the threshold it is still requesting.
    assign dma_request = cycle_q >= 11'(FIRST_ACCEPT) && cycle_q <= second_ack + 11'd1 &&
        !(first_cfg_grant && !force_all_q);
    assign dma_grant_due = rst_n && dma_request && !cfg_grant && cycle_q >= 11'(FIRST_ELIGIBLE);
    assign first_row = {seed_q[1], seed_q[2], seed_q[3][0]};
    // Keep the DMA reads off both possible configuration rows. In the sweep
    // profile all reads are then from cleared rows, even after a config write.
    assign dma_row = first_row ^ 9'd1;
    assign first_word = seed_q[3][2:1];
    assign first_fields = first_request || resident_q[4];
    assign second_write = resident_q[4] ? cfg_write_q : resident_q[3];
    assign cfg_row = first_fields ? first_row : ~first_row;
    assign cfg_word = first_fields ? first_word : ~first_word;
    assign cfg_payload = first_fields ? 32'h1d58b36e : 32'he2a74c91;
    assign bank_enable = 8'b1 << force_bank_q;
    assign cfg_ack_due = (clear_control && cycle_q == 11'(START + 1)) ||
        (cycle_q == first_ack && (!interrupt_first || interrupt_cycle == first_ack)) ||
        cycle_q == second_ack;
    assign expected_read =
        (cycle_q == first_ack && cfg_ack_due && !cfg_write_q) ||
        (cycle_q == second_ack && !second_write) ? sampled_read_q : 32'b0;

    if (1) begin : gen_cfg_schedule
        always_ff @(posedge clk) begin
            dma_exec_q <= dma_grant_due;
            conflict_q <= rst_n && dma_request && cycle_q >= 11'(FIRST_ELIGIBLE) &&
                ((first_request && cycle_q <= first_grant) ||
                 (second_request && cycle_q <= second_grant));
            cfg_exec_q <= cfg_grant;
            cfg_command_we_q <= cfg_we_i;
            cfg_command_row_q <= cfg_row;
            cfg_command_word_q <= cfg_word;
            cfg_command_data_q <= cfg_payload;
            sampled_read_q <= sram_rdata_i[force_bank_q][32*cfg_word+:32];
            if (cycle_q >= 11'(START) && cycle_q <= second_ack + 11'd3) begin
                DMARB_FORCE_TIMING: assert (dma_rsp_o[0].gnt == dma_grant_due);
                DMARB_CONF_CFG_PIPE: assert (conf_o == (conflict_q ? bank_enable : 8'b0));
                CFG_ONCE_PIPE: assert (cfg_ack_o == cfg_ack_due);
                DMARB_CFG_PIPE_RDATA: assert (cfg_rdata_o == expected_read);
                if (!sweep_cycle) begin
                    DMARB_CFG_PIPE_CE: assert (sram_ce_o ==
                        ((rst_n && (cfg_exec_q || dma_exec_q)) ? bank_enable : 8'b0));
                    if (rst_n && (cfg_exec_q || dma_exec_q) && sram_ce_o[force_bank_q]) begin
                        DMARB_CFG_PIPE_COMMAND: assert (
                            sram_we_o[force_bank_q] == (cfg_exec_q && cfg_command_we_q) &&
                        sram_addr_o[force_bank_q] == (cfg_exec_q ? cfg_command_row_q : dma_row));
                        if (cfg_exec_q && cfg_command_we_q && sram_we_o[force_bank_q]) begin
                            DMARB_CFG_PIPE_MASK: assert (sram_wmask_o[force_bank_q] ==
                                (4'b1 << cfg_command_word_q));
                            if (sram_wmask_o[force_bank_q][cfg_command_word_q])
                                DMARB_CFG_PIPE_WDATA: assert (
                                    sram_wdata_o[force_bank_q][32*cfg_command_word_q+:32] == cfg_command_data_q);
                        end
                    end
                end
            end
        end
    end
