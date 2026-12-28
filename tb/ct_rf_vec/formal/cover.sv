/* verilator lint_off IMPORTSTAR */
import ct_pkg::*;

// Witness patterns only. The bound checker supplies the same assumptions
// as in proof mode. No pattern below constrains any environment input.
module ct_rf_vec_cover (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_vrd_t rd_i,
    input ct_vmov_ctl_t vmov_i,
    input ct_vwr_t [8:0] wr_i,
    input ct_vop_t op_o,
    input logic wb_conflict_o,
    input logic rd_conflict_o
);
    localparam ct_vsel_t XL = {CT_VF_X, 4'd0, 4'b0001};
    localparam ct_vsel_t XH = {CT_VF_X, 4'd0, 4'b0010};
    localparam ct_vsel_t XP = {CT_VF_X, 4'd0, 4'b0011};
    localparam ct_vsel_t YL = {CT_VF_X, 4'd2, 4'b0001};
    localparam ct_vsel_t YH = {CT_VF_X, 4'd2, 4'b0010};
    localparam ct_vsel_t YP = {CT_VF_X, 4'd2, 4'b0011};
    localparam ct_vsel_t ZL = {CT_VF_X, 4'd4, 4'b0001};
    localparam ct_vsel_t Q0 = {CT_VF_Q, 4'd0, 4'b0001};
    localparam ct_vsel_t CL = {CT_VF_CM, 4'd0, 4'b0001};
    localparam ct_vsel_t CP = {CT_VF_CM, 4'd0, 4'b0011};
    localparam ct_vsel_t CF = {CT_VF_CM, 4'd0, 4'b1111};
    localparam ct_vsel_t DL = {CT_VF_CM, 4'd2, 4'b0001};
    localparam ct_vsel_t EMPTY_X = {CT_VF_X, 4'd0, 4'b0000};

    // A tag is the low nibble of a packed slice. Distinct tags identify
    // the pre-write image, the losing payload and the surviving payload.
    function automatic logic put(input int p, input logic [3:0] stage,
                                 input ct_vsel_t sel, input logic [3:0] tag);
        return wr_i[p].we && wr_i[p].stg == stage && wr_i[p].sel == sel &&
               wr_i[p].data[3:0] == tag;
    endfunction

    function automatic logic two(input int p, input logic [3:0] stage,
                                 input ct_vsel_t sel, input logic [7:0] tags);
        return put(p, stage, sel, tags[3:0]) && wr_i[p].data[259:256] == tags[7:4];
    endfunction

    function automatic logic move(input ct_vsel_t src, input ct_vsel_t dst);
        return vmov_i.valid && vmov_i.src == src && vmov_i.dst == dst;
    endfunction

    wire [8:0] we;
    for (genvar j = 0; j < 9; j++) begin : enables
        assign we[j] = wr_i[j].we;
    end
    wire [3:0] rs = op_o.rs[3:0];
    wire [7:0] pair_rs = {op_o.rs[259:256], rs};
    wire [7:0] pair_mv = {op_o.mva[259:256], op_o.mva[3:0]};
    wire issue = rst_n && pipe_i.step && pipe_i.iss;
    wire plain = issue && !vmov_i.valid;
    wire bubble = rst_n && pipe_i.step && !pipe_i.iss;
    wire stall = rst_n && !pipe_i.step && !pipe_i.iss;
    wire quiet = rst_n && we == 0 && !wb_conflict_o;
    wire new_rs = plain && rd_i.rs_en;

    // The first input event must immediately follow a synchronous reset.
    // Every prefix register is initially false, including pre-reset time.
    logic fresh = 1'b0;
    always_ff @(posedge clk)
        fresh <= !rst_n && !pipe_i.step && !pipe_i.iss && we == 0;

    // One collision-free packet establishes all of the old data used by
    // competing writes, moves, reset, stalls and forwarding witnesses.
    wire seed = fresh && issue && we == 9'h0cd && !wb_conflict_o &&
                put(0, 7, Q0, 7) && two(2, 2, YP, 8'h98) &&
                two(3, 7, XP, 8'h21) && wr_i[3].data[131:128] == 4'hf &&
                two(6, 5, CF, 8'h43) && wr_i[6].data[515:512] == 5 &&
                wr_i[6].data[771:768] == 6 && put(7, 3, DL, 4'ha);
    wire init_rd = seed && !vmov_i.valid && rd_i.rs_en;
    logic old_x = 1'b0, old_c = 1'b0, old_q = 1'b0, old_y = 1'b0;
    logic seeded = 1'b0;
    always_ff @(posedge clk) begin
        seeded <= seed && !vmov_i.valid;
        old_x <= init_rd && rd_i.rs == XP;
        old_c <= init_rd && rd_i.rs == CF;
        old_q <= init_rd && rd_i.rs == Q0;
        old_y <= init_rd && rd_i.rs == YP;
    end

    logic low_read = 1'b0, high_read = 1'b0;
    logic updated = 1'b0, delayed = 1'b0, held = 1'b0, resumed = 1'b0;
    logic drained = 1'b0, next_read = 1'b0;
    ct_vwr_t stalled_port;
    wire replace_low = we == 9'h004 && put(2, 2, XL, 4'hb) && !wb_conflict_o;
    wire wait_low = stall && replace_low && pair_rs == 8'h21;
    always_ff @(posedge clk) begin
        low_read <= fresh && new_rs && rd_i.rs == XL && we == 9'h001 && put(0, 7, XL, 1);
        high_read <= fresh && new_rs && rd_i.rs == XH && we == 9'h001 && put(0, 7, XH, 2);
        C_READ_RFV_WR_X_LOW: cover (low_read && quiet && rs == 1);
        C_READ_RFV_WR_X_HIGH: cover (high_read && quiet && rs == 2);
        C_READ_RFV_WR_X_PAIR: cover (old_x && quiet && pair_rs == 8'h21);
        C_READ_RFV_WR_Q: cover (old_q && quiet && rs == 7);
        C_READ_RFV_WR_CM_FOUR: cover (old_c && quiet &&
            {op_o.rs[771:768], op_o.rs[515:512], pair_rs} == 16'h6543);
        C_READ_RFV_RD_X2: cover (old_y && quiet && pair_rs == 8'h98);

        // An E1 read and its successor see opposite sides of the same edge.
        updated <= old_x && pair_rs == 8'h21 && replace_low && new_rs && rd_i.rs == XP;
        C_READ_PIPE_RBW: cover (updated && quiet && pair_rs == 8'h2b);
        delayed <= old_x && wait_low;
        held <= delayed && wait_low && wr_i[2] == stalled_port;
        stalled_port <= wr_i[2];
        C_READ_PIPE_WB_ONE: cover (old_x && wait_low);
        C_READ_PIPE_WB_TWO: cover (delayed && wait_low && wr_i[2] == stalled_port);
        resumed <= held && new_rs && rd_i.rs == XP && pair_rs == 8'h21 &&
                   replace_low && wr_i[2] == stalled_port;
        C_READ_PIPE_WB_RESUME: cover (resumed && quiet && pair_rs == 8'h2b);

        // A draining step still commits a write but cannot launch a move.
        drained <= old_x && bubble && replace_low && pair_rs == 8'h21 &&
                   rd_i.rs_en && move(YL, XL);
        next_read <= drained && new_rs && rd_i.rs == XP && quiet && !rd_conflict_o;
        C_READ_PIPE_STEP_BUBBLE: cover (next_read && quiet && pair_rs == 8'h2b);
    end

    // Every legal port/file/stage combination commits a single known slice.
    // Check the actual E1 result with all competing ports disabled.
    logic [16:0] writer = '0;
    always_ff @(posedge clk) begin
        writer[0] <= fresh && new_rs && rd_i.rs == XL && we == 9'h001 && put(0, 7, XL, 4'hd);
        C_ENV_RFV_WR_P0_X_E7: cover (writer[0] && quiet && rs == 4'hd);
        writer[1] <= fresh && new_rs && rd_i.rs == Q0 && we == 9'h001 && put(0, 7, Q0, 4'hd);
        C_ENV_RFV_WR_P0_Q_E7: cover (writer[1] && quiet && rs == 4'hd);
        writer[2] <= fresh && new_rs && rd_i.rs == CL && we == 9'h001 && put(0, 7, CL, 4'hd);
        C_ENV_RFV_WR_P0_CM_E7: cover (writer[2] && quiet && rs == 4'hd);
        writer[3] <= fresh && new_rs && rd_i.rs == XL && we == 9'h002 && put(1, 7, XL, 4'hd);
        C_ENV_RFV_WR_P1_X_E7: cover (writer[3] && quiet && rs == 4'hd);
        writer[4] <= fresh && new_rs && rd_i.rs == CL && we == 9'h002 && put(1, 7, CL, 4'hd);
        C_ENV_RFV_WR_P1_CM_E7: cover (writer[4] && quiet && rs == 4'hd);
        writer[5] <= fresh && new_rs && rd_i.rs == XL && we == 9'h004 && put(2, 2, XL, 4'hd);
        C_ENV_RFV_WR_P2_X_E2: cover (writer[5] && quiet && rs == 4'hd);
        writer[6] <= fresh && new_rs && rd_i.rs == XL && we == 9'h004 && put(2, 4, XL, 4'hd);
        C_ENV_RFV_WR_P2_X_E4: cover (writer[6] && quiet && rs == 4'hd);
        writer[7] <= fresh && new_rs && rd_i.rs == XL && we == 9'h008 && put(3, 7, XL, 4'hd);
        C_ENV_RFV_WR_P3_X_E7: cover (writer[7] && quiet && rs == 4'hd);
        writer[8] <= fresh && new_rs && rd_i.rs == XL && we == 9'h010 && put(4, 7, XL, 4'hd);
        C_ENV_RFV_WR_P4_X_E7: cover (writer[8] && quiet && rs == 4'hd);
        writer[9] <= fresh && new_rs && rd_i.rs == XL && we == 9'h020 && put(5, 2, XL, 4'hd);
        C_ENV_RFV_WR_P5_X_E2: cover (writer[9] && quiet && rs == 4'hd);
        writer[10] <= fresh && new_rs && rd_i.rs == XL && we == 9'h020 && put(5, 4, XL, 4'hd);
        C_ENV_RFV_WR_P5_X_E4: cover (writer[10] && quiet && rs == 4'hd);
        writer[11] <= fresh && new_rs && rd_i.rs == CL && we == 9'h040 && put(6, 5, CL, 4'hd);
        C_ENV_RFV_WR_P6_CM_E5: cover (writer[11] && quiet && rs == 4'hd);
        writer[12] <= fresh && new_rs && rd_i.rs == CL && we == 9'h040 && put(6, 6, CL, 4'hd);
        C_ENV_RFV_WR_P6_CM_E6: cover (writer[12] && quiet && rs == 4'hd);
        writer[13] <= fresh && new_rs && rd_i.rs == CL && we == 9'h080 && put(7, 2, CL, 4'hd);
        C_ENV_RFV_WR_P7_CM_E2: cover (writer[13] && quiet && rs == 4'hd);
        writer[14] <= fresh && new_rs && rd_i.rs == CL && we == 9'h080 && put(7, 3, CL, 4'hd);
        C_ENV_RFV_WR_P7_CM_E3: cover (writer[14] && quiet && rs == 4'hd);
        writer[15] <= fresh && new_rs && rd_i.rs == CL && we == 9'h100 && put(8, 7, CL, 4'hd);
        C_ENV_RFV_WR_P8_CM_E7: cover (writer[15] && quiet && rs == 4'hd);
        writer[16] <= fresh && new_rs && rd_i.rs == CL && we == 9'h100 && put(8, 9, CL, 4'hd);
        C_ENV_RFV_WR_P8_CM_E9: cover (writer[16] && quiet && rs == 4'hd);
    end

    // First compare the old target when arbitration happens. Then read the
    // committed target. For disjoint destinations observe both addresses.
    wire read_x = new_rs && rd_i.rs == XP;
    wire read_c = new_rs && rd_i.rs == CP;
    wire compete_x = old_x && pair_rs == 8'h21 && read_x && wb_conflict_o;
    wire compete_c = old_c && pair_rs == 8'h43 && read_c && wb_conflict_o;
    wire lose_a = compete_x && we == 9'h005 && two(0, 7, XP, 8'hed);
    wire lose_c = compete_c && we == 9'h081 && two(0, 7, CP, 8'hed);
    logic a_same = 1'b0, a_part = 1'b0, a_diff = 1'b0, a_both = 1'b0;
    logic c_same = 1'b0, c_part = 1'b0, c_diff = 1'b0, c_both = 1'b0;
    logic both_m = 1'b0, read_both_m = 1'b0;

    always_ff @(posedge clk) begin
        a_same <= lose_a && two(2, 2, XP, 8'hcb);
        a_part <= lose_a && put(2, 2, XL, 4'hb);
        a_diff <= lose_a && put(2, 2, YL, 4'hb);
        a_both <= a_diff && quiet && pair_rs == 8'h21 && new_rs && rd_i.rs == YL;
        C_ARB_RFV_GROUP_A_SAME: cover (a_same && quiet && pair_rs == 8'hcb);
        C_ARB_RFV_GROUP_A_PART: cover (a_part && quiet && pair_rs == 8'h2b);
        C_ARB_RFV_GROUP_A_DIFF: cover (a_both && quiet && rs == 4'hb);

        c_same <= lose_c && two(7, 2, CP, 8'hcb);
        c_part <= lose_c && put(7, 2, CL, 4'hb);
        c_diff <= lose_c && put(7, 2, DL, 4'hb);
        c_both <= c_diff && quiet && pair_rs == 8'h43 && new_rs && rd_i.rs == DL;
        C_ARB_RFV_GROUP_AM_SAME: cover (c_same && quiet && pair_rs == 8'hcb);
        C_ARB_RFV_GROUP_AM_PART: cover (c_part && quiet && pair_rs == 8'h4b);
        C_ARB_RFV_GROUP_AM_DIFF: cover (c_both && quiet && rs == 4'hb);

        both_m <= seeded && read_x && we == 9'h0a0 && !wb_conflict_o &&
                  put(5, 4, XL, 4'hb) && put(7, 3, CL, 4'hc);
        read_both_m <= both_m && quiet && pair_rs == 8'h2b && read_c;
        C_ARB_RFV_GROUP_BOTH_M: cover (read_both_m && quiet && pair_rs == 8'h4c);
    end

    // A move reads the seeded source in E1 and joins arbitration in E2.
    logic mov_pair = 1'b0, mov_low = 1'b0, mov_far = 1'b0, mov_q = 1'b0;
    logic e2_pair = 1'b0, e2_low = 1'b0, e2_far = 1'b0, e2_q = 1'b0;
    logic m_same = 1'b0, m_part = 1'b0, m_diff = 1'b0, m_both = 1'b0;
    logic move_half = 1'b0, move_mask = 1'b0;
    wire m_loses = we == 9'h020 && two(5, 4, XP, 8'hed) && read_x && wb_conflict_o;
    always_ff @(posedge clk) begin
        mov_pair <= seed && move(YP, XP);
        mov_low <= seed && move(YL, XL);
        mov_far <= seed && move(YL, ZL);
        mov_q <= seed && move(YL, Q0);
        e2_pair <= mov_pair && quiet && plain;
        e2_low <= mov_low && quiet && plain;
        e2_far <= mov_far && quiet && plain;
        e2_q <= mov_q && quiet && plain;
        m_same <= e2_pair && m_loses;
        m_part <= e2_low && m_loses;
        m_diff <= e2_far && m_loses;
        m_both <= m_diff && quiet && pair_rs == 8'h21 && new_rs && rd_i.rs == ZL;
        C_ARB_RFV_GROUP_VM_SAME: cover (m_same && quiet && pair_rs == 8'h98);
        C_ARB_RFV_GROUP_VM_PART: cover (m_part && quiet && pair_rs == 8'h28);
        C_ARB_RFV_GROUP_VM_DIFF: cover (m_both && quiet && rs == 8);

        move_half <= e2_low && read_x && we == 9'h001 && two(0, 7, XP, 8'hed) && wb_conflict_o;
        move_mask <= e2_q && new_rs && rd_i.rs == Q0 && we == 9'h001 &&
                     put(0, 7, Q0, 4'hd) && wb_conflict_o;
        C_ARB_RFV_CROSS_VMOV_HALF: cover (move_half && quiet && pair_rs == 8'he8);
        C_ARB_RFV_CROSS_VMOV_Q: cover (move_mask && quiet && rs == 8);
    end

    logic overlap = 1'b0, partial_keep = 1'b0, separate = 1'b0, youngest = 1'b0;
    logic zero_wins = 1'b0, zero_loses = 1'b0;
    always_ff @(posedge clk) begin
        overlap <= compete_x && we == 9'h00c && put(2, 2, XL, 4'hb) && put(3, 7, XL, 4'hd);
        partial_keep <= compete_x && we == 9'h00c && put(2, 2, XL, 4'hb) &&
                        two(3, 7, XP, 8'hed);
        separate <= seeded && read_x && we == 9'h00c && !wb_conflict_o &&
                    put(2, 2, XL, 4'hb) && put(3, 7, XH, 4'hd);
        youngest <= compete_x && we == 9'h02c && put(2, 4, XL, 4'hb) &&
                    put(3, 7, XL, 4'hd) && put(5, 2, XL, 4'hc);
        C_ARB_RFV_CROSS_ST_LDB: cover (overlap && quiet && pair_rs == 8'h2b);
        C_ARB_RFV_CROSS_PART: cover (partial_keep && quiet && pair_rs == 8'heb);
        C_ARB_RFV_CROSS_SEPARATE: cover (separate && quiet && pair_rs == 8'hdb);
        C_ARB_PIPE_YOUNGEST_THREE: cover (youngest && quiet && pair_rs == 8'h2c);

        zero_wins <= compete_x && we == 9'h005 && put(0, 7, XL, 4'hd) &&
                     put(2, 2, EMPTY_X, 0);
        zero_loses <= seeded && read_x && we == 9'h005 && put(0, 7, EMPTY_X, 0) &&
                      put(2, 2, XL, 4'hb) && !wb_conflict_o;
        C_ARB_RFV_WB_CONFLICT_EMPTY_WIN: cover (zero_wins && quiet && pair_rs == 8'h21);
        C_ARB_RFV_WB_CONFLICT_EMPTY_LOSS: cover (zero_loses && quiet && pair_rs == 8'h2b);
        C_ARB_RFV_WB_CONFLICT_DROP: cover (compete_x && we == 9'h00c &&
            put(2, 2, XL, 4'hb) && put(3, 7, XL, 4'hd));
        C_ARB_RFV_WB_CONFLICT_NO_DROP: cover (old_x && pair_rs == 8'h21 && read_x &&
            we == 9'h00c && put(2, 2, XL, 4'hb) && put(3, 7, XH, 4'hd) && !wb_conflict_o);
        C_ARB_RFV_WB_CONFLICT_STALL: cover (old_x && stall && we == 9'h00c &&
            put(2, 2, XL, 4'hb) && put(3, 7, XL, 4'hd) && !wb_conflict_o && pair_rs == 8'h21);
    end

    // mva uses the previous issue's address and acceptance bit. A winning
    // low slice can be forwarded while a shadowed low slice must stay old.
    wire request_mva = rd_i.mva == XP && rd_i.mva_byp;
    logic accept_q = 1'b0, reject_q = 1'b0, wait_q = 1'b0;
    wire forward_low = replace_low && wr_i[2].byp;
    wire drop_some = accept_q && plain && we == 9'h00c && wb_conflict_o &&
                     two(3, 7, XP, 8'hed) && wr_i[3].byp && put(2, 2, XL, 4'hb);
    always_ff @(posedge clk) begin
        accept_q <= seed && !vmov_i.valid && request_mva;
        reject_q <= seed && !vmov_i.valid && rd_i.mva == XP && !rd_i.mva_byp;
        C_BYP_RFV_BYP_ACCEPT: cover (accept_q && plain && forward_low && pair_mv == 8'h2b);
        C_BYP_RFV_BYP_DECLINE: cover (reject_q && plain && forward_low && pair_mv == 8'h21);
        C_BYP_RFV_BYP_NO_FLAG: cover (accept_q && plain && replace_low &&
            !wr_i[2].byp && pair_mv == 8'h21);
        wait_q <= accept_q && stall && forward_low && pair_mv == 8'h2b;
        C_BYP_RFV_BYP_HOLD: cover (wait_q && stall && forward_low &&
            wr_i[2] == stalled_port && pair_mv == 8'h2b);
        C_BYP_RFV_BYP_DROP_ALL: cover (accept_q && plain && we == 9'h005 &&
            two(0, 7, XP, 8'hed) && wr_i[0].byp && put(2, 2, YL, 4'hb) &&
            wb_conflict_o && pair_mv == 8'h21);
        C_BYP_RFV_BYP_DROP_LOW: cover (drop_some && !wr_i[2].byp && pair_mv == 8'he1);
        C_BYP_RFV_BYP_NEWEST: cover (drop_some && wr_i[2].byp && pair_mv == 8'heb);
    end

    logic [4:0] launch = '0, forward_move = '0;
    logic hold_move = 1'b0, reject_move = 1'b0;
    wire move_reader = plain && request_mva && quiet;
    always_ff @(posedge clk) begin
        launch[0] <= seed && vmov_i.byp_dst && move(YP, XP);
        launch[1] <= seed && vmov_i.byp_dst && move(YL, XL);
        launch[2] <= seed && vmov_i.byp_dst && move(YH, XH);
        launch[3] <= seed && vmov_i.byp_dst && move(CL, XL);
        launch[4] <= seed && vmov_i.byp_dst && move(Q0, XL);
        forward_move <= move_reader ? launch : '0;
        reject_move <= launch[1] && quiet && plain && rd_i.mva == XP && !rd_i.mva_byp;
        C_BYP_RFV_VMOV_X: cover (forward_move[0] && quiet && plain && pair_mv == 8'h98);
        C_BYP_RFV_VMOV_WL: cover (forward_move[1] && quiet && plain && pair_mv == 8'h28);
        C_BYP_RFV_VMOV_WH: cover (forward_move[2] && quiet && plain && pair_mv == 8'h91);
        C_BYP_RFV_VMOV_CM: cover (forward_move[3] && quiet && plain && pair_mv == 8'h23);
        C_BYP_RFV_VMOV_Q_PAD: cover (forward_move[4] && quiet && plain &&
            pair_mv == 8'h27 && op_o.mva[131:128] == 0);
        C_BYP_RFV_VMOV_DECLINE: cover (reject_move && quiet && plain && pair_mv == 8'h21);
        hold_move <= forward_move[1] && quiet && stall && pair_mv == 8'h28;
        C_BYP_RFV_VMOV_HOLD: cover (hold_move && quiet && stall && pair_mv == 8'h28);
    end

    // A forwarded value changes the E1 move's source, is forwarded by its
    // E2 write to a second move, then becomes visible through ordinary rs.
    logic chain_a = 1'b0, chain_b = 1'b0, chain_c = 1'b0, chain_d = 1'b0;
    always_ff @(posedge clk) begin
        chain_a <= seed && move(YL, XL) && vmov_i.byp_src && vmov_i.byp_dst;
        chain_b <= chain_a && issue && move(XL, ZL) && vmov_i.byp_src &&
                   we == 9'h004 && put(2, 2, YL, 4'hb) && wr_i[2].byp && !wb_conflict_o;
        chain_c <= chain_b && quiet && plain;
        chain_d <= chain_c && quiet && new_rs && rd_i.rs == ZL;
        C_BYP_RFV_VMOV_CHAIN: cover (chain_d && quiet && rs == 4'hb);
    end

    // Fill E1 through E7 with real readers. The seventh issued address
    // determines whether the first ru request competes for the X port.
    wire readers = rd_i.ru_en && rd_i.ru == XL && rd_i.rs_en;
    wire more = readers && plain && quiet;
    logic [6:1] busy = '0;
    logic share_x = 1'b0, share_c = 1'b0, shared_hold = 1'b0;
    logic reset_full = 1'b0, reset_stall = 1'b0;
    wire conflict = pair_rs == 8'h21 && rd_conflict_o;
    wire reset_edge = !rst_n && !pipe_i.step && !pipe_i.iss && we == 0;
    wire released = quiet && plain && !rd_conflict_o;
    always_ff @(posedge clk) begin
        busy[1] <= init_rd && readers && rd_i.rs == XP;
        busy[6:2] <= more && rd_i.rs == XP ? busy[5:1] : '0;
        share_x <= busy[6] && more && rd_i.rs == XP;
        share_c <= busy[6] && more && rd_i.rs == CP;
        C_PIPE_RFV_RD_SHARE_X: cover (share_x && quiet && plain && conflict);
        C_PIPE_RFV_RD_SHARE_CM: cover (share_c && quiet && plain &&
            pair_rs == 8'h43 && !rd_conflict_o);
        shared_hold <= share_x && quiet && stall && conflict;
        C_PIPE_PIPE_STEP_FULL_ONE: cover (share_x && quiet && stall && conflict);
        C_PIPE_PIPE_STEP_FULL_TWO: cover (shared_hold && quiet && stall && conflict);
        reset_full <= share_x && reset_edge && conflict;
        reset_stall <= shared_hold && reset_edge && conflict;
        C_PIPE_RFV_RST_RELEASE: cover (reset_full && released);
        C_PIPE_RFV_RST_STALL: cover (reset_stall && released);
    end

    // With a move in E1, reset must keep the seeded image and discard the
    // pending move. Check past both possible stale writeback edges.
    logic killed = 1'b0, kept = 1'b0, cleared = 1'b0;
    always_ff @(posedge clk) begin
        killed <= mov_low && reset_edge;
        kept <= killed && released && read_x;
        cleared <= kept && quiet && read_x && pair_rs == 8'h21;
        C_PIPE_RFV_RST_DATA: cover (kept && quiet && pair_rs == 8'h21);
        C_PIPE_RFV_RST_E1_MOVE: cover (cleared && quiet && pair_rs == 8'h21);
    end

    // Eleven consecutive advancing bubbles cannot issue the visible D
    // control word. A following packet must still read the seeded data.
    logic [11:1] empty_run = '0;
    logic refill = 1'b0;
    wire drain = bubble && quiet && move(YL, XL) && !rd_conflict_o;
    always_ff @(posedge clk) begin
        empty_run[1] <= old_x && drain && pair_rs == 8'h21;
        empty_run[11:2] <= drain ? empty_run[10:1] : '0;
        refill <= empty_run[11] && quiet && read_x;
        C_PIPE_PIPE_EMPTY_ELEVEN: cover (refill && quiet && pair_rs == 8'h21);
    end

    // With only one selected CM slice the return always starts at bit zero.
    // CM slice 0 is already exercised by the port/stage matrix above.
    logic [3:1] single_cm = '0;
    always_ff @(posedge clk) begin
        single_cm[1] <= fresh && new_rs && rd_i.rs == {CT_VF_CM, 4'd0, 4'd2} &&
                        we == 9'h040 && put(6, 5, rd_i.rs, 4'hd);
        C_ENV_RFV_WR_CM_S1: cover (single_cm[1] && quiet && rs == 4'hd);
        single_cm[2] <= fresh && new_rs && rd_i.rs == {CT_VF_CM, 4'd0, 4'd4} &&
                        we == 9'h040 && put(6, 5, rd_i.rs, 4'hd);
        C_ENV_RFV_WR_CM_S2: cover (single_cm[2] && quiet && rs == 4'hd);
        single_cm[3] <= fresh && new_rs && rd_i.rs == {CT_VF_CM, 4'd0, 4'd8} &&
                        we == 9'h040 && put(6, 5, rd_i.rs, 4'hd);
        C_ENV_RFV_WR_CM_S3: cover (single_cm[3] && quiet && rs == 4'hd);
    end
endmodule

bind ct_rf_vec ct_rf_vec_cover witnesses (.*);
/* verilator lint_on IMPORTSTAR */
