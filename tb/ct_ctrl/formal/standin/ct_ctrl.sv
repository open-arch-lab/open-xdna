/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
module ct_ctrl import ct_pkg::*; #(
    parameter int CORE_RST_CYCLES = 4,
    parameter int START_PC = 0
) (
    input logic clk,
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
    output ct_pipe_t pipe_o,
    output ct_fcmd_t fcmd_o,
    output ct_zol_t zol_o,
    output ct_swr_t lr_wr_o,
    output logic core_rst_n_o,
    output logic quiesce_o,
    output logic long_wait_o,
    output logic pbus_en_o,
    output ct_cevt_t cevt_o,
    output logic core_enable_o,
    output logic core_done_o,
    output logic core_error_halt_o,
    output logic core_stall_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o
);
    localparam logic [1:0] PH_RESET = 2'd0;
    localparam logic [1:0] PH_RUN = 2'd1;
    localparam logic [1:0] PH_QUIESCE = 2'd2;
    localparam logic [2:0] CAUSE_DONE = 3'd1;
    localparam logic [2:0] CAUSE_ERR = 3'd2;

    logic [1:0] phase_q;
    logic enable_q, reset_q, started_q, halted_q;
    logic [2:0] rst_count_q;
    logic quiesce_first_q;
    logic [3:0] drain_count_q;
    logic [2:0] done_tail_q;
    logic [2:0] cause_q;
    logic [3:0] seq_q;
    logic [19:0] pc_q;
    logic [19:0] ls_q, le_q;
    logic [31:0] lc_q;
    logic pbus_q;
    logic long_wait_q, core_stall_q;
    ct_cevt_t cevt_q;
    logic [2:0] delay_q;
    logic [1:0] refetch_q;
    logic [2:0] e1_slot_q;
    logic [19:0] delay_target_q;
    logic loop_end;
    logic take_branch;
    ct_fcmd_t fcmd_q;

    typedef struct packed {
        logic valid;
        logic [19:0] pc;
        logic [4:0] len;
        ct_br_ctl_t br;
        ct_sys_ctl_t sys;
        ct_iev_t iev;
    } stage_t;
    stage_t [3:0] stage_q;

    logic cfg_ack_q;
    logic [31:0] cfg_rdata_q;
`ifdef BUG_CFG_ONCE
    logic repeat_ack_q;
    always_ff @(posedge clk)
        repeat_ack_q <= rst_n && cfg_ack_q;
`endif

    logic stall_any;
    logic run_now;
    logic link_hold;
    logic branch_taken;
    logic [19:0] branch_target;
    logic iss_now, step_now;
    logic write_ls, write_le, write_lc;
    logic [19:0] write_ls_data, write_le_data;
    logic [31:0] write_lc_data;
`ifdef BUG_CTRL_ZOL_REFETCH_BLOCK
    wire refetch_allows_issue = !refetch_q[1];
`else
    wire refetch_allows_issue = refetch_q == 0;
`endif

    always_comb begin
        stall_any = |stall_i;
        run_now = (phase_q == PH_RUN) && enable_q && started_q && !halted_q;
        link_hold = stage_q[3].valid && stage_q[3].br.link && !link_valid_i;
        branch_taken = (stage_q[0].br.kind == CT_BR_ALWAYS) ||
                       ((stage_q[0].br.kind == CT_BR_Z) && (a_i == 32'b0)) ||
                       ((stage_q[0].br.kind == CT_BR_NZ) && (a_i != 32'b0));
`ifdef BUG_CTRL_BR_COND
        branch_taken |= stage_q[0].br.kind == CT_BR_Z;
