/* verilator lint_off DECLFILENAME */
module ct_dm_arb_direct import oxd_pkg::*; #(
    parameter int STARVE_LIMIT = 16,
    parameter int DM_ROWS = 512
) (
    input logic clk,
    input logic [3:0][3:0] seed_i,
    input logic [15:0] next_req_i,
    input logic [15:0][2:0] next_bank_i,
    input logic [11:0] next_wide_i,
    input logic [2:0] force_bank_i,
    input logic [11:0] commit_i,
    input logic [15:0] resident_i,
    input logic cfg_write_i,
    input logic force_all_i
);
    logic rst_n;
    oxd_dm_req_t [11:0] core_req_i;
    oxd_dm_rsp_t [11:0] core_rsp_o;
    oxd_bank_req_t [3:0] dma_req_i;
    oxd_bank_rsp_t [3:0] dma_rsp_o;
    logic [7:0] sram_ce_o, sram_we_o, conf_o;
    logic [7:0][8:0] sram_addr_o;
    logic [7:0][3:0] sram_wmask_o;
    logic [7:0][127:0] sram_wdata_o, sram_rdata_i;
    logic cfg_req_i, cfg_we_i, cfg_ack_o;
    logic [19:0] cfg_addr_i;
    logic [31:0] cfg_wdata_i, cfg_rdata_o;

    ct_dm_arb #(.STARVE_LIMIT(STARVE_LIMIT), .DM_ROWS(DM_ROWS)) dut (.*);

    // The symbolic prefix chooses a previous winner independently for each
    // logical bank. A real request, grant and execution move each pointer.
    logic [10:0] cycle_q = '0;
    logic [3:0][3:0] seed_q;
    logic [2:0] force_bank_q;
    logic force_all_q, cfg_write_q;
    logic [15:0] resident_q;
    logic [15:0] request_valid, request_wide, request_we, request_commit;
    logic [15:0][11:0] request_addr;
    for (genvar i = 0; i < 12; i++) begin : gen_core
        always_comb begin
            core_req_i[i] = '0;
            core_req_i[i].req = request_valid[i];
            core_req_i[i].commit = request_commit[i];
            core_req_i[i].addr = request_addr[i];
            core_req_i[i].wide = request_wide[i];
            core_req_i[i].we = request_we[i];
`ifndef DMARB_DIRECT_LAST_CTRL
            core_req_i[i].wmask = '1;
`endif
        end
    end
    for (genvar c = 0; c < 4; c++) begin : gen_dma
        always_comb begin
            dma_req_i[c] = '0;
            dma_req_i[c].req = request_valid[12+c];
            dma_req_i[c].addr = request_addr[12+c];
            dma_req_i[c].we = request_we[12+c];
`ifndef DMARB_DIRECT_LAST_CTRL
            dma_req_i[c].wmask = '1;
            dma_req_i[c].wdata = '1;
`endif
        end
    end

`ifdef DMARB_DIRECT_LAST_CTRL
    localparam int START = 1;
`elsif DMARB_DIRECT_CFG_PIPE
    localparam int START = 1;
`elsif DMARB_DIRECT_CLEAR_ABORT
    localparam int START = 1;
`else
    localparam int START = 3;
