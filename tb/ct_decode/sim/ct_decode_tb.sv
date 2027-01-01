// Connects ct_decode to plain vectors with the names of its ports.
module ct_decode_tb import ct_pkg::*; #(
    parameter int TIER2 = 1
) (
    input logic clk,
    input logic [127:0] pkt_i,
    output logic [$bits(ct_rd_t)-1:0] rd_o,
    output logic [3*$bits(ct_agrd_t)-1:0] agrd_o,
    output logic [3*$bits(ct_agu_ctl_t)-1:0] agu_o,
    output logic [$bits(ct_alu_ctl_t)-1:0] alu_o,
    output logic [$bits(ct_mov_ctl_t)-1:0] mov_o,
    output logic [$bits(ct_mova_ctl_t)-1:0] mova_o,
    output logic [$bits(ct_br_ctl_t)-1:0] br_o,
    output logic [$bits(ct_sys_ctl_t)-1:0] sys_o,
    output logic [$bits(ct_iev_t)-1:0] iev_o,
    output logic [$bits(ct_lk_ctl_t)-1:0] lk_o,
    output logic [$bits(ct_ss_ctl_t)-1:0] ss_o,
    output logic [$bits(ct_ms_ctl_t)-1:0] ms_o,
    output logic [$bits(ct_tm_ctl_t)-1:0] tm_o,
    output logic [3*$bits(ct_ls_ctl_t)-1:0] ls_o,
    output logic [$bits(ct_scd_ctl_t)-1:0] scd_o,
    output logic mcd_o,
    output logic [$bits(ct_vmov_ctl_t)-1:0] vmov_o,
    output logic [$bits(ct_vrd_t)-1:0] vrd_o,
    output logic [$bits(ct_t2_t)-1:0] t2_o
);
    ct_decode #(.TIER2(TIER2)) dut (
        .pkt_i(pkt_i),
        .rd_o(rd_o),
        .agrd_o(agrd_o),
        .agu_o(agu_o),
        .alu_o(alu_o),
        .mov_o(mov_o),
        .mova_o(mova_o),
        .br_o(br_o),
        .sys_o(sys_o),
        .iev_o(iev_o),
        .lk_o(lk_o),
        .ss_o(ss_o),
        .ms_o(ms_o),
        .tm_o(tm_o),
        .ls_o(ls_o),
        .scd_o(scd_o),
        .mcd_o(mcd_o),
        .vmov_o(vmov_o),
        .vrd_o(vrd_o),
        .t2_o(t2_o)
    );

    // The simulation driver advances a clock even for a combinational DUT.
    wire unused_clk = clk;
endmodule