`endif
        case (stage_q[0].br.tsel)
            CT_BRT_P: branch_target = bp_i;
            CT_BRT_LR: branch_target = lr_i;
            default: branch_target = stage_q[0].br.target;
        endcase
        write_ls = 1'b0;
        write_le = 1'b0;
        write_lc = 1'b0;
        write_ls_data = '0;
        write_le_data = '0;
        write_lc_data = '0;
        for (int n = 0; n < 3; n++) begin
            if (wr_i[n].we && wr_i[n].dst.cls == CT_RC_SPC && wr_i[n].dst.idx == 5'd0) begin
                write_ls = 1'b1;
                write_ls_data = wr_i[n].data[19:0];
            end
            if (wr_i[n].we && wr_i[n].dst.cls == CT_RC_SPC && wr_i[n].dst.idx == 5'd8) begin
                write_le = 1'b1;
                write_le_data = wr_i[n].data[19:0];
            end
            if (wr_i[n].we && wr_i[n].dst.cls == CT_RC_SPC && wr_i[n].dst.idx == 5'd10) begin
                write_lc = 1'b1;
                write_lc_data = wr_i[n].data;
            end
        end
        iss_now = run_now && !stall_any && !link_hold && d_pkt_i.valid &&
                  refetch_allows_issue && cause_q == 0 && !sys_i.err;
        take_branch = iss_now && stage_q[0].valid && branch_taken;
        loop_end = stage_q[0].valid && stage_q[0].pc == le_q && lc_q != 32'd1;
        step_now = iss_now || (run_now && !stall_any && (cause_q != 0) && (drain_count_q < 4'd11));

        pipe_o = '0;
        pipe_o.iss = iss_now;
        pipe_o.step = step_now;
        pipe_o.seq = seq_q;

        fcmd_o = fcmd_q;
        zol_o.ls = ls_q;
        zol_o.le = le_q;
        zol_o.lc = lc_q;
        lr_wr_o = '0;
        if (stage_q[3].valid && stage_q[3].br.link && link_valid_i) begin
            lr_wr_o.we = 1'b1;
            lr_wr_o.dst.cls = CT_RC_SPC;
            lr_wr_o.dst.idx = 5'd4;
            lr_wr_o.data = {12'b0, link_pc_i};
            lr_wr_o.stg = 4'd4;
        end
        core_rst_n_o = (phase_q != PH_RESET);
        quiesce_o = (phase_q != PH_RUN);
        core_enable_o = enable_q;
        core_done_o = halted_q && (cause_q == CAUSE_DONE);
        core_error_halt_o = halted_q && (cause_q == CAUSE_ERR);
        pbus_en_o = pbus_q;
        long_wait_o = long_wait_q;
        core_stall_o = core_stall_q;
        cevt_o = cevt_q;
        cfg_ack_o = cfg_ack_q;
        cfg_rdata_o = cfg_rdata_q;
`ifdef BUG_CTRL_PHASE
        if (phase_q == PH_QUIESCE)
            core_rst_n_o = 1'b0;
`endif
`ifdef BUG_CTRL_RST_OUT
        if (phase_q == PH_QUIESCE)
            quiesce_o = 1'b0;
`endif
`ifdef BUG_CTRL_PAUSE
        if (started_q && !enable_q && stage_q[0].valid)
            pipe_o.step = 1'b1;
`endif
`ifdef BUG_CTRL_ISS
        if (d_pkt_i.len == 2)
            pipe_o.iss = 1'b0;
`endif
`ifdef BUG_CTRL_STEP
        if (iss_now)
            pipe_o.step = 1'b0;
`endif
`ifdef BUG_CTRL_BUBBLE
        if (run_now && !stall_any && !d_pkt_i.valid && cause_q == 0)
            pipe_o.step = 1'b1;
`endif
`ifdef BUG_CTRL_SEQ
        if (seq_q != 0 && !iss_now)
            pipe_o.seq = seq_q - 1'b1;
`endif
`ifdef BUG_CTRL_BR_TARGET
        if (fcmd_o.jump && !fcmd_o.flush)
            fcmd_o.target[1] = ~fcmd_o.target[1];
`endif
`ifdef BUG_CTRL_JUMP
        if (fcmd_o.jump && !fcmd_o.flush)
            fcmd_o.slots[0] = ~fcmd_o.slots[0];
`endif
`ifdef BUG_CTRL_LINK
        if (lr_wr_o.we)
            lr_wr_o.data[1] = ~lr_wr_o.data[1];
`endif
`ifdef BUG_CTRL_LINK_HOLD
        if (run_now && !stall_any && link_hold && cause_q == 0)
            pipe_o.step = 1'b1;
`endif
`ifdef BUG_CTRL_CMD_IDLE
        if (run_now && !fcmd_o.flush && !fcmd_o.jump)
            fcmd_o.jump = 1'b1;
