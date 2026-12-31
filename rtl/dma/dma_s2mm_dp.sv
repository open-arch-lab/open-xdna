// Data path of an S2MM channel: collects the words of the stream in row slots and
// writes a slot to memory once its segment is complete. The behavior is specified in
// docs/spec/dma/dma_s2mm_dp.md. Rule names from that document mark the code that
// implements them.
//
// The slots form a ring that three one-hot pointers walk in the same order: tail
// allocates, fill receives and head writes to memory. Only the slot at fill can be
// partly received, so the received words are tracked once and not in every slot.
module dma_s2mm_dp import oxd_pkg::*, dma_pkg::*; #(
    parameter int DMA_ROWS = 6
) (
    input logic clk,
    input logic rst_n,
    input logic flush_i,
    input dma_seg_t seg_i,
    output logic seg_ready_o,
    input oxd_axis32_t in_i,
    output logic in_ready_o,
    output oxd_bank_req_t mem_req_o,
    input oxd_bank_rsp_t mem_rsp_i,
    output logic seg_done_o,
    output logic [1:0] seg_rec_o,
    output logic idle_o,
    output logic [13:0] count_o,
    output logic starve_o,
    output logic blocked_o
);
    if (DMA_ROWS != 6) begin : gen_invalid_dma_rows
        $fatal(1, "DMA_ROWS must be one of 6");
    end

    localparam int unsigned LANES = 4;
    // S2DP_ENV_MEM: a write executes at most 8 cycles after it was accepted and one is
    // accepted per cycle, so out never holds more than 8 writes.
    localparam int unsigned OUT_DEPTH = 8;

    typedef logic [DMA_ROWS-1:0] slot_sel_t; // One bit per slot
    typedef logic [LANES-1:0]    lanes_t;    // One bit per word of a row

    typedef struct packed {
        logic [11:0] row;
        lanes_t      wmask; // Lanes from lane to lane + len - 1, in place of lane and len
        logic [1:0]  rec;
        logic        first;
    } slot_t;

    // slots of the specification. A slot is open while it waits for words, then full.
    slot_sel_t                            head_q, fill_q, tail_q;
    slot_sel_t                            open_q, open_d, full_q, full_d;
    slot_t [DMA_ROWS-1:0]                 slot_q;
    logic [DMA_ROWS-1:0][LANES-1:0][31:0] data_q;
    lanes_t                               got_q; // Lanes received in the slot at fill
    logic                                 in_ready_q;
    logic [13:0]                          count_q;

    // out of the specification, with the newest write in entry 0. Bit i of out_q is 1
    // if there are more than i writes.
    logic [OUT_DEPTH-1:0]      out_q;
    logic [OUT_DEPTH-1:0][1:0] out_rec_q;

    logic alloc, take, seg_end, accept;

    function automatic slot_sel_t next_slot(input slot_sel_t sel);
        return {sel[DMA_ROWS-2:0], sel[DMA_ROWS-1]};
    endfunction

    // ---------------------------------------------------------------------------
    // Allocation
    // ---------------------------------------------------------------------------
    slot_t new_slot;

    // S2DP_ALLOC
    assign seg_ready_o = (open_q | full_q) != '1;
    assign alloc       = seg_i.valid && seg_ready_o;

    assign new_slot.row   = seg_i.row;
    assign new_slot.rec   = seg_i.rec;
    assign new_slot.first = seg_i.first;
    assign new_slot.wmask = ~({LANES{1'b1}} << seg_i.len) << seg_i.lane;

    // ---------------------------------------------------------------------------
    // Words from the stream
    // ---------------------------------------------------------------------------
    lanes_t fill_mask, missing, lane_sel;
    logic   fill_first;

    always_comb begin
        fill_mask  = '0;
        fill_first = 1'b0;
        for (int unsigned i = 0; i < DMA_ROWS; i++) begin
            if (fill_q[i]) begin
                fill_mask  |= slot_q[i].wmask;
                fill_first |= slot_q[i].first;
            end
        end
    end

    // S2DP_FILL: words arrive in ascending lanes, so lane + got is the lowest lane of
    // the segment that is still missing.
    assign take     = in_i.tvalid && in_ready_q;
    assign missing  = fill_mask & ~got_q;
    assign lane_sel = missing & (~missing + 1'b1);
    assign seg_end  = take && missing == lane_sel;

    // ---------------------------------------------------------------------------
    // Write request
    // ---------------------------------------------------------------------------
    logic                   req;
    slot_t                  head;
    logic [LANES-1:0][31:0] head_data;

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

    // S2DP_REQ, S2DP_VALID. Slots fill in order, so if any slot is full, the oldest is.
    assign req             = full_q != '0;
    assign mem_req_o.req   = req;
    assign mem_req_o.we    = req;
    assign mem_req_o.addr  = head.row;
    assign mem_req_o.wmask = head.wmask;
    assign mem_req_o.wdata = head_data;

    // S2DP_FREE
    assign accept = req && mem_rsp_i.gnt;

    // ---------------------------------------------------------------------------
    // State of the slots
    // ---------------------------------------------------------------------------
    // The accept does not affect open_d, so a late grant does not delay in_ready.
    assign open_d = (open_q | (tail_q & {DMA_ROWS{alloc}})) & ~(fill_q & {DMA_ROWS{seg_end}});
    assign full_d = (full_q | (fill_q & {DMA_ROWS{seg_end}})) & ~(head_q & {DMA_ROWS{accept}});

    // S2DP_FLUSH: a flush empties the slots like a reset, but leaves out alone.
    always_ff @(posedge clk) begin
        if (!rst_n || flush_i) begin
            head_q     <= slot_sel_t'(1);
            fill_q     <= slot_sel_t'(1);
            tail_q     <= slot_sel_t'(1);
            open_q     <= '0;
            full_q     <= '0;
            got_q      <= '0;
            in_ready_q <= 1'b0;
            count_q    <= '0;
        end else begin
            open_q     <= open_d;
            full_q     <= full_d;
            in_ready_q <= open_d != '0; // S2DP_READY
            if (alloc)
                tail_q <= next_slot(tail_q);
            if (accept)
                head_q <= next_slot(head_q);
            if (seg_end)
                fill_q <= next_slot(fill_q);
            if (take) begin
                got_q   <= seg_end ? '0 : got_q | lane_sel;
                count_q <= (fill_first && got_q == '0) ? 14'd1 : count_q + 14'd1; // S2DP_COUNT
            end
        end
    end

    // Not used unless the slot is open or full, so these registers need no reset.
    for (genvar i = 0; i < DMA_ROWS; i++) begin : gen_slot
        always_ff @(posedge clk) begin
            if (alloc && tail_q[i])
                slot_q[i] <= new_slot;
        end

        for (genvar j = 0; j < LANES; j++) begin : gen_lane
            always_ff @(posedge clk) begin
                if (take && fill_q[i] && lane_sel[j])
                    data_q[i][j] <= in_i.tdata;
            end
        end
    end

    // ---------------------------------------------------------------------------
    // Accepted writes that have not executed yet
    // ---------------------------------------------------------------------------
    always_ff @(posedge clk) begin
        if (!rst_n)
            out_q <= '0;
        else if (accept && !mem_rsp_i.wdone) // S2DP_FREE
            out_q <= {out_q[OUT_DEPTH-2:0], 1'b1};
        else if (!accept && mem_rsp_i.wdone) // S2DP_DONE
            out_q <= out_q >> 1;
    end

    always_ff @(posedge clk) begin
        if (accept)
            out_rec_q <= {out_rec_q[OUT_DEPTH-2:0], head.rec};
    end

    // S2DP_DONE: the oldest write is in the last entry that is in use.
    always_comb begin
        seg_rec_o = '0;
        for (int unsigned i = 0; i < OUT_DEPTH; i++) begin
            if (out_q[i] && (i == OUT_DEPTH - 1 || !out_q[i+1]))
                seg_rec_o |= out_rec_q[i];
        end
    end

    assign seg_done_o = mem_rsp_i.wdone;

    // ---------------------------------------------------------------------------
    // Status
    // ---------------------------------------------------------------------------
    assign in_ready_o = in_ready_q;
    assign count_o    = count_q;

    // S2DP_IDLE
    assign idle_o = (open_q | full_q) == '0 && !out_q[0];

    // S2DP_STALL: in_ready_q is 0 whenever all slots are full.
    assign starve_o  = in_ready_q && !in_i.tvalid;
    assign blocked_o = in_i.tvalid && full_q == '1;

    // Inputs that must not affect anything: the generator alone decides where a BD
    // ends, and this data path only writes.
    logic unused_inputs;
    assign unused_inputs = ^{seg_i.last, in_i.tlast, mem_rsp_i.rvalid, mem_rsp_i.rdata};
endmodule
