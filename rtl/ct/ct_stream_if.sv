// Core side of the stream switch: stream reads of the lda slot and stream writes of the
// st slot. The behavior is specified in docs/spec/ct/ct_stream_if.md and
// docs/spec/ct/pipeline.md. Rule names from these documents mark the code that
// implements them.
//
// Every stage from E2 to E7 has at most one stream read, so the stages themselves are
// the read queue, with the oldest read in the highest stage. The words that reads have
// taken sit in a shift register with the latest one in slot 0. That slot is also the
// port history, which a core reset keeps. A write has no storage: E1 sends its word.
module ct_stream_if import oxd_pkg::*, ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic tile_rst_n,
    input ct_pipe_t pipe_i,
    input ct_ss_ctl_t ss_ctl_i,
    input ct_ms_ctl_t ms_ctl_i,
    input logic [31:0] st_i,
    input logic [19:0] cm_i,
    input logic r28_i,
    input logic [31:0] core_id_i,
    input logic quiesce_i,
    input oxd_axis32_t ss_i,
    output logic ss_ready_o,
    output oxd_axis32_t ms_o,
    input logic ms_ready_i,
    output ct_swr_t wr_o,
    output ct_ssu_t ss0_o,
    output ct_bitu_t ms0_o,
    output logic stall_ss_o,
    output logic stall_ms_o,
    output logic idle_o
);
    localparam int unsigned TAKE_STAGE = 2; // First stage in which a read can take a word
    localparam int unsigned WB_STAGE = 7;
    localparam int unsigned NUM_WORDS = WB_STAGE - TAKE_STAGE + 1; // One per read
    localparam int unsigned COUNT_W = $clog2(NUM_WORDS);

    typedef struct packed {
        logic       nb;
        logic [4:0] dst;
    } rd_ctl_t;

    typedef struct packed {
        ct_msk_e    kind;
        logic [1:0] last;
        logic [2:0] ptype;
        logic [1:0] op;
        logic [1:0] nw;
    } wr_ctl_t;

    typedef struct packed {
        logic        last;
        logic [31:0] data;
    } word_t;

    // Stream reads, indexed by the number of the stage. rd_wait_q: the read has not been
    // executed yet. A read in E1 never has.
    logic    [WB_STAGE:1]          rd_valid_q;
    rd_ctl_t [WB_STAGE:1]          rd_ctl_q;
    logic    [WB_STAGE:TAKE_STAGE] rd_wait_q, rd_wait_d;

    // The words taken last, the latest in slot 0. younger_q counts those that belong to
    // reads in E2 to E6, so it is also the slot with the result of the read in E7.
    word_t [NUM_WORDS-1:0] word_q;
    logic  [COUNT_W-1:0]   younger_q, younger_d;

    logic quiesce_q;

    // ---------------------------------------------------------------------------
    // Stream reads: execution
    // ---------------------------------------------------------------------------
    logic [WB_STAGE:TAKE_STAGE] rd_head; // The oldest read that waits, one-hot or zero
    logic [WB_STAGE:TAKE_STAGE] rd_open; // Reads that execute if they are the head
    logic [WB_STAGE:TAKE_STAGE] rd_left; // Reads that still wait at the end of this cycle
    logic                       ss_take;

    // STRM_RD_ORDER: the last assignment of the loop wins.
    always_comb begin
        rd_head = '0;
        for (int unsigned s = TAKE_STAGE; s <= WB_STAGE; s++) begin
            if (rd_wait_q[s]) begin
                rd_head    = '0;
                rd_head[s] = 1'b1;
            end
        end
    end

    // STRM_RD_BLK, STRM_RD_NB: a non-blocking read has to reach E7 first.
    always_comb begin
        for (int unsigned s = TAKE_STAGE; s <= WB_STAGE; s++)
            rd_open[s] = !rd_ctl_q[s].nb || s == WB_STAGE;
    end

    // STRM_RD_READY, STRM_QUIESCE
    assign ss_ready_o = (rd_head & rd_open) != '0 && !quiesce_q;
    assign ss_take    = ss_ready_o && ss_i.tvalid;

    // STRM_RD_NB: the first cycle in E7 completes a non-blocking read with or without a
    // word, so there is no second attempt.
    always_comb begin
        rd_left = ss_take ? rd_wait_q & ~rd_head : rd_wait_q;
        if (rd_ctl_q[WB_STAGE].nb)
            rd_left[WB_STAGE] = 1'b0;
    end

    // STRM_RD_ORDER: a read enters the queue when it leaves E1.
    assign rd_wait_d = pipe_i.step ? {rd_left[WB_STAGE-1:TAKE_STAGE], rd_valid_q[1]} : rd_left;

    // STRM_RD_STALL, PIPE_STALL_PATH
    assign stall_ss_o = rd_wait_q[WB_STAGE] && !rd_ctl_q[WB_STAGE].nb;

    // ---------------------------------------------------------------------------
    // Stream reads: words and results
    // ---------------------------------------------------------------------------
    logic    word_enters; // A read in E2 to E6 takes a word
    logic    word_leaves; // A read moves to E7 and has its word
    word_t   result;      // Of the read in E7
    logic    result_ok;
    logic    nb_ok_q;     // Outcome of the attempt of the non-blocking read in E7
    ct_ssu_t ss0_q;

    assign word_enters = ss_take && !rd_wait_q[WB_STAGE];
    assign word_leaves = pipe_i.step && rd_valid_q[WB_STAGE-1] && !rd_left[WB_STAGE-1];

    always_comb begin
        younger_d = younger_q;
        if (word_enters && !word_leaves)
            younger_d = younger_q + 1'b1;
        else if (word_leaves && !word_enters)
            younger_d = younger_q - 1'b1;
    end

    // STRM_RD_NB: a failed attempt leaves the history in slot 0, where the result is
    // expected. No younger read has a word at that time, so younger_q is 0. A blocking
    // read without a word also selects ss_i, but then wr_o.data is not valid.
    assign result = (rd_wait_q[WB_STAGE] && ss_i.tvalid)
        ? {ss_i.tlast, ss_i.tdata} : word_q[younger_q];

    assign result_ok = !rd_ctl_q[WB_STAGE].nb
        || (rd_wait_q[WB_STAGE] ? ss_i.tvalid : nb_ok_q);

    // STRM_RD_WB. The stage follows the valid bit, so that it has the reset value 0.
    always_comb begin
        wr_o.we      = rd_valid_q[WB_STAGE];
        wr_o.dst.cls = CT_RC_R;
        wr_o.dst.idx = rd_ctl_q[WB_STAGE].dst;
        wr_o.data    = result.data;
        wr_o.stg     = rd_valid_q[WB_STAGE] ? 4'(WB_STAGE) : '0;
    end

    assign ss0_o = ss0_q; // STRM_SS0

    // PIPE_STEP, PIPE_EMPTY, STRM_RST: rd_valid_q and rd_wait_q alone decide whether a
    // stage has a read. Words that were not written back are dropped with younger_q.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            rd_valid_q <= '0;
            rd_wait_q  <= '0;
            younger_q  <= '0;
            quiesce_q  <= 1'b0;
            ss0_q      <= '0;
        end else begin
            rd_wait_q <= rd_wait_d;
            younger_q <= younger_d;
            quiesce_q <= quiesce_i;
            if (pipe_i.step) begin
                rd_valid_q <= {rd_valid_q[WB_STAGE-1:1], pipe_i.iss && ss_ctl_i.valid};
                ss0_q      <= '{we: rd_valid_q[WB_STAGE], ok: result_ok, last: result.last};
            end
        end
    end

    always_ff @(posedge clk) begin
        if (pipe_i.iss) // PIPE_CTL
            rd_ctl_q[1] <= {ss_ctl_i.nb, ss_ctl_i.dst};
        if (pipe_i.step)
            rd_ctl_q[WB_STAGE:2] <= rd_ctl_q[WB_STAGE-1:1];
        nb_ok_q <= result_ok;
    end

    // STRM_HIST: only a tile reset clears the history.
    always_ff @(posedge clk) begin
        if (!tile_rst_n)
            word_q[0] <= '0;
        else if (ss_take)
            word_q[0] <= {ss_i.tlast, ss_i.tdata};
    end

    always_ff @(posedge clk) begin
        if (ss_take)
            word_q[NUM_WORDS-1:1] <= word_q[NUM_WORDS-2:0];
    end

    // ---------------------------------------------------------------------------
    // Stream writes
    // ---------------------------------------------------------------------------
    logic           ms_wait_q; // The packet in E1 has a blocking write that is not sent yet
    logic           ms_nb_q;   // The packet in E1 has a non-blocking write
    wr_ctl_t        ms_ctl_q;
    ct_bitu_t [3:2] ms0_q;     // Indexed by the number of the stage
    logic [30:0]    header;    // Packet header without the parity bit

    // STRM_WR_BLK, HS_HOLD, HS_NO_WAIT, STRM_WR_NB, STRM_WR_IDLE. STRM_QUIESCE: a valid
    // that is already out stays until the handshake, so quiesce_i has no influence here.
    assign ms_o.tvalid = ms_wait_q || (ms_nb_q && ms_ready_i && pipe_i.step);

    // STRM_LAST
    assign ms_o.tlast = ms_ctl_q.last[1] ? r28_i : ms_ctl_q.last[0];

    // STRM_WORD. The parity bit makes the number of ones odd.
    assign header = (ms_ctl_q.kind == CT_MS_PH)
        ? {3'b0, core_id_i[22:16], core_id_i[4:0], 1'b0, ms_ctl_q.ptype, 7'b0, st_i[4:0]}
        : {2'b0, st_i[4:0], ms_ctl_q.op, ms_ctl_q.nw, cm_i};
    assign ms_o.tdata = (ms_ctl_q.kind == CT_MS_WORD) ? st_i : {~^header, header};

    // STRM_WR_STALL, PIPE_STALL_PATH
    assign stall_ms_o = ms_wait_q && !ms_ready_i;

    assign ms0_o = ms0_q[3]; // STRM_MS0

    // PIPE_ONCE: a blocking write that does not stall is sent in this cycle.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            ms_wait_q <= 1'b0;
            ms_nb_q   <= 1'b0;
            ms0_q     <= '0;
        end else begin
            ms_wait_q <= stall_ms_o;
            if (pipe_i.step) begin
                ms_wait_q <= pipe_i.iss && ms_ctl_i.valid && !ms_ctl_i.nb;
                ms_nb_q   <= pipe_i.iss && ms_ctl_i.valid && ms_ctl_i.nb;
                ms0_q     <= {ms0_q[2], ms_nb_q, ms_ready_i};
            end
        end
    end

    always_ff @(posedge clk) begin
        if (pipe_i.iss) // PIPE_CTL
            ms_ctl_q <= {ms_ctl_i.kind, ms_ctl_i.last, ms_ctl_i.ptype, ms_ctl_i.op, ms_ctl_i.nw};
    end

    // ---------------------------------------------------------------------------
    // Idle and unused inputs
    // ---------------------------------------------------------------------------
    // STRM_IDLE, PIPE_IDLE
    assign idle_o = !ms_wait_q
        && (quiesce_q || !(ms_nb_q || rd_valid_q[1] || rd_wait_q != '0));

    logic unused_inputs;
    assign unused_inputs = ^{pipe_i.seq, core_id_i[31:23], core_id_i[15:5]};
endmodule
