// Load/store unit of the lda, ldb and st slots. The behavior is specified in
// docs/spec/ct/ct_lsu.md and docs/spec/ct/pipeline.md. Rule names from these documents
// mark the code that implements them.
//
// The operations that reach a request stage (E4, E6, E10) in the same step form a batch.
// LSU_DROP leaves at most one write in a batch, so a batch is one operation per channel: a
// read on lda, a read on ldb and a write on st. Two sets of registers hold the batch in the
// request stage (rq_*) and the batch in the access stage (ac_*), whatever the stages of the
// write are. Direction, availability and bank conflicts are worked out before a batch enters
// the request stage. The grants then only have to select between the two sets.
//
// CT_LS_4X adds a second read to the lda and to the ldb channel. It waits next to the first one
// and takes its place in the access stage when the first one has completed. So the operation
// that a grant belongs to is always in the same registers.
//
// Read data arrives while the load is in E5 or E6. It is aligned on the way into the E7
// registers, or waits in one of two hold registers per channel. The two reads of a channel
// fill one half of the same hold register each.
//
// Arrays over stages are indexed by the number of the stage.
module ct_lsu import oxd_pkg::*, ct_pkg::*; #(
    parameter int DM_RD_LAT = 1
) (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input logic [2:0] nbr_i,
    input ct_ls_ctl_t [2:0] ctl_i,
    input logic [2:0][19:0] addr_i,
    input logic skip_b_i,
    input logic [31:0] st_i,
    input logic [31:0] sb_i,
    input logic [255:0] vs_i,
    input logic [255:0] v4_i,
    input logic [127:0] vq_i,
    input logic [255:0] cv4_i,
    input logic [255:0] cv6_i,
    input logic long_wait_i,
    input logic quiesce_i,
    output oxd_dm_req_t [11:0] dm_req_o,
    input oxd_dm_rsp_t [11:0] dm_rsp_i,
    output ct_swr_t swr_o,
    output ct_vwr_t vwra_o,
    output ct_vwr_t vwrb_o,
    output logic [255:0] raw_a_o,
    output logic [255:0] raw_b_o,
    output logic [255:0] raw_b6_o,
    output logic [3:0] stall_o,
    output logic [9:0] st_pend_o,
    output logic evt_oor_o,
    output logic evt_unavail_o,
    output logic idle_o
);
    // A read can complete in the cycle in which its packet leaves E5, and two steps later E7
    // needs the data in a register. This leaves one cycle for the data, so the module has no
    // place for a longer latency.
    if (DM_RD_LAT != 1) begin : gen_invalid_dm_rd_lat
        $fatal(1, "DM_RD_LAT must be one of 1");
    end

    // Channels
    localparam int unsigned LDA = 0;
    localparam int unsigned LDB = 1;
    localparam int unsigned ST  = 2;

    // Operations of a batch. The first ones have the number of their channel, LDA and LDB are
    // ways 0 and 1 of CT_LS_4X. Ways 2 and 3 are the second operations of these channels.
    localparam int unsigned LDA2 = 3;
    localparam int unsigned LDB2 = 4;
    localparam int unsigned OPS  = 5;

    typedef logic [3:0] dir_t; // One-hot direction, 0 without an access to make
    typedef logic [OPS-1:0] ops_t; // One bit per operation of a batch

    typedef struct packed {
        logic        wide;
        logic [15:4] addr;
        logic [3:0]  seq;
    } access_t;

    // Physical banks of an access in the data memory of one direction (LSU_BANK)
    typedef struct packed {
        dir_t       dir;
        logic [1:0] bank;
        logic [1:0] half;
    } banks_t;

    // Request stage of a write, one-hot
    typedef struct packed {
        logic sub; // E10, sub-word store
        logic cv6; // E6, CT_LS_CV6
        logic st;  // E4, every other store
    } wsrc_t;

    function automatic logic is_wide(input ct_lsop_e op);
        return op inside {CT_LS_V256, CT_LS_CV4, CT_LS_CV6, CT_LS_RAW};
    endfunction

    function automatic logic is_128(input ct_lsop_e op);
        return op inside {CT_LS_Q, CT_LS_V128};
    endfunction

    function automatic logic is_half(input ct_lsop_e op);
        return op inside {CT_LS_S16, CT_LS_U16};
    endfunction

    function automatic logic is_scalar(input ct_lsop_e op);
        return op inside {CT_LS_W, CT_LS_S8, CT_LS_U8, CT_LS_S16, CT_LS_U16};
    endfunction

    function automatic logic is_vector(input ct_lsop_e op);
        return op inside {CT_LS_Q, CT_LS_V128, CT_LS_V256};
    endfunction

    function automatic banks_t banks_of(
        input dir_t dir, input logic wide, input logic [1:0] bank, input logic upper
    );
        return '{dir: dir, bank: bank, half: {wide || upper, wide || !upper}};
    endfunction

    function automatic logic overlap(input banks_t x, input banks_t y);
        return (x.dir & y.dir) != '0 && x.bank == y.bank && (x.half & y.half) != '0;
    endfunction

    // ---------------------------------------------------------------------------
    // Registers
    // ---------------------------------------------------------------------------
    // Instructions. The entry of E7 is the destination of the write-back.
    ct_lsop_e [6:1][1:0]     ld_op_q;     // lda and ldb slots
    ct_lsop_e [3:1]          st_op_q;     // st slot
    logic     [6:1]          sub_q;       // The lda slot holds a sub-word store
    ct_sreg_t [7:1]          sdst_q;
    ct_vsel_t [7:1][1:0]     vdst_q;
    logic     [9:1][3:0]     seq_q;
    ct_g4_t                  g4_q;        // E1

    // Addresses and data on the way to the request stage E4
    ops_t                    e2_open_q;   // The operation accesses a memory that exists
    logic [OPS-1:0][17:4]    e2_addr_q;
    logic     [255:0]        e2_data_q, e3_data_q;
    dir_t     [OPS-1:0]      e3_open_q;
    logic [OPS-1:0][15:4]    e3_addr_q;
    logic     [6:2][3:0]     lda_ofs_q;   // Of CT_LS_4X this is way 0
    logic [6:2][3:1][3:1]    way_ofs_q;   // Ways 1 to 3 of CT_LS_4X
    logic     [3:2][1:0]     st_word_q;

    // CT_LS_CV6 on its way from E3 to the request stage E6
    logic     [5:4]          cv6_valid_q;
    dir_t     [5:4]          cv6_open_q;
    logic     [5:4][15:5]    cv6_addr_q;

    // Write of a sub-word store on its way from E4 to the request stage E10
    dir_t     [9:5]          sub_open_q;
    logic     [9:5][15:2]    sub_addr_q;
    logic                    sub_half_q;  // E7: writes 16 bits
    logic     [3:0]          sub_be_q;    // E7: bytes to replace
    logic     [9:8][31:0]    sub_data_q;

    // Batch in the request stage
    dir_t     [OPS-1:0]      rq_open_q;   // Direction of an operation that has to access
    access_t  [OPS-1:0]      rq_q;
    ops_t     [OPS-1:0]      rq_wait_q;   // [x][y]: x waits for y (LSU_ORDER, LSU_4X_SECOND)
    logic     [2:0]          rq_go_q;     // LSU_FIRST: no void grant yet, waits for nothing
    wsrc_t                   rq_src_q;
    logic                    rq_cv4_q;
    logic     [7:0]          rq_mask_q;
    logic     [255:0]        rq_data_q;

    // Batch in the access stage
    dir_t     [OPS-1:0]      ac_open_q;   // Direction of an operation that has not completed
    access_t  [OPS-1:0]      ac_q;
    ops_t     [OPS-1:0]      ac_wait_q;
    logic     [1:0]          ac_2nd_q;    // The second operation is in the place of the first
    wsrc_t                   ac_src_q;
    logic     [7:0]          ac_mask_q;
    logic     [255:0]        ac_data_q;

    // What happened in the previous cycle
    dir_t     [2:0]          commit_q;    // LSU_COMMIT, by channel and direction
    logic     [2:0][3:0]     ctag_seq_q;
    logic                    active_q;    // A request was sent or a read completed
    logic                    quiesce_q;
    logic                    second_open_q; // A second operation in E2 to E5 is open

    // Loads. The halves of a line are numbered by address bit 4.
    dir_t     [1:0]          rd_due_q;    // Direction of the read whose data arrives now
    logic     [1:0][1:0]     rd_fill_q;   // By channel: halves of the line that it fills
    logic                    rd_4x_q;     // It belongs to CT_LS_4X
    logic                    rd_slot_q;   // Hold register for this data
    logic                    slot_q;      // Hold register of the packet in E5. E6 has the other.
    logic [1:0][1:0][1:0][127:0] hold_q;  // By channel, hold register and half
    logic [6:5][1:0][1:0]    ld_ok_q;     // By channel and half: read from a memory that exists
    logic     [1:0]          ld_upper_q;  // E6: 128 bits or less in the upper half of the line
    logic     [255:0]        raw_b6_q;    // ldb line of the packet that was in E6 a cycle ago
    logic     [1:0][255:0]   res_q;       // E7. A scalar is in the lowest word of lda.
    logic                    swr_we_q;
    logic     [1:0]          vwr_we_q, raw_q;

    logic evt_oor_q, evt_unavail_q;

    // ---------------------------------------------------------------------------
    // E1: availability and events
    // ---------------------------------------------------------------------------
    logic [3:0]     present;
    ct_lsop_e [2:0] e1_op;
    logic [2:0]     e1_valid;
    logic           e1_4x, e1_skip;

    logic [3:0][19:0]     way_addr;
    logic [OPS-1:0][19:0] e1_addr;
    ops_t                 e1_access, e1_avail, e1_low;

    // Directions that have a data memory. The local one always exists.
    assign present = {1'b1, nbr_i};
    assign e1_op   = {st_op_q[1], ld_op_q[1]};

    assign e1_4x   = ld_op_q[1][LDB] == CT_LS_4X;

    // LSU_SKIP
    assign e1_skip = ld_op_q[1][LDB] == CT_LS_RAW && skip_b_i;

    // LSU_4X_ADDR: the offset in the 32 B is cut down to a multiple of twice the element size
    // and halved. This leaves address bit 4 free for the number of the way.
    for (genvar k = 0; k < 4; k++) begin : gen_way
        logic [19:2] v;
        assign v           = g4_q.hi ? v4_i[32*(k+4)+2 +: 18] : v4_i[32*k+2 +: 18];
        assign way_addr[k] = {v[19:5], 1'(k % 2), v[4], v[3] && g4_q.sz != 2'd2,
                              v[2] && g4_q.sz == 2'd0, 1'b0};
    end

    assign e1_addr   = {way_addr[3], way_addr[2], addr_i[ST],
                        e1_4x ? way_addr[1] : addr_i[LDB], e1_4x ? way_addr[0] : addr_i[LDA]};
    assign e1_access = {{2{e1_4x}}, e1_valid[ST], e1_valid[LDB] && !e1_skip,
                        e1_valid[LDA] || e1_4x};

    for (genvar c = 0; c < 3; c++) begin : gen_e1_valid
        assign e1_valid[c] = e1_op[c] != CT_LS_NONE;
    end

    // LSU_DIR, LSU_UNAVAIL. The alias of a low address differs only in bit 18. So bits 17:16
    // always give the direction, and only bit 19 leads out of the four windows.
    for (genvar i = 0; i < OPS; i++) begin : gen_e1
        assign e1_avail[i] = !e1_addr[i][19] && present[e1_addr[i][17:16]];
        assign e1_low[i]   = e1_addr[i][19:18] == '0;
    end

    // ---------------------------------------------------------------------------
    // E3: the next batch for the request stage
    // ---------------------------------------------------------------------------
    access_t [OPS-1:0]  rq_d;
    dir_t    [OPS-1:0]  rq_open_d;
    wsrc_t              rq_src_d;
    logic    [7:0]      rq_mask_d;
    ops_t    [OPS-1:0]  rq_wait_d;
    logic               e3_write;
    banks_t  [OPS-1:0]  banks;
    logic               a_b, a_s, b_s, a2_s, b2_s;

    // The write of the batch
    dir_t    wr_open;
    access_t wr;

    assign rq_open_d  = {e3_open_q[LDB2], e3_open_q[LDA2], wr_open,
                         e3_open_q[LDB], e3_open_q[LDA]};
    assign rq_d[ST]   = wr;
    assign rq_d[LDA]  = '{wide: is_wide(ld_op_q[3][LDA]), addr: e3_addr_q[LDA], seq: seq_q[3]};
    assign rq_d[LDB]  = '{wide: is_wide(ld_op_q[3][LDB]), addr: e3_addr_q[LDB], seq: seq_q[3]};
    assign rq_d[LDA2] = '{wide: 1'b0, addr: e3_addr_q[LDA2], seq: seq_q[3]};
    assign rq_d[LDB2] = '{wide: 1'b0, addr: e3_addr_q[LDB2], seq: seq_q[3]};

    // LSU_DROP: the write of the lowest stage enters, also when it is unavailable.
    assign e3_write     = !(st_op_q[3] inside {CT_LS_NONE, CT_LS_CV6});
    assign rq_src_d.st  = e3_write;
    assign rq_src_d.cv6 = !e3_write && cv6_valid_q[5];
    assign rq_src_d.sub = !e3_write && !cv6_valid_q[5];

    // LSU_REQ: wmask covers the word, the half or the whole line.
    always_comb begin
        if (rq_src_d.st) begin
            wr_open   = e3_open_q[ST];
            wr        = '{wide: is_wide(st_op_q[3]), addr: e3_addr_q[ST], seq: seq_q[3]};
            if (is_wide(st_op_q[3]))
                rq_mask_d = 8'hFF;
            else if (is_128(st_op_q[3]))
                rq_mask_d = e3_addr_q[ST][4] ? 8'hF0 : 8'h0F;
            else
                rq_mask_d = 8'b1 << {e3_addr_q[ST][4], st_word_q[3]};
        end else if (rq_src_d.cv6) begin
            wr_open   = cv6_open_q[5];
            wr        = '{wide: 1'b1, addr: {cv6_addr_q[5], 1'b0}, seq: seq_q[5]};
            rq_mask_d = 8'hFF;
        end else begin
            wr_open   = sub_open_q[9];
            wr        = '{wide: 1'b0, addr: sub_addr_q[9][15:4], seq: seq_q[9]};
            rq_mask_d = 8'b1 << sub_addr_q[9][4:2];
        end
    end

    // LSU_BANK, LSU_ORDER. A write from E6 or E10 is older than the loads of the batch, one
    // from E4 comes after them. Operations that make no access have no direction and so
    // overlap with nothing. Ways of CT_LS_4X on different channels differ in address bit 4, and
    // LSU_4X_SECOND orders those on the same channel.
    for (genvar i = 0; i < OPS; i++) begin : gen_banks
        assign banks[i] = banks_of(rq_open_d[i], rq_d[i].wide, rq_d[i].addr[15:14],
                                   rq_d[i].addr[4]);
    end
    assign a_b  = overlap(banks[LDA], banks[LDB]);
    assign a_s  = overlap(banks[LDA], banks[ST]);
    assign b_s  = overlap(banks[LDB], banks[ST]);
    assign a2_s = overlap(banks[LDA2], banks[ST]);
    assign b2_s = overlap(banks[LDB2], banks[ST]);

    always_comb begin
        rq_wait_d            = '0;
        rq_wait_d[LDA][ST]   = a_s && !rq_src_d.st;
        rq_wait_d[LDB][LDA]  = a_b;
        rq_wait_d[LDB][ST]   = b_s && !rq_src_d.st;
        rq_wait_d[ST][LDA]   = a_s && rq_src_d.st;
        rq_wait_d[ST][LDB]   = b_s && rq_src_d.st;
        rq_wait_d[LDA2][ST]  = a2_s && !rq_src_d.st;
        rq_wait_d[LDB2][ST]  = b2_s && !rq_src_d.st;
        rq_wait_d[ST][LDA2]  = a2_s && rq_src_d.st;
        rq_wait_d[ST][LDB2]  = b2_s && rq_src_d.st;

        // LSU_4X_SECOND
        rq_wait_d[LDA2][LDA] = 1'b1;
        rq_wait_d[LDB2][LDB] = 1'b1;
    end

    // ---------------------------------------------------------------------------
    // Grants and requests
    // ---------------------------------------------------------------------------
    dir_t [2:0]     gnt;     // By channel and direction
    dir_t [OPS-1:0] ac_left; // The part of ac_open_q that does not complete in this cycle
    ops_t           ac_busy;
    dir_t [1:0]     rd_done; // Reads that complete in this cycle
    dir_t [2:0]     voided;
    dir_t [2:0]     retry, second, first, req;
    logic           first_en;

    for (genvar c = 0; c < 3; c++) begin : gen_request
        for (genvar d = 0; d < 4; d++) begin : gen_dir
            assign gnt[c][d] = dm_rsp_i[3*d+c].gnt;

            // LSU_DONE. While an operation in the access stage has not completed, the last
            // request of its channel can only be its own, sent from the access stage or in
            // the step that brought it there. Both are committed, so commit_q is 1 here and
            // stall_o does not have to wait for it.
            assign ac_left[c][d] = ac_open_q[c][d] && !gnt[c][d];

            // LSU_VOID: a grant without commit belongs to the request stage.
            assign voided[c][d] = gnt[c][d] && !commit_q[c][d];

            // LSU_RETRY, LSU_ORDER
            assign retry[c][d] = ac_left[c][d] && (ac_wait_q[c] & ac_busy) == '0;

            // LSU_FIRST, LSU_ORDER
            assign first[c][d] = rq_open_q[c][d] && rq_go_q[c] && !voided[c][d] && first_en;

            // LSU_QUIESCE
            assign req[c][d] = (retry[c][d] || second[c][d] || first[c][d]) && !quiesce_q;
        end
        assign ac_busy[c] = ac_left[c] != '0;
    end

    // LSU_4X_SECOND: the first request of a second operation that may begin in this cycle. The
    // operation has made no request before, so it cannot complete in this cycle.
    for (genvar i = LDA2; i < OPS; i++) begin : gen_second
        assign ac_left[i]     = ac_open_q[i];
        assign ac_busy[i]     = ac_open_q[i] != '0;
        assign second[i-LDA2] = (ac_wait_q[i] & ac_busy) == '0 ? ac_open_q[i] : '0;
    end
    assign second[ST] = '0;

    assign rd_done = ac_open_q[LDB:LDA] & gnt[LDB:LDA];

    // LSU_STALL
    assign stall_o  = ac_left[LDA] | ac_left[LDB] | ac_left[ST] | ac_left[LDA2] | ac_left[LDB2];
    assign first_en = stall_o == '0 && !long_wait_i;

    // LSU_WDATA. The converted data is an operand of the request stage. The other data is
    // copied to all places where wmask can select it.
    logic [255:0] rq_data;

    always_comb begin
        if (rq_cv4_q)
            rq_data = cv4_i;
        else if (rq_src_q.cv6)
            rq_data = cv6_i;
        else
            rq_data = rq_data_q;
    end

    // LSU_REQ. LSU_ONE_REQ: a channel with an operation left in the access stage keeps the
    // request stage quiet, so the operation selects the fields. LSU_REQ_VALID: all directions
    // share them, only req and commit differ. LSU_COMB: commit and ctag are registers.
    // LSU_4X_SECOND: a second operation is next once the first one has completed. This is known
    // from registers, so the grants still make a single choice.
    access_t [2:0]   following, sent;
    logic    [7:0]   sent_mask;
    logic    [255:0] sent_data;

    assign following = {rq_q[ST], ac_busy[LDB2] ? ac_q[LDB2] : rq_q[LDB],
                        ac_busy[LDA2] ? ac_q[LDA2] : rq_q[LDA]};
    for (genvar c = 0; c < 3; c++) begin : gen_sent
        assign sent[c] = ac_busy[c] ? ac_q[c] : following[c];
    end
    assign sent_mask = ac_busy[ST] ? ac_mask_q : rq_mask_q;
    assign sent_data = ac_busy[ST] ? ac_data_q : rq_data;

    for (genvar d = 0; d < 4; d++) begin : gen_dm_req
        for (genvar c = 0; c < 3; c++) begin : gen_channel
            assign dm_req_o[3*d+c] = '{
                req:    req[c][d],
                we:     c == ST,
                wide:   sent[c].wide,
                addr:   sent[c].addr,
                wmask:  c == ST ? sent_mask : '0,
                tag:    {sent[c].seq, 2'(c)},
                wdata:  c == ST ? sent_data : '0,
                commit: commit_q[c][d],
                ctag:   {ctag_seq_q[c], 2'(c)}
            };
        end
    end

    // ---------------------------------------------------------------------------
    // Pipeline control
    // ---------------------------------------------------------------------------
    logic d_4x, e4_4x, e5_4x, e6_4x;

    assign d_4x  = ctl_i[LDB].op == CT_LS_4X;
    assign e4_4x = ld_op_q[4][LDB] == CT_LS_4X;
    assign e5_4x = ld_op_q[5][LDB] == CT_LS_4X;
    assign e6_4x = ld_op_q[6][LDB] == CT_LS_4X;

    // PIPE_RST, LSU_RST. Everything that can cause a request, a write, a stall or an event is
    // reset. PIPE_EMPTY: an empty packet has CT_LS_NONE in all slots.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            ld_op_q       <= '0;
            st_op_q       <= '0;
            e2_open_q     <= '0;
            e3_open_q     <= '0;
            cv6_valid_q   <= '0;
            cv6_open_q    <= '0;
            sub_open_q    <= '0;
            rq_open_q     <= '0;
            ac_open_q     <= '0;
            commit_q      <= '0;
            active_q      <= 1'b0;
            quiesce_q     <= 1'b0;
            second_open_q <= 1'b0;
            rd_due_q      <= '0;
            rd_fill_q     <= '0;
            slot_q        <= 1'b0;
            swr_we_q      <= 1'b0;
            vwr_we_q      <= '0;
            raw_q         <= '0;
            evt_oor_q     <= 1'b0;
            evt_unavail_q <= 1'b0;
        end else begin
            // PIPE_STEP
            if (pipe_i.step) begin
                // PIPE_CTL
                ld_op_q <= {ld_op_q[5:1], {2{4'(CT_LS_NONE)}}};
                st_op_q <= {st_op_q[2:1], CT_LS_NONE};
                if (pipe_i.iss) begin
                    // LSU_4X_LDA
                    ld_op_q[1] <= {ctl_i[LDB].op, d_4x ? CT_LS_NONE : ctl_i[LDA].op};
                    st_op_q[1] <= ctl_i[ST].op;
                end

                // LSU_SKIP: from E2 on the slot is empty.
                if (e1_skip)
                    ld_op_q[2][LDB] <= CT_LS_NONE;

                // LSU_UNAVAIL: from E2 on such an operation is no longer open. PIPE_EMPTY: the
                // address of a slot without an access has no defined value and must not matter.
                e2_open_q <= e1_access & e1_avail;
                for (int unsigned i = 0; i < OPS; i++)
                    e3_open_q[i] <= e2_open_q[i] ? 4'b0001 << e2_addr_q[i][17:16] : 4'b0000;

                cv6_valid_q <= {cv6_valid_q[4], st_op_q[3] == CT_LS_CV6};
                cv6_open_q  <= {cv6_open_q[4], st_op_q[3] == CT_LS_CV6 ? e3_open_q[ST] : 4'b0};
                sub_open_q  <= {sub_open_q[8:5], sub_q[4] ? rq_open_q[LDA] : 4'b0};
                rq_open_q   <= rq_open_d;
                ac_open_q   <= rq_open_q;
                slot_q      <= !slot_q;

                // LSU_WB_S, LSU_WB_V, LSU_WB_4X, LSU_RAW
                swr_we_q <= is_scalar(ld_op_q[6][LDA]) && !sub_q[6];
                for (int unsigned c = 0; c < 2; c++) begin
                    vwr_we_q[c] <= is_vector(ld_op_q[6][c]) || (c == LDB && e6_4x);
                    raw_q[c]    <= is_wide(ld_op_q[6][c]);
                end
            end else begin
                ac_open_q <= ac_left;
                for (int unsigned c = 0; c < 2; c++) begin
                    if (!ac_busy[c]) begin
                        ac_open_q[c]      <= ac_open_q[c+LDA2];
                        ac_open_q[c+LDA2] <= '0;
                    end
                end
            end

            // LSU_COMMIT
            for (int unsigned c = 0; c < 3; c++)
                commit_q[c] <= (retry[c] | second[c] | (first[c] & {4{pipe_i.step}})) &
                               {4{!quiesce_q}};
            quiesce_q <= quiesce_i;

            // LSU_IDLE. idle_o has no time for the states of the second operations, so this is
            // worked out a cycle ahead. In a step none of them is left in E5.
            second_open_q <=
                (pipe_i.step && (e1_access[LDB2:LDA2] & e1_avail[LDB2:LDA2]) != '0) ||
                e2_open_q[LDB2:LDA2] != '0 || e3_open_q[LDB2:LDA2] != '0 ||
                rq_open_q[LDB2:LDA2] != '0 ||
                (ac_busy[LDA] && ac_busy[LDA2]) || (ac_busy[LDB] && ac_busy[LDB2]);

            // LSU_ENV_RD: the data of a completed read comes in the next cycle.
            rd_due_q <= rd_done;
            // Of CT_LS_4X, the first read of channel c comes from half c of the line. The second
            // one goes to the other half.
            for (int unsigned c = 0; c < 2; c++)
                for (int unsigned h = 0; h < 2; h++)
                    rd_fill_q[c][h] <= rd_done[c] != '0 && (!e5_4x || (h == c) != ac_2nd_q[c]);
            active_q <= req != '0 || rd_done != '0;

            // LSU_EVT
            evt_oor_q     <= pipe_i.step && (e1_access & e1_low) != '0;
            evt_unavail_q <= pipe_i.step && (e1_access & ~e1_avail) != '0;
        end
    end

    // ---------------------------------------------------------------------------
    // Pipeline data. It has no effect without the bits above and needs no reset.
    // ---------------------------------------------------------------------------
    logic [31:0] sub_merged;
    ops_t        e2_wide;

    assign e2_wide = {2'b00, is_wide(st_op_q[2]), is_wide(ld_op_q[2][LDB]),
                      is_wide(ld_op_q[2][LDA])};

    always_ff @(posedge clk) begin
        if (pipe_i.step) begin
            sub_q  <= {sub_q[5:1], ctl_i[LDA].st && !d_4x}; // LSU_4X_LDA
            sdst_q <= {sdst_q[6:1], ctl_i[LDA].sdst};
            vdst_q <= {vdst_q[6:1], ctl_i[LDB].vdst, ctl_i[LDA].vdst};
            seq_q  <= {seq_q[8:1], pipe_i.seq};
            g4_q   <= ctl_i[LDB].g4;

            // E1 to E2
            for (int unsigned i = 0; i < OPS; i++)
                e2_addr_q[i] <= e1_addr[i][17:4];
            lda_ofs_q <= {lda_ofs_q[5:2], e1_addr[LDA][3:0]};
            way_ofs_q <= {way_ofs_q[5:2], way_addr[3][3:1], way_addr[2][3:1], way_addr[1][3:1]};
            st_word_q <= {st_word_q[2], addr_i[ST][3:2]};
            e2_data_q <= st_op_q[1] == CT_LS_W ? {8{st_i}} : vs_i;

            // E2 to E3. LSU_ALIGN: bit 4 is the only ignored bit that a request contains.
            for (int unsigned i = 0; i < OPS; i++)
                e3_addr_q[i] <= {e2_addr_q[i][15:5], e2_addr_q[i][4] && !e2_wide[i]};
            case (st_op_q[2])
                CT_LS_Q:    e3_data_q <= {2{vq_i}};
                CT_LS_V128: e3_data_q <= {2{e2_data_q[127:0]}};
                default:    e3_data_q <= e2_data_q;
            endcase

            // Into the request stage
            rq_q      <= rq_d;
            rq_wait_q <= rq_wait_d;
            rq_src_q  <= rq_src_d;
            rq_cv4_q  <= st_op_q[3] == CT_LS_CV4;
            rq_mask_q <= rq_mask_d;
            rq_data_q <= rq_src_d.st ? e3_data_q : {8{sub_data_q[9]}};

            // Into the access stage
            ac_q      <= rq_q;
            ac_wait_q <= rq_wait_q;
            ac_src_q  <= rq_src_q;
            ac_mask_q <= rq_mask_q;
            ac_data_q <= rq_data;
            ac_2nd_q  <= '0;

            // Late writes
            cv6_addr_q <= {cv6_addr_q[4], e3_addr_q[ST][15:5]};
            sub_addr_q <= {sub_addr_q[8:5], rq_q[LDA].addr, lda_ofs_q[4][3:2]};
            sub_data_q <= {sub_data_q[8], sub_merged};
        end else begin
            // LSU_4X_SECOND: the second operation moves into the place of the first one, and so
            // does what the write has to wait for. Without a second operation the place is no
            // longer used, except for address bit 4, which both have in common.
            for (int unsigned c = 0; c < 2; c++) begin
                if (!ac_busy[c]) begin
                    ac_q[c].addr[15:5] <= ac_q[c+LDA2].addr[15:5];
                    ac_wait_q[c][ST]   <= ac_wait_q[c+LDA2][ST];
                    ac_wait_q[ST][c]   <= ac_wait_q[ST][c+LDA2];
                    ac_2nd_q[c]        <= 1'b1;
                end
            end
        end

        // LSU_FIRST: a void grant ends the first requests until the step.
        for (int unsigned c = 0; c < 3; c++) begin
            if (pipe_i.step)
                rq_go_q[c] <= rq_wait_d[c] == '0;
            else if (voided[c] != '0)
                rq_go_q[c] <= 1'b0;
        end

        for (int unsigned c = 0; c < 3; c++)
            ctag_seq_q[c] <= sent[c].seq;
    end

    // ---------------------------------------------------------------------------
    // Read data and write-back (LSU_RDATA)
    // ---------------------------------------------------------------------------
    logic [1:0][1:0][127:0] line; // E6, by channel and half
    logic [1:0][255:0]      res_d;
    logic [3:0][63:0]       way_data;
    logic [31:0]            lda_word, lda_scalar;

    always_ff @(posedge clk) begin
        rd_slot_q <= slot_q;
        rd_4x_q   <= e5_4x;
        for (int unsigned c = 0; c < 2; c++) begin
            if (pipe_i.step) begin
                for (int unsigned h = 0; h < 2; h++)
                    ld_ok_q[5][c][h] <= rq_open_q[e4_4x && h != c ? c + LDA2 : c] != '0;
                ld_ok_q[6][c] <= ld_ok_q[5][c];
                ld_upper_q[c] <= ac_q[c].addr[4];
                res_q[c]      <= res_d[c];
            end
        end
    end

    for (genvar c = 0; c < 2; c++) begin : gen_load
        logic [1:0][127:0] bus, arriving;

        always_comb begin
            bus = '0;
            for (int unsigned d = 0; d < 4; d++)
                bus |= {256{rd_due_q[c][d]}} & dm_rsp_i[3*d+c].rdata;
        end

        // Both reads of CT_LS_4X on channel c have c in address bit 4. The second one fills the
        // other half of the line.
        assign arriving[c]   = bus[c];
        assign arriving[1-c] = rd_4x_q ? bus[c] : bus[1-c];

        // The load in E6 takes its data from the bus in the cycle in which it arrives.
        // LSU_UNAVAIL: a load without an access reads 0.
        for (genvar h = 0; h < 2; h++) begin : gen_half
            logic fresh;

            for (genvar s = 0; s < 2; s++) begin : gen_hold
                always_ff @(posedge clk) begin
                    if (rd_fill_q[c][h] && rd_slot_q == 1'(s))
                        hold_q[c][s][h] <= arriving[h];
                end
            end

            assign fresh      = rd_fill_q[c][h] && rd_slot_q != slot_q;
            assign line[c][h] = ({128{fresh}} & arriving[h])
                              | ({128{ld_ok_q[6][c][h] && !fresh}} & hold_q[c][!slot_q][h]);
        end

        if (c == LDA) begin : gen_low
            logic [127:0] low;
            assign low               = ld_upper_q[c] ? line[c][1] : line[c][0];
            assign lda_word          = low[32*lda_ofs_q[6][3:2] +: 32];
            assign res_d[c][255:128] = line[c][1];
            assign res_d[c][127:32]  = low[127:32];
            assign res_d[c][31:0]    = is_scalar(ld_op_q[6][c]) ? lda_scalar : low[31:0];
        end else begin : gen_low
            // LSU_WB_V: the upper half is 0 for a load of 128 bits.
            assign res_d[c] = e6_4x ? way_data
                                    : {line[c][1] & {128{is_wide(ld_op_q[6][c])}},
                                       ld_upper_q[c] ? line[c][1] : line[c][0]};
        end
    end

    // LSU_WB_4X: the shift brings in zeros from beyond the end of the 16 B.
    assign way_data[0] = 64'(line[LDA][0] >> {lda_ofs_q[6][3:1], 4'b0});
    assign way_data[1] = 64'(line[LDB][1] >> {way_ofs_q[6][1], 4'b0});
    assign way_data[2] = 64'(line[LDA][1] >> {way_ofs_q[6][2], 4'b0});
    assign way_data[3] = 64'(line[LDB][0] >> {way_ofs_q[6][3], 4'b0});

    // LSU_RAW6: the data has arrived by the first cycle in E6.
    always_ff @(posedge clk) raw_b6_q <= line[LDB];
    assign raw_b6_o = raw_b6_q;

    // LSU_WB_S. A sub-word store keeps the whole old word for the merge.
    logic [15:0] lda_hword;
    logic [7:0]  lda_byte;

    assign lda_hword = lda_ofs_q[6][1] ? lda_word[31:16] : lda_word[15:0];
    assign lda_byte  = lda_ofs_q[6][0] ? lda_hword[15:8] : lda_hword[7:0];

    always_comb begin
        lda_scalar = lda_word;
        if (!sub_q[6]) begin
            case (ld_op_q[6][LDA])
                CT_LS_S8:  lda_scalar = {{24{lda_byte[7]}}, lda_byte};
                CT_LS_U8:  lda_scalar = {24'b0, lda_byte};
                CT_LS_S16: lda_scalar = {{16{lda_hword[15]}}, lda_hword};
                CT_LS_U16: lda_scalar = {16'b0, lda_hword};
                default: ;
            endcase
        end
    end

    // LSU_SUBWORD: the new bytes replace those of the old word in E7.
    always_ff @(posedge clk) begin
        if (pipe_i.step) begin
            sub_half_q <= is_half(ld_op_q[6][LDA]);
            sub_be_q   <= is_half(ld_op_q[6][LDA]) ? 4'b0011 << {lda_ofs_q[6][1], 1'b0}
                                                   : 4'b0001 << lda_ofs_q[6][1:0];
        end
    end

    for (genvar i = 0; i < 4; i++) begin : gen_merge
        logic [7:0] new_byte;
        assign new_byte = (i % 2 == 1 && sub_half_q) ? sb_i[15:8] : sb_i[7:0];
        assign sub_merged[8*i +: 8] = sub_be_q[i] ? new_byte : res_q[LDA][8*i +: 8];
    end

    // LSU_WB_S, LSU_WB_IDLE. Without a write, stg has its reset value.
    assign swr_o = '{we:   swr_we_q,
                     dst:  sdst_q[7],
                     data: res_q[LDA][31:0],
                     stg:  swr_we_q ? 4'd7 : 4'd0};

    // LSU_RAW. raw_a_o also gives the upper half of the vector write-back, which is 0 for a
    // load of 128 bits.
    assign raw_a_o = res_q[LDA] & {256{raw_q[LDA]}};
    assign raw_b_o = res_q[LDB] & {256{raw_q[LDB]}};

    // LSU_WB_V, LSU_WB_4X, LSU_WB_IDLE
    assign vwra_o = '{we:   vwr_we_q[LDA],
                      byp:  1'b0,
                      stg:  vwr_we_q[LDA] ? 4'd7 : 4'd0,
                      sel:  vdst_q[7][LDA],
                      data: {768'b0, raw_a_o[255:128], res_q[LDA][127:0]}};
    assign vwrb_o = '{we:   vwr_we_q[LDB],
                      byp:  1'b0,
                      stg:  vwr_we_q[LDB] ? 4'd7 : 4'd0,
                      sel:  vdst_q[7][LDB],
                      data: {768'b0, res_q[LDB]}};

    // ---------------------------------------------------------------------------
    // Status
    // ---------------------------------------------------------------------------
    assign evt_oor_o     = evt_oor_q;
    assign evt_unavail_o = evt_unavail_q;

    // LSU_ST_PEND
    logic [11:2] st_pend;
    logic        rq_write, ac_write;

    assign rq_write  = rq_open_q[ST] != '0;
    assign ac_write  = ac_open_q[ST] != '0;
    assign st_pend_o = st_pend;

    always_comb begin
        st_pend[2]  = e2_open_q[ST] || (e2_open_q[LDA] && sub_q[2]);
        st_pend[3]  = e3_open_q[ST] != '0 || (e3_open_q[LDA] != '0 && sub_q[3]);
        st_pend[4]  = (rq_write && rq_src_q.st) || cv6_open_q[4] != '0 ||
                      (rq_open_q[LDA] != '0 && sub_q[4]);
        st_pend[5]  = (ac_write && ac_src_q.st) || cv6_open_q[5] != '0 || sub_open_q[5] != '0;
        st_pend[6]  = (rq_write && rq_src_q.cv6) || sub_open_q[6] != '0;
        st_pend[7]  = (ac_write && ac_src_q.cv6) || sub_open_q[7] != '0;
        st_pend[8]  = sub_open_q[8] != '0;
        st_pend[9]  = sub_open_q[9] != '0;
        st_pend[10] = rq_write && rq_src_q.sub;
        st_pend[11] = ac_write && ac_src_q.sub;
    end

    // LSU_IDLE, PIPE_QUIESCE. active_q covers a request that may still be granted and read
    // data that is still to come.
    logic open_ops;

    assign open_ops = e1_valid != '0 || e2_open_q[ST:LDA] != '0 || e3_open_q[ST:LDA] != '0 ||
                      rq_open_q[ST:LDA] != '0 || ac_open_q[ST:LDA] != '0 ||
                      cv6_open_q != '0 || sub_open_q != '0 || second_open_q;
    assign idle_o   = !active_q && (quiesce_q || !open_ops);

    // Inputs that must not affect anything. The environment fixes gtag, rvalid and rtag once
    // the request and its commit are known. A write reads nothing. The rest are control
    // fields that a slot does not have, address bits below the narrowest access of a slot,
    // the bits of v4_i that LSU_4X_ADDR ignores, and the part of a register that a sub-word
    // store does not write.
    logic [11:0] unused_rsp;
    logic [7:0]  unused_v4;
    logic        unused_inputs;

    for (genvar i = 0; i < 12; i++) begin : gen_unused_rsp
        assign unused_rsp[i] = ^{dm_rsp_i[i].gtag, dm_rsp_i[i].rvalid, dm_rsp_i[i].rtag,
                                 i % 3 == ST ? dm_rsp_i[i].rdata : 256'b0};
    end
    for (genvar i = 0; i < 8; i++) begin : gen_unused_v4
        assign unused_v4[i] = ^{v4_i[32*i+20 +: 12], v4_i[32*i +: 2]};
    end
    assign unused_inputs = ^{unused_rsp, unused_v4, ctl_i[LDA].g4, ctl_i[LDB].st,
                             ctl_i[LDB].sdst, ctl_i[ST].st, ctl_i[ST].sdst, ctl_i[ST].vdst,
                             ctl_i[ST].g4, e1_addr[LDB][3:0], e1_addr[ST][1:0],
                             e1_addr[LDA2][3:0], e1_addr[LDB2][3:0], sb_i[31:16]};
endmodule
