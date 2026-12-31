// Connects ct_lockq to plain vectors with the names of its ports.
module ct_lockq_tb import oxd_pkg::*, ct_pkg::*; #(
    parameter int LOCK_Q_DEPTH = 8
) (
    input logic clk,
    input logic rst_n,
    input logic [$bits(ct_pipe_t)-1:0] pipe_i,
    input logic [2:0] nbr_i,
    input logic [$bits(ct_lk_ctl_t)-1:0] ctl_i,
    input logic [5:0] a_i,
    input logic [6:0] b_i,
    input logic r26_i,
    input logic [9:0] st_pend_i,
    input logic quiesce_i,
    output logic [4*$bits(oxd_lock_req_t)-1:0] lk_req_o,
    input logic [3:0] lk_gnt_i,
    output logic [3:0] stall_o,
    output logic full_o,
    output logic evt_unavail_o,
    output logic idle_o
);
    ct_lockq #(.LOCK_Q_DEPTH(LOCK_Q_DEPTH)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .pipe_i(pipe_i),
        .nbr_i(nbr_i),
        .ctl_i(ctl_i),
        .a_i(a_i),
        .b_i(b_i),
        .r26_i(r26_i),
        .st_pend_i(st_pend_i),
        .quiesce_i(quiesce_i),
        .lk_req_o(lk_req_o),
        .lk_gnt_i(lk_gnt_i),
        .stall_o(stall_o),
        .full_o(full_o),
        .evt_unavail_o(evt_unavail_o),
        .idle_o(idle_o)
    );
endmodule
