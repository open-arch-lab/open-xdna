// Port-only formal contracts for oxd_evt.
/* verilator lint_off DECLFILENAME */

module oxd_evt_cfg_checks #(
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
    logic defined;
    logic accepted_env;
    oxd_formal_reset_history rh(.clk(clk), .rst_n(rst_n), .defined_o(defined));
    oxd_cfg_port_checks #(.FIXED_ACK(1'b1), .CHECK_RULES(1'b1), .DECODE_BITS(12), .NUM_RANGE(1),
        .ADDR_FIRST('{0}), .ADDR_LAST('{32'hffc})) cfg (
        .clk(clk), .rst_n(rst_n), .defined(defined),
        .cfg_req_i(cfg_req_i), .cfg_we_i(cfg_we_i), .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i), .cfg_ack_o(cfg_ack_o),
        .cfg_rdata_o(cfg_rdata_o), .accepted_o(accepted_env)
    );
endmodule

module oxd_evt_event_checks #(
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
    localparam logic [19:0] A_TIMER_CONTROL = 20'h00000;
    localparam logic [19:0] A_EVENT_GENERATE = 20'h00008;
    logic defined, accepted;
    logic [NUM_EVT-1:0] expected_q, expected_d;
    logic [63:0] trig_q, trig_d;
    oxd_formal_reset_history rh(.clk(clk), .rst_n(rst_n), .defined_o(defined));
    oxd_cfg_port_checks #(.FIXED_ACK(1'b1), .CHECK_RULES(1'b0), .DECODE_BITS(12), .NUM_RANGE(1),
        .ADDR_FIRST('{0}), .ADDR_LAST('{32'hffc})) cfg (
        .clk(clk), .rst_n(rst_n), .defined(defined),
        .cfg_req_i(cfg_req_i), .cfg_we_i(cfg_we_i), .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i), .cfg_ack_o(cfg_ack_o),
        .cfg_rdata_o(cfg_rdata_o), .accepted_o(accepted)
    );

    always_comb begin
        expected_d = src_i;
        expected_d[0] = 1'b0;
        expected_d[1] = 1'b1;
        expected_d[3] = 1'b0;
        expected_d[4] = (trig_q != 0) && (timer_o == trig_q);
        for (int k = 0; k < 4; k++)
            expected_d[USER_BASE + k] = accepted && cfg_we_i &&
                cfg_addr_i[11:0] == A_EVENT_GENERATE[11:0] &&
                cfg_wdata_i[7:0] == 8'(USER_BASE + k);
        trig_d = trig_q;
        if (accepted && cfg_we_i && cfg_addr_i[11:0] == 12'hf0)
            trig_d[31:0] = cfg_wdata_i;
        if (accepted && cfg_we_i && cfg_addr_i[11:0] == 12'hf4)
            trig_d[63:32] = cfg_wdata_i;
        if (!rst_n) begin
            expected_d = '0;
            expected_d[1] = 1'b1;
            trig_d = '0;
        end
    end

    initial begin
        expected_q = '0;
        expected_q[1] = 1'b1;
        trig_q = '0;
    end
    always @(posedge clk) begin
        if (defined) begin
            EVT_OUT: assert (evt_o[0] == 1'b0 && evt_o[1] == 1'b1 &&
                evt_o[3] == 1'b0 && evt_o[4] == expected_q[4] &&
                (evt_o & ~((128'b1 << 0) | (128'b1 << 1) |
                    (128'b1 << 3) | (128'b1 << 4) |
                    (128'hf << USER_BASE))) ==
                (expected_q & ~((128'b1 << 0) | (128'b1 << 1) |
                    (128'b1 << 3) | (128'b1 << 4) |
                    (128'hf << USER_BASE))));
            EVT_GEN: assert (evt_o[USER_BASE +: 4] == expected_q[USER_BASE +: 4]);
        end
        expected_q <= expected_d;
        trig_q <= trig_d;
    end
endmodule

module oxd_evt_status_checks #(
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
    localparam logic [19:0] A_STATUS_BASE = 20'h00200;
    logic defined, accepted;
    logic [NUM_EVT-1:0] sticky_q, sticky_d;
    logic [31:0] expected_q, expected_d;
    logic status_read_q, status_read_d;
    oxd_formal_reset_history rh(.clk(clk), .rst_n(rst_n), .defined_o(defined));
    oxd_cfg_port_checks #(.FIXED_ACK(1'b1), .CHECK_RULES(1'b0), .DECODE_BITS(12), .NUM_RANGE(1),
        .ADDR_FIRST('{0}), .ADDR_LAST('{32'hffc})) cfg (
        .clk(clk), .rst_n(rst_n), .defined(defined),
        .cfg_req_i(cfg_req_i), .cfg_we_i(cfg_we_i), .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i), .cfg_ack_o(cfg_ack_o),
        .cfg_rdata_o(cfg_rdata_o), .accepted_o(accepted)
    );

    always_comb begin
        logic [NUM_EVT-1:0] clear_mask;
        clear_mask = '0;
        if (accepted && cfg_we_i && cfg_addr_i[11:0] == 12'h200)
            clear_mask[31:0] = cfg_wdata_i;
        if (accepted && cfg_we_i && cfg_addr_i[11:0] == 12'h204)
            clear_mask[63:32] = cfg_wdata_i;
        if (accepted && cfg_we_i && cfg_addr_i[11:0] == 12'h208)
            clear_mask[95:64] = cfg_wdata_i;
        if (accepted && cfg_we_i && cfg_addr_i[11:0] == 12'h20c)
            clear_mask[127:96] = cfg_wdata_i;
        sticky_d = evt_o | (sticky_q & ~clear_mask);
        expected_d = 32'b0;
        status_read_d = 1'b0;
        if (accepted && !cfg_we_i) begin
            if (cfg_addr_i[11:0] == 12'h200) begin expected_d = sticky_q[31:0]; status_read_d = 1'b1; end
            if (cfg_addr_i[11:0] == 12'h204) begin expected_d = sticky_q[63:32]; status_read_d = 1'b1; end
            if (cfg_addr_i[11:0] == 12'h208) begin expected_d = sticky_q[95:64]; status_read_d = 1'b1; end
            if (cfg_addr_i[11:0] == 12'h20c) begin expected_d = sticky_q[127:96]; status_read_d = 1'b1; end
            if (cfg_addr_i[11:0] == 12'h210) begin expected_d = 32'b0; status_read_d = 1'b1; end
            if (cfg_addr_i[11:0] == 12'h214) begin expected_d = 32'b0; status_read_d = 1'b1; end
        end
        if (!rst_n) begin
            sticky_d = '0;
            expected_d = '0;
            status_read_d = 1'b0;
        end
    end
    initial begin
        sticky_q = '0;
        expected_q = '0;
        status_read_q = 1'b0;
    end
    always @(posedge clk) begin
        if (defined) begin
            EVT_STATUS_RD: assert (!(status_read_q && cfg_ack_o) ||
                cfg_rdata_o == expected_q);
        end
        sticky_q <= sticky_d;
        expected_q <= expected_d;
        status_read_q <= status_read_d;
    end
endmodule

module oxd_evt_timer_checks #(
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
    localparam logic [19:0] A_TIMER_CONTROL = 20'h00000;
    localparam logic [19:0] A_TIMER_LOW = 20'h000f8;
    localparam logic [19:0] A_TIMER_HIGH = 20'h000fc;
    logic defined, accepted;
    logic [63:0] timer_ref_q, timer_ref_d;
    logic [7:0] rst_evt_q, rst_evt_d;
    logic [31:0] low_q, low_d, high_q, high_d;
    logic timer_clear_d;
    logic low_read_q, low_read_d, high_read_q, high_read_d;
    oxd_formal_reset_history rh(.clk(clk), .rst_n(rst_n), .defined_o(defined));
    oxd_cfg_port_checks #(.FIXED_ACK(1'b1), .CHECK_RULES(1'b0),
        .DECODE_BITS(12), .NUM_RANGE(1), .ADDR_FIRST('{0}),
        .ADDR_LAST('{32'hffc})) cfg (
        .clk(clk), .rst_n(rst_n), .defined(defined),
        .cfg_req_i(cfg_req_i), .cfg_we_i(cfg_we_i), .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i), .cfg_ack_o(cfg_ack_o),
        .cfg_rdata_o(cfg_rdata_o), .accepted_o(accepted)
    );
    always_comb begin
        rst_evt_d = rst_evt_q;
        if (accepted && cfg_we_i && cfg_addr_i[11:0] == A_TIMER_CONTROL[11:0])
            rst_evt_d = cfg_wdata_i[15:8];
        timer_clear_d = accepted && cfg_we_i && cfg_addr_i[11:0] == A_TIMER_CONTROL[11:0] && cfg_wdata_i[31];
        if ((rst_evt_q != 0) && (int'(rst_evt_q) < NUM_EVT))
            timer_clear_d = timer_clear_d || evt_o[rst_evt_q[6:0]];
        timer_ref_d = timer_ref_q + 64'd1;
        if (!rst_n || timer_clear_d)
            timer_ref_d = 64'b0;
        low_d = low_q;
        high_d = high_q;
        low_read_d = 1'b0;
        high_read_d = 1'b0;
        if (accepted && !cfg_we_i && cfg_addr_i[11:0] == A_TIMER_LOW[11:0]) begin
            low_d = timer_o[31:0];
            high_d = timer_o[63:32];
            low_read_d = 1'b1;
        end
        if (accepted && !cfg_we_i && cfg_addr_i[11:0] == A_TIMER_HIGH[11:0]) begin
            high_read_d = 1'b1;
        end
        if (!rst_n) begin
            rst_evt_d = '0;
            timer_clear_d = 1'b0;
            low_d = '0;
            high_d = '0;
        end
    end
    initial begin
        timer_ref_q = '0; rst_evt_q = '0;
        low_q = '0; high_q = '0; low_read_q = 1'b0; high_read_q = 1'b0;
    end
    always @(posedge clk) begin
        if (defined) begin
            EVT_TIMER: assert (timer_o == timer_ref_q);
            EVT_TIMER_RD: assert ((!low_read_q || !cfg_ack_o || cfg_rdata_o == low_q) &&
                (!high_read_q || !cfg_ack_o || cfg_rdata_o == high_q));
        end
        timer_ref_q <= timer_ref_d;
        rst_evt_q <= rst_evt_d;
        low_q <= low_d; high_q <= high_d;
        low_read_q <= low_read_d; high_read_q <= high_read_d;
    end
endmodule

module oxd_evt_reg_checks #(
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
    localparam logic [19:0] A_TIMER_CONTROL = 20'h00000;
    localparam logic [19:0] A_EVENT_GENERATE = 20'h00008;
    localparam logic [19:0] A_TRIG_LOW = 20'h000f0;
    localparam logic [19:0] A_TRIG_HIGH = 20'h000f4;
    logic defined, accepted;
    logic [63:0] trig_q, trig_d;
    logic [7:0] rst_evt_q, rst_evt_d;
    logic [31:0] expected_q, expected_d;
    logic read_q, read_d;
    oxd_formal_reset_history rh(.clk(clk), .rst_n(rst_n), .defined_o(defined));
    oxd_cfg_port_checks #(.FIXED_ACK(1'b1), .CHECK_RULES(1'b0), .DECODE_BITS(12), .NUM_RANGE(1),
        .ADDR_FIRST('{0}), .ADDR_LAST('{32'hffc})) cfg (
        .clk(clk), .rst_n(rst_n), .defined(defined),
        .cfg_req_i(cfg_req_i), .cfg_we_i(cfg_we_i), .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i), .cfg_ack_o(cfg_ack_o),
        .cfg_rdata_o(cfg_rdata_o), .accepted_o(accepted)
    );
    always_comb begin
        trig_d = trig_q;
        rst_evt_d = rst_evt_q;
        expected_d = 32'b0;
        read_d = accepted && !cfg_we_i &&
            !((cfg_addr_i[11:0] >= 12'h200 && cfg_addr_i[11:0] < 12'h218) ||
              cfg_addr_i[11:0] == 12'h0f8 || cfg_addr_i[11:0] == 12'h0fc);
        if (accepted && cfg_we_i && cfg_addr_i[11:0] == A_TIMER_CONTROL[11:0])
            rst_evt_d = cfg_wdata_i[15:8];
        if (accepted && cfg_we_i && cfg_addr_i[11:0] == A_TRIG_LOW[11:0])
            trig_d[31:0] = cfg_wdata_i;
        if (accepted && cfg_we_i && cfg_addr_i[11:0] == A_TRIG_HIGH[11:0])
            trig_d[63:32] = cfg_wdata_i;
        if (accepted && !cfg_we_i) begin
            if (cfg_addr_i[11:0] == A_TIMER_CONTROL[11:0]) begin
                expected_d = {16'b0, rst_evt_q, 8'b0};
                read_d = 1'b1;
            end
            if (cfg_addr_i[11:0] == A_EVENT_GENERATE[11:0]) begin
                expected_d = 32'b0;
                read_d = 1'b1;
            end
            if (cfg_addr_i[11:0] == A_TRIG_LOW[11:0]) begin
                expected_d = trig_q[31:0];
                read_d = 1'b1;
            end
            if (cfg_addr_i[11:0] == A_TRIG_HIGH[11:0]) begin
                expected_d = trig_q[63:32];
                read_d = 1'b1;
            end
        end
        if (!rst_n) begin trig_d = '0; rst_evt_d = '0; expected_d = '0; read_d = 1'b0; end
    end
    initial begin trig_q = '0; rst_evt_q = '0; expected_q = '0; read_q = 1'b0; end
    always @(posedge clk) begin
        if (defined)
            EVT_REG: assert (!(read_q && cfg_ack_o) || cfg_rdata_o == expected_q);
        trig_q <= trig_d; rst_evt_q <= rst_evt_d; expected_q <= expected_d; read_q <= read_d;
    end
endmodule

`ifdef CFG_TASK
bind oxd_evt oxd_evt_cfg_checks #(.NUM_EVT(NUM_EVT), .USER_BASE(USER_BASE)) contract (.*);
`elsif EVENT_TASK
bind oxd_evt oxd_evt_event_checks #(.NUM_EVT(NUM_EVT), .USER_BASE(USER_BASE)) contract (.*);
`elsif STATUS_TASK
bind oxd_evt oxd_evt_status_checks #(.NUM_EVT(NUM_EVT), .USER_BASE(USER_BASE)) contract (.*);
`elsif TIMER_TASK
bind oxd_evt oxd_evt_timer_checks #(.NUM_EVT(NUM_EVT), .USER_BASE(USER_BASE)) contract (.*);
`elsif REGISTER_TASK
bind oxd_evt oxd_evt_reg_checks #(.NUM_EVT(NUM_EVT), .USER_BASE(USER_BASE)) contract (.*);
`elsif ALL_CHECKS
bind oxd_evt oxd_evt_cfg_checks #(.NUM_EVT(NUM_EVT), .USER_BASE(USER_BASE)) cfg_contract (.*);
bind oxd_evt oxd_evt_event_checks #(.NUM_EVT(NUM_EVT), .USER_BASE(USER_BASE)) event_contract (.*);
bind oxd_evt oxd_evt_status_checks #(.NUM_EVT(NUM_EVT), .USER_BASE(USER_BASE)) status_contract (.*);
bind oxd_evt oxd_evt_timer_checks #(.NUM_EVT(NUM_EVT), .USER_BASE(USER_BASE)) timer_contract (.*);
bind oxd_evt oxd_evt_reg_checks #(.NUM_EVT(NUM_EVT), .USER_BASE(USER_BASE)) reg_contract (.*);
`endif
/* verilator lint_on DECLFILENAME */
