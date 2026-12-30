/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
module ct_casc_if import ct_pkg::*; #(
    parameter int CASC_FIFO_DEPTH = 2
) (
    input logic clk,
    input logic rst_n,
    input logic tile_rst_n,
    input ct_pipe_t pipe_i,
    input ct_scd_ctl_t scd_i,
    input logic mcd_i,
    input logic [511:0] data_i,
    input logic scd_en_i,
    input logic mcd_en_i,
    input logic quiesce_i,
    input logic casc_n_valid_i,
    input logic [511:0] casc_n_data_i,
    output logic casc_n_ready_o,
    input logic casc_w_valid_i,
    input logic [511:0] casc_w_data_i,
    output logic casc_w_ready_o,
    output logic casc_s_valid_o,
    output logic [511:0] casc_s_data_o,
    input logic casc_s_ready_i,
    output logic casc_e_valid_o,
    output logic [511:0] casc_e_data_o,
    input logic casc_e_ready_i,
    output ct_vwr_t vwr_o,
    output logic stall_scd_o,
    output logic stall_mcd_o,
    output logic idle_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o
);
    if (CASC_FIFO_DEPTH != 2) begin : gen_invalid_casc_fifo_depth
        $fatal(1, "CASC_FIFO_DEPTH must be one of 2");
    end

    localparam logic [19:0] DIR_ADDR = ct_casc_if_pkg::ACCUMULATOR_CONTROL_OFFSET[19:0];
    localparam int PTR_W = $clog2(CASC_FIFO_DEPTH);
    localparam int COUNT_W = $clog2(CASC_FIFO_DEPTH + 1);

    logic [1:0] direction_q;
    logic rx_active_q;
    logic [PTR_W-1:0] head_q, tail_q;
    logic [COUNT_W-1:0] count_q;
    logic [CASC_FIFO_DEPTH-1:0][511:0] fifo_q;
    logic accept_cfg, enqueue, dequeue;
    logic quiesce_q;
    logic rx_space;
`ifdef BUG_RESERVED_BIT
    logic reserved_q;
`endif

`ifdef BUG_CFG_ONCE
    assign accept_cfg = tile_rst_n && cfg_req_i;
`else
    assign accept_cfg = tile_rst_n && cfg_req_i && !cfg_ack_o;
