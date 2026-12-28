/* verilator lint_off IMPORTSTAR */
/* verilator lint_off UNUSEDSIGNAL */
import ct_pkg::*;

module ct_pbus (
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
    typedef struct packed {
        logic valid;
        logic ld;
        logic st;
        logic [4:0] dst;
        logic [19:0] addr_a;
        logic [19:0] addr_s;
        logic [31:0] data;
        logic done;
        logic [31:0] rdata;
    } stage_t;
    stage_t [7:1] stage_q;
    logic active_q;
    logic active_we_q;
    logic [19:0] active_addr_q;
    logic [31:0] active_wdata_q;
    logic quiesce_prev_q;

    function automatic logic is_tm(input stage_t item);
        is_tm = item.valid && (item.ld || item.st);
    endfunction

    always_comb begin
        bus_req_o = active_q;
        bus_we_o = active_q && active_we_q;
        bus_addr_o = {1'b0, active_addr_q[18:2], 2'b00};
        bus_wdata_o = active_wdata_q;
        stall_o = is_tm(stage_q[5]) && !stage_q[5].done;
        idle_o = !active_q;
        for (int n = 1; n <= 7; n++)
            if (is_tm(stage_q[n]) && !stage_q[n].done)
                idle_o = 1'b0;
        if (quiesce_prev_q && !bus_req_o)
            idle_o = 1'b1;
        wr_o = '0;
        if (stage_q[7].valid && stage_q[7].ld && stage_q[7].done) begin
            wr_o.we = 1'b1;
            wr_o.dst.cls = CT_RC_R;
            wr_o.dst.idx = stage_q[7].dst;
            wr_o.data = stage_q[7].rdata;
            wr_o.stg = 4'd7;
        end
`ifdef BUG_START_DELAY
        if (stage_q[5].addr_a[0])
            bus_req_o = 1'b0;
`endif
`ifdef BUG_REQ_ADDR
        if (bus_req_o && active_addr_q[0])
            bus_addr_o[2] = ~bus_addr_o[2];
`endif
`ifdef BUG_REQ_WE
        if (bus_req_o && active_addr_q[0])
            bus_we_o = ~bus_we_o;
`endif
`ifdef BUG_REQ_DATA
        if (bus_req_o && active_addr_q[1])
            bus_wdata_o[0] = ~bus_wdata_o[0];
`endif
`ifdef BUG_REQ_CHANGE
        if (bus_req_o)
            bus_addr_o[0] = en_i;
`endif
`ifdef BUG_REQ_DROP
        if (bus_req_o && bus_ack_i)
            bus_addr_o[0] = 1'b1;
`endif
`ifdef BUG_STALL_LATE
        stall_o = active_q;
`endif
`ifdef BUG_STALL_EARLY
        if (stage_q[5].valid)
            stall_o = 1'b1;
`endif
`ifdef BUG_IDLE_PENDING
        idle_o = !active_q;
`endif
`ifdef BUG_IDLE_QUIESCE
        if (quiesce_i)
            idle_o = 1'b0;
`endif
`ifdef BUG_WB_DATA
        if (wr_o.we && stage_q[7].dst[0])
            wr_o.data[0] = ~wr_o.data[0];
`endif
`ifdef BUG_WB_DST
        if (wr_o.we && stage_q[7].dst[0])
            wr_o.dst.idx = wr_o.dst.idx + 1'b1;
`endif
`ifdef BUG_RST_REQ
        if (!rst_n)
            bus_req_o = 1'b1;
`endif
`ifdef BUG_RST_IDLE
        if (!rst_n)
            idle_o = 1'b0;
`endif
    end

    always_ff @(posedge clk) begin
        quiesce_prev_q <= quiesce_i;
        if (!rst_n) begin
            active_q <= 1'b0;
            active_we_q <= 1'b0;
            active_addr_q <= '0;
            active_wdata_q <= '0;
            quiesce_prev_q <= quiesce_i;
            for (int n = 1; n <= 7; n++)
                stage_q[n] <= '0;
        end else begin
            if (active_q && bus_ack_i) begin
`ifdef BUG_DONE_REPEAT
                if (!active_addr_q[0])
                    active_q <= 1'b0;
`else
                active_q <= 1'b0;
`endif
                stage_q[5].done <= 1'b1;
                stage_q[5].rdata <= bus_rdata_i;
            end else if (!active_q && is_tm(stage_q[5]) && !stage_q[5].done &&
`ifdef BUG_START_EN
                (!quiesce_i)
`else
                en_i && !quiesce_i
`endif
) begin
                active_q <= 1'b1;
                active_we_q <= stage_q[5].st;
                active_addr_q <= stage_q[5].st ? stage_q[5].addr_s : stage_q[5].addr_a;
                active_wdata_q <= stage_q[5].data;
            end
`ifdef BUG_DONE_EARLY
            if (active_q && !en_i)
                active_q <= 1'b0;
`endif
`ifdef BUG_QUIESCE_START
            if (!active_q && is_tm(stage_q[5]) && !stage_q[5].done && en_i && quiesce_i) begin
                active_q <= 1'b1;
                active_we_q <= stage_q[5].st;
                active_addr_q <= stage_q[5].st ? stage_q[5].addr_s : stage_q[5].addr_a;
                active_wdata_q <= stage_q[5].data;
            end
`endif
`ifdef BUG_QUIESCE_ACTIVE
            if (active_q && quiesce_i)
                active_q <= 1'b0;
`endif
            if (pipe_i.step) begin
                for (int n = 7; n > 1; n--)
                    stage_q[n] <= stage_q[n-1];
                stage_q[1] <= '0;
                if (stage_q[1].valid) begin
                    stage_q[2].addr_a <= addr_a_i;
                    stage_q[2].addr_s <= addr_s_i;
                    stage_q[2].data <= data_i;
                end
                if (pipe_i.iss && (ctl_i.ld || ctl_i.st)) begin
                    stage_q[1].valid <= 1'b1;
                    stage_q[1].ld <= ctl_i.ld;
                    stage_q[1].st <= ctl_i.st;
                    stage_q[1].dst <= ctl_i.dst;
                    stage_q[1].done <= 1'b0;
                end
            end
        end
    end
endmodule
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on IMPORTSTAR */