`endif
    localparam int FIRST_ROW = START + 2;
    localparam int LAST_ROW = START + DM_ROWS + 1;
    localparam int LAST_READ = LAST_ROW + DM_ROWS - 1;
    localparam int MID_RESET = FIRST_ROW + DM_ROWS/2;
    localparam int FORCE_CYCLE = 2 + STARVE_LIMIT;
    localparam int RESUME_CYCLE = 5 + DM_ROWS + 1;
    localparam int LAST_CTRL_REPLY = LAST_ROW + 1;
    localparam int DMA_PROBE = LAST_CTRL_REPLY + 1;

`ifdef DMARB_DIRECT_CFG_PIPE
`include "cfg_schedule.svh"
`endif
`ifdef DMARB_DIRECT_CLEAR_ABORT
`include "clear_abort.svh"
`endif
`ifdef DMARB_DIRECT_ROTATE
    logic [3:0] rotation_q;
    logic [15:0] rotation_due, rotation_next_due, rotation_actual;
    logic rotation_cancel;
    assign rotation_due = 16'b1 << rotation_q;
    assign rotation_cancel = force_all_q && seed_q[0] < 12 &&
        cycle_q == 11'(seed_q[0]) + 11'd2;
    assign rotation_next_due = 16'b1 << (rotation_q + 4'(!rotation_cancel));
    for (genvar i = 0; i < 16; i++) begin : gen_rotation_grant
        if (i < 12) begin : gen_core_grant
            assign rotation_actual[i] = core_rsp_o[i].gnt;
        end else begin : gen_dma_grant
            assign rotation_actual[i] = dma_rsp_o[i-12].gnt;
        end
    end
    if (1) begin : gen_rotation
        always_ff @(posedge clk) begin
            if (!rst_n)
                rotation_q <= '0;
            else if (cycle_q > 1 && !rotation_cancel)
                rotation_q <= rotation_q + 1'b1;
            if (cycle_q >= 2 && cycle_q <= 11'd21)
                DMARB_FAIR_ROTATION: assert (
                    rotation_actual[11:0] == rotation_due[11:0] &&
                    rotation_actual[15:12] == rotation_next_due[15:12]);
            if (cycle_q == 1)
                DMARB_FAIR_FIRST: assert (rotation_actual == 0);
        end
    end
`endif

    always_ff @(posedge clk) begin
        cycle_q <= cycle_q + 1'b1;
        if (cycle_q == 0) begin
            seed_q <= seed_i;
            force_bank_q <= force_bank_i;
            force_all_q <= force_all_i;
            cfg_write_q <= cfg_write_i;
            resident_q <= resident_i;
        end
    end

    task automatic put_request(
        input int i,
        input logic [11:0] addr,
        input logic wide,
        input logic we
    );
        request_valid[i] = 1'b1;
        request_addr[i] = addr;
        request_wide[i] = wide;
        request_we[i] = we;
    endtask

    task automatic endpoint_requests;
        for (int i = 0; i < 16; i++) begin
            if (next_req_i[i]) begin
                if (i < 12)
                    put_request(i, {next_bank_i[i][2:1], 9'd0,
                        next_bank_i[i][0] && !next_wide_i[i]}, next_wide_i[i], 1'b0);
                else
                    put_request(i, {next_bank_i[i][2:1], 9'd0, next_bank_i[i][0]}, 1'b0, 1'b0);
            end
        end
    endtask

`ifdef DMARB_REFERENCE_COMMIT
    logic [11:0] prior_endpoint_q;
    always_ff @(posedge clk)
        prior_endpoint_q <= request_valid[11:0] & commit_i;
`endif

    always @* begin
        rst_n = cycle_q != 0;
        request_valid = '0;
        request_wide = '0;
        request_we = '0;
        request_commit = '0;
        request_addr = '0;
        cfg_req_i = 1'b0;
        cfg_we_i = 1'b0;
        cfg_addr_i = 20'h16010;
        cfg_wdata_i = 32'd1;
        sram_rdata_i = '0;

`ifdef DMARB_DIRECT_FORCE
        if (cycle_q == 1)
            put_request(int'(seed_q[0]), {force_bank_q[2:1], 9'd0, force_bank_q[0]}, 1'b0, 1'b0);
        if (cycle_q == 2)
            request_commit[seed_q[0]] = 1'b1;
