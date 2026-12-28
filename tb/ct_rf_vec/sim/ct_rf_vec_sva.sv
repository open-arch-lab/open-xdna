// Independent port-history checker. No design state is referenced.
module ct_rf_vec_sva import ct_pkg::*; (
    input logic clk, rst_n,
    input ct_pipe_t pipe_i,
    input ct_vrd_t rd_i,
    input ct_vmov_ctl_t vmov_i,
    input ct_vwr_t [8:0] wr_i,
    input ct_vop_t op_o,
    input logic wb_conflict_o, rd_conflict_o
);
    string selected;
    initial if (!$value$plusargs("sva=%s", selected)) selected = "";

    function automatic logic enabled(input string name);
        return selected == "" || selected == name;
    endfunction

    function automatic logic legal(input ct_vsel_t s);
        case (s.file)
            CT_VF_X: return s.idx < 12 && !(s.idx[0] && |s.mask[3:2]);
            CT_VF_CM: return s.idx < 9;
            CT_VF_Q: return s.idx < 4 && s.mask == 1;
            default: return 0;
        endcase
    endfunction

    function automatic logic fits(input ct_vsel_t s, input int n);
        return legal(s) && |s.mask && $countones(s.mask) <= n;
    endfunction

    function automatic logic view_ok(input ct_vsel_t s, input logic byp);
        return legal(s) && byp == (s.file == CT_VF_X && s.mask inside {1, 3}) &&
            (s.file == CT_VF_Q ||
             (s.file == CT_VF_X && s.mask inside {1, 2, 3}) ||
             (s.file == CT_VF_CM && s.mask inside {1, 2, 4, 8, 3, 12, 15}));
    endfunction

    function automatic logic port_ok(input int p, input logic we, input logic [3:0] stage, input ct_vsel_t dest);
        if (!we) return 1;
        if (!legal(dest)) return 0;
        case (p)
            0: return stage == 7;
            1: return stage == 7 && dest.file != CT_VF_Q;
            2, 5: return dest.file == CT_VF_X && stage inside {2, 4};
            3, 4: return dest.file == CT_VF_X && stage == 7;
            6: return dest.file == CT_VF_CM && stage inside {5, 6};
            7: return dest.file == CT_VF_CM && stage inside {2, 3};
            8: return dest.file == CT_VF_CM && stage inside {7, 9};
            default: return 0;
        endcase
    endfunction

    // Physical coordinates: X in bits 0..23, Q 24..27, CM 28..63.
    function automatic logic [63:0] slices(input ct_vsel_t s);
        case (s.file)
            CT_VF_X: return 64'(s.mask) << (2 * s.idx);
            CT_VF_Q: return 64'd1 << (24 + int'(s.idx));
            CT_VF_CM: return 64'(s.mask) << (28 + 4 * s.idx);
            default: return 0;
        endcase
    endfunction

    function automatic logic [2:0] group_id(input int p, input logic [1:0] file);
        if (file == CT_VF_Q) return 0;
        if (file == CT_VF_CM) return p == 6 ? 3'd4 : 3'd5;
        if (p <= 2) return 1;
        if (p <= 4) return 2;
        return 3;
    endfunction

    bit started, invalid, prev_reset, held;
    bit [3:0] seq;
    bit [9:1] valid;
    ct_vrd_t rd [1:7];
    ct_vmov_ctl_t mv1;
    ct_vsel_t dst2;
    bit move2, byp2;
    ct_vwr_t [8:0] prev_wr;
    ct_vop_t prev_op, hold_mask;
    logic [9:0] active, group_won;
    logic [3:0] stg [0:9];
    logic [2:0] grp [0:9];
    logic [63:0] keys [0:9], retained [0:9];
    logic [63:0] ambiguous, bypassed, writes;
    logic expected_wb, expected_share, legal_wr, legal_ctl, stable_wr;
    bit [63:0] known;
    bit known_move;
    logic [63:0] known_now, next_known;
    logic can_check, no_user;
    // If storage and read addresses stay fixed, changing an unused
    // selector cannot change any initialized active operand.
    ct_vsel_t last_rs, last_ru, last_mva, last_mvb, last_vca, last_vcb;
    ct_vsel_t last_ac1, last_ac2;
    logic [1:0] last_rq, last_vcq;
    bit quiet;
    ct_vop_t unchanged;

    always_comb begin
        legal_wr = 1;
        stable_wr = 1;
        for (int i = 0; i < 9; i++) begin
            legal_wr &= port_ok(i, wr_i[i].we, wr_i[i].stg, wr_i[i].sel);
            if (rst_n && wr_i[i].we) legal_wr &= valid[wr_i[i].stg];
            if (prev_wr[i].we || wr_i[i].we) stable_wr &= prev_wr[i] == wr_i[i];
            active[i] = wr_i[i].we;
            keys[i] = slices(wr_i[i].sel);
            grp[i] = group_id(i, wr_i[i].sel.file);
            stg[i] = wr_i[i].stg;
        end
        legal_ctl = (!rd_i.rs_en || fits(rd_i.rs, 4)) && (!rd_i.ru_en || fits(rd_i.ru, 1))
                    && fits(rd_i.mva, 4) && fits(rd_i.mvb, 2)
                    && fits(rd_i.vca, 4) && fits(rd_i.vcb, 2)
                    && fits(rd_i.ac1, 4) && fits(rd_i.ac2, 4)
                    && (!vmov_i.valid || (view_ok(vmov_i.src, vmov_i.byp_src)
                        && view_ok(vmov_i.dst, vmov_i.byp_dst)
                        && $countones(vmov_i.src.mask) == $countones(vmov_i.dst.mask)));
        active[9] = valid[2] && move2;
        keys[9] = slices(dst2);
        stg[9] = 2;
        grp[9] = group_id(9, dst2.file);
        group_won = active;
        for (int i = 0; i < 10; i++)
            for (int j = 0; j < 10; j++)
                if (active[j] && grp[i] != 0 && grp[i] == grp[j] && stg[j] < stg[i])
                    group_won[i] = 0;
        expected_wb = 0;
        ambiguous = 0;
        writes = 0;
        bypassed = 0;
        for (int i = 0; i < 10; i++) begin
            retained[i] = group_won[i] ? keys[i] : '0;
            for (int j = 0; j < 10; j++)
                if (group_won[j] && stg[j] < stg[i]) retained[i] &= ~keys[j];
            if (active[i] && keys[i] != retained[i]) expected_wb = pipe_i.step;
            for (int j = 0; j < i; j++)
                if (stg[j] == stg[i]) ambiguous |= retained[i] & retained[j];
            writes |= retained[i];
            if (i < 9 && wr_i[i].byp) bypassed |= retained[i];
        end
        if (byp2) bypassed |= retained[9];
        next_known = (known | writes) & ~ambiguous;
        if (!known_move) next_known &= ~retained[9];
        known_now = (known & ~bypassed) | (next_known & bypassed);
        expected_share = valid[7] && rd[7].ru_en && valid[1] && rd[1].rs_en &&
                         rd[1].rs.file == CT_VF_X;
        no_user = !(valid[7] && rd[7].ru_en && valid[1] && rd[1].rs_en);
        unchanged = hold_mask;
        if (!valid[1] || !rd[1].rs_en || rd[1].rs != last_rs) unchanged.rs = '0;
        if (!valid[7] || !rd[7].ru_en || rd[7].ru != last_ru) unchanged.ru = '0;
        if (!valid[1] || rd[1].mva != last_mva) unchanged.mva = '0;
        if (!valid[1] || rd[1].mvb != last_mvb) unchanged.mvb = '0;
        if (!valid[1] || rd[1].vca != last_vca) unchanged.vca = '0;
        if (!valid[1] || rd[1].vcb != last_vcb) unchanged.vcb = '0;
        if (!valid[1] || rd[1].vcq != last_vcq) unchanged.vcq = '0;
        if (!valid[2] || rd[2].rq != last_rq) unchanged.rq = '0;
        if (!valid[3] || rd[3].ac1 != last_ac1) unchanged.ac1 = '0;
        if (!valid[3] || rd[3].ac2 != last_ac2) unchanged.ac2 = '0;
        can_check = started && !invalid;
    end

    // Compare only used and initialized operands across a held edge.
    function automatic logic readable(input ct_vsel_t s, input logic byp);
        return (slices(s) & ~(byp && s.file == CT_VF_X ? known_now : known)) == 0;
    endfunction

    bit [31:0] wb_seen, idle_seen, hold_seen, share_seen, reset_seen;
    bit [31:0] errors;
    initial begin
        started = 0;
        invalid = 0;
        known = 0;
        wb_seen = 0;
        idle_seen = 0;
        hold_seen = 0;
        share_seen = 0;
        reset_seen = 0;
        errors = 0;
    end
    always @(posedge clk) begin
        if ($time != 0) begin
            if (can_check) begin
                if (enabled("RFV_WB_CONFLICT") && ambiguous == 0 && legal_wr &&
                    (!held || stable_wr || !rst_n) && (!pipe_i.iss || pipe_i.step)) begin
                    wb_seen <= wb_seen + 1;
                    RFV_WB_CONFLICT: assert (wb_conflict_o == expected_wb)
                        else $fatal(1, "SVA RFV_WB_CONFLICT expected=%b got=%b", expected_wb, wb_conflict_o);
                end
                if (enabled("RFV_RD_SHARE")) begin
                    share_seen <= share_seen + 1;
                    RFV_RD_SHARE: assert (rd_conflict_o == expected_share &&
                        (!expected_share || !readable(rd[1].rs, 0) || op_o.ru == op_o.rs[255:0]))
                        else $fatal(1, "SVA RFV_RD_SHARE");
                end
                if (enabled("RFV_RD_IDLE") && no_user) begin
                    idle_seen <= idle_seen + 1;
                    RFV_RD_IDLE: assert (!rd_conflict_o &&
                        (!quiet || |writes || ((op_o ^ prev_op) & unchanged) == 0) &&
                        (!held || !stable_wr || ((op_o ^ prev_op) & hold_mask) == 0))
                        else $fatal(1, "SVA RFV_RD_IDLE");
                end
                if (enabled("PIPE_OPND_HOLD") && held && stable_wr && legal_wr && |hold_mask) begin
                    hold_seen <= hold_seen + 1;
                    PIPE_OPND_HOLD: assert (((op_o ^ prev_op) & hold_mask) == 0)
                        else $fatal(1, "SVA PIPE_OPND_HOLD");
                end
                if (enabled("RFV_RST") && prev_reset) begin
                    reset_seen <= reset_seen + 1;
                    RFV_RST: assert (!rd_conflict_o)
                        else $fatal(1, "SVA RFV_RST");
                end
                if (rst_n) begin
                    RFV_ENV_WR: assert (legal_wr)
                        else begin $display("SVA ERROR RFV_ENV_WR"); errors <= errors + 1; end
                    PIPE_ISS: assert (!pipe_i.iss || pipe_i.step)
                        else begin $display("SVA ERROR PIPE_ISS"); errors <= errors + 1; end
                    PIPE_SEQ: assert (!pipe_i.iss || pipe_i.seq == seq)
                        else begin $display("SVA ERROR PIPE_SEQ"); errors <= errors + 1; end
                    PIPE_ENV_CTL: assert (!pipe_i.iss || legal_ctl)
                        else begin $display("SVA ERROR PIPE_ENV_CTL"); errors <= errors + 1; end
                    PIPE_ENV_OPND: assert (!held || stable_wr)
                        else begin $display("SVA ERROR PIPE_ENV_OPND"); errors <= errors + 1; end
                end
            end
            prev_reset <= !rst_n;
            if (!rst_n) begin
                if (invalid) known <= 0;
                started <= 1;
                invalid <= 0;
                seq <= 0;
                valid <= 0;
                held <= 0;
                quiet <= 0;
            end else if (can_check) begin
                invalid <= !legal_wr || (held && !stable_wr) ||
                           (pipe_i.iss && (!pipe_i.step || !legal_ctl || pipe_i.seq != seq));
                held <= !pipe_i.step;
                last_mva <= rd[1].mva;
                last_rs <= rd[1].rs;
                last_ru <= rd[7].ru;
                last_mvb <= rd[1].mvb;
                last_vca <= rd[1].vca;
                last_vcb <= rd[1].vcb;
                last_vcq <= rd[1].vcq;
                last_rq <= rd[2].rq;
                last_ac1 <= rd[3].ac1;
                last_ac2 <= rd[3].ac2;
                quiet <= !expected_share && writes == 0;
                prev_op <= op_o;
                prev_wr <= wr_i;
                hold_mask.rs <= {1024{valid[1] && rd[1].rs_en && readable(rd[1].rs, 0)}};
                hold_mask.ru <= {256{valid[7] && rd[7].ru_en &&
                                      readable(expected_share ? rd[1].rs : rd[7].ru, 0)}};
                hold_mask.rq <= {128{valid[2] && known[24 + int'(rd[2].rq)]}};
                hold_mask.vcq <= {128{valid[1] && known[24 + int'(rd[1].vcq)]}};
                hold_mask.mva <= {1024{valid[1] && readable(rd[1].mva, rd[1].mva_byp)}};
                hold_mask.mvb <= {512{valid[1] && readable(rd[1].mvb, rd[1].mvb_byp)}};
                hold_mask.vca <= {1024{valid[1] && readable(rd[1].vca, 0)}};
                hold_mask.vcb <= {512{valid[1] && readable(rd[1].vcb, 0)}};
                hold_mask.ac1 <= {1024{valid[3] && readable(rd[3].ac1, 0)}};
                hold_mask.ac2 <= {1024{valid[3] && readable(rd[3].ac2, 0)}};
                if (pipe_i.step) begin
                    if (pipe_i.iss) seq <= seq + 1;
                    valid <= {valid[8:1], pipe_i.iss};
                    for (int i = 7; i > 1; i--) rd[i] <= rd[i-1];
                    rd[1] <= rd_i;
                    mv1 <= vmov_i;
                    dst2 <= mv1.dst;
                    move2 <= mv1.valid;
                    byp2 <= mv1.byp_dst;
                    known_move <= readable(mv1.src, mv1.byp_src);
                    known <= next_known;
                end
            end
        end
    end

    final begin
        $display("RFV checks wb=%0d idle=%0d hold=%0d share=%0d reset=%0d errors=%0d",
                 wb_seen, idle_seen, hold_seen, share_seen, reset_seen, errors);
        if ((enabled("RFV_WB_CONFLICT") && wb_seen == 0) ||
            (enabled("RFV_RD_IDLE") && idle_seen == 0) ||
            (enabled("PIPE_OPND_HOLD") && hold_seen == 0) ||
            (enabled("RFV_RD_SHARE") && share_seen == 0) ||
            (enabled("RFV_RST") && reset_seen == 0))
            $fatal(1, "unexercised ct_rf_vec assertion");
    end
endmodule

bind ct_rf_vec ct_rf_vec_sva check_ports (.*);
