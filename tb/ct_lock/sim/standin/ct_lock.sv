// Behavioral test double. One serial scan per lock, including the window.
// CT_LOCK_FAULT selects a single fault by number. The regression can also
// compile the bank once and select one number per process with +fault=N.
module ct_lock import oxd_pkg::*; (
    input  logic clk,
    input  logic rst_n,
    input  oxd_lock_req_t [7:0] lk_req_i,
    output logic [7:0] lk_gnt_o,
    output logic [7:0] lk_pend_o,
    input  logic cfg_req_i,
    input  logic cfg_we_i,
    input  logic [19:0] cfg_addr_i,
    input  logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic lk_err_o
);
`ifdef CT_LOCK_FAULT
    // The cocotb runner quotes DEFINE values, while lint passes integers.
    int FAULT;
    initial begin
        string choice;
        choice = string'(`CT_LOCK_FAULT);
        FAULT = int'(`CT_LOCK_FAULT);
        if (FAULT > 32) FAULT = choice.atoi();
        if (FAULT < 1 || FAULT > 32) $fatal(1, "Invalid CT_LOCK_FAULT");
    end
`elsif CT_LOCK_FAULT_BANK
    int FAULT;
    initial if (!$value$plusargs("fault=%d", FAULT)) FAULT = 0;
`else
    localparam int FAULT = 0;