`endif
    always @(posedge clk) begin
        if (!tile_rst_n) begin
`ifdef BUG_TILE_RST
            direction_q <= {1'b0, direction_q[0]};
`else
            direction_q <= '0;
`endif
            cfg_ack_o <= 1'b0;
`ifdef BUG_RESERVED_BIT
            reserved_q <= 1'b0;
`endif
            cfg_rdata_o <= '0;
        end else begin
`ifdef BUG_CFG_ACK
            cfg_ack_o <= accept_cfg && cfg_we_i;
`else
            cfg_ack_o <= accept_cfg;
`endif
            cfg_rdata_o <= '0;
            if (accept_cfg && cfg_addr_i == DIR_ADDR) begin
                if (cfg_we_i) begin
                    direction_q <= cfg_wdata_i[1:0];
`ifdef BUG_CFG_RDATA
                    cfg_rdata_o <= cfg_wdata_i;
`endif
`ifdef BUG_RESERVED_BIT
                    reserved_q <= cfg_wdata_i[5];
`endif
                end else begin
`ifdef BUG_CFG_SNAPSHOT
                    cfg_rdata_o <= {30'b0, direction_q[0], direction_q[1]};
`elsif BUG_RESERVED_BIT
                    cfg_rdata_o <= {24'b0, reserved_q, 5'b0, direction_q};
`else
                    cfg_rdata_o <= {30'b0, direction_q};
`endif
                end
            end
        end
    end

`ifdef BUG_RX_LOOKAHEAD
    assign rx_space = rx_active_q && (count_q < COUNT_W'(CASC_FIFO_DEPTH) || dequeue);
`else
    assign rx_space = rx_active_q && count_q < COUNT_W'(CASC_FIFO_DEPTH);
`endif
    assign casc_n_ready_o = rx_space && !direction_q[0];
    assign casc_w_ready_o = rx_space && direction_q[0];
    assign enqueue = (casc_n_valid_i && casc_n_ready_o) || (casc_w_valid_i && casc_w_ready_o);

    always @(posedge clk) begin
`ifdef BUG_RESET_READY
        rx_active_q <= 1'b1;
`else
        rx_active_q <= tile_rst_n;
`endif
        if (!tile_rst_n) begin
            head_q <= '0;
            tail_q <= '0;
            count_q <= '0;
        end else begin
            if (enqueue) begin
`ifdef BUG_RX_PUSH
                fifo_q[tail_q] <= direction_q[0] ? casc_w_data_i ^ 512'h1 : casc_n_data_i;
`else
                fifo_q[tail_q] <= direction_q[0] ? casc_w_data_i : casc_n_data_i;
`endif
                tail_q <= tail_q + 1'b1;
            end
            if (dequeue)
                head_q <= head_q + 1'b1;
`ifdef BUG_RATE
            count_q <= count_q + COUNT_W'(enqueue) - COUNT_W'(dequeue && !enqueue);
`elsif BUG_FULL_POP_SPACE
            count_q <= count_q + COUNT_W'(enqueue) -
                COUNT_W'(dequeue && count_q < COUNT_W'(CASC_FIFO_DEPTH));
`else
            count_q <= count_q + COUNT_W'(enqueue) - COUNT_W'(dequeue);
`endif
        end
    end

    ct_scd_ctl_t [7:1] rd_q;
    logic [7:5] finished_q, finished_d;
    logic [7:5][511:0] result_q, result_d;
    logic [7:5] grant;
    logic finish_disabled;
    logic mcd_q, mcd_done_q;
    logic tx_pending, tx_offer, ready;
`ifdef BUG_HS_HOLD
`define CASC_SAVE_BLOCKED
`elsif BUG_HS_DATA_HOLD
`define CASC_SAVE_BLOCKED
`endif
`ifdef CASC_SAVE_BLOCKED
    logic blocked_q;
    always @(posedge clk)
        blocked_q <= rst_n && tx_offer && !ready;
`undef CASC_SAVE_BLOCKED
`endif
`ifdef BUG_PIPE_QUIESCE
    logic quiet_held_q;
    always @(posedge clk)
        quiet_held_q <= rst_n && quiesce_q;
`endif

    always_comb begin
        grant = '0;
        finish_disabled = rd_q[5].valid && !finished_q[5] && !scd_en_i;
`ifdef BUG_QUIESCE_RX
        if (rx_active_q && count_q != '0) begin
`else
        if (rx_active_q && count_q != '0 && !quiesce_q) begin
`endif
            if (rd_q[7].valid && !finished_q[7])
`ifdef BUG_RD_POP
                grant[7] = count_q > 1;
`else
                grant[7] = 1'b1;
`endif
            else if (rd_q[6].valid && !finished_q[6])
                grant[6] = 1'b1;
            else if (rd_q[5].valid && !finished_q[5] && scd_en_i)
                grant[5] = 1'b1;
        end
        finished_d = finished_q | grant;
        result_d = result_q;
        if (finish_disabled) begin
            finished_d[5] = 1'b1;
`ifdef BUG_RD_EN
            result_d[5] = fifo_q[head_q];
`else
            result_d[5] = '0;
`endif
        end
        for (int k = 5; k <= 7; k++) begin
            if (grant[k])
`ifdef BUG_HS_ORDER
                result_d[k] = fifo_q[count_q == COUNT_W'(CASC_FIFO_DEPTH) ? ~head_q : head_q];
`else
                result_d[k] = fifo_q[head_q];
`endif
        end
    end
    assign dequeue = rst_n && |grant;

    always @(posedge clk) begin
        quiesce_q <= quiesce_i;
        if (!rst_n) begin
`ifdef BUG_PIPE_RST
            if (!tile_rst_n)
                rd_q <= '0;
`else
            rd_q <= '0;
`endif
            finished_q <= '0;
`ifdef BUG_CORE_RST
            if (!tile_rst_n)
                mcd_q <= 1'b0;
`else
            mcd_q <= 1'b0;
`endif
            mcd_done_q <= 1'b0;
        end else if (pipe_i.step) begin
            rd_q <= {rd_q[6:1], pipe_i.iss ? scd_i : ct_scd_ctl_t'('0)};
`ifdef BUG_PIPE_STEP
            if (!pipe_i.iss)
                rd_q[7] <= rd_q[7];
`endif
            finished_q <= {finished_d[6:5], 1'b0};
            result_q <= {result_d[6:5], 512'b0};
`ifdef BUG_PIPE_NO_SPEC
            mcd_q <= mcd_i;
`else
            mcd_q <= pipe_i.iss && mcd_i;
`endif
            mcd_done_q <= 1'b0;
        end else begin
            finished_q <= finished_d;
            result_q <= result_d;
`ifdef BUG_PIPE_WB_DATA
            if (finished_q[7])
                result_q[7][0] <= !result_q[7][0];
`endif
`ifdef BUG_WR_OFF
            if (mcd_q && ready)
`elsif BUG_PIPE_ONCE
            if (mcd_q && (!mcd_en_i || (ready && !(casc_s_ready_i && casc_e_ready_i))))
`else
            if (mcd_q && (!mcd_en_i || ready))
`endif
                mcd_done_q <= 1'b1;
        end
    end

    assign tx_pending = mcd_q && !mcd_done_q && mcd_en_i;
`ifdef BUG_QUIESCE_TX
    assign tx_offer = tx_pending && !quiesce_q;
`elsif BUG_HS_NO_WAIT
    assign tx_offer = tx_pending && ready;
`elsif BUG_HS_HOLD
    assign tx_offer = tx_pending && !blocked_q;
`else
    assign tx_offer = tx_pending;
`endif
    assign ready = direction_q[1] ? casc_e_ready_i : casc_s_ready_i;
`ifdef BUG_CASC_COMB
    assign casc_s_valid_o = tx_offer && !direction_q[1] && !pipe_i.step;
`else
    assign casc_s_valid_o = tx_offer && !direction_q[1];
`endif
`ifdef BUG_TX_SEL
    assign casc_e_valid_o = tx_offer;
`else
    assign casc_e_valid_o = tx_offer && direction_q[1];
`endif
`ifdef BUG_WR_DATA
    assign casc_s_data_o = data_i ^ 512'h1;
`elsif BUG_HS_DATA_HOLD
    assign casc_s_data_o = data_i ^ 512'(blocked_q);
`else
    assign casc_s_data_o = data_i;
`endif
    assign casc_e_data_o = data_i;
`ifdef BUG_WR_STALL
    assign stall_mcd_o = tx_offer && !casc_s_ready_i;
`elsif BUG_PIPE_STALL
    assign stall_mcd_o = (tx_offer && !ready) || (mcd_q && pipe_i.step);
`else
    assign stall_mcd_o = tx_offer && !ready;
`endif
`ifdef BUG_RD_STALL
    assign stall_scd_o = rd_q[7].valid && !finished_q[7] && !grant[7];
`else
    assign stall_scd_o = rd_q[7].valid && !finished_q[7];
`endif

    always_comb begin
        vwr_o = '0;
`ifdef BUG_PIPE_EMPTY
        if (!rd_q[7].valid)
            vwr_o.we = rd_q[6].valid;
`endif
        if (rd_q[7].valid) begin
            vwr_o.we = 1'b1;
`ifdef BUG_RD_WB
            vwr_o.stg = rd_q[7].zlo ? 4'd6 : 4'd7;
`else
            vwr_o.stg = 4'd7;
`endif
`ifdef BUG_PIPE_WB
            vwr_o.byp = !pipe_i.step;
`endif
            vwr_o.sel = rd_q[7].dst;
`ifdef BUG_PIPE_CTL
            if (!pipe_i.iss)
                vwr_o.sel.idx = scd_i.dst.idx;
`endif
`ifdef BUG_RD_WB_HALF
            vwr_o.data = {512'b0, result_q[7]};
`else
            vwr_o.data = rd_q[7].zlo ? {result_q[7], 512'b0} : {512'b0, result_q[7]};
`endif
        end
        idle_o = !mcd_q || mcd_done_q;
`ifdef BUG_PIPE_IDLE
        idle_o = idle_o || stall_mcd_o;
`endif
        if (!quiesce_q) begin
            for (int k = 1; k <= 4; k++)
`ifdef BUG_IDLE
                idle_o = idle_o && (k == 4 || !rd_q[k].valid);
`else
                idle_o = idle_o && !rd_q[k].valid;
`endif
            for (int k = 5; k <= 7; k++)
                idle_o = idle_o && (!rd_q[k].valid || finished_q[k]);
        end
`ifdef BUG_PIPE_QUIESCE
        if (quiesce_q && quiet_held_q)
            idle_o = 1'b0;
`endif
    end
endmodule
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
