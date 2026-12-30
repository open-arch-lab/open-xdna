// Arbitration and address decode of configuration accesses. The behavior is specified in
// docs/spec/ct/ct_cfg.md. Rule names from that document mark the code that implements
// them.
//
// One access is in progress at a time. It is copied into the request registers when its
// source is picked, and its answer is copied into the response registers of that source.
// So the sources and the targets never see each other in the same cycle.
module ct_cfg #(
    parameter int NUM_T = 13
) (
    input logic clk,
    input logic rst_n,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic cfg_err_o,
    input logic cp_req_i,
    input logic cp_we_i,
    input logic [19:0] cp_addr_i,
    input logic [31:0] cp_wdata_i,
    output logic cp_ack_o,
    output logic [31:0] cp_rdata_o,
    output logic cp_err_o,
    input logic bus_req_i,
    input logic bus_we_i,
    input logic [19:0] bus_addr_i,
    input logic [31:0] bus_wdata_i,
    output logic bus_ack_o,
    output logic [31:0] bus_rdata_o,
    output logic [NUM_T-1:0] t_req_o,
    output logic t_we_o,
    output logic [19:0] t_addr_o,
    output logic [31:0] t_wdata_o,
    input logic [NUM_T-1:0] t_ack_i,
    input logic [NUM_T-1:0][31:0] t_rdata_i
);
    if (NUM_T != 13) begin : gen_invalid_num_t
        $fatal(1, "NUM_T must be one of 13");
    end

    localparam int unsigned NUM_SRC = 3;
    localparam int unsigned SRC_CFG = 0;
    localparam int unsigned SRC_CP  = 1;
    localparam int unsigned SRC_BUS = 2;

    // Target numbers of CFGM_MAP
    localparam int unsigned T_DM_ARB   = 0;
    localparam int unsigned T_LOCK     = 1;
    localparam int unsigned T_BD_STORE = 2;
    localparam int unsigned T_DMA_CFG  = 3;
    localparam int unsigned T_PM       = 4;
    localparam int unsigned T_CTRL     = 5;
    localparam int unsigned T_CASC_IF  = 6;
    localparam int unsigned T_CORE_EVT = 7;
    localparam int unsigned T_CORE_PRF = 8;
    localparam int unsigned T_MEM_EVT  = 9;
    localparam int unsigned T_MEM_PRF  = 10;
    localparam int unsigned T_SS_CFG   = 11;
    localparam int unsigned T_CTRL_PKT = 12;

    typedef enum logic [1:0] {
        ST_IDLE, // No access
        ST_WAIT, // A target has the access and has not answered
        ST_NONE  // The access has no target
    } state_e;

    typedef struct packed {
        logic        we;
        logic [19:2] addr;
        logic [31:0] wdata;
    } access_t;

    // State of the specification. src_q is one-hot, ptr is inside the arbiter.
    state_e             st_q, st_d;
    logic [NUM_SRC-1:0] src_q;

    // Output registers
    logic    [NUM_T-1:0]         t_req_q, t_req_d;
    access_t                     t_acc_q;
    logic    [NUM_SRC-1:0]       ack_q, ack_d;
    logic    [NUM_SRC-1:0][31:0] rdata_q, rdata_d;

    // ---------------------------------------------------------------------------
    // Selection of a source (CFGM_PICK)
    // ---------------------------------------------------------------------------
    access_t [NUM_SRC-1:0] src_acc;
    logic    [NUM_SRC-1:0] src_req, gnt;
    logic                  any_req, pick;
    access_t               acc;
    logic    [4:0]         unused_idx;

    assign src_acc[SRC_CFG] = {cfg_we_i, cfg_addr_i[19:2], cfg_wdata_i};
    assign src_acc[SRC_CP]  = {cp_we_i, cp_addr_i[19:2], cp_wdata_i};
    assign src_acc[SRC_BUS] = {bus_we_i, bus_addr_i[19:2], bus_wdata_i};

    // CFG_ONCE: a request seen during its acknowledge belongs to the finished access.
    assign src_req[SRC_CFG] = cfg_req_i && !ack_q[SRC_CFG];
    assign src_req[SRC_CP]  = cp_req_i && !ack_q[SRC_CP];
    assign src_req[SRC_BUS] = bus_req_i && !ack_q[SRC_BUS];

    assign pick = st_q == ST_IDLE && any_req;

    oxd_rr_arb #(.N(NUM_SRC)) u_arb (
        .clk   (clk),
        .rst_n (rst_n),
        .req_i (src_req),
        .adv_i (pick),
        .any_o (any_req),
        .gnt_o (gnt),
        .idx_o (unused_idx)
    );

    always_comb begin
        acc = '0;
        for (int unsigned i = 0; i < NUM_SRC; i++) begin
            if (gnt[i])
                acc |= src_acc[i];
        end
    end

    // ---------------------------------------------------------------------------
    // Address decode (CFGM_MAP)
    // ---------------------------------------------------------------------------
    logic [19:0]      acc_offset;
    logic [NUM_T-1:0] acc_target; // One-hot, or zero for an offset without a target

    function automatic logic in_range(
        input logic [19:0] offset, input logic [19:0] first, input logic [19:0] last
    );
        return offset >= first && offset <= last;
    endfunction

    assign acc_offset = {acc.addr, 2'b00};

    always_comb begin
        acc_target = '0;
        acc_target[T_DM_ARB]   = in_range(acc_offset, 20'h00000, 20'h0FFFF)
                              || in_range(acc_offset, 20'h16010, 20'h16013);
        acc_target[T_LOCK]     = in_range(acc_offset, 20'h1F000, 20'h1F12F)
                              || in_range(acc_offset, 20'h40000, 20'h43FFF);
        acc_target[T_BD_STORE] = in_range(acc_offset, 20'h1D000, 20'h1D1FF);
        acc_target[T_DMA_CFG]  = in_range(acc_offset, 20'h1D200, 20'h1DFFF);
        acc_target[T_PM]       = in_range(acc_offset, 20'h20000, 20'h23FFF)
                              || in_range(acc_offset, 20'h36070, 20'h36073);
        acc_target[T_CTRL]     = in_range(acc_offset, 20'h30000, 20'h32FFF)
                              && !in_range(acc_offset, 20'h31500, 20'h315FF);
        acc_target[T_CASC_IF]  = in_range(acc_offset, 20'h36060, 20'h36063);
        acc_target[T_CORE_EVT] = in_range(acc_offset, 20'h34000, 20'h34FFF);
        acc_target[T_CORE_PRF] = in_range(acc_offset, 20'h31500, 20'h315FF);
        acc_target[T_MEM_EVT]  = in_range(acc_offset, 20'h14000, 20'h14FFF);
        acc_target[T_MEM_PRF]  = in_range(acc_offset, 20'h11000, 20'h110FF);
        acc_target[T_SS_CFG]   = in_range(acc_offset, 20'h3F000, 20'h3FFFF)
                              && !in_range(acc_offset, 20'h3FF30, 20'h3FF33);
        acc_target[T_CTRL_PKT] = in_range(acc_offset, 20'h3FF30, 20'h3FF33);
    end

    // ---------------------------------------------------------------------------
    // Sequence of an access
    // ---------------------------------------------------------------------------
    logic start; // The picked access has a target
    logic done;  // The last cycle of the access before its acknowledge

    assign start = pick && acc_target != '0;

    always_comb begin
        st_d    = st_q;
        t_req_d = t_req_q;
        done    = 1'b0;
        case (st_q)
            ST_IDLE: begin
                // CFGM_REQ, CFGM_NONE
                if (pick) begin
                    st_d    = start ? ST_WAIT : ST_NONE;
                    t_req_d = acc_target;
                end
            end
            ST_WAIT: begin
                // CFGM_DONE
                if ((t_ack_i & t_req_q) != '0) begin
                    st_d    = ST_IDLE;
                    t_req_d = '0;
                    done    = 1'b1;
                end
            end
            default: begin
                // CFGM_NONE
                st_d = ST_IDLE;
                done = 1'b1;
            end
        endcase
    end

    // ---------------------------------------------------------------------------
    // Responses (CFGM_DONE, CFGM_NONE, CFGM_ACK)
    // ---------------------------------------------------------------------------
    logic [31:0] read_data;

    // Without a target t_req_q is 0, and so is the read data.
    always_comb begin
        read_data = '0;
        for (int unsigned t = 0; t < NUM_T; t++) begin
            if (t_req_q[t] && !t_acc_q.we)
                read_data |= t_rdata_i[t];
        end
    end

    for (genvar i = 0; i < NUM_SRC; i++) begin : gen_response
        assign ack_d[i]   = done && src_q[i];
        assign rdata_d[i] = ack_d[i] ? read_data : '0;
    end

    // ---------------------------------------------------------------------------
    // Registers
    // ---------------------------------------------------------------------------
    // CFGM_RST: the access in progress is forgotten, so it is never acknowledged.
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            st_q    <= ST_IDLE;
            src_q   <= '0;
            t_req_q <= '0;
            t_acc_q <= '0;
            ack_q   <= '0;
            rdata_q <= '0;
        end else begin
            st_q    <= st_d;
            t_req_q <= t_req_d;
            ack_q   <= ack_d;
            rdata_q <= rdata_d;
            if (pick)
                src_q <= gnt;
            // CFGM_IDLE_OUT: an access without a target does not change these outputs.
            if (start)
                t_acc_q <= acc;
        end
    end

    assign t_req_o   = t_req_q;
    assign t_we_o    = t_acc_q.we;
    assign t_addr_o  = {t_acc_q.addr, 2'b00};
    assign t_wdata_o = t_acc_q.wdata;

    assign cfg_ack_o   = ack_q[SRC_CFG];
    assign cfg_rdata_o = rdata_q[SRC_CFG];
    assign cp_ack_o    = ack_q[SRC_CP];
    assign cp_rdata_o  = rdata_q[SRC_CP];
    assign bus_ack_o   = ack_q[SRC_BUS];
    assign bus_rdata_o = rdata_q[SRC_BUS];

    // CFGM_ERR
    assign cfg_err_o = 1'b0;
    assign cp_err_o  = 1'b0;

    // The low address bits are ignored. t_addr_o has 0 in their place.
    logic unused_inputs;
    assign unused_inputs = ^{cfg_addr_i[1:0], cp_addr_i[1:0], bus_addr_i[1:0]};
endmodule
