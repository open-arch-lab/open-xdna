/* Port-only assertions for the processor bus unit. */
/* verilator lint_off UNUSEDSIGNAL */
module ct_pbus_sva (
    input logic clk,
    input logic rst_n,
    input ct_pkg::ct_pipe_t pipe_i,
    input ct_pkg::ct_tm_ctl_t ctl_i,
    input logic [19:0] addr_a_i,
    input logic [19:0] addr_s_i,
    input logic [31:0] data_i,
    input logic en_i,
    input logic quiesce_i,
    input logic bus_req_o,
    input logic bus_we_o,
    input logic [19:0] bus_addr_o,
    input logic [31:0] bus_wdata_o,
    input logic bus_ack_i,
    input logic [31:0] bus_rdata_i,
    input ct_pkg::ct_swr_t wr_o,
    input logic stall_o,
    input logic idle_o
);
    logic defined_q;
    logic initialized_q;
    logic seen_pbus_env_ack_q;
    logic seen_pbus_start_q;
    logic seen_pbus_req_q;
    logic seen_pbus_done_q;
    logic seen_pbus_stall_q;
    logic seen_pbus_wb_q;
    logic seen_pbus_quiesce_q;
    logic seen_pbus_idle_q;
    logic seen_pbus_rst_q;
    logic seen_pipe_iss_q;
    logic seen_pipe_seq_q;
    logic seen_pipe_opnd_hold_q;
    logic seen_pipe_no_spec_q;
    logic seen_pipe_stall_q;
    logic seen_pipe_idle_q;
    logic prev_rst_n_q;
    logic prev_bus_req_q;
    logic prev_bus_ack_q;
    logic prev_quiesce_q;
    logic prev_iss_q;
    logic prev_step_q;
    logic [19:0] prev_addr_a_q;
    logic [19:0] prev_addr_s_q;
    logic [31:0] prev_data_q;

    function automatic bit enabled(input string rule);
        string selected;
        begin
            selected = "";
            if ($value$plusargs("sva=%s", selected))
                enabled = selected == rule;
            else
                enabled = 1'b1;
        end
    endfunction

    wire stable_request = bus_req_o && prev_bus_req_q && rst_n && prev_rst_n_q;
    wire request_start = bus_req_o && !prev_bus_req_q && rst_n && prev_rst_n_q;
    wire ack_after_request = bus_ack_i && prev_bus_req_q && rst_n && prev_rst_n_q;

    always_ff @(posedge clk) begin
        if (!initialized_q) begin
            initialized_q <= 1'b1;
            defined_q <= 1'b0;
            seen_pbus_env_ack_q <= 1'b0;
            seen_pbus_start_q <= 1'b0;
            seen_pbus_req_q <= 1'b0;
            seen_pbus_done_q <= 1'b0;
            seen_pbus_stall_q <= 1'b0;
            seen_pbus_wb_q <= 1'b0;
            seen_pbus_quiesce_q <= 1'b0;
            seen_pbus_idle_q <= 1'b0;
            seen_pbus_rst_q <= 1'b0;
            seen_pipe_iss_q <= 1'b0;
            seen_pipe_seq_q <= 1'b0;
            seen_pipe_opnd_hold_q <= 1'b0;
            seen_pipe_no_spec_q <= 1'b0;
            seen_pipe_stall_q <= 1'b0;
            seen_pipe_idle_q <= 1'b0;
            prev_rst_n_q <= 1'b0;
            prev_bus_req_q <= 1'b0;
            prev_bus_ack_q <= 1'b0;
            prev_quiesce_q <= 1'b0;
            prev_iss_q <= 1'b0;
            prev_step_q <= 1'b0;
            prev_addr_a_q <= '0;
            prev_addr_s_q <= '0;
            prev_data_q <= '0;
        end else begin
            if (!rst_n)
                defined_q <= 1'b1;
            if (defined_q && rst_n && bus_ack_i && prev_bus_req_q)
                seen_pbus_env_ack_q <= 1'b1;
            if (defined_q && request_start)
                seen_pbus_start_q <= 1'b1;
            if (defined_q && stable_request)
                seen_pbus_req_q <= 1'b1;
            if (defined_q && ack_after_request)
                seen_pbus_done_q <= 1'b1;
            if (defined_q && rst_n && stall_o)
                seen_pbus_stall_q <= 1'b1;
            if (defined_q && rst_n && wr_o.we)
                seen_pbus_wb_q <= 1'b1;
            if (defined_q && rst_n && quiesce_i)
                seen_pbus_quiesce_q <= 1'b1;
            if (defined_q && rst_n && idle_o)
                seen_pbus_idle_q <= 1'b1;
            if (defined_q && !rst_n)
                seen_pbus_rst_q <= 1'b1;
            if (defined_q && rst_n && pipe_i.iss)
                seen_pipe_iss_q <= 1'b1;
            if (defined_q && rst_n && pipe_i.iss && prev_iss_q)
                seen_pipe_seq_q <= 1'b1;
            if (defined_q && rst_n && prev_rst_n_q && !prev_step_q)
                seen_pipe_opnd_hold_q <= 1'b1;
            if (defined_q && rst_n && bus_req_o)
                seen_pipe_no_spec_q <= 1'b1;
            if (defined_q && rst_n && stall_o)
                seen_pipe_stall_q <= 1'b1;
            if (defined_q && rst_n && idle_o)
                seen_pipe_idle_q <= 1'b1;
            prev_rst_n_q <= rst_n;
            prev_bus_req_q <= bus_req_o;
            prev_bus_ack_q <= bus_ack_i;
            prev_quiesce_q <= quiesce_i;
            prev_iss_q <= pipe_i.iss;
            prev_step_q <= pipe_i.step;
            prev_addr_a_q <= addr_a_i;
            prev_addr_s_q <= addr_s_i;
            prev_data_q <= data_i;
        end
    end

    a_PBUS_ENV_ACK: assert property (@(posedge clk)
        defined_q && enabled("PBUS_ENV_ACK") && bus_ack_i |->
        $past(bus_req_o) && !$past(bus_ack_i))
        else begin $display("SVA PBUS_ENV_ACK"); $fatal(1, "SVA PBUS_ENV_ACK"); end

    a_PBUS_START: assert property (@(posedge clk)
        defined_q && enabled("PBUS_START") && request_start |->
        $past(en_i && !quiesce_i))
        else begin $display("SVA PBUS_START"); $fatal(1, "SVA PBUS_START"); end

    a_PBUS_REQ: assert property (@(posedge clk)
        defined_q && enabled("PBUS_REQ") && stable_request |->
        bus_we_o == $past(bus_we_o) && bus_addr_o == $past(bus_addr_o) &&
        (!bus_we_o || bus_wdata_o == $past(bus_wdata_o)))
        else begin $display("SVA PBUS_REQ"); $fatal(1, "SVA PBUS_REQ"); end

    a_PBUS_DONE: assert property (@(posedge clk)
        defined_q && enabled("PBUS_DONE") && ack_after_request |=>
        !bus_req_o && !stall_o)
        else begin $display("SVA PBUS_DONE"); $fatal(1, "SVA PBUS_DONE"); end

    a_PBUS_STALL: assert property (@(posedge clk)
        defined_q && enabled("PBUS_STALL") && rst_n && stall_o |->
        !pipe_i.step)
        else begin $display("SVA PBUS_STALL"); $fatal(1, "SVA PBUS_STALL"); end

    a_PBUS_WB: assert property (@(posedge clk)
        defined_q && enabled("PBUS_WB") && rst_n && wr_o.we |->
        wr_o.dst.cls == ct_pkg::CT_RC_R && wr_o.stg == 4'd7)
        else begin $display("SVA PBUS_WB"); $fatal(1, "SVA PBUS_WB"); end

    a_PBUS_QUIESCE: assert property (@(posedge clk)
        defined_q && enabled("PBUS_QUIESCE") && rst_n && quiesce_i &&
        $past(quiesce_i) |-> !bus_req_o || $past(bus_req_o))
        else begin $display("SVA PBUS_QUIESCE"); $fatal(1, "SVA PBUS_QUIESCE"); end

    a_PBUS_IDLE: assert property (@(posedge clk)
        defined_q && enabled("PBUS_IDLE") && rst_n && bus_req_o |-> !idle_o)
        else begin $display("SVA PBUS_IDLE"); $fatal(1, "SVA PBUS_IDLE"); end

    a_PBUS_RST: assert property (@(posedge clk)
        defined_q && enabled("PBUS_RST") && rst_n && !$past(rst_n) |->
        !bus_req_o && !stall_o && !wr_o.we && idle_o)
        else begin $display("SVA PBUS_RST"); $fatal(1, "SVA PBUS_RST"); end

    a_PIPE_ISS: assert property (@(posedge clk)
        defined_q && enabled("PIPE_ISS") && rst_n && pipe_i.iss |->
        pipe_i.step)
        else begin $display("SVA PIPE_ISS"); $fatal(1, "SVA PIPE_ISS"); end

    a_PIPE_SEQ: assert property (@(posedge clk)
        defined_q && enabled("PIPE_SEQ") && rst_n && pipe_i.iss &&
        $past(pipe_i.iss) |-> pipe_i.seq == $past(pipe_i.seq) + 4'd1)
        else begin $display("SVA PIPE_SEQ"); $fatal(1, "SVA PIPE_SEQ"); end

    a_PIPE_OPND_HOLD: assert property (@(posedge clk)
        defined_q && enabled("PIPE_OPND_HOLD") && rst_n &&
        $past(rst_n && !pipe_i.step) |->
        addr_a_i == $past(addr_a_i) && addr_s_i == $past(addr_s_i) &&
        data_i == $past(data_i))
        else begin $display("SVA PIPE_OPND_HOLD"); $fatal(1, "SVA PIPE_OPND_HOLD"); end

    a_PIPE_NO_SPEC: assert property (@(posedge clk)
        defined_q && enabled("PIPE_NO_SPEC") && rst_n && bus_req_o |->
        !idle_o)
        else begin $display("SVA PIPE_NO_SPEC"); $fatal(1, "SVA PIPE_NO_SPEC"); end

    a_PIPE_STALL: assert property (@(posedge clk)
        defined_q && enabled("PIPE_STALL") && rst_n && stall_o |->
        !pipe_i.step)
        else begin $display("SVA PIPE_STALL"); $fatal(1, "SVA PIPE_STALL"); end

    a_PIPE_IDLE: assert property (@(posedge clk)
        defined_q && enabled("PIPE_IDLE") && rst_n && idle_o |->
        !bus_req_o)
        else begin $display("SVA PIPE_IDLE"); $fatal(1, "SVA PIPE_IDLE"); end

    final begin
        if (enabled("PBUS_ENV_ACK") && !seen_pbus_env_ack_q) begin
            $display("SVA PBUS_ENV_ACK"); $fatal(1, "SVA PBUS_ENV_ACK");
        end
        if (enabled("PBUS_START") && !seen_pbus_start_q) begin
            $display("SVA PBUS_START"); $fatal(1, "SVA PBUS_START");
        end
        if (enabled("PBUS_REQ") && !seen_pbus_req_q) begin
            $display("SVA PBUS_REQ"); $fatal(1, "SVA PBUS_REQ");
        end
        if (enabled("PBUS_DONE") && !seen_pbus_done_q) begin
            $display("SVA PBUS_DONE"); $fatal(1, "SVA PBUS_DONE");
        end
        if (enabled("PBUS_STALL") && !seen_pbus_stall_q) begin
            $display("SVA PBUS_STALL"); $fatal(1, "SVA PBUS_STALL");
        end
        if (enabled("PBUS_WB") && !seen_pbus_wb_q) begin
            $display("SVA PBUS_WB"); $fatal(1, "SVA PBUS_WB");
        end
        if (enabled("PBUS_QUIESCE") && !seen_pbus_quiesce_q) begin
            $display("SVA PBUS_QUIESCE"); $fatal(1, "SVA PBUS_QUIESCE");
        end
        if (enabled("PBUS_IDLE") && !seen_pbus_idle_q) begin
            $display("SVA PBUS_IDLE"); $fatal(1, "SVA PBUS_IDLE");
        end
        if (enabled("PBUS_RST") && !seen_pbus_rst_q) begin
            $display("SVA PBUS_RST"); $fatal(1, "SVA PBUS_RST");
        end
        if (enabled("PIPE_ISS") && !seen_pipe_iss_q) begin
            $display("SVA PIPE_ISS"); $fatal(1, "SVA PIPE_ISS");
        end
        if (enabled("PIPE_SEQ") && !seen_pipe_seq_q) begin
            $display("SVA PIPE_SEQ"); $fatal(1, "SVA PIPE_SEQ");
        end
        if (enabled("PIPE_OPND_HOLD") && !seen_pipe_opnd_hold_q) begin
            $display("SVA PIPE_OPND_HOLD"); $fatal(1, "SVA PIPE_OPND_HOLD");
        end
        if (enabled("PIPE_NO_SPEC") && !seen_pipe_no_spec_q) begin
            $display("SVA PIPE_NO_SPEC"); $fatal(1, "SVA PIPE_NO_SPEC");
        end
        if (enabled("PIPE_STALL") && !seen_pipe_stall_q) begin
            $display("SVA PIPE_STALL"); $fatal(1, "SVA PIPE_STALL");
        end
        if (enabled("PIPE_IDLE") && !seen_pipe_idle_q) begin
            $display("SVA PIPE_IDLE"); $fatal(1, "SVA PIPE_IDLE");
        end
    end
endmodule

bind ct_pbus ct_pbus_sva ct_pbus_sva_i (.*);
