// History is built entirely from pins. Do not disable on rst_n: a response
// on the first reset cycle must still be checked against the previous cycle.
module ct_lock_sva import oxd_pkg::*; (
    input logic clk,
    input logic rst_n,
    input oxd_lock_req_t [7:0] lk_req_i,
    input logic [7:0] lk_gnt_o,
    input logic [7:0] lk_pend_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    input logic cfg_ack_o,
    input logic [31:0] cfg_rdata_o
);
    logic [9:0][31:0] hits;
    logic [3:0][31:0] errors;
    logic [9:0] fire;
    logic defined_q;
    logic [7:0] req, prev_req;
    oxd_lock_req_t [7:0] prev_ports;
    logic pending;
    logic [52:0] saved_cfg;
    logic [3:0] cfg_age;
    logic [7:0] completed, due, next_due;
    logic [7:0][4:0] age, writes;
    logic hold_ok, op_ok, distinct_ids;
    wire [52:0] access = {cfg_we_i, cfg_addr_i, cfg_wdata_i};
    wire in_window = cfg_addr_i[19:14] == 6'h10;
    wire address_ok = (in_window || (cfg_addr_i >= 20'h1f000 &&
                       cfg_addr_i <= 20'h1f12f)) && cfg_addr_i[1:0] == 0;
    wire cfg_hold_ok = cfg_req_i && access == saved_cfg;
    wire new_cfg = rst_n && cfg_req_i && !cfg_ack_o && !pending;
    wire direct = new_cfg && cfg_we_i && cfg_addr_i[19:8] == 12'h1f0 &&
                  cfg_addr_i[3:0] == 0;
    wire window_read = pending && !saved_cfg[52] && saved_cfg[51:46] == 6'h10;

    initial begin
        hits = '0;
        errors = '0;
        defined_q = 0;
        prev_req = 0;
        prev_ports = '0;
        pending = 0;
        saved_cfg = '0;
        cfg_age = 0;
        completed = '0;
        due = '0;
        age = '0;
        writes = '0;
    end

    always_comb begin
        hold_ok = 1;
        op_ok = 1;
        distinct_ids = 1;
        for (int i = 0; i < 8; i++) begin
            req[i] = lk_req_i[i].req;
            if (req[i] && prev_req[i] && lk_req_i[i] != prev_ports[i])
                hold_ok = 0;
            if (req[i] && !(lk_req_i[i].op inside {OXD_LOCK_REL, OXD_LOCK_ACQ}))
                op_ok = 0;
            for (int j = 0; j < i; j++)
                if (lk_gnt_o[i] && lk_gnt_o[j] && prev_ports[i].id == prev_ports[j].id)
                    distinct_ids = 0;
            // age counts earlier beats of this request. A write on the
            // current beat extends the soft deadline but never the hard one.
            next_due[i] = rst_n && req[i] && lk_req_i[i].op == OXD_LOCK_REL &&
                !completed[i] && !lk_gnt_o[i] &&
                (age[i] >= 15 || (age[i] >= 8 + writes[i] &&
                !(direct && cfg_addr_i[7:4] == lk_req_i[i].id)));
        end
    end

    assign fire[0] = rst_n && |(req & prev_req);
    assign fire[1] = rst_n && |req;
    assign fire[2] = rst_n && pending;
    assign fire[3] = rst_n && cfg_req_i;
    assign fire[4] = defined_q;
    assign fire[5] = defined_q && $countones(lk_gnt_o) >= 2;
    assign fire[6] = defined_q && |due;
    assign fire[7] = defined_q && window_read && cfg_age >= 9;
    assign fire[8] = defined_q && (pending || cfg_ack_o);
    assign fire[9] = defined_q && !(pending && cfg_ack_o && !saved_cfg[52]);

    wire violation = (fire[0] && !hold_ok) || (fire[1] && !op_ok) ||
                     (fire[2] && !cfg_hold_ok) || (fire[3] && !address_ok);

    always_ff @(posedge clk) begin
        for (int i = 0; i < 10; i++)
            if (fire[i]) hits[i] <= hits[i] + 1;
        prev_req <= rst_n ? req : 0;
        prev_ports <= lk_req_i;
        if (!rst_n || violation || !defined_q) begin
            defined_q <= !rst_n;
            pending <= 0;
            completed <= '0;
            due <= '0;
            age <= '0;
            writes <= '0;
            cfg_age <= 0;
        end else begin
            if (new_cfg) begin
                pending <= 1;
                saved_cfg <= access;
                cfg_age <= 1;
            end else if (cfg_ack_o) begin
                pending <= 0;
            end else if (pending) begin
                cfg_age <= cfg_age + 1;
            end
            completed <= req & (completed | lk_gnt_o);
            due <= next_due;
            for (int i = 0; i < 8; i++) begin
                if (!req[i] || completed[i] || lk_gnt_o[i]) begin
                    age[i] <= 0;
                    writes[i] <= 0;
                end else if (lk_req_i[i].op == OXD_LOCK_REL) begin
                    age[i] <= age[i] + 1;
                    if (direct && cfg_addr_i[7:4] == lk_req_i[i].id)
                        writes[i] <= writes[i] + 1;
                end
            end
        end
    end

    // Record failures in the action blocks themselves. Cocotb fails any
    // unexpected count and can keep clocking through a planned violation.
    a_LOCK_ENV_HOLD: assert property (@(posedge clk) fire[0] |-> hold_ok)
        else begin
            $display("SVA ERROR LOCK_ENV_HOLD changed request");
            errors[0] <= errors[0] + 1;
        end
    a_LOCK_ENV_OP: assert property (@(posedge clk) fire[1] |-> op_ok)
        else begin
            $display("SVA ERROR LOCK_ENV_OP invalid operation");
            errors[1] <= errors[1] + 1;
        end
    a_CFG_ENV_HOLD: assert property (@(posedge clk) fire[2] |-> cfg_hold_ok)
        else begin
            $display("SVA ERROR CFG_ENV_HOLD dropped or changed access");
            errors[2] <= errors[2] + 1;
        end
    a_CFG_ENV_ADDR: assert property (@(posedge clk) fire[3] |-> address_ok)
        else begin
            $display("SVA ERROR CFG_ENV_ADDR invalid offset");
            errors[3] <= errors[3] + 1;
        end
    a_LOCK_PEND: assert property (@(posedge clk) fire[4] |-> lk_pend_o == prev_req)
        else $fatal(1, "SVA LOCK_PEND incorrect pending mask");
    a_LOCK_GNT_EXCL: assert property (@(posedge clk) fire[5] |-> distinct_ids)
        else $fatal(1, "SVA LOCK_GNT_EXCL duplicate lock in grants");
    a_LOCK_REL_BOUND: assert property (@(posedge clk) fire[6] |-> (lk_gnt_o & due) == due)
        else $fatal(1, "SVA LOCK_REL_BOUND missing release grant");
    a_LOCK_WIN_BOUND: assert property (@(posedge clk) fire[7] |-> cfg_ack_o)
        else $fatal(1, "SVA LOCK_WIN_BOUND no response at age 9");
    a_CFG_ACK: assert property (@(posedge clk) fire[8] |->
        pending && (window_read || cfg_ack_o))
        else $fatal(1, "SVA CFG_ACK missing fixed or unsolicited response");
    a_CFG_RDATA: assert property (@(posedge clk) fire[9] |-> cfg_rdata_o == 0)
        else $fatal(1, "SVA CFG_RDATA data outside read response");
endmodule

bind ct_lock ct_lock_sva pin_checks (.*);
