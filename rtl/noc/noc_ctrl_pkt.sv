// Control packet handler of the TileControl port, and the exit that its response
// packets share with the token packets of the DMA channels. The behavior is specified
// in docs/spec/noc/noc_ctrl_pkt.md. Rule names from that document mark the code that
// implements them.
//
// A single index walks through the data words in all phases: it is the word to store
// in DATA, the access in progress in ACC and the word to send in RESP. One read
// multiplexer therefore serves both the write data and the response.
module noc_ctrl_pkt import oxd_pkg::*, noc_ctrl_pkt_pkg::*; #(
    parameter int NUM_TOK = 4
) (
    input logic clk,
    input logic rst_n,
    input logic [6:0] col_i,
    input logic [4:0] row_i,
    input oxd_axis32_t in_i,
    output logic in_ready_o,
    input oxd_axis32_t [NUM_TOK-1:0] tok_i,
    output logic [NUM_TOK-1:0] tok_ready_o,
    output oxd_axis32_t out_o,
    input logic out_ready_i,
    output logic acc_req_o,
    output logic acc_we_o,
    output logic [19:0] acc_addr_o,
    output logic [31:0] acc_wdata_o,
    input logic acc_ack_i,
    input logic [31:0] acc_rdata_i,
    input logic acc_err_i,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic par_evt_o,
    output logic err_evt_o,
    output logic err_o
);
    if (NUM_TOK != 4) begin : gen_invalid_num_tok
        $fatal(1, "NUM_TOK must be one of 4");
    end

    // Source 0 of the exit is the response, source 1 + c is tok_i[c].
    localparam int unsigned NUM_SRC = 1 + NUM_TOK;

    // Bits of the status register
    localparam int unsigned ERR_W    = 4;
    localparam int unsigned ERR_HDR  = CONTROL_PACKET_HANDLER_STATUS_FIRST_HEADER_PARITY_LSB;
    localparam int unsigned ERR_CTL  = CONTROL_PACKET_HANDLER_STATUS_SECOND_HEADER_PARITY_LSB;
    localparam int unsigned ERR_SLV  = CONTROL_PACKET_HANDLER_STATUS_SLVERR_LSB;
    localparam int unsigned ERR_LAST = CONTROL_PACKET_HANDLER_STATUS_TLAST_ERROR_LSB;

    localparam logic [2:0] TYPE_OK   = 3'd0;
    localparam logic [2:0] TYPE_FAIL = 3'd7;

    typedef enum logic [1:0] {
        OP_WRITE      = 2'd0,
        OP_READ       = 2'd1,
        OP_WRITE_RESP = 2'd2,
        OP_RESERVED   = 2'd3
    } op_t;

    typedef enum logic [2:0] {HDR, CTL, DATA, DROP, ACC, RESP} st_t;

    function automatic logic needs_resp(input op_t op);
        return op == OP_READ || op == OP_WRITE_RESP;
    endfunction

    // State of the specification. addr_q leaves out the low two bits, which are 0 in
    // every packet that gets as far as an access. own_q is one-hot, and zero while the
    // busy bit of the specification is 0. n_q never has to count beyond the last word.
    st_t                st_q, st_d;
    op_t                op_q;
    logic [1:0]         nw_q;
    logic [19:2]        addr_q;
    logic [4:0]         rid_q;
    logic [1:0]         n_q, n_d;
    logic [3:0][31:0]   data_q;
    logic               fail_q, fail_d;
    logic [ERR_W-1:0]   err_q, err_d;
    logic [NUM_SRC-1:0] own_q, own_d;

    logic run_q;          // The previous cycle was not a reset cycle
    logic body_q, body_d; // The response header is sent, data[n_q] is the current word

    // Output registers
    logic             par_evt_q, err_evt_q;
    logic             cfg_ack_q;
    logic [ERR_W-1:0] cfg_rdata_q, cfg_rdata_d;

    // ---------------------------------------------------------------------------
    // Received word
    // ---------------------------------------------------------------------------
    logic        recv;
    logic        par_ok;
    op_t         ctl_op;
    logic [1:0]  ctl_nw;
    logic [19:0] ctl_addr;
    logic [2:0]  ctl_end;     // Word index of the last access within 16 bytes
    logic        ctl_illegal;

    // CPKT_READY
    assign in_ready_o = run_q && st_q != ACC && st_q != RESP;

    assign recv   = in_i.tvalid && in_ready_o;
    assign par_ok = ^in_i.tdata;

    assign ctl_op   = op_t'(in_i.tdata[23:22]);
    assign ctl_nw   = in_i.tdata[21:20];
    assign ctl_addr = in_i.tdata[19:0];
    assign ctl_end  = {1'b0, ctl_addr[3:2]} + {1'b0, ctl_nw};

    // CPKT_ILLEGAL
    assign ctl_illegal = ctl_op == OP_RESERVED || ctl_addr[1:0] != '0 || ctl_end > 3'd3;

    // ---------------------------------------------------------------------------
    // Phases
    // ---------------------------------------------------------------------------
    logic             discard;   // The word belongs to a packet that makes no access
    logic             ctl_we;
    logic             data_we;
    logic [ERR_W-1:0] err_set;
    logic             resp_last;
    logic             resp_taken;

    always_comb begin
        st_d    = st_q;
        n_d     = n_q;
        body_d  = body_q;
        fail_d  = fail_q;
        err_set = '0;
        discard = 1'b0;
        ctl_we  = 1'b0;
        data_we = 1'b0;

        case (st_q)
            // CPKT_RECV
            HDR: if (recv) begin
                if (!par_ok) begin
                    discard          = 1'b1;
                    err_set[ERR_HDR] = 1'b1;
                end else if (in_i.tlast) begin
                    discard           = 1'b1;
                    err_set[ERR_LAST] = 1'b1;
                end else begin
                    st_d = CTL;
                end
            end
            CTL: if (recv) begin
                ctl_we = 1'b1;
                if (!par_ok) begin
                    discard          = 1'b1;
                    err_set[ERR_CTL] = 1'b1;
                end else if (ctl_illegal) begin
                    discard          = 1'b1;
                    err_set[ERR_SLV] = 1'b1;
                    fail_d           = needs_resp(ctl_op);
                end else if (in_i.tlast != (ctl_op == OP_READ)) begin
                    // Only a read ends with its control header.
                    discard           = 1'b1;
                    err_set[ERR_LAST] = 1'b1;
                    fail_d            = needs_resp(ctl_op);
                end else begin
                    st_d = (ctl_op == OP_READ) ? ACC : DATA;
                end
            end
            DATA: if (recv) begin
                if (in_i.tlast != (n_q == nw_q)) begin
                    discard           = 1'b1;
                    err_set[ERR_LAST] = 1'b1;
                    fail_d            = needs_resp(op_q);
                end else begin
                    data_we = 1'b1;
                    n_d     = n_q + 1'b1;
                    if (in_i.tlast)
                        st_d = ACC;
                end
            end
            DROP: discard = recv;

            // CPKT_ACC_NEXT
            ACC: if (acc_ack_i) begin
                data_we = op_q == OP_READ && !acc_err_i;
                n_d     = n_q + 1'b1;
                if (acc_err_i) begin
                    err_set[ERR_SLV] = 1'b1;
                    fail_d           = needs_resp(op_q);
                end
                if (acc_err_i || n_q == nw_q)
                    st_d = needs_resp(op_q) ? RESP : HDR;
            end

            RESP: if (resp_taken) begin
                body_d = 1'b1;
                if (body_q)
                    n_d = n_q + 1'b1;
                if (resp_last)
                    st_d = HDR; // CPKT_RESP_DONE
            end

            default: st_d = HDR;
        endcase

        // The rest of a discarded packet is dropped up to its last word. CPKT_END: it
        // then depends on fail, including a value set by this very word.
        if (discard) begin
            if (!in_i.tlast)
                st_d = DROP;
            else
                st_d = fail_d ? RESP : HDR;
        end

        // CPKT_CLEAR. Every phase that uses the index starts from word 0.
        if (st_d != st_q) begin
            n_d    = '0;
            body_d = 1'b0;
        end
        if (st_d == HDR)
            fail_d = 1'b0;
    end

    // CPKT_RST. acc_wdata_o shows data[n] during a read as well (CPKT_ACC), so the
    // data words have a reset value and change only where the rules store a word.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            run_q  <= 1'b0;
            st_q   <= HDR;
            n_q    <= '0;
            body_q <= 1'b0;
            fail_q <= 1'b0;
            data_q <= '0;
        end else begin
            run_q  <= 1'b1;
            st_q   <= st_d;
            n_q    <= n_d;
            body_q <= body_d;
            fail_q <= fail_d;
            if (data_we)
                data_q[n_q] <= (st_q == ACC) ? acc_rdata_i : in_i.tdata;
        end
    end

    // The fields of the control header are only used after it has been received.
    always_ff @(posedge clk) begin
        if (ctl_we) begin
            op_q   <= ctl_op;
            nw_q   <= ctl_nw;
            addr_q <= ctl_addr[19:2];
            rid_q  <= in_i.tdata[28:24];
        end
    end

    // ---------------------------------------------------------------------------
    // Register accesses
    // ---------------------------------------------------------------------------
    logic [31:0] data_n;

    assign data_n = data_q[n_q];

    // CPKT_ACC, CPKT_FREE. Only a complete legal packet leads to ACC (CPKT_NO_PARTIAL).
    // It stays within 16 bytes (CPKT_ILLEGAL), so the sum does not carry out of bit 3.
    assign acc_req_o   = st_q == ACC;
    assign acc_we_o    = op_q != OP_READ;
    assign acc_addr_o  = {addr_q[19:4], addr_q[3:2] + n_q, 2'b00};
    assign acc_wdata_o = data_n;

    // ---------------------------------------------------------------------------
    // Response packet
    // ---------------------------------------------------------------------------
    logic [31:0] resp_hdr;
    oxd_axis32_t resp;

    // CPKT_HDR
    always_comb begin
        resp_hdr        = '0;
        resp_hdr[27:21] = col_i;
        resp_hdr[20:16] = row_i;
        resp_hdr[14:12] = fail_q ? TYPE_FAIL : TYPE_OK;
        resp_hdr[5]     = op_q == OP_WRITE_RESP;
        resp_hdr[4:0]   = rid_q;
        resp_hdr[31]    = ~^resp_hdr[30:0]; // Odd number of ones in the whole word
    end

    // CPKT_RESP: only a read without an error has data words.
    assign resp_last = fail_q || op_q != OP_READ || (body_q && n_q == nw_q);

    assign resp.tvalid = st_q == RESP;
    assign resp.tlast  = resp_last;
    assign resp.tdata  = body_q ? data_n : resp_hdr;

    // ---------------------------------------------------------------------------
    // Exit
    // ---------------------------------------------------------------------------
    oxd_axis32_t [NUM_SRC-1:0] src;
    logic        [NUM_SRC-1:0] src_req;
    logic        [NUM_SRC-1:0] winner;     // One-hot, zero without a request
    logic                      idle;
    logic                      any_req;
    logic                      pick;
    oxd_axis32_t               out_word;
    logic                      out_done;   // The last word of the packet leaves
    logic [4:0]                unused_idx;

    assign src = {tok_i, resp};
    for (genvar i = 0; i < NUM_SRC; i++) begin : gen_src_req
        assign src_req[i] = src[i].tvalid;
    end

    // CPKT_ARB: every selection made while the exit is idle is used.
    assign idle = own_q == '0;
    assign pick = idle && any_req;

    oxd_rr_arb #(.N(NUM_SRC)) u_arb (
        .clk   (clk),
        .rst_n (rst_n),
        .req_i (src_req),
        .adv_i (pick),
        .any_o (any_req),
        .gnt_o (winner),
        .idx_o (unused_idx)
    );

    // CPKT_OUT: without an owner the whole word is 0, and so is tvalid. HS_HOLD: the
    // owner and the word of the response only change after a handshake.
    always_comb begin
        out_word = '0;
        for (int unsigned i = 0; i < NUM_SRC; i++)
            out_word |= src[i] & {$bits(oxd_axis32_t){own_q[i]}};
    end

    assign out_o       = out_word;
    assign tok_ready_o = own_q[NUM_SRC-1:1] & {NUM_TOK{out_ready_i}};
    assign resp_taken  = own_q[0] && out_ready_i;

    // CPKT_LOCK
    assign out_done = out_word.tvalid && out_word.tlast && out_ready_i;

    always_comb begin
        own_d = own_q;
        if (idle)
            own_d = winner;
        else if (out_done)
            own_d = '0;
    end

    always_ff @(posedge clk) begin
        if (!rst_n)
            own_q <= '0;
        else
            own_q <= own_d;
    end

    // ---------------------------------------------------------------------------
    // Status register and configuration port
    // ---------------------------------------------------------------------------
    logic             cfg_active;
    logic             sel_status;
    logic [ERR_W-1:0] err_clear;

    // CFG_ONCE: the request seen during the acknowledge belongs to the finished access.
    assign cfg_active = cfg_req_i && !cfg_ack_q;
    assign sel_status = cfg_active
                        && cfg_addr_i[11:0] == 12'(CONTROL_PACKET_HANDLER_STATUS_OFFSET);

    // CPKT_ERR: an error wins over a write that clears it.
    assign err_clear = {ERR_W{sel_status && cfg_we_i}} & cfg_wdata_i[ERR_W-1:0];
    assign err_d     = err_set | (err_q & ~err_clear);

    // CPKT_REG, CFG_RDATA
    assign cfg_rdata_d = {ERR_W{sel_status && !cfg_we_i}} & err_q;

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            err_q       <= '0;
            par_evt_q   <= 1'b0;
            err_evt_q   <= 1'b0;
            cfg_ack_q   <= 1'b0;
            cfg_rdata_q <= '0;
        end else begin
            err_q       <= err_d;
            par_evt_q   <= err_set[ERR_HDR] || err_set[ERR_CTL]; // CPKT_EVT
            err_evt_q   <= err_set[ERR_SLV] || err_set[ERR_LAST];
            cfg_ack_q   <= cfg_active; // CPKT_REG, CFG_ACK
            cfg_rdata_q <= cfg_rdata_d;
        end
    end

    assign err_o       = err_q != '0; // CPKT_ERR
    assign par_evt_o   = par_evt_q;
    assign err_evt_o   = err_evt_q;
    assign cfg_ack_o   = cfg_ack_q;
    assign cfg_rdata_o = {{32-ERR_W{1'b0}}, cfg_rdata_q}; // CFG_RAZ_WI

    // The address bits that are not decoded, and the write data bits without a field.
    logic unused_inputs;
    assign unused_inputs = ^{cfg_addr_i[19:12], cfg_wdata_i[31:ERR_W]};
endmodule
