// Generated from docs/spec/ct/yaml/ct_mem.yaml by scripts/gen_spec.py. Do not edit.
// Instances and wires only. A wire is named after the instance and the port that it belongs to.
module ct_mem import oxd_pkg::*, dma_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [6:0] col_i,
    input logic [4:0] row_i,
    input oxd_dm_req_t [11:0] dm_req_i,
    output oxd_dm_rsp_t [11:0] dm_rsp_o,
    input oxd_lock_req_t [3:0] lk_req_i,
    output logic [3:0] lk_gnt_o,
    input oxd_axis32_t [1:0] s2mm_i,
    output logic [1:0] s2mm_ready_o,
    output oxd_axis32_t [1:0] mm2s_o,
    input logic [1:0] mm2s_ready_i,
    output oxd_axis32_t [3:0] tok_o,
    input logic [3:0] tok_ready_i,
    input logic [3:0] cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic [3:0] cfg_ack_o,
    output logic [3:0][31:0] cfg_rdata_o,
    output dma_evt_t [3:0] dma_evt_o,
    output logic [3:0] dma_err_o,
    output logic [7:0] conf_o,
    output logic lk_err_o
);


    // Outputs of the instances.
    oxd_dm_rsp_t [11:0] u_arb_core_rsp_o;
    oxd_bank_rsp_t [3:0] u_arb_dma_rsp_o;
    logic [7:0] u_arb_sram_ce_o;
    logic [7:0] u_arb_sram_we_o;
    logic [7:0][8:0] u_arb_sram_addr_o;
    logic [7:0][3:0] u_arb_sram_wmask_o;
    logic [7:0][127:0] u_arb_sram_wdata_o;
    logic u_arb_cfg_ack_o;
    logic [31:0] u_arb_cfg_rdata_o;
    logic [7:0] u_arb_conf_o;
    logic [7:0][127:0] u_ram_rdata_o;
    logic [7:0] u_lock_lk_gnt_o;
    logic u_lock_cfg_ack_o;
    logic [31:0] u_lock_cfg_rdata_o;
    logic u_lock_lk_err_o;
    logic [1:0] u_dma_s2mm_ready_o;
    oxd_axis32_t [1:0] u_dma_mm2s_o;
    oxd_bank_req_t [3:0] u_dma_mem_req_o;
    oxd_lock_req_t [3:0] u_dma_lk_req_o;
    oxd_axis32_t [3:0] u_dma_tok_o;
    logic [1:0] u_dma_cfg_ack_o;
    logic [1:0][31:0] u_dma_cfg_rdata_o;
    logic [3:0] u_dma_err_o;
    dma_evt_t [3:0] u_dma_evt_o;

    // Outputs that nothing or only a part of the design uses.
    /* verilator lint_off UNUSEDSIGNAL */
    logic [7:0] u_lock_lk_pend_o;
    /* verilator lint_on UNUSEDSIGNAL */

    // Inputs that come from several sources.
    logic [7:0][127:0] u_arb_sram_rdata_i;
    assign u_arb_sram_rdata_i[0] = u_ram_rdata_o[0];
    assign u_arb_sram_rdata_i[1] = u_ram_rdata_o[1];
    assign u_arb_sram_rdata_i[2] = u_ram_rdata_o[2];
    assign u_arb_sram_rdata_i[3] = u_ram_rdata_o[3];
    assign u_arb_sram_rdata_i[4] = u_ram_rdata_o[4];
    assign u_arb_sram_rdata_i[5] = u_ram_rdata_o[5];
    assign u_arb_sram_rdata_i[6] = u_ram_rdata_o[6];
    assign u_arb_sram_rdata_i[7] = u_ram_rdata_o[7];
    logic [7:0] u_ram_ce_i;
    assign u_ram_ce_i[0] = u_arb_sram_ce_o[0];
    assign u_ram_ce_i[1] = u_arb_sram_ce_o[1];
    assign u_ram_ce_i[2] = u_arb_sram_ce_o[2];
    assign u_ram_ce_i[3] = u_arb_sram_ce_o[3];
    assign u_ram_ce_i[4] = u_arb_sram_ce_o[4];
    assign u_ram_ce_i[5] = u_arb_sram_ce_o[5];
    assign u_ram_ce_i[6] = u_arb_sram_ce_o[6];
    assign u_ram_ce_i[7] = u_arb_sram_ce_o[7];
    logic [7:0] u_ram_we_i;
    assign u_ram_we_i[0] = u_arb_sram_we_o[0];
    assign u_ram_we_i[1] = u_arb_sram_we_o[1];
    assign u_ram_we_i[2] = u_arb_sram_we_o[2];
    assign u_ram_we_i[3] = u_arb_sram_we_o[3];
    assign u_ram_we_i[4] = u_arb_sram_we_o[4];
    assign u_ram_we_i[5] = u_arb_sram_we_o[5];
    assign u_ram_we_i[6] = u_arb_sram_we_o[6];
    assign u_ram_we_i[7] = u_arb_sram_we_o[7];
    logic [7:0][8:0] u_ram_addr_i;
    assign u_ram_addr_i[0] = u_arb_sram_addr_o[0];
    assign u_ram_addr_i[1] = u_arb_sram_addr_o[1];
    assign u_ram_addr_i[2] = u_arb_sram_addr_o[2];
    assign u_ram_addr_i[3] = u_arb_sram_addr_o[3];
    assign u_ram_addr_i[4] = u_arb_sram_addr_o[4];
    assign u_ram_addr_i[5] = u_arb_sram_addr_o[5];
    assign u_ram_addr_i[6] = u_arb_sram_addr_o[6];
    assign u_ram_addr_i[7] = u_arb_sram_addr_o[7];
    logic [7:0][3:0] u_ram_wmask_i;
    assign u_ram_wmask_i[0] = u_arb_sram_wmask_o[0];
    assign u_ram_wmask_i[1] = u_arb_sram_wmask_o[1];
    assign u_ram_wmask_i[2] = u_arb_sram_wmask_o[2];
    assign u_ram_wmask_i[3] = u_arb_sram_wmask_o[3];
    assign u_ram_wmask_i[4] = u_arb_sram_wmask_o[4];
    assign u_ram_wmask_i[5] = u_arb_sram_wmask_o[5];
    assign u_ram_wmask_i[6] = u_arb_sram_wmask_o[6];
    assign u_ram_wmask_i[7] = u_arb_sram_wmask_o[7];
    logic [7:0][127:0] u_ram_wdata_i;
    assign u_ram_wdata_i[0] = u_arb_sram_wdata_o[0];
    assign u_ram_wdata_i[1] = u_arb_sram_wdata_o[1];
    assign u_ram_wdata_i[2] = u_arb_sram_wdata_o[2];
    assign u_ram_wdata_i[3] = u_arb_sram_wdata_o[3];
    assign u_ram_wdata_i[4] = u_arb_sram_wdata_o[4];
    assign u_ram_wdata_i[5] = u_arb_sram_wdata_o[5];
    assign u_ram_wdata_i[6] = u_arb_sram_wdata_o[6];
    assign u_ram_wdata_i[7] = u_arb_sram_wdata_o[7];
    oxd_lock_req_t [7:0] u_lock_lk_req_i;
    assign u_lock_lk_req_i[0] = lk_req_i[0];
    assign u_lock_lk_req_i[1] = lk_req_i[1];
    assign u_lock_lk_req_i[2] = lk_req_i[2];
    assign u_lock_lk_req_i[3] = lk_req_i[3];
    assign u_lock_lk_req_i[4] = u_dma_lk_req_o[0];
    assign u_lock_lk_req_i[5] = u_dma_lk_req_o[1];
    assign u_lock_lk_req_i[6] = u_dma_lk_req_o[2];
    assign u_lock_lk_req_i[7] = u_dma_lk_req_o[3];

    // Outputs of this module.
    assign dm_rsp_o = u_arb_core_rsp_o;
    assign lk_gnt_o = u_lock_lk_gnt_o[3:0];
    assign s2mm_ready_o = u_dma_s2mm_ready_o;
    assign mm2s_o = u_dma_mm2s_o;
    assign tok_o = u_dma_tok_o;
    assign cfg_ack_o[0] = u_arb_cfg_ack_o;
    assign cfg_ack_o[1] = u_lock_cfg_ack_o;
    assign cfg_ack_o[3:2] = u_dma_cfg_ack_o;
    assign cfg_rdata_o[0] = u_arb_cfg_rdata_o;
    assign cfg_rdata_o[1] = u_lock_cfg_rdata_o;
    assign cfg_rdata_o[3:2] = u_dma_cfg_rdata_o;
    assign dma_evt_o = u_dma_evt_o;
    assign dma_err_o = u_dma_err_o;
    assign conf_o = u_arb_conf_o;
    assign lk_err_o = u_lock_lk_err_o;

    ct_dm_arb u_arb (
        .clk(clk),
        .rst_n(rst_n),
        .core_req_i(dm_req_i),
        .core_rsp_o(u_arb_core_rsp_o),
        .dma_req_i(u_dma_mem_req_o),
        .dma_rsp_o(u_arb_dma_rsp_o),
        .sram_ce_o(u_arb_sram_ce_o),
        .sram_we_o(u_arb_sram_we_o),
        .sram_addr_o(u_arb_sram_addr_o),
        .sram_wmask_o(u_arb_sram_wmask_o),
        .sram_wdata_o(u_arb_sram_wdata_o),
        .sram_rdata_i(u_arb_sram_rdata_i),
        .cfg_req_i(cfg_req_i[0]),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_arb_cfg_ack_o),
        .cfg_rdata_o(u_arb_cfg_rdata_o),
        .conf_o(u_arb_conf_o)
    );

    for (genvar i = 0; i < 8; i++) begin : gen_u_ram
        oxd_sram #(.DEPTH(512), .ADDR_W(9)) u_ram (
            .clk(clk),
            .ce_i(u_ram_ce_i[i]),
            .we_i(u_ram_we_i[i]),
            .addr_i(u_ram_addr_i[i]),
            .wmask_i(u_ram_wmask_i[i]),
            .wdata_i(u_ram_wdata_i[i]),
            .rdata_o(u_ram_rdata_o[i])
        );
    end

    ct_lock u_lock (
        .clk(clk),
        .rst_n(rst_n),
        .lk_req_i(u_lock_lk_req_i),
        .lk_gnt_o(u_lock_lk_gnt_o),
        .lk_pend_o(u_lock_lk_pend_o),
        .cfg_req_i(cfg_req_i[1]),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_lock_cfg_ack_o),
        .cfg_rdata_o(u_lock_cfg_rdata_o),
        .lk_err_o(u_lock_lk_err_o)
    );

    dma_engine u_dma (
        .clk(clk),
        .rst_n(rst_n),
        .col_i(col_i),
        .row_i(row_i),
        .s2mm_i(s2mm_i),
        .s2mm_ready_o(u_dma_s2mm_ready_o),
        .mm2s_o(u_dma_mm2s_o),
        .mm2s_ready_i(mm2s_ready_i),
        .mem_req_o(u_dma_mem_req_o),
        .mem_rsp_i(u_arb_dma_rsp_o),
        .lk_req_o(u_dma_lk_req_o),
        .lk_gnt_i(u_lock_lk_gnt_o[7:4]),
        .lk_pend_i(u_lock_lk_pend_o[7:4]),
        .tok_o(u_dma_tok_o),
        .tok_ready_i(tok_ready_i),
        .cfg_req_i(cfg_req_i[3:2]),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_dma_cfg_ack_o),
        .cfg_rdata_o(u_dma_cfg_rdata_o),
        .err_o(u_dma_err_o),
        .evt_o(u_dma_evt_o)
    );
endmodule
