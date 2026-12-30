// Assertions on the ports. The macros are described in tb/lib/sim/oxd_sva_pkg.sv.
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
module ct_ctrl_sva import ct_pkg::*; #(
    parameter int CORE_RST_CYCLES = 4,
    parameter int START_PC = 0
) (
    input logic clk,
    input ct_stall_t stall_schedule_i,
    input logic rst_n,
    input ct_dpkt_t d_pkt_i,
    input ct_br_ctl_t br_i,
    input ct_sys_ctl_t sys_i,
    input ct_iev_t iev_i,
    input logic [31:0] a_i,
    input logic [19:0] bp_i,
    input logic [19:0] lr_i,
    input logic [19:0] sp_i,
    input ct_cr_t cr_i,
    input ct_sr_t sr_i,
    input ct_swr_t [2:0] wr_i,
    input ct_stall_t stall_i,
    input logic [4:0] idle_i,
    input logic link_valid_i,
    input logic [19:0] link_pc_i,
    input ct_pipe_t pipe_o,
    input ct_fcmd_t fcmd_o,
    input ct_zol_t zol_o,
    input ct_swr_t lr_wr_o,
    input logic core_rst_n_o,
    input logic quiesce_o,
    input logic long_wait_o,
    input logic pbus_en_o,
    input ct_cevt_t cevt_o,
    input logic core_enable_o,
    input logic core_done_o,
    input logic core_error_halt_o,
    input logic core_stall_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o
);
    bit failed = 1'b0;
    bit defined;
    initial defined = 1'b0;

    localparam logic [19:0] CONTROL = 20'h32000;
    localparam logic [19:0] PBUS = 20'h32038;
    localparam logic [1:0] RESET = 0, RUN = 1, QUIESCE = 2;

    function automatic logic loop_write(input ct_swr_t wr);
        return wr.we && wr.dst.cls == CT_RC_SPC &&
               (wr.dst.idx inside {5'd0, 5'd8, 5'd10});
    endfunction

    function automatic logic [4:0] packet_bytes(input logic [3:0] prefix);
        if (!prefix[0])
            return 16;
        if (prefix[2:0] == 5)
            return 6;
        case (prefix)
            1: return 2;
            9: return 4;
            3: return 8;
            11: return 10;
            7: return 12;
            default: return 14;
        endcase
    endfunction

    // Reconstruct the eligibility windows from the input history alone.
    logic response, read_response, enable_written, pbus_written, reset_written;
    logic [52:0] request;
    logic [1:0] phase;
    logic first_quiesce, launched, stopped, draining;
    integer reset_age, advances, tail;
    logic [3:0] call_history;
    ct_br_ctl_t first_branch;
    logic first_valid;
    logic [1:0] refetch_history;
    logic launch_due, jump_due;
    logic was_running, was_live, was_stalled;

    wire run_window = phase == RUN && enable_written && launched && !stopped;
    wire launch = phase == RUN && enable_written && !launched && !reset_written;
    wire issue_window = run_window && !(|stall_i) && !(|refetch_history) &&
                        !(call_history[3] && !link_valid_i) &&
                        !draining && d_pkt_i.valid && !sys_i.err;
    wire advancing = issue_window ||
                     (run_window && !(|stall_i) && draining && advances < 11);
    wire transfers = first_valid && (first_branch.kind == CT_BR_ALWAYS ||
                     (first_branch.kind == CT_BR_Z && a_i == 0) ||
                     (first_branch.kind == CT_BR_NZ && a_i != 0));
    wire accepts = rst_n && cfg_req_i && !response;
    wire enters_reset = phase == QUIESCE && !first_quiesce && (&idle_i);

    always @(posedge clk) begin
        if (!rst_n)
            defined <= 1'b1;
        else if (violated)
            defined <= 1'b0;

        if (!rst_n) begin
            response <= 0;
            read_response <= 0;
            enable_written <= 0;
            pbus_written <= 0;
            reset_written <= 1;
            phase <= RESET;
            first_quiesce <= 0;
            reset_age <= 0;
        end else begin
            response <= accepts;
            read_response <= accepts && !cfg_we_i;
            if (accepts) begin
                request <= {cfg_we_i, cfg_addr_i, cfg_wdata_i};
                if (cfg_we_i && cfg_addr_i == CONTROL)
                    {reset_written, enable_written} <= cfg_wdata_i[1:0];
                if (cfg_we_i && cfg_addr_i == PBUS)
                    pbus_written <= cfg_wdata_i[0];
            end
            case (phase)
                RESET: begin
                    if (reset_age < CORE_RST_CYCLES)
                        reset_age <= reset_age + 1;
                    if (!reset_written && reset_age >= CORE_RST_CYCLES - 1)
                        phase <= RUN;
                end
                RUN: if (reset_written) begin
                    phase <= QUIESCE;
                    first_quiesce <= 1;
                end
                QUIESCE: begin
                    first_quiesce <= 0;
                    if (enters_reset) begin
                        phase <= RESET;
                        reset_age <= 0;
                    end
                end
                default: phase <= RESET;
            endcase
        end

        was_live <= rst_n;
        was_running <= rst_n && run_window;
        was_stalled <= rst_n && run_window && (|stall_i);
        if (!rst_n || enters_reset) begin
            launched <= 0;
            stopped <= 0;
            draining <= 0;
            advances <= 0;
            tail <= 0;
            launch_due <= 0;
            jump_due <= 0;
            refetch_history <= 0;
            first_valid <= 0;
            first_branch <= '0;
            call_history <= 0;
        end else begin
            launched <= launched || launch;
            launch_due <= launch;
            jump_due <= issue_window && transfers;
            refetch_history <= {refetch_history[0], advancing && first_valid &&
                               (loop_write(wr_i[0]) || loop_write(wr_i[1]) || loop_write(wr_i[2]))};
            if (advancing) begin
                first_valid <= issue_window;
                first_branch <= br_i;
                call_history <= {call_history[2:0], issue_window && br_i.link};
                if (draining)
                    advances <= advances + 1;
            end
            if (issue_window && (tail != 0 || sys_i.done))
                tail <= tail == 0 ? 4 : tail - 1;
            if (issue_window && tail == 1 ||
                run_window && !draining && !(|refetch_history) && d_pkt_i.valid && sys_i.err)
                draining <= 1;
            if (run_window && draining && advances == 11 && (&idle_i))
                stopped <= 1;
        end
    end

    // Use a separate input-only history for the configuration and control checks.
    `OXD_ASSERT(CTRL_RUN, 1'b1, cevt_o.active == was_running &&
                              (run_window || !pipe_defined || (!pipe_o.iss && !pipe_o.step)))
    `OXD_ASSERT(CTRL_RST_OUT, 1'b1, core_rst_n_o == (phase != RESET) && quiesce_o == (phase != RUN))
    `OXD_ASSERT(CTRL_BUBBLE, !d_pkt_i.valid && !draining && pipe_defined, !pipe_o.step)
    `OXD_ASSERT(CTRL_CMD_IDLE, !launch_due && !jump_due && !refetch_history[1],
                              !fcmd_o.flush && !fcmd_o.jump)
    `OXD_ASSERT(CTRL_EVT_RUN, 1'b1, cevt_o.active == was_running &&
                                  cevt_o.disabled == (was_live && !was_running))
    `OXD_ASSERT(CTRL_STALL_OUT, 1'b1, core_stall_o == was_stalled)
    `OXD_ASSERT(CTRL_EN_OUT, 1'b1, core_enable_o == enable_written && pbus_en_o == pbus_written)
    `OXD_ASSERT(CTRL_CORE_RST, phase == RESET, pipe_o.seq == 0 &&
                              (!pipe_defined || (!pipe_o.step && !pipe_o.iss)) &&
                              !fcmd_o.flush && !fcmd_o.jump && !core_done_o && !core_error_halt_o)
    `OXD_ASSERT(CFG_ACK, 1'b1, cfg_ack_o == response)
    `OXD_ASSERT(CFG_RDATA, !read_response, cfg_rdata_o == 0)

    // Pin-local portions of the environment contract. The Python monitor also
    // checks the program bytes, external stall schedule and transaction ledger.
    logic fetching, held_d, held_e1, previous_flush, previous_quiesce, observed_e1;
    logic [4:0] previous_idle;
    ct_dpkt_t saved_d;
    ct_br_ctl_t saved_br;
    ct_sys_ctl_t saved_sys;
    ct_iev_t saved_iev;
    logic [71:0] saved_operand;
    ct_swr_t [2:0] saved_write;
    integer tile_reset_age;
    always @(posedge clk) begin
        if (!rst_n || !core_rst_n_o) begin
            fetching <= 0;
            held_d <= 0;
            held_e1 <= 0;
            previous_flush <= 0;
            previous_quiesce <= 0;
            observed_e1 <= 0;
        end else begin
            fetching <= fetching || fcmd_o.flush;
            previous_flush <= fcmd_o.flush;
            held_d <= d_pkt_i.valid && !pipe_o.iss && !fcmd_o.flush;
            held_e1 <= !pipe_o.step;
            previous_quiesce <= quiesce_o;
            if (pipe_o.step)
                observed_e1 <= pipe_o.iss;
        end
        if (!defined || rst_n)
            tile_reset_age <= rst_n ? 0 : 1;
        else
            tile_reset_age <= tile_reset_age + 1;
        saved_d <= d_pkt_i;
        saved_br <= br_i;
        saved_sys <= sys_i;
        saved_iev <= iev_i;
        saved_operand <= {a_i, bp_i, lr_i};
        saved_write <= wr_i;
        previous_idle <= idle_i;
    end

    logic write_changed;
    always_comb begin
        write_changed = 0;
        for (int port_index = 0; port_index < 3; port_index++)
            if ((loop_write(wr_i[port_index]) || loop_write(saved_write[port_index])) &&
                wr_i[port_index] != saved_write[port_index])
                write_changed = 1;
    end

    wire good_addr = cfg_addr_i[1:0] == 0 && cfg_addr_i >= 20'h30000 &&
                     cfg_addr_i <= 20'h32fff && !(cfg_addr_i inside {[20'h31500:20'h315ff]});
    wire addr_bad = rst_n && cfg_req_i && !good_addr;
    wire hold_bad = rst_n && response &&
                    (!cfg_req_i || {cfg_we_i, cfg_addr_i, cfg_wdata_i} != request);
    wire fetch_bad = (!fetching && (d_pkt_i.valid || link_valid_i)) ||
                     (previous_flush && d_pkt_i.valid) || (held_d && d_pkt_i != saved_d) ||
                     (rst_n && tile_reset_age == 1);
    wire alu_only = (d_pkt_i.bits[31:0] & 32'hf800007f) == 32'h10000019 && d_pkt_i.len == 4;
    wire [19:0] alu = d_pkt_i.bits[26:7];
    wire [3:0] alu_evt = alu[17:0] == 18'h20 ? 4'b1 << alu[19:18] : 4'b0;
    wire decode_bad = d_pkt_i.valid &&
                      (d_pkt_i.len != packet_bytes(d_pkt_i.bits[3:0]) ||
                       (d_pkt_i.bits >> (8 * int'(d_pkt_i.len))) != 0 ||
                       (held_d && d_pkt_i == saved_d &&
                        {br_i, sys_i, iev_i} != {saved_br, saved_sys, saved_iev}) ||
                       (alu_only && (sys_i.evt != alu_evt || sys_i.done != (alu == 20'h10))));
    wire operand_bad = rst_n && core_rst_n_o &&
                       ((!observed_e1 && (loop_write(wr_i[0]) || loop_write(wr_i[1]) ||
                                           loop_write(wr_i[2]))) ||
                        (held_e1 && ({a_i, bp_i, lr_i} != saved_operand || write_changed)));
    wire idle_bad = previous_quiesce && core_rst_n_o && (idle_i & previous_idle) != previous_idle;
    wire stall_bad = stall_i != stall_schedule_i;
    wire pipe_defined = !(fetch_bad || decode_bad || stall_bad);
    wire violated = addr_bad || hold_bad || !pipe_defined || operand_bad || idle_bad;

    `OXD_ENV(CFG_ENV_ADDR, rst_n && cfg_req_i, !addr_bad)
    `OXD_ENV(CFG_ENV_HOLD, rst_n && response, !hold_bad)
    `OXD_ENV(CTRL_ENV_FETCH, 1'b1, !fetch_bad)
    `OXD_ENV(CTRL_ENV_DEC, d_pkt_i.valid, !decode_bad)
    `OXD_ENV(CTRL_ENV_OPND, rst_n && core_rst_n_o, !operand_bad)
    `OXD_ENV(CTRL_ENV_STALL, 1'b1, !stall_bad)
    `OXD_ENV(CTRL_ENV_IDLE, previous_quiesce && core_rst_n_o, !idle_bad)
endmodule

bind ct_ctrl ct_ctrl_sva #(.CORE_RST_CYCLES(CORE_RST_CYCLES), .START_PC(START_PC)) sva (
    .stall_schedule_i(ct_ctrl_tb.stall_schedule_i), .*
);
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
