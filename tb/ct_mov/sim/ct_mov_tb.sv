/* verilator lint_off IMPORTSTAR */
import ct_pkg::*;
/* verilator lint_on IMPORTSTAR */

module ct_mov_tb(
    input logic clk,
    input logic rst_n,
    input ct_pipe_t pipe_i,
    input ct_mov_ctl_t ctl_i,
    input ct_mova_ctl_t mova_i,
    input logic [31:0] src_i,
    input ct_cr_t cr_i,
    input ct_sr_t sr_i,
    input ct_zol_t zol_i,
    input logic [31:0] core_id_i,
    input logic [63:0] cntr_i,
    input ct_swr_t [1:0] vx_i,
    output ct_swr_t mova_o,
    output ct_swr_t wr_o,
    output ct_swr_t wrh_o,
    output logic conflict_o,
    output logic [287:0] assertion_hits,
    output logic [191:0] assertion_errors
);
    ct_mov dut (
        .clk(clk),
        .rst_n(rst_n),
        .pipe_i(pipe_i),
        .ctl_i(ctl_i),
        .mova_i(mova_i),
        .src_i(src_i),
        .cr_i(cr_i),
        .sr_i(sr_i),
        .zol_i(zol_i),
        .core_id_i(core_id_i),
        .cntr_i(cntr_i),
        .vx_i(vx_i),
        .mova_o(mova_o),
        .wr_o(wr_o),
        .wrh_o(wrh_o),
        .conflict_o(conflict_o)
    );

    assign assertion_hits = dut.pin_checks.hits;
    assign assertion_errors = dut.pin_checks.errors;
endmodule
