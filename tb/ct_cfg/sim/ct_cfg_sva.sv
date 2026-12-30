// Assertions on the ports. The macros are described in tb/lib/sim/oxd_sva_pkg.sv.
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
module ct_cfg_sva #(
    parameter int NUM_T = 13
) (
    input logic clk,
    input logic rst_n,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o,
    input logic cfg_err_o,
    input logic cp_req_i,
    input logic cp_we_i,
    input logic [19:0] cp_addr_i,
    input logic [31:0] cp_wdata_i,
    input logic cp_ack_o,
    input logic [31:0] cp_rdata_o,
    input logic cp_err_o,
    input logic bus_req_i,
    input logic bus_we_i,
    input logic [19:0] bus_addr_i,
    input logic [31:0] bus_wdata_i,
    input logic bus_ack_o,
    input logic [31:0] bus_rdata_o,
    input logic [NUM_T-1:0] t_req_o,
    input logic t_we_o,
    input logic [19:0] t_addr_o,
    input logic [31:0] t_wdata_o,
    input logic [NUM_T-1:0] t_ack_i,
    input logic [NUM_T-1:0][31:0] t_rdata_i
);
    bit failed = 1'b0;
    bit defined;
    initial defined = 1'b0;

    wire [2:0] request = {bus_req_i, cp_req_i, cfg_req_i};
    wire [2:0] ack = {bus_ack_o, cp_ack_o, cfg_ack_o};
    wire [2:0] write_en = {bus_we_i, cp_we_i, cfg_we_i};
    wire [2:0][19:0] address = {bus_addr_i, cp_addr_i, cfg_addr_i};
    wire [2:0][31:0] write_data = {bus_wdata_i, cp_wdata_i, cfg_wdata_i};
    wire [2:0][31:0] read_data = {bus_rdata_o, cp_rdata_o, cfg_rdata_o};

    function automatic logic [NUM_T-1:0] lanes(input logic [19:0] addr);
        logic [17:0] word_addr;
        logic [NUM_T-1:0] mask;
        word_addr = addr[19:2];
        mask = '0;
        mask[0] = word_addr inside {[18'h00000:18'h03fff], 18'h05804};
        mask[1] = word_addr inside {[18'h07c00:18'h07c4b], [18'h10000:18'h10fff]};
        mask[2] = word_addr inside {[18'h07400:18'h0747f]};
        mask[3] = word_addr inside {[18'h07480:18'h077ff]};
        mask[4] = word_addr inside {[18'h08000:18'h08fff], 18'h0d81c};
        mask[5] = word_addr inside {[18'h0c000:18'h0c53f], [18'h0c580:18'h0cbff]};
        mask[6] = word_addr == 18'h0d818;
        mask[7] = word_addr inside {[18'h0d000:18'h0d3ff]};
        mask[8] = word_addr inside {[18'h0c540:18'h0c57f]};
        mask[9] = word_addr inside {[18'h05000:18'h053ff]};
        mask[10] = word_addr inside {[18'h04400:18'h0443f]};
        mask[11] = word_addr inside {[18'h0fc00:18'h0ffcb], [18'h0ffcd:18'h0ffff]};
        mask[12] = word_addr == 18'h0ffcc;
        return mask;
    endfunction

    // Reconstruct response windows from input history. The reservation is a
    // one-hot token. Rotate it by isolating the first request in a doubled ring.
    logic [2:0] token_q, start_q, due_q, read_due_q;
    logic [NUM_T-1:0] route_q;
    logic target_sampled_q, read_access_q;
    logic [31:0] reply_q;
    logic [NUM_T-1:0] grant_route;
    logic grant_read;
    wire [2:0] eligible = request & ~due_q;
    wire [5:0] ring = {eligible, eligible};
    wire [5:0] first = ring & ~(ring - {3'b0, start_q});
    wire [2:0] grant = first[5:3] | first[2:0];
    wire dispatch = !(|token_q) && (|grant);
    wire finish = (|token_q) && (!(|route_q) || (|(route_q & t_ack_i)));

    logic [NUM_T-1:0] legal_target_ack;
    logic [31:0] target_reply;
    logic bad_target_data;
    always_comb begin
        grant_route = '0;
        grant_read = 1'b0;
        for (int src = 0; src < 3; src++) begin
            if (grant[src]) begin
                grant_route |= lanes(address[src]);
                grant_read = !write_en[src];
            end
        end
        legal_target_ack = target_sampled_q ? route_q : '0;
        target_reply = '0;
        bad_target_data = 1'b0;
        for (int lane = 0; lane < NUM_T; lane++) begin
            if (read_access_q && legal_target_ack[lane] && t_ack_i[lane])
                target_reply |= t_rdata_i[lane];
            else if (|t_rdata_i[lane])
                bad_target_data = 1'b1;
        end
    end

    // A source entering with req high owns its inputs until its reply, even
    // while the tile is servicing another source.
    logic [2:0] held_q;
    logic [2:0][52:0] payload_q;
    logic bad_hold;
    always_comb begin
        bad_hold = 1'b0;
        for (int src = 0; src < 3; src++) begin
            if (held_q[src] &&
                (!request[src] || payload_q[src] != {write_en[src], address[src], write_data[src]}))
                bad_hold = 1'b1;
        end
    end
    wire bad_target = (|(t_ack_i & ~legal_target_ack)) || bad_target_data;

    // For each waiting source, remember which other sources have completed
    // during the same request. Only input-derived response slots count.
    logic [2:0][2:0] passed_q;
    logic fair;
    always_comb begin
        fair = 1'b1;
        for (int src = 0; src < 3; src++) begin
            if ((held_q[src] || (rst_n && eligible[src])) && (|due_q)) begin
                if (|(ack & passed_q[src] & ~(3'b001 << src)))
                    fair = 1'b0;
                if ($countones(passed_q[src] & ~(3'b001 << src)) == 2 && !ack[src])
                    fair = 1'b0;
            end
        end
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            defined <= 1'b1;
            token_q <= '0;
            start_q <= 3'b001;
            route_q <= '0;
            due_q <= '0;
            read_due_q <= '0;
            read_access_q <= 1'b0;
            reply_q <= '0;
            target_sampled_q <= 1'b0;
            held_q <= '0;
            payload_q <= '0;
            passed_q <= '0;
        end else if (defined) begin
            if (bad_hold || bad_target)
                defined <= 1'b0;
            due_q <= finish ? token_q : '0;
            read_due_q <= finish && read_access_q ? token_q : '0;
            reply_q <= target_reply;
            target_sampled_q <= |route_q;

            if (dispatch) begin
                token_q <= grant;
                start_q <= {grant[1:0], grant[2]};
                route_q <= grant_route;
                read_access_q <= grant_read && (|grant_route);
            end else if (finish) begin
                token_q <= '0;
                route_q <= '0;
                read_access_q <= 1'b0;
                target_sampled_q <= 1'b0;
            end

            held_q <= eligible;
            for (int src = 0; src < 3; src++) begin
                payload_q[src] <= {write_en[src], address[src], write_data[src]};
                if (!eligible[src])
                    passed_q[src] <= '0;
                else if (|due_q)
                    passed_q[src] <= passed_q[src] | ack;
            end
        end
    end

    logic [2:0][31:0] expected_read;
    logic idle_read_zero;
    always_comb begin
        idle_read_zero = 1'b1;
        for (int src = 0; src < 3; src++) begin
            expected_read[src] = read_due_q[src] ? reply_q : '0;
            if (!due_q[src] && (|read_data[src]))
                idle_read_zero = 1'b0;
        end
    end

    wire [52:0] target_payload = {t_we_o, t_addr_o, t_wdata_o};
    `OXD_ASSERT(CFGM_ACK, 1'b1, ack == due_q && idle_read_zero)
    `OXD_ASSERT(CFGM_ERR, 1'b1, !(cfg_err_o || cp_err_o))
    `OXD_ASSERT(CFGM_IDLE_OUT, !(|route_q),
                $past(rst_n) ? $stable(target_payload) : target_payload == '0)
    `OXD_ASSERT(CFGM_ONE, 1'b1, $onehot0(t_req_o))
    `OXD_ASSERT(CFGM_FAIR, |due_q, fair)
    `OXD_ASSERT(CFG_ACK, 1'b1, (ack & ~held_q) == '0 &&
                (ack & $past(ack)) == '0 && (due_q & ~ack) == '0)
    `OXD_ASSERT(CFG_RDATA, 1'b1, read_data == expected_read)
    `OXD_ASSERT(CFG_ENV_ADDR_TARGET, |route_q, t_addr_o[1:0] == '0 && lanes(t_addr_o) == route_q)
    `OXD_ENV(CFGM_ENV_T, 1'b1, !bad_target)
    `OXD_ENV(CFG_ENV_HOLD, rst_n && (|held_q), !bad_hold)
endmodule

bind ct_cfg ct_cfg_sva #(.NUM_T(NUM_T)) sva (.*);
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
