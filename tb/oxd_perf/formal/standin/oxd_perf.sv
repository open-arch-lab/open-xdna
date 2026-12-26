module oxd_perf #(
    parameter int NUM_CNT = 4,
    parameter int NUM_EVT = 128,
    parameter int SEL_W = 7
) (
    input logic clk,
    input logic rst_n,
    input logic [NUM_EVT-1:0] evt_i,
    output logic [NUM_CNT-1:0] match_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    /* verilator lint_off UNUSEDSIGNAL */
    input logic [19:0] cfg_addr_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o
);
    logic [31:0] cnt_q [0:3], cmp_q [0:3];
    logic [SEL_W-1:0] start_q [0:3], stop_q [0:3], clr_q [0:3];
    logic run_q [0:3];
    logic busy_q;
    logic [NUM_CNT-1:0] match_next;
    logic accepted;
`ifdef BUG_INC_SECOND
    logic [NUM_EVT-1:0] evt_prev_q;
`endif
`ifdef BUG_INC_AFTER_SAME
    logic [NUM_CNT-1:0] inc_after_same_q;
`endif
`ifdef BUG_ACK_NEXT
    logic drop_ack_q;
`endif
`ifdef BUG_ACK_RESET
    logic reset_ack_q;
`endif
`ifdef BUG_RAZ_RESERVED
    logic reserved_bad_q;
`endif

    always_comb begin
        accepted = rst_n && cfg_req_i && !busy_q && !cfg_ack_o;