`ifdef DMARB_FORCE_SEQUENCE
        if (cycle_q >= 11'(FORCE_CYCLE) && cycle_q <= 11'(FORCE_CYCLE + 1))
            endpoint_requests();
        if (cycle_q == 11'(FORCE_CYCLE + 1))
            request_commit[11:0] = prior_endpoint_q;
`endif
        if (cycle_q >= 2 && cycle_q <= 11'(FORCE_CYCLE + 3)) begin
            cfg_req_i = 1'b1;
            cfg_addr_i = {4'd0, force_bank_q[2:1], 9'd0, force_bank_q[0], 4'd0};
            if (force_all_q) begin
                for (int i = 0; i < 16; i++)
                    put_request(i, {force_bank_q[2:1], 9'd0, force_bank_q[0]}, 1'b0, 1'b0);
            end else if (cycle_q < 11'(FORCE_CYCLE))
                put_request(0, {force_bank_q[2:1], 9'd0, force_bank_q[0]}, 1'b0, 1'b0);
`ifndef DMARB_FORCE_SEQUENCE
            else if (cycle_q == 11'(FORCE_CYCLE))
                endpoint_requests();
`endif
        end
`elsif DMARB_DIRECT_RESUME
        for (int b = 0; b < 4; b++) begin
            if (cycle_q == 11'(b + 1))
                put_request(int'(seed_q[b]), {2'(b), 10'd0}, 1'b0, 1'b0);
            if (cycle_q == 11'(b + 2))
                request_commit[seed_q[b]] = 1'b1;
        end
        if (cycle_q == 5 || cycle_q == 6) begin
            // The unbounded register task proves the cycle 6 acknowledgement.
            cfg_req_i = 1'b1;
            cfg_we_i = 1'b1;
        end else if (force_all_q && cycle_q >= 7) begin
            // Keep the fields stable through the first acknowledgement and
            // any subsequent identical transaction, until the next reset.
            cfg_req_i = 1'b1;
            cfg_we_i = cfg_write_q;
            cfg_addr_i = {4'd0, force_bank_q[2:1], 5'd0, seed_q[0], force_bank_q[0], 4'd0};
        end
        if (cycle_q >= 7 && cycle_q < 11'(RESUME_CYCLE)) begin
            for (int i = 0; i < 16; i++)
                if (resident_q[i])
                    put_request(i, {2'(i/2), 9'd0, 1'(i)}, 1'b0, 1'b0);
        end
        if (cycle_q == 11'(RESUME_CYCLE)) begin
            endpoint_requests();
        end else if (cycle_q == 11'(RESUME_CYCLE + 1)) begin
            request_commit[11:0] = prior_endpoint_q;
`ifdef DMARB_RESUME_FOLLOWUP
            endpoint_requests();
`endif
        end
`elsif DMARB_DIRECT_LAST_CTRL
        cfg_addr_i = '0;
        cfg_wdata_i = '0;
        if (cycle_q == 11'(START) || cycle_q == 11'(START + 1)) begin
            cfg_req_i = 1'b1;
            cfg_we_i = 1'b1;
            cfg_addr_i = 20'h16010;
            cfg_wdata_i = 32'd1;
        end else if (cycle_q == 11'(LAST_ROW) || cycle_q == 11'(LAST_CTRL_REPLY)) begin
            cfg_req_i = 1'b1;
            cfg_we_i = cfg_write_q;
            cfg_addr_i = 20'h16010;
            cfg_wdata_i = 32'(cfg_write_q);
        end
        if (cfg_write_q && cycle_q == 11'(DMA_PROBE))
            put_request(12, 12'd0, 1'b0, 1'b0);
`elsif DMARB_DIRECT_CFG_PIPE
        rst_n = cycle_q != 0 && !(interrupt_first && cycle_q == interrupt_cycle);
        cfg_req_i = clear_control || first_request || second_request;
        cfg_we_i = clear_control || (first_request ? cfg_write_q : second_write);
        cfg_addr_i = clear_control ? 20'h16010 : {4'b0, force_bank_q[2:1],
            cfg_row, force_bank_q[0], cfg_word, 2'b00};
        cfg_wdata_i = clear_control ? 32'd1 : cfg_payload;
        if (dma_request)
            put_request(12, {force_bank_q[2:1], dma_row, force_bank_q[0]}, 1'b0, 1'b0);
        if (!WITH_SWEEP)
            for (int k = 0; k < 8; k++)
                for (int w = 0; w < 4; w++)
                    sram_rdata_i[k][32*w+:32] = 32'hd2a947bc ^ {cycle_q, 3'(k), 2'(w), 16'b0};
`elsif DMARB_DIRECT_CLEAR_ABORT
        rst_n = cycle_q != 0 && !clear_reset;
        cfg_req_i = cycle_q == 11'(START) || cycle_q == 11'(START + 1) || abort_status_read;
        cfg_we_i = cycle_q == 11'(START) || cycle_q == 11'(START + 1);
        if (abort_probe)
            put_request(12, {force_bank_q[2:1], abort_row, force_bank_q[0]}, 1'b0, 1'b0);
`elsif DMARB_DIRECT_ROTATE
        for (int i = 0; i < 16; i++) begin
            put_request(i, {force_bank_q[2:1], 9'd0, force_bank_q[0]}, 1'b0, 1'b0);
            if (i < 12)
                request_commit[i] = cycle_q > 1 && !(rotation_cancel && seed_q[0] == 4'(i));
        end
`else
        if (cycle_q >= 1 && cycle_q <= 8) begin
            cfg_req_i = 1'b1;
            cfg_we_i = cycle_q == 3 || cycle_q == 4 || cycle_q == 7 || cycle_q == 8;
        end
        if (cycle_q >= 11'(START - 1) && cycle_q < 11'(LAST_ROW))
            put_request(12, 12'h000, 1'b0, 1'b1);
`ifdef DMARB_DIRECT_ABORT
        if (cycle_q == 11'(MID_RESET)) begin
            rst_n = 1'b0;
            request_valid[15:12] = '0;
        end else if (cycle_q > 11'(MID_RESET))
            request_valid[15:12] = '0;
`else
        if (cycle_q == 11'(LAST_ROW + 1) || cycle_q == 11'(LAST_ROW + 2))
            cfg_req_i = 1'b1;
        for (int b = 0; b < 4; b++) begin
            if (cycle_q >= 11'(LAST_ROW) && cycle_q <= 11'(LAST_READ))
                put_request(3*b, {2'(b), 9'(cycle_q - 11'(LAST_ROW)), 1'b0}, 1'b1, 1'b0);
            if (cycle_q > 11'(LAST_ROW) && cycle_q <= 11'(LAST_READ + 1))
                request_commit[3*b] = 1'b1;
        end
`endif
`endif
    end

`ifdef DMARB_DIRECT_RESUME
`ifdef DMARB_COVERAGE
    logic contention_q = 1'b0;
    logic [1:0] core_bank;
    assign core_bank = core_req_i[0].addr[11:10];
    always_ff @(posedge clk) begin
        contention_q <= cycle_q == 11'(RESUME_CYCLE) && core_req_i[0].req &&
            core_req_i[1].req && core_req_i[0].addr == core_req_i[1].addr &&
            !core_req_i[0].wide && !core_req_i[1].wide &&
            (&sram_ce_o) && (&sram_we_o) && sram_addr_o[{core_bank, 1'b0}] == 9'(DM_ROWS - 1);
        DMARB_ZERO_3_RESUME_CONTEND: cover (contention_q &&
            (core_rsp_o[0].gnt ^ core_rsp_o[1].gnt));
    end
`endif
`endif

`ifndef DMARB_DIRECT_CLEAR_ABORT
    logic clear_command_ok;
    always_comb begin
        clear_command_ok = (&sram_ce_o) && (&sram_we_o) && (&sram_wmask_o) &&
            sram_wdata_o == '0;
        for (int k = 0; k < 8; k++)
            clear_command_ok &= sram_addr_o[k] == 9'(cycle_q - 11'(FIRST_ROW));
    end
`endif

`ifdef DMARB_DIRECT_LAST_CTRL
    if (1) begin : gen_last_control
        logic cfg_reply_due, cfg_busy_reply, sweep_due, dma_probe, dma_read_due, dma_read_ok;
        logic [3:0] dma_gnt, expected_dma_gnt;
        logic [31:0] expected_cfg_data;
        assign cfg_reply_due = cycle_q == 11'(START + 1) || cycle_q == 11'(LAST_CTRL_REPLY);
        assign cfg_busy_reply = !cfg_write_q && cycle_q == 11'(LAST_CTRL_REPLY);
        assign expected_cfg_data = 32'(cfg_busy_reply);
        assign sweep_due = cycle_q >= 11'(FIRST_ROW) && cycle_q <= 11'(LAST_ROW);
        assign dma_probe = cfg_write_q && cycle_q == 11'(DMA_PROBE);
        assign dma_read_due = cfg_write_q && cycle_q == 11'(DMA_PROBE + 1);
        assign dma_read_ok = sram_ce_o == 8'h01 && !sram_we_o[0] && sram_addr_o[0] == 9'd0;
        assign dma_gnt = {dma_rsp_o[3].gnt, dma_rsp_o[2].gnt, dma_rsp_o[1].gnt, dma_rsp_o[0].gnt};
        assign expected_dma_gnt = {3'b000, dma_probe};

        // All windows follow the driven input schedule from the reset edge.
        // A missing command or acknowledgement cannot turn off a check.
        always_ff @(posedge clk) begin
            if (cycle_q >= 11'(START) && cycle_q <= 11'(DMA_PROBE + 2)) begin
                if (cfg_reply_due)
                    DMARB_CFG_REG_LAST_ACK: assert (cfg_ack_o);
                else
                    CFG_ONCE_LAST_CONTROL: assert (!cfg_ack_o);
                DMARB_CFG_REG_LAST_DATA: assert (cfg_rdata_o == expected_cfg_data);
                DMARB_DMA_GNT_LAST_CONTROL: assert (dma_gnt == expected_dma_gnt);
                if (sweep_due)
                    DMARB_ZERO_LAST_SWEEP: assert (clear_command_ok);
                else if (dma_read_due)
                    DMARB_ACC_POST_CLEAR_READ: assert (dma_read_ok);
                else
                    DMARB_ZERO_LAST_IDLE: assert (sram_ce_o == 0);
            end
        end

`ifdef DMARB_COVERAGE
        logic trace_ok, history_ok_q = 1'b1;
        assign trace_ok = cfg_ack_o == cfg_reply_due && cfg_rdata_o == expected_cfg_data &&
            dma_gnt == expected_dma_gnt &&
            (sweep_due ? clear_command_ok : (dma_read_due ? dma_read_ok : sram_ce_o == 0));
        always_ff @(posedge clk) begin
            if (!rst_n)
                history_ok_q <= 1'b1;
            else if (cycle_q <= 11'(DMA_PROBE))
                history_ok_q <= history_ok_q && trace_ok;
            DMARB_CFG_REG_1_LAST_ROW_READ: cover (cfg_busy_reply && history_ok_q && trace_ok);
            DMARB_ZERO_4_LAST_ROW_WRITE: cover (dma_probe && history_ok_q && trace_ok);
        end
`endif
    end
`endif

`ifdef DMARB_DIRECT_SWEEP
    logic prior_write_q, continuous_q = 1'b1, restart_ack_q;
    logic full_readback_q = 1'b1, full_clear_q = 1'b1;
    logic read_command_ok, read_return_ok;
    always_comb begin
        read_command_ok = (&sram_ce_o) && !(|sram_we_o);
        read_return_ok = 1'b1;
        for (int b = 0; b < 4; b++) begin
            read_command_ok &= core_rsp_o[3*b].gnt &&
                sram_addr_o[2*b] == 9'(cycle_q - 11'(LAST_ROW + 1)) &&
                sram_addr_o[2*b+1] == sram_addr_o[2*b];
            read_return_ok &= core_rsp_o[3*b].rvalid && core_rsp_o[3*b].rdata == '0;
        end
    end
    always_ff @(posedge clk) begin
        if (cycle_q >= 11'(FIRST_ROW) && cycle_q <= 11'(LAST_ROW))
            full_clear_q <= full_clear_q && clear_command_ok;
        prior_write_q <= dma_req_i[0].req && dma_req_i[0].we && dma_rsp_o[0].gnt;
        if (cycle_q >= 11'(START + 1) && cycle_q < 11'(LAST_ROW))
            continuous_q <= continuous_q && dma_req_i[0].req && !dma_rsp_o[0].gnt;
        if (cycle_q == 8)
            restart_ack_q <= cfg_ack_o && cfg_req_i && cfg_we_i && cfg_wdata_i[0];
        if (cycle_q >= 11'(LAST_ROW + 1) && cycle_q <= 11'(LAST_READ + 1))
            full_readback_q <= full_readback_q && read_command_ok &&
                (cycle_q == 11'(LAST_ROW + 1) || read_return_ok);

        DMARB_CFG_REG_1_BEFORE: cover (cycle_q == 2 && cfg_ack_o && cfg_rdata_o == 0);
        DMARB_CFG_REG_1_DURING: cover (cycle_q == 6 && cfg_ack_o && cfg_rdata_o == 1);
        DMARB_CFG_REG_1_AFTER: cover (cycle_q == 11'(LAST_ROW + 2) &&
            cfg_ack_o && cfg_rdata_o == 0);
        DMARB_ZERO_2_PREVIOUS_WRITE: cover (cycle_q == 11'(START) &&
            prior_write_q && sram_ce_o[0] && sram_we_o[0]);
        DMARB_ZERO_3_CONTINUOUS: cover (cycle_q == 11'(LAST_ROW) && continuous_q &&
            full_clear_q && clear_command_ok);
        DMARB_ZERO_4_IGNORED: cover (cycle_q == 11'(LAST_ROW + 1) && restart_ack_q &&
            full_clear_q && read_command_ok);
        DMARB_ZERO_1_READBACK: cover (cycle_q == 11'(LAST_READ + 2) &&
            full_clear_q && full_readback_q && read_return_ok);
    end
`endif

`ifdef DMARB_DIRECT_ABORT
    logic half_written_q, at_abort_q;
    always_ff @(posedge clk) begin
        half_written_q <= cycle_q == 11'(MID_RESET - 1) && (&sram_ce_o) &&
            (&sram_we_o) && sram_addr_o[0] == 9'(DM_ROWS/2 - 1);
        at_abort_q <= !rst_n && half_written_q && sram_ce_o == 0;
        DMARB_RST_2_HALF: cover (cycle_q == 11'(MID_RESET + 1) && at_abort_q &&
            rst_n && sram_ce_o == 0);
    end
`endif
endmodule
/* verilator lint_on DECLFILENAME */
