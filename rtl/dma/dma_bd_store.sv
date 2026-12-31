// Storage of all buffer descriptors, shared by the DMA channels, with the iteration
// counter and the start address of every load. The behavior is specified in
// docs/spec/dma/dma_bd_store.md. Rule names from that document mark the code that
// implements them.
//
// The channels and the configuration read share one read port that delivers a whole BD.
// Everything that a load returns, including the start address, is computed in the cycle
// of the grant, so bd_o comes straight from registers.
module dma_bd_store import dma_pkg::*, dma_bd_store_pkg::*; #(
    parameter int NUM_CH = 4,
    parameter int N_BD = 16
) (
    input logic clk,
    input logic rst_n,
    input logic [NUM_CH-1:0] req_i,
    input logic [NUM_CH-1:0][3:0] id_i,
    output logic [NUM_CH-1:0] gnt_o,
    output logic [NUM_CH-1:0] valid_o,
    output dma_bd_t bd_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o
);
    if (NUM_CH != 4) begin : gen_invalid_num_ch
        $fatal(1, "NUM_CH must be one of 4");
    end
    if (N_BD != 16) begin : gen_invalid_n_bd
        $fatal(1, "N_BD must be one of 16");
    end

    localparam int unsigned NUM_WORDS = 6;
    localparam int unsigned ID_W = $clog2(N_BD);
    // Requesters 0 to NUM_CH - 1 are the channels. The configuration read is the last.
    localparam int unsigned NUM_REQUESTERS = NUM_CH + 1;
    localparam int unsigned CFG = NUM_CH;

    typedef logic [NUM_WORDS-1:0][31:0] bd_words_t;

    function automatic logic [31:0] bits(input int unsigned msb, input int unsigned lsb);
        return (32'hFFFF_FFFF >> (31 - msb)) & (32'hFFFF_FFFF << lsb);
    endfunction

    // The bits of each word that belong to a field
    localparam bd_words_t FIELD_BITS = {
        // Word 5
        bits(DMA_BDN_5_TLAST_SUPPRESS_MSB, DMA_BDN_5_TLAST_SUPPRESS_LSB)
            | bits(DMA_BDN_5_NEXT_BD_MSB, DMA_BDN_5_NEXT_BD_LSB)
            | bits(DMA_BDN_5_USE_NEXT_BD_MSB, DMA_BDN_5_USE_NEXT_BD_LSB)
            | bits(DMA_BDN_5_VALID_BD_MSB, DMA_BDN_5_VALID_BD_LSB)
            | bits(DMA_BDN_5_LOCK_REL_VALUE_MSB, DMA_BDN_5_LOCK_REL_VALUE_LSB)
            | bits(DMA_BDN_5_LOCK_REL_ID_MSB, DMA_BDN_5_LOCK_REL_ID_LSB)
            | bits(DMA_BDN_5_LOCK_ACQ_ENABLE_MSB, DMA_BDN_5_LOCK_ACQ_ENABLE_LSB)
            | bits(DMA_BDN_5_LOCK_ACQ_VALUE_MSB, DMA_BDN_5_LOCK_ACQ_VALUE_LSB)
            | bits(DMA_BDN_5_LOCK_ACQ_ID_MSB, DMA_BDN_5_LOCK_ACQ_ID_LSB),
        // Word 4
        bits(DMA_BDN_4_ITERATION_CURRENT_MSB, DMA_BDN_4_ITERATION_CURRENT_LSB)
            | bits(DMA_BDN_4_ITERATION_WRAP_MSB, DMA_BDN_4_ITERATION_WRAP_LSB)
            | bits(DMA_BDN_4_ITERATION_STEPSIZE_MSB, DMA_BDN_4_ITERATION_STEPSIZE_LSB),
        // Word 3
        bits(DMA_BDN_3_D1_WRAP_MSB, DMA_BDN_3_D1_WRAP_LSB)
            | bits(DMA_BDN_3_D0_WRAP_MSB, DMA_BDN_3_D0_WRAP_LSB)
            | bits(DMA_BDN_3_D2_STEPSIZE_MSB, DMA_BDN_3_D2_STEPSIZE_LSB),
        // Word 2
        bits(DMA_BDN_2_D1_STEPSIZE_MSB, DMA_BDN_2_D1_STEPSIZE_LSB)
            | bits(DMA_BDN_2_D0_STEPSIZE_MSB, DMA_BDN_2_D0_STEPSIZE_LSB),
        // Word 1
        bits(DMA_BDN_1_ENABLE_COMPRESSION_MSB, DMA_BDN_1_ENABLE_COMPRESSION_LSB)
            | bits(DMA_BDN_1_ENABLE_PACKET_MSB, DMA_BDN_1_ENABLE_PACKET_LSB)
            | bits(DMA_BDN_1_OUT_OF_ORDER_BD_ID_MSB, DMA_BDN_1_OUT_OF_ORDER_BD_ID_LSB)
            | bits(DMA_BDN_1_PACKET_ID_MSB, DMA_BDN_1_PACKET_ID_LSB)
            | bits(DMA_BDN_1_PACKET_TYPE_MSB, DMA_BDN_1_PACKET_TYPE_LSB),
        // Word 0
        bits(DMA_BDN_0_BASE_ADDRESS_MSB, DMA_BDN_0_BASE_ADDRESS_LSB)
            | bits(DMA_BDN_0_BUFFER_LENGTH_MSB, DMA_BDN_0_BUFFER_LENGTH_LSB)
    };

    // State of the specification. cur[n] is the field iteration_current of word 4.
    bd_words_t [N_BD-1:0] bd_q, bd_d;

    // Output registers
    logic [NUM_CH-1:0] valid_q;
    dma_bd_t           load_q, load_d;
    logic              cfg_ack_q, cfg_ack_d;
    logic [31:0]       cfg_rdata_q, cfg_rdata_d;

    // ---------------------------------------------------------------------------
    // Configuration port decode
    // ---------------------------------------------------------------------------
    logic            cfg_active, cfg_rd, cfg_wr;
    logic [ID_W-1:0] cfg_id;
    logic [2:0]      cfg_word;
    logic            cfg_word_exists;

    // CFG_ONCE: the request seen during the acknowledge belongs to the finished access.
    // A read that lost the arbitration needs no state of its own. The master holds it
    // (CFG_ENV_HOLD), so it requests again in the next cycle.
    assign cfg_active = cfg_req_i && !cfg_ack_q;
    assign cfg_rd     = cfg_active && !cfg_we_i;
    assign cfg_wr     = cfg_active && cfg_we_i;

    // CFG_RAZ_WI: words 6 and 7 of a BD do not exist.
    assign cfg_id          = cfg_addr_i[5+:ID_W];
    assign cfg_word        = cfg_addr_i[4:2];
    assign cfg_word_exists = cfg_word < 3'(NUM_WORDS);

    // ---------------------------------------------------------------------------
    // Arbitration for the read port
    // ---------------------------------------------------------------------------
    logic [NUM_REQUESTERS-1:0] winner;
    logic                      any_req;
    logic [4:0]                unused_idx;
    logic                      load;
    logic [ID_W-1:0]           rd_id;
    bd_words_t                 rd_bd;

    // BDST_ARB: every selection is used, so the rotation always moves past the winner.
    oxd_rr_arb #(.N(NUM_REQUESTERS)) u_arb (
        .clk   (clk),
        .rst_n (rst_n),
        .req_i ({cfg_rd, req_i}),
        .adv_i (any_req),
        .any_o (any_req),
        .gnt_o (winner),
        .idx_o (unused_idx)
    );

    // BDST_RST: no channel is granted in a reset cycle. The registers below load their
    // reset values then, so they may use the selection as it is.
    assign gnt_o = winner[NUM_CH-1:0] & {NUM_CH{rst_n}};
    assign load  = winner[NUM_CH-1:0] != '0;

    // One-hot selection by the winner
    always_comb begin
        rd_id = {ID_W{winner[CFG]}} & cfg_id;
        for (int unsigned c = 0; c < NUM_CH; c++)
            rd_id |= {ID_W{winner[c]}} & ID_W'(id_i[c]);
    end

    assign rd_bd = bd_q[rd_id];

    // ---------------------------------------------------------------------------
    // Load
    // ---------------------------------------------------------------------------
    logic [13:0] base_address, buffer_length;
    logic [5:0]  cur, iteration_wrap, cur_next;
    logic [12:0] iteration_stepsize;
    logic        valid_bd;
    logic [13:0] iteration;

    assign base_address  = rd_bd[0][DMA_BDN_0_BASE_ADDRESS_MSB:DMA_BDN_0_BASE_ADDRESS_LSB];
    assign buffer_length = rd_bd[0][DMA_BDN_0_BUFFER_LENGTH_MSB:DMA_BDN_0_BUFFER_LENGTH_LSB];
    assign cur = rd_bd[4][DMA_BDN_4_ITERATION_CURRENT_MSB:DMA_BDN_4_ITERATION_CURRENT_LSB];
    assign iteration_wrap
        = rd_bd[4][DMA_BDN_4_ITERATION_WRAP_MSB:DMA_BDN_4_ITERATION_WRAP_LSB];
    assign iteration_stepsize
        = rd_bd[4][DMA_BDN_4_ITERATION_STEPSIZE_MSB:DMA_BDN_4_ITERATION_STEPSIZE_LSB];
    assign valid_bd = rd_bd[5][DMA_BDN_5_VALID_BD_LSB];

    // The iteration that the start address uses
    assign iteration = (iteration_wrap == '0) ? '0 : 14'(cur);

    // BDST_LOAD
    always_comb begin
        load_d.bad      = !valid_bd || buffer_length == '0;
        // BDST_ADDR: the step field holds the step minus 1, which leaves one more
        // iteration to add. All operands have 14 bits, so the sum wraps at 2^14.
        load_d.addr     = base_address + iteration * 14'(iteration_stepsize) + iteration;
        load_d.len      = buffer_length;
        load_d.s0       = rd_bd[2][DMA_BDN_2_D0_STEPSIZE_MSB:DMA_BDN_2_D0_STEPSIZE_LSB];
        load_d.s1       = rd_bd[2][DMA_BDN_2_D1_STEPSIZE_MSB:DMA_BDN_2_D1_STEPSIZE_LSB];
        load_d.s2       = rd_bd[3][DMA_BDN_3_D2_STEPSIZE_MSB:DMA_BDN_3_D2_STEPSIZE_LSB];
        load_d.w0       = rd_bd[3][DMA_BDN_3_D0_WRAP_MSB:DMA_BDN_3_D0_WRAP_LSB];
        load_d.w1       = rd_bd[3][DMA_BDN_3_D1_WRAP_MSB:DMA_BDN_3_D1_WRAP_LSB];
        load_d.pkt      = rd_bd[1][DMA_BDN_1_ENABLE_PACKET_LSB];
        load_d.ooo_id   = rd_bd[1][DMA_BDN_1_OUT_OF_ORDER_BD_ID_MSB
                                   :DMA_BDN_1_OUT_OF_ORDER_BD_ID_LSB];
        load_d.pkt_id   = rd_bd[1][DMA_BDN_1_PACKET_ID_MSB:DMA_BDN_1_PACKET_ID_LSB];
        load_d.pkt_type = rd_bd[1][DMA_BDN_1_PACKET_TYPE_MSB:DMA_BDN_1_PACKET_TYPE_LSB];
        load_d.no_tlast = rd_bd[5][DMA_BDN_5_TLAST_SUPPRESS_LSB];
        load_d.chain    = rd_bd[5][DMA_BDN_5_USE_NEXT_BD_LSB];
        load_d.next     = rd_bd[5][DMA_BDN_5_NEXT_BD_MSB:DMA_BDN_5_NEXT_BD_LSB];
        load_d.rel_val  = rd_bd[5][DMA_BDN_5_LOCK_REL_VALUE_MSB:DMA_BDN_5_LOCK_REL_VALUE_LSB];
        load_d.rel_id   = rd_bd[5][DMA_BDN_5_LOCK_REL_ID_MSB:DMA_BDN_5_LOCK_REL_ID_LSB];
        load_d.acq      = rd_bd[5][DMA_BDN_5_LOCK_ACQ_ENABLE_LSB];
        load_d.acq_val  = rd_bd[5][DMA_BDN_5_LOCK_ACQ_VALUE_MSB:DMA_BDN_5_LOCK_ACQ_VALUE_LSB];
        load_d.acq_id   = rd_bd[5][DMA_BDN_5_LOCK_ACQ_ID_MSB:DMA_BDN_5_LOCK_ACQ_ID_LSB];
    end

    // ---------------------------------------------------------------------------
    // Update of the BDs
    // ---------------------------------------------------------------------------
    assign cur_next = (iteration_wrap == '0 || cur == iteration_wrap) ? '0 : cur + 1'b1;

    // The reset row of BDST_ITER is in the registers. The write comes last, because it
    // wins over a load that advances the counter in the same word.
    always_comb begin
        bd_d = bd_q;
        // BDST_ITER
        if (load)
            bd_d[rd_id][4][DMA_BDN_4_ITERATION_CURRENT_MSB:DMA_BDN_4_ITERATION_CURRENT_LSB]
                = cur_next;
        // BDST_WRITE
        if (cfg_wr && cfg_word_exists)
            bd_d[cfg_id][cfg_word] = cfg_wdata_i;
    end

    // ---------------------------------------------------------------------------
    // Configuration response
    // ---------------------------------------------------------------------------
    // CFG_ACK, BDST_WRITE, BDST_READ
    assign cfg_ack_d = cfg_wr || winner[CFG];

    // CFG_RDATA, BDST_READ
    assign cfg_rdata_d = (winner[CFG] && cfg_word_exists) ? rd_bd[cfg_word] : '0;

    // BDST_RST: what was accepted before the first reset cycle is already in the output
    // registers when that cycle starts.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            bd_q        <= '0;
            valid_q     <= '0;
            load_q      <= '0;
            cfg_ack_q   <= 1'b0;
            cfg_rdata_q <= '0;
        end else begin
            // CFG_RAZ_WI: a bit that belongs to no field is the constant 0, not a register.
            bd_q        <= bd_d & {N_BD{FIELD_BITS}};
            valid_q     <= winner[NUM_CH-1:0]; // BDST_LOAD
            cfg_ack_q   <= cfg_ack_d;
            cfg_rdata_q <= cfg_rdata_d;
            if (load)
                load_q <= load_d;
        end
    end

    assign valid_o     = valid_q;
    assign bd_o        = load_q;
    assign cfg_ack_o   = cfg_ack_q;
    assign cfg_rdata_o = cfg_rdata_q;

    // CFG_ENV_ADDR: the address is within the range of this module and a multiple of 4.
    logic unused_inputs;
    assign unused_inputs = ^{cfg_addr_i[19:5+ID_W], cfg_addr_i[1:0]};
endmodule
