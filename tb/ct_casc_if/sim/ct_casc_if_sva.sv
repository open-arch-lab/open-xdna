// Assertions on the ports. The macros are described in tb/lib/sim/oxd_sva_pkg.sv.
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
module ct_casc_if_sva import ct_pkg::*; #(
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
    input logic [31:0] cfg_rdata_o,
    input logic ready_source_bad,
    input logic valid_source_bad
);
    localparam logic [19:0] ControlAddr = 20'(ct_casc_if_pkg::ACCUMULATOR_CONTROL_OFFSET);
    bit failed = 1'b0;
    bit reset_seen, defined, cascade_defined;
    initial begin
        reset_seen = 1'b0;
        defined = 1'b0;
        cascade_defined = 1'b0;
    end

    logic ack_due, read_ack;
    logic [1:0] direction, read_direction;
    logic [52:0] cfg_fields;
    wire cfg_accept = tile_rst_n && cfg_req_i && !ack_due;
    wire cfg_write = cfg_accept && cfg_we_i && cfg_addr_i == ControlAddr;
    wire bad_cfg_addr = tile_rst_n && cfg_req_i && cfg_addr_i != ControlAddr;
    wire bad_cfg_hold = tile_rst_n && ack_due &&
                        {cfg_req_i, cfg_we_i, cfg_addr_i, cfg_wdata_i} != {1'b1, cfg_fields};

    // Alternate acceptance and response beats using only the request history.
    always @(posedge clk) begin
        ack_due <= cfg_accept;
        read_ack <= cfg_accept && !cfg_we_i && cfg_addr_i == ControlAddr;
        if (!tile_rst_n)
            direction <= 2'b00;
        else if (cfg_write)
            direction <= cfg_wdata_i[1:0];
        if (cfg_accept) begin
            read_direction <= direction;
            cfg_fields <= {cfg_we_i, cfg_addr_i, cfg_wdata_i};
        end
    end

    logic [6:0] issued_read, owed_read;
    logic [2:0] eligible, retirement;
    logic [3:0] next_seq, write_seq;
    logic new_write, e1_operand, write_owed, warm_rx, quiet;
    logic [511:0] first_operand;
    logic [1:0] words;
    wire selected_valid = direction[0] ? casc_w_valid_i : casc_n_valid_i;
    wire selected_ready = direction[1] ? casc_e_ready_i : casc_s_ready_i;
    wire receive_space = warm_rx && int'(words) < CASC_FIFO_DEPTH;
    wire incoming = receive_space && selected_valid;
    wire tx = write_owed && mcd_en_i;
    wire output_valid = casc_s_valid_o || casc_e_valid_o;
    wire [511:0] output_data = direction[1] ? casc_e_data_o : casc_s_data_o;
    wire expected_idle = !write_owed && (quiet || owed_read == 0);
    wire expected_wr_stall = tx && !selected_ready;
    wire expected_rd_stall = owed_read[6];

    // Count credits from offered words and cancel one request per credit.
    // No DUT output feeds the credit or request history.
    assign eligible = owed_read[6:4] & {2'b11, scd_en_i};
    always_comb begin
        retirement = '0;
        if (words != 0 && !quiet) begin
            casez (eligible)
                3'b1??: retirement = 3'b100;
                3'b01?: retirement = 3'b010;
                3'b001: retirement = 3'b001;
                default: ;
            endcase
        end
    end
    wire [6:0] owed_after = owed_read & ~{retirement | {2'b00, !scd_en_i}, 4'b0000};
    wire consumed = rst_n && (|retirement);
    wire rate_read = !quiesce_i && !quiet && eligible[0] && words != 0 &&
                     !expected_rd_stall && !expected_wr_stall;
    wire rate_refill = words == 1 && selected_valid && (|retirement);

    always @(posedge clk) begin
        warm_rx <= tile_rst_n;
        if (!tile_rst_n)
            words <= '0;
        else
            words <= words + 2'(incoming) - 2'(consumed);

        if (!rst_n) begin
            next_seq <= '0;
            issued_read <= '0;
            owed_read <= '0;
            e1_operand <= 1'b0;
            write_owed <= 1'b0;
            new_write <= 1'b0;
            quiet <= 1'b0;
        end else begin
            if (pipe_i.iss)
                next_seq <= next_seq + 1'b1;
            quiet <= quiesce_i;
            new_write <= pipe_i.step && pipe_i.iss && mcd_i;
            if (pipe_i.step) begin
                issued_read <= {issued_read[5:0], pipe_i.iss && scd_i.valid};
                owed_read <= {owed_after[5:0], pipe_i.iss && scd_i.valid};
                e1_operand <= pipe_i.iss && mcd_i;
                write_owed <= pipe_i.iss && mcd_i;
                write_seq <= pipe_i.seq;
            end else begin
                owed_read <= owed_after;
                write_owed <= write_owed && mcd_en_i && !selected_ready;
            end
        end
        if (new_write)
            first_operand <= data_i;
    end

    logic [2:0] reset_beats;
    logic prior_quiesce, prior_idle, held_stage, prior_scd_en, prior_mcd_en;
    logic prior_blocked_n, prior_blocked_w, prior_blocked_tx;
    logic [511:0] prior_n_data, prior_w_data, prior_operand;
    wire bad_rst = (!tile_rst_n && rst_n) || (!reset_seen && !rst_n && tile_rst_n);
    wire bad_dir = cfg_write && cfg_wdata_i[1:0] != direction &&
                   (write_owed || (cfg_wdata_i[0] != direction[0] && selected_valid));
    wire bad_step = rst_n && ((pipe_i.step && (quiesce_i || expected_wr_stall || expected_rd_stall)) ||
                             (pipe_i.iss && (!pipe_i.step || pipe_i.seq != next_seq)));

    function automatic logic decoded_scd(input ct_scd_ctl_t ctl);
        if (!ctl.valid)
            return 1'b1;
        case (ctl.dst.file)
            CT_VF_X:
                return !ctl.zlo && !ctl.zhi && ctl.dst.idx < 12 && ctl.dst.mask == 4'h3;
            CT_VF_CM:
                return ctl.dst.idx < 9 && ((ctl.zlo ^ ctl.zhi) ? ctl.dst.mask == 4'hf :
                       !ctl.zlo && (ctl.dst.mask == 4'h3 || ctl.dst.mask == 4'hc));
            default: return 1'b0;
        endcase
    endfunction

    wire bad_ctl = rst_n && pipe_i.iss && !decoded_scd(scd_i);
    wire held_core = rst_n && held_stage;
    wire bad_opnd = held_core && (scd_en_i != prior_scd_en ||
                   (e1_operand && {data_i, mcd_en_i} != {prior_operand, prior_mcd_en}));
    wire bad_quiesce = (prior_quiesce && !quiesce_i && (reset_beats < 4 || !rst_n)) ||
                       (quiesce_i && !rst_n && tile_rst_n && reset_beats == 0 && !prior_idle);
    wire bad_rx_hold = tile_rst_n &&
                       ((prior_blocked_n && (!casc_n_valid_i || casc_n_data_i != prior_n_data)) ||
                        (prior_blocked_w && (!casc_w_valid_i || casc_w_data_i != prior_w_data)));

    always @(posedge clk) begin
        reset_seen <= reset_seen || !rst_n || !tile_rst_n;
        prior_quiesce <= quiesce_i;
        prior_idle <= expected_idle;
        held_stage <= rst_n && !pipe_i.step;
        prior_scd_en <= scd_en_i;
        prior_mcd_en <= mcd_en_i;
        prior_operand <= data_i;
        prior_blocked_n <= tile_rst_n && casc_n_valid_i && !(receive_space && !direction[0]);
        prior_blocked_w <= tile_rst_n && casc_w_valid_i && !(receive_space && direction[0]);
        prior_blocked_tx <= rst_n && tx && !selected_ready;
        prior_n_data <= casc_n_data_i;
        prior_w_data <= casc_w_data_i;
        if (!quiesce_i)
            reset_beats <= 0;
        else if (!rst_n && reset_beats < 4)
            reset_beats <= reset_beats + 1'b1;
    end

    wire bad_ready = tile_rst_n && ready_source_bad;
    wire bad_valid = tile_rst_n && valid_source_bad;
    wire all_undefined = bad_rst || bad_step || bad_ctl || bad_opnd || bad_quiesce ||
                         bad_rx_hold || bad_cfg_hold || bad_cfg_addr ||
                         bad_ready || bad_valid;
    always @(posedge clk) begin
        if (!tile_rst_n && !rst_n) begin
            defined <= 1'b1;
            cascade_defined <= 1'b1;
        end else if (defined) begin
            if (bad_cfg_hold || bad_cfg_addr || bad_rst ||
                (cascade_defined && all_undefined))
                defined <= 1'b0;
            if (cascade_defined && (all_undefined || bad_dir))
                cascade_defined <= 1'b0;
        end
    end

    // The first reset must be checked even while the outputs are undefined.
    int hits_CASC_ENV_RST, violations_CASC_ENV_RST;
    initial begin
        hits_CASC_ENV_RST = 0;
        violations_CASC_ENV_RST = 0;
    end
    always @(posedge clk) begin
        if (!rst_n || !tile_rst_n)
            hits_CASC_ENV_RST <= hits_CASC_ENV_RST + 1;
        CASC_ENV_RST: assert (!bad_rst) else begin
            $display("SVA ERROR CASC_ENV_RST");
            violations_CASC_ENV_RST <= violations_CASC_ENV_RST + 1;
        end
    end

    `OXD_ENV(CASC_ENV_READY, cascade_defined && tile_rst_n, !bad_ready)
    `OXD_ENV(CASC_ENV_DIR, cascade_defined && cfg_write, !bad_dir)
    `OXD_ENV(PIPE_ENV_STEP, cascade_defined && rst_n, !bad_step)
    `OXD_ENV(PIPE_ENV_CTL, cascade_defined && rst_n && pipe_i.iss, !bad_ctl)
    `OXD_ENV(PIPE_ENV_OPND, cascade_defined && held_core, !bad_opnd)
    `OXD_ENV(PIPE_ENV_QUIESCE, cascade_defined && (quiesce_i || prior_quiesce), !bad_quiesce)
    `OXD_ENV(HS_HOLD, cascade_defined && tile_rst_n, !bad_rx_hold)
    `OXD_ENV(HS_NO_WAIT, cascade_defined && tile_rst_n, !bad_valid)
    `OXD_ENV(CFG_ENV_HOLD, tile_rst_n && ack_due, !bad_cfg_hold)
    `OXD_ENV(CFG_ENV_ADDR, tile_rst_n && cfg_req_i, !bad_cfg_addr)

    `OXD_ASSERT(CASC_TX_SEL, cascade_defined && !bad_opnd,
                direction[1] ? !casc_s_valid_o : !casc_e_valid_o)
    `OXD_ASSERT(CASC_RATE, cascade_defined && rst_n && tile_rst_n && (rate_read || rate_refill),
                (!rate_read || !stall_scd_o) &&
                (!rate_refill || (direction[0] ? casc_w_ready_o : casc_n_ready_o)))
    `OXD_ASSERT(PIPE_ISS, cascade_defined && (new_write || issued_read[6]),
                (bad_opnd || !new_write || !mcd_en_i || output_valid) && vwr_o.we == issued_read[6])
    `OXD_ASSERT(PIPE_SEQ, cascade_defined && !bad_opnd && new_write && mcd_en_i && write_seq == 0,
                output_valid)
    `OXD_ASSERT(PIPE_OPND_HOLD, cascade_defined && held_core && tx && !bad_opnd,
                output_data == first_operand)
    `OXD_ASSERT(PIPE_NO_SPEC, cascade_defined && (!tx || !issued_read[6]),
                (bad_opnd || tx || !output_valid) && (issued_read[6] || !vwr_o.we))
    `OXD_ASSERT(PIPE_STALL, cascade_defined,
                stall_scd_o == expected_rd_stall &&
                (bad_opnd || ready_source_bad || stall_mcd_o == expected_wr_stall))
    `OXD_ASSERT(PIPE_IDLE, cascade_defined, idle_o == expected_idle)
    `OXD_ASSERT(HS_HOLD_TX, cascade_defined && held_core && prior_blocked_tx && !bad_opnd,
                (direction[1] ? casc_e_valid_o : casc_s_valid_o) && output_data == prior_operand)
    `OXD_ASSERT(HS_NO_WAIT_TX, cascade_defined && tx && !selected_ready && !bad_opnd,
                direction[1] ? casc_e_valid_o : casc_s_valid_o)
    `OXD_ASSERT(CFG_ACK, 1'b1, cfg_ack_o == ack_due)
    `OXD_ASSERT(CFG_RDATA, 1'b1, cfg_rdata_o == (read_ack ? {30'b0, read_direction} : 32'b0))
endmodule

bind ct_casc_if ct_casc_if_sva #(.CASC_FIFO_DEPTH(CASC_FIFO_DEPTH)) sva (
    .ready_source_bad($root.ct_casc_if_tb.ready_source_bad),
    .valid_source_bad($root.ct_casc_if_tb.valid_source_bad),
    .*
);
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