`endif

    typedef struct packed {
        logic [15:0][5:0] count;
        logic [15:0][3:0] start;
        logic [15:0] high, low;
        logic [7:0] served, grant, pend;
        logic ack;
        logic [31:0] data;
        // Extra history used only by the fault bank.
        logic after_reset, event_bit;
        logic [4:0] wait0;
        logic [7:0] blocked;
    } state_t;
    state_t q, d;

    // Exercise unknown startup even under a runner with zero initialization.
    initial begin
        for (int bitno = 0; bitno < $bits(q); bitno++)
            q[bitno] = 1'($urandom);
    end

    function automatic int operand(input logic signed [6:0] v);
        return int'(v);
    endfunction

    function automatic logic ready(input oxd_lock_op_e op, input logic [6:0] val, input int v);
        if (op == OXD_LOCK_REL) return 1;
        if (FAULT == 20 && operand(val) == -64) return 1;
        if (val[6]) return v + operand(val) >= 0;
        return v == operand(val);
    endfunction

    always_comb begin
        oxd_lock_req_t [8:0] requests;
        logic selected, window, value_reg, replay;
        int reg_num;
        d = q;
        d.data = 0;
        d.grant = 0;
        d.after_reset = 0;
        d.blocked = 0;
        d.wait0 = lk_req_i[0].req && !q.served[0] ? q.wait0 + 1 : 0;
        selected = cfg_req_i && !q.ack;
        window = cfg_addr_i >= 20'h40000 && cfg_addr_i <= 20'h43fff;
        value_reg = cfg_addr_i[19:8] == 12'h1f0 && cfg_addr_i[3:0] == 0;
        reg_num = int'(cfg_addr_i[7:4]);
        replay = cfg_req_i && q.ack && !cfg_we_i && window &&
                 ((FAULT == 15 && q.data == 0) || (FAULT == 28 && q.data == 1));
        requests[7:0] = lk_req_i;
        for (int k = 0; k < 8; k++) begin
            d.pend[k] = lk_req_i[k].req;
            d.served[k] = q.served[k] && lk_req_i[k].req;
            requests[k].req = lk_req_i[k].req && (!q.served[k] ||
                (FAULT == 8 && lk_req_i[k].op == OXD_LOCK_REL && !q.grant[k]));
            if (FAULT == 9 && q.blocked[k] && !lk_req_i[k].req) d.grant[k] = 1;
            if (FAULT == 10 && q.served[k]) d.pend[k] = 0;
        end
        requests[8] = '{
            req: (selected && window && (!cfg_we_i || FAULT == 16)) || replay,
            id: cfg_addr_i[13:10],
            op: cfg_addr_i[9] ? OXD_LOCK_ACQ : OXD_LOCK_REL,
            val: cfg_addr_i[8:2],
            tag: 0
        };
        // An unready window defaults to a failed response. A ready one
        // must win the scan before it can respond.
        d.ack = selected;
        if (selected && window && !cfg_we_i &&
            ready(requests[8].op, requests[8].val, int'(q.count[requests[8].id]))) d.ack = 0;
        if (selected && !cfg_we_i) begin
            if (value_reg) d.data = int'(q.count[reg_num]);
            if (cfg_addr_i == 20'h1f120) d.data = int'(q.high);
            if (cfg_addr_i == 20'h1f128) d.data = int'(q.low);
            if (FAULT == 17 && cfg_addr_i == 20'h1f12c) d.data = 1;
            if (FAULT == 30 && cfg_addr_i == 20'h1f104) d.data = int'(q.event_bit);
        end
        if (selected && cfg_we_i) begin
            if (cfg_addr_i == 20'h1f120) d.high &= ~cfg_wdata_i[15:0];
            if (cfg_addr_i == 20'h1f128) d.low &= ~cfg_wdata_i[15:0];
            if (FAULT == 29) d.data = 1;
            if (FAULT == 30 && cfg_addr_i == 20'h1f104) d.event_bit = cfg_wdata_i[0];
        end
        for (int n = 0; n < 16; n++) begin
            logic picked;
            picked = 0;
            if (selected && cfg_we_i && value_reg && n == reg_num) begin
                d.count[n] = cfg_wdata_i[5:0];
                if (FAULT == 13 && |cfg_wdata_i[31:16]) d.count[n][5] = 0;
                picked = FAULT != 6;
            end
            for (int offset = 0; offset < 9; offset++) begin
                int i, sum;
                oxd_lock_req_t p;
                i = ((FAULT == 4 ? 0 : int'(q.start[n])) + offset) % 9;
                p = requests[i];
                if (FAULT == 11 && p.tag == 15) p.req = 0;
                sum = int'(q.count[n]) + operand(p.val);
                if (p.req && int'(p.id) == n) begin
                    if (!ready(p.op, p.val, int'(q.count[n]))) begin
                        if (i < 8) d.blocked[i] = 1;
                        if (FAULT == 19) picked = 1;
                    end else if (!picked || (FAULT == 3 && i == 8)) begin
                        picked = 1;
                        d.start[n] = 4'((i + 1) % 9);
                        if (FAULT == 2 && operand(p.val) == 0 && p.op == OXD_LOCK_REL)
                            d.start[n] = q.start[n];
                        if (p.op == OXD_LOCK_REL || p.val[6]) d.count[n] = sum[5:0];
                        if (p.op == OXD_LOCK_REL) begin
                            if (sum < 0) d.low[n] = 1;
                            if (sum > 63 && !(FAULT == 1 && sum == 126)) d.high[n] = 1;
                        end
                        if (i == 8) begin
                            if (selected && !cfg_we_i && !(FAULT == 23 && &q.served)) begin
                                d.ack = 1;
                                d.data = 1;
                            end
                        end else begin
                            d.grant[i] = 1;
                            d.served[i] = 1;
                            if (FAULT == 7 && i == 5 && p.op == OXD_LOCK_ACQ) d.grant[i] = 0;
                            if (i == 0 && ((FAULT == 22 && q.wait0 == 8) ||
                                           (FAULT == 31 && q.wait0 == 9) ||
                                           (FAULT == 32 && q.wait0 == 15))) d.grant[i] = 0;
                        end
                    end
                end
            end
        end
        if (FAULT == 5 && &d.grant) d.grant[7] = 0;
        if (FAULT == 12 && selected && !cfg_we_i && value_reg)
            d.data = int'(d.count[reg_num]);
        if (FAULT == 14 && selected && cfg_we_i && cfg_addr_i == 20'h1f120)
            d.high &= ~cfg_wdata_i[15:0];
        if (FAULT == 21 && d.grant[0] && requests[1].req &&
            requests[1].id == requests[0].id) d.grant[1] = 1;
        if (FAULT == 26 && q.after_reset) d.grant = 0;
        if (FAULT == 27 && q.ack) d.ack = 1;
        if (!rst_n) begin
            d = '0;
            d.after_reset = 1;
            if (FAULT == 24) d.low[0] = 1;
        end
    end

    always_ff @(posedge clk) q <= d;
    assign lk_gnt_o = (FAULT == 25 && !rst_n) ? 0 : q.grant;
    assign lk_pend_o = q.pend;
    assign cfg_ack_o = q.ack;
    assign cfg_rdata_o = q.data;
    assign lk_err_o = |q.high || (FAULT != 18 && |q.low);
endmodule
