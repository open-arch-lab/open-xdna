// Unpacking and decompression for the ldb slot: vldb.unpack, vunpack, vldb.compr and
// vldb.sparse. The behavior is specified in docs/spec/ct/ct_dcmp.md and
// docs/spec/ct/pipeline.md. Rule names from these documents mark the code that
// implements them.
//
// A line is the 32 bytes of one refill, a word is 4 bytes. Positions in the stream are
// kept as a line and a word, and the ring holds ten lines. Every packet carries W(Y),
// the line at which the next refill stood before its own, through the pipeline.
//   E1 to E5: the oldest reset, peek or pop that is still open is processed. Its mask
//             comes from the ring or from the loads in E6 and E7. The mask and what
//             follows from it then travel with the packet.
//   E6:       write dp, read the data of the record, expand it.
//   E7:       write the registers, store the loaded line in the ring.
module ct_dcmp import ct_pkg::*; #(
    parameter int TIER2 = 1
) (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_t2_t t2_i,
    input logic [19:0] addr_i,
    input logic [255:0] raw_b6_i,
    input logic [255:0] raw_b_i,
    input logic [255:0] ru_i,
    input logic unpack_sign_i,
    input logic [19:0] dp_i,
    output logic skip_o,
    output logic stall_o,
    output ct_t2flag_t flag_o,
    output ct_swr_t dp_wr_o,
    output ct_vwr_t vwr_b_o,
    output ct_qhwr_t qwr_o
);
    if (TIER2 != 0 && TIER2 != 1) begin : gen_invalid_tier2
        $fatal(1, "TIER2 must be one of 0, 1");
    end

    if (TIER2 == 0) begin : gen_off
        // DCMP_OFF
        assign skip_o  = 1'b0;
        assign stall_o = 1'b0;
        assign flag_o  = '0;
        assign dp_wr_o = '0;
        assign vwr_b_o = '0;
        assign qwr_o   = '0;

        logic unused_inputs;
        assign unused_inputs = ^{clk, rst_n, pipe_i, t2_i, addr_i, raw_b6_i, raw_b_i, ru_i,
                                 unpack_sign_i, dp_i};
    end else begin : gen_dcmp
        localparam int unsigned RING_LINES = 10;
        localparam int unsigned LINE_WORDS = 8;

        // The place of a line in the ring, one-hot: bit (position mod 320) / 32
        typedef logic [RING_LINES-1:0] place_t;

        // A line of the stream. Differences use the count, which is long enough to order
        // any two lines in use.
        typedef struct packed {
            logic [4:0] cnt;
            place_t     place;
        } line_t;

        // What a packet takes along from E1 or from its processing
        typedef struct packed {
            logic [63:0] info;       // mask of a peek or pop, pointer of a reset
            logic [5:0]  ones3;      // ones in the mask plus 3, modulo 64
            place_t      data_place; // ring position of the first byte after the mask
            logic [2:0]  data_word;
        } rec_t;

        function automatic place_t place_add(input place_t from, input logic [1:0] n);
            logic [2*RING_LINES-1:0] turned;
            turned = (2*RING_LINES)'(from) << n;
            return turned[RING_LINES-1:0] | turned[2*RING_LINES-1:RING_LINES];
        endfunction

        function automatic line_t line_add(input line_t from, input logic [1:0] n);
            return '{cnt: from.cnt + 5'(n), place: place_add(from.place, n)};
        endfunction

        // The ones of a byte, counted in unary first because that is faster than adders.
        function automatic logic [6:0] ones_in_byte(input logic [7:0] bits);
            logic [1:0][4:0] half;  // half[h][n]: at least n ones in this half
            logic [9:0]      least; // least[n]: at least n ones in the byte
            least = '0;
            for (int unsigned h = 0; h < 2; h++)
                for (int unsigned n = 0; n < 5; n++)
                    half[h][n] = 3'($countones(bits[4*h +: 4])) >= 3'(n);
            for (int unsigned a = 0; a < 5; a++)
                for (int unsigned b = 0; b < 5; b++)
                    least[a+b] |= half[0][a] && half[1][b];
            ones_in_byte = '0;
            for (int unsigned n = 1; n < 9; n++)
                ones_in_byte |= {7{least[n] && !least[n+1]}} & 7'(n);
        endfunction

        // offset plus the ones of a mask, modulo 128, with carry-save adders
        function automatic logic [6:0] add_ones(input logic [6:0] offset, input logic [63:0] bits);
            logic [8:0][6:0] term, next;
            term[8] = offset;
            for (int unsigned i = 0; i < 8; i++)
                term[i] = ones_in_byte(bits[8*i +: 8]);
            for (int unsigned n = 9; n > 2; n -= n / 3) begin
                next = '0;
                for (int unsigned g = 0; g < n / 3; g++) begin
                    next[2*g]   = term[3*g] ^ term[3*g+1] ^ term[3*g+2];
                    next[2*g+1] = ((term[3*g] & term[3*g+1]) | (term[3*g] & term[3*g+2])
                        | (term[3*g+1] & term[3*g+2])) << 1;
                end
                for (int unsigned i = 0; i < n % 3; i++)
                    next[2*(n/3)+i] = term[3*(n/3)+i];
                term = next;
            end
            return term[0] + term[1];
        endfunction

        // ---------------------------------------------------------------------------
        // State
        // ---------------------------------------------------------------------------
        // Instruction in each stage. An empty packet has none of these bits.
        logic [7:1] unpack_q;
        logic [6:1] reset_q;
        logic       fill_q;        // E1 only, a fill has nothing left to do afterwards
        logic [7:1] read_q;        // peek or pop
        logic [6:1] pop_q;
        logic [7:1][1:0] smode_q;  // 0 for a compressed stream, else the sparse element size
        logic [7:1][6:0] field_q;  // ldb[7:1]: destination and the variant of an unpack

        line_t [7:2] line_q;       // W(Y)
        logic  [7:2] refill_q;     // The packet loads the line W(Y)
        logic  [5:2] open_q;       // reset, peek or pop that has not been processed
        logic        fresh_q;      // First cycle of the packet in E6
        rec_t  [6:2] rec_q;
        logic  [5:2] uf_q;

        line_t      w_q;           // W
        line_t      r_base_q;      // R is r_ofs_q words after the start of this line.
        logic [4:0] r_ofs_q;

        // Comparisons for skip_o and stall_o. Bit n holds if R is in line n after r_base_q.
        logic [3:0]      full_q;    // W - R > 288
        logic [1:0][3:0] missing_q; // DCMP_STALL_MASK, [1] if R is in the last word of a line

        logic [RING_LINES-1:0][LINE_WORDS-1:0][31:0] ring_q;
        logic [63:0]  mask_e7_q;
        logic [255:0] data_e7_q;

        logic [7:1] sparse;
        for (genvar k = 1; k <= 7; k++) begin : gen_sparse
            assign sparse[k] = smode_q[k] != 2'b00;
        end

        // ---------------------------------------------------------------------------
        // D: decode
        // ---------------------------------------------------------------------------
        // DCMP_DECODE. ldb_v leaves only the four encodings of this slot that belong to
        // tier2: bit 0 is set in vldb.4x only, bit 7 then selects vldb.unpack, and bit 8
        // separates the streams from vunpack.
        logic       d_valid, d_stream;
        logic [1:0] d_op;

        assign d_valid  = pipe_i.iss && t2_i.ldb_v && !t2_i.ldb[0]; // PIPE_CTL
        assign d_stream = d_valid && t2_i.ldb[8:7] == 2'b10;
        assign d_op     = t2_i.ldb[12:11];

        // ---------------------------------------------------------------------------
        // E1: refill
        // ---------------------------------------------------------------------------
        logic refill;

        // The position after a record may be up to three lines after the one the record began
        // in. These lines are resolved here, at the start of the next cycle, and the
        // comparisons for skip_o and stall_o are registered for each of them.
        line_t      r_line;
        logic [2:0] r_word;
        assign r_line = line_add(r_base_q, r_ofs_q[4:3]);
        assign r_word = r_ofs_q[2:0];

        // DCMP_SKIP
        assign skip_o = (fill_q || read_q[1]) && full_q[r_ofs_q[4:3]]
            && (open_q & reset_q[5:2]) == '0;

        // DCMP_REFILL
        assign refill = reset_q[1] || ((fill_q || read_q[1]) && !skip_o);

        // DCMP_STALL_MASK
        logic stall_mask;
        assign stall_mask = missing_q[r_word == 3'd7][r_ofs_q[4:3]];

        // DCMP_STALL_ROOM, PIPE_STALL_PATH
        assign stall_o = stall_mask || (skip_o && (open_q & pop_q[5:2]) != '0);

        // ---------------------------------------------------------------------------
        // E1 to E5: select the instruction to process
        // ---------------------------------------------------------------------------
        logic  [5:1] open, turn, left;
        line_t [5:1] line;
        logic        y_reset, y_pop, y_sparse;
        line_t       y_line;
        logic  [2:0] y_ofs;
        logic  [7:0] room, here;
        logic        complete, arrived, ready;

        assign open = {open_q, reset_q[1] || read_q[1]};
        assign line = {line_q[5:2], w_q};

        // DCMP_ORDER: the oldest one, and at most one per cycle
        always_comb begin
            turn   = '0;
            y_line = '0;
            y_ofs  = '0;
            for (int unsigned k = 1; k <= 5; k++) begin
                turn[k] = open[k] && (open >> k) == '0;
                y_line |= {$bits(line_t){turn[k]}} & line[k];
                y_ofs  |= {3{turn[k]}} & (k == 1 ? addr_i[4:2] : rec_q[k].info[4:2]);
            end
        end
        assign y_reset  = (turn & reset_q[5:1]) != '0;
        assign y_pop    = (turn & pop_q[5:1]) != '0;
        assign y_sparse = (turn & sparse[5:1]) != '0;

        // Words from R to the start of a line. The result is signed.
        function automatic logic [7:0] words_to(
            input logic [4:0] cnt, input logic [4:0] from, input logic [2:0] word
        );
            return {cnt - from, 3'b000} - 8'(word);
        endfunction

        function automatic logic holds_mask(input logic [7:0] words, input logic is_sparse);
            return !words[7] && words >= (is_sparse ? 8'd2 : 8'd1);
        endfunction

        // L(Y), in words
        assign room     = words_to(y_line.cnt, r_line.cnt, r_word);
        assign complete = holds_mask(room, y_sparse);

        // DCMP_ARRIVE: the same for the lines that have arrived. They end at W of the packet
        // in E5, or of the one in E6 in its first cycle. Both are older than Y or Y itself.
        assign here    = words_to(fresh_q ? line_q[6].cnt : line_q[5].cnt, r_line.cnt, r_word);
        assign arrived = holds_mask(here, y_sparse);

        // DCMP_ORDER: conditions 1 to 3. In E1 step is needed as well.
        assign ready = y_reset || !complete || arrived;
        assign left  = open & ~(turn & {5{ready}});

        // ---------------------------------------------------------------------------
        // E1 to E5: read the mask and find the length
        // ---------------------------------------------------------------------------
        place_t                      r_place_next;
        logic [LINE_WORDS-1:0][31:0] mask_col;
        logic [1:0][31:0]            mask;

        // A column holds the words with the same number in all lines. Those below the first
        // word of the mask belong to the next line.
        assign r_place_next = place_add(r_line.place, 2'd1);
        for (genvar j = 0; j < LINE_WORDS; j++) begin : gen_mask_col
            place_t place;
            assign place = j < 32'(r_word) ? r_place_next : r_line.place;
            always_comb begin
                mask_col[j] = '0;
                for (int unsigned l = 0; l < RING_LINES; l++)
                    mask_col[j] |= {32{place[l]}} & ring_q[l][j];
            end
        end

        // The lines in E6 and E7 are not in the ring yet. The line that they will replace is
        // never needed any more, because the refill had to find room for its bytes. The loads
        // come late, so the words are selected before anything is counted.
        for (genvar m = 0; m < 2; m++) begin : gen_mask
            logic                  needed, in_e6, in_e7;
            logic [3:0]            word;
            place_t                place;
            logic [LINE_WORDS-1:0] sel, sel_e6, sel_e7;

            assign needed = m == 0 || y_sparse;
            assign word   = 4'(r_word) + 4'(m);
            assign place  = word[3] ? r_place_next : r_line.place;
            assign in_e6  = refill_q[6] && line_q[6].place == place;
            assign in_e7  = refill_q[7] && line_q[7].place == place;
            assign sel    = LINE_WORDS'(needed) << word[2:0];
            assign sel_e6 = sel & {LINE_WORDS{in_e6}};
            assign sel_e7 = sel & {LINE_WORDS{in_e7}};
            always_comb begin
                mask[m] = {32{needed && !in_e6 && !in_e7}} & mask_col[word[2:0]];
                for (int unsigned j = 0; j < LINE_WORDS; j++) begin
                    mask[m] |= {32{sel_e6[j]}} & raw_b6_i[32*j +: 32];
                    mask[m] |= {32{sel_e7[j]}} & raw_b_i[32*j +: 32];
                end
            end
        end

        // The record has ((4 or 8) + ones3) & ~3 bytes. A sparse mask with more than 60 ones
        // counts 64 less, which is ones3 modulo 64. A compressed mask has at most 32 ones.
        // data_ofs and next_ofs count bytes from the start of the line that R is in. ones3 is
        // included in the sum of next_ofs, because the loads leave no time for two adders.
        logic [3:0] data_word;
        logic [6:0] data_ofs, next_ofs, ones3;
        logic [4:0] next_word;
        assign data_word = 4'(r_word) + (y_sparse ? 4'd2 : 4'd1);
        assign data_ofs  = {1'b0, data_word, 2'b00};
        assign ones3     = add_ones(7'd3, mask);
        assign next_ofs  = add_ones(data_ofs + 7'd3, mask);
        assign next_word = 5'(next_ofs >> 2) - {ones3[6], 4'b0000};

        // ---------------------------------------------------------------------------
        // E1 to E5: move the read position
        // ---------------------------------------------------------------------------
        line_t           r_base_d;
        logic [4:0]      r_ofs_d;
        logic [3:0]      full_hold, full_step;
        logic [1:0][3:0] missing_d;

        // DCMP_POS: the new position counts from the start of r_base_d. A pop without a
        // complete mask has length 0. This keeps W - R in its range, so that the argument of
        // DCMP_LIVE also holds while the position is unknown.
        assign r_base_d = y_reset ? y_line : r_line;
        always_comb begin
            if (y_reset)
                r_ofs_d = {2'b00, y_ofs};
            else if (y_pop && arrived)
                r_ofs_d = next_word;
            else
                r_ofs_d = {2'b00, r_word};
        end

        // Without an open reset W - R is at most 320, and it is more than 288 exactly if R is
        // in the line whose place in the ring the next refill would take.
        // DCMP_STALL_MASK: older packets loaded all lines before W(Y). When a packet comes to
        // E5, only the line of the one before it is still missing. If the mask ends there, it
        // is complete. A mask of 8 bytes from the last word of a line ends in the next one.
        for (genvar n = 0; n < 4; n++) begin : gen_compare
            logic [4:0] cnt;
            assign cnt          = r_base_d.cnt + 5'(n);
            assign full_hold[n] = cnt + 5'(RING_LINES) == w_q.cnt;
            assign full_step[n] = cnt + 5'(RING_LINES) == w_q.cnt + 5'(refill);
            for (genvar last = 0; last < 2; last++) begin : gen_missing
                assign missing_d[last][n] = pipe_i.step && left[4] && read_q[4] && refill_q[5]
                    && cnt + 5'(last == 1 && sparse[4]) == line_q[5].cnt;
            end
        end

        // ---------------------------------------------------------------------------
        // E1 to E5: results of the processing
        // ---------------------------------------------------------------------------
        logic       y_uf;
        logic [2:0] uf_limit;
        logic       exceeds;
        rec_t       y_rec;
        rec_t [5:1] rec;
        logic [5:1] uf;

        // DCMP_UF. A compressed record is incomplete if 4 + c is more than the room. This is
        // c - 4 * (room - 1) - 1 >= 0 and only possible for a room of up to 8 words.
        assign uf_limit = room[2:0] - 3'd1;
        assign exceeds  = 7'(add_ones(~{2'b00, uf_limit, 2'b00}, {32'b0, mask[0]})) < 7'd64;
        assign y_uf     = !complete || (y_sparse ? room <= 8'd16 : room <= 8'd8 && exceeds);

        assign y_rec = '{info:       mask,
                         ones3:      ones3[5:0],
                         data_place: data_word[3] ? r_place_next : r_line.place,
                         data_word:  data_word[2:0]};

        // Until a peek or pop is ready, its record may take any value.
        for (genvar k = 1; k <= 5; k++) begin : gen_rec
            logic is_y;
            assign is_y    = turn[k] && read_q[k];
            if (k == 1) begin : gen_first
                assign rec[k] = is_y ? y_rec : '{info: 64'(addr_i), default: '0};
                assign uf[k]  = y_uf;
            end else begin : gen_next
                assign rec[k] = is_y ? y_rec : rec_q[k];
                assign uf[k]  = is_y ? y_uf : uf_q[k];
            end
        end

        // ---------------------------------------------------------------------------
        // E6: expansion
        // ---------------------------------------------------------------------------
        logic [LINE_WORDS-1:0][31:0] data_col;
        logic [31:0][7:0]            stream;
        place_t                      data_place_next;
        logic [15:0]                 over_1;
        logic [7:0]                  over_2;
        logic [15:0][1:0]            slots_1;
        logic [7:0][1:0][1:0]        slots_2;
        logic [31:0]                 taken;
        logic [31:0][7:0]            expanded;

        // The 32 bytes after the mask. All of them that belong to the record were loaded by
        // older packets, which are in E7 or gone.
        assign data_place_next = place_add(rec_q[6].data_place, 2'd1);
        for (genvar j = 0; j < LINE_WORDS; j++) begin : gen_data_col
            place_t      place;
            logic        in_e7;
            logic [31:0] stored;

            assign place = j < 32'(rec_q[6].data_word) ? data_place_next : rec_q[6].data_place;
            assign in_e7 = refill_q[7] && line_q[7].place == place;
            always_comb begin
                stored = '0;
                for (int unsigned l = 0; l < RING_LINES; l++)
                    stored |= {32{place[l]}} & ring_q[l][j];
            end
            assign data_col[j]      = in_e7 ? raw_b_i[32*j +: 32] : stored;
            assign stream[4*j +: 4] = data_col[3'(j) + rec_q[6].data_word];
        end

        // DCMP_SPARSE, DCMP_OF: a group of four elements gives two slots. Each element has one
        // bit per byte of a slot, two at most. Returns {over, slot 1, slot 0}.
        function automatic logic [4:0] pick(input logic [3:0][1:0] elem);
            logic [3:0]      sel;
            logic [1:0][1:0] slot;
            logic            over;
            for (int unsigned i = 0; i < 4; i++)
                sel[i] = elem[i] != '0;
            over = (sel[0] && sel[1] && (sel[2] || sel[3]))
                || (sel[2] && sel[3] && (sel[0] || sel[1]));
            // A single element goes to the slot of its half of the group.
            slot[0] = sel[0] ? elem[0] : sel[1] ? elem[1] : sel[3] ? elem[2] : '0;
            slot[1] = sel[3] ? elem[3] : sel[2] ? elem[2] : sel[0] ? elem[1] : '0;
            return {over, over ? 4'b0 : slot};
        endfunction

        // The bytes of a sparse result are taken from the stream in ascending order, so a
        // mask with one bit per result byte turns it into a compressed record.
        for (genvar g = 0; g < 16; g++) begin : gen_group_1
            logic [3:0] m;
            logic [1:0] unused;
            assign m = rec_q[6].info[4*g +: 4];
            assign {over_1[g], unused[1], slots_1[g][1], unused[0], slots_1[g][0]} =
                pick({1'b0, m[3], 1'b0, m[2], 1'b0, m[1], 1'b0, m[0]});
        end
        for (genvar g = 0; g < 8; g++) begin : gen_group_2
            assign {over_2[g], slots_2[g]} = pick(rec_q[6].info[8*g +: 8]);
        end

        always_comb begin
            case (smode_q[6])
                2'b00:   taken = rec_q[6].info[31:0];
                2'b11:   taken = slots_2;
                default: taken = slots_1;
            endcase
        end

        // DCMP_COMPR: byte i takes the byte whose number is the count of the ones below i.
        for (genvar i = 0; i < 32; i++) begin : gen_expand
            logic [4:0] num;
            assign num         = 5'($countones(taken & ~(32'hFFFF_FFFF << i)));
            assign expanded[i] = taken[i] ? stream[num] : 8'b0;
        end

        // ---------------------------------------------------------------------------
        // E7: unpacking
        // ---------------------------------------------------------------------------
        logic [255:0] packed_src;
        logic         extend;
        logic [511:0] unpacked_4, unpacked_8;

        // DCMP_UNPACK. field is ldb[7:1]: [6] is 1 for a load, [1] is sgn and [0] is sz.
        assign packed_src = field_q[7][6] ? raw_b_i : ru_i;
        assign extend     = field_q[7][1] || unpack_sign_i;
        for (genvar i = 0; i < 64; i++) begin : gen_unpack_4
            assign unpacked_4[8*i +: 8] = {{4{extend && packed_src[4*i+3]}}, packed_src[4*i +: 4]};
        end
        for (genvar i = 0; i < 32; i++) begin : gen_unpack_8
            assign unpacked_8[16*i +: 16] = {{8{extend && packed_src[8*i+7]}},
                                             packed_src[8*i +: 8]};
        end

        // ---------------------------------------------------------------------------
        // Registers
        // ---------------------------------------------------------------------------
        // PIPE_RST, DCMP_RST
        always_ff @(posedge clk) begin
            if (!rst_n) begin
                unpack_q  <= '0;
                reset_q   <= '0;
                fill_q    <= 1'b0;
                read_q    <= '0;
                pop_q     <= '0;
                line_q    <= '0;
                refill_q  <= '0;
                open_q    <= '0;
                fresh_q   <= 1'b0;
                w_q       <= '{cnt: '0, place: place_t'(1)};
                r_base_q  <= '{cnt: '0, place: place_t'(1)};
                r_ofs_q   <= '0;
                full_q    <= '0;
                missing_q <= '0;
            end else begin
                // PIPE_STEP, PIPE_EMPTY
                if (pipe_i.step) begin
                    unpack_q  <= {unpack_q[6:1], d_valid && !d_stream};
                    reset_q   <= {reset_q[5:1], d_stream && d_op == 2'b10};
                    fill_q    <= d_stream && d_op == 2'b00;
                    read_q    <= {read_q[6:1], d_stream && d_op[0]};
                    pop_q     <= {pop_q[5:1], d_stream && d_op == 2'b01};
                    line_q    <= {line_q[6:2], w_q};
                    refill_q  <= {refill_q[6:2], refill};
                    open_q    <= left[4:1];
                    w_q       <= line_add(w_q, 2'(refill));
                end else begin
                    open_q    <= left[5:2];
                end
                fresh_q   <= pipe_i.step;
                missing_q <= missing_d;

                // DCMP_ORDER: a packet in E1 is processed only in a step.
                if (pipe_i.step || !turn[1]) begin
                    r_base_q  <= r_base_d;
                    r_ofs_q   <= r_ofs_d;
                    full_q    <= pipe_i.step ? full_step : full_hold;
                end
            end
        end

        // Data. It has no effect without the bits above and needs no reset.
        always_ff @(posedge clk) begin
            if (pipe_i.step) begin
                smode_q   <= {smode_q[6:1], t2_i.ldb[10:9]};
                field_q   <= {field_q[6:1], t2_i.ldb[7:1]};
                rec_q     <= rec;
                uf_q      <= uf[4:1];
                mask_e7_q <= rec_q[6].info;
                data_e7_q <= expanded;
            end else begin
                rec_q[5:2] <= rec[5:2];
                uf_q       <= uf[5:2];
            end
        end

        // A line enters the ring when it leaves E7. Until then the bypasses provide it, and
        // the bytes that it replaces stay available to older packets.
        for (genvar l = 0; l < RING_LINES; l++) begin : gen_ring
            always_ff @(posedge clk) begin
                if (pipe_i.step && refill_q[7] && line_q[7].place[l])
                    ring_q[l] <= raw_b_i;
            end
        end

        // ---------------------------------------------------------------------------
        // Outputs. The enables do not depend on step (DCMP_WR).
        // ---------------------------------------------------------------------------
        // DCMP_UF, DCMP_OF
        always_comb begin
            flag_o           = '0;
            flag_o.compr_uf  = read_q[5] && uf[5];
            flag_o.sparse_of = read_q[6] && sparse[6]
                && (smode_q[6] == 2'b11 ? over_2 != '0 : over_1 != '0);
        end

        // DCMP_DP
        logic [19:0] dp_next;
        assign dp_next = (dp_i + 20'(rec_q[6].ones3) + (sparse[6] ? 20'd8 : 20'd4)) & ~20'd3;
        assign dp_wr_o = '{we:   reset_q[6] || pop_q[6],
                           dst:  '{cls: CT_RC_SPC, idx: 5'd2},
                           data: {12'b0, reset_q[6] ? rec_q[6].info[19:0] : dp_next},
                           stg:  4'd6};

        // DCMP_UNPACK, DCMP_COMPR, DCMP_SPARSE, DCMP_WR. An x is in ldb[6:3]. A w is in
        // ldb[6:2], where the last bit selects the upper half. A qw is in ldb[4:2], where the
        // last bit selects the lower half.
        always_comb begin
            vwr_b_o          = '0;
            vwr_b_o.we       = unpack_q[7] || read_q[7];
            vwr_b_o.stg      = 4'd7;
            vwr_b_o.sel.file = CT_VF_X;
            if (unpack_q[7]) begin
                vwr_b_o.sel.idx     = field_q[7][5:2];
                vwr_b_o.sel.mask    = 4'b0011;
                vwr_b_o.data[511:0] = field_q[7][0] ? unpacked_8 : unpacked_4;
            end else begin
                vwr_b_o.sel.idx     = sparse[7] ? {2'b00, field_q[7][3:2]} : field_q[7][5:2];
                vwr_b_o.sel.mask    = (field_q[7][1] ^ sparse[7]) ? 4'b0010 : 4'b0001;
                vwr_b_o.data[255:0] = data_e7_q;
            end
        end

        // DCMP_SPARSE
        assign qwr_o = '{we:   read_q[7] && sparse[7],
                         idx:  field_q[7][3:2],
                         hi:   !field_q[7][1],
                         data: mask_e7_q};

        // The other slots, the pointer number and the sequence number have no use here.
        logic unused_inputs;
        assign unused_inputs = ^{pipe_i.seq, t2_i.lda_v, t2_i.st_v, t2_i.mv_v, t2_i.vec_v,
                                 t2_i.lda, t2_i.st, t2_i.mv, t2_i.vec, t2_i.ldb[15:13]};
    end
endmodule
