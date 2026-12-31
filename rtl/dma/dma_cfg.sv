// Channel registers of the DMA: control, task queue writes, soft reset requests, status,
// error flags and status events. The behavior is specified in docs/spec/dma/dma_cfg.md.
// Rule names from that document mark the code that implements them.
module dma_cfg import dma_pkg::*, dma_cfg_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output dma_ctl_t [3:0] ctl_o,
    output logic [3:0] rst_req_o,
    output logic [3:0] tq_push_o,
    output dma_task_t tq_task_o,
    input logic [3:0] tq_ready_i,
    input logic [3:0][4:0] tq_count_i,
    input dma_st_t [3:0] st_i,
    input logic [3:0] strm_stall_i,
    input logic [3:0] mem_stall_i,
    input logic [1:0][13:0] count_i,
    output logic [3:0] err_o,
    output logic [3:0] evt_err_o,
    output logic [3:0] evt_strm_o,
    output logic [3:0] evt_mem_o,
    output logic [3:0] evt_lock_o,
    output logic [3:0] evt_tok_o
);
    // The S2MM channels come first, followed by the MM2S channels.
    localparam int unsigned NUM_S2MM = DMA_S2MM_C_CTRL_COUNT;
    localparam int unsigned NUM_MM2S = DMA_MM2S_C_CTRL_COUNT;
    localparam int unsigned NUM_CH   = NUM_S2MM + NUM_MM2S;

    // State of the specification
    dma_ctl_t [NUM_CH-1:0] ctl_q, ctl_d;
    logic     [NUM_CH-1:0] rst_q, rst_d;
    logic     [NUM_CH-1:0] ovf_q, ovf_d;
    logic     [NUM_CH-1:0] inv_q;

    // Output registers
    logic              cfg_ack_q;
    logic [31:0]       cfg_rdata_q, cfg_rdata_d;
    logic [NUM_CH-1:0] rst_req_q, rst_req_d;
    logic [NUM_CH-1:0] tq_push_q, tq_push_d;
    dma_task_t         tq_task_q, tq_task_d;
    logic [NUM_CH-1:0] evt_err_q, evt_err_d;
    logic [NUM_CH-1:0] evt_strm_q, evt_mem_q, evt_lock_q, evt_tok_q;

    // ---------------------------------------------------------------------------
    // Configuration port decode
    // ---------------------------------------------------------------------------
    logic                cfg_active, cfg_rd, cfg_wr;
    logic [11:0]         offset;
    logic [NUM_CH-1:0]   at_ctrl, at_queue, at_status;
    logic [NUM_S2MM-1:0] at_count;

    // CFG_ONCE: the request seen during the acknowledge belongs to the finished access.
    assign cfg_active = cfg_req_i && !cfg_ack_q;
    assign cfg_rd     = cfg_active && !cfg_we_i;
    assign cfg_wr     = cfg_active && cfg_we_i;
    assign offset     = cfg_addr_i[11:0];

    for (genvar c = 0; c < NUM_S2MM; c++) begin : gen_at_s2mm
        assign at_ctrl[c]
            = offset == 12'(DMA_S2MM_C_CTRL_OFFSET + c * DMA_S2MM_C_CTRL_STRIDE);
        assign at_queue[c]
            = offset == 12'(DMA_S2MM_C_START_QUEUE_OFFSET + c * DMA_S2MM_C_START_QUEUE_STRIDE);
        assign at_status[c]
            = offset == 12'(DMA_S2MM_STATUS_C_OFFSET + c * DMA_S2MM_STATUS_C_STRIDE);
        assign at_count[c]
            = offset == 12'(DMA_S2MM_CURRENT_WRITE_COUNT_C_OFFSET
                            + c * DMA_S2MM_CURRENT_WRITE_COUNT_C_STRIDE);
    end

    for (genvar c = 0; c < NUM_MM2S; c++) begin : gen_at_mm2s
        assign at_ctrl[NUM_S2MM + c]
            = offset == 12'(DMA_MM2S_C_CTRL_OFFSET + c * DMA_MM2S_C_CTRL_STRIDE);
        assign at_queue[NUM_S2MM + c]
            = offset == 12'(DMA_MM2S_C_START_QUEUE_OFFSET + c * DMA_MM2S_C_START_QUEUE_STRIDE);
        assign at_status[NUM_S2MM + c]
            = offset == 12'(DMA_MM2S_STATUS_C_OFFSET + c * DMA_MM2S_STATUS_C_STRIDE);
    end

    // ---------------------------------------------------------------------------
    // Control registers, soft reset and task queues
    // ---------------------------------------------------------------------------
    // The fields that both kinds of channel have are at the same bits in the registers of
    // both, so the names of the S2MM fields also serve the MM2S channels.
    dma_ctl_t          wr_ctl;
    logic              wr_rst;
    logic [NUM_CH-1:0] ctrl_wr;

    assign wr_ctl.fot  = cfg_wdata_i[DMA_S2MM_C_CTRL_FOT_MODE_MSB:DMA_S2MM_C_CTRL_FOT_MODE_LSB];
    assign wr_ctl.cid  = cfg_wdata_i[DMA_S2MM_C_CTRL_CONTROLLER_ID_MSB
                                     :DMA_S2MM_C_CTRL_CONTROLLER_ID_LSB];
    assign wr_ctl.comp = cfg_wdata_i[DMA_S2MM_C_CTRL_DECOMPRESSION_ENABLE_LSB];
    assign wr_ctl.ooo  = cfg_wdata_i[DMA_S2MM_C_CTRL_ENABLE_OUT_OF_ORDER_LSB];
    assign wr_rst      = cfg_wdata_i[DMA_S2MM_C_CTRL_RESET_LSB];
    assign ctrl_wr     = {NUM_CH{cfg_wr}} & at_ctrl;

    // DCFG_CTL
    always_comb begin
        ctl_d = ctl_q;
        rst_d = rst_q;
        for (int unsigned c = 0; c < NUM_CH; c++) begin
            if (ctrl_wr[c]) begin
                ctl_d[c] = wr_ctl;
                rst_d[c] = wr_rst;
            end
            if (c >= NUM_S2MM) begin
                ctl_d[c].fot = '0;
                ctl_d[c].ooo = 1'b0;
            end
        end
    end

    // DCFG_RST
    assign rst_req_d = ctrl_wr & {NUM_CH{wr_rst}} & ~rst_q;

    // DCFG_PUSH
    assign tq_push_d       = {NUM_CH{cfg_wr}} & at_queue & ~rst_q;
    assign tq_task_d.token = cfg_wdata_i[DMA_S2MM_C_START_QUEUE_ENABLE_TOKEN_ISSUE_LSB];
    assign tq_task_d.rep   = cfg_wdata_i[DMA_S2MM_C_START_QUEUE_REPEAT_COUNT_MSB
                                         :DMA_S2MM_C_START_QUEUE_REPEAT_COUNT_LSB];
    assign tq_task_d.bd    = cfg_wdata_i[DMA_S2MM_C_START_QUEUE_START_BD_ID_MSB
                                         :DMA_S2MM_C_START_QUEUE_START_BD_ID_LSB];

    // ---------------------------------------------------------------------------
    // Errors
    // ---------------------------------------------------------------------------
    logic [NUM_CH-1:0] ovf_set, ovf_clear;
    logic [NUM_CH-1:0] bd_inv;

    // DCFG_OVF, and DCFG_RST for the soft reset. Setting and clearing never coincide,
    // because no access is accepted while a task is pushed.
    assign ovf_set   = tq_push_q & ~tq_ready_i;
    assign ovf_clear = ({NUM_CH{cfg_wr && cfg_wdata_i[DMA_S2MM_STATUS_C_TASK_QUEUE_OVERFLOW_LSB]}}
                        & at_status) | rst_req_d;
    assign ovf_d     = (ovf_q & ~ovf_clear) | ovf_set;

    // DCFG_EVT_ERR
    assign evt_err_d = (bd_inv & ~inv_q) | (ovf_set & ~ovf_q);

    // ---------------------------------------------------------------------------
    // Read data
    // ---------------------------------------------------------------------------
    logic [NUM_CH-1:0][31:0] ctrl_word, status_word;
    logic [NUM_CH-1:0]       lock_wait, tok_wait;

    for (genvar c = 0; c < NUM_CH; c++) begin : gen_ch
        assign bd_inv[c]    = st_i[c].bd_inv;
        assign lock_wait[c] = st_i[c].lk_acq || st_i[c].lk_rel;
        assign tok_wait[c]  = st_i[c].tok;

        // DCFG_CTL
        always_comb begin
            ctrl_word[c] = '0;
            ctrl_word[c][DMA_S2MM_C_CTRL_FOT_MODE_MSB:DMA_S2MM_C_CTRL_FOT_MODE_LSB]
                = ctl_q[c].fot;
            ctrl_word[c][DMA_S2MM_C_CTRL_CONTROLLER_ID_MSB:DMA_S2MM_C_CTRL_CONTROLLER_ID_LSB]
                = ctl_q[c].cid;
            ctrl_word[c][DMA_S2MM_C_CTRL_DECOMPRESSION_ENABLE_LSB] = ctl_q[c].comp;
            ctrl_word[c][DMA_S2MM_C_CTRL_ENABLE_OUT_OF_ORDER_LSB]  = ctl_q[c].ooo;
            ctrl_word[c][DMA_S2MM_C_CTRL_RESET_LSB]                = rst_q[c];
        end

        // DCFG_STAT
        always_comb begin
            status_word[c] = '0;
            status_word[c][DMA_S2MM_STATUS_C_CUR_BD_MSB:DMA_S2MM_STATUS_C_CUR_BD_LSB]
                = st_i[c].cur_bd;
            status_word[c][DMA_S2MM_STATUS_C_TASK_QUEUE_SIZE_MSB
                           :DMA_S2MM_STATUS_C_TASK_QUEUE_SIZE_LSB] = tq_count_i[c][2:0];
            status_word[c][DMA_S2MM_STATUS_C_CHANNEL_RUNNING_LSB]
                = st_i[c].busy || tq_count_i[c] != '0;
            status_word[c][DMA_S2MM_STATUS_C_TASK_QUEUE_OVERFLOW_LSB] = ovf_q[c];
            status_word[c][DMA_S2MM_STATUS_C_ERROR_BD_INVALID_LSB]    = st_i[c].bd_inv;
            status_word[c][DMA_S2MM_STATUS_C_STALLED_TCT_LSB]         = st_i[c].tok;
            // The same bit is stalled_stream_backpressure in the MM2S registers.
            status_word[c][DMA_S2MM_STATUS_C_STALLED_STREAM_STARVATION_LSB] = strm_stall_i[c];
            status_word[c][DMA_S2MM_STATUS_C_STALLED_LOCK_REL_LSB]    = st_i[c].lk_rel;
            status_word[c][DMA_S2MM_STATUS_C_STALLED_LOCK_ACQ_LSB]    = st_i[c].lk_acq;
            status_word[c][DMA_S2MM_STATUS_C_STATUS_MSB:DMA_S2MM_STATUS_C_STATUS_LSB]
                = st_i[c].status;
        end
    end

    // CFG_RDATA, DCFG_COUNT. At most one register is selected. Whatever is not selected
    // here reads 0 (CFG_RAZ_WI), which includes the task queue registers.
    always_comb begin
        cfg_rdata_d = '0;
        if (cfg_rd) begin
            for (int unsigned c = 0; c < NUM_CH; c++) begin
                if (at_ctrl[c])
                    cfg_rdata_d |= ctrl_word[c];
                if (at_status[c])
                    cfg_rdata_d |= status_word[c];
            end
            for (int unsigned c = 0; c < NUM_S2MM; c++) begin
                if (at_count[c])
                    cfg_rdata_d |= 32'(count_i[c]);
            end
        end
    end

    // ---------------------------------------------------------------------------
    // Registers
    // ---------------------------------------------------------------------------
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            ctl_q       <= '0;
            rst_q       <= '0;
            ovf_q       <= '0;
            inv_q       <= '0;
            cfg_ack_q   <= 1'b0;
            cfg_rdata_q <= '0;
            rst_req_q   <= '0;
            tq_push_q   <= '0;
            evt_err_q   <= '0;
            evt_strm_q  <= '0;
            evt_mem_q   <= '0;
            evt_lock_q  <= '0;
            evt_tok_q   <= '0;
        end else begin
            ctl_q       <= ctl_d;
            rst_q       <= rst_d;
            ovf_q       <= ovf_d;
            inv_q       <= bd_inv;
            cfg_ack_q   <= cfg_active; // CFG_ACK
            cfg_rdata_q <= cfg_rdata_d;
            rst_req_q   <= rst_req_d;
            tq_push_q   <= tq_push_d;
            evt_err_q   <= evt_err_d;
            // DCFG_EVT
            evt_strm_q  <= strm_stall_i;
            evt_mem_q   <= mem_stall_i;
            evt_lock_q  <= lock_wait;
            evt_tok_q   <= tok_wait;
        end
    end

    // The task is only defined while tq_push_o is set, so it needs neither a reset nor an
    // enable.
    always_ff @(posedge clk)
        tq_task_q <= tq_task_d;

    assign cfg_ack_o   = cfg_ack_q;
    assign cfg_rdata_o = cfg_rdata_q;
    assign ctl_o       = ctl_q;
    assign rst_req_o   = rst_req_q;
    assign tq_push_o   = tq_push_q;
    assign tq_task_o   = tq_task_q;
    assign err_o       = ovf_q | inv_q; // DCFG_ERR
    assign evt_err_o   = evt_err_q;
    assign evt_strm_o  = evt_strm_q;
    assign evt_mem_o   = evt_mem_q;
    assign evt_lock_o  = evt_lock_q;
    assign evt_tok_o   = evt_tok_q;

    // Only the low 12 bits of the address are decoded, and no writable register has a
    // field at these bits of the write data.
    logic unused_inputs;
    assign unused_inputs = ^{cfg_addr_i[19:12], cfg_wdata_i[30:24], cfg_wdata_i[7:5]};
endmodule