`endif
`ifdef BUG_CTRL_DRAIN
        if (cause_q == CAUSE_DONE && drain_count_q == 0)
            pipe_o.step = 1'b0;
`endif
`ifdef BUG_CTRL_LONG_WAIT
        if (phase_q == PH_RUN)
            long_wait_o = 1'b0;
`endif
`ifdef BUG_CTRL_EVT_STALL
        if (cevt_q.stall_mem && cevt_q.stall_lock)
            cevt_o.stall_lock = 1'b0;
`endif
`ifdef BUG_CTRL_EVT_RUN
        if (started_q && !enable_q)
            cevt_o.disabled = 1'b0;
`endif
`ifdef BUG_CTRL_EN_OUT
        if (!enable_q)
            pbus_en_o = 1'b0;
`endif
`ifdef BUG_CTRL_CORE_RST
        if (phase_q == PH_RESET)
            pipe_o.seq[0] = 1'b1;
`endif
`ifdef BUG_CFG_ACK
        if (!cfg_req_i && phase_q == PH_RUN)
            cfg_ack_o = 1'b1;
`endif
`ifdef BUG_CFG_ONCE
        if (cfg_req_i && !cfg_ack_q && repeat_ack_q)
            cfg_ack_o = 1'b1;
`endif
`ifdef BUG_CFG_RDATA
        if (cfg_ack_q && cfg_req_i && cfg_we_i)
            cfg_rdata_o = 32'd1;
`endif
    end

    function automatic logic [31:0] read_reg(input logic [19:0] addr);
        logic [31:0] value;
        begin
            value = '0;
            case (addr)
                20'h31100: value = {12'b0, pc_q};
                20'h31120: value = {12'b0, sp_i};
                20'h31130: value = {12'b0, lr_i};
                20'h31140: value = {12'b0, ls_q};
                20'h31150: value = {12'b0, le_q};
                20'h31160: value = lc_q;
                20'h31170: value = {4'b0, cr_i};
                20'h31180: value = {9'b0, sr_i};
                20'h32000: value = {30'b0, reset_q, enable_q};
                20'h32004: begin
                    value[21] = stall_i.pbus;
                    value[20] = core_done_o;
                    value[19] = core_error_halt_o;
                    value[15] = stall_i.mcd;
                    value[14] = stall_i.scd;
                    value[12] = stall_i.ms;
                    value[10] = stall_i.ss;
                    value[9:6] = stall_i.lock;
                    value[5:2] = stall_i.mem;
                    value[1] = phase_q != PH_RUN;
                    value[0] = run_now;
`ifdef BUG_CTRL_RUN
                    value[0] = phase_q == PH_RUN && enable_q;
