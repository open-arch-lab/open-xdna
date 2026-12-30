// Reference model and assertions on the ports.
/* verilator lint_off UNUSEDSIGNAL */
module ct_casc_if_checks import ct_pkg::*; #(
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
    input logic casc_n_ready_o,
    input logic casc_w_valid_i,
    input logic [511:0] casc_w_data_i,
    input logic casc_w_ready_o,
    input logic casc_s_valid_o,
    input logic [511:0] casc_s_data_o,
    input logic casc_s_ready_i,
    input logic casc_e_valid_o,
    input logic [511:0] casc_e_data_o,
    input logic casc_e_ready_i,
    input ct_vwr_t vwr_o,
    input logic stall_scd_o,
    input logic stall_mcd_o,
    input logic idle_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o
);
    // Inputs sampled at the end of cycle t, and their use:
    // rst_n, tile_rst_n: clear core and tile state respectively for t+1.
    // pipe_i.step: advance at t+1; iss, seq and D controls: issue at t+1.
    // data_i, mcd_en_i, south/east ready: current E1 offer and transfer at t.
    // scd_en_i: current E5 on its first cycle; keep that decision through E7.
    // quiesce_i: stop advancement at t and suppress pops starting at t+1.
    // North/west valid and data: handshake at t, available for a pop at t+1.
    // cfg_req_i/we/addr/wdata: accept at t, acknowledge and apply writes at t+1.
    // E7 reports the read's completion at the start of t, before any pop at t.

    localparam logic [19:0] DIR_ADDR = ct_casc_if_pkg::ACCUMULATOR_CONTROL_OFFSET[19:0];
    localparam int COUNT_W = $clog2(CASC_FIFO_DEPTH + 1);
    localparam logic [COUNT_W-1:0] FULL = COUNT_W'(CASC_FIFO_DEPTH);

    logic defined;
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n || tile_rst_n), .defined_o(defined)
    );

    logic prev_core_run_q, prev_tile_run_q;
    logic prev_step_q, prev_quiesce_q, prev_scd_en_q, prev_mcd_en_q, prev_idle_q;
    logic prev_defined_q, prev_cascade_defined_q, prev_idle_port_q;
    logic [3:0] seq_q;
    logic [2:0] quiesce_resets_q;
    logic [3:0] missing_neighbor_q;
    always @(posedge clk)
        missing_neighbor_q <= missing_neighbor_q;

    logic accepted;
    logic [1:0] direction_q;
    logic cfg_read_q;
    logic [1:0] cfg_snapshot_q;
    logic dir_write, dir_safe;

    oxd_cfg_port_checks #(
        .ADDR_FIRST('{int'(DIR_ADDR)}), .ADDR_LAST('{int'(DIR_ADDR)})
    ) cfg_port (
        .clk(clk), .rst_n(tile_rst_n), .defined(defined),
        .cfg_req_i(cfg_req_i), .cfg_we_i(cfg_we_i), .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i), .cfg_ack_o(cfg_ack_o), .cfg_rdata_o(cfg_rdata_o),
        .accepted_o(accepted)
    );

    // PIPE_ISS and PIPE_SEQ are producer rules at this interface. Register-file
    // update, read-before-write and winner selection (PIPE_WB, PIPE_RBW and
    // PIPE_YOUNGEST) belong to the register file. This port checks E7 metadata
    // and holds the available writeback on a non-step. PIPE_OPND_HOLD is an
    // assumption on incoming operands. CASC_RST also checks PIPE_RST.
    // CASC_COMB and PIPE_STALL_PATH are checked on the netlist by make struct.

    // An issued read is identified by its position in the common pipeline.
    // The E5 decision and completion bits follow it even on a pop-and-step.
    logic [7:1] read_q;
    ct_vsel_t [7:1] dst_q;
    logic [7:1] high_q;
    logic [7:5] sampled_q, complete_q, disabled_q;
    logic [7:5] need_word, take_word, sampled_next, complete_next, disabled_next;
    logic [COUNT_W-1:0] used_q;
    logic push, pop;
    logic write_q, sent_q;
    logic write_pending, offer, tx_ready, sent_now;
    logic ref_read_stall, ref_write_stall, ref_idle, read_pending;
    logic rx_space;

    assign rx_space = prev_tile_run_q && used_q < FULL;
    assign push = (casc_n_valid_i && casc_n_ready_o) || (casc_w_valid_i && casc_w_ready_o);
    assign write_pending = write_q && !sent_q;
    assign offer = write_pending && mcd_en_i;
    assign tx_ready = direction_q[1] ? casc_e_ready_i : casc_s_ready_i;
    assign sent_now = write_pending && (!mcd_en_i || tx_ready);
    assign ref_write_stall = offer && !tx_ready;
    assign ref_read_stall = read_q[7] && !complete_q[7];
    assign read_pending = (|read_q[4:1]) || (|(read_q[7:5] & ~complete_q));
    assign ref_idle = !write_pending && (prev_quiesce_q || !read_pending);

    assign dir_write = accepted && cfg_we_i && cfg_addr_i == DIR_ADDR;
    assign dir_safe = !dir_write || cfg_wdata_i[1:0] == direction_q ||
        (!write_pending && (cfg_wdata_i[0] == direction_q[0] ||
            !(direction_q[0] ? casc_w_valid_i : casc_n_valid_i)));

    always_comb begin
        need_word = read_q[7:5] & ~complete_q;
        if (!sampled_q[5] && !scd_en_i)
            need_word[5] = 1'b0;

        take_word = '0;
        if (prev_tile_run_q && used_q != '0 && !prev_quiesce_q) begin
            take_word[7] = need_word[7];
            take_word[6] = need_word[6] && !need_word[7];
            take_word[5] = need_word[5] && !(|need_word[7:6]);
        end
        sampled_next = sampled_q;
        disabled_next = disabled_q;
        if (read_q[5] && !sampled_q[5]) begin
            sampled_next[5] = 1'b1;
            disabled_next[5] = !scd_en_i;
        end
        complete_next = complete_q | take_word | disabled_next;
    end
    assign pop = |take_word;

    function automatic logic decoded_read(input ct_scd_ctl_t ctl);
        if (ctl.zlo || ctl.zhi)
            return !(ctl.zlo && ctl.zhi) && ctl.dst.file == CT_VF_CM &&
                ctl.dst.idx <= 4'd8 && ctl.dst.mask == 4'b1111;
        return (ctl.dst.file == CT_VF_X && ctl.dst.idx <= 4'd11 && ctl.dst.mask == 4'b0011) ||
            (ctl.dst.file == CT_VF_CM && ctl.dst.idx <= 4'd8 &&
                (ctl.dst.mask == 4'b0011 || ctl.dst.mask == 4'b1100));
    endfunction

    // A direction violation invalidates cascade behavior, including cascade
    // outputs used to model the environment, until the next tile reset.
    logic dir_defined_q;
    wire cascade_defined = defined && dir_defined_q;
    logic env_stalled, env_prev_idle;
`ifdef NO_CASC_ENV_DIR
    assign env_stalled = cascade_defined ? (ref_read_stall || ref_write_stall) :
        (stall_scd_o || stall_mcd_o);
    assign env_prev_idle = prev_cascade_defined_q ? prev_idle_q : prev_idle_port_q;
`else
    assign env_stalled = ref_read_stall || ref_write_stall;
    assign env_prev_idle = prev_idle_q;
`endif

    always @(posedge clk) begin
        prev_core_run_q <= rst_n;
        prev_tile_run_q <= tile_rst_n;
        prev_step_q <= pipe_i.step;
        prev_quiesce_q <= quiesce_i;
        prev_scd_en_q <= scd_en_i;
        prev_mcd_en_q <= mcd_en_i;

        CASC_ENV_RST: assume (tile_rst_n || !rst_n);
        CASC_ENV_READY: assume (!(|(missing_neighbor_q &
            {casc_s_ready_i, casc_e_ready_i, casc_n_valid_i, casc_w_valid_i})));
        // With neighbors present the offers and backpressure are free inputs.
        // Their external causality (including input HS_NO_WAIT) is structural.
`ifndef NO_CASC_ENV_DIR
        if (cascade_defined)
            CASC_ENV_DIR: assume (dir_safe);
`endif
        if (defined) begin
            if (rst_n) begin
                PIPE_ENV_STEP: assume ((!pipe_i.step || (!env_stalled && !quiesce_i)) &&
                    (!pipe_i.iss || (pipe_i.step && pipe_i.seq == seq_q)));
                if (pipe_i.iss && scd_i.valid)
                    PIPE_ENV_CTL: assume (decoded_read(scd_i));
                if (prev_core_run_q && !prev_step_q)
                    PIPE_ENV_OPND: assume (scd_en_i == prev_scd_en_q &&
                        (!write_pending || mcd_en_i == prev_mcd_en_q));
            end
            if (prev_quiesce_q)
                PIPE_ENV_QUIESCE: assume (quiesce_i || quiesce_resets_q == 3'd4);
            if ((quiesce_i || prev_quiesce_q) && tile_rst_n && !rst_n && prev_core_run_q)
                PIPE_ENV_QUIESCE_RESET: assume (env_prev_idle);
        end

        if (!tile_rst_n) begin
            dir_defined_q <= 1'b1;
            direction_q <= '0;
            used_q <= '0;
        end else begin
            dir_defined_q <= dir_defined_q && dir_safe;
            if (dir_write)
                direction_q <= cfg_wdata_i[1:0];
            case ({push, pop && rst_n})
                2'b10: used_q <= used_q + 1'b1;
                2'b01: used_q <= used_q - 1'b1;
                default: used_q <= used_q;
            endcase
        end
        cfg_read_q <= accepted && !cfg_we_i;
        cfg_snapshot_q <= cfg_addr_i == DIR_ADDR ? direction_q : '0;

        if (!quiesce_i)
            quiesce_resets_q <= '0;
        else if (!prev_quiesce_q || !defined)
            quiesce_resets_q <= rst_n ? 3'd0 : 3'd1;
        else if (!rst_n && quiesce_resets_q != 3'd4)
            quiesce_resets_q <= quiesce_resets_q + 1'b1;

        if (!rst_n) begin
            seq_q <= '0;
            read_q <= '0;
            dst_q <= '0;
            high_q <= '0;
            sampled_q <= '0;
            complete_q <= '0;
            disabled_q <= '0;
            write_q <= 1'b0;
            sent_q <= 1'b0;
        end else if (pipe_i.step) begin
            seq_q <= seq_q + 4'(pipe_i.iss);
            read_q <= {read_q[6:1], pipe_i.iss && scd_i.valid};
            dst_q <= {dst_q[6:1], scd_i.dst};
            high_q <= {high_q[6:1], scd_i.zlo};
            sampled_q <= {sampled_next[6:5], 1'b0};
            complete_q <= {complete_next[6:5], 1'b0};
            disabled_q <= {disabled_next[6:5], 1'b0};
            write_q <= pipe_i.iss && mcd_i;
            sent_q <= 1'b0;
        end else begin
            sampled_q <= sampled_next;
            complete_q <= complete_next;
            disabled_q <= disabled_next;
            sent_q <= sent_q || sent_now;
        end
    end

    logic prev_tile_released_q, prev_dir_write_q;
    logic prev_off_q, prev_sent_now_q, prev_blocked_write_q;
    logic prev_full_pop_q, prev_stream_rx_q, prev_e7_pop_q;
    logic prev_full_quiesce_q, prev_e6_read_q;
    logic prev_wb_q;
    logic [$bits(ct_vwr_t)-1024-1:0] prev_wb_meta_q;
    logic n_blocked_q, w_blocked_q, s_blocked_q, e_blocked_q;

    always @(posedge clk) begin
        prev_defined_q <= defined;
        prev_cascade_defined_q <= cascade_defined;
        prev_tile_released_q <= defined && !prev_tile_run_q && tile_rst_n;
        prev_dir_write_q <= dir_write;
        prev_idle_q <= ref_idle;
        prev_idle_port_q <= idle_o;
        prev_off_q <= write_pending && !mcd_en_i;
        prev_sent_now_q <= offer && tx_ready;
        prev_blocked_write_q <= offer && !tx_ready;
        prev_full_pop_q <= pop && used_q == FULL;
        prev_stream_rx_q <= used_q == COUNT_W'(1) && push && pop;
        prev_e7_pop_q <= take_word[7];
        prev_wb_q <= vwr_o.we;
        prev_wb_meta_q <= {vwr_o.we, vwr_o.byp, vwr_o.stg, vwr_o.sel};
        prev_e6_read_q <= read_q[6];
        prev_full_quiesce_q <= prev_quiesce_q && used_q == FULL && (|need_word);
        n_blocked_q <= casc_n_valid_i && !casc_n_ready_o;
        w_blocked_q <= casc_w_valid_i && !casc_w_ready_o;
        s_blocked_q <= casc_s_valid_o && !casc_s_ready_i;
        e_blocked_q <= casc_e_valid_o && !casc_e_ready_i;

        if (defined && cfg_read_q) begin
            CASC_CFG: assert (cfg_rdata_o[1:0] == cfg_snapshot_q);
            CFG_RAZ_WI: assert (cfg_rdata_o[31:2] == '0);
        end
        if (defined && !prev_tile_run_q) begin
            CASC_ENV_RST_PORTS: assert (!(casc_n_ready_o || casc_w_ready_o ||
                vwr_o.we || stall_scd_o || cfg_ack_o) && idle_o && cfg_rdata_o == '0);
        end
        if (cascade_defined && prev_tile_released_q && !prev_dir_write_q)
            CASC_TILE_RST: assert (casc_n_ready_o && !casc_w_ready_o);
        if (cascade_defined && !prev_core_run_q) begin
            CASC_RST: assert (!(stall_mcd_o || casc_s_valid_o || casc_e_valid_o) &&
                (!prev_tile_run_q || (!stall_scd_o && !vwr_o.we && idle_o)));
        end

        if (defined && prev_defined_q && prev_tile_run_q && tile_rst_n) begin
            HS_HOLD_N: assume (!n_blocked_q || casc_n_valid_i);
            HS_HOLD_W: assume (!w_blocked_q || casc_w_valid_i);
        end

        if (cascade_defined) begin
            CASC_RX_SEL: assert ({casc_w_ready_o, casc_n_ready_o} ==
                {rx_space && direction_q[0], rx_space && !direction_q[0]});
            CASC_RD_STALL: assert (stall_scd_o == ref_read_stall);
            if (read_q[7]) begin
                CASC_RD_WB: assert (vwr_o.we && !vwr_o.byp && vwr_o.stg == 4'd7);
                PIPE_CTL: assert (vwr_o.sel == dst_q[7]);
            end else begin
                PIPE_EMPTY: assert (!(vwr_o.we || stall_scd_o));
            end
            if (prev_core_run_q && prev_step_q)
                PIPE_STEP: assert (vwr_o.we == prev_e6_read_q);
            if (prev_cascade_defined_q && prev_core_run_q && !prev_step_q && prev_wb_q)
                PIPE_WB: assert ({vwr_o.we, vwr_o.byp, vwr_o.stg, vwr_o.sel} == prev_wb_meta_q);

            CASC_TX_SEL: assert (!(direction_q[1] ? casc_s_valid_o : casc_e_valid_o));
            if (!write_q)
                PIPE_NO_SPEC: assert (!(casc_s_valid_o || casc_e_valid_o));
            else if (!offer || tx_ready)
                CASC_WR: assert ((casc_s_valid_o || casc_e_valid_o) == offer);
            else
                HS_NO_WAIT: assert (casc_s_valid_o || casc_e_valid_o);
            CASC_WR_STALL: assert (stall_mcd_o == ref_write_stall);
            if (prev_core_run_q && !prev_step_q && prev_off_q)
                CASC_WR_OFF: assert (!(casc_s_valid_o || casc_e_valid_o || stall_mcd_o) &&
                    ((read_pending && !prev_quiesce_q) || idle_o));

            CASC_IDLE: assert (idle_o == ref_idle);
            if (prev_core_run_q && prev_tile_run_q && prev_e7_pop_q && !prev_step_q)
                CASC_RD_POP: assert (!stall_scd_o && vwr_o.we);
            if (prev_tile_run_q && prev_core_run_q && prev_full_pop_q)
                CASC_RD_POP_SPACE: assert (casc_n_ready_o || casc_w_ready_o);
            if (prev_tile_run_q && prev_core_run_q && prev_stream_rx_q)
                CASC_RATE: assert (casc_n_ready_o || casc_w_ready_o);

            if (prev_cascade_defined_q && prev_core_run_q && rst_n) begin
                HS_HOLD: assert ((!s_blocked_q || casc_s_valid_o) &&
                    (!e_blocked_q || casc_e_valid_o));
                if (!prev_step_q && prev_sent_now_q)
                    PIPE_ONCE: assert (!(casc_s_valid_o || casc_e_valid_o));
                if (prev_quiesce_q && prev_blocked_write_q)
                    CASC_QUIESCE_TX: assert (casc_s_valid_o || casc_e_valid_o);
                if (prev_quiesce_q && prev_idle_port_q)
                    PIPE_QUIESCE: assert (idle_o);
            end
            if (prev_cascade_defined_q && prev_tile_run_q && prev_full_quiesce_q)
                CASC_QUIESCE_RX: assert (!(casc_n_ready_o || casc_w_ready_o));
            if (idle_o)
                PIPE_IDLE: assert (!(casc_s_valid_o || casc_e_valid_o) &&
                    (prev_quiesce_q || !stall_scd_o));
            if (rst_n && pipe_i.step)
                PIPE_STALL: assert (!(stall_scd_o || stall_mcd_o));
        end
    end

    // Track an arbitrary accepted word at an arbitrary bit position. Its rank
    // counts the earlier words still queued. Only its destination stage needs
    // a tag after the pop. Tile reset kills the queue tag, core reset kills
    // pipeline tags, and core-only reset can still accept the tracked word.
`ifndef CASC_LANE_BITS
`define CASC_LANE_BITS 9
`define CASC_LANE_GROUP 0
`endif
    logic [`CASC_LANE_BITS-1:0] lane_q;
    logic [8:0] bit_index;
    /* verilator lint_off UNDRIVEN */
    logic choose_word;
    /* verilator lint_on UNDRIVEN */
    logic picked_q, queued_q, tracked_bit_q, behind_word_q;
    logic [COUNT_W-1:0] rank_q;
    logic [7:5] tag_q, tag_next;
    logic n_bit, w_bit, mcd_bit;
    logic n_prev_bit_q, w_prev_bit_q, mcd_prev_bit_q;
    logic s_prev_bit_q, e_prev_bit_q;
    logic [1:0] wb_prev_bits_q;
    logic wb_prev_valid_q;
    logic observed_bit;

    assign bit_index = 9'(`CASC_LANE_GROUP << `CASC_LANE_BITS) | 9'(lane_q);
    assign n_bit = casc_n_data_i[bit_index];
    assign w_bit = casc_w_data_i[bit_index];
    assign mcd_bit = data_i[bit_index];
    assign observed_bit = high_q[7] ? vwr_o.data[{1'b1, bit_index}] :
        vwr_o.data[{1'b0, bit_index}];
    assign tag_next = tag_q | ((queued_q && rank_q == '0) ? take_word : 3'b0);

    always @(posedge clk) begin
        lane_q <= lane_q;
        n_prev_bit_q <= n_bit;
        w_prev_bit_q <= w_bit;
        mcd_prev_bit_q <= mcd_bit;
        s_prev_bit_q <= casc_s_data_o[bit_index];
        e_prev_bit_q <= casc_e_data_o[bit_index];
        wb_prev_bits_q <= {vwr_o.data[{1'b1, bit_index}], vwr_o.data[{1'b0, bit_index}]};
        wb_prev_valid_q <= read_q[7] && !ref_read_stall;

        if (!tile_rst_n) begin
            picked_q <= 1'b0;
            queued_q <= 1'b0;
        end else if (push && !picked_q && choose_word) begin
            picked_q <= 1'b1;
            queued_q <= 1'b1;
            tracked_bit_q <= casc_w_valid_i && casc_w_ready_o ? w_bit : n_bit;
            rank_q <= used_q - COUNT_W'(pop && rst_n);
            behind_word_q <= used_q > COUNT_W'(pop && rst_n);
        end else if (queued_q && pop && rst_n) begin
            queued_q <= rank_q != '0;
            rank_q <= rank_q - 1'b1;
        end

        if (!rst_n)
            tag_q <= '0;
        else if (pipe_i.step)
            tag_q <= {tag_next[6:5], 1'b0};
        else
            tag_q <= tag_next;

        if (cascade_defined && prev_cascade_defined_q) begin
            if (prev_tile_run_q && tile_rst_n) begin
                HS_HOLD_N_DATA: assume (!n_blocked_q || n_bit == n_prev_bit_q);
                HS_HOLD_W_DATA: assume (!w_blocked_q || w_bit == w_prev_bit_q);
            end
            if (prev_core_run_q && rst_n && prev_blocked_write_q) begin
                PIPE_ENV_OPND_DATA: assume (mcd_bit == mcd_prev_bit_q);
                HS_HOLD_DATA: assert ((!s_blocked_q || casc_s_data_o[bit_index] == s_prev_bit_q) &&
                    (!e_blocked_q || casc_e_data_o[bit_index] == e_prev_bit_q));
            end
        end
        if (cascade_defined) begin
            if (offer)
                CASC_WR_DATA: assert ((direction_q[1] ? casc_e_data_o[bit_index] :
                    casc_s_data_o[bit_index]) == mcd_bit);
            if (prev_cascade_defined_q && prev_core_run_q && !prev_step_q && wb_prev_valid_q)
                PIPE_WB_DATA: assert ({vwr_o.data[{1'b1, bit_index}], vwr_o.data[{1'b0, bit_index}]} ==
                    wb_prev_bits_q);
            if (read_q[7] && !ref_read_stall) begin
                if (disabled_q[7])
                    CASC_RD_EN: assert (vwr_o.data == '0);
                if (!disabled_q[7])
                    CASC_RD_WB_ZERO_HALF: assert (high_q[7] ?
                        vwr_o.data[511:0] == '0 : vwr_o.data[1023:512] == '0);
                // A word entering an empty queue tests capture. A word with an
                // earlier word still queued also tests its position in the order.
                if (tag_q[7] && !behind_word_q)
                    CASC_RX_PUSH: assert (observed_bit == tracked_bit_q);
                if (tag_q[7] && behind_word_q)
                    HS_ORDER: assert (observed_bit == tracked_bit_q);
            end
        end
    end
`ifdef CASC_COVER
    // Cycle 0 is the first joint reset. Earliest issue is 1, E1 is 2,
    // E5 is 6 and E7 is 8. SBY reports these as steps 1, 2, 3, 7 and 9.
    // All run lengths count preceding cycles. A target includes its endpoint
    // when testing an ongoing run and observes the exit for exact durations.
    // Four reset cycles after an observed quiesce onset permit issue at 6.
    // A tracked word from before reset needs a handshake by 2 and reset at 3
    // or later, so its restarted E7 cannot be reached before cycle 14.
    function automatic logic [4:0] run_length(input logic [4:0] length, input logic active);
        return active ? length + 5'(length != 5'd31) : 5'd0;
    endfunction

    wire live = cascade_defined && rst_n && tile_rst_n;
    wire tx = (casc_s_valid_o && casc_s_ready_i) || (casc_e_valid_o && casc_e_ready_i);
    wire wb = vwr_o.we && !stall_scd_o;
    wire e5_first = read_q[5] && !sampled_q[5];
    wire e5_pop = e5_first && take_word[5] && pipe_i.step;
    wire e5_off = e5_first && !scd_en_i && used_q != 0 && pipe_i.step;
    wire issue_read = pipe_i.iss && scd_i.valid;
    wire issue_write = pipe_i.iss && mcd_i;
    wire q_start = quiesce_i && !prev_quiesce_q;
    wire soft_reset = !rst_n && tile_rst_n && quiesce_i;
    wire [3:0] link_valid = {casc_e_valid_o, casc_s_valid_o, casc_w_valid_i, casc_n_valid_i};
    wire [3:0] link_ready = {casc_e_ready_i, casc_s_ready_i, casc_w_ready_o, casc_n_ready_o};
    wire [3:0] transfer = link_valid & link_ready;

    logic [11:1] pkt_q, casc_pkt_q;
    logic [7:1] lo_q;
    logic retained_after_disabled_q;
    logic [4:0] old_operand_run_q;
    logic q_first_e5_q, stalled_q, e7_stall_q, mcd_stall_q;
    logic arrive_e5_q, arrive_e6_q, arrive_e7_q;
    logic packet_present_q, cascade_packet_present_q;
    logic seen_issue_q, gap_issue_q, core_only_q;
    logic [3:0] last_seq_q;
    logic [2:0] issue_steps_q, advance_q;
    logic [1:0] read_issues_q, write_issues_q, e5_pop_q, e5_off_q;
    logic [4:0] full_hold_q, empty_run_q, wb_hold_q, steady_q, stall_run_q;
    logic [4:0] tx_wait_q, tx_sent_hold_q, d_read_wait_q, d_write_wait_q, unused_valid_q;
    logic [4:0] operand_hold_q, e5_hold_q, old_e5_hold_q;
    logic [1:0] ready_during_hold_q;
    logic [3:0] south_ready_q, east_ready_q;
    logic [4:0] south_high_q, east_high_q;
    logic d_unissued_q, after_operand_advance_q;
    logic [13:0] d_ctl_q;
    logic [3:0] seen_transfer_q, valid_gap_q, ready_gap_q, valid_prev_q;
    logic [3:0][4:0] blocked_q, low_ready_q, transfer_run_q;
    logic retained_q, soft_done_q, soft_episode_q, e5_after_advance_q;
    logic [4:0] q_write_wait_q;
    logic [2:0] soft_reset_run_q;

    logic cfg_accepted_q, cfg_write_q, cfg_ack_q, cfg_req_q;
    logic cfg_after_write_q, cfg_soft_q, cfg_all_ones_q, cfg_read_after_ones_q;
    logic cfg_write_acked_q, cfg_ones_acked_q;
    logic [52:0] cfg_payload_q, ack_payload_q;
    logic [4:0] cfg_idle_run_q;
    logic [1:0] switched_out_q, quiet_change_q;
    wire [52:0] cfg_payload = {cfg_we_i, cfg_addr_i, cfg_wdata_i};
    wire quiet_direction = dir_write && idle_o && used_q == 0;
    wire data_uniform = data_i == {512{mcd_bit}};

    always @(posedge clk) begin
        packet_present_q <= live && (|pkt_q);
        cascade_packet_present_q <= live && (|casc_pkt_q);
        stalled_q <= live && (stall_scd_o || stall_mcd_o);
        e7_stall_q <= live && stall_scd_o;
        mcd_stall_q <= live && stall_mcd_o;
        q_first_e5_q <= live && e5_first;
        arrive_e5_q <= live && push && used_q == 0 && need_word == 3'b001;
        arrive_e6_q <= live && push && used_q == 0 && need_word == 3'b010;
        arrive_e7_q <= live && push && used_q == 0 && need_word == 3'b100;
        d_ctl_q <= {scd_i, mcd_i};
        d_unissued_q <= live && !pipe_i.iss;
        after_operand_advance_q <= live && pipe_i.step && operand_hold_q != 0 &&
            offer && data_uniform && mcd_bit == mcd_prev_bit_q;
        e5_after_advance_q <= live && pipe_i.step && e5_hold_q != 0 &&
            read_q[5] && scd_en_i == prev_scd_en_q;
        core_only_q <= defined && !rst_n && tile_rst_n;

        if (!live) begin
            pkt_q <= '0;
            casc_pkt_q <= '0;
            lo_q <= '0;
            seen_issue_q <= 1'b0;
            gap_issue_q <= 1'b0;
            last_seq_q <= '0;
            issue_steps_q <= '0;
            read_issues_q <= '0;
            write_issues_q <= '0;
        end else if (pipe_i.step) begin
            pkt_q <= {pkt_q[10:1], pipe_i.iss};
            casc_pkt_q <= {casc_pkt_q[10:1], issue_read || issue_write};
            lo_q <= {lo_q[6:1], scd_i.zhi};
            issue_steps_q <= {issue_steps_q[1:0], pipe_i.iss};
            read_issues_q <= {read_issues_q[0], issue_read};
            write_issues_q <= {write_issues_q[0], issue_write};
            if (pipe_i.iss) begin
                seen_issue_q <= 1'b1;
                gap_issue_q <= 1'b0;
                last_seq_q <= pipe_i.seq;
            end else begin
                gap_issue_q <= seen_issue_q;
            end
        end

        if (!live) begin
            advance_q <= '0;
            e5_pop_q <= '0;
            e5_off_q <= '0;
            ready_during_hold_q <= '0;
            south_ready_q <= '0;
            east_ready_q <= '0;
        end else begin
            advance_q <= {advance_q[1:0], pipe_i.step};
            e5_pop_q <= {e5_pop_q[0], e5_pop};
            e5_off_q <= {e5_off_q[0], e5_off};
            ready_during_hold_q <= {ready_during_hold_q[0], sent_q && !pipe_i.step && tx_ready};
            south_ready_q <= {south_ready_q[2:0], casc_s_ready_i};
            east_ready_q <= {east_ready_q[2:0], casc_e_ready_i};
        end
        full_hold_q <= run_length(full_hold_q, live && (&pkt_q) && !pipe_i.step);
        if (!live || pipe_i.iss)
            empty_run_q <= '0;
        else if (pipe_i.step)
            empty_run_q <= run_length(empty_run_q, 1'b1);
        wb_hold_q <= run_length(wb_hold_q, live && wb && !pipe_i.step);
        steady_q <= run_length(steady_q, live && used_q == 1 && push && pop && pipe_i.step);
        stall_run_q <= run_length(stall_run_q, live && (stall_scd_o || stall_mcd_o) && !pipe_i.step);
        tx_wait_q <= run_length(tx_wait_q, live && offer && !tx_ready);
        tx_sent_hold_q <= run_length(tx_sent_hold_q,
            live && write_q && (sent_q || tx) && !pipe_i.step);
        if (!live || pipe_i.iss || !scd_i.valid)
            d_read_wait_q <= '0;
        else if (d_ctl_q[13:1] != scd_i)
            d_read_wait_q <= 5'd1;
        else
            d_read_wait_q <= run_length(d_read_wait_q, 1'b1);
        d_write_wait_q <= run_length(d_write_wait_q, live && !pipe_i.iss && mcd_i);
        unused_valid_q <= run_length(unused_valid_q, live &&
            (direction_q[0] ? (casc_n_valid_i && !casc_n_ready_o) :
                (casc_w_valid_i && !casc_w_ready_o)) && !dir_write);
        operand_hold_q <= run_length(operand_hold_q,
            live && offer && data_uniform && !pipe_i.step &&
                (operand_hold_q == 0 || mcd_bit == mcd_prev_bit_q));
        e5_hold_q <= run_length(e5_hold_q, live && read_q[5] && !pipe_i.step &&
            (e5_hold_q == 0 || scd_en_i == prev_scd_en_q));
        south_high_q <= run_length(south_high_q, live && casc_s_ready_i);
        east_high_q <= run_length(east_high_q, live && casc_e_ready_i);

        for (int k = 0; k < 4; k++) begin
            blocked_q[k] <= run_length(blocked_q[k], live && link_valid[k] && !link_ready[k]);
            low_ready_q[k] <= run_length(low_ready_q[k], live && !link_ready[k]);
            transfer_run_q[k] <= run_length(transfer_run_q[k], live && transfer[k]);
        end
        valid_prev_q <= live ? link_valid : '0;
        if (!live) begin
            seen_transfer_q <= '0;
            valid_gap_q <= '0;
            ready_gap_q <= '0;
        end else begin
            seen_transfer_q <= seen_transfer_q | transfer;
            valid_gap_q <= valid_gap_q | (seen_transfer_q & link_ready & ~link_valid);
            ready_gap_q <= ready_gap_q | (seen_transfer_q & link_valid & ~link_ready);
        end

        if (!tile_rst_n || !defined || !quiesce_i)
            soft_episode_q <= 1'b0;
        else if (live && q_start)
            soft_episode_q <= 1'b1;

        if (!tile_rst_n || !defined || (live && q_start)) begin
            retained_q <= 1'b0;
            soft_done_q <= 1'b0;
        end else begin
            if (soft_episode_q && soft_reset && prev_core_run_q && queued_q)
                retained_q <= 1'b1;
            if (soft_episode_q && soft_reset && soft_reset_run_q >= 3)
                soft_done_q <= 1'b1;
        end
        q_write_wait_q <= run_length(q_write_wait_q,
            live && quiesce_i && offer && !tx_ready);
        if (!defined || !soft_reset || !soft_episode_q)
            soft_reset_run_q <= '0;
        else if (soft_reset_run_q != 7)
            soft_reset_run_q <= soft_reset_run_q + 1'b1;

        cfg_accepted_q <= defined && accepted;
        cfg_write_q <= cfg_we_i;
        cfg_ack_q <= defined && cfg_ack_o;
        cfg_req_q <= cfg_req_i;
        cfg_payload_q <= cfg_payload;
        cfg_write_acked_q <= defined && cfg_ack_o && cfg_accepted_q && cfg_write_q;
        cfg_after_write_q <= accepted && !cfg_we_i && cfg_write_acked_q;
        cfg_soft_q <= accepted && soft_reset && soft_episode_q;
        cfg_all_ones_q <= accepted && cfg_we_i && (&cfg_wdata_i);
        cfg_read_after_ones_q <= accepted && !cfg_we_i && cfg_ones_acked_q;
        cfg_ones_acked_q <= defined && cfg_ack_o && cfg_all_ones_q;
        if (cfg_ack_o)
            ack_payload_q <= cfg_payload_q;
        cfg_idle_run_q <= run_length(cfg_idle_run_q,
            defined && tile_rst_n && !cfg_req_i && !cfg_ack_o && (cfg_ack_q || cfg_idle_run_q != 0));
        quiet_change_q <= quiet_direction ? cfg_wdata_i[1:0] ^ direction_q : 2'b00;
        if (!defined || !tile_rst_n)
            switched_out_q <= '0;
        else if (cfg_ack_o)
            switched_out_q <= switched_out_q | (quiet_change_q & direction_q);

        if (cascade_defined) begin
            CASC_ENV_RST_1: cover (core_only_q && rst_n && idle_o);
            CASC_ENV_RST_2: cover (!prev_tile_run_q && !prev_core_run_q && idle_o);
            CASC_TILE_RST_1: cover (soft_reset && push && prev_tile_run_q);
            CASC_TILE_RST_2: cover (!tile_rst_n && used_q == FULL);
            CASC_RST_1: cover (!rst_n && (&casc_pkt_q));
            PIPE_RST_1: cover (!rst_n && (&pkt_q));
            PIPE_RST_2: cover (!rst_n && (stall_scd_o || stall_mcd_o));
        end

        if (defined) begin
            CASC_CFG_1: cover (cfg_after_write_q && cfg_ack_o && cfg_rdata_o[1:0] == direction_q);
            CASC_CFG_2_READ: cover (cfg_soft_q && cfg_ack_o && !cfg_write_q && soft_reset);
            CASC_CFG_2_WRITE: cover (cfg_soft_q && cfg_ack_o && cfg_write_q && soft_reset);
            CFG_ENV_HOLD_1_WAIT: cover (accepted);
            CFG_ENV_HOLD_1_ACK: cover (cfg_accepted_q && cfg_ack_o && tile_rst_n &&
                cfg_req_i && cfg_payload == cfg_payload_q);
            CFG_ENV_HOLD_2: cover (cfg_accepted_q && cfg_ack_o && !tile_rst_n &&
                prev_tile_run_q && !cfg_req_i);
            CFG_ENV_ADDR_1: cover (accepted && cfg_addr_i == DIR_ADDR);
            CFG_ACK_1: cover (cfg_accepted_q && cfg_ack_o && tile_rst_n);
            CFG_ONCE_1_NEW: cover (cfg_ack_q && accepted && cfg_payload != ack_payload_q);
            CFG_ONCE_1_SAME: cover (cfg_ack_q && accepted && cfg_payload == ack_payload_q);
            CFG_ONCE_2: cover (cfg_ack_q && !tile_rst_n && prev_tile_run_q && cfg_req_q &&
                cfg_req_i && !cfg_ack_o);
            CFG_ONCE_3: cover (tile_rst_n && cfg_idle_run_q >= 2 && !cfg_req_i && !cfg_ack_o);
            CFG_RDATA_1: cover (cfg_read_q && cfg_ack_o && cfg_rdata_o != 0);
            CFG_RDATA_2: cover (cfg_accepted_q && cfg_write_q && cfg_ack_o && cfg_rdata_o == 0);
            CFG_RDATA_3: cover (cfg_read_q && cfg_ack_o && !tile_rst_n && prev_tile_run_q &&
                cfg_rdata_o != 0);
            CFG_RAZ_WI_2: cover (cfg_read_after_ones_q && cfg_ack_o && cfg_rdata_o == 32'd3);
        end

        if (live) begin
            CASC_ENV_READY_1_HIGH_S: cover (south_high_q >= 3 && casc_s_ready_i);
            CASC_ENV_READY_1_HIGH_E: cover (east_high_q >= 3 && casc_e_ready_i);
            CASC_ENV_READY_1_MIXED_S: cover (south_ready_q == 4'b1011 && !casc_s_ready_i);
            CASC_ENV_READY_1_MIXED_E: cover (east_ready_q == 4'b0110 && casc_e_ready_i);
            CASC_ENV_READY_1_LOW_S: cover (low_ready_q[2] >= 7 && !casc_s_ready_i);
            CASC_ENV_READY_1_LOW_E: cover (low_ready_q[3] >= 7 && !casc_e_ready_i);
            CASC_ENV_READY_2_N: cover (missing_neighbor_q[1] && !direction_q[0] && stall_scd_o);
            CASC_ENV_READY_2_W: cover (missing_neighbor_q[0] && direction_q[0] && stall_scd_o);
            CASC_ENV_READY_2_S: cover (missing_neighbor_q[3] && !direction_q[1] && stall_mcd_o);
            CASC_ENV_READY_2_E: cover (missing_neighbor_q[2] && direction_q[1] && stall_mcd_o);
            CASC_ENV_DIR_1_RX: cover (quiet_change_q[0] && cfg_ack_o && switched_out_q[0] &&
                !direction_q[0] && idle_o);
            CASC_ENV_DIR_1_TX: cover (quiet_change_q[1] && cfg_ack_o && switched_out_q[1] &&
                !direction_q[1] && idle_o);

            CASC_RX_SEL_1_N: cover (transfer[0]);
            CASC_RX_SEL_1_W: cover (transfer[1]);
            CASC_RX_SEL_2: cover (unused_valid_q >= 3 && !prev_dir_write_q &&
                (direction_q[0] ? (casc_n_valid_i && !casc_n_ready_o) :
                    (casc_w_valid_i && !casc_w_ready_o)));
            CASC_RX_SEL_3: cover (used_q == FULL && pop && !(|link_ready[1:0]));
            CASC_RX_PUSH_1_EMPTY: cover (used_q == 0 && push);
            CASC_RX_PUSH_1_HALF: cover (used_q == 1 && push);
            CASC_RX_PUSH_1_FULL: cover (used_q == FULL &&
                (direction_q[0] ? casc_w_valid_i : casc_n_valid_i) && !push);
            CASC_RX_PUSH_2: cover (push && pop);
            CASC_RD_EN_1_THIRD: cover (e5_first && (&pkt_q[4:2]) &&
                !prev_scd_en_q && scd_en_i && take_word[5]);
            CASC_RD_EN_1_FOURTH: cover (q_first_e5_q && prev_step_q && (&pkt_q[5:2]) &&
                !prev_scd_en_q && scd_en_i && read_q[6] && disabled_q[6] && !take_word[6]);
            CASC_RD_EN_2: cover (retained_after_disabled_q && tag_q[7] && wb && !disabled_q[7] &&
                observed_bit && tracked_bit_q && scd_en_i);
            CASC_RD_POP_1: cover ((&e5_pop_q) && e5_pop);
            CASC_RD_POP_2_ON_OFF_ON: cover (e5_pop_q[1] && e5_off_q[0] && e5_pop);
            CASC_RD_POP_2_OFF_ON_OFF: cover (e5_off_q[1] && e5_pop_q[0] && e5_off);
            CASC_RD_POP_3_E5: cover (arrive_e5_q && (prev_step_q ? take_word[6] : take_word[5]));
            CASC_RD_POP_3_E6: cover (arrive_e6_q && (prev_step_q ? take_word[7] : take_word[6]));
            CASC_RD_POP_3_E7: cover (arrive_e7_q && take_word[7]);
            CASC_RD_STALL_1_BEFORE: cover (prev_step_q && wb && !disabled_q[7]);
            CASC_RD_STALL_1_AT: cover (prev_step_q && stall_scd_o && used_q == 0 && push);
            CASC_RD_STALL_1_AFTER: cover (!prev_step_q && e7_stall_q && stall_scd_o &&
                used_q == 0 && push);
            CASC_RD_WB_1_MOV: cover (wb && !disabled_q[7] && !high_q[7] && !lo_q[7] && vwr_o.data[0]);
            CASC_RD_WB_1_LO: cover (wb && !disabled_q[7] && lo_q[7] && vwr_o.data[0]);
            CASC_RD_WB_1_HI: cover (wb && !disabled_q[7] && high_q[7] && vwr_o.data[512]);
            CASC_RD_WB_2: cover (wb && disabled_q[7] && vwr_o.data == '0);
            CASC_RATE_1: cover (steady_q == 15 && used_q == 1 && push && pop && pipe_i.step);

            CASC_WR_1: cover (prev_step_q && tx);
            CASC_WR_2: cover (tx_wait_q >= 2 && tx);
            CASC_WR_3: cover (prev_sent_now_q && !prev_step_q && sent_q && write_q &&
                stall_scd_o && !pipe_i.step && !(|link_valid[3:2]));
            CASC_TX_SEL_1_S: cover (transfer[2]);
            CASC_TX_SEL_1_E: cover (transfer[3]);
            CASC_WR_STALL_1: cover (stall_scd_o && stall_mcd_o);
            CASC_WR_OFF_1: cover (write_pending && !mcd_en_i && !tx_ready &&
                !stall_mcd_o && !(|link_valid[3:2]));

            CASC_QUIESCE_1_READ: cover (q_start && stall_scd_o && used_q == 0);
            CASC_QUIESCE_1_WRITE: cover (q_start && prev_blocked_write_q && offer && !tx_ready);
            CASC_QUIESCE_2: cover (retained_q && soft_done_q && !quiesce_i && tag_q[7] &&
                wb && observed_bit && tracked_bit_q);
            CASC_IDLE_1: cover (cascade_packet_present_q && pkt_q == 0 &&
                idle_o && !pipe_i.iss && prev_step_q);
            CASC_IDLE_2: cover (prev_quiesce_q && quiesce_i && read_pending && idle_o);
            CASC_IDLE_3: cover (q_start && prev_off_q && !prev_step_q && write_q && sent_q &&
                !mcd_en_i && idle_o);

            PIPE_STEP_1_SINGLE: cover (full_hold_q == 1 && pipe_i.step && (&pkt_q));
            PIPE_STEP_1_MULTI: cover (full_hold_q >= 2 && pipe_i.step && (&pkt_q));
            PIPE_STEP_2: cover ((&advance_q) && pipe_i.step);
            PIPE_STEP_3: cover (pipe_i.step &&
                ({issue_steps_q, pipe_i.iss} == 4'b1010 || {issue_steps_q, pipe_i.iss} == 4'b0101));
            PIPE_SEQ_1: cover (pipe_i.iss && seen_issue_q && last_seq_q == 15 && pipe_i.seq == 0);
            PIPE_SEQ_2: cover (gap_issue_q && pipe_i.iss && pipe_i.seq == last_seq_q + 4'd1);
            PIPE_SEQ_3: cover (core_only_q && pipe_i.iss && pipe_i.seq == 0);
            PIPE_CTL_1_HOLD: cover (d_unissued_q && !pipe_i.iss && !pipe_i.step &&
                d_ctl_q != {scd_i, mcd_i} && (|pkt_q));
            PIPE_CTL_1_DRAIN: cover (d_unissued_q && !pipe_i.iss && pipe_i.step &&
                d_ctl_q != {scd_i, mcd_i} && (|pkt_q));
            PIPE_EMPTY_1: cover (empty_run_q >= 11 && pipe_i.step && !pipe_i.iss && pkt_q == 0);
            PIPE_EMPTY_2_READ: cover (read_issues_q == 2'b10 && issue_steps_q[0] == 0 && issue_read);
            PIPE_EMPTY_2_WRITE: cover (write_issues_q == 2'b10 && issue_steps_q[0] == 0 && issue_write);
            PIPE_WB_1_SINGLE: cover (wb_hold_q == 1 && wb && pipe_i.step);
            PIPE_WB_1_MULTI: cover (wb_hold_q >= 2 && wb && pipe_i.step);
            PIPE_OPND_HOLD_1_WRITE: cover (operand_hold_q >= 1 && offer && data_uniform &&
                mcd_bit == mcd_prev_bit_q && !pipe_i.step);
            PIPE_OPND_HOLD_1_READ: cover (e5_hold_q >= 1 && read_q[5] && !pipe_i.step &&
                scd_en_i == prev_scd_en_q);

            PIPE_ONCE_1_WRITE: cover (tx_sent_hold_q >= 3 && write_q && sent_q &&
                !(|link_valid[3:2]) && pipe_i.step);
            PIPE_ONCE_1_READ: cover (wb_hold_q >= 2 && wb && !disabled_q[7] && pipe_i.step);
            PIPE_ONCE_2_WRITE: cover (tx && pipe_i.step);
            PIPE_ONCE_2_READ: cover (pop && pipe_i.step);
            PIPE_ONCE_3: cover (sent_q && !pipe_i.step && ready_during_hold_q == 2'b10 &&
                tx_ready && !(|link_valid[3:2]));
            PIPE_NO_SPEC_1_READ: cover (d_read_wait_q >= 7 && !pipe_i.iss && scd_i.valid &&
                d_ctl_q[13:1] == scd_i && decoded_read(scd_i) &&
                !(|casc_pkt_q) && !vwr_o.we && idle_o);
            PIPE_NO_SPEC_1_WRITE: cover (d_write_wait_q >= 7 && !pipe_i.iss && mcd_i &&
                !(|casc_pkt_q) && !(|link_valid[3:2]) && idle_o);
            PIPE_STALL_1_READ: cover (stall_scd_o && !stall_mcd_o && !pipe_i.step);
            PIPE_STALL_1_WRITE: cover (!stall_scd_o && stall_mcd_o && !pipe_i.step);
            PIPE_STALL_2_READ: cover (e7_stall_q && !stall_scd_o && pipe_i.step);
            PIPE_STALL_2_WRITE: cover (mcd_stall_q && !stall_mcd_o && pipe_i.step);
            PIPE_IDLE_1_READ: cover (!prev_idle_q && idle_o && !prev_quiesce_q &&
                wb && !disabled_q[7] && !write_q);
            PIPE_IDLE_1_WRITE: cover (prev_sent_now_q && sent_q && idle_o && !read_pending);
            PIPE_IDLE_2: cover (packet_present_q && pkt_q == 0 && idle_o && !pipe_i.iss && prev_step_q);

            PIPE_QUIESCE_1_E1: cover (q_start && read_q[1]);
            PIPE_QUIESCE_1_E2: cover (q_start && read_q[2]);
            PIPE_QUIESCE_1_E3: cover (q_start && read_q[3]);
            PIPE_QUIESCE_1_E4: cover (q_start && read_q[4]);
            PIPE_QUIESCE_1_E5_WAIT: cover (q_start && need_word[5] && !take_word[5]);
            PIPE_QUIESCE_1_E6_WAIT: cover (q_start && need_word[6] && !take_word[6]);
            PIPE_QUIESCE_1_E7_WAIT: cover (q_start && need_word[7] && !take_word[7]);
            PIPE_QUIESCE_1_E5_DONE: cover (q_start && read_q[5] && complete_q[5] && !disabled_q[5]);
            PIPE_QUIESCE_1_E6_DONE: cover (q_start && read_q[6] && complete_q[6] && !disabled_q[6]);
            PIPE_QUIESCE_1_E7_DONE: cover (q_start && wb && !disabled_q[7]);
            PIPE_QUIESCE_1_RX_ACCEPT: cover (q_start && push);
            PIPE_QUIESCE_1_TX_NEW: cover (q_start && offer && prev_step_q);
            PIPE_QUIESCE_1_TX_WAIT: cover (q_start && offer && prev_blocked_write_q && !tx_ready);
            PIPE_QUIESCE_1_TX_DONE: cover (q_start && write_q && sent_q && mcd_en_i);
            PIPE_QUIESCE_2: cover (quiesce_i && q_write_wait_q >= 8 && tx);
            PIPE_QUIESCE_3_READ: cover (soft_done_q && !quiesce_i && wb && !disabled_q[7]);
            PIPE_QUIESCE_3_WRITE: cover (soft_done_q && !quiesce_i && tx);

            PIPE_ENV_STEP_1_SINGLE: cover (advance_q[1:0] == 2'b10 && pipe_i.step &&
                !stalled_q && !quiesce_i);
            PIPE_ENV_STEP_1_MULTI: cover (advance_q == 3'b100 && pipe_i.step && !stalled_q && !quiesce_i);
            PIPE_ENV_STEP_2: cover (stall_run_q >= 2 && pipe_i.step);
            PIPE_ENV_CTL_1_NONE: cover (pipe_i.iss && !scd_i.valid && !mcd_i);
            PIPE_ENV_CTL_1_X: cover (issue_read && !scd_i.zlo && !scd_i.zhi && scd_i.dst.file == CT_VF_X);
            PIPE_ENV_CTL_1_BML: cover (issue_read && !scd_i.zlo && !scd_i.zhi &&
                scd_i.dst.file == CT_VF_CM && scd_i.dst.mask == 4'b0011);
            PIPE_ENV_CTL_1_BMH: cover (issue_read && !scd_i.zlo && !scd_i.zhi &&
                scd_i.dst.file == CT_VF_CM && scd_i.dst.mask == 4'b1100);
            PIPE_ENV_CTL_1_LO: cover (issue_read && scd_i.zhi);
            PIPE_ENV_CTL_1_HI: cover (issue_read && scd_i.zlo);
            PIPE_ENV_CTL_1_WRITE: cover (issue_write && !scd_i.valid);
            PIPE_ENV_CTL_1_BOTH: cover (issue_write && issue_read);
            PIPE_ENV_OPND_1_SINGLE: cover (after_operand_advance_q && old_operand_run_q == 1 &&
                offer && data_uniform && mcd_bit != mcd_prev_bit_q);
            PIPE_ENV_OPND_1_MULTI: cover (after_operand_advance_q && old_operand_run_q >= 2 &&
                offer && data_uniform && mcd_bit != mcd_prev_bit_q);
            PIPE_ENV_OPND_1_E5_SINGLE: cover (e5_after_advance_q && read_q[5] && old_e5_hold_q == 1 &&
                scd_en_i != prev_scd_en_q);
            PIPE_ENV_OPND_1_E5_MULTI: cover (e5_after_advance_q && read_q[5] && old_e5_hold_q >= 2 &&
                scd_en_i != prev_scd_en_q);
            PIPE_ENV_QUIESCE_1_FOUR: cover (!quiesce_i && soft_episode_q && soft_reset_run_q == 4);
            PIPE_ENV_QUIESCE_1_MORE: cover (!quiesce_i && soft_episode_q && soft_reset_run_q >= 5);

            HS_HOLD_1_N_ONE: cover (blocked_q[0] == 1 && transfer[0]);
            HS_HOLD_1_N_MULTI: cover (blocked_q[0] >= 2 && transfer[0]);
            HS_HOLD_1_W_ONE: cover (blocked_q[1] == 1 && transfer[1]);
            HS_HOLD_1_W_MULTI: cover (blocked_q[1] >= 2 && transfer[1]);
            HS_HOLD_1_S_ONE: cover (blocked_q[2] == 1 && transfer[2]);
            HS_HOLD_1_S_MULTI: cover (blocked_q[2] >= 2 && transfer[2]);
            HS_HOLD_1_E_ONE: cover (blocked_q[3] == 1 && transfer[3]);
            HS_HOLD_1_E_MULTI: cover (blocked_q[3] >= 2 && transfer[3]);
            HS_HOLD_2_N: cover (blocked_q[0] >= 1 && link_valid[0] && !link_ready[0]);
            HS_HOLD_2_W: cover (blocked_q[1] >= 1 && link_valid[1] && !link_ready[1]);
            HS_HOLD_2_S: cover (blocked_q[2] >= 1 && link_valid[2] && !link_ready[2]);
            HS_HOLD_2_E: cover (blocked_q[3] >= 1 && link_valid[3] && !link_ready[3]);
            HS_NO_WAIT_1_N: cover (low_ready_q[0] >= 7 && !valid_prev_q[0] && link_valid[0] && !link_ready[0]);
            HS_NO_WAIT_1_W: cover (low_ready_q[1] >= 7 && !valid_prev_q[1] && link_valid[1] && !link_ready[1]);
            HS_NO_WAIT_1_S: cover (low_ready_q[2] >= 7 && !valid_prev_q[2] && link_valid[2] && !link_ready[2]);
            HS_NO_WAIT_1_E: cover (low_ready_q[3] >= 7 && !valid_prev_q[3] && link_valid[3] && !link_ready[3]);
            HS_ORDER_1_N: cover (transfer_run_q[0] != 0 && transfer[0]);
            HS_ORDER_1_W: cover (transfer_run_q[1] != 0 && transfer[1]);
            HS_ORDER_1_S: cover (transfer_run_q[2] != 0 && transfer[2]);
            HS_ORDER_1_E: cover (transfer_run_q[3] != 0 && transfer[3]);
            HS_ORDER_2_N: cover (valid_gap_q[0] && ready_gap_q[0] && transfer[0]);
            HS_ORDER_2_W: cover (valid_gap_q[1] && ready_gap_q[1] && transfer[1]);
            HS_ORDER_2_S: cover (valid_gap_q[2] && ready_gap_q[2] && transfer[2]);
            HS_ORDER_2_E: cover (valid_gap_q[3] && ready_gap_q[3] && transfer[3]);
        end
    end

    always @(posedge clk) begin
        old_operand_run_q <= operand_hold_q;
        old_e5_hold_q <= e5_hold_q;
        if (!live)
            retained_after_disabled_q <= 1'b0;
        else if (e5_first && !scd_en_i && queued_q && !pop)
            retained_after_disabled_q <= 1'b1;
        else if (!queued_q && !(|tag_q))
            retained_after_disabled_q <= 1'b0;
    end
`endif

    // NOT_COVERED PIPE_ISS_1: D packet presence is not an input.
    // NOT_COVERED PIPE_ISS_2: The pre-stall D issue eligibility is not an input.
    // NOT_COVERED PIPE_RBW_1: This interface has no register-file operand read.
    // NOT_COVERED PIPE_RBW_2: This interface has no register-file operand read.
    // NOT_COVERED PIPE_YOUNGEST_1: Other writers and the register-file winner are outside this interface.
    // NOT_COVERED CFG_ACK_2: The only access latency is one cycle.
    // NOT_COVERED CFG_ACK_3: The first cycle after acceptance already presents ack, including on reset.
    // NOT_COVERED CFG_RAZ_WI_1: The only aligned address in range is implemented.

endmodule

bind ct_casc_if ct_casc_if_checks #(.CASC_FIFO_DEPTH(CASC_FIFO_DEPTH)) checks (.*);
/* verilator lint_on UNUSEDSIGNAL */
