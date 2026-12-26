/* Independent pin-only checks for ct_mov. */
module ct_mov_sva import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_mov_ctl_t ctl_i,
    input ct_mova_ctl_t mova_i,
    input ct_swr_t [1:0] vx_i,
    input logic [31:0] src_i,
    input ct_cr_t cr_i,
    input ct_sr_t sr_i,
    input ct_zol_t zol_i,
    input logic [63:0] cntr_i,
    input ct_swr_t mova_o,
    input ct_swr_t wr_o,
    input ct_swr_t wrh_o,
    input logic conflict_o
);
    logic [8:0][31:0] hits;
    logic [5:0][31:0] errors;
    logic defined_q;
    logic [7:1] valid_q;
    ct_mov_ctl_t stage_ctl [1:7];
    logic [3:0] expected_stage;
    logic expected_valid;
    logic [3:0] writer_count;
    logic cntr_stall_q;
    logic [63:0] cntr_q;
    ct_swr_t wr_q, wrh_q, mova_q;
    logic reset_prev;
    logic reset_check_q;
    logic env_poison_q;
    logic prev_step_q;
    logic prev_rst_q;
    logic [31:0] src_q;
    ct_cr_t cr_q;
    ct_sr_t sr_q;
    ct_zol_t zol_q;
    string selected_sva;

    function automatic logic enabled(input string rule);
        enabled = (selected_sva == "") || (selected_sva == rule);
    endfunction

    function automatic logic has_write(input integer stage);
        has_write = valid_q[stage] &&
            ((stage == 1 && stage_ctl[stage].op != CT_MOV_NOP &&
              (stage_ctl[stage].op != CT_MOV_REG ||
               stage_ctl[stage].dly == 3'(stage - 1))) ||
             (stage_ctl[stage].op == CT_MOV_REG &&
              stage_ctl[stage].dly == 3'(stage - 1)));
    endfunction

    wire e2_valid = valid_q[2];
    wire e2_dly1 = e2_valid && stage_ctl[2].op == CT_MOV_REG &&
                   stage_ctl[2].dly == 1;
    wire env_empty_ok = e2_valid || (!vx_i[0].we && !vx_i[1].we);
    wire env_stage_ok = !vx_i[0].we || (vx_i[0].stg == 2 &&
                                       (!vx_i[1].we || vx_i[1].stg == 2));
    wire env_dst_ok = !vx_i[0].we || (vx_i[0].dst.cls == CT_RC_R &&
                                     (!vx_i[1].we || vx_i[1].dst.cls == CT_RC_R));
    wire env_pair_ok = !vx_i[1].we || vx_i[0].we;
    wire env_slot_ok = !vx_i[0].we || !e2_dly1;
    wire env_vx_ok = env_empty_ok && env_stage_ok && env_dst_ok &&
                     env_pair_ok && env_slot_ok;
    wire env_opnd_ok = prev_step_q ||
        (src_i == src_q && cr_i == cr_q && sr_i == sr_q && zol_i == zol_q);
    wire env_opnd_fire = defined_q && rst_n && prev_rst_q && !prev_step_q;
    wire env_fire = defined_q && rst_n;
    wire unused_pin_bits = ^pipe_i.seq ^ ^mova_i ^ ^mova_o.dst ^ ^mova_o.data ^
                           ^mova_o.stg ^ ^wr_o.dst ^ ^wr_o.data ^ ^wr_o.stg ^
                           ^wrh_o.dst ^ ^wrh_o.data ^ ^wrh_o.stg ^ ^wr_q.dst ^
                           ^wr_q.stg ^ ^wrh_q.dst ^ ^wrh_q.stg ^ ^mova_q.we ^ ^mova_q.dst ^
                           ^mova_q.data ^ ^mova_q.stg;
    wire behavior_fire = defined_q && !env_poison_q;

    initial begin
        hits = '0;
        errors = '0;
        defined_q = 1'b0;
        valid_q = '0;
        cntr_stall_q = 1'b0;
        cntr_q = '0;
        wr_q = '0;
        wrh_q = '0;
        mova_q = '0;
        reset_prev = 1'b0;
        reset_check_q = 1'b0;
        env_poison_q = 1'b0;
        prev_step_q = 1'b1;
        prev_rst_q = 1'b0;
        src_q = '0;
        cr_q = '0;
        sr_q = '0;
        zol_q = '0;
        selected_sva = "";
        void'($value$plusargs("sva=%s", selected_sva));
    end

    always_comb begin
        expected_valid = 1'b0;
        expected_stage = 0;
        writer_count = 4'(vx_i[0].we);
        for (int k = 1; k < 8; k++) begin
            writer_count += 4'(has_write(k));
            if (has_write(k) && !expected_valid) begin
                expected_valid = 1'b1;
                expected_stage = 4'(k);
            end
        end
        if (vx_i[0].we && (!expected_valid || expected_stage > 2)) begin
            expected_valid = 1'b1;
            expected_stage = 2;
        end
    end

    always_ff @(posedge clk) begin
        prev_step_q <= pipe_i.step;
        prev_rst_q <= rst_n;
        src_q <= src_i;
        cr_q <= cr_i;
        sr_q <= sr_i;
        zol_q <= zol_i;
        cntr_stall_q <= valid_q[1] && stage_ctl[1].op == CT_MOV_CNTR &&
                        !pipe_i.step;
        cntr_q <= cntr_i;
        wr_q <= wr_o;
        wrh_q <= wrh_o;
        mova_q <= mova_o;
        reset_check_q <= reset_prev && rst_n;
        reset_prev <= !rst_n;
        if (env_fire) begin
            if (!env_empty_ok) errors[0] <= errors[0] + 1;
            if (!env_stage_ok) errors[1] <= errors[1] + 1;
            if (!env_dst_ok) errors[2] <= errors[2] + 1;
            if (!env_pair_ok) errors[3] <= errors[3] + 1;
            if (!env_slot_ok) errors[4] <= errors[4] + 1;
            if (!env_vx_ok)
                env_poison_q <= 1'b1;
        end
        if (env_opnd_fire && !env_opnd_ok) begin
            errors[5] <= errors[5] + 1;
            env_poison_q <= 1'b1;
        end
        if (!rst_n)
            env_poison_q <= 1'b0;
        if (behavior_fire) begin
            if (pipe_i.step && conflict_o)
                hits[0] <= hits[0] + 1;
            if (pipe_i.step && !conflict_o)
                hits[1] <= hits[1] + 1;
            if (!rst_n || (reset_check_q && rst_n))
                hits[2] <= hits[2] + 1;
            if (expected_valid && !conflict_o)
                hits[3] <= hits[3] + 1;
            if (valid_q[1] && stage_ctl[1].op == CT_MOV_CNTR && !pipe_i.step)
                hits[4] <= hits[4] + 1;
            if (mova_i.valid)
                hits[5] <= hits[5] + 1;
            if (vx_i[0].we)
                hits[6] <= hits[6] + 1;
            if (expected_valid)
                hits[7] <= hits[7] + 1;
            if (conflict_o)
                hits[8] <= hits[8] + 1;
        end
        if (!rst_n) begin
            valid_q <= '0;
            for (int k = 1; k < 8; k++)
                stage_ctl[k] <= '0;
            defined_q <= 1'b1;
        end else if (pipe_i.step) begin
            for (int k = 7; k > 1; k--) begin
                valid_q[k] <= valid_q[k - 1];
                stage_ctl[k] <= stage_ctl[k - 1];
            end
            valid_q[1] <= pipe_i.iss;
            if (pipe_i.iss)
                stage_ctl[1] <= ctl_i;
        end
    end

    a_MOV_ENV_VX_EMPTY: assert property (@(posedge clk)
        env_fire |-> env_empty_ok)
        else begin $display("SVA ERROR MOV_ENV_VX"); errors[0] <= errors[0] + 1; end
    a_MOV_ENV_VX_STAGE: assert property (@(posedge clk)
        env_fire |-> env_stage_ok)
        else begin $display("SVA ERROR MOV_ENV_VX"); errors[1] <= errors[1] + 1; end
    a_MOV_ENV_VX_DST: assert property (@(posedge clk)
        env_fire |-> env_dst_ok)
        else begin $display("SVA ERROR MOV_ENV_VX"); errors[2] <= errors[2] + 1; end
    a_MOV_ENV_VX_PAIR: assert property (@(posedge clk)
        env_fire |-> env_pair_ok)
        else begin $display("SVA ERROR MOV_ENV_VX"); errors[3] <= errors[3] + 1; end
    a_MOV_ENV_VX_SLOT: assert property (@(posedge clk)
        env_fire |-> env_slot_ok)
        else begin $display("SVA ERROR MOV_ENV_VX"); errors[4] <= errors[4] + 1; end

    a_PIPE_ENV_OPND: assert property (@(posedge clk)
        env_opnd_fire |-> env_opnd_ok)
        else begin $display("SVA ERROR PIPE_ENV_OPND");
            errors[5] <= errors[5] + 1; end

    // Both directions, except in a cycle that violates MOV_ENV_VX.
    a_MOV_CONFLICT_REPORTED: assert property (@(posedge clk)
        enabled("MOV_CONFLICT") && behavior_fire && env_vx_ok &&
        pipe_i.step && writer_count > 1 |-> conflict_o)
        else begin $display("SVA MOV_CONFLICT"); $fatal(1, "SVA MOV_CONFLICT"); end
    a_MOV_CONFLICT_REAL: assert property (@(posedge clk)
        enabled("MOV_CONFLICT") && behavior_fire && env_vx_ok && conflict_o
        |-> (pipe_i.step && writer_count > 1))
        else begin $display("SVA MOV_CONFLICT"); $fatal(1, "SVA MOV_CONFLICT"); end
    a_MOV_RST: assert property (@(posedge clk)
        enabled("MOV_RST") && behavior_fire && env_vx_ok && env_opnd_ok && reset_prev && rst_n |->
        (!mova_o.we && !wr_o.we && !wrh_o.we))
        else begin $display("SVA MOV_RST"); $fatal(1, "SVA MOV_RST"); end
    a_MOV_STAGE: assert property (@(posedge clk)
        enabled("MOV_STAGE") && behavior_fire && rst_n && wr_o.we
        |-> (wr_o.stg >= 1 && wr_o.stg <= 7))
        else begin $display("SVA MOV_STAGE"); $fatal(1, "SVA MOV_STAGE"); end
    a_MOV_CNTR: assert property (@(posedge clk)
        enabled("MOV_CNTR") && behavior_fire && cntr_stall_q
        |-> (wr_q.we && wr_q.data == cntr_q[31:0] && wrh_q.we &&
             wrh_q.data == cntr_q[63:32]))
        else begin $display("SVA MOV_CNTR"); $fatal(1, "SVA MOV_CNTR"); end
    a_MOV_MOVA: assert property (@(posedge clk)
        enabled("MOV_MOVA") && behavior_fire && rst_n && mova_i.valid && pipe_i.step
        |=> (!mova_o.we || mova_o.stg == 1))
        else begin $display("SVA MOV_MOVA"); $fatal(1, "SVA MOV_MOVA"); end
endmodule

bind ct_mov ct_mov_sva pin_checks (.*);
