/* verilator lint_off UNUSEDSIGNAL */
module ct_csr_sva import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_swr_t [1:0] wr_i,
    input ct_cr_t cr_o,
    input ct_sr_t sr_o
);
    logic [3:0][31:0] hits;
    logic [1:0][31:0] errors;
    logic defined_q;
    logic env_bad_q;
    logic [3:0] seq_q;
    logic prev_step_q;
    logic prev_rst_q;
    string selected_sva;

    function automatic logic enabled(input string rule);
        enabled = selected_sva == "" || selected_sva == rule;
    endfunction

    function automatic logic writes_sticky(input ct_swr_t w, input logic [4:0] index);
        writes_sticky = w.we && w.dst.cls == CT_RC_SR && w.dst.idx == index;
    endfunction

    wire pipe_bad = (pipe_i.iss && !pipe_i.step) ||
                    (pipe_i.iss && pipe_i.seq != seq_q);
    wire env_bad = (wr_i[0].we && wr_i[0].stg != 1) ||
                   (wr_i[0].we && wr_i[0].dst.cls == CT_RC_SR) ||
                   (wr_i[1].we && (wr_i[1].stg < 1 || wr_i[1].stg > 7));

    initial begin
        selected_sva = "";
        void'($value$plusargs("sva=%s", selected_sva));
        hits = '0;
        errors = '0;
        defined_q = 1'b0;
        env_bad_q = 1'b0;
        seq_q = '0;
        prev_step_q = 1'b0;
        prev_rst_q = 1'b0;
    end

    always_ff @(posedge clk) begin
        if (defined_q && rst_n) begin
            if (prev_rst_q && !prev_step_q && !env_bad_q)
                hits[0] <= hits[0] + 1'b1;
            if (|{sr_o.compr_uf, sr_o.f2f, sr_o.f2i, sr_o.fp,
                 sr_o.srs_of, sr_o.sparse_of, sr_o.ups_of} && !env_bad_q)
                hits[1] <= hits[1] + 1'b1;
            if (pipe_i.iss && !env_bad_q)
                hits[2] <= hits[2] + 1'b1;
            if ((wr_i[0].we || wr_i[1].we) && !env_bad_q)
                hits[3] <= hits[3] + 1'b1;
            if (pipe_bad && !env_bad_q)
                errors[0] <= errors[0] + 1'b1;
            if (env_bad && !env_bad_q)
                errors[1] <= errors[1] + 1'b1;
            if (pipe_bad || env_bad)
                env_bad_q <= 1'b1;
            if (pipe_i.iss)
                seq_q <= seq_q + 1'b1;
        end
        if (!rst_n) begin
            defined_q <= 1'b1;
            env_bad_q <= 1'b0;
            seq_q <= '0;
        end
        prev_step_q <= pipe_i.step;
        prev_rst_q <= rst_n;
    end

    a_CSR_STEP: assert property (@(posedge clk) enabled("CSR_STEP") &&
        $past(defined_q && !env_bad_q && rst_n && !pipe_i.step && !pipe_bad) &&
        !env_bad_q && !env_bad && !pipe_bad |->
        (cr_o == $past(cr_o) && sr_o == $past(sr_o)))
        else begin $display("SVA CSR_STEP"); $fatal(1, "SVA CSR_STEP"); end

    a_CSR_STICKY: assert property (@(posedge clk) enabled("CSR_STICKY") &&
        $past(defined_q && !env_bad_q && rst_n) && rst_n |->
        ($past(writes_sticky(wr_i[0], 1) || writes_sticky(wr_i[1], 1)) ||
         ($past(sr_o.compr_uf) == 1'b0) ||
         ((sr_o.compr_uf | $past(sr_o.compr_uf)) == sr_o.compr_uf)) &&
        ($past(writes_sticky(wr_i[0], 2) || writes_sticky(wr_i[1], 2)) ||
         ($past(sr_o.f2f) == '0) ||
         ((sr_o.f2f | $past(sr_o.f2f)) == sr_o.f2f)) &&
        ($past(writes_sticky(wr_i[0], 3) || writes_sticky(wr_i[1], 3)) ||
         ($past(sr_o.f2i) == '0) ||
         ((sr_o.f2i | $past(sr_o.f2i)) == sr_o.f2i)) &&
        ($past(writes_sticky(wr_i[0], 4) || writes_sticky(wr_i[1], 4)) ||
         ($past(sr_o.fp) == '0) ||
         ((sr_o.fp | $past(sr_o.fp)) == sr_o.fp)) &&
        ($past(writes_sticky(wr_i[0], 6) || writes_sticky(wr_i[1], 6)) ||
         ($past(sr_o.srs_of) == 1'b0) ||
         ((sr_o.srs_of | $past(sr_o.srs_of)) == sr_o.srs_of)) &&
        ($past(writes_sticky(wr_i[0], 8) || writes_sticky(wr_i[1], 8)) ||
         ($past(sr_o.sparse_of) == 1'b0) ||
         ((sr_o.sparse_of | $past(sr_o.sparse_of)) == sr_o.sparse_of)) &&
        ($past(writes_sticky(wr_i[0], 9) || writes_sticky(wr_i[1], 9)) ||
         ($past(sr_o.ups_of) == 1'b0) ||
         ((sr_o.ups_of | $past(sr_o.ups_of)) == sr_o.ups_of)))
        else begin $display("SVA CSR_STICKY"); $fatal(1, "SVA CSR_STICKY"); end

    a_PIPE_ENV_STEP: assert property (@(posedge clk) enabled("PIPE_ENV_STEP") &&
        defined_q && rst_n |-> !pipe_bad)
        else $display("SVA ERROR PIPE_ENV_STEP");

    a_CSR_ENV_STG: assert property (@(posedge clk) enabled("CSR_ENV_STG") &&
        defined_q && rst_n |-> !env_bad)
        else $display("SVA ERROR CSR_ENV_STG");
endmodule

bind ct_csr ct_csr_sva pin_checks (.*);
/* verilator lint_on UNUSEDSIGNAL */
