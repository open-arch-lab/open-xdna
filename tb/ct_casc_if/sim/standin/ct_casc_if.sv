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

    localparam int CountWidth = $clog2(CASC_FIFO_DEPTH + 1);
    localparam int PtrWidth = $clog2(CASC_FIFO_DEPTH);
    localparam logic [19:0] ControlAddr = 20'(ct_casc_if_pkg::ACCUMULATOR_CONTROL_OFFSET);

`ifdef CT_CASC_IF_FAULT_BANK
    int fault;
    initial begin
        fault = 0;
        void'($value$plusargs("fault=%d", fault));
    end
`else
    localparam int fault = 0;
`endif

    logic [1:0] direction_q;
    logic rx_started_q;
    logic [CASC_FIFO_DEPTH-1:0][511:0] fifo_q;
    logic [PtrWidth-1:0] head_q, tail_q;
    logic [CountWidth-1:0] count_q;
    logic push, pop;
    logic [511:0] rx_data, fifo_front;

    ct_scd_ctl_t read_q [1:7];
    logic [7:5] complete_q, complete_d, take;
    logic [7:5][511:0] result_q, result_d;
    logic tx_pending_q, quiesce_q;
    logic tx_valid, tx_ready, tx_offer;
    logic read_pending;
    logic can_pop, zero_read;
    logic early_room, rate_bubble;
    logic prior_hold_q, prior_block_q, prior_ready_q, prior_quiesce_q;
    logic [3:0] prior_seq_q;
    logic reserved_q;
    logic [511:0] tx_data;

    assign early_room = fault == 1 && pop;
    assign rate_bubble = count_q == 1 && read_q[7].valid &&
                         ((fault == 16 && read_q[5].valid && read_q[6].valid && scd_en_i) ||
                          (fault == 39 && !complete_q[7]));
    assign casc_n_ready_o = rx_started_q && !direction_q[0]
                            && (count_q < CountWidth'(CASC_FIFO_DEPTH) || early_room) && !rate_bubble;
    assign casc_w_ready_o = rx_started_q && direction_q[0]
                            && (count_q < CountWidth'(CASC_FIFO_DEPTH) || early_room) && !rate_bubble;
    assign push = (casc_n_ready_o && casc_n_valid_i) || (casc_w_ready_o && casc_w_valid_i);
    assign rx_data = direction_q[0] ? casc_w_data_i : casc_n_data_i;
    assign fifo_front = fifo_q[head_q ^ PtrWidth'(fault == 31 && count_q == CountWidth'(CASC_FIFO_DEPTH))];

    assign tx_valid = tx_pending_q && mcd_en_i;
    assign tx_ready = direction_q[1] ? casc_e_ready_i : casc_s_ready_i;
    // Selected modifiers exercise independent checks on data, selection and valid timing.
    assign tx_offer = (tx_valid && !(fault == 28 && quiesce_q)
                                && !(fault == 30 && !prior_ready_q)) ||
                      (fault == 24 && !pipe_i.iss && !pipe_i.step && mcd_i && scd_i.valid);
    assign casc_s_valid_o = tx_offer && (!direction_q[1] || fault == 8);
    assign casc_e_valid_o = tx_offer && (direction_q[1] || fault == 8);
    assign tx_data = data_i ^ 512'((fault == 7 && direction_q[1] && push) ||
                                   (fault == 22 && prior_hold_q && tx_valid) ||
                                   (fault == 29 && prior_block_q && tx_valid));
    assign casc_s_data_o = direction_q[1] ? ~tx_data : tx_data;
    assign casc_e_data_o = direction_q[1] ? tx_data : ~tx_data;
    assign stall_mcd_o = tx_valid && (!tx_ready || (fault == 25 && prior_block_q))
                         && !(fault == 9 && stall_scd_o);
    assign stall_scd_o = read_q[7].valid && !complete_q[7] && !(fault == 5 && take[7]);

    always_comb begin
        read_pending = 1'b0;
        for (int stage = 1; stage <= 4; stage++)
            read_pending |= read_q[stage].valid;
        for (int stage = 5; stage <= 7; stage++)
            read_pending |= read_q[stage].valid && !complete_q[stage];
        idle_o = !tx_pending_q && (!read_pending || quiesce_q);
        if (fault == 13 && tx_pending_q && !mcd_en_i && quiesce_i)
            idle_o = 1'b1;
        if (fault == 26 && read_q[7].valid && complete_q[7])
            idle_o = 1'b0;

        vwr_o = '1;
        vwr_o.we = read_q[7].valid;
        if (read_q[7].valid) begin
            vwr_o.byp = 1'b0;
            vwr_o.stg = 4'd7;
            vwr_o.sel = read_q[7].dst;
            if (complete_q[7])
                vwr_o.data = read_q[7].zlo && fault != 6 ? {result_q[7], 512'b0} : {512'b0, result_q[7]};
        end
    end

    assign can_pop = (!quiesce_q || (fault == 12 && !prior_quiesce_q)) && count_q != 0;
    always_comb begin
        take[7] = can_pop && read_q[7].valid && !complete_q[7] &&
                  !(fault == 4 && read_q[6].valid && !complete_q[6]);
        take[6] = can_pop && !take[7] && read_q[6].valid && !complete_q[6];
        take[5] = can_pop && !take[7] && !take[6]
                  && read_q[5].valid && !complete_q[5] && scd_en_i;
    end
    assign zero_read = read_q[5].valid && !complete_q[5] && !scd_en_i;
    assign complete_d = complete_q | take | {2'b00, zero_read};
    assign pop = rst_n && (|take);
    wire tile_interrupt = !tile_rst_n && quiesce_q && quiesce_i;
    wire keep_e7 = tile_interrupt && ((fault == 36 && !complete_q[7]) ||
                                     (fault == 37 && complete_q[7]));
    wire keep_tx = tile_interrupt && fault == 38 && !tx_ready;

    for (genvar stage = 5; stage <= 7; stage++) begin : gen_result
        assign result_d[stage] = take[stage] ? fifo_front
                                 : (stage == 5 && zero_read) ? 512'(fault == 3 && count_q != 0)
                                   : result_q[stage];
    end

    always_ff @(posedge clk) begin
        prior_ready_q <= tx_ready;
        prior_hold_q <= rst_n && !pipe_i.step;
        prior_block_q <= rst_n && tx_valid && !tx_ready;
        prior_quiesce_q <= quiesce_q;
        if (!rst_n) begin
            foreach (read_q[stage])
                if ((fault != 14 || stage != 4) && (stage != 7 || !keep_e7))
                    read_q[stage] <= '0;
            complete_q <= '0;
            if ((fault != 27 || !tile_rst_n || tx_ready) && !keep_tx)
                tx_pending_q <= 1'b0;
            quiesce_q <= 1'b0;
            prior_seq_q <= '0;
        end else begin
            quiesce_q <= quiesce_i;
            if (pipe_i.step || (fault == 17 && read_q[7].valid && complete_q[7])) begin
                if (fault != 21 || pipe_i.iss || !read_q[1].valid)
                    read_q[1] <= (pipe_i.iss || (fault == 20 && scd_i.valid && scd_i.zlo)) ? scd_i : '0;
                for (int stage = 2; stage <= 7; stage++)
                    read_q[stage] <= read_q[stage-1];
                complete_q <= {complete_d[6:5], 1'b0};
                result_q[6] <= result_d[5];
                result_q[7] <= result_d[6];
                tx_pending_q <= pipe_i.iss && mcd_i &&
                                !(fault == 18 && scd_i.valid) &&
                                !(fault == 19 && prior_seq_q == 15 && pipe_i.seq == 0);
                if (pipe_i.iss)
                    prior_seq_q <= pipe_i.seq;
            end else begin
                complete_q <= complete_d;
                result_q <= result_d;
                if ((!mcd_en_i && !(fault == 10 && !tx_ready)) ||
                    (tx_ready && !(fault == 23 && mcd_en_i)))
                    tx_pending_q <= 1'b0;
            end
        end
    end

    always_ff @(posedge clk) begin
        if (!tile_rst_n) begin
            direction_q <= '0;
            rx_started_q <= 1'b0;
            head_q <= '0;
            tail_q <= '0;
            count_q <= '0;
            cfg_ack_o <= 1'b0;
            cfg_rdata_o <= '0;
            reserved_q <= 1'b0;
        end else begin
            rx_started_q <= 1'b1;
            unique case ({push, pop})
                2'b10: count_q <= count_q + 1'b1;
                2'b01: count_q <= count_q - 1'b1;
                default: ;
            endcase
            if (fault == 15 && !rst_n && count_q == CountWidth'(CASC_FIFO_DEPTH))
                count_q <= 0;
            if (push) begin
                fifo_q[tail_q] <= rx_data ^ 512'(fault == 2 && pop);
                tail_q <= tail_q + 1'b1;
            end
            if (pop)
                head_q <= head_q + 1'b1;

            cfg_ack_o <= cfg_req_i && (!cfg_ack_o || (fault == 33 && cfg_we_i && direction_q != 0))
                         && !(fault == 32 && !cfg_we_i && direction_q != 0)
                         && !(fault == 40 && !rst_n && pipe_i.iss);
            cfg_rdata_o <= '0;
            if (cfg_req_i && !cfg_ack_o && cfg_addr_i == ControlAddr) begin
                if (cfg_we_i) begin
                    direction_q <= cfg_wdata_i[1:0];
                    reserved_q <= &cfg_wdata_i[31:2];
                    if (fault == 34 && direction_q != 0)
                        cfg_rdata_o <= {30'b0, direction_q};
                end else begin
                    cfg_rdata_o <= {29'b0, (fault == 35 && reserved_q), direction_q};
                    if (fault == 11 && direction_q == 3)
                        cfg_rdata_o[0] <= 1'b0;
                end
            end
        end
    end
endmodule
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
