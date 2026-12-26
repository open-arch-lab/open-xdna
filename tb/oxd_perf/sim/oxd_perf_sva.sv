/* Pin-only environment assertion for oxd_perf events and its configuration port. */
module oxd_perf_sva #(
    parameter int NUM_EVT = 128
) (
    input logic clk,
    input logic rst_n,
    input logic [NUM_EVT-1:0] evt_i,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o
);
    logic defined_q;
    logic bad_q;
    wire event_violation = rst_n && evt_i[0];
    wire unused_evt = |evt_i[NUM_EVT-1:1];
    logic cfg_env_violation;
    logic [31:0] hit_evt;
    logic [31:0] violation_evt;
    string selected_sva;

    function automatic logic enabled(input string rule);
        enabled = (selected_sva == "") || (selected_sva == rule);
    endfunction

    wire check_now = defined_q && rst_n && !bad_q;

    cfg_port_sva #(
        .FIXED_ACK(1'b1),
        .DECODE_BITS(8),
        .NUM_RANGE(1),
        .ADDR_FIRST('{0:32'h0, default:32'h0}),
        .ADDR_LAST('{0:32'hfc, default:32'h0})
    ) cfg_checks (
        .clk(clk),
        .rst_n(rst_n),
        .cfg_req_i(cfg_req_i),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(cfg_ack_o),
        .cfg_rdata_o(cfg_rdata_o),
        .other_violation_i(event_violation),
        .env_violation_o(cfg_env_violation)
    );

    initial begin
        defined_q = 1'b0;
        bad_q = 1'b0;
        hit_evt = '0;
        violation_evt = '0;
        selected_sva = "";
        void'($value$plusargs("sva=%s", selected_sva));
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            defined_q <= 1'b1;
            bad_q <= 1'b0;
        end else begin
            if (event_violation && !bad_q)
                violation_evt <= violation_evt + 1'b1;
            if (event_violation || cfg_env_violation)
                bad_q <= 1'b1;
        end
        if (check_now && enabled("PERF_ENV_EVT0")) begin
            hit_evt <= hit_evt + 1'b1;
        end
    end

    a_PERF_ENV_EVT0: assert property (@(posedge clk)
        check_now && enabled("PERF_ENV_EVT0") |-> !event_violation)
        else begin $display("SVA ERROR PERF_ENV_EVT0"); end
endmodule

bind oxd_perf oxd_perf_sva #(.NUM_EVT(NUM_EVT)) pin_checks (
    .clk(clk), .rst_n(rst_n), .evt_i(evt_i),
    .cfg_req_i(cfg_req_i), .cfg_we_i(cfg_we_i), .cfg_addr_i(cfg_addr_i),
    .cfg_wdata_i(cfg_wdata_i), .cfg_ack_o(cfg_ack_o), .cfg_rdata_o(cfg_rdata_o));
