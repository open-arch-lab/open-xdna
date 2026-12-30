// Cascade interface: vmov SCD reads from the north or west neighbor, and vmov MCD writes
// to the south or east neighbor. The behavior is specified in docs/spec/ct/ct_casc_if.md
// and docs/spec/ct/pipeline.md. Rule names from these documents mark the code that
// implements them.
//
// Received words wait in two FIFOs. The receive buffer belongs to the tile and survives a
// core reset. From E5 on, whether or not the pipeline advances, a read moves its word to
// the result queue, where it stays until the read leaves E7. Reads take their words and
// write back in issue order, so an enabled read in E7 finds its word at the head.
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

    import ct_casc_if_pkg::*;

    localparam int unsigned CASC_W = 512;
    localparam int unsigned CONTROL_W = ACCUMULATOR_CONTROL_OUTPUT_MSB + 1;
    localparam int unsigned TAKE_STAGE = 5; // First stage in which a read can take a word
    localparam int unsigned WB_STAGE = 7;
    // Each stage that can hold a taken word has at most one read.
    localparam int unsigned RESULT_DEPTH = WB_STAGE - TAKE_STAGE + 1;

    typedef struct packed {
        logic     zlo;
        ct_vsel_t dst;
    } rd_ctl_t;

    // ACCUMULATOR_CONTROL
    logic tx_east_q, rx_west_q;

    // Cascade reads, indexed by the number of the stage. rd_wait_q: the read has not taken
    // its word yet. In E5 this includes a read that has not sampled the enable. rd_en_q is
    // the sample.
    logic    [WB_STAGE:1]            rd_valid_q;
    rd_ctl_t [WB_STAGE:1]            rd_ctl_q;
    logic    [WB_STAGE:TAKE_STAGE]   rd_wait_q, rd_wait_d;
    logic    [WB_STAGE:TAKE_STAGE+1] rd_en_q;

    logic mcd_wait_q; // The packet in E1 has a cascade write that is not done yet
    logic quiesce_q;

    // ---------------------------------------------------------------------------
    // Configuration port
    // ---------------------------------------------------------------------------
    logic                 cfg_active, sel_control;
    logic                 cfg_ack_q;
    logic [CONTROL_W-1:0] cfg_rdata_q, cfg_rdata_d;

    // CFG_ONCE: the request seen during the acknowledge belongs to the finished access.
    assign cfg_active  = cfg_req_i && !cfg_ack_q;
    // CFG_RAZ_WI: any other offset reads 0 and ignores writes.
    assign sel_control = cfg_addr_i == 20'(ACCUMULATOR_CONTROL_OFFSET);

    // CFG_RDATA
    always_comb begin
        cfg_rdata_d = '0;
        if (cfg_active && !cfg_we_i && sel_control) begin
            cfg_rdata_d[ACCUMULATOR_CONTROL_OUTPUT_LSB] = tx_east_q;
            cfg_rdata_d[ACCUMULATOR_CONTROL_INPUT_LSB]  = rx_west_q;
        end
    end

    // CASC_CFG, CFG_ACK. CASC_TILE_RST: a core reset does not disturb any of this.
    always_ff @(posedge clk) begin
        if (!tile_rst_n) begin
            tx_east_q   <= 1'b0;
            rx_west_q   <= 1'b0;
            cfg_ack_q   <= 1'b0;
            cfg_rdata_q <= '0;
        end else begin
            cfg_ack_q   <= cfg_active;
            cfg_rdata_q <= cfg_rdata_d;
            if (cfg_active && cfg_we_i && sel_control) begin
                tx_east_q <= cfg_wdata_i[ACCUMULATOR_CONTROL_OUTPUT_LSB];
                rx_west_q <= cfg_wdata_i[ACCUMULATOR_CONTROL_INPUT_LSB];
            end
        end
    end

    assign cfg_ack_o   = cfg_ack_q;
    assign cfg_rdata_o = 32'(cfg_rdata_q);

    // ---------------------------------------------------------------------------
    // Receive buffer
    // ---------------------------------------------------------------------------
    logic              rx_ready;          // Not full
    logic              rx_valid, rx_take; // There is a word, and a read takes the oldest one
    logic              rd_request;        // A read can take a word
    logic [CASC_W-1:0] rx_data;
    logic [4:0]        unused_rx_count;

    // CASC_RX_SEL
    assign casc_n_ready_o = rx_ready && !rx_west_q;
    assign casc_w_ready_o = rx_ready && rx_west_q;

    // CASC_RX_PUSH, CASC_TILE_RST
    oxd_fifo #(
        .WIDTH(CASC_W),
        .DEPTH(CASC_FIFO_DEPTH)
    ) u_rx (
        .clk        (clk),
        .rst_n      (tile_rst_n),
        .clr_i      (1'b0),
        .in_valid_i (rx_west_q ? casc_w_valid_i : casc_n_valid_i),
        .in_ready_o (rx_ready),
        .in_data_i  (rx_west_q ? casc_w_data_i : casc_n_data_i),
        .out_valid_o(rx_valid),
        .out_ready_i(rd_request),
        .out_data_o (rx_data),
        .count_o    (unused_rx_count)
    );

    // ---------------------------------------------------------------------------
    // Cascade reads
    // ---------------------------------------------------------------------------
    logic [WB_STAGE:TAKE_STAGE] rd_want; // Enabled and without a word
    logic [WB_STAGE:TAKE_STAGE] rd_left; // Still so at the end of this cycle
    logic                       wb_word; // The read in E7 is enabled, so it writes back a word

    // CASC_RD_EN: scd_en_i only changes after a step, so it has the same value in every
    // cycle of the stay in E5. A read that samples 0 drops out of rd_left at once.
    always_comb begin
        rd_want             = rd_wait_q;
        rd_want[TAKE_STAGE] = rd_wait_q[TAKE_STAGE] && scd_en_i;
    end

    // CASC_QUIESCE. CASC_TILE_RST: a cycle with only rst_n low takes nothing either.
    assign rd_request = rd_want != '0 && !quiesce_q && rst_n;
    assign rx_take    = rx_valid && rd_request;

    // CASC_RD_POP: the word goes to the oldest read, which is in the highest stage. The
    // last assignment of the loop wins.
    always_comb begin
        rd_left = rd_want;
        for (int unsigned s = TAKE_STAGE; s <= WB_STAGE; s++) begin
            if (rx_take && rd_want[s]) begin
                rd_left    = rd_want;
                rd_left[s] = 1'b0;
            end
        end
    end

    assign rd_wait_d = pipe_i.step
        ? {rd_left[WB_STAGE-1:TAKE_STAGE], rd_valid_q[TAKE_STAGE-1]} : rd_left;

    // PIPE_STEP, PIPE_CTL, PIPE_EMPTY, CASC_RST: these registers alone decide whether a
    // stage has a read.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            rd_valid_q <= '0;
            rd_wait_q  <= '0;
            quiesce_q  <= 1'b0;
        end else begin
            if (pipe_i.step)
                rd_valid_q <= {rd_valid_q[WB_STAGE-1:1], pipe_i.iss && scd_i.valid};
            rd_wait_q <= rd_wait_d;
            quiesce_q <= quiesce_i;
        end
    end

    always_ff @(posedge clk) begin
        if (pipe_i.step) begin
            rd_ctl_q <= {rd_ctl_q[WB_STAGE-1:1], scd_i.zlo, scd_i.dst};
            rd_en_q  <= {rd_en_q[WB_STAGE-1:TAKE_STAGE+1], scd_en_i};
        end
    end

    // The queue always has room, because a read has at most one word in it. Both FIFOs move
    // a word in every cycle (CASC_RATE). The core reset drops the words that were taken and
    // not written back (CASC_QUIESCE).
    logic [CASC_W-1:0] result;
    logic              unused_result_ready, unused_result_valid;
    logic [4:0]        unused_result_count;

    oxd_fifo #(
        .WIDTH(CASC_W),
        .DEPTH(RESULT_DEPTH)
    ) u_result (
        .clk        (clk),
        .rst_n      (rst_n),
        .clr_i      (1'b0),
        .in_valid_i (rx_take),
        .in_ready_o (unused_result_ready),
        .in_data_i  (rx_data),
        .out_valid_o(unused_result_valid),
        .out_ready_i(pipe_i.step && wb_word),
        .out_data_o (result),
        .count_o    (unused_result_count)
    );

    assign wb_word     = rd_valid_q[WB_STAGE] && rd_en_q[WB_STAGE];
    assign stall_scd_o = rd_wait_q[WB_STAGE]; // CASC_RD_STALL

    // CASC_RD_WB. The stage follows the valid bit, so that it has the reset value 0.
    always_comb begin
        vwr_o.we   = rd_valid_q[WB_STAGE];
        vwr_o.byp  = 1'b0;
        vwr_o.stg  = rd_valid_q[WB_STAGE] ? 4'(WB_STAGE) : '0;
        vwr_o.sel  = rd_ctl_q[WB_STAGE].dst;
        vwr_o.data = '0;
        if (wb_word) begin
            if (rd_ctl_q[WB_STAGE].zlo)
                vwr_o.data[2*CASC_W-1:CASC_W] = result;
            else
                vwr_o.data[CASC_W-1:0] = result;
        end
    end

    // ---------------------------------------------------------------------------
    // Cascade writes
    // ---------------------------------------------------------------------------
    logic tx_valid;

    // CASC_WR, CASC_TX_SEL, HS_HOLD, HS_NO_WAIT. CASC_QUIESCE: a valid that is already out
    // stays until the handshake, so quiesce_i has no influence here.
    assign tx_valid       = mcd_wait_q && mcd_en_i;
    assign casc_s_valid_o = tx_valid && !tx_east_q;
    assign casc_e_valid_o = tx_valid && tx_east_q;
    assign casc_s_data_o  = data_i;
    assign casc_e_data_o  = data_i;

    // CASC_WR_STALL
    assign stall_mcd_o = tx_valid && !(tx_east_q ? casc_e_ready_i : casc_s_ready_i);

    // PIPE_ONCE, CASC_WR_OFF: a write that does not stall is done in this cycle, either by
    // its handshake or because it is disabled.
    always_ff @(posedge clk) begin
        if (!rst_n)
            mcd_wait_q <= 1'b0;
        else
            mcd_wait_q <= pipe_i.step ? pipe_i.iss && mcd_i : stall_mcd_o;
    end

    // CASC_IDLE. A read in E1 to E4 never has its word yet.
    assign idle_o = !mcd_wait_q
        && (quiesce_q || {rd_wait_q, rd_valid_q[TAKE_STAGE-1:1]} == '0);

    // Inputs that must not affect anything. vmov and vmov.lo return the same data, so zhi
    // makes no difference. No register defines the upper write data bits.
    logic [2:0] unused_inputs;
    assign unused_inputs = {^pipe_i.seq, scd_i.zhi, ^cfg_wdata_i[31:CONTROL_W]};
endmodule
