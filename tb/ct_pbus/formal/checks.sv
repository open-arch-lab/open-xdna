/* verilator lint_off IMPORTSTAR */
import ct_pkg::*;
/* verilator lint_on IMPORTSTAR */

module ct_pbus_checks (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_tm_ctl_t ctl_i,
    input logic [19:0] addr_a_i,
    input logic [19:0] addr_s_i,
    input logic [31:0] data_i,
    input logic en_i,
    input logic quiesce_i,
    input logic bus_ack_i,
    input logic [31:0] bus_rdata_i,
    input logic bus_req_o,
    input logic bus_we_o,
    input logic [19:0] bus_addr_o,
    input logic [31:0] bus_wdata_o,
    input ct_swr_t wr_o,
    input logic stall_o,
    input logic idle_o
);
    logic defined;
    logic prev_rst_q;
    logic prev_step_q;
    logic prev_quiesce_q;
    logic prev_bus_req_q;
    logic prev_bus_ack_q;
    logic prev_bus_we_q;
    logic [19:0] prev_bus_addr_q;
    logic [31:0] prev_bus_wdata_q;
    logic prev_ref_req_q;
    logic prev_ref_idle_q;
    logic [2:0] quiesce_reset_count_q;
    logic quiesce_seen_q;
    logic prev_idle_q;
    logic [19:0] addr_a_prev_q;
    logic [19:0] addr_s_prev_q;
    logic [31:0] data_prev_q;
    oxd_formal_reset_history reset_history (.clk(clk), .rst_n(rst_n), .defined_o(defined));

    typedef struct packed {
        logic valid;
        logic ld;
        logic st;
        logic [4:0] dst;
        logic [19:0] addr_a;
        logic [19:0] addr_s;
        logic [31:0] data;
        logic done;
        logic [31:0] rdata;
    } stage_t;
    stage_t [7:1] stage_q;
    logic active_q;
    logic active_we_q;
    logic [19:0] active_addr_q;
    logic [31:0] active_wdata_q;
