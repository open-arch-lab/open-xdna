/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
module ct_cfg #(
    parameter int NUM_T = 13
) (
    input logic clk,
    input logic rst_n,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic cfg_err_o,
    input logic cp_req_i,
    input logic cp_we_i,
    input logic [19:0] cp_addr_i,
    input logic [31:0] cp_wdata_i,
    output logic cp_ack_o,
    output logic [31:0] cp_rdata_o,
    output logic cp_err_o,
    input logic bus_req_i,
    input logic bus_we_i,
    input logic [19:0] bus_addr_i,
    input logic [31:0] bus_wdata_i,
    output logic bus_ack_o,
    output logic [31:0] bus_rdata_o,
    output logic [NUM_T-1:0] t_req_o,
    output logic t_we_o,
    output logic [19:0] t_addr_o,
    output logic [31:0] t_wdata_o,
    input logic [NUM_T-1:0] t_ack_i,
    input logic [NUM_T-1:0][31:0] t_rdata_i
);
    if (NUM_T != 13) begin : gen_invalid_num_t
        $fatal(1, "NUM_T must be one of 13");
    end

    typedef enum logic [1:0] {IDLE, TARGET, UNMAPPED} state_t;
    state_t state_q;
    logic [1:0] cursor_q, source_q, choice;
    logic [2:0] request;
    logic command_we;
    logic [19:0] command_addr;
    logic [31:0] command_data;
    logic [NUM_T-1:0] route;
    logic target_done;
    logic [31:0] read_data;

`ifdef BUG_ERR_ON_READ
    assign cfg_err_o = cfg_ack_o && cfg_rdata_o[29];
`else
    assign cfg_err_o = 1'b0;