`endif
                end
                20'h32038: value = {31'b0, pbus_q};
                default: value = '0;
            endcase
`ifdef BUG_CTRL_CFG_VAL
            if (addr == 20'h31130)
                value[3] = sp_i[3];
`endif
`ifdef BUG_CFG_RAZ_WI
            if (addr == 20'h32000)
                value[31] = 1'b1;
`endif
            read_reg = value;
        end
    endfunction

    always_ff @(posedge clk) begin
        cfg_ack_q <= 1'b0;
        cfg_rdata_q <= '0;
        if (!rst_n) begin
            phase_q <= PH_RESET;
            enable_q <= 1'b0;
            reset_q <= 1'b1;
            started_q <= 1'b0;
            halted_q <= 1'b0;
            rst_count_q <= '0;
            quiesce_first_q <= 1'b0;
            drain_count_q <= '0;
            done_tail_q <= '0;
            cause_q <= '0;
            seq_q <= '0;
            pc_q <= '0;
            ls_q <= '0;
            le_q <= '0;
            lc_q <= 32'd1;
`ifdef BUG_CTRL_RST
            pbus_q <= 1'b1;
`else
            pbus_q <= 1'b0;
`endif
            long_wait_q <= 1'b0;
            core_stall_q <= 1'b0;
            cevt_q <= '0;
            delay_q <= '0;
            refetch_q <= '0;
            e1_slot_q <= '0;
            delay_target_q <= '0;
            stage_q <= '0;
        end else begin
            long_wait_q <= stall_i.lock != 0 || stall_i.ss || stall_i.ms || stall_i.scd ||
                           stall_i.mcd || stall_i.lockq || stall_i.pbus;
`ifdef BUG_CTRL_STALL_OUT
            core_stall_q <= stall_any;
`else
            core_stall_q <= run_now && stall_any;
`endif
            cevt_q <= '0;
            cevt_q.active <= run_now;
            cevt_q.disabled <= !run_now;
            if (run_now) begin
                cevt_q.stall_mem <= |stall_i.mem;
                cevt_q.stall_lock <= |stall_i.lock;
                cevt_q.stall_strm <= stall_i.ss || stall_i.ms;
                cevt_q.stall_casc <= stall_i.scd || stall_i.mcd;
            end
`ifdef BUG_CTRL_EVT_PKT
            if (stage_q[0].valid) begin
`else
            if (step_now && stage_q[0].valid) begin
`endif
                cevt_q.instr <= stage_q[0].sys.evt;
                cevt_q.iev <= stage_q[0].iev;
                cevt_q.pm_oor <= stage_q[0].pc >= 20'h4000;
            end
            if (phase_q == PH_RESET) begin
                if (rst_count_q != 3'd4)
                    rst_count_q <= rst_count_q + 1'b1;
                if (!reset_q && rst_count_q >= 3'd3) begin
                    phase_q <= PH_RUN;
                    quiesce_first_q <= 1'b0;
                end
            end else if (phase_q == PH_RUN) begin
                if (reset_q) begin
                    phase_q <= PH_QUIESCE;
                    quiesce_first_q <= 1'b1;
                end
            end else begin
                if (quiesce_first_q)
                    quiesce_first_q <= 1'b0;
                else if (&idle_i) begin
                    phase_q <= PH_RESET;
                    rst_count_q <= '0;
                    started_q <= 1'b0;
                    halted_q <= 1'b0;
                    cause_q <= '0;
                    drain_count_q <= '0;
                    done_tail_q <= '0;
                    seq_q <= '0;
                    pc_q <= '0;
                    ls_q <= '0;
                    le_q <= '0;
                    lc_q <= 32'd1;
                    delay_q <= '0;
                    refetch_q <= '0;
                    e1_slot_q <= '0;
                    delay_target_q <= '0;
                    stage_q <= '0;
                end
            end

            if (cfg_req_i && !cfg_ack_q) begin
`ifdef BUG_CTRL_CFG_LAT
                cfg_ack_q <= cfg_addr_i != 20'h31100;
`else
                cfg_ack_q <= 1'b1;
`endif
                if (cfg_we_i) begin
                    case (cfg_addr_i)
                        20'h32000: begin
                            reset_q <= cfg_wdata_i[1];
                            enable_q <= cfg_wdata_i[0];
`ifdef BUG_CTRL_SOFT_RST
                            if (phase_q == PH_QUIESCE && !cfg_wdata_i[1])
                                phase_q <= PH_RUN;
`endif
                        end
                        20'h32038: pbus_q <= cfg_wdata_i[0];
                        default: begin end
                    endcase
                end else begin
                    cfg_rdata_q <= read_reg(cfg_addr_i);
                end
            end

            if (phase_q == PH_RUN && enable_q && !reset_q && !started_q) begin
                started_q <= 1'b1;
                pc_q <= START_PC[19:0];
                ls_q <= '0;
                le_q <= '0;
                lc_q <= 32'd1;
            end
            if (iss_now) begin
                if (done_tail_q != 0) begin
                    done_tail_q <= done_tail_q - 1'b1;
                    if (done_tail_q == 1)
                        cause_q <= CAUSE_DONE;
                end else if (sys_i.done) begin
`ifdef BUG_CTRL_DONE
                    done_tail_q <= 3'd3;
`else
                    done_tail_q <= 3'd4;
`endif
                end
            end
`ifndef BUG_CTRL_ERR
            if (run_now && d_pkt_i.valid && sys_i.err && refetch_q == 0 && cause_q == 0) begin
                cause_q <= CAUSE_ERR;
                drain_count_q <= '0;
            end
`endif
            if (step_now && cause_q != 0 && drain_count_q < 4'd11)
                drain_count_q <= drain_count_q + 1'b1;
`ifdef BUG_CTRL_HALT
            if (run_now && cause_q != 0 && drain_count_q >= 4'd9 && &idle_i) begin
`else
            if (run_now && cause_q != 0 && drain_count_q == 4'd11 && &idle_i) begin
`endif
                halted_q <= 1'b1;
            end
            if (step_now && iss_now) begin
                seq_q <= seq_q + 1'b1;
                pc_q <= d_pkt_i.pc;
            end
            if (step_now) begin
                stage_q[3] <= stage_q[2];
                stage_q[2] <= stage_q[1];
                stage_q[1] <= stage_q[0];
                stage_q[0] <= '0;
                if (iss_now) begin
                    stage_q[0].valid <= 1'b1;
                    stage_q[0].pc <= d_pkt_i.pc;
                    stage_q[0].len <= d_pkt_i.len;
                    stage_q[0].br <= br_i;
                    stage_q[0].sys <= sys_i;
                    stage_q[0].iev <= iev_i;
                end
            end
            if (step_now && stage_q[0].valid && write_ls)
`ifdef BUG_CTRL_ZOL_WR
                ls_q <= write_ls_data ^ 20'd1;
`else
                ls_q <= write_ls_data;
`endif
            if (step_now && stage_q[0].valid && write_le) le_q <= write_le_data;
            if (step_now && stage_q[0].valid && write_lc) lc_q <= write_lc_data;
`ifndef BUG_CTRL_ZOL_DEC
            if (step_now && loop_end)
                lc_q <= lc_q - 1'b1;
`endif
            if (take_branch) begin
                delay_q <= 3'd4;
                delay_target_q <= branch_target;
            end else if (iss_now && delay_q != 0) begin
                delay_q <= delay_q - 1'b1;
            end
            if (step_now) begin
                e1_slot_q <= '0;
                if (take_branch)
                    e1_slot_q <= 3'd1;
                else if (iss_now && delay_q != 0)
                    e1_slot_q <= 3'd6 - delay_q;
            end
            refetch_q <= {refetch_q[0], step_now && stage_q[0].valid &&
                          (write_ls || write_le || write_lc)};

        end
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            fcmd_q <= '0;
        end else begin
            fcmd_q <= '0;
            if (phase_q == PH_RUN && enable_q && !reset_q && !started_q) begin
`ifndef BUG_CTRL_START
                fcmd_q.flush <= 1'b1;
`endif
                fcmd_q.pc <= START_PC[19:0];
                fcmd_q.lc <= 32'd1;
            end
            if (take_branch) begin
                fcmd_q.jump <= 1'b1;
                fcmd_q.slots <= 3'd4;
                fcmd_q.target <= branch_target;
                fcmd_q.lc <= loop_end ? lc_q - 1'b1 : lc_q;
`ifdef BUG_CTRL_JUMP_LC
                fcmd_q.lc[31] <= 1'b1;
`endif
            end
            if (refetch_q[0]) begin
`ifndef BUG_CTRL_ZOL_REFETCH
                fcmd_q.flush <= 1'b1;
`endif
                fcmd_q.lc <= loop_end ? lc_q - 1'b1 : lc_q;
                if (stage_q[0].valid) begin
                    fcmd_q.pc <= stage_q[0].pc + 20'(stage_q[0].len);
                    if (e1_slot_q == 3'd5)
                        fcmd_q.pc <= delay_target_q;
                    else if (e1_slot_q != 0) begin
                        fcmd_q.jump <= 1'b1;
                        fcmd_q.slots <= 3'd5 - e1_slot_q;
                        fcmd_q.target <= delay_target_q;
`ifdef BUG_CTRL_ZOL_REFETCH_TARGET
                        fcmd_q.target[19] <= ~delay_target_q[19];
`endif
                    end else if (loop_end)
                        fcmd_q.pc <= ls_q;
`ifdef BUG_CTRL_ZOL_REFETCH_PC
                    fcmd_q.pc[19] <= 1'b1;
`endif
`ifdef BUG_CTRL_ZOL_REFETCH_LC
                    fcmd_q.lc[31] <= 1'b1;
`endif
                end
            end
        end
    end
endmodule
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