`ifdef BUG_ACK_NEXT
        accepted = accepted && !drop_ack_q;
`endif
        match_next = '0;
        for (int i = 0; i < NUM_CNT; i = i + 1) begin
            logic s_evt, c_evt, inc_evt;
            s_evt = evt_i[start_q[i]];
            c_evt = evt_i[clr_q[i]];
            inc_evt = (start_q[i] == stop_q[i]) ? s_evt : run_q[i];
            if (rst_n && !c_evt &&
                !(accepted && cfg_we_i && cfg_addr_i[7:0] == (8'h20 + 8'(i * 4))) &&
                inc_evt && ((cnt_q[i] + 32'd1) == cmp_q[i]))
                match_next[i] = 1'b1;
        end
    end

    function automatic [31:0] read_reg(input logic [7:0] addr);
        integer n;
        begin
            read_reg = 32'b0;
            if (addr == 8'h00) begin
                read_reg[6:0] = start_q[0];
                read_reg[14:8] = stop_q[0];
                if (NUM_CNT > 1) begin
                    read_reg[22:16] = start_q[1];
                    read_reg[30:24] = stop_q[1];
                end
            end else if (addr == 8'h04 && NUM_CNT > 2) begin
                read_reg[6:0] = start_q[2];
                read_reg[14:8] = stop_q[2];
                read_reg[22:16] = start_q[3];
                read_reg[30:24] = stop_q[3];
            end else if (addr == 8'h08) begin
                read_reg[6:0] = clr_q[0];
                if (NUM_CNT > 1) read_reg[14:8] = clr_q[1];
                if (NUM_CNT > 2) begin
                    read_reg[22:16] = clr_q[2];
                    read_reg[30:24] = clr_q[3];
                end
            end else if (addr >= 8'h20 && addr < 8'h30 && ((addr - 8'h20) % 4) == 0) begin
                n = (32'(addr) - 32'h20) / 4;
                if (n < NUM_CNT) read_reg = cnt_q[n];
            end else if (addr >= 8'h80 && addr < 8'h90 && ((addr - 8'h80) % 4) == 0) begin
                n = (32'(addr) - 32'h80) / 4;
                if (n < NUM_CNT) read_reg = cmp_q[n];
            end
        end
    endfunction

    always_ff @(posedge clk) begin
        cfg_ack_o <= accepted;
        if (accepted && !cfg_we_i)
            cfg_rdata_o <= read_reg(cfg_addr_i[7:0]);
        else
            cfg_rdata_o <= 32'b0;
        match_o <= match_next;

`ifdef BUG_RDATA_WRITE
        if (accepted && cfg_we_i)
            cfg_rdata_o <= cfg_wdata_i;
`endif
`ifdef BUG_RDATA_HOLD
        if (!accepted && cfg_rdata_o != 32'b0)
            cfg_rdata_o <= cfg_rdata_o;
`endif

        if (!rst_n) begin
            busy_q <= 1'b0;
            cfg_ack_o <= 1'b0;
            cfg_rdata_o <= 32'b0;
            match_o <= '0;
            for (int i = 0; i < 4; i = i + 1) begin
                cnt_q[i] <= 32'b0;
                cmp_q[i] <= 32'b0;
                start_q[i] <= '0;
                stop_q[i] <= '0;
                clr_q[i] <= '0;
                run_q[i] <= 1'b0;
            end
`ifdef BUG_RESET_REG
            cmp_q[0] <= cmp_q[0];
`endif
`ifdef BUG_ACK_RESET
            reset_ack_q <= cfg_req_i;
`endif
`ifdef BUG_ACK_NEXT
            drop_ack_q <= 1'b0;
`endif
`ifdef BUG_RAZ_RESERVED
            reserved_bad_q <= 1'b0;
`endif
`ifdef BUG_INC_SECOND
            evt_prev_q <= '0;
`endif
`ifdef BUG_INC_AFTER_SAME
            inc_after_same_q <= '0;
`endif
        end else begin
`ifdef BUG_ACK_RESET
            if (reset_ack_q) begin
                cfg_ack_o <= 1'b1;
                reset_ack_q <= 1'b0;
            end
`endif
`ifdef BUG_ACK_NEXT
            if (drop_ack_q)
                drop_ack_q <= 1'b0;
            if (cfg_ack_o && cfg_req_i)
                drop_ack_q <= 1'b1;
`endif
            if (accepted) begin
                busy_q <= 1'b1;
            end else if (busy_q) begin
                busy_q <= 1'b0;
            end

            for (int i = 0; i < NUM_CNT; i = i + 1) begin
                logic s_evt, p_evt, c_evt, inc_evt;
                logic control_write;
                logic count_write;
                s_evt = evt_i[start_q[i]];
                p_evt = evt_i[stop_q[i]];
                c_evt = evt_i[clr_q[i]];
                inc_evt = (start_q[i] == stop_q[i]) ? s_evt : run_q[i];
                control_write = accepted && cfg_we_i &&
                    ((cfg_addr_i[7:0] == 8'h00 && i < 2) ||
                     (cfg_addr_i[7:0] == 8'h04 && i >= 2));
                count_write = accepted && cfg_we_i &&
                    (cfg_addr_i[7:0] == (8'h20 + 8'(i * 4))) && i < NUM_CNT;
                if (control_write)
                    run_q[i] <= 1'b0;
                else if (start_q[i] == stop_q[i])
                    run_q[i] <= 1'b0;
                else if (p_evt)
                    run_q[i] <= 1'b0;
                else if (s_evt)
                    run_q[i] <= 1'b1;

                if (count_write)
                    cnt_q[i] <= cfg_wdata_i;
                else if (c_evt)
                    cnt_q[i] <= 32'b0;
                else if (inc_evt)
                    cnt_q[i] <= cnt_q[i] + 32'd1;

                if (accepted && cfg_we_i && cfg_addr_i[7:0] == (8'h80 + 8'(i * 4)) && i < NUM_CNT)
                    cmp_q[i] <= cfg_wdata_i;
            end

            if (accepted && cfg_we_i) begin
                case (cfg_addr_i[7:0])
                    8'h00: begin
                        start_q[0] <= cfg_wdata_i[6:0];
                        stop_q[0] <= cfg_wdata_i[14:8];
                        if (NUM_CNT > 1) begin
                            start_q[1] <= cfg_wdata_i[22:16];
                            stop_q[1] <= cfg_wdata_i[30:24];
                        end
                    end
                    8'h04: if (NUM_CNT > 2) begin
                        start_q[2] <= cfg_wdata_i[6:0];
                        stop_q[2] <= cfg_wdata_i[14:8];
                        start_q[3] <= cfg_wdata_i[22:16];
                        stop_q[3] <= cfg_wdata_i[30:24];
                    end
                    8'h08: begin
                        clr_q[0] <= cfg_wdata_i[6:0];
                        if (NUM_CNT > 1) clr_q[1] <= cfg_wdata_i[14:8];
                        if (NUM_CNT > 2) begin
                            clr_q[2] <= cfg_wdata_i[22:16];
                            clr_q[3] <= cfg_wdata_i[30:24];
                        end
                    end
                    default: begin end
                endcase
            end
`ifdef BUG_CLR_WRITE
            if (accepted && !cfg_we_i && cfg_addr_i[7:0] == 8'h08)
                cfg_rdata_o <= read_reg(cfg_addr_i[7:0]) ^ 32'h0000_0001;
`endif
`ifdef BUG_MATCH
            if (rst_n) match_o <= ~match_next;
`endif
`ifdef BUG_COUNT_WRITE
            if (accepted && cfg_we_i && cfg_addr_i[7:0] >= 8'h20 && cfg_addr_i[7:0] < 8'h30)
                cnt_q[(cfg_addr_i[7:0] - 8'h20) / 4] <= cnt_q[(cfg_addr_i[7:0] - 8'h20) / 4];
`endif
`ifdef BUG_COUNT_CLR
            if (rst_n) for (int i = 0; i < NUM_CNT; i = i + 1)
                if (evt_i[clr_q[i]] && cnt_q[i] != 32'b0 &&
                    start_q[i] == '0 && stop_q[i] == '0)
                    cnt_q[i] <= cnt_q[i];
`endif
`ifdef BUG_COUNT_INC
            if (rst_n) for (int i = 0; i < NUM_CNT; i = i + 1)
                if (start_q[i] == stop_q[i] && evt_i[start_q[i]] &&
                    cnt_q[i] != 32'b0 && clr_q[i] == '0)
                    cnt_q[i] <= cnt_q[i];
`endif
`ifdef BUG_INC_SECOND
            if (rst_n) for (int i = 0; i < NUM_CNT; i = i + 1)
                if (start_q[i] == stop_q[i] && evt_i[start_q[i]] &&
                    evt_prev_q[start_q[i]])
                    cnt_q[i] <= cnt_q[i];
            evt_prev_q <= evt_i;
`endif
`ifdef BUG_INC_AFTER_SAME
            if (rst_n) for (int i = 0; i < NUM_CNT; i = i + 1) begin
                if (inc_after_same_q[i] &&
                    ((start_q[i] == stop_q[i]) ? evt_i[start_q[i]] : run_q[i])) begin
                    cnt_q[i] <= cnt_q[i];
                    inc_after_same_q[i] <= 1'b0;
                end
            end
`endif
`ifdef BUG_RUN_STOP
            if (rst_n) for (int i = 0; i < NUM_CNT; i = i + 1)
                if (evt_i[stop_q[i]] && run_q[i] && start_q[i] != stop_q[i])
                    run_q[i] <= run_q[i];
`endif
`ifdef BUG_RUN_START
            if (rst_n) for (int i = 0; i < NUM_CNT; i = i + 1)
                if (evt_i[start_q[i]]) run_q[i] <= 1'b0;
`endif
`ifdef BUG_RUN_SAME
            if (rst_n) for (int i = 0; i < NUM_CNT; i = i + 1)
                if (start_q[i] == stop_q[i]) run_q[i] <= 1'b1;
`endif
`ifdef BUG_CONTROL_EVENT
            if (accepted && cfg_we_i && (cfg_addr_i[7:0] == 8'h00 || cfg_addr_i[7:0] == 8'h04) &&
                run_q[0] && start_q[0] != stop_q[0] && cnt_q[0] != 32'b0 &&
                clr_q[0] == '0)
                run_q[0] <= 1'b1;
`endif
`ifdef BUG_CMP_WRITE
            if (accepted && cfg_we_i && cfg_addr_i[7:0] >= 8'h80 && cfg_addr_i[7:0] < 8'h90)
                cmp_q[(cfg_addr_i[7:0] - 8'h80) / 4] <= cmp_q[(cfg_addr_i[7:0] - 8'h80) / 4];
`endif
`ifdef BUG_COUNT1_WRITE
            if (NUM_CNT > 1 && accepted && cfg_we_i && cfg_addr_i[7:0] == 8'h24)
                cnt_q[1] <= cnt_q[1];
`endif
`ifdef BUG_CNT3
            if (NUM_CNT > 3 && accepted && cfg_we_i && cfg_addr_i[7:0] == 8'h2c &&
                start_q[3] == '0 && stop_q[3] == '0 &&
                cfg_wdata_i == 32'hdead_beef)
                cnt_q[3] <= cnt_q[3];
`endif
`ifdef BUG_NUM2_UNIMPL
            if (NUM_CNT == 2 && accepted && !cfg_we_i && cfg_addr_i[7:0] == 8'h28)
                cfg_rdata_o <= 32'hffff_ffff;
`endif
`ifdef BUG_RAZ_OFFSET
            if (accepted && !cfg_we_i && cfg_addr_i[7:0] == 8'h30)
                cfg_rdata_o <= 32'hffff_ffff;
`endif
`ifdef BUG_RAZ_RESERVED
            if (accepted && cfg_we_i && cfg_addr_i[7:0] == 8'h00)
                reserved_bad_q <= 1'b1;
            if (accepted && !cfg_we_i && cfg_addr_i[7:0] == 8'h00 && reserved_bad_q)
                cfg_rdata_o <= read_reg(cfg_addr_i[7:0]) | 32'h0000_0080;
`endif
`ifdef BUG_WRAP
            if (rst_n) for (int i = 0; i < NUM_CNT; i = i + 1)
                if ((start_q[i] == stop_q[i] ? evt_i[start_q[i]] : run_q[i]) &&
                    cnt_q[i] == 32'hffff_ffff && cmp_q[i] != 32'b0)
                    cnt_q[i] <= 32'hffff_ffff;
`endif
`ifdef BUG_MATCH_WRITE
            if (accepted && cfg_we_i) match_o <= 1'b1;
`endif
`ifdef BUG_CLR_INC
            if (rst_n) for (int i = 0; i < NUM_CNT; i = i + 1)
                if (evt_i[clr_q[i]]) cnt_q[i] <= cnt_q[i] + 32'd1;
`endif
`ifdef BUG_NEW_SELECTION
            if (accepted && cfg_we_i && cfg_addr_i[7:0] == 8'h00 &&
                evt_i[cfg_wdata_i[6:0]] && start_q[0] == '0 && stop_q[0] == '0 &&
                cnt_q[0] != 32'b0 && cnt_q[0] < 32'hffff_fffe &&
                cmp_q[0] == 32'b0)
                cnt_q[0] <= cnt_q[0] + 32'd1;
`endif
`ifdef BUG_NEW_CLR_SELECTION
            if (accepted && cfg_we_i && cfg_addr_i[7:0] == 8'h08 &&
                evt_i[cfg_wdata_i[6:0]])
                cnt_q[0] <= 32'b0;
`endif
`ifdef BUG_NEW_CMP_VALUE
            if (accepted && cfg_we_i && cfg_addr_i[7:0] == 8'h80 &&
                !evt_i[clr_q[0]] &&
                ((start_q[0] == stop_q[0]) ? evt_i[start_q[0]] : run_q[0]) &&
                ((cnt_q[0] + 32'd1) == cfg_wdata_i))
                match_o[0] <= 1'b1;
`endif
`ifdef BUG_INC_AFTER_SAME
            if (accepted && cfg_we_i &&
                ((cfg_addr_i[7:0] == 8'h00 && cfg_wdata_i[6:0] == cfg_wdata_i[14:8]) ||
                 (cfg_addr_i[7:0] == 8'h04 && cfg_wdata_i[6:0] == cfg_wdata_i[14:8])))
                inc_after_same_q[0] <= 1'b1;
`endif
        end
    end
endmodule