`ifdef CT_PBUS_COVER
    logic [7:1] cover_pkt_q;
    logic cover_prev_quiesce_q;
    logic cover_wait_seen_q;
    logic cover_start_candidate_q;
    logic cover_first_done_q;
    logic cover_second_pending_q;
    logic cover_prev_ack_q;
    logic [3:0] cover_req_age_q;
    logic [3:0] cover_done_hold_q;
    logic cover_wb_hold_valid_q;
    logic [31:0] cover_rdata_q;
    logic cover_q_wait_seen_q;
    logic cover_q_req_seen_q;
    logic cover_q_ack_seen_q;
    logic [2:0] cover_quiesce_age_q;
    logic [2:0] cover_q_post_reset_q;
    logic cover_soft_q_seen_q;
    logic cover_q_delayed_drop_q;
    logic cover_q_restart_pending_q;
    logic cover_q_idle_seen_q;
    logic cover_empty_pending_q;
    logic [3:0] cover_empty_age_q;
    logic [3:0] cover_pipe_stall_q;
`endif

    function automatic logic is_tm(input stage_t item);
        is_tm = item.valid && (item.ld || item.st);
    endfunction

    logic ref_req;
    logic ref_we;
    logic [19:0] ref_addr;
    logic [31:0] ref_wdata;
    logic ref_stall;
    logic ref_idle;
    logic ref_wb;
    always_comb begin
        ref_req = active_q;
        ref_we = active_q && active_we_q;
        ref_addr = active_addr_q;
        ref_wdata = active_wdata_q;
        ref_stall = is_tm(stage_q[5]) && !stage_q[5].done;
        ref_idle = !active_q;
        for (int n = 1; n <= 7; n++) begin
            if (is_tm(stage_q[n]) && !stage_q[n].done)
                ref_idle = 1'b0;
        end
        if (prev_quiesce_q && !ref_req)
            ref_idle = 1'b1;
        ref_wb = stage_q[7].valid && stage_q[7].ld && stage_q[7].done;
    end

    always_ff @(posedge clk) begin
        if (defined)
            PIPE_ENV_QUIESCE_RESET: assume ((rst_n || !quiesce_seen_q || quiesce_i) &&
                (rst_n || !prev_quiesce_q || prev_ref_idle_q));
        if (defined && rst_n) begin
            PIPE_ENV_STEP: assume ((!pipe_i.step || (!ref_stall && !quiesce_i)) && (!pipe_i.iss || pipe_i.step));
            PIPE_ENV_CTL: assume (!pipe_i.iss || !(ctl_i.ld && ctl_i.st));
            PIPE_ENV_OPND: assume (prev_step_q || !prev_rst_q ||
                (addr_a_i == addr_a_prev_q && addr_s_i == addr_s_prev_q && data_i == data_prev_q));
            PBUS_ENV_ACK: assume (!bus_ack_i || (ref_req && prev_ref_req_q));
            PIPE_ENV_QUIESCE: assume (!quiesce_seen_q || quiesce_i ||
                (quiesce_reset_count_q >= 3'd4 && prev_ref_idle_q));
        end
        if (defined) begin
            PBUS_START: assert (bus_req_o == ref_req);
            PBUS_REQ: assert (!ref_req ||
                (bus_we_o == ref_we && bus_addr_o == {1'b0, ref_addr[18:2], 2'b00} &&
                 (!ref_we || bus_wdata_o == ref_wdata)));
            PBUS_STALL: assert (stall_o == ref_stall);
            PBUS_IDLE: assert (idle_o == ref_idle);
            if (ref_wb)
                PBUS_WB: assert (wr_o.we && wr_o.dst.cls == CT_RC_R && wr_o.dst.idx == stage_q[7].dst &&
                    wr_o.data == stage_q[7].rdata && wr_o.stg == 4'd7);
            else
                PBUS_WB_NONE: assert (!wr_o.we);
            if (stage_q[5].valid && stage_q[5].done)
                PBUS_DONE: assert (!bus_req_o);
        end
        if (defined && rst_n && prev_bus_req_q && bus_req_o)
            PBUS_REQ_STABLE: assert (bus_we_o == prev_bus_we_q && bus_addr_o == prev_bus_addr_q &&
                (!bus_we_o || bus_wdata_o == prev_bus_wdata_q));
        if (defined && prev_quiesce_q && !prev_bus_req_q)
            PBUS_QUIESCE: assert (!bus_req_o);
        if (defined && prev_bus_req_q && !prev_bus_ack_q && (quiesce_i || prev_quiesce_q))
            PBUS_QUIESCE_KEEP: assert (bus_req_o);
        if (defined && !prev_rst_q)
            PBUS_RST: assert (!bus_req_o && !stall_o && !wr_o.we && idle_o);

        prev_rst_q <= rst_n;
        prev_step_q <= pipe_i.step;
        prev_quiesce_q <= quiesce_i;
        prev_bus_req_q <= bus_req_o;
        prev_bus_ack_q <= bus_ack_i;
        prev_bus_we_q <= bus_we_o;
        prev_bus_addr_q <= bus_addr_o;
        prev_bus_wdata_q <= bus_wdata_o;
        prev_ref_req_q <= ref_req;
        prev_ref_idle_q <= ref_idle;
        addr_a_prev_q <= addr_a_i;
        addr_s_prev_q <= addr_s_i;
        data_prev_q <= data_i;
        if (!rst_n) begin
            prev_rst_q <= 1'b0;
            prev_step_q <= 1'b0;
            prev_quiesce_q <= quiesce_i;
            prev_bus_req_q <= 1'b0;
            prev_bus_ack_q <= 1'b0;
            prev_ref_req_q <= 1'b0;
            prev_ref_idle_q <= 1'b1;
            if (!defined) begin
                quiesce_seen_q <= quiesce_i;
                quiesce_reset_count_q <= quiesce_i ? 3'd1 : 3'd0;
            end else if (quiesce_i || quiesce_seen_q) begin
                quiesce_seen_q <= 1'b1;
                if (quiesce_reset_count_q < 3'd7)
                    quiesce_reset_count_q <= quiesce_reset_count_q + 1'b1;
            end else begin
                quiesce_seen_q <= 1'b0;
                quiesce_reset_count_q <= 3'd0;
            end
            prev_idle_q <= 1'b1;
            active_q <= 1'b0;
            active_we_q <= 1'b0;
            active_addr_q <= '0;
            active_wdata_q <= '0;
            for (int n = 1; n <= 7; n++)
                stage_q[n] <= '0;
        end else begin
            if (quiesce_i && !prev_quiesce_q) begin
                quiesce_seen_q <= 1'b1;
                quiesce_reset_count_q <= 3'd0;
            end else if (quiesce_i) begin
                quiesce_seen_q <= 1'b1;
            end else if (quiesce_seen_q && quiesce_reset_count_q >= 3'd4 && prev_ref_idle_q) begin
                quiesce_seen_q <= 1'b0;
                quiesce_reset_count_q <= 3'd0;
            end

            if (active_q && bus_ack_i) begin
                active_q <= 1'b0;
                stage_q[5].done <= 1'b1;
                stage_q[5].rdata <= bus_rdata_i;
            end else if (!active_q && is_tm(stage_q[5]) && !stage_q[5].done && en_i && !quiesce_i) begin
                active_q <= 1'b1;
                active_we_q <= stage_q[5].st;
                active_addr_q <= stage_q[5].st ? stage_q[5].addr_s : stage_q[5].addr_a;
                active_wdata_q <= stage_q[5].data;
            end

            if (pipe_i.step) begin
                for (int n = 7; n > 1; n--)
                    stage_q[n] <= stage_q[n-1];
                stage_q[1] <= '0;
                if (stage_q[1].valid) begin
                    stage_q[2].addr_a <= addr_a_i;
                    stage_q[2].addr_s <= addr_s_i;
                    stage_q[2].data <= data_i;
                end
                if (pipe_i.iss && (ctl_i.ld || ctl_i.st)) begin
                    stage_q[1].valid <= 1'b1;
                    stage_q[1].ld <= ctl_i.ld;
                    stage_q[1].st <= ctl_i.st;
                    stage_q[1].dst <= ctl_i.dst;
                    stage_q[1].done <= 1'b0;
                end
            end
        end
    end

`ifdef CT_PBUS_COVER
    always_ff @(posedge clk) begin
        cover_prev_quiesce_q <= quiesce_i;
        cover_prev_ack_q <= bus_ack_i;
        if (!rst_n) begin
            cover_pkt_q <= '0;
            cover_wait_seen_q <= 1'b0;
            cover_start_candidate_q <= 1'b0;
            cover_first_done_q <= 1'b0;
            cover_second_pending_q <= 1'b0;
            cover_prev_ack_q <= 1'b0;
            cover_req_age_q <= '0;
            cover_done_hold_q <= '0;
            cover_wb_hold_valid_q <= 1'b0;
            cover_rdata_q <= '0;
            cover_q_wait_seen_q <= 1'b0;
            cover_q_req_seen_q <= 1'b0;
            cover_q_ack_seen_q <= 1'b0;
            cover_quiesce_age_q <= '0;
            if (!defined) begin
                cover_q_post_reset_q <= '0;
                cover_soft_q_seen_q <= 1'b0;
                cover_q_delayed_drop_q <= 1'b0;
                cover_q_restart_pending_q <= 1'b0;
                cover_q_idle_seen_q <= 1'b0;
            end else begin
                cover_q_post_reset_q <= '0;
            end
            cover_empty_pending_q <= 1'b0;
            cover_empty_age_q <= '0;
            cover_pipe_stall_q <= '0;
        end else begin
            if (pipe_i.step) begin
                for (int n = 7; n > 1; n--)
                    cover_pkt_q[n] <= cover_pkt_q[n-1];
                cover_pkt_q[1] <= pipe_i.iss;
            end
            if (stage_q[5].valid && !stage_q[5].done && !en_i) begin
                cover_wait_seen_q <= 1'b1;
            end
            if (!ref_req && stage_q[5].valid && is_tm(stage_q[5]) && !stage_q[5].done && en_i && !quiesce_i)
                cover_start_candidate_q <= 1'b1;
            else if (ref_req) begin
                cover_start_candidate_q <= 1'b0;
                cover_wait_seen_q <= 1'b0;
            end
            if (stage_q[5].valid && stage_q[5].done && pipe_i.step) begin
                cover_first_done_q <= 1'b1;
                if (stage_q[4].valid && is_tm(stage_q[4]))
                    cover_second_pending_q <= 1'b1;
            end
            if (bus_ack_i) begin
                cover_rdata_q <= bus_rdata_i;
                if (cover_second_pending_q) begin
                    cover_first_done_q <= 1'b0;
                    cover_second_pending_q <= 1'b0;
                end
            end
            cover_prev_ack_q <= bus_ack_i;
            if (ref_req)
                cover_req_age_q <= cover_req_age_q == 4'd15 ? 4'd15 : cover_req_age_q + 1'b1;
            else
                cover_req_age_q <= '0;
            if (stage_q[5].valid && stage_q[5].done && !pipe_i.step) begin
                cover_done_hold_q <= cover_done_hold_q == 4'd15 ? 4'd15 : cover_done_hold_q + 1'b1;
                cover_wb_hold_valid_q <= 1'b1;
            end
            if (wr_o.we)
                cover_wb_hold_valid_q <= 1'b0;
            if (quiesce_i)
                cover_quiesce_age_q <= cover_quiesce_age_q == 3'd7 ? 3'd7 : cover_quiesce_age_q + 1'b1;
            else
                cover_quiesce_age_q <= '0;
            if (quiesce_i && cover_soft_q_seen_q && idle_o)
                cover_q_idle_seen_q <= 1'b1;
            if (quiesce_i && !cover_prev_quiesce_q) begin
                if (stage_q[5].valid && !stage_q[5].done && !en_i && !ref_req)
                    cover_q_wait_seen_q <= 1'b1;
                if (ref_req)
                    cover_q_req_seen_q <= 1'b1;
                if (bus_ack_i)
                    cover_q_ack_seen_q <= 1'b1;
                if (stage_q[1].valid || stage_q[2].valid || stage_q[3].valid || stage_q[4].valid || stage_q[5].valid)
                    cover_soft_q_seen_q <= 1'b1;
            end
            if (quiesce_i && quiesce_reset_count_q >= 3'd4) begin
                cover_q_post_reset_q <= cover_q_post_reset_q == 3'd7 ? 3'd7 : cover_q_post_reset_q + 1'b1;
            end
            if (!quiesce_i && cover_prev_quiesce_q) begin
                if (cover_q_post_reset_q >= 3'd2 && cover_q_idle_seen_q) begin
                    cover_q_delayed_drop_q <= 1'b1;
                    cover_q_restart_pending_q <= 1'b1;
                end
            end
            if (bus_ack_i && cover_q_restart_pending_q)
                cover_q_restart_pending_q <= 1'b0;
            if (pipe_i.step && !pipe_i.iss && (ctl_i.ld || ctl_i.st)) begin
                cover_empty_pending_q <= 1'b1;
                cover_empty_age_q <= '0;
            end else if (cover_empty_pending_q && pipe_i.step) begin
                cover_empty_age_q <= cover_empty_age_q == 4'd15 ? 4'd15 : cover_empty_age_q + 1'b1;
            end
            if (cover_pkt_q == 7'b1111111 && !pipe_i.step)
                cover_pipe_stall_q <= cover_pipe_stall_q == 4'd15 ? 4'd15 : cover_pipe_stall_q + 1'b1;
            else if (pipe_i.step)
                cover_pipe_stall_q <= '0;
        end
`ifdef CT_PBUS_COVER_ENV_ACK
        cover_ack_early: cover (defined && rst_n && ref_req && prev_ref_req_q && bus_ack_i);
        cover_ack_late: cover (defined && rst_n && ref_req && cover_req_age_q >= 4'd8 && bus_ack_i);
`endif
`ifdef CT_PBUS_COVER_START
        cover_start_enabled: cover (defined && rst_n && ref_req && cover_start_candidate_q);
        cover_start_wait_then_enable: cover (defined && rst_n && ref_req && cover_wait_seen_q);
        cover_start_two_packets: cover (defined && rst_n && cover_second_pending_q && bus_ack_i);
`endif
`ifdef CT_PBUS_COVER_REQ
        cover_req_read: cover (defined && rst_n && ref_req && !ref_we);
        cover_req_write: cover (defined && rst_n && ref_req && ref_we);
        cover_req_low_bits: cover (defined && rst_n && ref_req && ref_addr[1:0] != 2'b00);
        cover_req_high_bit: cover (defined && rst_n && ref_req && ref_addr[19]);
        cover_req_ld_operands_changed: cover (defined && rst_n && ref_req && !ref_we &&
            (addr_a_i[18:2] != ref_addr[18:2]));
        cover_req_st_operands_changed: cover (defined && rst_n && ref_req && ref_we &&
            (addr_s_i[18:2] != ref_addr[18:2] && data_i != ref_wdata));
`endif
`ifdef CT_PBUS_COVER_DONE
        cover_done_hold: cover (defined && rst_n && stage_q[5].done && !ref_req &&
            cover_done_hold_q >= 4'd2 && en_i && !pipe_i.step);
        cover_done_en_drop: cover (defined && rst_n && ref_req && !en_i && bus_ack_i);
`endif
`ifdef CT_PBUS_COVER_STALL
        cover_stall_access: cover (defined && rst_n && ref_req && ref_stall);
        cover_stall_enable: cover (defined && rst_n && !ref_req && stage_q[5].valid &&
            is_tm(stage_q[5]) && !stage_q[5].done && !en_i);
`endif
`ifdef CT_PBUS_COVER_WB
        cover_wb_hold: cover (defined && rst_n && wr_o.we && cover_wb_hold_valid_q &&
            cover_done_hold_q >= 4'd2 && bus_rdata_i != cover_rdata_q);
`endif
`ifdef CT_PBUS_COVER_QUIESCE
        cover_quiesce_wait: cover (defined && rst_n && quiesce_i && cover_prev_quiesce_q == 1'b0 &&
            stage_q[5].valid && !stage_q[5].done && !en_i && !ref_req);
        cover_quiesce_request: cover (defined && rst_n && quiesce_i && !cover_prev_quiesce_q && ref_req);
        cover_quiesce_ack: cover (defined && rst_n && quiesce_i && !cover_prev_quiesce_q && bus_ack_i);
        cover_quiesce_wait_idle: cover (defined && rst_n && quiesce_i && cover_q_wait_seen_q && idle_o);
        cover_quiesce_request_idle: cover (defined && rst_n && quiesce_i && cover_q_req_seen_q && idle_o);
        cover_quiesce_ack_idle: cover (defined && rst_n && quiesce_i && cover_q_ack_seen_q && idle_o);
`endif
`ifdef CT_PBUS_COVER_IDLE
        cover_idle_drain: cover (defined && rst_n && !quiesce_i && prev_rst_q && prev_ref_req_q &&
            cover_prev_ack_q && idle_o);
        cover_idle_quiesce_pending: cover (defined && rst_n && quiesce_i && cover_prev_quiesce_q && cover_quiesce_age_q >= 3'd1 &&
            (stage_q[1].valid || stage_q[2].valid || stage_q[3].valid || stage_q[4].valid || stage_q[5].valid) && idle_o);
`endif
`ifdef CT_PBUS_COVER_PIPE_STEP
        cover_pipe_stall_one: cover (defined && rst_n && cover_pkt_q == 7'b1111111 && pipe_i.step && cover_pipe_stall_q == 4'd1);
        cover_pipe_stall_many: cover (defined && rst_n && cover_pkt_q == 7'b1111111 && pipe_i.step && cover_pipe_stall_q >= 4'd2);
        cover_pipe_advance: cover (defined && rst_n && cover_pkt_q == 7'b1111111 && pipe_i.step);
`endif
`ifdef CT_PBUS_COVER_PIPE_CTL
        cover_pipe_empty_ctl: cover (defined && rst_n && cover_empty_pending_q && cover_empty_age_q >= 4'd4 &&
            !stall_o && !bus_req_o);
`endif
`ifdef CT_PBUS_COVER_PIPE_QUIESCE
        cover_pipe_quiesce_four: cover (defined && rst_n && cover_soft_q_seen_q && quiesce_i && quiesce_reset_count_q == 3'd4);
        cover_pipe_quiesce_five: cover (defined && rst_n && cover_soft_q_seen_q && quiesce_i && quiesce_reset_count_q >= 3'd5);
        cover_pipe_quiesce_delayed_drop: cover (defined && rst_n && cover_soft_q_seen_q && !quiesce_i && cover_q_delayed_drop_q);
        cover_pipe_quiesce_restart: cover (defined && rst_n && cover_soft_q_seen_q && cover_q_delayed_drop_q &&
            cover_q_restart_pending_q && bus_ack_i);
`endif
    end
`endif
`ifdef CT_PBUS_COVER
`ifdef CT_PBUS_COVER_RST
    generate
        for (genvar k = 1; k <= 7; k++) begin : gen_cover_reset_level
            always_ff @(posedge clk) begin
                cover_reset_level: cover (defined && !rst_n && stage_q[k].valid && is_tm(stage_q[k]));
            end
        end
    endgenerate
    always_ff @(posedge clk) begin
        cover_reset_request: cover (defined && !rst_n && ref_req);
    end
`endif
`endif
endmodule
bind ct_pbus ct_pbus_checks contract (.*);
