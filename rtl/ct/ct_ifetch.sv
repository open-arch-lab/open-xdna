// Fetches 16-byte blocks from the program memory along the predicted path of the
// program, cuts them into packets and hands the packets to the D stage. The behavior
// is specified in docs/spec/ct/ct_ifetch.md. Rule names from that document mark the
// code that implements them.
//
// Pipeline: request a block | it arrives, cut a packet | next packet | D stage.
//
// The cut follows the state of the specification (npc, rem, tgt, lcf) exactly. The
// fetch address runs ahead of it and only guesses the path. A wrong guess costs
// cycles, never a wrong packet: the blocks are dropped and fetched again from npc.
//
// The register for the next packet lets the last delay slot be cut while the slot
// before it waits in D. The end address of the last slot is then known in time, and
// iss_i only enables registers and selects between next states that are ready.
module ct_ifetch import ct_pkg::*; #(
    parameter int FQ_DEPTH = 2
) (
    input logic clk,
    input logic rst_n,
    input ct_fcmd_t fcmd_i,
    input logic [19:0] ls_i,
    input logic [19:0] le_i,
    input logic iss_i,
    output ct_dpkt_t d_pkt_o,
    output logic link_valid_o,
    output logic [19:0] link_pc_o,
    output logic pm_req_o,
    output logic [9:0] pm_addr_o,
    input logic pm_rdy_i,
    input logic pm_rvalid_i,
    input logic [127:0] pm_rdata_i
);
    if (FQ_DEPTH != 2 && FQ_DEPTH != 3) begin : gen_invalid_fq_depth
        $fatal(1, "FQ_DEPTH must be one of 2, 3");
    end

    // The block that holds npc and the FQ_DEPTH blocks queued behind it. With this many
    // the path is fetched without a gap (IF_LAT_SEQ), although a block is requested only
    // when there is certain to be room for it.
    localparam int unsigned BLOCKS = FQ_DEPTH + 1;
    localparam int unsigned CNT_W  = $clog2(BLOCKS + 1); // Counts up to BLOCKS

    // Packets start on 2-byte boundaries, so bit 0 of their addresses is not stored. A loop
    // end with bit 0 set matches none of them (IF_ALIGN_ANY).
    typedef struct packed {
        logic [19:1]  pc;
        logic [4:0]   len;
        logic [127:0] bits;
    } pkt_t;

    // An entry point into a block. A path that enters the block at its first byte
    // passes the address le if le is that byte.
    typedef struct packed {
        logic [19:4] block;
        logic        aligned;
    } entry_t;

    function automatic entry_t entry_at(input logic [19:1] pc);
        return '{block: pc[19:4], aligned: pc[3:1] == '0};
    endfunction

    // State of the specification. It describes the next packet to cut, which is ahead
    // of the next packet to hand over by the packet in nxt_q.
    logic        go_q;
    logic [19:1] npc_q, npc_d;
    logic [2:0]  rem_q, rem_d;
    logic [19:1] tgt_q;
    logic [31:0] lcf_q, lcf_d;

    // Packets that are cut
    logic d_vld_q, nxt_vld_q;
    pkt_t d_q, nxt_q;
    logic held_q; // D held its packet in the last cycle

    // Blocks in path order from npc on, without gaps. blk_loop marks a block after which
    // the guessed path continues at ls.
    logic [BLOCKS-1:0]        blk_vld_q, blk_vld_d, blk_vld, blk_loop_q, blk_loop, blk_free;
    logic [BLOCKS-1:0][127:0] blk_data_q, blk_data;
    logic                     rsp_vld_q, rsp_loop_q; // The block that arrives now
    entry_t                   fetch_q, fetch_d;      // The next block to request

    logic        link_vld_q, link_known_q;
    logic [19:1] link_pc_q;

    logic restart; // The path continues at start_pc and no block of it is there yet
    logic cut, pop;

    // ---------------------------------------------------------------------------
    // Blocks, including the one that arrives in this cycle
    // ---------------------------------------------------------------------------
    // IF_ENV_PM: data arrives in the cycle after every accepted request, so the record
    // of the request tells when. It is cleared if the block is not wanted any more.
    assign blk_free = {blk_vld_q[BLOCKS-2:0], 1'b1} & ~blk_vld_q; // First free place
    assign blk_vld  = blk_vld_q | (blk_free & {BLOCKS{rsp_vld_q}});

    for (genvar i = 0; i < BLOCKS; i++) begin : gen_blk
        assign blk_loop[i] = blk_vld_q[i] ? blk_loop_q[i] : blk_vld[i] && rsp_loop_q;
        assign blk_data[i] = blk_vld_q[i] ? blk_data_q[i] : pm_rdata_i;
    end

    // ---------------------------------------------------------------------------
    // Delay slots that are left to cut (IF_JUMP)
    // ---------------------------------------------------------------------------
    logic       nxt_wrong;  // D holds the last slot, so the next packet is not wanted
    logic [2:0] slots_left; // Slots of the command in this cycle that are not cut yet
    logic       slots_done; // There are none, so the cut continues at the target
    logic [2:0] rem;

    assign nxt_wrong  = fcmd_i.jump && d_vld_q && fcmd_i.slots == 3'd1;
    assign slots_left = fcmd_i.slots - 3'(d_vld_q) - 3'(nxt_vld_q && !nxt_wrong);
    assign slots_done = fcmd_i.jump && slots_left == '0;
    assign rem        = fcmd_i.jump ? slots_left : rem_q;

    // ---------------------------------------------------------------------------
    // Cut one packet
    // ---------------------------------------------------------------------------
    logic         cut_ok, last_slot, loop_back, guess_wrong;
    logic [4:0]   cut_len;
    logic [127:0] cut_bits;
    logic [19:1]  seq_pc, cut_tgt;
    logic         d_free, nxt_free;

    // The block after a loop end is not the next one in memory, so it cannot complete a
    // packet.
    ct_align u_align (
        .win_i ({blk_data[1], blk_data[0]}),
        .vld_i ({blk_vld[1] && !blk_loop[0], blk_vld[0]}),
        .ofs_i (npc_q[3:1]),
        .ok_o  (cut_ok),
        .len_o (cut_len),
        .pkt_o (cut_bits)
    );

    // IF_LAT_LE: a packet that contains the address le has led past it, so the path does
    // not continue at ls.
    assign guess_wrong = blk_loop[0] && npc_q[3:1] != '0;

    // IF_D_HOLD: a packet moves on only when the place in front of it becomes free.
    assign d_free   = !d_vld_q || iss_i;
    assign nxt_free = !nxt_vld_q || d_free;
    assign cut      = cut_ok && !guess_wrong && !slots_done && !fcmd_i.flush && nxt_free;

    // IF_SEQ: the rows of the table. Slots that are left take priority over the loop.
    assign last_slot = rem == 3'd1;
    assign loop_back = rem == '0 && {npc_q, 1'b0} == le_i && lcf_q != 32'd1;
    assign seq_pc    = npc_q + 19'(cut_len[4:1]);
    assign cut_tgt   = fcmd_i.jump ? fcmd_i.target[19:1] : tgt_q;

    // A packet is at most one block long, so bit 4 shows whether it ends the block.
    assign pop = cut && (loop_back || seq_pc[4] != npc_q[4]);

    // IF_FLUSH, IF_JUMP, IF_SEQ
    always_comb begin
        npc_d = npc_q;
        if (fcmd_i.flush)
            npc_d = fcmd_i.pc[19:1];
        else if (slots_done)
            npc_d = fcmd_i.target[19:1];
        else if (cut)
            npc_d = last_slot ? cut_tgt : loop_back ? ls_i[19:1] : seq_pc;
    end

    always_comb begin
        if (fcmd_i.flush)
            rem_d = fcmd_i.jump ? fcmd_i.slots : '0;
        else
            rem_d = rem - 3'(cut && rem != '0);
    end

    // IF_SET_LC: set_lc loads lcf and has no other effect.
    always_comb begin
        lcf_d = lcf_q;
        if (fcmd_i.flush || fcmd_i.jump || fcmd_i.set_lc)
            lcf_d = fcmd_i.lc;
        else if (cut && loop_back)
            lcf_d = lcf_q - 32'd1;
    end

    // ---------------------------------------------------------------------------
    // Fetch along the guessed path
    // ---------------------------------------------------------------------------
    logic             slot_ready_q, slot_ready_d; // The last slot is complete
    logic             fetched, fetch_used;
    entry_t           req;            // The requested block
    logic             req_loop;       // The path continues at ls after it
    logic [CNT_W-1:0] loops_ahead;    // Loop ends between npc and the requested block
    logic [19:1]      start_pc;

    // IF_LAT_JUMP: once the last slot is known to be complete, the first block of the
    // target is requested in the cycle that is expected to cut the slot. If the slot is not
    // cut in this cycle, the block is dropped. While D holds its packet, there is no point in
    // trying again (IF_REQ_IDLE). After a command that comes too late for this, the target is
    // requested in the cycle after the cut.
    assign req       = slot_ready_q ? entry_at(tgt_q) : fetch_q;
    assign pm_req_o  = go_q && (slot_ready_q ? !(held_q && nxt_vld_q) : !blk_vld[BLOCKS-1]);
    assign pm_addr_o = req.block[13:4]; // IF_PM_WRAP

    // IF_LAT_ZOL: a block that starts with the loop end is followed by the block of ls,
    // unless lcf will be 1 by then. Every loop end on the way there takes one off lcf. A
    // delay slot is no loop end (IF_ENV_SLOT), so the path goes straight on up to the target.
    //
    // IF_ZOL_NEW: when ls, le or lc changes, the blocks stay. In that cycle npc is at most three
    // blocks after the last issued packet, and the requested block is at most FQ_DEPTH blocks
    // after npc. IF_ENV_ZOL puts the old and the new le at least one block further away. So
    // nothing depends on the old values yet, and it is early enough to use lc out of lcf_q.
    always_comb begin
        loops_ahead = '0;
        if (!slot_ready_q) begin
            for (int unsigned i = 0; i < BLOCKS; i++)
                loops_ahead += CNT_W'(blk_loop[i]);
        end
    end
    assign req_loop = (slot_ready_q || rem_q == '0) && req.aligned && {req.block, 4'b0} == le_i
                   && lcf_q != 32'(loops_ahead) + 32'd1;

    assign fetched    = pm_req_o && pm_rdy_i;
    assign fetch_used = fetched && (slot_ready_q ? cut && last_slot : !restart);

    // IF_FLUSH, IF_JUMP: a restart drops every block that is there or on its way.
    always_comb begin
        restart  = 1'b1;
        start_pc = npc_q;
        if (fcmd_i.flush)
            start_pc = fcmd_i.pc[19:1];
        else if (slots_done)
            start_pc = fcmd_i.target[19:1];
        else if (cut && last_slot)
            start_pc = cut_tgt;
        else if (cut && loop_back && !blk_loop[0])
            start_pc = ls_i[19:1];
        else
            restart = guess_wrong;
    end

    always_comb begin
        fetch_d = fetch_q;
        if (fetch_used)
            fetch_d = req_loop ? entry_at(ls_i[19:1]) : '{block: req.block + 16'd1, aligned: 1'b1};
        else if (restart)
            fetch_d = entry_at(start_pc);
    end

    assign blk_vld_d = restart ? '0 : pop ? blk_vld >> 1 : blk_vld;

    // Any packet fits into two blocks, and into one if it starts at the first byte.
    assign slot_ready_d = rem_d == 3'd1 && (blk_vld_d[0] || fetch_used)
                       && (blk_vld_d[1] || (blk_vld_d[0] && fetch_used) || npc_d[3:1] == '0);

    // ---------------------------------------------------------------------------
    // Address after the last delay slot (IF_LINK, IF_LINK_FREE)
    // ---------------------------------------------------------------------------
    // No slot is a loop end (IF_ENV_SLOT), so the packet after a slot that is already cut
    // starts where the slot ends. Otherwise link_pc_o is undefined. link_known_q delays the
    // answer by one cycle, because link_valid_o is 0 in the cycle after jump.
    logic link_known;

    assign link_known = !fcmd_i.flush && (slots_done || (cut && last_slot));

    // ---------------------------------------------------------------------------
    // Registers
    // ---------------------------------------------------------------------------
    // IF_RST
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            go_q         <= 1'b0;
            rem_q        <= '0;
            slot_ready_q <= 1'b0;
            blk_vld_q    <= '0;
            rsp_vld_q    <= 1'b0;
            nxt_vld_q    <= 1'b0;
            d_vld_q      <= 1'b0;
            held_q       <= 1'b0;
            link_vld_q   <= 1'b0;
            link_known_q <= 1'b0;
        end else begin
            go_q         <= go_q || fcmd_i.flush;
            rem_q        <= rem_d;
            slot_ready_q <= slot_ready_d;
            blk_vld_q    <= blk_vld_d;
            rsp_vld_q    <= fetch_used;
            nxt_vld_q    <= cut || (nxt_vld_q && !d_free && !nxt_wrong && !fcmd_i.flush);
            // IF_FLUSH, IF_D_NEXT
            d_vld_q      <= !fcmd_i.flush && (d_free ? nxt_vld_q && !nxt_wrong : d_vld_q);
            held_q       <= !d_free;
            link_vld_q   <= !fcmd_i.flush && !fcmd_i.jump
                         && (link_vld_q || link_known_q || link_known);
            link_known_q <= fcmd_i.jump && link_known;
        end
    end

    // Data that is undefined while the valid bit that belongs to it is 0
    always_ff @(posedge clk) begin
        npc_q      <= npc_d;
        lcf_q      <= lcf_d;
        fetch_q    <= fetch_d;
        rsp_loop_q <= req_loop;
        blk_loop_q <= pop ? blk_loop >> 1 : blk_loop;
        if (fcmd_i.jump)
            tgt_q <= fcmd_i.target[19:1];
        if (cut)
            nxt_q <= '{pc: npc_q, len: cut_len, bits: cut_bits};
        if (d_free)
            d_q <= nxt_q;
        if (link_known)
            link_pc_q <= !slots_done ? seq_pc : nxt_wrong && nxt_vld_q ? nxt_q.pc : npc_q;
    end

    for (genvar i = 0; i < BLOCKS - 1; i++) begin : gen_blk_data
        always_ff @(posedge clk)
            blk_data_q[i] <= pop ? blk_data[i+1] : blk_data[i];
    end
    always_ff @(posedge clk)
        blk_data_q[BLOCKS-1] <= blk_data[BLOCKS-1];

    assign d_pkt_o      = '{valid: d_vld_q, pc: {d_q.pc, 1'b0}, len: d_q.len, bits: d_q.bits};
    assign link_valid_o = link_vld_q;
    assign link_pc_o    = {link_pc_q, 1'b0};

    // Bit 0 of pc, target and ls is not used (IF_ALIGN_ANY), and pm_rvalid_i repeats what
    // the record of the request already says.
    logic unused_inputs;
    assign unused_inputs = ^{fcmd_i.pc[0], fcmd_i.target[0], ls_i[0], pm_rvalid_i};
endmodule
