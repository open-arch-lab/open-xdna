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
`ifdef CT_CTRL_FAULT
    localparam int FAULT = `CT_CTRL_FAULT;
`elsif CT_CTRL_FAULT_BANK
    int FAULT;
    initial if (!$value$plusargs("fault=%d", FAULT)) FAULT = 0;
`else
    localparam int FAULT = 0;
`endif

    localparam logic [1:0] PH_RESET = 2'd0;
    localparam logic [1:0] PH_RUN = 2'd1;
    localparam logic [1:0] PH_QUIESCE = 2'd2;
    localparam logic [3:0] CT_RC_SPC_LOCAL = 4'd7;

    logic [1:0] phase_q;
    logic enable_q, reset_q, started_q, halted_q;
    logic drain_q, cause_q, quiesce_first_q;
    logic [4:0] drain_count_q;
    logic [3:0] done_count_q;
    logic [2:0] reset_count_q;
    logic [3:0] seq_q;
    logic [19:0] ls_q, le_q, pc_q;
    logic [31:0] lc_q;
    logic pbus_enable_q;
    logic refetch_due_q, refetch_flush_q;
    logic [2:0] next_slot_q, e1_slot_q;
    logic [19:0] next_target_q, e1_target_q;

    logic [3:0] stage_valid_q;
    logic [19:0] stage_pc_q [0:3];
    logic [4:0] stage_len_q [0:3];
    logic [2:0] stage_kind_q [0:3];
    logic stage_link_q [0:3];
    logic [1:0] stage_tsel_q [0:3];
    logic [19:0] stage_target_q [0:3];
    logic [3:0] stage_evt_q [0:3];
    logic [10:0] stage_iev_q [0:3];

    wire stall_any = |stall_i;
    wire run_now = (phase_q == PH_RUN) && enable_q && started_q && !halted_q;
    wire link_hold = stage_valid_q[3] && stage_link_q[3] && !link_valid_i && !drain_q && FAULT != 15;
    wire refetch_block = refetch_due_q || refetch_flush_q;
    wire pipe_iss = (run_now || (FAULT == 6 && phase_q == PH_RUN && started_q && !enable_q)) &&
                    !stall_any && !link_hold && d_pkt_i.valid && !refetch_block && !drain_q &&
                    !sys_i.err && !(FAULT == 7 && seq_q == 3);
    wire pipe_step = pipe_iss ||
                     (run_now && !stall_any && drain_q && (drain_count_q < (FAULT == 8 ? 5'd10 : 5'd11))) ||
                     (FAULT == 9 && run_now && !stall_any && !d_pkt_i.valid && seq_q == 0);
    wire branch_taken = stage_valid_q[0] &&
                        (stage_kind_q[0] == 3'd1 ||
                         (stage_kind_q[0] == 3'd2 && (FAULT == 11 ? {1'b0, a_i[30:0]} : a_i) == 32'd0) ||
                         (stage_kind_q[0] == 3'd3 && (FAULT == 11 ? {1'b0, a_i[30:0]} : a_i) != 32'd0));
    wire [19:0] branch_target = stage_tsel_q[0] == 2'd0 ? stage_target_q[0] :
                                stage_tsel_q[0] == 2'd1 ? bp_i ^ (FAULT == 12 ? 20'h10 : 20'h0) : lr_i;
    wire loop_end = stage_valid_q[0] && stage_pc_q[0] == le_q && lc_q != 32'd1;
    wire zol_ls_write = wr_i[0].we && wr_i[0].dst.cls == CT_RC_SPC_LOCAL && wr_i[0].dst.idx == 5'd0 ||
                        wr_i[1].we && wr_i[1].dst.cls == CT_RC_SPC_LOCAL && wr_i[1].dst.idx == 5'd0 ||
                        wr_i[2].we && wr_i[2].dst.cls == CT_RC_SPC_LOCAL && wr_i[2].dst.idx == 5'd0;
    wire zol_le_write = wr_i[0].we && wr_i[0].dst.cls == CT_RC_SPC_LOCAL && wr_i[0].dst.idx == 5'd8 ||
                        wr_i[1].we && wr_i[1].dst.cls == CT_RC_SPC_LOCAL && wr_i[1].dst.idx == 5'd8 ||
                        wr_i[2].we && wr_i[2].dst.cls == CT_RC_SPC_LOCAL && wr_i[2].dst.idx == 5'd8;
    wire zol_lc_write = wr_i[0].we && wr_i[0].dst.cls == CT_RC_SPC_LOCAL && wr_i[0].dst.idx == 5'd10 ||
                        wr_i[1].we && wr_i[1].dst.cls == CT_RC_SPC_LOCAL && wr_i[1].dst.idx == 5'd10 ||
                        wr_i[2].we && wr_i[2].dst.cls == CT_RC_SPC_LOCAL && wr_i[2].dst.idx == 5'd10;
    wire zol_write = zol_ls_write || zol_le_write || zol_lc_write;
    wire cfg_accept = rst_n && cfg_req_i &&
                      (!cfg_ack_o || (FAULT == 35 && cfg_we_i && cfg_addr_i == 20'h32000));
    wire error_now = run_now && d_pkt_i.valid && sys_i.err && !refetch_block &&
                     !(FAULT == 21 && stall_any);

    always_comb begin
        pipe_o = '0;
        pipe_o.step = pipe_step;
        pipe_o.iss = pipe_iss;
        pipe_o.seq = seq_q;

        zol_o = '0;
        zol_o.ls = ls_q;
        zol_o.le = le_q;
        zol_o.lc = lc_q;

        core_rst_n_o = phase_q != PH_RESET;
        quiesce_o = phase_q != PH_RUN;
        if (FAULT == 3 && phase_q == PH_QUIESCE && quiesce_first_q)
            quiesce_o = 1'b0;
        core_enable_o = enable_q;
        pbus_en_o = pbus_enable_q;

        lr_wr_o = '0;
        if (stage_valid_q[3] && stage_link_q[3] && link_valid_i) begin
            lr_wr_o.we = 1'b1;
            lr_wr_o.dst.cls = ct_rc_e'(CT_RC_SPC_LOCAL);
            lr_wr_o.dst.idx = 5'd4;
            lr_wr_o.data = {{12{1'b0}}, link_pc_i} ^ (FAULT == 14 ? 32'h10 : 32'h0);
            lr_wr_o.stg = 4'd4;
        end
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            phase_q <= PH_RESET;
            enable_q <= 1'b0;
            reset_q <= 1'b1;
            started_q <= 1'b0;
            halted_q <= 1'b0;
            drain_q <= 1'b0;
            cause_q <= 1'b0;
            quiesce_first_q <= 1'b0;
            drain_count_q <= '0;
            done_count_q <= '0;
            reset_count_q <= '0;
            seq_q <= '0;
            ls_q <= '0;
            le_q <= '0;
            lc_q <= FAULT == 32 ? 32'd3 : 32'd1;
            pc_q <= '0;
            pbus_enable_q <= 1'b0;
            refetch_due_q <= 1'b0;
            refetch_flush_q <= 1'b0;
            next_slot_q <= '0;
            next_target_q <= '0;
            e1_slot_q <= '0;
            e1_target_q <= '0;
            stage_valid_q <= '0;
            for (int i = 0; i < 4; i++) begin
                stage_pc_q[i] <= '0;
                stage_len_q[i] <= '0;
                stage_kind_q[i] <= '0;
                stage_link_q[i] <= 1'b0;
                stage_tsel_q[i] <= '0;
                stage_target_q[i] <= '0;
                stage_evt_q[i] <= '0;
                stage_iev_q[i] <= '0;
            end
            fcmd_o <= '0;
            cevt_o <= '0;
            long_wait_o <= 1'b0;
            core_done_o <= 1'b0;
            core_error_halt_o <= 1'b0;
            core_stall_o <= 1'b0;
            cfg_ack_o <= 1'b0;
            cfg_rdata_o <= '0;
        end else begin
            fcmd_o <= '0;
            refetch_due_q <= pipe_step && stage_valid_q[0] && zol_write;
            refetch_flush_q <= refetch_due_q;
            if (refetch_due_q && !(FAULT == 18 && stall_any)) begin
                fcmd_o.flush <= 1'b1;
                fcmd_o.lc <= loop_end ? lc_q - 1'b1 : lc_q;
                if (!stage_valid_q[0]) begin
                    fcmd_o.pc <= 20'hcafe0;
                    fcmd_o.lc <= 32'hfacecafe;
                end else if (e1_slot_q == 5) begin
                    fcmd_o.pc <= e1_target_q;
                end else if (e1_slot_q != 0) begin
                    fcmd_o.pc <= stage_pc_q[0] + {15'b0, stage_len_q[0]};
                    fcmd_o.jump <= 1'b1;
                    fcmd_o.slots <= 3'd5 - e1_slot_q;
                    fcmd_o.target <= e1_target_q;
                end else begin
                    fcmd_o.pc <= loop_end ? ls_q : stage_pc_q[0] + {15'b0, stage_len_q[0]};
                end
            end
            if (cfg_ack_o) begin
                cfg_ack_o <= 1'b0;
                cfg_rdata_o <= '0;
            end
            if (cfg_accept) begin
                cfg_ack_o <= !(FAULT == 30 && cfg_addr_i == 20'h31100);
                if (FAULT == 36 && cfg_we_i && cfg_addr_i == 20'h32000)
                    cfg_rdata_o <= cfg_wdata_i | 32'h80000000;
                if (!cfg_we_i) begin
                    case (cfg_addr_i)
                        20'h31100: cfg_rdata_o <= {{12{1'b0}}, (FAULT == 31 && pipe_iss) ? d_pkt_i.pc : pc_q};
                        20'h31120: cfg_rdata_o <= {{12{1'b0}}, sp_i};
                        20'h31130: cfg_rdata_o <= {{12{1'b0}}, lr_i};
                        20'h31140: cfg_rdata_o <= {{12{1'b0}}, ls_q};
                        20'h31150: cfg_rdata_o <= {{12{1'b0}}, le_q};
                        20'h31160: cfg_rdata_o <= lc_q;
                        20'h31170: cfg_rdata_o <= {{4{1'b0}}, cr_i};
                        20'h31180: cfg_rdata_o <= {{9{1'b0}}, sr_i};
                        20'h32000: cfg_rdata_o <= {30'd0, reset_q, enable_q};
                        20'h32004: begin
                            cfg_rdata_o <= 32'd0;
                            cfg_rdata_o[21] <= stall_i.pbus;
                            cfg_rdata_o[20] <= core_done_o;
                            cfg_rdata_o[19] <= core_error_halt_o;
                            cfg_rdata_o[15] <= stall_i.mcd;
                            cfg_rdata_o[14] <= stall_i.scd;
                            cfg_rdata_o[12] <= stall_i.ms;
                            cfg_rdata_o[10] <= stall_i.ss;
                            cfg_rdata_o[9:6] <= stall_i.lock;
                            cfg_rdata_o[5:2] <= stall_i.mem;
                            cfg_rdata_o[1] <= phase_q != PH_RUN;
                            cfg_rdata_o[0] <= run_now;
                        end
                        20'h32038: cfg_rdata_o <= {31'd0, pbus_enable_q};
                        default: cfg_rdata_o <= FAULT == 37 && cfg_addr_i == 20'h314fc ? 32'h10 : 32'd0;
                    endcase
                end else if (cfg_addr_i == 20'h32000) begin
                    reset_q <= cfg_wdata_i[1];
                    enable_q <= cfg_wdata_i[0];
                end else if (cfg_addr_i == 20'h32038) begin
                    pbus_enable_q <= cfg_wdata_i[0] && FAULT != 29;
                end
            end
            if (FAULT == 34 && phase_q == PH_RESET && !cfg_req_i && !cfg_ack_o && reset_count_q == 0)
                cfg_ack_o <= 1'b1;

            if (phase_q == PH_RESET) begin
                if (reset_count_q != CORE_RST_CYCLES[2:0])
                    reset_count_q <= reset_count_q + 1'b1;
                if (!reset_q && reset_count_q + 1'b1 >= (FAULT == 2 ?
                    CORE_RST_CYCLES[2:0] - 3'd1 : CORE_RST_CYCLES[2:0])) begin
                    phase_q <= PH_RUN;
                    reset_count_q <= '0;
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
                    phase_q <= (FAULT == 4 && !reset_q) ? PH_RUN : PH_RESET;
                    started_q <= 1'b0;
                    halted_q <= 1'b0;
                    drain_q <= 1'b0;
                    drain_count_q <= '0;
                    done_count_q <= '0;
                    cause_q <= 1'b0;
                    seq_q <= FAULT == 33 ? 4'd8 : 4'd0;
                    ls_q <= '0;
                    le_q <= '0;
                    lc_q <= 32'd1;
                    pc_q <= '0;
                    refetch_due_q <= 1'b0;
                    refetch_flush_q <= 1'b0;
                    next_slot_q <= '0;
                    e1_slot_q <= '0;
                    fcmd_o <= '0;
                    stage_valid_q <= '0;
                    core_done_o <= 1'b0;
                    core_error_halt_o <= 1'b0;
                end
            end

            if (phase_q == PH_RUN && enable_q && !started_q && !reset_q) begin
                started_q <= 1'b1;
                fcmd_o.flush <= 1'b1;
                fcmd_o.pc <= START_PC[19:0] + (FAULT == 5 ? 20'd2 : 20'd0);
                fcmd_o.lc <= 32'd1;
            end
            if (FAULT == 19 && run_now && !d_pkt_i.valid && !refetch_block && seq_q == 0)
                fcmd_o.jump <= 1'b1;

            if (pipe_iss)
                seq_q <= seq_q + ((FAULT == 10 && seq_q == 4'hf) ? 4'd2 : 4'd1);
            if (pipe_iss)
                pc_q <= d_pkt_i.pc;

            if (pipe_step) begin
                if (drain_q)
                    drain_count_q <= drain_count_q + ((FAULT == 22 && drain_count_q == 5'd10) ? 5'd2 : 5'd1);
                if (pipe_iss && branch_taken) begin
                    fcmd_o.jump <= 1'b1;
                    fcmd_o.slots <= FAULT == 13 ? 3'd3 : 3'd4;
                    fcmd_o.target <= branch_target;
                    fcmd_o.lc <= zol_write ? 32'h0badf00d :
                                 loop_end ? lc_q - 1'b1 : lc_q;
                    e1_slot_q <= 3'd1;
                    e1_target_q <= branch_target;
                    next_slot_q <= 3'd2;
                    next_target_q <= branch_target;
                end else if (pipe_iss) begin
                    e1_slot_q <= next_slot_q;
                    e1_target_q <= next_target_q;
                    if (next_slot_q == 5)
                        next_slot_q <= '0;
                    else if (next_slot_q != 0)
                        next_slot_q <= next_slot_q + 1'b1;
                end else begin
                    e1_slot_q <= '0;
                end
                if (loop_end && !(FAULT == 17 && lc_q == 2))
                    lc_q <= lc_q - 1'b1;
                if (stage_valid_q[0]) begin
                    for (int i = 0; i < 3; i++) begin
                        if (wr_i[i].we && wr_i[i].dst.cls == CT_RC_SPC_LOCAL && !(FAULT == 16 && i == 2)) begin
                            case (wr_i[i].dst.idx)
                                5'd0: ls_q <= wr_i[i].data[19:0];
                                5'd8: le_q <= wr_i[i].data[19:0];
                                5'd10: lc_q <= wr_i[i].data;
                                default: ;
                            endcase
                        end
                    end
                end

                if (pipe_iss) begin
                    if (done_count_q != 0)
                        done_count_q <= done_count_q - 1'b1;
                    else if (sys_i.done)
                        done_count_q <= FAULT == 20 ? 4'd3 : 4'd4;
                end

                stage_valid_q[3] <= stage_valid_q[2];
                stage_valid_q[2] <= stage_valid_q[1];
                stage_valid_q[1] <= stage_valid_q[0];
                stage_valid_q[0] <= pipe_iss;
                for (int i = 3; i > 0; i--) begin
                    stage_pc_q[i] <= stage_pc_q[i-1];
                    stage_len_q[i] <= stage_len_q[i-1];
                    stage_kind_q[i] <= stage_kind_q[i-1];
                    stage_link_q[i] <= stage_link_q[i-1];
                    stage_tsel_q[i] <= stage_tsel_q[i-1];
                    stage_target_q[i] <= stage_target_q[i-1];
                    stage_evt_q[i] <= stage_evt_q[i-1];
                    stage_iev_q[i] <= stage_iev_q[i-1];
                end
                if (pipe_iss) begin
                    stage_pc_q[0] <= d_pkt_i.pc;
                    stage_len_q[0] <= d_pkt_i.len;
                    stage_kind_q[0] <= br_i.kind;
                    stage_link_q[0] <= br_i.link;
                    stage_tsel_q[0] <= br_i.tsel;
                    stage_target_q[0] <= br_i.target;
                    stage_evt_q[0] <= sys_i.evt;
                    stage_iev_q[0] <= iev_i;
                end else begin
                    stage_pc_q[0] <= '0;
                    stage_len_q[0] <= '0;
                    stage_kind_q[0] <= '0;
                    stage_link_q[0] <= 1'b0;
                    stage_tsel_q[0] <= '0;
                    stage_target_q[0] <= '0;
                    stage_evt_q[0] <= '0;
                    stage_iev_q[0] <= '0;
                end
            end

            if (!drain_q && run_now) begin
                if (error_now) begin
                    drain_q <= 1'b1;
                    cause_q <= 1'b0;
                    drain_count_q <= '0;
                    done_count_q <= '0;
                end else if (done_count_q == 1 && pipe_iss) begin
                    drain_q <= 1'b1;
                    cause_q <= 1'b1;
                    drain_count_q <= '0;
                end
            end
            if (run_now && drain_q && drain_count_q == (FAULT == 23 ? 5'd10 : 5'd11) && &idle_i) begin
                halted_q <= 1'b1;
                drain_q <= 1'b0;
                if (cause_q)
                    core_done_o <= 1'b1;
                else
                    core_error_halt_o <= 1'b1;
            end

            long_wait_o <= |{stall_i.lock, stall_i.ss, stall_i.ms, stall_i.scd,
                              stall_i.mcd, (stall_i.lockq && FAULT != 24), stall_i.pbus};
            core_stall_o <= run_now && stall_any && !(FAULT == 28 && stall_i.vec && !(|stall_i[14:1]));
            cevt_o <= '0;
            cevt_o.active <= run_now || (FAULT == 1 && phase_q == PH_RUN && started_q && !enable_q);
            cevt_o.disabled <= !run_now && !(FAULT == 26 && phase_q == PH_RESET);
            cevt_o.stall_mem <= run_now && (|stall_i.mem) && !(FAULT == 25 && stall_i.ss);
            cevt_o.stall_lock <= run_now && (|stall_i.lock);
            cevt_o.stall_strm <= run_now && (stall_i.ss || stall_i.ms);
            cevt_o.stall_casc <= run_now && (stall_i.scd || stall_i.mcd);
            if (pipe_step && stage_valid_q[0]) begin
                cevt_o.instr <= FAULT == 27 && stage_evt_q[0][0] ? 4'd0 : stage_evt_q[0];
                cevt_o.iev <= stage_iev_q[0];
                cevt_o.pm_oor <= stage_pc_q[0] >= 20'h04000;
            end
        end
    end
endmodule
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
