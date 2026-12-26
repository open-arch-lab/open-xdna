module oxd_evt_sva (
    input logic clk,
    input logic rst_n,
    input logic [19:0] cfg_addr_i,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o,
    input logic [31:0] cfg_wdata_i,
    input logic [63:0] timer_o
);
    localparam logic [11:0] TIMER_LOW = 12'h0F8;
    localparam logic [11:0] TIMER_HIGH = 12'h0FC;
    logic defined_q;
    logic bad_q;
    logic previous_rst_q;
    logic [63:0] previous_timer_q;
    logic [63:0] low_timer_q;
    logic low_valid_q;
    logic low_pending_q;
    logic high_pending_q;
    logic pending_q;
    logic pending_we_q;
    logic [19:0] pending_addr_q;
    logic [31:0] pending_data_q;
    logic [31:0] low_hits;
    logic [31:0] high_hits;
    logic [31:0] increment_hits;
    logic [31:0] reset_hits;
    logic [31:0] low_errors;
    logic [31:0] high_errors;
    logic [31:0] increment_errors;
    logic [31:0] reset_errors;
    logic timer_set;
    string sva_select;
    logic violation_now;

    initial begin
        defined_q = 1'b0;
        bad_q = 1'b0;
        previous_rst_q = 1'b1;
        previous_timer_q = '0;
        low_timer_q = '0;
        low_valid_q = 1'b0;
        low_pending_q = 1'b0;
        high_pending_q = 1'b0;
        pending_q = 1'b0;
        pending_we_q = 1'b0;
        pending_addr_q = '0;
        pending_data_q = '0;
        low_hits = '0;
        high_hits = '0;
        increment_hits = '0;
        reset_hits = '0;
        low_errors = '0;
        high_errors = '0;
        increment_errors = '0;
        reset_errors = '0;
        timer_set = 1'b0;
        if (!$value$plusargs("sva=%s", sva_select))
            sva_select = "";
    end

    function automatic logic enabled(input string name);
        enabled = (sva_select == "") || (sva_select == name);
    endfunction

    function automatic logic address_is(input logic [11:0] address);
        address_is = (cfg_addr_i[11:0] | ({4'b0, cfg_addr_i[19:12]} & 12'b0)) == address;
    endfunction

    always_comb begin
        violation_now = 1'b0;
        if (cfg_req_i && cfg_addr_i[1:0] != 2'b0)
            violation_now = 1'b1;
        if (pending_q &&
                {cfg_req_i, cfg_we_i, cfg_addr_i, cfg_wdata_i} !=
                {1'b1, pending_we_q, pending_addr_q, pending_data_q})
            violation_now = 1'b1;
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            defined_q <= 1'b1;
            bad_q <= 1'b0;
            previous_rst_q <= 1'b0;
            previous_timer_q <= timer_o;
            low_timer_q <= '0;
            low_valid_q <= 1'b0;
            low_pending_q <= 1'b0;
            high_pending_q <= 1'b0;
            pending_q <= 1'b0;
        end else begin
            if (defined_q && !bad_q && enabled("EVT_TIMER_OUT")) begin
                if (previous_rst_q == 1'b0) begin
                    reset_hits <= reset_hits + 1'b1;
                    if (timer_o != 0) begin
                        reset_errors <= reset_errors + 1'b1;
                        $display("SVA EVT_TIMER_OUT reset successor is not zero");
                        $fatal(1, "SVA EVT_TIMER_OUT");
                    end
                end else if (!timer_set) begin
                    increment_hits <= increment_hits + 1'b1;
                    if (timer_o != previous_timer_q + 64'd1 && timer_o != 0) begin
                        increment_errors <= increment_errors + 1'b1;
                        $display("SVA EVT_TIMER_OUT timer did not increment");
                        $fatal(1, "SVA EVT_TIMER_OUT");
                    end
                end
                if (cfg_ack_o && low_pending_q) begin
                    low_hits <= low_hits + 1'b1;
                    if (cfg_rdata_o != low_timer_q[31:0]) begin
                        low_errors <= low_errors + 1'b1;
                        $display("SVA EVT_TIMER_OUT TIMER_LOW readback mismatch");
                        $fatal(1, "SVA EVT_TIMER_OUT");
                    end
                end
                if (cfg_ack_o && high_pending_q) begin
                    high_hits <= high_hits + 1'b1;
                    if (cfg_rdata_o != (low_valid_q ? low_timer_q[63:32] : 32'b0)) begin
                        high_errors <= high_errors + 1'b1;
                        $display("SVA EVT_TIMER_OUT TIMER_HIGH readback mismatch");
                        $fatal(1, "SVA EVT_TIMER_OUT");
                    end
                end
            end

            bad_q <= bad_q || violation_now;
            previous_rst_q <= 1'b1;
            previous_timer_q <= timer_o;
            low_pending_q <= 1'b0;
            high_pending_q <= 1'b0;
            if (cfg_req_i && !cfg_ack_o && !cfg_we_i && address_is(TIMER_LOW)) begin
                low_timer_q <= timer_o;
                low_valid_q <= 1'b1;
                low_pending_q <= 1'b1;
            end
            if (cfg_req_i && !cfg_ack_o && !cfg_we_i && address_is(TIMER_HIGH))
                high_pending_q <= 1'b1;
            pending_q <= cfg_req_i && !cfg_ack_o;
            if (cfg_req_i && !cfg_ack_o) begin
                pending_we_q <= cfg_we_i;
                pending_addr_q <= cfg_addr_i;
                pending_data_q <= cfg_wdata_i;
            end
        end
    end
endmodule

bind oxd_evt oxd_evt_sva pin_checks (
    .clk(clk),
    .rst_n(rst_n),
    .cfg_addr_i(cfg_addr_i),
    .cfg_req_i(cfg_req_i),
    .cfg_we_i(cfg_we_i),
    .cfg_ack_o(cfg_ack_o),
    .cfg_rdata_o(cfg_rdata_o),
    .cfg_wdata_i(cfg_wdata_i),
    .timer_o(timer_o)
);
