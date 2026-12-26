// Reachability checks for the ct_agu and pipeline contract.
/* verilator lint_off DECLFILENAME */
module ct_agu_covers import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_agu_ctl_t ctl_i,
    input ct_agop_t op_i,
    input logic [19:0] addr_o,
    input ct_agwr_t wr_o
);
    logic defined;
    oxd_formal_reset_history reset_history (
        .clk(clk), .rst_n(rst_n), .defined_o(defined)
    );

    ct_agu_ctl_t ctl_q;
    logic valid_q;
    ct_agop_t reset_op_q;
    logic reset_3d_q;
    logic reset_iss_q;
    logic stalled_before_reset_q;
    logic reset_stalled_q;

    ct_agm_e mode_q;
    logic [20:0] sum_dj_q;
    logic [20:0] sum_m_q;
    logic [3:0] enables;
    logic wr_any;
    logic mode_wr;
    logic mode_2d;
    logic mode_3d;

    logic [2:0] example_count_q;
    logic [19:0] example_p_q, example_dc_q;
    logic example_hit_q;
    logic [2:0] block_count_q;
    logic [19:0] block_p_q, block_dc_q, block_dch_q;
    logic [19:0] block_dn_q, block_dnh_q, block_dj_q, block_djh_q, block_m_q;
    logic block_hit_q;
    logic [2:0] stall_count_q;
    ct_agwr_t stall_wr_q;
    logic stall_active_q;
    logic stall_hit_q;
    logic back_q;
    ct_agm_e back_mode_q;
    logic no_iss_q;
    logic empty_after_q;

    assign mode_q = valid_q ? ctl_q.mode : CT_AG_NONE;
    assign enables = {wr_o.p_we, wr_o.sp_we, wr_o.dc_we, wr_o.dch_we};
    assign wr_any = |enables;
    assign mode_wr = valid_q && wr_o.p_we;
    assign mode_2d = valid_q && mode_q == CT_AG_2D;
    assign mode_3d = valid_q && mode_q == CT_AG_3D;
    assign sum_dj_q = {1'b0, op_i.p} + {1'b0, op_i.dj};
    assign sum_m_q = {1'b0, op_i.p} + {1'b0, op_i.m};

    initial begin
        ctl_q = '0;
        valid_q = 1'b0;
        reset_op_q = '0;
        reset_3d_q = 1'b0;
        reset_iss_q = 1'b0;
        stalled_before_reset_q = 1'b0;
        reset_stalled_q = 1'b0;
        example_count_q = '0;
        example_p_q = '0;
        example_dc_q = '0;
        example_hit_q = 1'b0;
        block_count_q = '0;
        block_p_q = '0;
        block_dc_q = '0;
        block_dch_q = '0;
        block_dn_q = '0;
        block_dnh_q = '0;
        block_dj_q = '0;
        block_djh_q = '0;
        block_m_q = '0;
        block_hit_q = 1'b0;
        stall_count_q = '0;
        stall_wr_q = '0;
        stall_active_q = 1'b0;
        stall_hit_q = 1'b0;
        back_q = 1'b0;
        back_mode_q = CT_AG_NONE;
        no_iss_q = 1'b0;
        empty_after_q = 1'b0;
    end

    always @(posedge clk) begin
        if (defined) begin
            AGU_MODE_NONE: cover (valid_q && mode_q == CT_AG_NONE);
            AGU_MODE_IDX_DJ: cover (valid_q && mode_q == CT_AG_IDX_DJ);
            AGU_MODE_IDX_IMM: cover (valid_q && mode_q == CT_AG_IDX_IMM);
            AGU_MODE_POST_M: cover (valid_q && mode_q == CT_AG_POST_M);
            AGU_MODE_POST_IMM: cover (valid_q && mode_q == CT_AG_POST_IMM);
            AGU_MODE_2D: cover (valid_q && mode_q == CT_AG_2D);
            AGU_MODE_3D: cover (valid_q && mode_q == CT_AG_3D);
            AGU_MODE_SP_OFF: cover (valid_q && mode_q == CT_AG_SP_OFF);
            AGU_MODE_SP_INC: cover (valid_q && mode_q == CT_AG_SP_INC);

            AGU_MODE_WRAP_ADDR: cover (valid_q && mode_q == CT_AG_IDX_DJ &&
                op_i.p != '0 && op_i.dj != '0 && sum_dj_q[20] && addr_o == sum_dj_q[19:0]);
            AGU_MODE_WRAP_PTR: cover (valid_q && mode_q == CT_AG_POST_M &&
                op_i.p != '0 && op_i.m != '0 && sum_m_q[20] && wr_o.ptr == sum_m_q[19:0]);
            AGU_MODE_IMM_NEG: cover (valid_q && mode_q == CT_AG_POST_IMM &&
                ctl_q.imm[19] && wr_o.ptr < op_i.p);

            AGU_STEP_2D_LT: cover (mode_2d && op_i.dc < op_i.dn);
            AGU_STEP_2D_EQ: cover (mode_2d && op_i.dc == op_i.dn);
            AGU_STEP_2D_GT: cover (mode_2d && op_i.dc > op_i.dn &&
                $signed(op_i.dc) < $signed(op_i.dn));
            AGU_STEP_2D_DN0: cover (mode_2d && op_i.dn == '0);

            AGU_STEP_3D_LT: cover (mode_3d && op_i.dc < op_i.dn &&
                op_i.dj != op_i.djh && op_i.dj != op_i.m && op_i.djh != op_i.m);
            AGU_STEP_3D_MID: cover (mode_3d && op_i.dc >= op_i.dn && op_i.dch < op_i.dnh &&
                op_i.dj != op_i.djh && op_i.dj != op_i.m && op_i.djh != op_i.m);
            AGU_STEP_3D_END: cover (mode_3d && op_i.dc >= op_i.dn && op_i.dch >= op_i.dnh &&
                op_i.dj != op_i.djh && op_i.dj != op_i.m && op_i.djh != op_i.m);
            AGU_STEP_3D_MID_GT: cover (mode_3d && op_i.dc > op_i.dn && op_i.dch < op_i.dnh &&
                op_i.dj != op_i.djh && op_i.dj != op_i.m && op_i.djh != op_i.m);
            AGU_STEP_3D_END_GT: cover (mode_3d && op_i.dc > op_i.dn && op_i.dch > op_i.dnh &&
                op_i.dj != op_i.djh && op_i.dj != op_i.m && op_i.djh != op_i.m);

            AGU_STEP_EXAMPLE: cover (example_hit_q);
            AGU_STEP_BLOCK_3D: cover (block_hit_q);

            AGU_WR_IDX_P_0: cover (mode_wr && wr_o.p_idx == 3'd0);
            AGU_WR_IDX_P_1: cover (mode_wr && wr_o.p_idx == 3'd1);
            AGU_WR_IDX_P_2: cover (mode_wr && wr_o.p_idx == 3'd2);
            AGU_WR_IDX_P_3: cover (mode_wr && wr_o.p_idx == 3'd3);
            AGU_WR_IDX_P_4: cover (mode_wr && wr_o.p_idx == 3'd4);
            AGU_WR_IDX_P_5: cover (mode_wr && wr_o.p_idx == 3'd5);
            AGU_WR_IDX_P_6: cover (mode_wr && wr_o.p_idx == 3'd6);
            AGU_WR_IDX_P_7: cover (mode_wr && wr_o.p_idx == 3'd7);
            AGU_WR_IDX_M_0: cover (valid_q && (wr_o.dc_we || wr_o.dch_we) && wr_o.m_idx == 3'd0);
            AGU_WR_IDX_M_1: cover (valid_q && (wr_o.dc_we || wr_o.dch_we) && wr_o.m_idx == 3'd1);
            AGU_WR_IDX_M_2: cover (valid_q && (wr_o.dc_we || wr_o.dch_we) && wr_o.m_idx == 3'd2);
            AGU_WR_IDX_M_3: cover (valid_q && (wr_o.dc_we || wr_o.dch_we) && wr_o.m_idx == 3'd3);
            AGU_WR_IDX_M_4: cover (valid_q && (wr_o.dc_we || wr_o.dch_we) && wr_o.m_idx == 3'd4);
            AGU_WR_IDX_M_5: cover (valid_q && (wr_o.dc_we || wr_o.dch_we) && wr_o.m_idx == 3'd5);
            AGU_WR_IDX_M_6: cover (valid_q && (wr_o.dc_we || wr_o.dch_we) && wr_o.m_idx == 3'd6);
            AGU_WR_IDX_M_7: cover (valid_q && (wr_o.dc_we || wr_o.dch_we) && wr_o.m_idx == 3'd7);
            AGU_WR_IDX_3D_M_0: cover (mode_3d && (wr_o.dc_we || wr_o.dch_we) && wr_o.m_idx == 3'd0);
            AGU_WR_IDX_3D_M_1: cover (mode_3d && (wr_o.dc_we || wr_o.dch_we) && wr_o.m_idx == 3'd1);
            AGU_WR_IDX_3D_M_2: cover (mode_3d && (wr_o.dc_we || wr_o.dch_we) && wr_o.m_idx == 3'd2);
            AGU_WR_IDX_3D_M_3: cover (mode_3d && (wr_o.dc_we || wr_o.dch_we) && wr_o.m_idx == 3'd3);

            AGU_RST_STEPPING: cover (reset_3d_q && !wr_any && op_i == reset_op_q);
            PIPE_STEP_STALL_3: cover (stall_hit_q);
            PIPE_STEP_BACK_TO_BACK: cover (back_q && pipe_i.step && mode_wr &&
                mode_q != back_mode_q);
            PIPE_CTL_STALL: cover (valid_q && !pipe_i.step &&
                ctl_i.mode != mode_q && ctl_i.p != ctl_q.p && ctl_i.imm != ctl_q.imm);
            PIPE_CTL_NO_ISS: cover (no_iss_q && !wr_any);
            PIPE_EMPTY_AFTER: cover (empty_after_q && !valid_q && !wr_any);
            PIPE_RST_STALLED: cover (reset_stalled_q && !wr_any);
            PIPE_RST_ISS: cover (reset_iss_q && !wr_any);
        end

        if (!rst_n) begin
            ctl_q <= '0;
            valid_q <= 1'b0;
            reset_3d_q <= defined && valid_q && mode_q == CT_AG_3D;
            reset_op_q <= op_i;
            reset_iss_q <= defined && pipe_i.iss;
            reset_stalled_q <= defined && stalled_before_reset_q;
            stalled_before_reset_q <= 1'b0;
            example_count_q <= '0;
            example_hit_q <= 1'b0;
            block_count_q <= '0;
            block_hit_q <= 1'b0;
            stall_count_q <= '0;
            stall_active_q <= 1'b0;
            stall_hit_q <= 1'b0;
            back_q <= 1'b0;
            no_iss_q <= 1'b0;
            empty_after_q <= 1'b0;
        end else begin
            reset_3d_q <= 1'b0;
            reset_iss_q <= 1'b0;
            reset_stalled_q <= 1'b0;
            stalled_before_reset_q <= valid_q && !pipe_i.step;
            if (pipe_i.step) begin
                valid_q <= pipe_i.iss;
                if (pipe_i.iss)
                    ctl_q <= ctl_i;
                else
                    ctl_q <= '0;
                end

            no_iss_q <= pipe_i.step && !pipe_i.iss &&
                ctl_i.mode inside {CT_AG_POST_M, CT_AG_POST_IMM, CT_AG_2D, CT_AG_3D};
            empty_after_q <= pipe_i.step && mode_wr;
            if (mode_wr && pipe_i.step) begin
                back_q <= 1'b1;
                back_mode_q <= mode_q;
            end else begin
                back_q <= 1'b0;
            end

            if (valid_q && mode_2d && pipe_i.step) begin
                if (example_count_q == 0 && op_i.p == 20'h70000 && op_i.dc == 0 &&
                    op_i.dn == 1 && op_i.dj == 4 && op_i.m == 28 &&
                    addr_o == 20'h70000 && wr_o.ptr == 20'h70004 && wr_o.dc == 1) begin
                    example_count_q <= 1;
                end else if (example_count_q == 1 && op_i.p == 20'h70004 && op_i.dc == 1 &&
                    op_i.dn == 1 && op_i.dj == 4 && op_i.m == 28 &&
                    addr_o == 20'h70004 && wr_o.ptr == 20'h70020 && wr_o.dc == 0) begin
                    example_count_q <= 2;
                end else if (example_count_q == 2 && op_i.p == 20'h70020 && op_i.dc == 0 &&
                    op_i.dn == 1 && op_i.dj == 4 && op_i.m == 28 &&
                    addr_o == 20'h70020 && wr_o.ptr == 20'h70024 && wr_o.dc == 1) begin
                    example_count_q <= 3;
                end else if (example_count_q == 3 && op_i.p == 20'h70024 && op_i.dc == 1 &&
                    op_i.dn == 1 && op_i.dj == 4 && op_i.m == 28 &&
                    addr_o == 20'h70024 && wr_o.ptr == 20'h70040 && wr_o.dc == 0) begin
                    example_count_q <= 4;
                    example_hit_q <= 1'b1;
                end else begin
                    example_count_q <= '0;
                end
            end else if (pipe_i.step) begin
                example_count_q <= '0;
            end

            if (valid_q && mode_3d && pipe_i.step) begin
                if (block_count_q == 0 && op_i.dc == 0 && op_i.dch == 0 &&
                    op_i.dn == 1 && op_i.dnh == 1 &&
                    op_i.dj != op_i.djh && op_i.dj != op_i.m && op_i.djh != op_i.m) begin
                    block_count_q <= 1;
                    block_p_q <= wr_o.ptr;
                    block_dc_q <= wr_o.dc;
                    block_dch_q <= wr_o.dch;
                    block_dn_q <= op_i.dn;
                    block_dnh_q <= op_i.dnh;
                    block_dj_q <= op_i.dj;
                    block_djh_q <= op_i.djh;
                    block_m_q <= op_i.m;
                end else if (block_count_q == 1 && op_i.p == block_p_q &&
                    op_i.dc == block_dc_q && op_i.dch == block_dch_q &&
                    op_i.dn == block_dn_q && op_i.dnh == block_dnh_q &&
                    op_i.dj == block_dj_q && op_i.djh == block_djh_q && op_i.m == block_m_q) begin
                    block_count_q <= 2;
                    block_p_q <= wr_o.ptr;
                    block_dc_q <= wr_o.dc;
                    block_dch_q <= wr_o.dch;
                end else if (block_count_q == 2 && op_i.p == block_p_q &&
                    op_i.dc == block_dc_q && op_i.dch == block_dch_q &&
                    op_i.dn == block_dn_q && op_i.dnh == block_dnh_q &&
                    op_i.dj == block_dj_q && op_i.djh == block_djh_q && op_i.m == block_m_q) begin
                    block_count_q <= 3;
                    block_p_q <= wr_o.ptr;
                    block_dc_q <= wr_o.dc;
                    block_dch_q <= wr_o.dch;
                end else if (block_count_q == 3 && op_i.p == block_p_q &&
                    op_i.dc == block_dc_q && op_i.dch == block_dch_q &&
                    op_i.dn == block_dn_q && op_i.dnh == block_dnh_q &&
                    op_i.dj == block_dj_q && op_i.djh == block_djh_q && op_i.m == block_m_q &&
                    wr_o.dc == 0 && wr_o.dch == 0) begin
                    block_count_q <= 4;
                    block_hit_q <= 1'b1;
                end else begin
                    block_count_q <= '0;
                end
            end else if (pipe_i.step) begin
                block_count_q <= '0;
            end

            if (valid_q && mode_q == CT_AG_POST_M) begin
                if (!pipe_i.step) begin
                    if (!stall_active_q) begin
                        stall_active_q <= 1'b1;
                        stall_count_q <= 1;
                        stall_wr_q <= wr_o;
                    end else if (wr_o == stall_wr_q && stall_count_q < 3'd3) begin
                        stall_count_q <= stall_count_q + 1'b1;
                    end else if (wr_o != stall_wr_q) begin
                        stall_active_q <= 1'b0;
                        stall_count_q <= '0;
                    end
                end else if (stall_active_q && stall_count_q >= 3 && wr_o == stall_wr_q) begin
                    stall_hit_q <= 1'b1;
                    stall_active_q <= 1'b0;
                end else begin
                    stall_active_q <= 1'b0;
                    stall_count_q <= '0;
                end
            end else if (pipe_i.step) begin
                stall_active_q <= 1'b0;
                stall_count_q <= '0;
            end
        end
    end
endmodule
/* verilator lint_on DECLFILENAME */

bind ct_agu ct_agu_covers coverage (.*);