`endif
    assign cp_err_o = 1'b0;

    always_comb begin
        request = {bus_req_i && !bus_ack_o, cp_req_i && !cp_ack_o, cfg_req_i && !cfg_ack_o};
`ifdef BUG_REACCEPT_MAP
        if (cfg_ack_o && cfg_req_i && cfg_addr_i[19:12] == 8'h14)
            request[0] = 1'b1;
`endif
`ifdef BUG_REACCEPT_HOLE
        if (cp_ack_o && cp_req_i && cp_addr_i[19:12] == 8'h44)
            request[1] = 1'b1;
`endif
        case (cursor_q)
            2'd0: choice = request[0] ? 2'd0 : request[1] ? 2'd1 : 2'd2;
            2'd1: choice = request[1] ? 2'd1 : request[2] ? 2'd2 : 2'd0;
            default: choice = request[2] ? 2'd2 : request[0] ? 2'd0 : 2'd1;
        endcase
`ifdef BUG_PICK_WRAP
        if (cursor_q == 2'd0 && request == 3'b110)
            choice = 2'd2;
`endif
        case (choice)
            2'd0: {command_we, command_addr, command_data} = {cfg_we_i, cfg_addr_i, cfg_wdata_i};
            2'd1: {command_we, command_addr, command_data} = {cp_we_i, cp_addr_i, cp_wdata_i};
            default: {command_we, command_addr, command_data} = {bus_we_i, bus_addr_i, bus_wdata_i};
        endcase

        route = '0;
        casez (command_addr[19:12])
            8'b0000_????: route[0] = 1'b1;
            8'h11: route[10] = command_addr[11:8] == 4'h0;
            8'h14: route[9] = 1'b1;
            8'h16: route[0] = command_addr[11:2] == 10'h004;
            8'h1d: begin
                route[2] = command_addr[11:9] == 3'b000;
                route[3] = command_addr[11:9] != 3'b000;
            end
            8'h1f: route[1] = command_addr[11:4] <= 8'h12;
            8'b0010_00??: route[4] = 1'b1;
            8'h30, 8'h31, 8'h32: begin
                route[8] = command_addr[19:8] == 12'h315;
                route[5] = !route[8];
            end
            8'h34: route[7] = 1'b1;
            8'h36: begin
                route[6] = command_addr[11:2] == 10'h018;
                route[4] = command_addr[11:2] == 10'h01c;
            end
            8'h3f: begin
                route[12] = command_addr[11:2] == 10'h3cc;
                route[11] = !route[12];
            end
            8'b0100_00??: route[1] = 1'b1;
            default: route = '0;
        endcase
`ifdef BUG_MAP_PERF_LAST
        if (command_addr[19:2] == 18'h0c57f) begin
            route[8] = 1'b0;
            route[5] = 1'b1;
        end
`endif
`ifdef BUG_MULTI_NOC
        if (route[12] && command_we)
            route[0] = 1'b1;
`endif
    end

    always_comb begin
        target_done = 1'b0;
        read_data = '0;
        for (int k = 0; k < NUM_T; k++) begin
            if (t_req_o[k] && t_ack_i[k]) begin
                target_done = 1'b1;
                if (!t_we_o)
                    read_data = t_rdata_i[k];
            end
        end
    end

`ifdef BUG_ABORT_RESPONSE
    logic aborted_cfg_q;
    always_ff @(posedge clk)
        aborted_cfg_q <= !rst_n && state_q == TARGET && source_q == 2'd0 && t_req_o[1];
`endif

    always_ff @(posedge clk) begin
        cfg_ack_o <= 1'b0;
        cp_ack_o <= 1'b0;
        bus_ack_o <= 1'b0;
        cfg_rdata_o <= '0;
        cp_rdata_o <= '0;
        bus_rdata_o <= '0;
`ifdef BUG_RDATA_AFTER_ACK
        if (cp_ack_o && cp_rdata_o[20])
            cp_rdata_o <= cp_rdata_o;
`endif

        if (!rst_n) begin
            state_q <= IDLE;
            cursor_q <= '0;
            source_q <= '0;
            t_req_o <= '0;
            t_we_o <= 1'b0;
            t_addr_o <= '0;
            t_wdata_o <= '0;
`ifdef BUG_RST_WAIT
            if (state_q == TARGET && t_we_o)
                t_req_o <= t_req_o;
`endif
        end else if (state_q == IDLE) begin
            if (|request) begin
                source_q <= choice;
                cursor_q <= choice == 2'd2 ? 2'd0 : choice + 2'd1;
`ifdef BUG_FAIR_SKIP_CP
                if (choice == 2'd0 && command_we)
                    cursor_q <= 2'd2;
`endif
                if (|route) begin
                    state_q <= TARGET;
                    t_req_o <= route;
                    t_we_o <= command_we;
                    t_addr_o <= {command_addr[19:2], 2'b00};
                    t_wdata_o <= command_data;
`ifdef BUG_REQ_ADDR
                    if (choice == 2'd1 && command_we)
                        t_addr_o[4] <= !command_addr[4];
`endif
`ifdef BUG_REQ_WDATA_BIT
                    if (choice == 2'd2 && !command_we)
                        t_wdata_o[31] <= !command_data[31];
`endif
`ifdef BUG_REQ_UNALIGNED
                    if (choice == 2'd2 && command_we)
                        t_addr_o[1] <= command_addr[1];
`endif
`ifdef BUG_LOST_TARGET_START
                    if (t_req_o[0] && route[0])
                        t_req_o <= '0;
`endif
                end else begin
                    state_q <= UNMAPPED;
`ifdef BUG_IDLE_ADDR_ON_HOLE
                    t_addr_o <= {command_addr[19:2], 2'b00};
`endif
`ifdef BUG_RAZ_WI_TARGET
                    if (command_we && command_addr[19:12] == 8'h44)
                        t_req_o[0] <= 1'b1;
`endif
                end
            end
`ifdef BUG_REQ_WHILE_IDLE
            else if (t_we_o && !cfg_ack_o && !cp_ack_o && !bus_ack_o) begin
                t_req_o[0] <= 1'b1;
            end
`endif
`ifdef BUG_REPEAT_TARGET
            else if (bus_ack_o && t_addr_o[19:12] == 8'h40) begin
                t_req_o[1] <= 1'b1;
            end
`endif
`ifdef BUG_LOST_TARGET_START
            else if (t_we_o && t_addr_o[19:16] == 4'h0) begin
                t_req_o[0] <= 1'b1;
            end
`endif
`ifdef BUG_ACK_WITHOUT_REQUEST
            if (bus_ack_o && !cfg_req_i && t_addr_o[19:12] == 8'h40)
                cfg_ack_o <= 1'b1;
`endif
`ifdef BUG_ABORT_RESPONSE
            if (aborted_cfg_q)
                cfg_ack_o <= 1'b1;
`endif
        end else if (state_q == UNMAPPED || target_done) begin
            state_q <= IDLE;
            t_req_o <= '0;
`ifdef BUG_REQ_LINGER
            if (state_q == TARGET && source_q == 2'd2 && t_we_o)
                t_req_o <= t_req_o;
`endif
`ifdef BUG_IDLE_WDATA_ON_HOLE
            if (state_q == UNMAPPED && source_q == 2'd1)
                t_wdata_o[17] <= !t_wdata_o[17];
`endif
            case (source_q)
                2'd0: begin
                    cfg_ack_o <= 1'b1;
                    cfg_rdata_o <= read_data;
`ifdef BUG_RDATA_ON_WRITE
                    if (state_q == TARGET && t_we_o)
                        cfg_rdata_o[21] <= t_wdata_o[21];
`endif
                end
                2'd1: begin
                    cp_ack_o <= 1'b1;
                    cp_rdata_o <= read_data;
`ifdef BUG_NONE_DROP_ACK
                    if (state_q == UNMAPPED)
                        cp_ack_o <= 1'b0;
`endif
`ifdef BUG_DONE_MSB
                    if (state_q == TARGET && !t_we_o)
                        cp_rdata_o[31] <= !read_data[31];
`endif
`ifdef BUG_RAZ_WI_READ
                    if (state_q == UNMAPPED)
                        cp_rdata_o[12] <= 1'b1;
`endif
                end
                default: begin
                    bus_ack_o <= 1'b1;
                    bus_rdata_o <= read_data;
`ifdef BUG_DONE_DROP_ACK
                    if (state_q == TARGET && t_req_o[3] && t_we_o)
                        bus_ack_o <= 1'b0;
`endif
                end
            endcase
        end
`ifdef BUG_REQ_CHANGE_IN_WAIT
        else if (t_req_o[1] && source_q == 2'd2) begin
            t_addr_o[3] <= !t_addr_o[3];
        end
`endif
`ifdef BUG_REQ_WDATA_IN_WAIT
        else if (source_q == 2'd2 && t_we_o) begin
            t_wdata_o[29] <= !t_wdata_o[29];
        end
`endif
`ifdef BUG_ACK_BEFORE_TARGET
        else if (source_q == 2'd0 && t_we_o && t_req_o[1]) begin
            cfg_ack_o <= 1'b1;
        end
`endif
    end
endmodule
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
