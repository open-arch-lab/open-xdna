/* verilator lint_off UNUSEDSIGNAL */
module ct_agu_sva import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_agu_ctl_t ctl_i,
    input ct_agop_t op_i
);
    logic defined_q;
    logic e1_valid_q;
    logic stall_q;
    logic [3:0] sequence_q;
    ct_agop_t stall_op_q;
    logic [31:0] pipe_env_step_hits;
    logic [31:0] pipe_env_step_errors;
    logic [31:0] pipe_env_ctl_hits;
    logic [31:0] pipe_env_ctl_errors;
    string selected_sva;

    function automatic logic enabled(input string rule);
        enabled = (selected_sva == "") || (selected_sva == rule);
    endfunction

    initial begin
        defined_q = 1'b0;
        e1_valid_q = 1'b0;
        stall_q = 1'b0;
        sequence_q = '0;
        stall_op_q = '0;
        pipe_env_step_hits = '0;
        pipe_env_step_errors = '0;
        pipe_env_ctl_hits = '0;
        pipe_env_ctl_errors = '0;
        selected_sva = "";
        void'($value$plusargs("sva=%s", selected_sva));
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            defined_q <= 1'b1;
            e1_valid_q <= 1'b0;
            stall_q <= 1'b0;
            sequence_q <= '0;
        end else if (defined_q) begin
            if (enabled("PIPE_ENV_STEP") && pipe_i.iss) begin
                pipe_env_step_hits <= pipe_env_step_hits + 1'b1;
                if (!pipe_i.step || pipe_i.seq != sequence_q) begin
                    pipe_env_step_errors <= pipe_env_step_errors + 1'b1;
                    $display("SVA ERROR PIPE_ENV_STEP");
                end
            end
            if (enabled("PIPE_ENV_STEP") && !pipe_i.step && e1_valid_q) begin
                pipe_env_step_hits <= pipe_env_step_hits + 1'b1;
                if (stall_q && op_i != stall_op_q) begin
                    pipe_env_step_errors <= pipe_env_step_errors + 1'b1;
                    $display("SVA ERROR PIPE_ENV_STEP");
                end
            end
            if (enabled("PIPE_ENV_STEP") && pipe_i.step && e1_valid_q && stall_q
                    && op_i != stall_op_q) begin
                pipe_env_step_errors <= pipe_env_step_errors + 1'b1;
                $display("SVA ERROR PIPE_ENV_STEP");
            end
            if (enabled("PIPE_ENV_CTL") && pipe_i.iss) begin
                pipe_env_ctl_hits <= pipe_env_ctl_hits + 1'b1;
                if (ctl_i.mode > CT_AG_SP_INC
                        || (ctl_i.mode == CT_AG_3D && ctl_i.m > 3)) begin
                    pipe_env_ctl_errors <= pipe_env_ctl_errors + 1'b1;
                    $display("SVA ERROR PIPE_ENV_CTL");
                end
            end
            if (pipe_i.iss)
                sequence_q <= sequence_q + 4'd1;
            if (pipe_i.step) begin
                stall_q <= 1'b0;
                e1_valid_q <= pipe_i.iss;
            end else if (e1_valid_q) begin
                stall_q <= 1'b1;
                stall_op_q <= op_i;
            end
        end
    end
endmodule
/* verilator lint_on UNUSEDSIGNAL */

bind ct_agu ct_agu_sva pin_checks (
    .clk(clk),
    .rst_n(rst_n),
    .pipe_i(pipe_i),
    .ctl_i(ctl_i),
    .op_i(op_i)
);
