// Pipeline control of the core: advance and issue, control transfers, the zero-overhead
// loop registers, halting, core reset, and the core registers. The behavior is specified
// in docs/spec/ct/ct_ctrl.md and docs/spec/ct/pipeline.md. Rule names from these documents
// mark the code that implements them.
//
// The module follows a packet only as far as it needs to. E1 holds everything that is
// known about the packet, E2 to E4 only whether it is a jl. Behind E4 the drain counter is
// enough to know when the last packet has left E11.
//
// A command to the front end is computed in one cycle and registered. Except for the target,
// its payload is loaded in every cycle, because it is valid only together with flush, jump or
// set_lc.
module ct_ctrl import ct_pkg::*; #(
    parameter int CORE_RST_CYCLES = 4,
    parameter int START_PC = 0,
    parameter int FQ_DEPTH = 2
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
    if (CORE_RST_CYCLES != 4) begin : gen_invalid_core_rst_cycles
        $fatal(1, "CORE_RST_CYCLES must be one of 4");
    end
    if (START_PC != 0) begin : gen_invalid_start_pc
        $fatal(1, "START_PC must be one of 0");
    end
    if (FQ_DEPTH != 2 && FQ_DEPTH != 3) begin : gen_invalid_fq_depth
        $fatal(1, "FQ_DEPTH must be one of 2, 3");
    end

    import ct_ctrl_pkg::*;

    // Register numbers in the class CT_RC_SPC
    localparam logic [4:0] SPC_LS = 5'd0;
    localparam logic [4:0] SPC_LR = 5'd4;
    localparam logic [4:0] SPC_LE = 5'd8;
    localparam logic [4:0] SPC_LC = 5'd10;

    localparam logic [2:0]  DELAY_SLOTS  = 3'd5;
    localparam logic [2:0]  DONE_PACKETS = 3'd4;  // Packets that still issue after done
    localparam logic [3:0]  DRAIN_STEPS  = 4'd11; // E1 to E11
    localparam logic [3:0]  LINK_STAGE   = 4'd4;
    localparam int unsigned PM_ADDR_W    = 14;    // 16 KB of program memory
    localparam logic [15:0] LE_FAR       = 16'(FQ_DEPTH + 4); // CTRL_ZOL_KEEP, blocks of 16 B

    localparam int unsigned RST_CNT_W = CORE_RST_CYCLES > 1 ? $clog2(CORE_RST_CYCLES) : 1;
    localparam logic [RST_CNT_W-1:0] RST_CNT_LAST = RST_CNT_W'(CORE_RST_CYCLES - 1);

    // Bit 1 is quiesce_o and bit 0 is core_rst_n_o.
    typedef enum logic [1:0] {
        PH_RESET   = 2'b10,
        PH_RUN     = 2'b01,
        PH_QUIESCE = 2'b11
    } phase_e;

    // What E1 knows about its packet, apart from the start address
    typedef struct packed {
        logic [4:0] len;
        ct_br_ctl_t br;
        logic [3:0] evt;
        ct_iev_t    iev;
    } e1_pkt_t;

    // State that only the tile reset clears
    phase_e               phase_q, phase_d;
    logic                 quiesced_q;           // The previous cycle was in QUIESCE
    logic [RST_CNT_W-1:0] rst_cnt_q, rst_cnt_d; // Complete cycles in RESET, saturating
    logic                 enable_q, enable_d;
    logic                 reset_q, reset_d;
    logic                 pbus_en_q, pbus_en_d;

    // State that the core reset clears
    logic        started_q, started_d;
    logic        core_done_q, core_done_d, core_error_halt_q, core_error_halt_d;
    logic [3:0]  seq_q, seq_d;
    ct_zol_t     zol_q, zol_d;
    logic        drain_q, drain_d;
    logic        cause_err_q, cause_err_d;      // Cause of the drain: 1 is ERR, 0 is DONE
    logic [3:0]  drain_cnt_q, drain_cnt_d;      // Steps of the drain so far
    logic [2:0]  done_cnt_q, done_cnt_d;        // Packets left after done, 0 without done
    logic        zol_wr_q, zol_wr_d;            // Cycle t + 1 after a write to ls, le or lc
    logic        refetch_q;                     // Cycle t + 2 of CTRL_ZOL_REFETCH
    logic        e1_valid_q, e1_valid_d;
    logic [19:0] e1_pc_q;                       // Keeps the last issued address: CORE_PC
    logic [2:0]  e1_slot_q, e1_slot_d;          // Number of the delay slot, 0 for no slot
    logic [4:2]  link_q, link_d;                // The packet in this stage is a jl
    logic        flush_q, flush_d, jump_q, jump_d, set_lc_q, set_lc_d;

    // Data without reset
    e1_pkt_t     e1_q;
    logic [19:0] cmd_pc_q, cmd_pc_d;
    logic [2:0]  cmd_slots_q, cmd_slots_d;
    logic [19:0] target_q, target_d;            // Target of the last transfer taken
    logic [31:0] cmd_lc_q, cmd_lc_d;
    logic        le_far_q, le_far_d;            // le was far from the packet in E1 when it issued

    // Output registers
    logic        long_wait_q, long_wait_d;
    logic        core_stall_q, core_stall_d;
    ct_cevt_t    cevt_q, cevt_d;
    logic        cfg_ack_q, cfg_ack_d;
    logic [31:0] cfg_rdata_q, cfg_rdata_d;

    logic step, iss;

    // ---------------------------------------------------------------------------
    // Phase, start and core reset
    // ---------------------------------------------------------------------------
    logic start, running, core_clear;

    // CTRL_PHASE, CTRL_SOFT_RST
    always_comb begin
        phase_d = phase_q;
        case (phase_q)
            PH_RESET:   if (!reset_q && rst_cnt_q == RST_CNT_LAST) phase_d = PH_RUN;
            PH_RUN:     if (reset_q) phase_d = PH_QUIESCE;
            PH_QUIESCE: if (idle_i == '1 && quiesced_q) phase_d = PH_RESET;
            default:    phase_d = PH_RESET; // no such state
        endcase
    end

    always_comb begin
        rst_cnt_d = '0;
        if (phase_q == PH_RESET)
            rst_cnt_d = rst_cnt_q == RST_CNT_LAST ? rst_cnt_q : rst_cnt_q + 1'b1;
    end

    // CTRL_START
    assign start     = phase_q == PH_RUN && enable_q && !started_q && !reset_q;
    assign started_d = started_q || start;

    // CTRL_RUN, CTRL_PAUSE
    assign running = phase_q == PH_RUN && enable_q && started_q &&
                     !core_done_q && !core_error_halt_q;

    // CTRL_CORE_RST: the state has its reset value from the first cycle of RESET on. Nothing
    // changes it before RUN.
    assign core_clear = !rst_n || phase_d == PH_RESET;

    // ---------------------------------------------------------------------------
    // Advance and issue
    // ---------------------------------------------------------------------------
    logic stalled, link_wait, drain_full, issue_ready;
    logic e1_leaves;    // A packet leaves E1, not a bubble
    logic refetch;      // Cycle t + 1 of CTRL_ZOL_REFETCH
    logic refetch_wait; // CTRL_ZOL_REFETCH blocks iss

    assign stalled    = stall_i != '0;
    assign link_wait  = link_q[LINK_STAGE] && !link_valid_i; // CTRL_LINK_HOLD
    assign drain_full = drain_cnt_q == DRAIN_STEPS;

    // CTRL_ISS, CTRL_STEP, CTRL_BUBBLE, CTRL_DRAIN. step and iss drive the enables of the whole
    // pipeline. The path from stall_i to them has only the OR of its bits and one AND (section
    // 6): the reasons to advance are merged first, and stalled joins last. Gating each reason
    // with stalled would put another OR behind the AND.
    assign issue_ready = !refetch_wait && !link_wait && d_pkt_i.valid && !sys_i.err;
    assign iss         = running && !drain_q && issue_ready && !stalled;
    assign step        = running && (drain_q ? !drain_full : issue_ready) && !stalled;
    assign e1_leaves   = step && e1_valid_q;

    assign seq_d  = seq_q + 4'(iss); // CTRL_SEQ
    assign pipe_o = '{step: step, iss: iss, seq: seq_q};

    // ---------------------------------------------------------------------------
    // Packets in E1 to E4
    // ---------------------------------------------------------------------------
    logic br_taken;  // The transfer of the packet in E1 is taken
    logic br_leaves; // It leaves E1, and delay slot 1 issues

    // PIPE_STEP
    always_comb begin
        e1_valid_d = e1_valid_q;
        link_d     = link_q;
        if (step) begin
            e1_valid_d = iss;
            link_d     = {link_q[3:2], e1_leaves && e1_q.br.link};
        end
    end

    assign br_leaves = iss && br_taken;

    always_comb begin
        e1_slot_d = e1_slot_q;
        if (iss) begin
            if (br_leaves)
                e1_slot_d = 3'd1;
            else if (e1_slot_q == '0 || e1_slot_q == DELAY_SLOTS)
                e1_slot_d = '0;
            else
                e1_slot_d = e1_slot_q + 1'b1;
        end
    end

    // CTRL_LINK, CTRL_COMB
    assign lr_wr_o = '{we:   link_q[LINK_STAGE] && link_valid_i,
                       dst:  '{cls: CT_RC_SPC, idx: SPC_LR},
                       data: {12'b0, link_pc_i},
                       stg:  LINK_STAGE};

    // ---------------------------------------------------------------------------
    // Control transfers
    // ---------------------------------------------------------------------------
    // CTRL_BR_COND
    always_comb begin
        case (e1_q.br.kind)
            CT_BR_ALWAYS: br_taken = e1_valid_q;
            CT_BR_Z:      br_taken = e1_valid_q && a_i == '0;
            CT_BR_NZ:     br_taken = e1_valid_q && a_i != '0;
            default:      br_taken = 1'b0;
        endcase
    end

    // CTRL_BR_TARGET. The target stays for a refetch in the delay slots.
    always_comb begin
        target_d = target_q;
        if (br_leaves) begin
            case (e1_q.br.tsel)
                CT_BRT_P:  target_d = bp_i;
                CT_BRT_LR: target_d = lr_i;
                default:   target_d = e1_q.br.target;
            endcase
        end
    end

    // ---------------------------------------------------------------------------
    // Zero-overhead loop
    // ---------------------------------------------------------------------------
    logic        loops_back;          // The packet in E1 ends the loop and lc is not 1
    logic [31:0] lc_after;            // lc after the packet in E1, without a write in this cycle
    logic        ls_we, le_we, lc_we; // A packet in E1 or E2 writes this register
    ct_zol_t     wr_val;              // The values to write

    // CTRL_ZOL_DEC
    assign loops_back = e1_valid_q && e1_pc_q == zol_q.le && zol_q.lc != 32'd1;
    assign lc_after   = loops_back ? zol_q.lc - 1'b1 : zol_q.lc;

    // CTRL_ZOL_WR, PIPE_YOUNGEST. Only port 2 can hold a write from E2 (CTRL_ENV_OPND), so the
    // fixed priority of the ports 0, 1, 2 lets a write from E1 win. The loop ends with port 0.
    always_comb begin
        ls_we  = 1'b0;
        le_we  = 1'b0;
        lc_we  = 1'b0;
        wr_val = '0;
        for (int p = 2; p >= 0; p--) begin
            if (wr_i[p].we && wr_i[p].dst.cls == CT_RC_SPC) begin
                case (wr_i[p].dst.idx)
                    SPC_LS: begin
                        wr_val.ls = wr_i[p].data[19:0];
                        ls_we     = 1'b1;
                    end
                    SPC_LE: begin
                        wr_val.le = wr_i[p].data[19:0];
                        le_we     = 1'b1;
                    end
                    SPC_LC: begin
                        wr_val.lc = wr_i[p].data;
                        lc_we     = 1'b1;
                    end
                    default: ; // not a register of this module
                endcase
            end
        end
    end

    // PIPE_WB
    always_comb begin
        zol_d = zol_q;
        if (step && ls_we)
            zol_d.ls = wr_val.ls;
        if (step && le_we)
            zol_d.le = wr_val.le;
        if (step && lc_we)
            zol_d.lc = wr_val.lc;
        else if (step && loops_back)
            zol_d.lc = lc_after;
    end

    // CTRL_ZOL_KEEP: le is at least LE_FAR blocks after the packet at pc, modulo 2^16 blocks.
    function automatic logic le_is_far(input logic [19:4] le, input logic [19:4] pc);
        logic [15:0] distance;
        distance = le - pc;
        return distance >= LE_FAR;
    endfunction

    logic keep; // The front end keeps what it has fetched

    assign zol_wr_d = step && (ls_we || le_we || lc_we);

    // CTRL_ZOL_KEEP: in cycle t + 1 the packet P is in E1 and zol_q has the new values. The old
    // le is compared with P in cycle t, while P is in D. If P did not issue, it is a bubble.
    // keep depends only on registers, because it decides iss and step in the same cycle.
    assign le_far_d = le_is_far(zol_q.le[19:4], d_pkt_i.pc[19:4]);
    assign keep     = e1_valid_q && e1_slot_q == '0 && le_far_q &&
                      le_is_far(zol_q.le[19:4], e1_pc_q[19:4]);

    // CTRL_ZOL_REFETCH
    assign refetch      = zol_wr_q && !keep;
    assign refetch_wait = refetch || refetch_q;

    // ---------------------------------------------------------------------------
    // Commands to the front end
    // ---------------------------------------------------------------------------
    logic e1_open_slot; // The packet in E1 is a delay slot, and more of them follow

    assign e1_open_slot = e1_valid_q && e1_slot_q != '0 && e1_slot_q != DELAY_SLOTS;

    // CTRL_JUMP, CTRL_ZOL_SET, CTRL_ZOL_REFETCH, CTRL_CMD_IDLE. A refetch blocks iss, so the two
    // sources of jump exclude each other.
    assign flush_d  = start || refetch;
    assign jump_d   = br_leaves || (refetch && e1_open_slot);
    assign set_lc_d = step && lc_we;

    always_comb begin
        if (!started_q)
            cmd_pc_d = 20'(START_PC);
        else if (e1_slot_q == DELAY_SLOTS)
            cmd_pc_d = target_q;
        else if (e1_slot_q == '0 && loops_back)
            cmd_pc_d = zol_q.ls;
        else
            cmd_pc_d = e1_pc_q + 20'(e1_q.len);
    end

    assign cmd_slots_d = refetch ? DELAY_SLOTS - e1_slot_q : DELAY_SLOTS - 3'd1;

    // jump and set_lc carry the value that lc has in the cycle of the command. A flush does not
    // count a write in the cycle before it. For CTRL_START lc_after is the reset value 1.
    assign cmd_lc_d = lc_we && !flush_d ? wr_val.lc : lc_after;

    assign fcmd_o = '{flush:  flush_q,
                      pc:     cmd_pc_q,
                      jump:   jump_q,
                      slots:  cmd_slots_q,
                      target: target_q,
                      set_lc: set_lc_q,
                      lc:     cmd_lc_q};

    // ---------------------------------------------------------------------------
    // Halting
    // ---------------------------------------------------------------------------
    logic last_done_packet, err_found, halt;

    // CTRL_DONE
    assign last_done_packet = iss && done_cnt_q == 3'd1;

    always_comb begin
        done_cnt_d = done_cnt_q;
        if (iss) begin
            if (done_cnt_q != '0)
                done_cnt_d = done_cnt_q - 1'b1;
            else if (sys_i.done)
                done_cnt_d = DONE_PACKETS;
        end
    end

    // CTRL_ERR: neither a stall nor CTRL_LINK_HOLD delays the drain.
    assign err_found = running && !drain_q && !refetch_wait && d_pkt_i.valid && sys_i.err;

    assign drain_d     = drain_q || last_done_packet || err_found;
    assign cause_err_d = cause_err_q || err_found;
    assign drain_cnt_d = drain_cnt_q + 4'(step && drain_q);

    // CTRL_HALT
    assign halt              = running && drain_full && idle_i == '1;
    assign core_done_d       = core_done_q || (halt && !cause_err_q);
    assign core_error_halt_d = core_error_halt_q || (halt && cause_err_q);

    // ---------------------------------------------------------------------------
    // Events and status outputs
    // ---------------------------------------------------------------------------
    // CTRL_LONG_WAIT
    assign long_wait_d = stall_i.lock != '0 || stall_i.ss || stall_i.ms || stall_i.scd ||
                         stall_i.mcd || stall_i.lockq || stall_i.pbus;

    // CTRL_STALL_OUT
    assign core_stall_d = running && stalled;

    always_comb begin
        cevt_d = '0;
        // CTRL_EVT_RUN
        cevt_d.active   = running;
        cevt_d.disabled = !running;
        // CTRL_EVT_STALL
        if (running) begin
            cevt_d.stall_mem  = stall_i.mem != '0;
            cevt_d.stall_strm = stall_i.ss || stall_i.ms;
            cevt_d.stall_casc = stall_i.scd || stall_i.mcd;
            cevt_d.stall_lock = stall_i.lock != '0;
        end
        // CTRL_EVT_PKT, PIPE_EMPTY
        if (e1_leaves) begin
            cevt_d.instr  = e1_q.evt;
            cevt_d.iev    = e1_q.iev;
            cevt_d.pm_oor = e1_pc_q[19:PM_ADDR_W] != '0;
        end
    end

    // ---------------------------------------------------------------------------
    // Configuration port
    // ---------------------------------------------------------------------------
    logic        cfg_active, cfg_rd, cfg_wr;
    logic [31:0] status;

    // CFG_ONCE: the request seen during the acknowledge belongs to the finished access.
    assign cfg_active = cfg_req_i && !cfg_ack_q;
    assign cfg_rd     = cfg_active && !cfg_we_i;
    assign cfg_wr     = cfg_active && cfg_we_i;

    // CFG_ACK, CTRL_CFG_LAT
    assign cfg_ack_d = cfg_active;

    always_comb begin
        enable_d  = enable_q;
        reset_d   = reset_q;
        pbus_en_d = pbus_en_q;
        if (cfg_wr) begin
            case (cfg_addr_i)
                20'(CORE_CONTROL_OFFSET): begin
                    enable_d = cfg_wdata_i[CORE_CONTROL_ENABLE_LSB];
                    reset_d  = cfg_wdata_i[CORE_CONTROL_RESET_LSB];
                end
                20'(CORE_PROCESSOR_BUS_OFFSET):
                    pbus_en_d = cfg_wdata_i[CORE_PROCESSOR_BUS_ENABLE_LSB];
                default: ; // CFG_RAZ_WI
            endcase
        end
    end

    // CTRL_CFG_VAL
    always_comb begin
        status = '0;
        status[CORE_STATUS_PBUS_STALL_LSB]       = stall_i.pbus;
        status[CORE_STATUS_CORE_DONE_LSB]        = core_done_q;
        status[CORE_STATUS_ERROR_HALT_LSB]       = core_error_halt_q;
        status[CORE_STATUS_CASC_STALL_MCD_LSB]   = stall_i.mcd;
        status[CORE_STATUS_CASC_STALL_SCD_LSB]   = stall_i.scd;
        status[CORE_STATUS_STREAM_STALL_MS0_LSB] = stall_i.ms;
        status[CORE_STATUS_STREAM_STALL_SS0_LSB] = stall_i.ss;
        status[CORE_STATUS_LOCK_STALL_MSB:CORE_STATUS_LOCK_STALL_LSB] = stall_i.lock;
        status[CORE_STATUS_MEM_STALL_MSB:CORE_STATUS_MEM_STALL_LSB]   = stall_i.mem;
        status[CORE_STATUS_RESET_LSB]            = phase_q != PH_RUN;
        status[CORE_STATUS_ENABLE_LSB]           = running;
    end

    // CTRL_CFG_VAL, CFG_RDATA
    always_comb begin
        cfg_rdata_d = '0;
        if (cfg_rd) begin
            case (cfg_addr_i)
                20'(CORE_PC_OFFSET):     cfg_rdata_d[CORE_PC_PC_MSB:CORE_PC_PC_LSB] = e1_pc_q;
                20'(CORE_SP_OFFSET):     cfg_rdata_d[CORE_SP_SP_MSB:CORE_SP_SP_LSB] = sp_i;
                20'(CORE_LR_OFFSET):     cfg_rdata_d[CORE_LR_LR_MSB:CORE_LR_LR_LSB] = lr_i;
                20'(CORE_LS_OFFSET):     cfg_rdata_d[CORE_LS_LS_MSB:CORE_LS_LS_LSB] = zol_q.ls;
                20'(CORE_LE_OFFSET):     cfg_rdata_d[CORE_LE_LE_MSB:CORE_LE_LE_LSB] = zol_q.le;
                20'(CORE_LC_OFFSET):     cfg_rdata_d[CORE_LC_LC_MSB:CORE_LC_LC_LSB] = zol_q.lc;
                20'(CORE_CR_OFFSET):     cfg_rdata_d[CORE_CR_CR_MSB:CORE_CR_CR_LSB] = cr_i;
                20'(CORE_SR_OFFSET):     cfg_rdata_d[CORE_SR_SR_MSB:CORE_SR_SR_LSB] = sr_i;
                20'(CORE_CONTROL_OFFSET): begin
                    cfg_rdata_d[CORE_CONTROL_RESET_LSB]  = reset_q;
                    cfg_rdata_d[CORE_CONTROL_ENABLE_LSB] = enable_q;
                end
                20'(CORE_STATUS_OFFSET): cfg_rdata_d = status;
                20'(CORE_PROCESSOR_BUS_OFFSET):
                    cfg_rdata_d[CORE_PROCESSOR_BUS_ENABLE_LSB] = pbus_en_q;
                default: ; // CFG_RAZ_WI
            endcase
        end
    end

    // ---------------------------------------------------------------------------
    // Registers
    // ---------------------------------------------------------------------------
    // CTRL_RST
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            phase_q      <= PH_RESET;
            quiesced_q   <= 1'b0;
            rst_cnt_q    <= '0;
            enable_q     <= 1'b0;
            reset_q      <= 1'b1;
            pbus_en_q    <= 1'b0;
            long_wait_q  <= 1'b0;
            core_stall_q <= 1'b0;
            cevt_q       <= '0;
            cfg_ack_q    <= 1'b0;
            cfg_rdata_q  <= '0;
        end else begin
            phase_q      <= phase_d;
            quiesced_q   <= phase_q == PH_QUIESCE;
            rst_cnt_q    <= rst_cnt_d;
            enable_q     <= enable_d;
            reset_q      <= reset_d;
            pbus_en_q    <= pbus_en_d;
            long_wait_q  <= long_wait_d;
            core_stall_q <= core_stall_d;
            cevt_q       <= cevt_d;
            cfg_ack_q    <= cfg_ack_d;
            cfg_rdata_q  <= cfg_rdata_d;
        end
    end

    // CTRL_RST, CTRL_CORE_RST, PIPE_RST
    always_ff @(posedge clk) begin
        if (core_clear) begin
            started_q         <= 1'b0;
            core_done_q       <= 1'b0;
            core_error_halt_q <= 1'b0;
            seq_q             <= '0;
            zol_q             <= '{lc: 32'd1, default: '0};
            drain_q           <= 1'b0;
            cause_err_q       <= 1'b0;
            drain_cnt_q       <= '0;
            done_cnt_q        <= '0;
            zol_wr_q          <= 1'b0;
            refetch_q         <= 1'b0;
            e1_valid_q        <= 1'b0;
            e1_pc_q           <= '0;
            e1_slot_q         <= '0;
            link_q            <= '0;
            flush_q           <= 1'b0;
            jump_q            <= 1'b0;
            set_lc_q          <= 1'b0;
        end else begin
            started_q         <= started_d;
            core_done_q       <= core_done_d;
            core_error_halt_q <= core_error_halt_d;
            seq_q             <= seq_d;
            zol_q             <= zol_d;
            drain_q           <= drain_d;
            cause_err_q       <= cause_err_d;
            drain_cnt_q       <= drain_cnt_d;
            done_cnt_q        <= done_cnt_d;
            zol_wr_q          <= zol_wr_d;
            refetch_q         <= refetch;
            e1_valid_q        <= e1_valid_d;
            if (iss)
                e1_pc_q       <= d_pkt_i.pc;
            e1_slot_q         <= e1_slot_d;
            link_q            <= link_d;
            flush_q           <= flush_d;
            jump_q            <= jump_d;
            set_lc_q          <= set_lc_d;
        end
    end

    // Data that is valid only together with e1_valid_q, flush_q, jump_q or set_lc_q. PIPE_CTL: the
    // control words count only when the packet issues.
    always_ff @(posedge clk) begin
        if (iss)
            e1_q    <= '{len: d_pkt_i.len, br: br_i, evt: sys_i.evt, iev: iev_i};
        cmd_pc_q    <= cmd_pc_d;
        cmd_slots_q <= cmd_slots_d;
        target_q    <= target_d;
        cmd_lc_q    <= cmd_lc_d;
        le_far_q    <= le_far_d;
    end

    // CTRL_RST_OUT, CTRL_EN_OUT
    assign {quiesce_o, core_rst_n_o} = phase_q;
    assign core_enable_o     = enable_q;
    assign pbus_en_o         = pbus_en_q;
    assign zol_o             = zol_q;
    assign core_done_o       = core_done_q;
    assign core_error_halt_o = core_error_halt_q;
    assign long_wait_o       = long_wait_q;
    assign core_stall_o      = core_stall_q;
    assign cevt_o            = cevt_q;
    assign cfg_ack_o         = cfg_ack_q;
    assign cfg_rdata_o       = cfg_rdata_q;

    // Inputs that have no use here: the contents of the packet, which ct_decode reads, the
    // stage of the writes, which the priority of the ports makes unnecessary, and the write data
    // bits that no register defines.
    logic [4:0] unused_inputs;
    assign unused_inputs = {^d_pkt_i.bits, ^cfg_wdata_i[31:2],
                            ^wr_i[2].stg, ^wr_i[1].stg, ^wr_i[0].stg};
endmodule
