// Reference model and assertions on the ports.
/* verilator lint_off UNUSEDSIGNAL */
module ct_cfg_checks #(
    parameter int NUM_T = 13
) (
    input logic clk,
    input logic rst_n,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o,
    input logic cfg_err_o,
    input logic cp_req_i,
    input logic cp_we_i,
    input logic [19:0] cp_addr_i,
    input logic [31:0] cp_wdata_i,
    input logic cp_ack_o,
    input logic [31:0] cp_rdata_o,
    input logic cp_err_o,
    input logic bus_req_i,
    input logic bus_we_i,
    input logic [19:0] bus_addr_i,
    input logic [31:0] bus_wdata_i,
    input logic bus_ack_o,
    input logic [31:0] bus_rdata_o,
    input logic [NUM_T-1:0] t_req_o,
    input logic t_we_o,
    input logic [19:0] t_addr_o,
    input logic [31:0] t_wdata_o,
    input logic [NUM_T-1:0] t_ack_i,
    input logic [NUM_T-1:0][31:0] t_rdata_i
);
    // 1 after the first cycle in which every reset is active.
    logic defined;
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    // Outputs that come from registers have their reset values after such a cycle.
    logic reset_q = 1'b0;
    always @(posedge clk) begin
        reset_q <= !rst_n;
        if (reset_q)
            CFGM_RST_PORTS: assert (
                cfg_ack_o == '0 &&
                cfg_rdata_o == '0 &&
                cfg_err_o == '0 &&
                cp_ack_o == '0 &&
                cp_rdata_o == '0 &&
                cp_err_o == '0 &&
                bus_ack_o == '0 &&
                bus_rdata_o == '0 &&
                t_req_o == '0 &&
                t_we_o == '0 &&
                t_addr_o == '0 &&
                t_wdata_o == '0);
    end

    // Sampling cycles (an edge samples the cycle that ends at that edge):
    //   Every cycle: rst_n. It clears the next cycle and aborts pending work.
    //   Acceptance through response: each source's req, we, addr and wdata
    //       are held, except while rst_n is low.
    //   Arbitration cycle t: eligible reqs and the winning we, addr and wdata.
    //       A mapped selection drives the target port starting in cycle t+1.
    //   Target response cycle u: t_ack_i and the responding target's rdata.
    //       The source response is visible in cycle u+1.
    //   Unmapped selection at t: no target in t+1, source response in t+2.

    wire [2:0] source_req = {bus_req_i, cp_req_i, cfg_req_i};
    wire [2:0] source_ack = {bus_ack_o, cp_ack_o, cfg_ack_o};
    wire [2:0] source_we = {bus_we_i, cp_we_i, cfg_we_i};
    wire [2:0][19:0] source_addr = {bus_addr_i, cp_addr_i, cfg_addr_i};
    wire [2:0][31:0] source_wdata = {bus_wdata_i, cp_wdata_i, cfg_wdata_i};
    wire [2:0][31:0] source_rdata = {bus_rdata_o, cp_rdata_o, cfg_rdata_o};
    logic [2:0] source_pending_q, source_write_q;
    wire [2:0] source_accept = source_req & ~source_pending_q & ~source_ack;

    logic [NUM_T-1:0] target_pending_q, target_write_q;
    wire [NUM_T-1:0] target_offer = t_req_o & ~target_pending_q;
    wire [NUM_T-1:0] target_accept = target_offer & ~t_ack_i;

    logic [2:0] previous_we_q;
    logic [2:0][19:0] previous_addr_q;
    logic [2:0][31:0] previous_wdata_q;
    wire [2:0] same_source_fields;
    wire [2:0] hold_ok;
    logic [NUM_T-1:0] rdata_ok;
    wire target_ok = !(|(t_ack_i & ~target_pending_q)) && (&rdata_ok);

    // A clocked safety proof can leave a target pending for any finite time.
    // CFG_ACK's eventual target response is used by the progress argument.
    for (genvar s = 0; s < 3; s++) begin : gen_source_env
        always @(posedge clk) begin
            if (!rst_n)
                source_write_q[s] <= 1'b0;
            else if (source_accept[s])
                source_write_q[s] <= source_we[s];

            previous_we_q[s] <= source_we[s];
            previous_addr_q[s] <= source_addr[s];
            previous_wdata_q[s] <= source_wdata[s];
        end

        assign same_source_fields[s] = source_we[s] == previous_we_q[s] &&
            source_addr[s] == previous_addr_q[s] && source_wdata[s] == previous_wdata_q[s];
        assign hold_ok[s] = !rst_n || !source_pending_q[s] ||
            (source_req[s] && same_source_fields[s]);
    end

    for (genvar k = 0; k < NUM_T; k++) begin : gen_target_env
        assign rdata_ok[k] = (t_ack_i[k] && target_pending_q[k] &&
            !target_write_q[k]) || (t_rdata_i[k] == '0);
        always @(posedge clk) begin
            if (!rst_n)
                target_write_q[k] <= 1'b0;
            else if (target_accept[k])
                target_write_q[k] <= t_we_o;
        end
    end

    logic legal_q;
    wire checking = defined && legal_q;

    always @(posedge clk) begin
        if (!rst_n) begin
            source_pending_q <= '0;
            target_pending_q <= '0;
            legal_q <= 1'b1;
        end else begin
            source_pending_q <= (source_pending_q | source_accept) & ~source_ack;
            target_pending_q <= (target_pending_q | target_accept) & ~t_ack_i;
            legal_q <= legal_q && (&hold_ok) && target_ok;
        end
`ifndef NO_ENV_ASSUME
        if (checking) begin
            CFG_ENV_HOLD: assume (&hold_ok);
            CFGM_ENV_T: assume (target_ok);
        end
`endif
    end

    // Inclusive byte ranges, with separate ranges for the two split targets.
    function automatic logic [NUM_T-1:0] decode(input logic [19:0] a);
        logic [NUM_T-1:0] hit;
        hit[0] = (a <= 20'h0ffff) || (a >= 20'h16010 && a <= 20'h16013);
        hit[1] = (a >= 20'h1f000 && a <= 20'h1f12f) ||
            (a >= 20'h40000 && a <= 20'h43fff);
        hit[2] = a >= 20'h1d000 && a <= 20'h1d1ff;
        hit[3] = a >= 20'h1d200 && a <= 20'h1dfff;
        hit[4] = (a >= 20'h20000 && a <= 20'h23fff) ||
            (a >= 20'h36070 && a <= 20'h36073);
        hit[5] = (a >= 20'h30000 && a <= 20'h314ff) ||
            (a >= 20'h31600 && a <= 20'h32fff);
        hit[6] = a >= 20'h36060 && a <= 20'h36063;
        hit[7] = a >= 20'h34000 && a <= 20'h34fff;
        hit[8] = a >= 20'h31500 && a <= 20'h315ff;
        hit[9] = a >= 20'h14000 && a <= 20'h14fff;
        hit[10] = a >= 20'h11000 && a <= 20'h110ff;
        hit[11] = (a >= 20'h3f000 && a <= 20'h3ff2f) ||
            (a >= 20'h3ff34 && a <= 20'h3ffff);
        hit[12] = a >= 20'h3ff30 && a <= 20'h3ff33;
        return hit;
    endfunction

    // The reference advances from its own response and arbitration events.
    logic active_q, launched_q, reply_q, mapped_reply_q;
    logic [2:0] owner_q;
    logic [NUM_T-1:0] destination_q;
    wire [2:0] eligible = source_req & ~(reply_q ? owner_q : 3'b000);
    logic [2:0] winner;
    logic [19:0] chosen_addr;
    wire launch = rst_n && !active_q && (|eligible);
    wire unmapped = active_q && !(|destination_q);
    wire target_response = active_q && (|(destination_q & t_ack_i));
    wire complete = unmapped || target_response;

    function automatic logic [2:0] first_request(input logic [2:0] requests);
        return {requests[2] && !(|requests[1:0]),
                requests[1] && !requests[0], requests[0]};
    endfunction

    always_comb begin
        case (owner_q)
            3'b001: begin
                logic [2:0] rotated;
                rotated = first_request({eligible[0], eligible[2:1]});
                winner = {rotated[1:0], rotated[2]};
            end
            3'b010: begin
                logic [2:0] rotated;
                rotated = first_request({eligible[1:0], eligible[2]});
                winner = {rotated[0], rotated[2:1]};
            end
            default: winner = first_request(eligible);
        endcase
        chosen_addr = ({20{winner[0]}} & source_addr[0]) |
            ({20{winner[1]}} & source_addr[1]) |
            ({20{winner[2]}} & source_addr[2]);
    end

    always @(posedge clk) begin
        if (!rst_n) begin
            active_q <= 1'b0;
            launched_q <= 1'b0;
            reply_q <= 1'b0;
            mapped_reply_q <= 1'b0;
            owner_q <= 3'b100;
            destination_q <= '0;
        end else begin
            active_q <= launch || (active_q && !complete);
            launched_q <= launch;
            reply_q <= complete;
            mapped_reply_q <= target_response;
            if (launch) begin
                owner_q <= winner;
                destination_q <= decode(chosen_addr);
            end
        end
    end

    // One arbitrary bit checks every data position. Only one access is
    // in flight, so a launch sample and a response sample suffice.
    logic [4:0] data_bit;
    always @(posedge clk)
        data_bit <= data_bit;

    wire [2:0] source_wbit = {bus_wdata_i[data_bit], cp_wdata_i[data_bit], cfg_wdata_i[data_bit]};
    wire [2:0] source_rbit = {bus_rdata_o[data_bit], cp_rdata_o[data_bit], cfg_rdata_o[data_bit]};
    wire [NUM_T-1:0] target_rbit;
    for (genvar k = 0; k < NUM_T; k++) begin : gen_read_bit
        assign target_rbit[k] = t_rdata_i[k][data_bit];
    end
    wire chosen_write = |(winner & source_we);
    wire chosen_wbit = |(winner & source_wbit);

    logic access_write_q, read_bit_q;
    always @(posedge clk) begin
        if (!rst_n)
            access_write_q <= 1'b0;
        else if (launch)
            access_write_q <= chosen_write;
        if (target_response)
            read_bit_q <= |(destination_q & target_rbit);
    end

    logic ack_only_q, ack_only_delayed_q, reset_delayed_q, target_sent_q;
    logic [2:0][2:0] bypassed_q;
    always @(posedge clk) begin
        ack_only_q <= rst_n && (|source_ack) && !(|(source_req & ~source_ack));
        ack_only_delayed_q <= rst_n && ack_only_q;
        reset_delayed_q <= reset_q;

        if (!rst_n || launch)
            target_sent_q <= 1'b0;
        else if (|target_offer)
            target_sent_q <= 1'b1;

        if (checking && !reset_q) begin
            if (launched_q && (|destination_q)) begin
                CFGM_MAP: assert (|(t_req_o & destination_q));
                CFGM_REQ_CMD: assert (t_we_o == access_write_q &&
                    t_addr_o[19:2] == $past(chosen_addr[19:2]));
                CFGM_REQ_WDATA: assert (t_wdata_o[data_bit] == $past(chosen_wbit));
            end
            if (active_q && (|destination_q) && !launched_q) begin
                CFGM_REQ_HOLD: assert (t_req_o == $past(t_req_o) &&
                    {t_we_o, t_addr_o} == $past({t_we_o, t_addr_o}));
                CFGM_REQ_HOLD_WDATA: assert (t_wdata_o[data_bit] == $past(t_wdata_o[data_bit]));
            end
            if (mapped_reply_q)
                CFGM_REQ_DROP: assert (t_req_o == '0);
            if (!active_q && !mapped_reply_q && !ack_only_q)
                CFGM_REQ_IDLE: assert (t_req_o == '0);
            if (reply_q && (|source_ack))
                CFGM_PICK: assert (source_ack == owner_q);
            if (mapped_reply_q) begin
                CFGM_DONE: assert (|source_ack);
                if (!access_write_q)
                    CFGM_DONE_RDATA: assert ((|(source_rbit & owner_q)) == read_bit_q);
            end
            if (reply_q && !mapped_reply_q) begin
                CFGM_NONE: assert (|source_ack);
                CFG_RAZ_WI_RDATA: assert ((source_rbit & owner_q) == '0);
            end
            if (unmapped)
                CFG_RAZ_WI_NO_TARGET: assert (t_req_o == '0);
            if (!reply_q)
                CFGM_ACK: assert (source_ack == '0);
            // The reset check supplies the initial value. Every cycle outside
            // a mapped access retains the tuple, including NONE and its reply.
            if (!active_q || unmapped)
                CFGM_IDLE_OUT: assert ({t_we_o, t_addr_o} == $past({t_we_o, t_addr_o}));
            // The control checks force t_req_o low in every non-mapped cycle.
            if (t_req_o == '0)
                CFGM_IDLE_OUT_WDATA: assert (t_wdata_o[data_bit] == $past(t_wdata_o[data_bit]));
            if (|t_req_o) begin
                CFG_ENV_ADDR: assert (t_addr_o[1:0] == '0 &&
                    (t_req_o & ~decode(t_addr_o)) == '0);
            end
            if (|target_offer)
                CFGM_ATOMIC: assert (!target_sent_q);
            if (mapped_reply_q)
                CFGM_ATOMIC_COMPLETE: assert (target_sent_q);
            if (ack_only_q)
                CFG_ONCE: assert (t_req_o == '0);
            if (ack_only_delayed_q)
                CFG_ONCE_NONE: assert (source_ack == '0);
        end

        if (checking) begin
            CFGM_ERR: assert (!cfg_err_o && !cp_err_o);
            CFGM_ONE: assert ((t_req_o & (t_req_o - NUM_T'(1))) == '0);
            CFG_ACK: assert ((source_ack & ~source_pending_q) == '0);
            CFG_RDATA: assert ((source_rbit & source_ack & source_write_q) == '0);
            CFGM_ACK_RDATA: assert ((source_rbit & ~source_ack) == '0);
            if (reset_delayed_q)
                CFGM_RST_ABORT: assert (source_ack == '0);
        end
    end

    // An outstanding source can be bypassed by each other source once.
    // Together with target progress and the exact response timing, this
    // gives CFG_ACK's eventual response for every request not aborted by reset.
    for (genvar s = 0; s < 3; s++) begin : gen_fairness
        always @(posedge clk) begin
            if (!rst_n || source_ack[s] || !(source_pending_q[s] || source_req[s]))
                bypassed_q[s] <= '0;
            else
                bypassed_q[s] <= bypassed_q[s] | source_ack;
            if (checking && !source_ack[s] && (source_pending_q[s] || (rst_n && source_req[s])))
                CFGM_FAIR: assert ((source_ack & bypassed_q[s]) == '0);
        end
    end
`ifdef CT_CFG_COVER
    // SBY reports the edge sampling cycle t as step t+1. With reset in
    // cycle 0, the earliest launch, target request and source response
    // are in cycles 1, 2 and 3 (unmapped) or 4 (mapped).
    typedef struct packed {
        logic write_access;
        logic [19:0] addr;
        logic [31:0] data;
    } command_t;

    command_t selected;
    command_t command_q;
    wire [19:0] word_addr = {command_q.addr[19:2], 2'b00};
    wire [NUM_T-1:0] chosen_target = decode(chosen_addr);
    wire [2:0] pointer = {owner_q[1:0], owner_q[2]};
    logic [2:0] pick_requests_q, pick_pointer_q;
    wire mapped_start = checking && launched_q && (|destination_q) &&
        t_req_o == destination_q && t_addr_o == word_addr && t_we_o == command_q.write_access;
    wire mapped_done = checking && mapped_reply_q && source_ack == owner_q;
    wire none_done = checking && reply_q && !mapped_reply_q && source_ack == owner_q;
    wire idle_target = t_req_o == '0;
    wire [52:0] target_tuple = {t_we_o, t_addr_o, t_wdata_o};
    wire first_reset = checking && !rst_n && !reset_q;
    logic previous_idle_target_q;
    logic [2:0] previous_source_req_q;

    always_comb begin
        selected.write_access = chosen_write;
        selected.addr = chosen_addr;
        selected.data = ({32{winner[0]}} & source_wdata[0]) |
            ({32{winner[1]}} & source_wdata[1]) |
            ({32{winner[2]}} & source_wdata[2]);
    end

    always @(posedge clk) begin
        previous_idle_target_q <= idle_target;
        previous_source_req_q <= source_req;
        if (launch) begin
            command_q <= selected;
            pick_requests_q <= eligible;
            pick_pointer_q <= pointer;
        end
    end

    // Aligned endpoints of all contiguous mapped segments, with the carved-out
    // words and pages represented as separate segments.
    localparam logic [17:0][43:0] MAP_SPANS = {
        {4'd1, 20'h40000, 20'h43ffc},
        {4'd11, 20'h3ff34, 20'h3fffc},
        {4'd12, 20'h3ff30, 20'h3ff30},
        {4'd11, 20'h3f000, 20'h3ff2c},
        {4'd4, 20'h36070, 20'h36070},
        {4'd6, 20'h36060, 20'h36060},
        {4'd7, 20'h34000, 20'h34ffc},
        {4'd5, 20'h31600, 20'h32ffc},
        {4'd8, 20'h31500, 20'h315fc},
        {4'd5, 20'h30000, 20'h314fc},
        {4'd4, 20'h20000, 20'h23ffc},
        {4'd1, 20'h1f000, 20'h1f12c},
        {4'd3, 20'h1d200, 20'h1dffc},
        {4'd2, 20'h1d000, 20'h1d1fc},
        {4'd0, 20'h16010, 20'h16010},
        {4'd9, 20'h14000, 20'h14ffc},
        {4'd10, 20'h11000, 20'h110fc},
        {4'd0, 20'h00000, 20'h0fffc}
    };
    for (genvar n = 0; n < $size(MAP_SPANS); n++) begin : gen_span
        localparam int TARGET = int'(MAP_SPANS[n][43:40]);
        localparam logic [19:0] FIRST = MAP_SPANS[n][39:20];
        localparam logic [19:0] LAST = MAP_SPANS[n][19:0];
        localparam logic [19:0] BELOW = FIRST - 20'd4;
        localparam logic [19:0] ABOVE = LAST + 20'd4;
        localparam logic [NUM_T-1:0] BELOW_DEST = decode(BELOW);
        localparam logic [NUM_T-1:0] ABOVE_DEST = decode(ABOVE);
        wire first_word = mapped_start && word_addr == FIRST && t_req_o[TARGET];
        wire last_word = mapped_start && word_addr == LAST && t_req_o[TARGET];

        // A single-word segment has one witness for both endpoints.
        always @(posedge clk) begin
            CFGM_MAP_1_FIRST: cover (first_word);
            CFG_ENV_ADDR_1_FIRST: cover (first_word && t_addr_o == FIRST);
            if (FIRST != LAST) begin
                CFGM_MAP_1_LAST: cover (last_word);
                CFG_ENV_ADDR_1_LAST: cover (last_word && t_addr_o == LAST);
            end
            if (FIRST != 20'h00000)
                CFGM_MAP_1_BELOW: cover (checking && launched_q && word_addr == BELOW &&
                    t_req_o == BELOW_DEST && (BELOW_DEST == '0 || t_addr_o == BELOW));
            CFGM_MAP_1_ABOVE: cover (checking && launched_q && word_addr == ABOVE &&
                t_req_o == ABOVE_DEST && (ABOVE_DEST == '0 || t_addr_o == ABOVE));
        end
    end
    // There is no tile word immediately below 0x00000.

    for (genvar n = 0; n < NUM_T; n++) begin : gen_target_point
        always @(posedge clk) begin
            CFGM_REQ_1_READ: cover (mapped_start && t_req_o[n] && !t_we_o);
            CFGM_REQ_1_WRITE: cover (mapped_start && t_req_o[n] && t_we_o);
        end
    end
    always @(posedge clk) begin
        if (mapped_done || none_done) begin
            case (pick_pointer_q)
                3'b001: begin
                    CFGM_PICK_1_PTR0_001: cover (pick_requests_q == 3'b001);
                    CFGM_PICK_1_PTR0_010: cover (pick_requests_q == 3'b010);
                    CFGM_PICK_1_PTR0_011: cover (pick_requests_q == 3'b011);
                    CFGM_PICK_1_PTR0_100: cover (pick_requests_q == 3'b100);
                    CFGM_PICK_1_PTR0_101: cover (pick_requests_q == 3'b101);
                    CFGM_PICK_1_PTR0_110: cover (pick_requests_q == 3'b110);
                    CFGM_PICK_1_PTR0_111: cover (pick_requests_q == 3'b111);
                end
                3'b010: begin
                    CFGM_PICK_1_PTR1_001: cover (pick_requests_q == 3'b001);
                    CFGM_PICK_1_PTR1_010: cover (pick_requests_q == 3'b010);
                    CFGM_PICK_1_PTR1_011: cover (pick_requests_q == 3'b011);
                    CFGM_PICK_1_PTR1_100: cover (pick_requests_q == 3'b100);
                    CFGM_PICK_1_PTR1_101: cover (pick_requests_q == 3'b101);
                    CFGM_PICK_1_PTR1_110: cover (pick_requests_q == 3'b110);
                    CFGM_PICK_1_PTR1_111: cover (pick_requests_q == 3'b111);
                end
                3'b100: begin
                    CFGM_PICK_1_PTR2_001: cover (pick_requests_q == 3'b001);
                    CFGM_PICK_1_PTR2_010: cover (pick_requests_q == 3'b010);
                    CFGM_PICK_1_PTR2_011: cover (pick_requests_q == 3'b011);
                    CFGM_PICK_1_PTR2_100: cover (pick_requests_q == 3'b100);
                    CFGM_PICK_1_PTR2_101: cover (pick_requests_q == 3'b101);
                    CFGM_PICK_1_PTR2_110: cover (pick_requests_q == 3'b110);
                    CFGM_PICK_1_PTR2_111: cover (pick_requests_q == 3'b111);
                end
                default: ;
            endcase
        end
    end

    for (genvar s = 0; s < 3; s++) begin : gen_source_point
        always @(posedge clk) begin
            CFGM_DONE_1_READ: cover (mapped_done && source_ack[s] && !access_write_q);
            CFGM_DONE_1_WRITE: cover (mapped_done && source_ack[s] && access_write_q);
            CFGM_NONE_1: cover (none_done && source_ack[s]);
            CFG_ENV_HOLD_1_WAIT: cover (checking && rst_n && source_pending_q[s] &&
                !source_ack[s] && source_req[s] && same_source_fields[s]);
            CFG_ENV_HOLD_1_ACK: cover (checking && rst_n && source_pending_q[s] &&
                source_ack[s] && source_req[s] && same_source_fields[s]);
            CFG_ENV_HOLD_2: cover (first_reset && source_ack[s] &&
                $past(source_req[s]) && !source_req[s]);
        end
    end

    localparam logic [11:0][19:0] GAP_WORDS = {
        20'h44000, 20'h36074, 20'h36064, 20'h35000, 20'h33000, 20'h24000,
        20'h1f130, 20'h1e000, 20'h16014, 20'h15000, 20'h11100, 20'h10000
    };
    wire hole_zero = none_done && idle_target && previous_idle_target_q && source_rdata == '0;
    for (genvar n = 0; n < $size(GAP_WORDS); n++) begin : gen_gap
        always @(posedge clk) begin
            CFG_RAZ_WI_1_READ: cover (hole_zero && word_addr == GAP_WORDS[n] && !access_write_q);
            CFG_RAZ_WI_1_WRITE: cover (hole_zero && word_addr == GAP_WORDS[n] && access_write_q &&
                command_q.data != '0);
        end
    end
    // NOT_COVERED CFG_RAZ_WI_2: ct_cfg owns no register fields or target register state.

    logic [4:0] wait_age_q, previous_variable_age_q;
    logic waited_reply_q;
    wire selected_ack = |(t_req_o & t_ack_i);
    wire variable_age = wait_age_q >= 5'd2 && wait_age_q <= 5'd19;
    always @(posedge clk) begin
        if (!rst_n || !active_q || idle_target || selected_ack)
            wait_age_q <= '0;
        else if (wait_age_q != '1)
            wait_age_q <= wait_age_q + 1'b1;
        if (!rst_n)
            previous_variable_age_q <= '0;
        else if (checking && selected_ack && variable_age)
            previous_variable_age_q <= wait_age_q;
        waited_reply_q <= rst_n && selected_ack && wait_age_q >= 5'd2;
        if (checking && rst_n && selected_ack) begin
            CFGM_ENV_T_1_ONE: cover (wait_age_q == 5'd1);
            CFGM_ENV_T_1_VARIABLE: cover (variable_age && previous_variable_age_q != '0 &&
                wait_age_q != previous_variable_age_q);
            CFGM_ENV_T_1_LONG: cover (wait_age_q == 5'd24);
            CFG_ACK_1: cover (wait_age_q == 5'd1 && target_pending_q == t_req_o);
        end
        CFG_ACK_2: cover (mapped_done && waited_reply_q);
        CFGM_REQ_2: cover (mapped_start && command_q.addr[1:0] != '0 && t_addr_o[1:0] == '0);
        CFG_RDATA_1: cover (mapped_done && !access_write_q && source_rdata != '0);
        CFG_RDATA_2: cover (mapped_done && access_write_q && source_rdata == '0);
        CFG_RDATA_3: cover (first_reset && mapped_done && !access_write_q && source_rdata != '0);
    end

    logic error_free_q, idle_preserved_q, idle_after_none_q, saw_target_q;
    logic start_after_none_q, start_at_reply_q, start_after_reply_q;
    logic same_source_restart_q, identical_restart_q;
    logic atomic_first_q;
    logic [1:0] issued_q;
    logic [2:0] last_reply_q;
    logic [2:0] quiet_q;
    logic [52:0] last_target_q;
    always @(posedge clk) begin
        if (!rst_n) begin
            error_free_q <= 1'b1;
            idle_preserved_q <= 1'b1;
            idle_after_none_q <= 1'b0;
            saw_target_q <= 1'b0;
            last_target_q <= '0;
            last_reply_q <= '0;
            quiet_q <= '0;
            atomic_first_q <= 1'b0;
        end else begin
            error_free_q <= error_free_q && !cfg_err_o && !cp_err_o;
            last_reply_q <= source_ack;
            atomic_first_q <= mapped_done && issued_q == 2'd1;
            if (!idle_target) begin
                last_target_q <= target_tuple;
                saw_target_q <= 1'b1;
                idle_preserved_q <= 1'b1;
                idle_after_none_q <= 1'b0;
            end else begin
                idle_preserved_q <= idle_preserved_q && target_tuple == last_target_q;
                idle_after_none_q <= idle_after_none_q || none_done;
            end

            // Each bit requires the entire quiet interval since the source reply.
            if (|source_ack)
                quiet_q <= 3'b001;
            else if (source_req == '0 && idle_target)
                quiet_q <= {quiet_q[1:0], 1'b0};
            else
                quiet_q <= '0;
        end

        start_after_none_q <= launch && none_done;
        start_at_reply_q <= launch && (|source_ack);
        start_after_reply_q <= launch && (|last_reply_q);
        if (!rst_n || launch) begin
            issued_q <= '0;
        end else if ((|target_accept) && issued_q != '1) begin
            issued_q <= issued_q + 1'b1;
        end

        if (!rst_n) begin
            same_source_restart_q <= 1'b0;
            identical_restart_q <= 1'b0;
        end else if (launch) begin
            same_source_restart_q <= winner == last_reply_q && atomic_first_q;
            identical_restart_q <= selected == command_q;
        end

        CFGM_NONE_2: cover (mapped_start && start_after_none_q);
        CFGM_ACK_1_TARGET: cover (mapped_start && start_at_reply_q);
        CFGM_ACK_1_SOURCE: cover (mapped_start && start_after_reply_q);
        CFGM_ERR_1: cover (mapped_done && error_free_q && !cfg_err_o && !cp_err_o);
        CFGM_IDLE_OUT_1: cover (mapped_start && saw_target_q && idle_preserved_q &&
            idle_after_none_q && last_target_q != '0 && $past(idle_target));
        CFGM_ATOMIC_1: cover (mapped_done && same_source_restart_q && identical_restart_q &&
            issued_q == 2'd1);
        CFG_ONCE_1_IDENTICAL: cover (mapped_start && same_source_restart_q && identical_restart_q);
        CFG_ONCE_1_CHANGED: cover (mapped_start && same_source_restart_q && !identical_restart_q);
        CFG_ONCE_3: cover (checking && rst_n && quiet_q[2] && source_req == '0 &&
            source_ack == '0 && idle_target);
    end

    wire one_target = (t_req_o & (t_req_o - NUM_T'(1))) == '0;
    logic full_contention_q;
    logic [1:0] fair_order_q;
    always @(posedge clk) begin
        if (!rst_n || !(&source_req) || !one_target) begin
            full_contention_q <= 1'b0;
            fair_order_q <= '0;
        end else begin
            if (launch)
                full_contention_q <= 1'b1;
            if (launch && winner[0])
                fair_order_q <= 2'd1;
            case (source_ack)
                3'b000: ;
                3'b001: fair_order_q <= fair_order_q == 2'd1 ? 2'd2 : 2'd0;
                3'b010: fair_order_q <= fair_order_q == 2'd2 ? 2'd3 : 2'd0;
                default: fair_order_q <= '0;
            endcase
        end
        CFGM_ONE_1: cover (checking && rst_n && (&source_req) && full_contention_q &&
            active_q && !launched_q && selected_ack && one_target);
        CFGM_FAIR_1: cover (checking && rst_n && (&source_req) && fair_order_q == 2'd3 &&
            source_ack == 3'b100 && bypassed_q[2] == 3'b011);
    end

    logic [2:0] reset_request_q, once_reset_req_q;
    logic reset_idle_q, reset_wait_q, reset_none_q, reset_waiting_ack_q;
    wire [2:0] kept_request = reset_request_q & source_req & same_source_fields;
    wire [2:0] before_reset_req = source_req & previous_source_req_q & same_source_fields;
    always @(posedge clk) begin
        reset_request_q <= before_reset_req;
        reset_idle_q <= first_reset && !active_q;
        reset_wait_q <= first_reset && active_q && !unmapped && (|(before_reset_req & owner_q));
        reset_none_q <= first_reset && unmapped && (|(before_reset_req & owner_q));
        reset_waiting_ack_q <= first_reset && (|t_req_o) && !selected_ack;
        once_reset_req_q <= (first_reset ? last_reply_q & before_reset_req : 3'b000);

        if (checking && rst_n && reset_q) begin
            CFGM_RST_1_IDLE: cover (reset_idle_q && (|kept_request));
            CFGM_RST_1_WAIT: cover (reset_wait_q && (|(kept_request & $past(owner_q))));
            CFGM_RST_1_NONE: cover (reset_none_q && (|(kept_request & $past(owner_q))));
            CFG_ACK_3: cover (reset_waiting_ack_q && source_ack == '0 && idle_target);
            CFG_ONCE_2: cover ((|(once_reset_req_q & kept_request)) && source_ack == '0 && idle_target);
        end
    end
`endif

endmodule

bind ct_cfg ct_cfg_checks #(.NUM_T(NUM_T)) checks (.*);
/* verilator lint_on UNUSEDSIGNAL */
