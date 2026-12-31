// Sequences the tasks and BD chains of one DMA channel and keeps locks, data and
// completion in order. The behavior is specified in docs/spec/dma/dma_chan_ctrl.md.
// Rule names from that document mark the code that implements them.
//
// The front state machine loads a BD, acquires its lock and lets the address generator
// run. It leaves a record for every BD, and the back end works through these records
// with two pointers of its own: rp releases the locks, cp completes the BDs. The front
// therefore starts the next BD while older ones are still moving data.
module dma_chan_ctrl import oxd_pkg::*, dma_pkg::*; #(
    parameter int DMA_INFLIGHT = 2
) (
    input logic clk,
    input logic rst_n,
    input logic mm2s_i,
    input dma_ctl_t ctl_i,
    input logic rst_req_i,
    input logic tq_valid_i,
    input dma_task_t tq_task_i,
    output logic tq_pop_o,
    output logic bd_req_o,
    output logic [3:0] bd_id_o,
    input logic bd_gnt_i,
    input logic bd_valid_i,
    input dma_bd_t bd_i,
    output logic load_o,
    output logic [1:0] load_rec_o,
    output logic run_o,
    input dma_seg_t seg_i,
    input logic seg_ready_i,
    input logic seg_done_i,
    input logic [1:0] seg_rec_i,
    input logic strm_done_i,
    input logic [1:0] strm_rec_i,
    output oxd_lock_req_t lk_req_o,
    input logic lk_gnt_i,
    input logic lk_pend_i,
    output logic tok_set_o,
    output logic [7:0] tok_cid_o,
    input logic tok_pend_i,
    input logic tok_done_i,
    output logic flush_o,
    output logic close_o,
    input logic dp_idle_i,
    output dma_st_t st_o,
    output logic evt_start_o,
    output logic evt_bd_o,
    output logic evt_task_o
);
    if (DMA_INFLIGHT != 2) begin : gen_invalid_dma_inflight
        $fatal(1, "DMA_INFLIGHT must be one of 2");
    end

    // A BD has at most one segment per word, and all of them can be outstanding.
    localparam int unsigned PEND_W = $bits(bd_i.len);

    typedef enum logic [2:0] {
        ST_IDLE, // No task
        ST_LOAD, // Requests the BD nxt
        ST_CALC, // The BD is on bd_i
        ST_ACQ,  // Waits for the lock
        ST_RUN,  // The address generator sends segments
        ST_STOP  // Stopped by an error
    } state_e;

    typedef logic [$clog2(DMA_INFLIGHT)-1:0] idx_t; // Number of a record

    // A record without val, which is kept apart because only val needs a reset
    typedef struct packed {
        logic              sd;
        logic [PEND_W-1:0] pend;
        logic              rel;
        logic              strm;
        logic        [3:0] rel_id;
        logic signed [6:0] rel_val;
        logic              last;
        logic              tok;
    } rec_t;

    // State of the specification
    state_e                  st_q, st_d;
    logic [3:0]              t_bd_q, nxt_q, nxt_d, cur_bd_q;
    logic                    t_tok_q;
    logic [7:0]              rep_q, rep_d, cid_q;
    logic                    tw_q, tw_d, gap_q, gap_d, rbusy_q, rbusy_d, inv_q, inv_d;
    logic [DMA_INFLIGHT-1:0] val_q, val_d;
    rec_t [DMA_INFLIGHT-1:0] rec_q, rec_d;
    idx_t                    cur_q, wp_q, wp_d, rp_q, rp_d, cp_q, cp_d;

    // Fields of the loaded BD that are needed after ST_CALC
    logic              has_next_q; // It has a successor, which is nxt
    logic [3:0]        acq_id_q;
    logic signed [6:0] acq_val_q;

    logic evt_start_q, evt_bd_q, evt_task_q;

    function automatic idx_t next_idx(input idx_t idx);
        return idx == idx_t'(DMA_INFLIGHT - 1) ? '0 : idx + 1'b1;
    endfunction

    // ---------------------------------------------------------------------------
    // Tasks and BD requests
    // ---------------------------------------------------------------------------
    logic mode_ok, start, rec_free;

    // CHCT_TAKE
    assign tq_pop_o = st_q == ST_IDLE && tq_valid_i && !tw_q && !rbusy_q;

    // CHCT_MODE
    assign mode_ok = !ctl_i.comp && !ctl_i.ooo && ctl_i.fot == '0;
    assign start   = tq_pop_o && mode_ok;

    // CHCT_BDREQ
    assign rec_free = !val_q[wp_q];
    assign bd_req_o = (st_q == ST_LOAD || start) && rec_free;
    assign bd_id_o  = (st_q == ST_LOAD) ? nxt_q : tq_task_i.bd;

    // ---------------------------------------------------------------------------
    // The loaded BD
    // ---------------------------------------------------------------------------
    logic bad_bd, has_next;

    // CHCT_LOAD
    assign load_o     = st_q == ST_CALC && !bd_i.bad;
    assign load_rec_o = 2'(cur_q);
    assign bad_bd     = st_q == ST_CALC && bd_i.bad;

    // CHCT_NEXT: the successor is determined as soon as the BD is loaded.
    assign has_next = bd_i.chain || rep_q != '0;

    always_comb begin
        nxt_d = nxt_q;
        rep_d = rep_q;
        if (tq_pop_o) begin // CHCT_TAKE, CHCT_FRONT
            nxt_d = tq_task_i.bd;
            rep_d = tq_task_i.rep;
        end else if (load_o) begin
            nxt_d = bd_i.chain ? bd_i.next : t_bd_q;
            if (!bd_i.chain && has_next)
                rep_d = rep_q - 1'b1;
        end
    end

    // ---------------------------------------------------------------------------
    // Front state machine
    // ---------------------------------------------------------------------------
    logic seg_taken, bd_sent, acq_ack, set_err;

    assign seg_taken = seg_i.valid && seg_ready_i;
    assign bd_sent   = st_q == ST_RUN && seg_taken && seg_i.last;

    // CHCT_FRONT: the first row of the table comes last and overrides the others. Its
    // rst_n part is in the state registers.
    always_comb begin
        st_d    = st_q;
        set_err = 1'b0;
        case (st_q)
            ST_IDLE: begin
                if (tq_pop_o && !mode_ok) begin
                    st_d    = ST_STOP;
                    set_err = 1'b1;
                end else if (tq_pop_o) begin
                    st_d = bd_gnt_i ? ST_CALC : ST_LOAD;
                end
            end
            ST_LOAD: begin
                if (bd_gnt_i)
                    st_d = ST_CALC;
            end
            ST_CALC: begin
                if (bd_i.bad) begin
                    st_d    = ST_STOP;
                    set_err = 1'b1;
                end else begin
                    st_d = bd_i.acq ? ST_ACQ : ST_RUN;
                end
            end
            ST_ACQ: begin
                if (acq_ack)
                    st_d = ST_RUN;
            end
            ST_RUN: begin
                if (bd_sent)
                    st_d = has_next_q ? ST_LOAD : ST_IDLE;
            end
            default: ; // CHCT_STOP: only a reset leaves ST_STOP.
        endcase
        if (rst_req_i) begin
            st_d    = ST_IDLE;
            set_err = 1'b0;
        end
    end

    assign run_o = st_q == ST_RUN; // CHCT_RUN

    // CHCT_TW, CHCT_FRONT, CHCT_RST
    always_comb begin
        tw_d = tw_q;
        if (tok_done_i)
            tw_d = 1'b0;
        if (bd_sent && !has_next_q && t_tok_q)
            tw_d = 1'b1;
        if (rst_req_i)
            tw_d = 1'b0;
    end

    // ---------------------------------------------------------------------------
    // Locks
    // ---------------------------------------------------------------------------
    logic [DMA_INFLIGHT-1:0] stored; // All accesses to memory are complete
    logic                    rel_due, rel_req, acq_req, lk_ack, rel_step;

    for (genvar r = 0; r < DMA_INFLIGHT; r++) begin : gen_stored
        assign stored[r] = val_q[r] && rec_q[r].sd && rec_q[r].pend == '0;
    end

    // CHCT_REL. When every record in use has been released, rp has come round to the
    // oldest of them. CHCT_ONCE: that record is not released again.
    assign rel_due = stored[rp_q] && !rec_q[rp_q].rel;
    assign rel_req = rel_due && rec_q[rp_q].rel_val != '0;

    // CHCT_ACQ
    assign acq_req = st_q == ST_ACQ && rp_q == cur_q;

    // CHCT_LKREQ. The record cur has sd = 0 in ST_ACQ, so there is only one request.
    assign lk_req_o.req = !gap_q && (rel_req || acq_req);
    assign lk_req_o.op  = acq_req ? OXD_LOCK_ACQ : OXD_LOCK_REL;
    assign lk_req_o.id  = acq_req ? acq_id_q : rec_q[rp_q].rel_id;
    assign lk_req_o.val = acq_req ? acq_val_q : rec_q[rp_q].rel_val;
    assign lk_req_o.tag = 4'(rp_q); // An acquire has rp = cur.

    // CHCT_LKACK
    assign lk_ack   = lk_req_o.req && lk_gnt_i;
    assign acq_ack  = lk_ack && acq_req;
    assign gap_d    = lk_ack && !rst_req_i; // CHCT_RST
    assign rel_step = rel_due && (rec_q[rp_q].rel_val == '0 || lk_ack);

    // ---------------------------------------------------------------------------
    // Completion
    // ---------------------------------------------------------------------------
    logic bd_done, task_done;

    // CHCT_DONE
    assign bd_done   = val_q[cp_q] && rec_q[cp_q].rel && (!mm2s_i || rec_q[cp_q].strm);
    assign task_done = bd_done && rec_q[cp_q].last;

    // CHCT_TOKSET
    assign tok_set_o = task_done && rec_q[cp_q].tok;
    assign tok_cid_o = cid_q;

    // ---------------------------------------------------------------------------
    // Records
    // ---------------------------------------------------------------------------
    // CHCT_RST empties all records and returns the pointers to 0.
    always_comb begin
        val_d = val_q;
        wp_d  = wp_q;
        rp_d  = rp_q;
        cp_d  = cp_q;
        if (bd_done) begin // CHCT_DONE
            val_d[cp_q] = 1'b0;
            cp_d        = next_idx(cp_q);
        end
        if (bad_bd) // CHCT_FRONT
            val_d[cur_q] = 1'b0;
        if (rel_step) // CHCT_REL
            rp_d = next_idx(rp_q);
        if (bd_gnt_i) begin // CHCT_ALLOC
            val_d[wp_q] = 1'b1;
            wp_d        = next_idx(wp_q);
        end
        if (rst_req_i) begin
            val_d = '0;
            wp_d  = '0;
            rp_d  = '0;
            cp_d  = '0;
        end
    end

    // A record that is not in use may change, because CHCT_ALLOC clears it first.
    for (genvar r = 0; r < DMA_INFLIGHT; r++) begin : gen_rec
        logic accept, finish;

        assign accept = seg_taken && seg_i.rec == 2'(r);
        assign finish = seg_done_i && seg_rec_i == 2'(r);

        always_comb begin
            rec_d[r] = rec_q[r];
            // CHCT_PEND
            if (accept && !finish)
                rec_d[r].pend = rec_q[r].pend + 1'b1;
            else if (finish && !accept)
                rec_d[r].pend = rec_q[r].pend - 1'b1;
            if (accept && seg_i.last)
                rec_d[r].sd = 1'b1;
            // CHCT_STRM
            if (strm_done_i && strm_rec_i == 2'(r))
                rec_d[r].strm = 1'b1;
            // CHCT_REL
            if (rel_step && rp_q == idx_t'(r))
                rec_d[r].rel = 1'b1;
            // CHCT_FILL
            if (load_o && cur_q == idx_t'(r)) begin
                rec_d[r].rel_id  = bd_i.rel_id;
                rec_d[r].rel_val = bd_i.rel_val;
                rec_d[r].last    = !has_next;
                rec_d[r].tok     = t_tok_q;
            end
            // CHCT_ALLOC
            if (bd_gnt_i && wp_q == idx_t'(r))
                rec_d[r] = '0;
        end
    end

    // ---------------------------------------------------------------------------
    // Soft reset and errors
    // ---------------------------------------------------------------------------
    logic rst_end;

    // CHCT_RST_END
    assign rst_end = rbusy_q && !rst_req_i && !lk_pend_i && dp_idle_i && !tok_pend_i;

    assign rbusy_d = rst_req_i || (rbusy_q && !rst_end); // CHCT_RST
    assign inv_d   = set_err || (inv_q && !rst_end);     // CHCT_ERR

    assign flush_o = rst_req_i || rbusy_q;               // CHCT_FLUSH
    assign close_o = st_q == ST_STOP && val_q == '0;     // CHCT_STOP

    // ---------------------------------------------------------------------------
    // Registers
    // ---------------------------------------------------------------------------
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            st_q        <= ST_IDLE;
            tw_q        <= 1'b0;
            gap_q       <= 1'b0;
            rbusy_q     <= 1'b0;
            inv_q       <= 1'b0;
            val_q       <= '0;
            wp_q        <= '0;
            rp_q        <= '0;
            cp_q        <= '0;
            cur_q       <= '0;
            cur_bd_q    <= '0;
            cid_q       <= '0;
            evt_start_q <= 1'b0;
            evt_bd_q    <= 1'b0;
            evt_task_q  <= 1'b0;
        end else begin
            st_q        <= st_d;
            tw_q        <= tw_d;
            gap_q       <= gap_d;
            rbusy_q     <= rbusy_d;
            inv_q       <= inv_d;
            val_q       <= val_d;
            wp_q        <= wp_d;
            rp_q        <= rp_d;
            cp_q        <= cp_d;
            if (bd_gnt_i) begin // CHCT_ALLOC
                cur_q    <= wp_q;
                cur_bd_q <= bd_id_o;
            end
            if (tq_pop_o) // CHCT_TAKE
                cid_q <= ctl_i.cid;
            // CHCT_EVT
            evt_start_q <= tq_pop_o;
            evt_bd_q    <= bd_done;
            evt_task_q  <= task_done;
        end
    end

    // These registers are written before they are used: the task when it is taken, the
    // fields of the BD in ST_CALC, and a record when it is allocated. They need no reset.
    always_ff @(posedge clk) begin
        rec_q <= rec_d;
        nxt_q <= nxt_d;
        rep_q <= rep_d;
        if (tq_pop_o) begin // CHCT_TAKE
            t_bd_q  <= tq_task_i.bd;
            t_tok_q <= tq_task_i.token;
        end
        if (load_o) begin
            has_next_q <= has_next;
            acq_id_q   <= bd_i.acq_id;
            acq_val_q  <= bd_i.acq_val;
        end
    end

    assign evt_start_o = evt_start_q;
    assign evt_bd_o    = evt_bd_q;
    assign evt_task_o  = evt_task_q;

    // ---------------------------------------------------------------------------
    // Status (CHCT_ST)
    // ---------------------------------------------------------------------------
    logic [DMA_INFLIGHT-1:0] moving; // The BD is moving data
    logic                    busy;

    for (genvar r = 0; r < DMA_INFLIGHT; r++) begin : gen_moving
        assign moving[r] = val_q[r] && ((run_o && cur_q == idx_t'(r))
                                        || (rec_q[r].sd && (rec_q[r].pend != '0
                                                            || (mm2s_i && !rec_q[r].strm))));
    end

    always_comb begin
        busy = rbusy_q || tw_q || tok_pend_i || val_q != '0;
        case (st_q)
            ST_IDLE: ;
            ST_STOP: busy |= !dp_idle_i;
            default: busy = 1'b1;
        endcase
    end

    always_comb begin
        if (st_q == ST_STOP)
            st_o.status = 2'd3;
        else if (moving != '0)
            st_o.status = 2'd2;
        else
            st_o.status = {1'b0, busy};
    end

    assign st_o.lk_acq = lk_req_o.req && acq_req;
    assign st_o.lk_rel = lk_req_o.req && !acq_req;
    assign st_o.tok    = tok_pend_i && tq_valid_i;
    assign st_o.bd_inv = inv_q;
    assign st_o.busy   = busy;
    assign st_o.cur_bd = cur_bd_q;

    // CHCT_ENV_BD: the result arrives in the cycle after the grant, which is ST_CALC, so
    // bd_valid_i adds nothing. The other fields belong to the address generator and the
    // data path.
    logic unused_inputs;
    assign unused_inputs = ^{bd_valid_i, bd_i.addr, bd_i.len, bd_i.s0, bd_i.s1, bd_i.s2,
                             bd_i.w0, bd_i.w1, bd_i.pkt, bd_i.ooo_id, bd_i.pkt_id,
                             bd_i.pkt_type, bd_i.no_tlast, seg_i.row, seg_i.lane, seg_i.len,
                             seg_i.first};
endmodule
