// Port-only control checks for ct_lsu.
/* verilator lint_off UNUSEDSIGNAL */
module ct_lsu_checks import oxd_pkg::*, ct_pkg::*; #(
    parameter int DM_RD_LAT = 1
) (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input logic [2:0] nbr_i,
    input ct_ls_ctl_t [2:0] ctl_i,
    input logic [2:0][19:0] addr_i,
    input logic [31:0] st_i,
    input logic [31:0] sb_i,
    input logic [255:0] vs_i,
    input logic [127:0] vq_i,
    input logic [255:0] cv4_i,
    input logic [255:0] cv6_i,
    input logic long_wait_i,
    input logic quiesce_i,
    input oxd_dm_req_t [11:0] dm_req_o,
    input oxd_dm_rsp_t [11:0] dm_rsp_i,
    input ct_swr_t swr_o,
    input ct_vwr_t vwra_o,
    input ct_vwr_t vwrb_o,
    input logic [255:0] raw_a_o,
    input logic [255:0] raw_b_o,
    input logic [3:0] stall_o,
    input logic [9:0] st_pend_o,
    input logic evt_oor_o,
    input logic evt_unavail_o,
    input logic idle_o
);
    logic defined;
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );
    localparam int LANES = 4;
    localparam int PORTS = 12;
    localparam logic [PORTS-1:0] LDA_PORTS = 12'b001_001_001_001;
    localparam logic [PORTS-1:0] LDB_PORTS = 12'b010_010_010_010;
    localparam logic [PORTS-1:0] READ_PORTS = LDA_PORTS | LDB_PORTS;
    localparam int OPS = 5;
    localparam int LDA = 0, LDB = 1, STORE = 2, SUBWORD = 3;
    localparam int SUB = 0, LATE = 1, A = 2, B = 3, EARLY = 4;

    function automatic logic scalar_dst_ok(input ct_ls_ctl_t ctl);
        if (ctl.op != CT_LS_W)
            return ctl.sdst.cls == CT_RC_R;
        // ISA 2.2.1: mLdaScl, including its sole special register lr.
        case (ctl.sdst.cls)
            CT_RC_R: return 1'b1;
            CT_RC_P, CT_RC_M, CT_RC_DN, CT_RC_DJ, CT_RC_DC:
                return ctl.sdst.idx < 5'd8;
            CT_RC_SPC: return ctl.sdst.idx == 5'd4;
            default: return 1'b0;
        endcase
    endfunction

    function automatic logic vector_dst_ok(input ct_ls_ctl_t ctl, input logic lda);
        if (ctl.op == CT_LS_Q)
            return ctl.vdst.file == CT_VF_Q && ctl.vdst.idx < 4'd4 &&
                ctl.vdst.mask == 4'b0001;
        if (ctl.vdst.file == CT_VF_X)
            return ctl.vdst.idx < 4'd12 &&
                (ctl.vdst.mask == 4'b0001 || ctl.vdst.mask == 4'b0010);
        return lda && ctl.op == CT_LS_V256 && ctl.vdst.file == CT_VF_CM &&
            ctl.vdst.idx < 4'd9 && (ctl.vdst.mask == 4'b0001 ||
             ctl.vdst.mask == 4'b0010 || ctl.vdst.mask == 4'b0100 ||
             ctl.vdst.mask == 4'b1000);
    endfunction

    function automatic logic lda_ctl_ok(input ct_ls_ctl_t ctl);
        if (ctl.st)
            return ctl.op == CT_LS_S8 || ctl.op == CT_LS_S16;
        case (ctl.op)
            CT_LS_NONE, CT_LS_RAW: return 1'b1;
            CT_LS_W, CT_LS_S8, CT_LS_U8, CT_LS_S16, CT_LS_U16:
                return scalar_dst_ok(ctl);
            CT_LS_Q, CT_LS_V128, CT_LS_V256: return vector_dst_ok(ctl, 1'b1);
            default: return 1'b0;
        endcase
    endfunction

    function automatic logic ldb_ctl_ok(input ct_ls_ctl_t ctl);
        return !ctl.st && (ctl.op == CT_LS_NONE || ctl.op == CT_LS_RAW ||
            ((ctl.op == CT_LS_V128 || ctl.op == CT_LS_V256) &&
             vector_dst_ok(ctl, 1'b0)));
    endfunction

    function automatic logic st_ctl_ok(input ct_ls_ctl_t ctl);
        if (!ctl.st)
            return 1'b0;
        case (ctl.op)
            CT_LS_NONE, CT_LS_W, CT_LS_Q, CT_LS_V128, CT_LS_V256,
            CT_LS_CV4, CT_LS_CV6: return 1'b1;
            default: return 1'b0;
        endcase
    endfunction

    typedef struct packed {
        logic valid;
        logic unavailable;
        logic done;
        logic voided;
        logic [1:0] direction;
        logic [2:0] bank;
        logic wide;
    } operation_t;

    typedef struct packed {
        logic [3:0] seq;
        logic [LANES-1:0][$bits(operation_t)-1:0] op;
        ct_lsop_e st_op;
        logic subword_half;
        logic [2:0] wb;
        logic issued;
    } packet_t;

    packet_t [11:1] stage_q, stage_next;
    packet_t issue_packet;

    function automatic operation_t decode_address(
        input operation_t op,
        input logic [19:0] addr
    );
        operation_t result;
        logic [3:0] window;
        result = op;
        window = addr[19:16];
        if (!addr[19] && !addr[18])
            window[2] = 1'b1;
        result.direction = window[1:0];
        result.bank = {addr[15:14], addr[4]};
        result.unavailable = window[3];
        if (window >= 4'd4 && window <= 4'd6)
            result.unavailable = !nbr_i[int'(window[1:0])];
        return result;
    endfunction

    function automatic logic present(input operation_t op);
        return op.valid;
    endfunction

    function automatic logic pending(input operation_t op);
        return op.valid && !op.unavailable && !op.done;
    endfunction

    function automatic logic same_bank(input operation_t a, input operation_t b);
        return a.direction == b.direction && a.bank[2:1] == b.bank[2:1] &&
            (a.wide || b.wide || a.bank[0] == b.bank[0]);
    endfunction

    function automatic int apply_level(input int index);
        case (index)
            SUB: return 10;
            LATE: return 6;
            default: return 4;
        endcase
    endfunction

    function automatic int lane_of(input int index);
        case (index)
            SUB: return SUBWORD;
            A: return LDA;
            B: return LDB;
            default: return STORE;
        endcase
    endfunction

    function automatic logic [1:0] channel_of(input int index);
        case (index)
            A: return 2'd0;
            B: return 2'd1;
            default: return 2'd2;
        endcase
    endfunction

    operation_t [OPS-1:0] apply_op, access_op;
    logic [OPS-1:0] dropped;
    logic [OPS-1:0] grant_done, access_pending, access_block, apply_block;
    logic [OPS-1:0] access_req, apply_req, void_grant;
    logic [OPS-1:0][3:0] access_port, apply_port;
    logic [OPS-1:0][5:0] access_tag, apply_tag;
    logic [PORTS-1:0] req, commit, gnt, rvalid;
    logic [PORTS-1:0] req_q, we_q, commit_due_q, read_due_q, env_read_q;
    logic [PORTS-1:0][5:0] tag_q, env_read_tag_q;
    logic [PORTS-1:0] matched_req, next_commit;
    logic [PORTS-1:0] accepted, expected_accepted;
    logic [3:0] expected_stall, stall_q;
    logic reset_q = 1'b0;
    logic quiesce_q, stalled_q, idle_q;
    logic [3:0] seq_q;
    logic soft_pending_q = 1'b0;
    logic [2:0] soft_resets_q = '0;
    logic [2:0] nbr_q;
    logic packet_pending, idle_expected;
    logic [OPS-1:0] idle_pending, idle_work, idle_work_q, idle_drain_kind;
    logic idle_drain_base, idle_drain_quiesce;
    logic subword_e1_step_q, subword_e9_q, subword_e11_q;
    logic [1:0] subword_dir_q;
    logic [3:0] subword_reset_age_q = '0;
    logic [3:0] idle_drain_subword_access;
    logic [4:0] idle_drain_subword_e1;
    logic idle_drain_subword_e9, idle_drain_subword_other;
    logic commit_tag_ok, env_gnt_ok, env_rd_ok;
    logic order_ok, void_ok, one_req_ok;
    logic [OPS-1:0] missed_retry, duplicate_req;
    logic [2:0] completed_channel, retry_channel, apply_channel;
    logic ctl_ok;

    always_comb begin
        ctl_ok = lda_ctl_ok(ctl_i[0]) && ldb_ctl_ok(ctl_i[1]) && st_ctl_ok(ctl_i[2]);
        issue_packet = '0;
        for (int lane = 0; lane < 3; lane++) begin
            operation_t op;
            op = '0;
            op.valid = pipe_i.iss && ctl_i[lane].op != CT_LS_NONE;
            op.wide = ctl_i[lane].op == CT_LS_V256 || ctl_i[lane].op == CT_LS_RAW ||
                ctl_i[lane].op == CT_LS_CV4 || ctl_i[lane].op == CT_LS_CV6;
            issue_packet.op[lane] = op;
        end
        if (pipe_i.iss) begin
            issue_packet.issued = 1'b1;
            issue_packet.seq = pipe_i.seq;
            issue_packet.st_op = ctl_i[2].op;
            issue_packet.subword_half = ctl_i[0].op == CT_LS_S16;
            issue_packet.wb[0] = !ctl_i[0].st && ctl_i[0].op >= CT_LS_W &&
                ctl_i[0].op <= CT_LS_U16;
            issue_packet.wb[1] = ctl_i[0].op == CT_LS_Q ||
                ctl_i[0].op == CT_LS_V128 || ctl_i[0].op == CT_LS_V256;
            issue_packet.wb[2] = ctl_i[1].op == CT_LS_V128 ||
                ctl_i[1].op == CT_LS_V256;
            if (ctl_i[0].st)
                issue_packet.op[SUBWORD] = issue_packet.op[LDA];
        end
    end

    always_comb begin
        for (int i = 0; i < PORTS; i++) begin
            req[i] = dm_req_o[i].req;
            commit[i] = dm_req_o[i].commit;
            gnt[i] = dm_rsp_i[i].gnt;
            rvalid[i] = dm_rsp_i[i].rvalid;
        end
        accepted = req_q & gnt & commit;
        for (int i = 0; i < OPS; i++) begin
            apply_op[i] = operation_t'(stage_q[apply_level(i)].op[lane_of(i)]);
            access_op[i] = operation_t'(stage_q[apply_level(i) + 1].op[lane_of(i)]);
        end
        apply_op[LATE].valid &= stage_q[6].st_op == CT_LS_CV6;
        access_op[LATE].valid &= stage_q[7].st_op == CT_LS_CV6;
        apply_op[EARLY].valid &= stage_q[4].st_op != CT_LS_CV6;
        access_op[EARLY].valid &= stage_q[5].st_op != CT_LS_CV6;

        // The youngest write wins even if its own address is unavailable.
        dropped = '0;
        dropped[SUB] = apply_op[SUB].valid && (apply_op[LATE].valid || apply_op[EARLY].valid);
        dropped[LATE] = apply_op[LATE].valid && apply_op[EARLY].valid;
        for (int i = 0; i < OPS; i++) begin
            apply_port[i] = 4'(3 * int'(apply_op[i].direction) + int'(channel_of(i)));
            access_port[i] = 4'(3 * int'(access_op[i].direction) + int'(channel_of(i)));
            apply_tag[i] = {stage_q[apply_level(i)].seq, channel_of(i)};
            access_tag[i] = {stage_q[apply_level(i) + 1].seq, channel_of(i)};
            apply_req[i] = apply_op[i].valid && req[apply_port[i]] &&
                dm_req_o[apply_port[i]].tag == apply_tag[i];
            access_req[i] = access_op[i].valid && req[access_port[i]] &&
                dm_req_o[access_port[i]].tag == access_tag[i];

            // Completion consumes the observed handshake. The commit
            // property independently verifies the authorization to commit.
            grant_done[i] = pending(access_op[i]) && !reset_q &&
                accepted[access_port[i]] &&
                tag_q[access_port[i]] == access_tag[i];
            access_pending[i] = pending(access_op[i]) && !grant_done[i];
            void_grant[i] = pending(apply_op[i]) && !reset_q &&
                req_q[apply_port[i]] && !commit[apply_port[i]] &&
                tag_q[apply_port[i]] == apply_tag[i] && gnt[apply_port[i]];
        end

        matched_req = '0;
        // LSU_FIRST requires an empty stall mask. Every LSU_RETRY
        // request has an unfinished access and therefore a set stall bit.
        next_commit = req & {PORTS{pipe_i.step || (|stall_o)}};
        expected_accepted = '0;
        expected_stall = '0;
        completed_channel = '0;
        retry_channel = '0;
        apply_channel = '0;
        order_ok = 1'b1;
        missed_retry = '0;
        duplicate_req = '0;
        void_ok = 1'b1;
        for (int i = 0; i < OPS; i++) begin
            apply_block[i] = 1'b0;
            access_block[i] = 1'b0;
            for (int older = 0; older < i; older++) begin
                apply_block[i] |= pending(apply_op[older]) && !dropped[older] &&
                    same_bank(apply_op[older], apply_op[i]);
                access_block[i] |= access_pending[older] &&
                    same_bank(access_op[older], access_op[i]);
            end
            if (access_pending[i])
                expected_stall[access_op[i].direction] = 1'b1;
            if (grant_done[i]) begin
                completed_channel[channel_of(i)] = 1'b1;
                expected_accepted[access_port[i]] = 1'b1;
            end
            if (access_req[i]) begin
                matched_req[access_port[i]] = 1'b1;
                retry_channel[channel_of(i)] = 1'b1;
            end
            if (apply_req[i]) begin
                matched_req[apply_port[i]] = 1'b1;
                apply_channel[channel_of(i)] = 1'b1;
            end
            // LSU_ORDER_1 concerns the three slots of the same packet.
            for (int older = A; older < i; older++) begin
                order_ok &= !(apply_req[i] && !apply_op[i].unavailable &&
                    pending(apply_op[older]) && same_bank(apply_op[older], apply_op[i]));
                order_ok &= !(access_req[i] && !access_op[i].unavailable &&
                    access_pending[older] && same_bank(access_op[older], access_op[i]));
            end
            missed_retry[i] = access_pending[i] && !quiesce_q &&
                !access_block[i] && !access_req[i];
            duplicate_req[i] = access_req[i] && (access_op[i].done || grant_done[i]);
            void_ok &= !(apply_req[i] && (apply_op[i].voided || void_grant[i]));
        end

        stage_next = stage_q;
        idle_pending = '0;
        for (int i = 0; i < OPS; i++) begin
            operation_t applying, accessing;
            applying = apply_op[i];
            accessing = access_op[i];
            applying.voided |= void_grant[i];
            if (dropped[i])
                applying.done = 1'b1;
            accessing.done |= grant_done[i];
            if (apply_op[i].valid)
                stage_next[apply_level(i)].op[lane_of(i)] = applying;
            if (access_op[i].valid)
                stage_next[apply_level(i) + 1].op[lane_of(i)] = accessing;
        end
        for (int level = 1; level <= 11; level++) begin
            logic store_pending;
            store_pending = pending(operation_t'(stage_q[level].op[STORE]));
            idle_pending[A] |= pending(operation_t'(stage_q[level].op[LDA]));
            idle_pending[B] |= pending(operation_t'(stage_q[level].op[LDB]));
            idle_pending[SUB] |= pending(operation_t'(stage_q[level].op[SUBWORD])) &&
                !(level == apply_level(SUB) && dropped[SUB]);
            if (stage_q[level].st_op == CT_LS_CV6)
                idle_pending[LATE] |= store_pending && !(level == apply_level(LATE) && dropped[LATE]);
            else
                idle_pending[EARLY] |= store_pending;
        end
        packet_pending = |idle_pending;
        idle_expected = !reset_q && req_q == '0 && read_due_q == '0 &&
            (!packet_pending || quiesce_q);

        // Classify a drain by its last packet operation or returned read.
        // If several kinds were outstanding, prefer the later access level.
        idle_drain_kind = '0;
        if (idle_expected && !quiesce_q) begin
            if (idle_work_q[SUB])
                idle_drain_kind[SUB] = 1'b1;
            else if (idle_work_q[LATE])
                idle_drain_kind[LATE] = 1'b1;
            else if (idle_work_q[EARLY])
                idle_drain_kind[EARLY] = 1'b1;
            else if (idle_work_q[B])
                idle_drain_kind[B] = 1'b1;
            else if (idle_work_q[A])
                idle_drain_kind[A] = 1'b1;
        end
        idle_drain_base = idle_expected && !quiesce_q && idle_work_q == '0;
        idle_drain_quiesce = idle_expected && quiesce_q;

        // Partition the original subword drain by the prior pending stage.
        // E11 takes priority over E9 if both had pending writes.
        idle_drain_subword_access = idle_drain_kind[SUB] && subword_e11_q ?
            (4'b0001 << subword_dir_q) : '0;
        idle_drain_subword_e9 = idle_drain_kind[SUB] && !subword_e11_q && subword_e9_q;
        // With E9/E11 excluded, the only pending subword write that can
        // disappear on a non-reset edge is an unavailable E1 to E2 move.
        idle_drain_subword_other = idle_expected && !quiesce_q &&
            !subword_e11_q && !subword_e9_q && subword_e1_step_q &&
            present(stage_q[2].op[SUBWORD]) && !pending(stage_q[2].op[SUBWORD]);
        idle_drain_subword_e1[0] = idle_drain_subword_other && subword_reset_age_q < 4'd10;
        idle_drain_subword_e1[1] = idle_drain_subword_other && subword_reset_age_q == 4'd10;
        idle_drain_subword_e1[2] = idle_drain_subword_other && subword_reset_age_q == 4'd11;
        idle_drain_subword_e1[3] = idle_drain_subword_other && subword_reset_age_q == 4'd12;
        idle_drain_subword_e1[4] = idle_drain_subword_other && subword_reset_age_q >= 4'd13;

        // A returning read can be the last outstanding work after its
        // operation has already completed in the pipeline.
        idle_work = idle_pending;
        idle_work[A] |= |(read_due_q & LDA_PORTS);
        idle_work[B] |= |(read_due_q & LDB_PORTS);

        one_req_ok = 1'b1;
        for (int c = 0; c < 3; c++) begin
            logic [3:0] directions;
            directions = {req[c], req[3+c], req[6+c], req[9+c]};
            one_req_ok &= (directions & (directions - 4'd1)) == '0;
        end

        commit_tag_ok = 1'b1;
        env_gnt_ok = 1'b1;
        env_rd_ok = 1'b1;
        for (int i = 0; i < PORTS; i++) begin
            if (commit[i])
                commit_tag_ok &= dm_req_o[i].ctag == tag_q[i];
            if (gnt[i])
                env_gnt_ok &= req_q[i] && dm_rsp_i[i].gtag == tag_q[i];
            if (rvalid[i])
                env_rd_ok &= env_read_q[i] && dm_rsp_i[i].rtag == env_read_tag_q[i];
            else if (!reset_q)
                env_rd_ok &= !env_read_q[i];
        end
    end

    always @(posedge clk) begin
        idle_work_q <= idle_work;
        subword_e1_step_q <= pipe_i.step && pending(operation_t'(stage_q[1].op[SUBWORD]));
        subword_e9_q <= pending(operation_t'(stage_q[9].op[SUBWORD]));
        subword_e11_q <= pending(access_op[SUB]);
        subword_dir_q <= access_op[SUB].direction;
        if (!rst_n)
            subword_reset_age_q <= '0;
        else if (subword_reset_age_q < 4'd13)
            subword_reset_age_q <= subword_reset_age_q + 1'b1;

        // These histories describe the remote interface, including the first
        // reset cycle. Local packet state and the expected commit are reset.
        req_q <= req;
        for (int i = 0; i < PORTS; i++) begin
            we_q[i] <= dm_req_o[i].we;
            tag_q[i] <= dm_req_o[i].tag;
            env_read_tag_q[i] <= tag_q[i];
        end
        env_read_q <= defined && !reset_q ? accepted & ~we_q : '0;
        read_due_q <= rst_n && !reset_q ? accepted & ~we_q : '0;
        reset_q <= !rst_n;
        quiesce_q <= rst_n && quiesce_i;
        stalled_q <= rst_n && !pipe_i.step;
        nbr_q <= nbr_i;

        if (!rst_n) begin
            commit_due_q <= '0;
            stage_q <= '0;
            seq_q <= '0;
            stall_q <= '0;
            idle_q <= 1'b1;
        end else begin
            commit_due_q <= next_commit;
            stall_q <= stall_o;
            idle_q <= idle_o;
            if (pipe_i.iss)
                seq_q <= seq_q + 1'b1;
            if (pipe_i.step) begin
                stage_q[11:3] <= stage_next[10:2];
                stage_q[2] <= stage_next[1];
                for (int lane = 0; lane < LANES; lane++)
                    stage_q[2].op[lane] <= decode_address(
                        operation_t'(stage_q[1].op[lane]),
                        addr_i[lane == SUBWORD ? LDA : lane]);
                stage_q[1] <= issue_packet;
            end else begin
                stage_q <= stage_next;
            end
        end

        if (!rst_n) begin
            if (soft_pending_q && soft_resets_q < 3'd4)
                soft_resets_q <= soft_resets_q + 1'b1;
        end else if (!quiesce_i) begin
            soft_pending_q <= 1'b0;
            soft_resets_q <= '0;
        end else begin
            soft_pending_q <= 1'b1;
        end

`ifndef NO_ENV_ASSUME
        if (rst_n && pipe_i.iss)
            PIPE_ENV_CTL: assume (ctl_ok);
        if (defined) begin
            LSU_ENV_GNT: assume (env_gnt_ok);
            LSU_ENV_RD: assume (env_rd_ok);
            LSU_ENV_NBR: assume (reset_q || nbr_i == nbr_q);
            PIPE_ENV_QUIESCE: assume (!soft_pending_q || quiesce_i ||
                (rst_n && soft_resets_q >= 3'd4));
            if (rst_n) begin
                PIPE_ENV_STEP: assume (
                    (!pipe_i.step || (stall_o == '0 && !quiesce_i)) &&
                    (!pipe_i.iss || (pipe_i.step && pipe_i.seq == seq_q)));
                if (stalled_q)
                    PIPE_ENV_OPND: assume (
                        (!present(stage_q[1].op[LDA]) ||
                            addr_i[LDA] == $past(addr_i[LDA])) &&
                        (!present(stage_q[1].op[LDB]) ||
                            addr_i[LDB] == $past(addr_i[LDB])) &&
                        (!present(stage_q[1].op[STORE]) ||
                            addr_i[STORE] == $past(addr_i[STORE])) &&
                        (stage_q[1].st_op != CT_LS_W || st_i == $past(st_i)) &&
                        (stage_q[1].st_op != CT_LS_V128 ||
                            vs_i[127:0] == $past(vs_i[127:0])) &&
                        (stage_q[1].st_op != CT_LS_V256 || vs_i == $past(vs_i)) &&
                        (stage_q[2].st_op != CT_LS_Q || vq_i == $past(vq_i)) &&
                        (stage_q[4].st_op != CT_LS_CV4 || cv4_i == $past(cv4_i)) &&
                        (stage_q[6].st_op != CT_LS_CV6 || cv6_i == $past(cv6_i)) &&
                        (!present(stage_q[7].op[SUBWORD]) ||
                            sb_i[7:0] == $past(sb_i[7:0])) &&
                        (!present(stage_q[7].op[SUBWORD]) ||
                            !stage_q[7].subword_half ||
                            sb_i[15:8] == $past(sb_i[15:8])));
            end
        end
`endif

        if (reset_q)
            LSU_RST_PORTS: assert (req == '0 && commit == '0 && stall_o == '0 &&
                !swr_o.we && !vwra_o.we && !vwrb_o.we && raw_a_o == '0 && raw_b_o == '0 &&
                st_pend_o == '0 && !evt_oor_o && !evt_unavail_o && idle_o);

        if (defined) begin
            LSU_DONE_READ_HANDSHAKE: assert (((accepted ^ expected_accepted) & READ_PORTS) == '0);
            LSU_DONE_WRITE_HANDSHAKE: assert (((accepted ^ expected_accepted) & ~READ_PORTS) == '0);
            LSU_DONE_READ_ONCE: assert (!duplicate_req[A] && !duplicate_req[B]);
            LSU_DONE_WRITE_ONCE: assert (!duplicate_req[EARLY] &&
                !duplicate_req[LATE] && !duplicate_req[SUB]);
            LSU_RETRY_LDA: assert (!missed_retry[A]);
            LSU_RETRY_LDB: assert (!missed_retry[B]);
            LSU_RETRY_STORE: assert (!missed_retry[EARLY]);
            LSU_RETRY_CV6: assert (!missed_retry[LATE]);
            LSU_RETRY_SUBWORD: assert (!missed_retry[SUB]);
            LSU_COMMIT: assert (commit == commit_due_q);
            LSU_COMMIT_TAG: assert (commit_tag_ok);
            LSU_VOID: assert (void_ok);
            LSU_ORDER: assert (order_ok);
            LSU_ONE_REQ: assert (one_req_ok);
            LSU_STALL_SOUTH: assert (stall_o[0] == expected_stall[0]);
            LSU_STALL_WEST: assert (stall_o[1] == expected_stall[1]);
            LSU_STALL_NORTH: assert (stall_o[2] == expected_stall[2]);
            LSU_STALL_LOCAL: assert (stall_o[3] == expected_stall[3]);
            if (rst_n && pipe_i.step) begin
                PIPE_STALL_SOUTH: assert (!expected_stall[0]);
                PIPE_STALL_WEST: assert (!expected_stall[1]);
                PIPE_STALL_NORTH: assert (!expected_stall[2]);
                PIPE_STALL_LOCAL: assert (!expected_stall[3]);
            end
            LSU_WB_IDLE: assert (({vwrb_o.we, vwra_o.we, swr_o.we} & ~stage_q[7].wb) == '0);
            LSU_QUIESCE: assert (!quiesce_q || req == '0);
            LSU_IDLE_INTERFACE: assert (reset_q || (req_q == '0 && read_due_q == '0) || !idle_o);
            if (!reset_q && !quiesce_q) begin
                LSU_IDLE_PACKET_LDA: assert (!idle_pending[A] || !idle_o);
                LSU_IDLE_PACKET_LDB: assert (!idle_pending[B] || !idle_o);
                LSU_IDLE_PACKET_STORE: assert (!idle_pending[EARLY] || !idle_o);
                LSU_IDLE_PACKET_CV6: assert (!idle_pending[LATE] || !idle_o);
                LSU_IDLE_PACKET_SUBWORD: assert (!idle_pending[SUB] || !idle_o);
            end
            LSU_IDLE_DRAIN_LDA: assert (!idle_drain_kind[A] || idle_o);
            LSU_IDLE_DRAIN_LDB: assert (!idle_drain_kind[B] || idle_o);
            LSU_IDLE_DRAIN_STORE: assert (!idle_drain_kind[EARLY] || idle_o);
            LSU_IDLE_DRAIN_CV6: assert (!idle_drain_kind[LATE] || idle_o);
            LSU_IDLE_DRAIN_SUBWORD_SOUTH: assert (!idle_drain_subword_access[0] || idle_o);
            LSU_IDLE_DRAIN_SUBWORD_WEST: assert (!idle_drain_subword_access[1] || idle_o);
            LSU_IDLE_DRAIN_SUBWORD_NORTH: assert (!idle_drain_subword_access[2] || idle_o);
            LSU_IDLE_DRAIN_SUBWORD_LOCAL: assert (!idle_drain_subword_access[3] || idle_o);
            LSU_IDLE_DRAIN_SUBWORD_E9: assert (!idle_drain_subword_e9 || idle_o);
            LSU_IDLE_DRAIN_SUBWORD_E1_EARLY: assert (!idle_drain_subword_e1[0] || idle_o);
            LSU_IDLE_DRAIN_SUBWORD_E1_10: assert (!idle_drain_subword_e1[1] || idle_o);
            LSU_IDLE_DRAIN_SUBWORD_E1_11: assert (!idle_drain_subword_e1[2] || idle_o);
            LSU_IDLE_DRAIN_SUBWORD_E1_12: assert (!idle_drain_subword_e1[3] || idle_o);
            LSU_IDLE_DRAIN_SUBWORD_E1_13_PLUS: assert (!idle_drain_subword_e1[4] || idle_o);
            LSU_IDLE_DRAIN_BASE: assert (!idle_drain_base || idle_o);
            LSU_IDLE_DRAIN_QUIESCE: assert (!idle_drain_quiesce || idle_o);
            PIPE_NO_SPEC: assert (req == matched_req);
        end
    end

    logic [OPS-1:0][1:0] retry_run_q, done_hold_q;
    logic [2:0] issue_wait_q;
    logic [2:0] order_pair;
    logic [2:0] order_release, order_release_q, order_release_older_q;
    logic [OPS-1:0] apply_req_q, access_req_q;
    logic [OPS-1:0] consecutive_retry;
    logic [2:0] done_seen;
    logic was_retry_one, was_retry_many, done_held;
    logic dropped_last, unavailable_last;
    logic [1:0] drain_reason_q;
    logic quiesce_start_req_q, quiesce_req_drained_q;
    logic reset_request_q, reset_grant_q, reset_read_q, reset_write_q;
    logic [2:0] retry_completed_peer;

    always_comb begin
        order_pair = '0;
        order_release = '0;
        order_pair[0] = access_op[A].valid && access_op[B].valid &&
            !access_op[A].unavailable && !access_op[B].unavailable &&
            same_bank(access_op[A], access_op[B]);
        order_pair[1] = access_op[A].valid && access_op[EARLY].valid &&
            !access_op[A].unavailable && !access_op[EARLY].unavailable &&
            same_bank(access_op[A], access_op[EARLY]);
        order_pair[2] = access_op[B].valid && access_op[EARLY].valid &&
            !access_op[B].unavailable && !access_op[EARLY].unavailable &&
            same_bank(access_op[B], access_op[EARLY]);
        order_release[0] = grant_done[A] && access_req[B];
        order_release[1] = grant_done[A] && access_req[EARLY];
        order_release[2] = grant_done[B] && access_req[EARLY];
        done_seen = {access_op[EARLY].done, access_op[B].done, access_op[A].done};
        was_retry_one = 1'b0;
        was_retry_many = 1'b0;
        done_held = 1'b0;
        consecutive_retry = '0;
        for (int i = 0; i < OPS; i++) begin
            was_retry_one |= grant_done[i] && retry_run_q[i] == 2'd1;
            was_retry_many |= grant_done[i] && retry_run_q[i] >= 2'd2;
            consecutive_retry[i] = access_req_q[i] && access_req[i] &&
                !grant_done[i] && commit[access_port[i]];
            done_held |= access_op[i].valid && access_op[i].done &&
                done_hold_q[i] >= 2'd2 && !access_req[i];
        end
        retry_completed_peer = retry_channel & ~completed_channel;
        for (int c = 0; c < 3; c++)
            retry_completed_peer[c] &= |(done_seen & ~(3'b001 << c));

        // These two transitions have no committed read outstanding. The first
        // leaves E1 with an unavailable address. The other drops the only
        // pending work as it moves into its write application level.
        unavailable_last = 1'b0;
        for (int lane = 0; lane < 3; lane++)
            unavailable_last |= present(stage_q[1].op[lane]) &&
                !pending(decode_address(stage_q[1].op[lane], addr_i[lane]));
        dropped_last = (dropped[SUB] && !apply_op[SUB].unavailable) ||
            (dropped[LATE] && !apply_op[LATE].unavailable);
    end

    always @(posedge clk) begin
        reset_request_q <= defined && !rst_n && (|req_q || |req) && !(|accepted);
        reset_grant_q <= defined && !rst_n && |accepted;
        reset_read_q <= defined && !rst_n && |(accepted & ~we_q);
        reset_write_q <= defined && !rst_n && |(accepted & we_q);
        if (!rst_n) begin
            retry_run_q <= '0;
            order_release_q <= '0;
            order_release_older_q <= '0;
            apply_req_q <= '0;
            access_req_q <= '0;
            done_hold_q <= '0;
            issue_wait_q <= '0;
            quiesce_start_req_q <= 1'b0;
            quiesce_req_drained_q <= 1'b0;
            drain_reason_q <= '0;
        end else begin
            order_release_q <= pipe_i.step ? '0 : order_release;
            order_release_older_q <= pipe_i.step ? '0 : order_release_q;
            apply_req_q <= apply_req;
            access_req_q <= pipe_i.step ? '0 : access_req;
            for (int i = 0; i < OPS; i++) begin
                if (pipe_i.step || !access_req[i] || !access_pending[i])
                    retry_run_q[i] <= '0;
                else if (retry_run_q[i] != 2'd3)
                    retry_run_q[i] <= retry_run_q[i] + 1'b1;
                if (pipe_i.step || !access_op[i].valid ||
                    !access_op[i].done || access_req[i])
                    done_hold_q[i] <= '0;
                else if (done_hold_q[i] != 2'd3)
                    done_hold_q[i] <= done_hold_q[i] + 1'b1;
            end
            if (!pipe_i.iss && ctl_ok &&
                (ctl_i[0].op != CT_LS_NONE || ctl_i[1].op != CT_LS_NONE ||
                 ctl_i[2].op != CT_LS_NONE) && req == '0 && commit == '0 &&
                !packet_pending && idle_o) begin
                if (issue_wait_q != 3'd7)
                    issue_wait_q <= issue_wait_q + 1'b1;
            end else begin
                issue_wait_q <= '0;
            end
            quiesce_start_req_q <= quiesce_i && !quiesce_q && |req;
            quiesce_req_drained_q <= quiesce_start_req_q && quiesce_i &&
                req == '0 && !idle_o;
            drain_reason_q[0] <= !idle_o && unavailable_last && pipe_i.step;
            drain_reason_q[1] <= !idle_o && |read_due_q && |rvalid;
        end

        if (defined && rst_n) begin
            LSU_DONE_1_TOGETHER: cover (completed_channel == 3'b111);
            LSU_DONE_1_IN_ORDER: cover (done_seen == 3'b011 && grant_done[EARLY] &&
                order_release_older_q[0] && order_release_q[2] && (&order_pair));
            LSU_DONE_2: cover (done_held && expected_stall == '0 && pipe_i.step);
            LSU_RETRY_1_ONE: cover (was_retry_one);
            LSU_RETRY_1_MANY: cover (was_retry_many);
            LSU_RETRY_2: cover (|retry_completed_peer);
            LSU_COMMIT_1_HELD: cover (|apply_req_q && |(req_q & ~commit_due_q) &&
                (commit & req_q & ~commit_due_q) == '0);
            LSU_COMMIT_1_STEP: cover (|apply_req_q && |(commit & req_q & commit_due_q));
            LSU_COMMIT_2: cover (|consecutive_retry);
            LSU_VOID_1_READ: cover (|(void_grant & 5'b01100));
            LSU_VOID_1_WRITE: cover (|(void_grant & 5'b10011));
            LSU_VOID_2: cover (|(void_grant & ~apply_req) && (access_req | access_pending) == '0 &&
                !long_wait_i && !quiesce_q);
            LSU_ORDER_1_LDA_LDB: cover (order_pair == 3'b001 && order_release[0]);
            LSU_ORDER_1_LDA_ST: cover (order_pair == 3'b010 && order_release[1]);
            LSU_ORDER_1_LDB_ST: cover (order_pair == 3'b100 && order_release[2]);
            LSU_ORDER_1_ALL: cover (&order_pair && access_op[A].done && order_release[2]);
            LSU_ONE_REQ_1: cover (&(retry_channel | apply_channel) && one_req_ok);
            LSU_STALL_1_SOUTH: cover (stall_o == 4'b0001 && expected_stall == stall_o);
            LSU_STALL_1_WEST: cover (stall_o == 4'b0010 && expected_stall == stall_o);
            LSU_STALL_1_NORTH: cover (stall_o == 4'b0100 && expected_stall == stall_o);
            LSU_STALL_1_LOCAL: cover (stall_o == 4'b1000 && expected_stall == stall_o);
            LSU_STALL_2: cover ((stall_o & (stall_o - 4'd1)) != '0 && expected_stall == stall_o);
            LSU_STALL_3: cover (|stall_o && long_wait_i);
            LSU_WB_IDLE_1: cover (stage_q[7].issued && stage_q[7].wb == '0 &&
                (present(stage_q[7].op[STORE]) || present(stage_q[7].op[SUBWORD])) &&
                !present(stage_q[7].op[LDB]) &&
                (!present(stage_q[7].op[LDA]) || present(stage_q[7].op[SUBWORD])) &&
                !swr_o.we && !vwra_o.we && !vwrb_o.we);
            LSU_WB_IDLE_2: cover (!stage_q[7].issued && stage_q[6].issued &&
                !swr_o.we && !vwra_o.we && !vwrb_o.we);
            LSU_QUIESCE_1_FIRST: cover (quiesce_i && !quiesce_q && |apply_req);
            LSU_QUIESCE_1_RETRY: cover (quiesce_i && !quiesce_q && |access_req);
            LSU_QUIESCE_1_READ: cover (quiesce_i && !quiesce_q && |read_due_q && |rvalid);
            LSU_IDLE_1_READ: cover (drain_reason_q[1] && idle_o && !quiesce_q);
            LSU_IDLE_1_DROPPED: cover (dropped_last && !idle_q && idle_o && !quiesce_q);
            LSU_IDLE_1_UNAVAILABLE: cover (drain_reason_q[0] && idle_o && !quiesce_q);
            LSU_IDLE_2_WAIT: cover (quiesce_q && packet_pending && idle_o);
            LSU_IDLE_2_REQUEST: cover (quiesce_req_drained_q && quiesce_i && idle_o);
            if (!reset_q && !quiesce_q) begin
                LSU_IDLE_1_PACKET_LDA: cover (access_pending[A] && idle_pending[A] && !idle_o);
                LSU_IDLE_1_PACKET_LDB: cover (access_pending[B] && idle_pending[B] && !idle_o);
                LSU_IDLE_1_PACKET_STORE: cover (access_pending[EARLY] && idle_pending[EARLY] && !idle_o);
                LSU_IDLE_1_PACKET_CV6: cover (access_pending[LATE] && idle_pending[LATE] && !idle_o);
                LSU_IDLE_1_PACKET_SUBWORD: cover (access_pending[SUB] && idle_pending[SUB] && !idle_o);
            end
            LSU_IDLE_1_DRAIN_LDA: cover (idle_drain_kind[A] && idle_o &&
                $past(|(read_due_q & rvalid & LDA_PORTS)));
            LSU_IDLE_1_DRAIN_LDB: cover (idle_drain_kind[B] && idle_o &&
                $past(|(read_due_q & rvalid & LDB_PORTS)));
            LSU_IDLE_1_DRAIN_STORE: cover (idle_drain_kind[EARLY] && $past(grant_done[EARLY]) && idle_o);
            LSU_IDLE_1_DRAIN_CV6: cover (idle_drain_kind[LATE] && $past(grant_done[LATE]) && idle_o);
            LSU_IDLE_1_DRAIN_SUBWORD_SOUTH: cover (idle_drain_subword_access[0] &&
                $past(grant_done[SUB]) && idle_o);
            LSU_IDLE_1_DRAIN_SUBWORD_WEST: cover (idle_drain_subword_access[1] &&
                $past(grant_done[SUB]) && idle_o);
            LSU_IDLE_1_DRAIN_SUBWORD_NORTH: cover (idle_drain_subword_access[2] &&
                $past(grant_done[SUB]) && idle_o);
            LSU_IDLE_1_DRAIN_SUBWORD_LOCAL: cover (idle_drain_subword_access[3] &&
                $past(grant_done[SUB]) && idle_o);
            LSU_IDLE_1_DRAIN_SUBWORD_E9: cover (idle_drain_subword_e9 && dropped[SUB] &&
                !apply_op[SUB].unavailable && idle_o);
            if (idle_o) begin
                LSU_IDLE_1_DRAIN_SUBWORD_E1_EARLY: cover (idle_drain_subword_e1[0]);
                LSU_IDLE_1_DRAIN_SUBWORD_E1_10: cover (idle_drain_subword_e1[1]);
                LSU_IDLE_1_DRAIN_SUBWORD_E1_11: cover (idle_drain_subword_e1[2]);
                LSU_IDLE_1_DRAIN_SUBWORD_E1_12: cover (idle_drain_subword_e1[3]);
                LSU_IDLE_1_DRAIN_SUBWORD_E1_13_PLUS: cover (idle_drain_subword_e1[4]);
            end
            LSU_IDLE_1_DRAIN_BASE: cover (idle_drain_base && !$past(reset_q) && idle_q && idle_o);
            LSU_IDLE_2_DRAIN_QUIESCE: cover (idle_drain_quiesce && packet_pending && idle_o);
            PIPE_NO_SPEC_1: cover (issue_wait_q >= 3'd3 && !pipe_i.iss && ctl_ok &&
                (ctl_i[0].op != CT_LS_NONE || ctl_i[1].op != CT_LS_NONE ||
                 ctl_i[2].op != CT_LS_NONE) && req == '0 && commit == '0);
            PIPE_STALL_1_SOUTH: cover (stall_o == 4'b0001 && !pipe_i.step);
            PIPE_STALL_1_WEST: cover (stall_o == 4'b0010 && !pipe_i.step);
            PIPE_STALL_1_NORTH: cover (stall_o == 4'b0100 && !pipe_i.step);
            PIPE_STALL_1_LOCAL: cover (stall_o == 4'b1000 && !pipe_i.step);
            PIPE_STALL_2: cover (|stall_q && stall_o == '0 && |grant_done && pipe_i.step);
        end
        if (defined && reset_q && idle_o && req == '0 && commit == '0) begin
            LSU_RST_1_REQUEST: cover (reset_request_q);
            LSU_RST_1_GRANT: cover (reset_grant_q && reset_write_q);
            LSU_RST_1_RETURN: cover (reset_read_q && |rvalid);
            LSU_RST_1_NO_RETURN: cover (reset_read_q && rvalid == '0);
        end
    end
endmodule

bind ct_lsu ct_lsu_checks #(.DM_RD_LAT(DM_RD_LAT)) checks (.*);
/* verilator lint_on UNUSEDSIGNAL */
