/* verilator lint_off IMPORTSTAR */
import ct_pkg::*;
/* verilator lint_on IMPORTSTAR */

module ct_pbus(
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
        logic captured;
        logic [19:0] addr_a;
        logic [19:0] addr_s;
        logic [31:0] data;
        logic done;
        logic [31:0] read_data;
    } stage_t;

    stage_t stages [0:6];
    logic txn_valid;
    logic txn_done;
    logic quiesce_prev;
    logic fault21_hold_q;
    logic [2:0] index;
    wire unused_pipe = ^pipe_i.seq;

    function automatic bit fault_active(input logic [5:0] number);
        logic [5:0] selected_number;
        begin
            selected_number = 0;
`ifdef CT_PBUS_FAULT_BANK
            fault_active = $value$plusargs("fault=%d", selected_number) &&
                           selected_number == number;
`else
            fault_active = (number == selected_number) && 1'b0;
`endif
        end
    endfunction

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            for (index = 0; index < 7; index = index + 1)
                if (!fault_active(31))
                    stages[index] <= '0;
            if (!fault_active(30))
                txn_valid <= 1'b0;
            txn_done <= 1'b0;
            quiesce_prev <= quiesce_i;
            fault21_hold_q <= 1'b0;
        end else begin
            if (stages[0].valid && (stages[0].ld || stages[0].st) &&
                !stages[0].captured) begin
                stages[0].addr_a <= addr_a_i ^
                                    (fault_active(24) ? 20'h10000 : 20'h0);
                stages[0].addr_s <= addr_s_i ^
                                    (fault_active(25) ? 20'h00800 : 20'h0);
                stages[0].data <= data_i ^
                                  (fault_active(26) ? 32'h00000001 : 32'h0);
                stages[0].captured <= 1'b1;
            end
            if (stages[4].valid && (stages[4].ld || stages[4].st) &&
                !txn_valid && en_i && (!quiesce_i || fault_active(32))) begin
                txn_valid <= 1'b1;
                txn_done <= 1'b0;
            end
            if (txn_valid && bus_ack_i) begin
                txn_done <= 1'b1;
                stages[4].done <= 1'b1;
                stages[4].read_data <= bus_rdata_i ^
                                       (fault_active(22) ? 32'h00000001 : 32'h0);
                if (fault_active(21))
                    fault21_hold_q <= 1'b1;
            end
            if (pipe_i.step) begin
                if (stages[4].done)
                    txn_valid <= 1'b0;
                for (index = 6; index > 0; index = index - 1)
                    stages[index] <= stages[index - 1];
                if (stages[0].valid && (stages[0].ld || stages[0].st)) begin
                    stages[1].captured <= 1'b1;
                    if (stages[0].captured) begin
                        stages[1].addr_a <= stages[0].addr_a;
                        stages[1].addr_s <= stages[0].addr_s;
                        stages[1].data <= stages[0].data;
                    end else begin
                        stages[1].addr_a <= addr_a_i;
                        stages[1].addr_s <= addr_s_i;
                        stages[1].data <= data_i;
                    end
                end
                stages[0] <= '0;
                if (pipe_i.iss) begin
                    stages[0].valid <= 1'b1;
                    stages[0].ld <= fault_active(27) ? ctl_i.st : ctl_i.ld;
                    stages[0].st <= fault_active(27) ? ctl_i.ld : ctl_i.st;
                    stages[0].dst <= ctl_i.dst ^
                                     (fault_active(28) ? 5'b00001 : 5'b00000);
                end
            end
            quiesce_prev <= quiesce_i;
        end
    end

    always_comb begin
        bus_req_o = txn_valid && !txn_done;
        bus_we_o = 1'b0;
        bus_addr_o = '0;
        bus_wdata_o = '0;
        stall_o = stages[4].valid && (stages[4].ld || stages[4].st) &&
                  !stages[4].done;
        idle_o = !bus_req_o &&
                 (!(stages[0].valid && (stages[0].ld || stages[0].st) &&
                    !stages[0].done) &&
                  !(stages[1].valid && (stages[1].ld || stages[1].st) &&
                    !stages[1].done) &&
                  !(stages[2].valid && (stages[2].ld || stages[2].st) &&
                    !stages[2].done) &&
                  !(stages[3].valid && (stages[3].ld || stages[3].st) &&
                    !stages[3].done) &&
                  !(stages[4].valid && (stages[4].ld || stages[4].st) &&
                    !stages[4].done) || quiesce_prev ||
                  (unused_pipe && 1'b0));
        wr_o = '0;
        if (bus_req_o) begin
            bus_we_o = stages[4].st;
            bus_addr_o = (stages[4].ld ? stages[4].addr_a : stages[4].addr_s);
            bus_addr_o[19] = 1'b0;
            bus_addr_o[1:0] = 2'b00;
            if (stages[4].st)
                bus_wdata_o = stages[4].data;
        end
        if (stages[6].valid && stages[6].ld && stages[6].done) begin
            wr_o.we = 1'b1;
            wr_o.dst.cls = CT_RC_R;
            wr_o.dst.idx = stages[6].dst;
            wr_o.data = stages[6].read_data;
            wr_o.stg = 4'd7;
        end
        if (fault_active(1) && bus_req_o)
            bus_req_o = 1'b0;
        if (fault_active(2) && rst_n && !bus_req_o && !bus_ack_i)
            bus_req_o = 1'b1;
        if (fault_active(3) && bus_req_o)
            bus_we_o = !bus_we_o;
        if (fault_active(4) && bus_req_o)
            bus_addr_o[0] = !bus_addr_o[0];
        if (fault_active(5) && bus_req_o)
            bus_addr_o[19] = 1'b1;
        if (fault_active(6) && bus_req_o && bus_we_o)
            bus_wdata_o[0] = !bus_wdata_o[0];
        if (fault_active(7))
            wr_o.we = !wr_o.we;
        if (fault_active(8) && wr_o.we)
            wr_o.dst.idx[0] = !wr_o.dst.idx[0];
        if (fault_active(9) && wr_o.we)
            wr_o.data[0] = !wr_o.data[0];
        if (fault_active(10) && wr_o.we)
            wr_o.stg[0] = !wr_o.stg[0];
        if (fault_active(11) && stall_o)
            stall_o = 1'b0;
        if (fault_active(12) && rst_n && pipe_i.step)
            stall_o = 1'b1;
        if (fault_active(13) && !bus_req_o)
            idle_o = !idle_o;
        if (fault_active(14) && bus_req_o)
            idle_o = 1'b1;
        if (fault_active(15) && bus_req_o && !bus_we_o)
            bus_addr_o = addr_s_i & 20'h7ffff;
        if (fault_active(16) && bus_req_o && bus_we_o)
            bus_addr_o = addr_a_i & 20'h7ffff;
        if (fault_active(17) && bus_req_o)
            bus_addr_o[19] = addr_a_i[19];
        if (fault_active(18) && bus_req_o)
            bus_addr_o[1:0] = 2'b01;
        if (fault_active(19) && rst_n && !bus_req_o && quiesce_i)
            bus_req_o = 1'b1;
        if (fault_active(20) && rst_n && !bus_req_o && !en_i &&
            !quiesce_i && pipe_i.step)
            bus_req_o = 1'b1;
        if (fault_active(21) && fault21_hold_q)
            bus_req_o = 1'b1;
        if (fault_active(23) && bus_req_o && !bus_we_o)
            bus_addr_o[2] = !bus_addr_o[2];
        if (fault_active(29) && wr_o.we)
            wr_o.we = 1'b0;
        if (fault_active(33) && quiesce_i && !bus_req_o && !quiesce_prev)
            idle_o = 1'b0;
        if (fault_active(34) && stages[6].valid && stages[6].st &&
            stages[6].done) begin
            wr_o.we = 1'b1;
            wr_o.dst.cls = CT_RC_R;
            wr_o.dst.idx = stages[6].dst;
            wr_o.data = stages[6].data;
            wr_o.stg = 4'd7;
        end
    end
endmodule
