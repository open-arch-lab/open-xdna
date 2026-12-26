// Processor bus access: lda.tm and st.tm. The behavior is specified in
// docs/spec/ct/ct_pbus.md and docs/spec/ct/pipeline.md. Rule names from these documents
// mark the code that implements them.
//
// Both instructions travel to E5 and hold the pipeline there until the bus has answered.
// Every stage has one data word. It carries the write data of st.tm up to E5. The answer
// of the bus replaces it there, and from then on it is the result of lda.tm.
module ct_pbus import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_tm_ctl_t ctl_i,
    input logic [19:0] addr_a_i,
    input logic [19:0] addr_s_i,
    input logic [31:0] data_i,
    input logic en_i,
    input logic quiesce_i,
    output logic bus_req_o,
    output logic bus_we_o,
    output logic [19:0] bus_addr_o,
    output logic [31:0] bus_wdata_o,
    input logic bus_ack_i,
    input logic [31:0] bus_rdata_i,
    output ct_swr_t wr_o,
    output logic stall_o,
    output logic idle_o
);
    localparam int unsigned BUS_STAGE = 5;
    localparam int unsigned WB_STAGE  = 7;

    // Contents of the stages, indexed by the number of the stage
    logic [WB_STAGE:1]        ld_q;   // lda.tm
    logic [BUS_STAGE:1]       pend_q; // lda.tm or st.tm whose access has not completed
    logic [WB_STAGE:1][4:0]   dst_q;
    logic [BUS_STAGE:2][18:2] addr_q;
    logic [WB_STAGE:2][31:0]  data_q;

    logic req_q;     // The access of the packet in E5 is in progress
    logic quiesce_q; // quiesce_i in the previous cycle

    // ---------------------------------------------------------------------------
    // Bus access
    // ---------------------------------------------------------------------------
    logic start, done;

    // PBUS_START, PBUS_QUIESCE. Neither input matters once the access has started.
    assign start = pend_q[BUS_STAGE] && !req_q && en_i && !quiesce_i;
    // PBUS_DONE
    assign done  = req_q && bus_ack_i;

    // PBUS_REQ. During an access E5 holds either lda.tm or st.tm.
    assign bus_req_o   = req_q;
    assign bus_we_o    = !ld_q[BUS_STAGE];
    assign bus_addr_o  = {1'b0, addr_q[BUS_STAGE], 2'b00};
    assign bus_wdata_o = data_q[BUS_STAGE];

    // PBUS_STALL
    assign stall_o = pend_q[BUS_STAGE];

    // PBUS_IDLE: after a cycle with quiesce_i, what is still pending does not start.
    assign idle_o = !req_q && (pend_q == '0 || quiesce_q);

    // ---------------------------------------------------------------------------
    // Write-back (PBUS_WB)
    // ---------------------------------------------------------------------------
    // The stage number follows the valid bit, so that it has the reset value 0.
    assign wr_o.we   = ld_q[WB_STAGE];
    assign wr_o.dst  = {CT_RC_R, dst_q[WB_STAGE]};
    assign wr_o.data = data_q[WB_STAGE];
    assign wr_o.stg  = ld_q[WB_STAGE] ? 4'(WB_STAGE) : '0;

    // ---------------------------------------------------------------------------
    // Registers
    // ---------------------------------------------------------------------------
    // PIPE_STEP, PIPE_CTL, PBUS_RST. An access ends while stall_o is 1, so done and step
    // never meet (PIPE_ENV_STEP).
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            ld_q      <= '0;
            pend_q    <= '0;
            req_q     <= 1'b0;
            quiesce_q <= 1'b0;
        end else begin
            if (pipe_i.step) begin
                ld_q   <= {ld_q[WB_STAGE-1:1], pipe_i.iss && ctl_i.ld};
                pend_q <= {pend_q[BUS_STAGE-1:1], pipe_i.iss && (ctl_i.ld || ctl_i.st)};
            end else if (done) begin
                pend_q[BUS_STAGE] <= 1'b0;
            end
            req_q     <= start || (req_q && !done);
            quiesce_q <= quiesce_i;
        end
    end

    // The rest has no effect without them and needs no reset. The operands belong to the
    // packet in E1 and are taken when it leaves this stage.
    always_ff @(posedge clk) begin
        if (pipe_i.step) begin
            dst_q  <= {dst_q[WB_STAGE-1:1], ctl_i.dst};
            addr_q <= {addr_q[BUS_STAGE-1:2], ld_q[1] ? addr_a_i[18:2] : addr_s_i[18:2]};
            data_q <= {data_q[WB_STAGE-1:2], data_i};
        end else if (done) begin
            data_q[BUS_STAGE] <= bus_rdata_i;
        end
    end

    // Inputs that must not affect anything: the address bits that PBUS_REQ replaces by 0
    // and the sequence number of the packet.
    logic [2:0] unused_inputs;
    assign unused_inputs = {^{addr_a_i[19], addr_a_i[1:0]}, ^{addr_s_i[19], addr_s_i[1:0]},
                            ^pipe_i.seq};
endmodule
