// Assertions on the ports. The macros are described in tb/lib/sim/oxd_sva_pkg.sv.
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNUSEDPARAM */
module ct_lsu_sva import oxd_pkg::*, ct_pkg::*; #(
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
    localparam int PORTS = 12;
    localparam int OPERATIONS = 5;
    // The five rows of section 4.1, with one row for each load channel.
    localparam int APP_STAGE [OPERATIONS] = '{4, 4, 4, 6, 10};
    localparam int CHANNEL [OPERATIONS] = '{0, 1, 2, 2, 2};
    localparam int ADDRESS_SLOT [OPERATIONS] = '{0, 1, 2, 2, 0};

    typedef struct packed {
        logic [1:0] direction;
        logic unavailable;
        logic [15:0] offset;
    } location_t;

    typedef struct packed {
        location_t location;
        logic [5:0] tag;
        logic wide;
        logic [7:0] mask;
    } operation_t;

    typedef struct packed {
        logic write_access;
        logic wide;
        logic [11:0] addr;
        logic [7:0] mask;
        logic [5:0] tag;
    } request_fields_t;

    function automatic location_t locate(input logic [19:0] address, input logic [2:0] neighbors);
        logic [3:0] window;
        location_t result;
        window = address[19:16] < 4 ? address[19:16] | 4'h4 : address[19:16];
        result.direction = window[1:0];
        result.unavailable = window > 7 || (window[1:0] != 3 && !neighbors[window[1:0]]);
        result.offset = address[15:0];
        return result;
    endfunction

    function automatic logic scalar_load(input ct_ls_ctl_t ctl);
        return !ctl.st && ctl.op inside {CT_LS_W, CT_LS_S8, CT_LS_U8, CT_LS_S16, CT_LS_U16};
    endfunction

    function automatic logic vector_load(input int channel, input ct_ls_ctl_t ctl);
        return !ctl.st && (ctl.op inside {CT_LS_V128, CT_LS_V256} ||
                           (channel == 0 && ctl.op == CT_LS_Q));
    endfunction

    function automatic logic raw_load(input ct_ls_ctl_t ctl);
        return !ctl.st && ctl.op inside {CT_LS_V256, CT_LS_RAW};
    endfunction

    function automatic logic subword_store(input ct_ls_ctl_t ctl);
        return ctl.st && ctl.op inside {CT_LS_S8, CT_LS_S16};
    endfunction

    function automatic operation_t describe(
        input ct_lsop_e op,
        input logic [19:0] address,
        input logic [3:0] seq,
        input int channel,
        input logic [2:0] neighbors
    );
        operation_t result;
        result.location = locate(address, neighbors);
        result.tag = {seq, 2'(channel)};
        result.wide = op inside {CT_LS_V256, CT_LS_CV4, CT_LS_CV6, CT_LS_RAW};
        if (result.wide)
            result.mask = 8'hff;
        else if (op inside {CT_LS_Q, CT_LS_V128})
            result.mask = address[4] ? 8'hf0 : 8'h0f;
        else
            result.mask = 8'h01 << address[4:2];
        return result;
    endfunction

    function automatic int request_port(input operation_t op);
        return 3 * int'(op.location.direction) + int'(op.tag[1:0]);
    endfunction

    function automatic logic same_bank(input operation_t a, input operation_t b);
        return a.location.direction == b.location.direction &&
               a.location.offset[15:14] == b.location.offset[15:14] &&
               (a.wide || b.wide || a.location.offset[4] == b.location.offset[4]);
    endfunction

    function automatic logic precedes(input int a, input int b);
        return APP_STAGE[a] > APP_STAGE[b] ||
               (APP_STAGE[a] == APP_STAGE[b] && CHANNEL[a] < CHANNEL[b]);
    endfunction

    function automatic request_fields_t request_fields(input operation_t op, input logic we);
        return '{write_access: we, wide: op.wide,
                 addr: {op.location.offset[15:5], !op.wide && op.location.offset[4]},
                 mask: op.mask, tag: op.tag};
    endfunction

    bit failed = 1'b0;
    bit defined;
    bit previous_defined;
    bit previous_reset;
    bit previous_step;
    bit previous_quiesce;
    logic [2:0] previous_neighbors;
    bit quiesce_active;
    bit [2:0] quiesce_resets;

    // These request samples are only used to check the obligations of the peer.
    logic [PORTS-1:0] req, commit, granted;
    logic [PORTS-1:0] observed_req, observed_read;
    logic [PORTS-1:0][5:0] observed_tag;
    logic [PORTS-1:0] due_read, due_read_optional;
    logic [PORTS-1:0][5:0] due_read_tag;
    bit due_read_known;
    logic [PORTS-1:0] bad_grant, bad_return;

    for (genvar p = 0; p < PORTS; p++) begin : gen_peer
        assign req[p] = dm_req_o[p].req;
        assign commit[p] = dm_req_o[p].commit;
        assign granted[p] = dm_rsp_i[p].gnt;
        assign bad_grant[p] = granted[p] &&
            (!observed_req[p] || dm_rsp_i[p].gtag != observed_tag[p]);
        assign bad_return[p] = (due_read[p] && !due_read_optional[p] && !dm_rsp_i[p].rvalid) ||
            (dm_rsp_i[p].rvalid && (!due_read[p] || dm_rsp_i[p].rtag != due_read_tag[p]));

        // DM_RD_LAT has one supported value. Sample the read at its access edge.
        always @(posedge clk) begin
            observed_req[p] <= req[p];
            observed_read[p] <= req[p] && !dm_req_o[p].we;
            observed_tag[p] <= dm_req_o[p].tag;
            // A reset edge clears commit, so this cycle cannot start a read
            // if it follows reset, even when the older request was undefined.
            due_read[p] <= !previous_reset && granted[p] && commit[p] && observed_read[p];
            due_read_optional[p] <= !rst_n;
            due_read_tag[p] <= observed_tag[p];
        end
    end

    always @(posedge clk) begin
        previous_defined <= defined;
        previous_reset <= !rst_n;
        previous_step <= pipe_i.step;
        previous_quiesce <= quiesce_i;
        previous_neighbors <= nbr_i;
        due_read_known <= defined;
        // A high input sampled only during reset does not start a quiesce wait.
        if (!quiesce_i) begin
            quiesce_active <= 1'b0;
            quiesce_resets <= '0;
        end else if (!quiesce_active) begin
            quiesce_active <= rst_n;
            quiesce_resets <= '0;
        end else if (!rst_n && quiesce_resets < 4) begin
            quiesce_resets <= quiesce_resets + 3'd1;
        end
    end

    // Issue history and unresolved accesses are derived from inputs only.
    ct_ls_ctl_t [11:1][2:0] ctl_at;
    logic [11:2][2:0][19:0] address_at;
    logic [11:1][3:0] seq_at;
    logic [11:1] issued_at;
    logic [3:0] next_seq;

    operation_t [OPERATIONS-1:0] app_op, access_op;
    logic [OPERATIONS-1:0] app_present, app_live, dropped, app_blocked, access_blocked;
    logic [OPERATIONS-1:0] access_live, pending_access, completed, still_waiting;
    logic [OPERATIONS-1:0] void_here, saw_void, initial_request, retry_request;
    logic [3:0] expected_stall;
    logic [PORTS-1:0] expected_req, expected_retry, sent, sent_commit;
    request_fields_t [PORTS-1:0] fields;
    logic [PORTS-1:0][5:0] sent_tag;
    logic [PORTS-1:0] foreign_grant;
    logic read_arrives_now;

    always_comb begin
        app_present[0] = ctl_at[4][0].op != CT_LS_NONE;
        app_present[1] = ctl_at[4][1].op != CT_LS_NONE;
        app_present[2] = !(ctl_at[4][2].op inside {CT_LS_NONE, CT_LS_CV6});
        app_present[3] = ctl_at[6][2].op == CT_LS_CV6;
        app_present[4] = subword_store(ctl_at[10][0]);

        // Select the youngest write before filtering out an unavailable winner.
        dropped = '0;
        dropped[3] = app_present[3] && app_present[2];
        dropped[4] = app_present[4] && (app_present[2] || app_present[3]);

        for (int i = 0; i < OPERATIONS; i++) begin
            app_op[i] = describe(ctl_at[APP_STAGE[i]][ADDRESS_SLOT[i]].op,
                address_at[APP_STAGE[i]][ADDRESS_SLOT[i]], seq_at[APP_STAGE[i]], CHANNEL[i], nbr_i);
            access_op[i] = describe(ctl_at[APP_STAGE[i]+1][ADDRESS_SLOT[i]].op,
                address_at[APP_STAGE[i]+1][ADDRESS_SLOT[i]], seq_at[APP_STAGE[i]+1], CHANNEL[i], nbr_i);
            app_live[i] = app_present[i] && !dropped[i] && !app_op[i].location.unavailable;
        end
    end

    function automatic logic matching_grant(input operation_t op);
        int port_number;
        port_number = request_port(op);
        return sent[port_number] && granted[port_number] &&
            sent_tag[port_number] == op.tag && dm_rsp_i[port_number].gtag == op.tag;
    endfunction

    always_comb begin
        expected_stall = '0;
        for (int i = 0; i < OPERATIONS; i++) begin
            completed[i] = pending_access[i] && sent_commit[request_port(access_op[i])] &&
                matching_grant(access_op[i]);
            still_waiting[i] = pending_access[i] && !completed[i];
            if (still_waiting[i])
                expected_stall[access_op[i].location.direction] = 1'b1;
            void_here[i] = app_live[i] && !sent_commit[request_port(app_op[i])] &&
                matching_grant(app_op[i]);
        end
    end

    always_comb begin
        app_blocked = '0;
        access_blocked = '0;
        for (int i = 0; i < OPERATIONS; i++) begin
            for (int j = 0; j < OPERATIONS; j++) begin
                if (precedes(j, i)) begin
                    app_blocked[i] |= app_live[j] && same_bank(app_op[j], app_op[i]);
                    access_blocked[i] |= still_waiting[j] && same_bank(access_op[j], access_op[i]);
                end
            end
        end
    end

    always_comb begin
        expected_req = '0;
        expected_retry = '0;
        fields = '0;
        for (int i = 0; i < OPERATIONS; i++) begin
            initial_request[i] = app_live[i] && !app_blocked[i] && !saw_void[i] && !void_here[i] &&
                expected_stall == '0 && !long_wait_i && !previous_quiesce;
            retry_request[i] = still_waiting[i] && !access_blocked[i] && !previous_quiesce;
            if (initial_request[i]) begin
                expected_req[request_port(app_op[i])] = 1'b1;
                fields[request_port(app_op[i])] = request_fields(app_op[i], i >= 2);
            end
            if (retry_request[i]) begin
                expected_req[request_port(access_op[i])] = 1'b1;
                expected_retry[request_port(access_op[i])] = 1'b1;
                fields[request_port(access_op[i])] = request_fields(access_op[i], i >= 2);
            end
        end
    end

    always @(posedge clk) begin
        // The live peer may still grant a request made on the first reset cycle.
        sent <= expected_req;
        for (int p = 0; p < PORTS; p++)
            sent_tag[p] <= fields[p].tag;
        if (!rst_n) begin
            ctl_at <= '0;
            address_at <= '0;
            seq_at <= '0;
            issued_at <= '0;
            next_seq <= '0;
            sent_commit <= '0;
            access_live <= '0;
            pending_access <= '0;
            saw_void <= '0;
            read_arrives_now <= 1'b0;
        end else begin
            sent_commit <= expected_retry | (pipe_i.step ? expected_req : '0);
            read_arrives_now <= |completed[1:0];
            if (pipe_i.step) begin
                ctl_at <= {ctl_at[10:1], pipe_i.iss ? ctl_i : 72'b0};
                address_at <= {address_at[10:2], addr_i};
                seq_at <= {seq_at[10:1], next_seq};
                issued_at <= {issued_at[10:1], pipe_i.iss};
                access_live <= app_live;
                pending_access <= app_live;
                saw_void <= '0;
            end else begin
                pending_access <= still_waiting;
                saw_void <= saw_void | void_here;
            end
            if (pipe_i.iss)
                next_seq <= next_seq + 4'd1;
        end
    end

    // Retirement views of the same issue history. No read or write payload is reconstructed.
    logic expected_oor, expected_unavail;
    logic exit_oor, exit_unavail;
    logic [11:1] unfinished;
    logic [9:0] expected_pending;
    logic expected_idle;
    logic [2:0] wb, expected_wb;
    logic [1:0] expected_raw;

    always_comb begin
        exit_oor = 1'b0;
        exit_unavail = 1'b0;
        unfinished = '0;
        expected_pending = '0;
        for (int c = 0; c < 3; c++) begin
            if (ctl_at[1][c].op != CT_LS_NONE) begin
                unfinished[1] = 1'b1;
                exit_oor |= addr_i[c][19:18] == 0;
                exit_unavail |= locate(addr_i[c], nbr_i).unavailable;
            end
        end
        for (int s = 2; s <= 11; s++) begin
            if (s < 5) begin
                for (int c = 0; c < 2; c++) begin
                    unfinished[s] |= ctl_at[s][c].op != CT_LS_NONE &&
                        !locate(address_at[s][c], nbr_i).unavailable;
                end
            end
            if (subword_store(ctl_at[s][0]) && s < 10)
                expected_pending[s-2] |= !locate(address_at[s][0], nbr_i).unavailable;
            if (ctl_at[s][2].op != CT_LS_NONE && s < 4)
                expected_pending[s-2] |= !locate(address_at[s][2], nbr_i).unavailable;
            if (ctl_at[s][2].op == CT_LS_CV6 && s inside {4, 5})
                expected_pending[s-2] |= !locate(address_at[s][2], nbr_i).unavailable;
        end
        for (int i = 2; i < OPERATIONS; i++) begin
            expected_pending[APP_STAGE[i]-2] |= app_live[i];
            expected_pending[APP_STAGE[i]-1] |= pending_access[i];
        end
        unfinished[11:2] |= expected_pending;
        unfinished[5] |= |pending_access[1:0];
    end

    always @(posedge clk) begin
        expected_oor <= rst_n && pipe_i.step && exit_oor;
        expected_unavail <= rst_n && pipe_i.step && exit_unavail;
    end

    assign expected_idle = (previous_reset || !(|sent)) && !read_arrives_now &&
        (previous_quiesce || !(|unfinished));
    assign wb = {vwrb_o.we, vwra_o.we, swr_o.we};
    assign expected_wb =
        {vector_load(1, ctl_at[7][1]), vector_load(0, ctl_at[7][0]), scalar_load(ctl_at[7][0])};
    assign expected_raw = {raw_load(ctl_at[7][1]), raw_load(ctl_at[7][0])};

    // ENV_CTL checks the port-visible opcode, slot, active st bit, and destination shape.
    function automatic logic scalar_destination(input ct_sreg_t dst);
        case (dst.cls)
            CT_RC_R: return 1'b1;
            CT_RC_P, CT_RC_M, CT_RC_DN, CT_RC_DJ, CT_RC_DC: return dst.idx < 8;
            CT_RC_SPC: return dst.idx == 4; // lr
            default: return 1'b0;
        endcase
    endfunction

    function automatic logic vector_destination(input int channel, input ct_lsop_e op, input ct_vsel_t dst);
        if (op == CT_LS_Q)
            return dst.file == CT_VF_Q && dst.idx < 4 && dst.mask == 4'b0001;
        if (dst.file == CT_VF_X)
            return dst.idx < 12 && dst.mask inside {4'b0001, 4'b0010};
        return channel == 0 && op == CT_LS_V256 && dst.file == CT_VF_CM &&
               dst.idx < 9 && $onehot(dst.mask);
    endfunction

    function automatic logic legal_ctl(input int channel, input ct_ls_ctl_t ctl);
        if (ctl.op == CT_LS_NONE)
            return 1'b1;
        if (channel == 2)
            return ctl.st && ctl.op inside {CT_LS_W, CT_LS_Q, CT_LS_V128, CT_LS_V256,
                                            CT_LS_CV4, CT_LS_CV6};
        if (ctl.st)
            return channel == 0 && subword_store(ctl);
        if (scalar_load(ctl))
            return channel == 0 &&
                (ctl.op == CT_LS_W ? scalar_destination(ctl.sdst) : ctl.sdst.cls == CT_RC_R);
        if (vector_load(channel, ctl))
            return vector_destination(channel, ctl.op, ctl.vdst);
        return ctl.op == CT_LS_RAW;
    endfunction

    logic bad_env_gnt, bad_env_rd, bad_env_nbr, bad_env_step, bad_env_ctl;
    logic bad_env_opnd, bad_env_quiesce, held_operands, bad_convert_hold;
    logic stall_defined, request_defined, env_stall_defined;

    assign bad_env_gnt = previous_defined && |bad_grant;
    assign bad_env_rd = due_read_known && |bad_return;
    assign bad_env_nbr = !previous_reset && nbr_i != previous_neighbors;
    assign env_stall_defined = !bad_env_nbr && !bad_env_gnt;
    assign bad_env_step = rst_n && ((pipe_i.step && (quiesce_i || (env_stall_defined && |stall_o))) ||
        (pipe_i.iss && (!pipe_i.step || pipe_i.seq != next_seq)));
    assign bad_env_ctl = rst_n && pipe_i.iss &&
        (!legal_ctl(0, ctl_i[0]) || !legal_ctl(1, ctl_i[1]) || !legal_ctl(2, ctl_i[2]));
    assign held_operands = rst_n && !previous_reset && !previous_step;
    // Only a soft reset must wait for idle. These ports do not distinguish a
    // soft reset from a tile reset, which can also interrupt a quiesce wait.
    assign bad_env_quiesce =
        quiesce_active && !quiesce_i && (quiesce_resets < 4 || !rst_n);

    // Stable operand pairs may straddle release, but neither sample may be in reset.
    logic [2:0][19:0] previous_addr;
    logic [31:0] previous_st, previous_sb;
    logic [255:0] previous_vs, previous_cv4, previous_cv6;
    logic [127:0] previous_vq;

    always @(posedge clk) begin
        previous_addr <= addr_i;
        previous_st <= st_i;
        previous_sb <= sb_i;
        previous_vs <= vs_i;
        previous_vq <= vq_i;
        previous_cv4 <= cv4_i;
        previous_cv6 <= cv6_i;
    end

    always_comb begin
        bad_convert_hold = held_operands &&
            ((ctl_at[4][2].op == CT_LS_CV4 && cv4_i != previous_cv4) ||
             (ctl_at[6][2].op == CT_LS_CV6 && cv6_i != previous_cv6));
        bad_env_opnd = bad_convert_hold;
        if (held_operands) begin
            for (int c = 0; c < 3; c++)
                bad_env_opnd |= ctl_at[1][c].op != CT_LS_NONE && addr_i[c] != previous_addr[c];
            bad_env_opnd |= (ctl_at[1][2].op == CT_LS_W && st_i != previous_st) ||
                (ctl_at[1][2].op inside {CT_LS_V128, CT_LS_V256} && vs_i != previous_vs) ||
                (ctl_at[2][2].op == CT_LS_Q && vq_i != previous_vq) ||
                (subword_store(ctl_at[7][0]) && sb_i != previous_sb);
        end
    end

    for (genvar p = 0; p < PORTS; p++) begin : gen_grant_history
        assign foreign_grant[p] = granted[p] && (!sent[p] || dm_rsp_i[p].gtag != sent_tag[p]);
    end
    assign stall_defined = !bad_env_nbr && (!previous_defined || !(|foreign_grant));
    assign request_defined = stall_defined && !bad_convert_hold;

    always @(posedge clk) begin
        if (!rst_n)
            defined <= 1'b1;
        else if (bad_env_gnt || bad_env_rd || bad_env_nbr || bad_env_step ||
                 bad_env_ctl || bad_env_opnd || bad_env_quiesce)
            defined <= 1'b0;
    end

    `OXD_ENV(LSU_ENV_GNT, previous_defined && (|granted), !bad_env_gnt)
    `OXD_ENV(LSU_ENV_RD, due_read_known, !bad_env_rd)
    `OXD_ENV(LSU_ENV_NBR, !previous_reset, !bad_env_nbr)
    `OXD_ENV(PIPE_ENV_STEP, rst_n && (pipe_i.step || pipe_i.iss), !bad_env_step)
    `OXD_ENV(PIPE_ENV_CTL, rst_n && pipe_i.iss, !bad_env_ctl)
    // PIPE_OPND_HOLD is an input assertion at this boundary, reported as PIPE_ENV_OPND.
    `OXD_ENV(PIPE_ENV_OPND, held_operands, !bad_env_opnd)
    `OXD_ENV(PIPE_ENV_QUIESCE, quiesce_active || (rst_n && quiesce_i), !bad_env_quiesce)

    // Requests are identified by channel and issue tag even if their direction is wrong.
    function automatic logic request_seen(input operation_t op);
        logic result;
        result = 1'b0;
        for (int p = 0; p < PORTS; p++)
            result |= req[p] && 2'(p % 3) == op.tag[1:0] && dm_req_o[p].tag == op.tag;
        return result;
    endfunction

    logic [OPERATIONS-1:0] app_seen, access_seen;
    logic [PORTS-1:0] bad_shape, bad_address, bad_ctag, bad_seq, orphan_req, speculative_req, misrouted_req;
    logic [2:0] multiple_dirs;

    always_comb begin
        for (int i = 0; i < OPERATIONS; i++) begin
            app_seen[i] = request_seen(app_op[i]);
            access_seen[i] = request_seen(access_op[i]);
        end
        for (int p = 0; p < PORTS; p++) begin
            bad_shape[p] = expected_req[p] &&
                (dm_req_o[p].we != fields[p].write_access || dm_req_o[p].tag[1:0] != 2'(p % 3) ||
                 dm_req_o[p].wide != fields[p].wide ||
                 (fields[p].write_access && dm_req_o[p].wmask != fields[p].mask));
            bad_address[p] = expected_req[p] && dm_req_o[p].addr != fields[p].addr;
            bad_ctag[p] = sent_commit[p] && dm_req_o[p].ctag != sent_tag[p];
            bad_seq[p] = expected_req[p] && dm_req_o[p].tag[5:2] != fields[p].tag[5:2];
            orphan_req[p] = req[p];
            for (int s = 1; s <= 11; s++)
                if (issued_at[s] && dm_req_o[p].tag[5:2] == seq_at[s])
                    orphan_req[p] = 1'b0;
            speculative_req[p] = req[p];
            misrouted_req[p] = req[p];
            for (int i = 0; i < OPERATIONS; i++) begin
                if (CHANNEL[i] == p % 3 && app_live[i] && dm_req_o[p].tag == app_op[i].tag) begin
                    speculative_req[p] = 1'b0;
                    if (request_port(app_op[i]) == p)
                        misrouted_req[p] = 1'b0;
                end
                if (CHANNEL[i] == p % 3 && access_live[i] && dm_req_o[p].tag == access_op[i].tag) begin
                    speculative_req[p] = 1'b0;
                    if (request_port(access_op[i]) == p)
                        misrouted_req[p] = 1'b0;
                end
            end
        end
        for (int c = 0; c < 3; c++)
            multiple_dirs[c] = !$onehot0({req[c+9], req[c+6], req[c+3], req[c]});
    end

    `OXD_ASSERT(LSU_REQ, request_defined, req == expected_req)
    `OXD_ASSERT(LSU_REQ_VALID, request_defined && (|expected_req), !(|bad_shape))
    `OXD_ASSERT(LSU_ALIGN, request_defined && (|expected_req), !(|bad_address))
    `OXD_ASSERT(LSU_DIR, request_defined, !(|(misrouted_req & ~speculative_req)))
    `OXD_ASSERT(LSU_ONE_REQ, request_defined, !(|multiple_dirs))
    `OXD_ASSERT(LSU_COMMIT, !bad_env_nbr, commit == sent_commit && !(|bad_ctag))
    `OXD_ASSERT(LSU_DROP, request_defined && (|dropped), !(|(dropped & app_seen)))
    `OXD_ASSERT(LSU_UNAVAIL, request_defined,
        !(|(app_present & ~app_live & ~dropped & app_seen)))
    `OXD_ASSERT(LSU_EVT, !bad_env_nbr,
        {evt_oor_o, evt_unavail_o} == {expected_oor, expected_unavail})
    `OXD_ASSERT(LSU_FIRST, request_defined,
        (app_seen & app_live) == initial_request)
    `OXD_ASSERT(LSU_RETRY, request_defined,
        (access_seen & access_live) == retry_request)
    `OXD_ASSERT(LSU_VOID, request_defined && (|void_here), !(|(void_here & app_seen)))
    `OXD_ASSERT(LSU_ORDER, request_defined,
        !(|((app_live & app_blocked & app_seen) | (still_waiting & access_blocked & access_seen))))
    `OXD_ASSERT(LSU_BANK, request_defined && $countones(initial_request) > 1,
        (app_seen & initial_request) == initial_request)
    `OXD_ASSERT(LSU_DONE, request_defined,
        !(|(access_live & ~still_waiting & access_seen)))
    `OXD_ASSERT(LSU_STALL, stall_defined, stall_o == expected_stall)
    `OXD_ASSERT(LSU_ST_PEND, !bad_env_nbr, st_pend_o == expected_pending)
    `OXD_ASSERT(LSU_IDLE, !bad_env_nbr, idle_o == expected_idle)
    `OXD_ASSERT(LSU_QUIESCE, request_defined && previous_quiesce, req == '0)

    `OXD_ASSERT(LSU_WB_S, !bad_env_nbr && expected_wb[0], swr_o.we && swr_o.stg == 7)
    `OXD_ASSERT(LSU_WB_V, !bad_env_nbr && (|expected_wb[2:1]),
        (!expected_wb[1] || (vwra_o.we && !vwra_o.byp && vwra_o.stg == 7)) &&
        (!expected_wb[2] || (vwrb_o.we && !vwrb_o.byp && vwrb_o.stg == 7)))
    `OXD_ASSERT(LSU_WB_IDLE, !bad_env_nbr, (wb & ~expected_wb) == '0)
    `OXD_ASSERT(LSU_RAW, !bad_env_nbr,
        (expected_raw[0] || raw_a_o == '0) && (expected_raw[1] || raw_b_o == '0))

    `OXD_ASSERT(PIPE_ISS, request_defined, !(|orphan_req))
    `OXD_ASSERT(PIPE_SEQ, request_defined && (|expected_req), !(|bad_seq))
    `OXD_ASSERT(PIPE_CTL, !bad_env_nbr && (|expected_wb),
        (!expected_wb[0] || swr_o.dst == ctl_at[7][0].sdst) &&
        (!expected_wb[1] || vwra_o.sel == ctl_at[7][0].vdst) &&
        (!expected_wb[2] || vwrb_o.sel == ctl_at[7][1].vdst))
    `OXD_ASSERT(PIPE_STEP, !bad_env_nbr && held_operands && previous_defined, wb == $past(wb))
    `OXD_ASSERT(PIPE_EMPTY, request_defined && !(|issued_at),
        req == '0 && wb == '0 && stall_o == '0 && st_pend_o == '0 && !evt_oor_o && !evt_unavail_o)
    `OXD_ASSERT(PIPE_NO_SPEC, request_defined, !(|speculative_req))
    `OXD_ASSERT(PIPE_STALL, stall_defined && expected_stall == '0, stall_o == '0)
    `OXD_ASSERT(PIPE_IDLE, request_defined && expected_idle, idle_o && req == '0)
    `OXD_ASSERT(PIPE_ONCE, request_defined && (|(access_live & ~pending_access)),
        !(|(access_live & ~pending_access & access_seen)))
    `OXD_ASSERT(PIPE_QUIESCE, !bad_env_nbr && previous_defined && $past(quiesce_active, 2) &&
        quiesce_i && previous_quiesce && $past(quiesce_i, 2) && $past(quiesce_i, 3), idle_o)
    `OXD_ASSERT(LSU_RST, request_defined && previous_reset,
        req == '0 && commit == '0 && wb == '0 && stall_o == '0 && !evt_oor_o && !evt_unavail_o && idle_o)
    `OXD_ASSERT(PIPE_RST, !bad_env_nbr && previous_reset, st_pend_o == '0 && raw_a_o == '0 && raw_b_o == '0)
endmodule

bind ct_lsu ct_lsu_sva #(.DM_RD_LAT(DM_RD_LAT)) sva (.*);
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on UNUSEDSIGNAL */
