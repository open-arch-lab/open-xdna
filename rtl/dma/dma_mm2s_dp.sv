// Data path of an MM2S channel: reads segments into row slots ahead of the stream and
// sends their words one by one, with a packet header in front of a BD that asks for
// it. The behavior is specified in docs/spec/dma/dma_mm2s_dp.md. Rule names from that
// document mark the code that implements them.
//
// The slots form a ring that four one-hot pointers walk in the same order: tail
// allocates, ask requests the read, fill stores the row and head sends the words. Only
// the slot at head can be partly sent, so the sent words are tracked once and not in
// every slot.
module dma_mm2s_dp import oxd_pkg::*, dma_pkg::*; #(
    parameter int DMA_ROWS = 6
) (
    input logic clk,
    input logic rst_n,
    input logic [6:0] col_i,
    input logic [4:0] row_i,
    input logic flush_i,
    input logic close_i,
    input logic load_i,
    input logic [1:0] load_rec_i,
    input dma_bd_t bd_i,
    input dma_seg_t seg_i,
    output logic seg_ready_o,
    output oxd_bank_req_t mem_req_o,
    input oxd_bank_rsp_t mem_rsp_i,
    output logic seg_done_o,
    output logic [1:0] seg_rec_o,
    output oxd_axis32_t out_o,
    input logic out_ready_i,
    output logic strm_done_o,
    output logic [1:0] strm_rec_o,
    output logic idle_o,
    output logic blocked_o,
    output logic starve_o
);
    if (DMA_ROWS != 6) begin : gen_invalid_dma_rows
        $fatal(1, "DMA_ROWS must be one of 6");
    end

    localparam int unsigned LANES = 4;
    localparam int unsigned NUM_RECS = 2 ** $bits(load_rec_i);
    // M2DP_ENV_MEM: a read returns at most 8 cycles after it was accepted and one is
    // accepted per cycle, so no more than 8 accepted reads are outstanding.
    localparam int unsigned MAX_READS = 8;

    typedef logic [DMA_ROWS-1:0]            slot_sel_t; // One bit per slot
    typedef logic [LANES-1:0]               lanes_t;    // One bit per word of a row
    typedef logic [$clog2(MAX_READS+1)-1:0] read_cnt_t;

    typedef struct packed {
        logic [11:0] row;
        lanes_t      lanes; // Lanes from lane to lane + len - 1, in place of lane and len
        logic [1:0]  rec;
        logic        first;
        logic        last;
    } slot_t;

    // The header fields that depend on the BD. The others are static inputs or 0.
    typedef struct packed {
        logic       parity;
        logic [2:0] pkt_type;
        logic [5:0] ooo_id;
        logic [4:0] pkt_id;
    } hdr_t;

    // info of the specification
    logic [NUM_RECS-1:0] pkt_q, no_tlast_q;
    hdr_t [NUM_RECS-1:0] hdr_q;

    // slots of the specification. A slot is used until its last word is taken. It is in
    // todo until its read is accepted, and in full once the row has been read back.
    slot_sel_t                            head_q, fill_q, ask_q, tail_q;
    slot_sel_t                            used_q, used_d, todo_q, todo_d, full_q, full_d;
    slot_t [DMA_ROWS-1:0]                 slot_q;
    logic [DMA_ROWS-1:0][LANES-1:0][31:0] data_q;
    lanes_t                               sent_q; // Lanes taken from the slot at head

    // reads counts all accepted reads that have not returned, lost those without a slot.
    read_cnt_t reads_q, reads_d, lost_q, lost_d;
    logic      hsent_q, open_q;

    // Output register: the word, and whether it is a header or the last word of a BD
    oxd_axis32_t out_q, out_d;
    logic        out_hdr_q, out_hdr_d, out_last_q, out_last_d;
    logic [1:0]  out_rec_q;

    logic alloc, accept, fill, take_hdr, take_word, seg_end;

    function automatic slot_sel_t next_slot(input slot_sel_t sel);
        return {sel[DMA_ROWS-2:0], sel[DMA_ROWS-1]};
    endfunction

    // ---------------------------------------------------------------------------
    // Settings of the BDs
    // ---------------------------------------------------------------------------
    hdr_t new_hdr;

    // M2DP_HDR: the parity bit makes the number of ones in the whole word odd.
    assign new_hdr.parity   = ~^{col_i, row_i, bd_i.pkt_type, bd_i.ooo_id, bd_i.pkt_id};
    assign new_hdr.pkt_type = bd_i.pkt_type;
    assign new_hdr.ooo_id   = bd_i.ooo_id;
    assign new_hdr.pkt_id   = bd_i.pkt_id;

    // M2DP_INFO
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            pkt_q      <= '0;
            no_tlast_q <= '0;
        end else if (load_i) begin
            pkt_q[load_rec_i]      <= bd_i.pkt;
            no_tlast_q[load_rec_i] <= bd_i.no_tlast;
        end
    end

    // Not used unless pkt_q is 1, so these registers need no reset.
    always_ff @(posedge clk) begin
        if (load_i)
            hdr_q[load_rec_i] <= new_hdr;
    end

    // ---------------------------------------------------------------------------
    // Allocation and read requests
    // ---------------------------------------------------------------------------
    slot_t       new_slot;
    logic [11:0] ask_row;

    // M2DP_ALLOC
    assign seg_ready_o = used_q != '1;
    assign alloc       = seg_i.valid && seg_ready_o;

    assign new_slot.row   = seg_i.row;
    assign new_slot.lanes = ~({LANES{1'b1}} << seg_i.len) << seg_i.lane;
    assign new_slot.rec   = seg_i.rec;
    assign new_slot.first = seg_i.first;
    assign new_slot.last  = seg_i.last;

    always_comb begin
        ask_row = '0;
        for (int unsigned i = 0; i < DMA_ROWS; i++) begin
            if (ask_q[i])
                ask_row |= slot_q[i].row;
        end
    end

    // M2DP_REQ, M2DP_VALID
    assign mem_req_o.req   = todo_q != '0;
    assign mem_req_o.we    = 1'b0;
    assign mem_req_o.addr  = ask_row;
    assign mem_req_o.wmask = '0;
    assign mem_req_o.wdata = '0;

    assign accept = mem_req_o.req && mem_rsp_i.gnt;

    // ---------------------------------------------------------------------------
    // Data from memory
    // ---------------------------------------------------------------------------
    // M2DP_DATA: the lost reads are older than those of all slots, so they return first.
    assign fill = mem_rsp_i.rvalid && lost_q == '0;

    always_comb begin
        seg_rec_o = '0;
        for (int unsigned i = 0; i < DMA_ROWS; i++) begin
            if (fill_q[i])
                seg_rec_o |= slot_q[i].rec;
        end
    end

    assign seg_done_o = fill;

    assign reads_d = reads_q + read_cnt_t'(accept) - read_cnt_t'(mem_rsp_i.rvalid);

    // M2DP_FLUSH: every read that is still outstanding after this cycle loses its slot.
    always_comb begin
        if (flush_i)
            lost_d = reads_d;
        else
            lost_d = lost_q - read_cnt_t'(mem_rsp_i.rvalid && lost_q != '0);
    end

    // ---------------------------------------------------------------------------
    // The next word of the oldest slot
    // ---------------------------------------------------------------------------
    slot_t                  head;
    logic [LANES-1:0][31:0] head_data;
    logic                   head_full, hdr_due;
    lanes_t                 unsent, lane_sel;
    logic                   last_lane;
    logic [31:0]            hdr_word, word;

    always_comb begin
        head      = '0;
        head_data = '0;
        for (int unsigned i = 0; i < DMA_ROWS; i++) begin
            if (head_q[i]) begin
                head      |= slot_q[i];
                head_data |= data_q[i];
            end
        end
    end

    // Rows return in order, so if any slot is full, the oldest is.
    assign head_full = full_q != '0;
    assign hdr_due   = head.first && pkt_q[head.rec] && !hsent_q;

    // M2DP_HDR: the table
    always_comb begin
        hdr_word        = '0;
        hdr_word[31]    = hdr_q[head.rec].parity;
        hdr_word[27:21] = col_i;
        hdr_word[20:16] = row_i;
        hdr_word[14:12] = hdr_q[head.rec].pkt_type;
        hdr_word[10:5]  = hdr_q[head.rec].ooo_id;
        hdr_word[4:0]   = hdr_q[head.rec].pkt_id;
    end

    // M2DP_WORD: words leave in ascending lanes, so the lowest unsent lane is next.
    assign unsent    = head.lanes & ~sent_q;
    assign lane_sel  = unsent & (~unsent + 1'b1);
    assign last_lane = unsent == lane_sel;

    always_comb begin
        word = '0;
        for (int unsigned j = 0; j < LANES; j++) begin
            if (lane_sel[j])
                word |= head_data[j];
        end
    end

    // ---------------------------------------------------------------------------
    // Output register
    // ---------------------------------------------------------------------------
    logic out_load, out_taken, send;

    assign out_load  = !out_q.tvalid || out_ready_i;
    assign out_taken = out_q.tvalid && out_ready_i;

    // M2DP_OUT: the rows of the table below the first two, which are in the register.
    // M2DP_ZERO: a word that is not valid is 0.
    assign send = head_full && !flush_i;

    always_comb begin
        out_d      = '0;
        out_hdr_d  = 1'b0;
        out_last_d = 1'b0;
        if (send && hdr_due) begin
            out_d.tvalid = 1'b1;
            out_d.tdata  = hdr_word;
            out_hdr_d    = 1'b1;
        end else if (send) begin
            out_last_d   = head.last && last_lane;
            out_d.tvalid = 1'b1;
            out_d.tlast  = out_last_d && !no_tlast_q[head.rec]; // M2DP_WORD
            out_d.tdata  = word;
        end else if ((flush_i || close_i) && !out_q.tvalid && open_q) begin
            out_d.tvalid = 1'b1;
            out_d.tlast  = 1'b1;
        end
    end

    assign take_hdr  = out_load && send && hdr_due;
    assign take_word = out_load && send && !hdr_due;
    assign seg_end   = take_word && last_lane;

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            out_q      <= '0;
            out_hdr_q  <= 1'b0;
            out_last_q <= 1'b0;
        end else if (out_load) begin
            out_q      <= out_d;
            out_hdr_q  <= out_hdr_d;
            out_last_q <= out_last_d;
        end
    end

    // Not used unless out_last_q is 1, so this register needs no reset.
    always_ff @(posedge clk) begin
        if (out_load)
            out_rec_q <= head.rec;
    end

    // M2DP_OPEN: a flush does not affect it, because the word that ends the packet is
    // still to be sent.
    always_ff @(posedge clk) begin
        if (!rst_n)
            open_q <= 1'b0;
        else if (out_taken && (out_hdr_q || out_q.tlast))
            open_q <= out_hdr_q;
    end

    // ---------------------------------------------------------------------------
    // State of the slots
    // ---------------------------------------------------------------------------
    assign used_d = (used_q | (tail_q & {DMA_ROWS{alloc}})) & ~(head_q & {DMA_ROWS{seg_end}});
    assign todo_d = (todo_q | (tail_q & {DMA_ROWS{alloc}})) & ~(ask_q & {DMA_ROWS{accept}});
    assign full_d = (full_q | (fill_q & {DMA_ROWS{fill}})) & ~(head_q & {DMA_ROWS{seg_end}});

    // M2DP_FLUSH: a flush empties the slots like a reset. Reads that are still
    // outstanding move to lost.
    always_ff @(posedge clk) begin
        if (!rst_n || flush_i) begin
            head_q  <= slot_sel_t'(1);
            fill_q  <= slot_sel_t'(1);
            ask_q   <= slot_sel_t'(1);
            tail_q  <= slot_sel_t'(1);
            used_q  <= '0;
            todo_q  <= '0;
            full_q  <= '0;
            sent_q  <= '0;
            hsent_q <= 1'b0;
        end else begin
            used_q <= used_d;
            todo_q <= todo_d;
            full_q <= full_d;
            if (alloc)
                tail_q <= next_slot(tail_q);
            if (accept)
                ask_q <= next_slot(ask_q);
            if (fill)
                fill_q <= next_slot(fill_q);
            if (seg_end)
                head_q <= next_slot(head_q);
            if (take_word)
                sent_q <= last_lane ? '0 : sent_q | lane_sel;
            if (take_hdr)
                hsent_q <= 1'b1;
            else if (seg_end)
                hsent_q <= 1'b0;
        end
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            reads_q <= '0;
            lost_q  <= '0;
        end else begin
            reads_q <= reads_d;
            lost_q  <= lost_d;
        end
    end

    // Not used unless the slot is used or full, so these registers need no reset.
    for (genvar i = 0; i < DMA_ROWS; i++) begin : gen_slot
        always_ff @(posedge clk) begin
            if (alloc && tail_q[i])
                slot_q[i] <= new_slot;
            if (fill && fill_q[i])
                data_q[i] <= mem_rsp_i.rdata;
        end
    end

    // ---------------------------------------------------------------------------
    // Status
    // ---------------------------------------------------------------------------
    // HS_HOLD and HS_NO_WAIT: the register changes only when it is empty or taken, and
    // whether it is loaded does not depend on out_ready_i while it is empty.
    assign out_o = out_q;

    // M2DP_DONE
    assign strm_done_o = out_taken && out_last_q;
    assign strm_rec_o  = out_rec_q;

    // M2DP_IDLE
    assign idle_o = used_q == '0 && lost_q == '0 && !out_q.tvalid && !open_q;

    // M2DP_STALL
    assign blocked_o = out_q.tvalid && !out_ready_i;
    assign starve_o  = out_load && used_q != '0 && !head_full;

    // Inputs that must not affect anything: the other fields of the BD belong to the
    // address generator and the channel control, and this data path only reads.
    logic unused_inputs;
    assign unused_inputs = ^{bd_i.bad, bd_i.addr, bd_i.len, bd_i.s0, bd_i.s1, bd_i.s2,
                             bd_i.w0, bd_i.w1, bd_i.chain, bd_i.next, bd_i.rel_val,
                             bd_i.rel_id, bd_i.acq, bd_i.acq_val, bd_i.acq_id,
                             mem_rsp_i.wdone};
endmodule
