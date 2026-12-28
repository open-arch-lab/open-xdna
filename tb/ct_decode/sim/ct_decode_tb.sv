/* verilator lint_off IMPORTSTAR */
import ct_pkg::*;
/* verilator lint_on IMPORTSTAR */
/* verilator lint_off UNUSEDSIGNAL */
module ct_decode_tb #(parameter int TIER2 = 0) (
    input logic clk,
    input logic [127:0] pkt_i,
    output ct_rd_t rd_o,
    output ct_agrd_t [2:0] agrd_o,
    output ct_agu_ctl_t [2:0] agu_o,
    output ct_alu_ctl_t alu_o,
    output ct_mov_ctl_t mov_o,
    output ct_mova_ctl_t mova_o,
    output ct_br_ctl_t br_o,
    output ct_sys_ctl_t sys_o,
    output ct_iev_t iev_o,
    output ct_lk_ctl_t lk_o,
    output ct_ss_ctl_t ss_o,
    output ct_ms_ctl_t ms_o,
    output ct_tm_ctl_t tm_o,
    output ct_ls_ctl_t [2:0] ls_o,
    output ct_scd_ctl_t scd_o,
    output logic mcd_o,
    output ct_vmov_ctl_t vmov_o,
    output ct_vrd_t vrd_o,
    output ct_t2_t t2_o,
    output logic [7:0] env_width_o,
    output logic env_excess_o,
    output logic [15:0] env_errors_o
);
    ct_decode_env monitor (
        .clk(clk), .pkt_i(pkt_i), .width_o(env_width_o), .excess_o(env_excess_o),
        .errors_o(env_errors_o)
    );
    ct_decode #(.TIER2(TIER2)) dut (
        .pkt_i(pkt_i), .rd_o(rd_o), .agrd_o(agrd_o), .agu_o(agu_o),
        .alu_o(alu_o), .mov_o(mov_o), .mova_o(mova_o), .br_o(br_o),
        .sys_o(sys_o), .iev_o(iev_o), .lk_o(lk_o), .ss_o(ss_o),
        .ms_o(ms_o), .tm_o(tm_o), .ls_o(ls_o), .scd_o(scd_o),
        .mcd_o(mcd_o), .vmov_o(vmov_o), .vrd_o(vrd_o), .t2_o(t2_o)
    );
endmodule

/* verilator lint_on UNUSEDSIGNAL */
