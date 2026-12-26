// Reachability points for the oxd_evt port contract.
/* verilator lint_off DECLFILENAME */
module oxd_evt_covers #(
    parameter int NUM_EVT = 128,
    parameter int USER_BASE = 124
) (
    input logic clk, rst_n,
    input logic [NUM_EVT-1:0] src_i,
    input logic [NUM_EVT-1:0] evt_o,
    input logic [63:0] timer_o,
    input logic cfg_req_i, cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o
);
    localparam logic [11:0] A_TIMER_CONTROL = 12'h000;
    localparam logic [11:0] A_EVENT_GENERATE = 12'h008;
    localparam logic [11:0] A_TRIG_LOW = 12'h0f0;
    localparam logic [11:0] A_TRIG_HIGH = 12'h0f4;
    localparam logic [11:0] A_TIMER_LOW = 12'h0f8;
    localparam logic [11:0] A_TIMER_HIGH = 12'h0fc;
    localparam logic [11:0] A_STATUS_BASE = 12'h200;
    localparam logic [11:0] A_HOLE = 12'h100;

    logic defined, accepted;
    logic [6:0] n_q;
    logic [NUM_EVT-1:0] src_prev_q;
    logic [NUM_EVT-1:0] reset_src_q;
    logic reset_prev_q;
    logic gen_prev_q;
    logic [7:0] gen_num_q;
    logic gen_high_nonzero_q;

    logic accepted_q, ack_q;
    logic last_we_q;
    logic [19:0] last_addr_q;
    logic [31:0] last_wdata_q;
    logic response_q;
    logic once_reset_q;
    logic base_valid_q;
    logic [3:0] idle_q;
    logic hole_write_q;
    logic hole_read_q;

    logic status_n_sticky_q;
    logic status_read_n_q;
    logic status_read_word0_q;
    logic status_n_had_event_q;
    logic status_m_had_event_q;
    logic status_n_had_clear_q;
    logic status_clear_q;
    logic status_same_q;
    logic status_multi_q;
    logic status_zero_q;
    logic status_one_q;
    logic status_clear_event_after_q;
    logic status_clear_next_q;
    logic status_clear_read_q;
    logic status_rd_setting_q;
    logic status_rd_setting_zero_q;
    logic status_rd_setting_next_q;
    logic status_rd_setting_event_after_q;
    logic [4:0] status_n_bit;
    logic [4:0] status_m_bit;
    logic [11:0] status_n_addr;
    logic [11:0] status_m_addr;

    logic [7:0] timer_rst_evt_q;
    logic timer_control_pending_q;
    logic timer_event_pending_q;
    logic timer_compare_pending_q;
    logic timer_reset_had2_q;
    logic timer_reset_prev_q;
    logic [63:0] timer_prev_q;
    logic [2:0] timer_inc_run_q;
    logic low_read_q;
    logic low_seen_q;
    logic high_read_q;

    logic reg_control_value_q;
    logic [63:0] reg_trig_value_q;
    logic reg_write_q;
    logic reg_write_old_nonzero_q;
    logic [11:0] reg_write_addr_q;
    logic [31:0] reg_write_expected_q;
    logic reg_read_q;
    logic [11:0] reg_read_addr_q;
    logic [31:0] reg_read_expected_q;
    logic reg_completed_before_reset_q;
    logic reg_reset_after_complete_q;
    logic reg_second_access_q;

    assign status_n_bit = n_q[4:0];
    assign status_m_bit = n_q[4:0] + 5'd1;
    assign status_n_addr = A_STATUS_BASE + (({5'b0, n_q} >> 5) << 2);
    assign status_m_addr = A_STATUS_BASE + ((({5'b0, n_q} + 12'd1) >> 5) << 2);

    oxd_formal_reset_history rh(.clk(clk), .rst_n(rst_n), .defined_o(defined));
    oxd_cfg_port_checks #(.FIXED_ACK(1'b1), .CHECK_RULES(1'b0), .DECODE_BITS(12),
        .NUM_RANGE(1), .ADDR_FIRST('{0}), .ADDR_LAST('{32'hffc})) cfg (
        .clk(clk), .rst_n(rst_n), .defined(defined), .cfg_req_i(cfg_req_i),
        .cfg_we_i(cfg_we_i), .cfg_addr_i(cfg_addr_i), .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(cfg_ack_o), .cfg_rdata_o(cfg_rdata_o), .accepted_o(accepted));

    initial begin
        src_prev_q = '0;
        reset_src_q = '0;
        reset_prev_q = 1'b0;
        gen_prev_q = 1'b0;
        gen_num_q = '0;
        gen_high_nonzero_q = 1'b0;
        accepted_q = 1'b0;
        ack_q = 1'b0;
        last_we_q = 1'b0;
        last_addr_q = '0;
        last_wdata_q = '0;
        response_q = 1'b0;
        once_reset_q = 1'b0;
        base_valid_q = 1'b0;
        idle_q = '0;
        hole_write_q = 1'b0;
        hole_read_q = 1'b0;
        status_n_sticky_q = 1'b0;
        status_read_n_q = 1'b0;
        status_read_word0_q = 1'b0;
        status_n_had_event_q = 1'b0;
        status_m_had_event_q = 1'b0;
        status_n_had_clear_q = 1'b0;
        status_clear_q = 1'b0;
        status_same_q = 1'b0;
        status_multi_q = 1'b0;
        status_zero_q = 1'b0;
        status_one_q = 1'b0;
        status_clear_event_after_q = 1'b0;
        status_clear_next_q = 1'b0;
        status_clear_read_q = 1'b0;
        status_rd_setting_q = 1'b0;
        status_rd_setting_zero_q = 1'b0;
        status_rd_setting_next_q = 1'b0;
        status_rd_setting_event_after_q = 1'b0;
        timer_rst_evt_q = '0;
        timer_control_pending_q = 1'b0;
        timer_event_pending_q = 1'b0;
        timer_compare_pending_q = 1'b0;
        timer_reset_had2_q = 1'b0;
        timer_reset_prev_q = 1'b0;
        timer_prev_q = '0;
        timer_inc_run_q = '0;
        low_read_q = 1'b0;
        low_seen_q = 1'b0;
        high_read_q = 1'b0;
        reg_control_value_q = 1'b0;
        reg_trig_value_q = '0;
        reg_write_q = 1'b0;
        reg_write_old_nonzero_q = 1'b0;
        reg_write_addr_q = '0;
        reg_write_expected_q = '0;
        reg_read_q = 1'b0;
        reg_read_addr_q = '0;
        reg_read_expected_q = '0;
        reg_completed_before_reset_q = 1'b0;
        reg_reset_after_complete_q = 1'b0;
        reg_second_access_q = 1'b0;
    end

    always @(posedge clk) begin
        if (defined && rst_n)
            assume (n_q >= 7'd5 && n_q < 7'(USER_BASE));

        if (defined) begin
            CFG_ONCE_IDLE: cover (response_q && accepted && idle_q >= 3);
            EVT_STATUS_CLEAR: cover (status_clear_q && status_read_n_q && cfg_ack_o &&
                !cfg_rdata_o[status_n_bit] && !status_clear_event_after_q);
            EVT_STATUS_SAME: cover (status_same_q && status_read_n_q && cfg_ack_o &&
                cfg_rdata_o[status_n_bit] && !status_clear_event_after_q);
            EVT_STATUS_MULTI: cover (status_multi_q && status_read_n_q && cfg_ack_o &&
                !cfg_rdata_o[status_n_bit] && !cfg_rdata_o[status_m_bit]);
            EVT_STATUS_ZERO: cover (status_zero_q && status_read_n_q && cfg_ack_o &&
                cfg_rdata_o[status_n_bit]);
            EVT_STATUS_RD_SETTING: cover (status_rd_setting_next_q && status_read_n_q && cfg_ack_o &&
                cfg_rdata_o[status_n_bit] && !status_rd_setting_event_after_q &&
                status_rd_setting_zero_q);
            EVT_REG_CONTROL_ZEROS: cover (reg_read_q && cfg_ack_o && reg_read_addr_q == A_TIMER_CONTROL &&
                reg_read_expected_q == 0 && reg_write_old_nonzero_q && cfg_rdata_o == 0);
            EVT_REG_TRIG_LOW_ZEROS: cover (reg_read_q && cfg_ack_o && reg_read_addr_q == A_TRIG_LOW &&
                reg_read_expected_q == 0 && reg_write_old_nonzero_q && cfg_rdata_o == 0);
            EVT_REG_TRIG_HIGH_ZEROS: cover (reg_read_q && cfg_ack_o && reg_read_addr_q == A_TRIG_HIGH &&
                reg_read_expected_q == 0 && reg_write_old_nonzero_q && cfg_rdata_o == 0);
            CFG_ACK_FIXED: cover (cfg_ack_o && accepted_q);
            CFG_ACK_IN_RESET: cover (!rst_n && cfg_ack_o && accepted_q && cfg_req_i);
            CFG_ENV_HOLD_WITHDRAWN: cover (!rst_n && cfg_ack_o && accepted_q && !cfg_req_i);
            CFG_ENV_ADDR_FIRST: cover (cfg_ack_o && accepted_q && last_addr_q[11:0] == 12'h000 &&
                last_addr_q[19:12] != 0);
            CFG_ENV_ADDR_LAST: cover (cfg_ack_o && accepted_q && last_addr_q[11:0] == 12'hffc &&
                last_addr_q[19:12] != 0);
            CFG_ONCE_SAME: cover (ack_q && accepted &&
                cfg_we_i == last_we_q && cfg_addr_i == last_addr_q &&
                cfg_wdata_i == last_wdata_q);
            CFG_ONCE_DIFFERENT: cover (ack_q && accepted && cfg_addr_i != last_addr_q);
            CFG_ONCE_RESET: cover (!rst_n && once_reset_q && cfg_req_i &&
                cfg_we_i == last_we_q && cfg_addr_i == last_addr_q &&
                cfg_wdata_i == last_wdata_q);
            CFG_RDATA_NONZERO: cover (cfg_ack_o && accepted_q && !last_we_q && cfg_rdata_o != 0);
            CFG_RDATA_WRITE: cover (cfg_ack_o && accepted_q && last_we_q && last_wdata_q != 0 &&
                reg_write_old_nonzero_q);
            CFG_RDATA_IN_RESET: cover (!rst_n && cfg_ack_o && accepted_q && !last_we_q &&
                cfg_rdata_o != 0);
            CFG_RAZ_WI_HOLE: cover (hole_read_q && cfg_ack_o && !last_we_q &&
                last_addr_q[11:0] == A_HOLE && cfg_rdata_o == 0);

            EVT_OUT_RESET: cover (reset_prev_q && (evt_o == ({{(NUM_EVT-2){1'b0}}, 2'b10})) &&
                reset_src_q[n_q]);
            EVT_OUT_ZERO: cover (src_prev_q[0] && !evt_o[0]);
            EVT_OUT_THREE: cover (src_prev_q[3] && !evt_o[3]);
            EVT_OUT_ONE: cover (!src_prev_q[1] && evt_o[1]);
            EVT_OUT_TIMER: cover (!src_prev_q[4] && evt_o[4]);
            EVT_OUT_SOURCE: cover (src_prev_q[n_q] && evt_o[n_q]);
            EVT_OUT_SOFTWARE_SOURCE: cover (src_prev_q[USER_BASE] && !gen_prev_q &&
                !evt_o[USER_BASE]);
            EVT_OUT_MULTI: cover (evt_o[2] && evt_o[5]);
            EVT_GEN_124: cover (gen_prev_q && gen_num_q == 8'd124 && evt_o[124]);
            EVT_GEN_125: cover (gen_prev_q && gen_num_q == 8'd125 && evt_o[125]);
            EVT_GEN_126: cover (gen_prev_q && gen_num_q == 8'd126 && evt_o[126]);
            EVT_GEN_127: cover (gen_prev_q && gen_num_q == 8'd127 && evt_o[127]);
            EVT_GEN_NONE_0: cover (gen_prev_q && gen_num_q == 8'd0 && gen_high_nonzero_q &&
                !(|evt_o[USER_BASE +: 4]));
            EVT_GEN_NONE_1: cover (gen_prev_q && gen_num_q == 8'd1 && gen_high_nonzero_q &&
                !(|evt_o[USER_BASE +: 4]));
            EVT_GEN_NONE_123: cover (gen_prev_q && gen_num_q == 8'd123 && gen_high_nonzero_q &&
                !(|evt_o[USER_BASE +: 4]));
            EVT_GEN_NONE_255: cover (gen_prev_q && gen_num_q == 8'd255 && gen_high_nonzero_q &&
                !(|evt_o[USER_BASE +: 4]));

            EVT_STATUS_SET: cover (status_read_n_q && cfg_ack_o && cfg_rdata_o[status_n_bit] &&
                status_n_had_event_q && !status_n_had_clear_q);
            EVT_STATUS_ONE: cover (status_one_q && status_read_word0_q && cfg_ack_o &&
                cfg_rdata_o[1]);
            EVT_STATUS_RD_AFTER_CLEAR: cover (status_clear_read_q && status_read_n_q &&
                cfg_ack_o && !cfg_rdata_o[status_n_bit]);

            EVT_TIMER_RESET: cover (timer_reset_prev_q && timer_reset_had2_q && timer_o == 0);
            EVT_TIMER_CONTROL: cover (timer_control_pending_q && timer_o == 0);
            EVT_TIMER_EVENT: cover (timer_event_pending_q && timer_o == 0);
            EVT_TIMER_COMPARE: cover (timer_compare_pending_q && timer_o == 0);
            EVT_TIMER_SAME: cover (accepted && cfg_we_i && cfg_addr_i[11:0] == A_TIMER_CONTROL &&
                cfg_wdata_i[31] && timer_rst_evt_q == {1'b0, n_q} && evt_o[n_q] &&
                timer_o >= 64'd2);
            EVT_TIMER_COUNT: cover (timer_inc_run_q >= 3 && timer_o == timer_prev_q + 64'd1);
            EVT_TIMER_RD_LOW: cover (low_read_q && cfg_ack_o && cfg_rdata_o != 0);
            EVT_TIMER_RD_HIGH_FIRST: cover (high_read_q && cfg_ack_o && !low_seen_q);

            EVT_REG_CONTROL_ONES: cover (reg_read_q && cfg_ack_o && reg_read_addr_q == A_TIMER_CONTROL &&
                reg_read_expected_q == 32'h0000_ff00 && cfg_rdata_o == reg_read_expected_q);
            EVT_REG_TRIG_LOW_ONES: cover (reg_read_q && cfg_ack_o && reg_read_addr_q == A_TRIG_LOW &&
                reg_read_expected_q == 32'hffff_ffff && cfg_rdata_o == reg_read_expected_q);
            EVT_REG_TRIG_HIGH_ONES: cover (reg_read_q && cfg_ack_o && reg_read_addr_q == A_TRIG_HIGH &&
                reg_read_expected_q == 32'hffff_ffff && cfg_rdata_o == reg_read_expected_q);
            CFG_RESET_BETWEEN: cover (reg_second_access_q && cfg_ack_o);
        end

        if (!rst_n) begin
            src_prev_q <= '0;
            if (defined)
                reset_src_q <= src_i;
            reset_prev_q <= defined;
            gen_prev_q <= 1'b0;
            gen_num_q <= '0;
            gen_high_nonzero_q <= 1'b0;
            accepted_q <= 1'b0;
            ack_q <= 1'b0;
            last_we_q <= 1'b0;
            last_addr_q <= '0;
            last_wdata_q <= '0;
            response_q <= 1'b0;
            once_reset_q <= 1'b0;
            base_valid_q <= 1'b0;
            idle_q <= '0;
            hole_write_q <= 1'b0;
            hole_read_q <= 1'b0;
            status_n_sticky_q <= 1'b0;
            status_read_n_q <= 1'b0;
            status_read_word0_q <= 1'b0;
            status_n_had_event_q <= 1'b0;
            status_m_had_event_q <= 1'b0;
            status_n_had_clear_q <= 1'b0;
            status_clear_q <= 1'b0;
            status_same_q <= 1'b0;
            status_multi_q <= 1'b0;
            status_zero_q <= 1'b0;
            status_one_q <= 1'b0;
            status_clear_event_after_q <= 1'b0;
            status_clear_next_q <= 1'b0;
            status_clear_read_q <= 1'b0;
            status_rd_setting_q <= 1'b0;
            status_rd_setting_zero_q <= 1'b0;
            status_rd_setting_next_q <= 1'b0;
            status_rd_setting_event_after_q <= 1'b0;
            timer_rst_evt_q <= '0;
            timer_control_pending_q <= 1'b0;
            timer_event_pending_q <= 1'b0;
            timer_compare_pending_q <= 1'b0;
            timer_reset_had2_q <= defined && timer_o >= 64'd2;
            timer_reset_prev_q <= defined;
            timer_prev_q <= '0;
            timer_inc_run_q <= '0;
            low_read_q <= 1'b0;
            low_seen_q <= 1'b0;
            high_read_q <= 1'b0;
            reg_control_value_q <= 1'b0;
            reg_trig_value_q <= '0;
            reg_write_q <= 1'b0;
            reg_write_old_nonzero_q <= 1'b0;
            reg_write_addr_q <= '0;
            reg_write_expected_q <= '0;
            reg_read_q <= 1'b0;
            reg_read_addr_q <= '0;
            reg_read_expected_q <= '0;
            reg_completed_before_reset_q <= defined && (reg_completed_before_reset_q || cfg_ack_o);
            reg_reset_after_complete_q <= defined && (reg_completed_before_reset_q || cfg_ack_o);
            reg_second_access_q <= 1'b0;
        end else begin
            n_q <= n_q;
            reset_prev_q <= 1'b0;
            src_prev_q <= src_i;
            gen_prev_q <= accepted && cfg_we_i && cfg_addr_i[11:0] == A_EVENT_GENERATE;
            if (accepted && cfg_we_i && cfg_addr_i[11:0] == A_EVENT_GENERATE) begin
                gen_num_q <= cfg_wdata_i[7:0];
                gen_high_nonzero_q <= |cfg_wdata_i[31:8];
            end

            accepted_q <= accepted;
            ack_q <= cfg_ack_o;
            if (accepted) begin
                last_we_q <= cfg_we_i;
                last_addr_q <= cfg_addr_i;
                last_wdata_q <= cfg_wdata_i;
                if (!base_valid_q) begin
                    base_valid_q <= 1'b1;
                end
            end
            if (cfg_ack_o) begin
                response_q <= 1'b1;
                once_reset_q <= 1'b1;
            end else if (accepted) begin
                response_q <= 1'b0;
                once_reset_q <= 1'b0;
            end
            if (cfg_ack_o || accepted)
                idle_q <= 0;
            else if (idle_q != 15)
                idle_q <= idle_q + 1'b1;

            if (accepted && cfg_we_i && cfg_addr_i[11:0] == A_HOLE && cfg_wdata_i == 32'hffff_ffff)
                hole_write_q <= 1'b1;
            if (accepted) begin
                hole_read_q <= hole_write_q && !cfg_we_i && cfg_addr_i[11:0] == A_HOLE;
                if (cfg_addr_i[11:0] != A_HOLE || cfg_we_i)
                    hole_read_q <= 1'b0;
                if (cfg_addr_i[11:0] != A_HOLE && !(cfg_we_i && cfg_wdata_i == 32'hffff_ffff))
                    hole_write_q <= 1'b0;
            end

            if (accepted && cfg_we_i && cfg_addr_i[11:0] == status_n_addr && cfg_wdata_i[status_n_bit])
                status_n_sticky_q <= evt_o[n_q];
            else
                status_n_sticky_q <= status_n_sticky_q | evt_o[n_q];
            status_read_n_q <= accepted && !cfg_we_i && cfg_addr_i[11:0] == status_n_addr;
            status_read_word0_q <= accepted && !cfg_we_i && cfg_addr_i[11:0] == A_STATUS_BASE;
            if (evt_o[n_q])
                status_n_had_event_q <= 1'b1;
            if (evt_o[n_q + 7'd1])
                status_m_had_event_q <= 1'b1;
            if (accepted && cfg_we_i && cfg_addr_i[11:0] == status_n_addr && cfg_wdata_i[status_n_bit]) begin
                status_n_had_clear_q <= 1'b1;
                status_clear_q <= status_n_had_event_q && !status_n_had_clear_q && !evt_o[n_q];
                status_same_q <= status_n_had_event_q && !status_n_had_clear_q && evt_o[n_q];
                status_multi_q <= status_n_had_event_q && status_m_had_event_q &&
                    !status_n_had_clear_q && !evt_o[n_q] && !evt_o[n_q + 7'd1] &&
                    cfg_wdata_i[status_n_bit] && cfg_wdata_i[status_m_bit];
                status_clear_event_after_q <= 1'b0;
                status_clear_next_q <= status_n_had_event_q && !status_n_had_clear_q;
                status_clear_read_q <= 1'b0;
            end else if (status_clear_next_q && accepted) begin
                if (!cfg_we_i && cfg_addr_i[11:0] == status_n_addr) begin
                    status_clear_read_q <= 1'b1;
                end else begin
                    status_clear_next_q <= 1'b0;
                    status_clear_read_q <= 1'b0;
                end
                if (evt_o[n_q])
                    status_clear_event_after_q <= 1'b1;
            end else if (status_clear_next_q && evt_o[n_q]) begin
                status_clear_event_after_q <= 1'b1;
            end
            if (accepted && cfg_we_i && cfg_addr_i[11:0] == status_n_addr && !(|cfg_wdata_i))
                status_zero_q <= status_n_had_event_q && !status_n_had_clear_q;
            if (accepted && cfg_we_i && cfg_addr_i[11:0] == A_STATUS_BASE && cfg_wdata_i[1])
                status_one_q <= 1'b1;
            if (accepted && !cfg_we_i && cfg_addr_i[11:0] == status_n_addr &&
                !status_n_sticky_q && evt_o[n_q]) begin
                status_rd_setting_q <= 1'b1;
                status_rd_setting_zero_q <= 1'b0;
                status_rd_setting_event_after_q <= 1'b0;
            end else if (status_rd_setting_q && evt_o[n_q]) begin
                status_rd_setting_event_after_q <= 1'b1;
            end
            if (status_rd_setting_q && status_read_n_q && cfg_ack_o && !cfg_rdata_o[status_n_bit])
                status_rd_setting_zero_q <= 1'b1;
            if (status_rd_setting_zero_q && accepted && !cfg_we_i &&
                cfg_addr_i[11:0] == status_n_addr)
                status_rd_setting_next_q <= 1'b1;
            else if (accepted)
                status_rd_setting_next_q <= 1'b0;

            if (accepted && cfg_we_i && cfg_addr_i[11:0] == A_TIMER_CONTROL)
                timer_rst_evt_q <= cfg_wdata_i[15:8];
            timer_control_pending_q <= accepted && cfg_we_i && cfg_addr_i[11:0] == A_TIMER_CONTROL &&
                cfg_wdata_i[31] && timer_o >= 64'd2;
            timer_event_pending_q <= timer_rst_evt_q == {1'b0, n_q} && evt_o[n_q] && timer_o >= 64'd2 &&
                !(accepted && cfg_we_i && cfg_addr_i[11:0] == A_TIMER_CONTROL && cfg_wdata_i[31]);
            timer_compare_pending_q <= timer_rst_evt_q == 8'd4 && evt_o[4] && timer_o >= 64'd2 &&
                !(accepted && cfg_we_i && cfg_addr_i[11:0] == A_TIMER_CONTROL && cfg_wdata_i[31]);
            timer_reset_prev_q <= 1'b0;
            timer_prev_q <= timer_o;
            if (timer_o == timer_prev_q + 64'd1)
                timer_inc_run_q <= (timer_inc_run_q == 7 ? 7 : timer_inc_run_q + 1'b1);
            else
                timer_inc_run_q <= 0;
            if (accepted && !cfg_we_i && cfg_addr_i[11:0] == A_TIMER_LOW) begin
                low_read_q <= 1'b1;
                low_seen_q <= 1'b1;
            end else if (accepted && !cfg_we_i && cfg_addr_i[11:0] == A_TIMER_HIGH)
                high_read_q <= 1'b1;
            else begin
                low_read_q <= 1'b0;
                high_read_q <= 1'b0;
            end

            if (accepted && cfg_we_i &&
                (cfg_addr_i[11:0] == A_TIMER_CONTROL || cfg_addr_i[11:0] == A_TRIG_LOW ||
                 cfg_addr_i[11:0] == A_TRIG_HIGH)) begin
                reg_write_q <= 1'b1;
                reg_write_addr_q <= cfg_addr_i[11:0];
                if (cfg_addr_i[11:0] == A_TIMER_CONTROL) begin
                    reg_write_expected_q <= {16'b0, cfg_wdata_i[15:8], 8'b0};
                    reg_write_old_nonzero_q <= reg_control_value_q;
                    reg_control_value_q <= |cfg_wdata_i[15:8];
                end else if (cfg_addr_i[11:0] == A_TRIG_LOW) begin
                    reg_write_expected_q <= cfg_wdata_i;
                    reg_write_old_nonzero_q <= |reg_trig_value_q[31:0];
                    reg_trig_value_q[31:0] <= cfg_wdata_i;
                end else begin
                    reg_write_expected_q <= cfg_wdata_i;
                    reg_write_old_nonzero_q <= |reg_trig_value_q[63:32];
                    reg_trig_value_q[63:32] <= cfg_wdata_i;
                end
            end
            reg_read_q <= 1'b0;
            if (accepted && !cfg_we_i && reg_write_q && cfg_addr_i[11:0] == reg_write_addr_q) begin
                reg_read_q <= 1'b1;
                reg_read_addr_q <= reg_write_addr_q;
                reg_read_expected_q <= reg_write_expected_q;
                reg_write_q <= 1'b0;
            end
            if (cfg_ack_o)
                reg_completed_before_reset_q <= 1'b1;
            if (accepted && reg_reset_after_complete_q)
                reg_second_access_q <= 1'b1;
        end
    end
endmodule
bind oxd_evt oxd_evt_covers #(.NUM_EVT(NUM_EVT), .USER_BASE(USER_BASE)) coverage (.*);
/* verilator lint_on DECLFILENAME */
