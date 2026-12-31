// Slave port of the stream switch. The behavior is specified in
// docs/spec/noc/ss_slave_port.md. Rule names from that document mark the code that
// implements them.
//
// Each slot is resolved to its request from the configuration alone. The header at the
// head of the buffer only picks one of these prepared requests. The advance inputs come
// last. They only enter the decision to take the head, which makes the buffer shift and
// selects between next values of start and drop that are already known.
module ss_slave_port import oxd_pkg::*, noc_pkg::*; #(
    parameter int DEPTH = 5,
    parameter int LAT = 2
) (
    input logic clk,
    input logic rst_n,
    input noc_scfg_t cfg_i,
    input noc_slot_t [3:0] slot_i,
    input oxd_axis32_t in_i,
    output logic in_ready_o,
    output oxd_axis32_t head_o,
    output logic [5:0] req_o,
    output logic [1:0] msel_o,
    input logic [5:0][3:0] sub_i,
    input logic [5:0] gnt_i,
    input logic [5:0] arb_adv_i,
    input logic circ_adv_i
);
    if (DEPTH != 5) begin : gen_invalid_depth
        $fatal(1, "DEPTH must be one of 5");
    end
    if (LAT != 2) begin : gen_invalid_lat
        $fatal(1, "LAT must be one of 2");
    end

    localparam int unsigned NUM_ARB  = 6;
    localparam int unsigned NUM_SLOT = 4;

    // A word without tvalid, which is what the buffer stores
    typedef struct packed {
        logic        tlast;
        logic [31:0] tdata;
    } word_t;

    // ---------------------------------------------------------------------------
    // Input buffer
    // ---------------------------------------------------------------------------
    logic       buf_ready, buf_valid;
    word_t      head;
    logic       head_valid;
    logic       pop;
    logic [4:0] unused_count;

    // SSP_BUF. The buffer has to miss a word that is offered while the port is disabled,
    // because in_ready_o is 0 then.
    oxd_fifo #(
        .WIDTH ($bits(word_t)),
        .DEPTH (DEPTH),
        .LAT   (LAT)
    ) u_buf (
        .clk         (clk),
        .rst_n       (rst_n),
        .clr_i       (1'b0),
        .in_valid_i  (in_i.tvalid && cfg_i.en),
        .in_ready_o  (buf_ready),
        .in_data_i   ({in_i.tlast, in_i.tdata}),
        .out_valid_o (buf_valid),
        .out_ready_i (pop),
        .out_data_o  (head),
        .count_o     (unused_count)
    );

    // SSP_READY
    assign in_ready_o = buf_ready && cfg_i.en;

    // SSP_HEAD
    assign head_valid = buf_valid && cfg_i.en;
    assign head_o     = {head_valid, head};

    // ---------------------------------------------------------------------------
    // Header match
    // ---------------------------------------------------------------------------
    logic start_q, start_d;
    logic drop_q, drop_d;

    logic                             new_hdr;  // There is a new header
    logic [NUM_SLOT-1:0]              hit;
    logic [NUM_SLOT-1:0]              win;      // The hit with the lowest number, one-hot or zero
    logic [NUM_SLOT-1:0][NUM_ARB-1:0] slot_req; // Request if this slot wins, one-hot or zero
    logic [NUM_ARB-1:0]               win_req;
    logic [1:0]                       win_msel; // K
    logic                             routed;   // There is a destination

    assign new_hdr = head_valid && cfg_i.pkt && start_q && gnt_i == '0;

    for (genvar i = 0; i < NUM_SLOT; i++) begin : gen_slot
        // SSP_MATCH
        assign hit[i] = slot_i[i].en
                     && ((head.tdata[4:0] ^ slot_i[i].id) & slot_i[i].mask) == '0;
        assign win[i] = hit[i] && (hit & NUM_SLOT'((1 << i) - 1)) == '0;

        // SSP_ROUTE: an arb of 6 or 7 matches no arbiter, so it has no destination.
        for (genvar a = 0; a < NUM_ARB; a++) begin : gen_arb
            assign slot_req[i][a] = 32'(slot_i[i].arb) == a && sub_i[a][slot_i[i].msel];
        end
    end

    always_comb begin
        win_req  = '0;
        win_msel = '0;
        for (int unsigned i = 0; i < NUM_SLOT; i++) begin
            win_req  |= slot_req[i] & {NUM_ARB{win[i]}};
            win_msel |= slot_i[i].msel & {2{win[i]}};
        end
    end

    assign routed = win_req != '0;

    // SSP_REQ
    assign req_o  = win_req & {NUM_ARB{new_hdr}};
    assign msel_o = win_msel;

    // ---------------------------------------------------------------------------
    // Taking the head
    // ---------------------------------------------------------------------------
    logic drop_hdr, drop_rest;

    assign drop_hdr  = new_hdr && !routed;
    assign drop_rest = head_valid && cfg_i.pkt && drop_q;

    // SSP_POP. An arbiter also advances for other slave ports, hence the grant. The
    // advance inputs already imply a valid head (SSP_ENV_ADV, SSP_ENV_CIRC).
    // SSP_DROP_RATE: dropping waits for nothing.
    assign pop = circ_adv_i || (gnt_i & arb_adv_i) != '0 || drop_hdr || drop_rest;

    // SSP_STATE. The reset is in the registers.
    always_comb begin
        start_d = start_q;
        drop_d  = drop_q;
        if (!cfg_i.en || !cfg_i.pkt) begin
            start_d = 1'b1;
            drop_d  = 1'b0;
        end else if (pop) begin
            start_d = head.tlast;
            drop_d  = !head.tlast && (drop_q || drop_hdr);
        end
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            start_q <= 1'b1;
            drop_q  <= 1'b0;
        end else begin
            start_q <= start_d;
            drop_q  <= drop_d;
        end
    end
endmodule
