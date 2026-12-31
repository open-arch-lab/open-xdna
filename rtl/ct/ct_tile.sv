// Generated from docs/spec/ct/yaml/ct_tile.yaml by scripts/gen_spec.py. Do not edit.
// Instances and wires only. A wire is named after the instance and the port that it belongs to.
module ct_tile import oxd_pkg::*, ct_pkg::*, dma_pkg::*, noc_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [2:0] nbr_i,
    input logic [6:0] col_i,
    input logic [4:0] row_i,
    output oxd_dm_req_t [2:0] dm_s_req_o,
    input oxd_dm_rsp_t [2:0] dm_s_rsp_i,
    output oxd_lock_req_t lk_s_req_o,
    input logic lk_s_gnt_i,
    output oxd_dm_req_t [2:0] dm_w_req_o,
    input oxd_dm_rsp_t [2:0] dm_w_rsp_i,
    output oxd_lock_req_t lk_w_req_o,
    input logic lk_w_gnt_i,
    output oxd_dm_req_t [2:0] dm_n_req_o,
    input oxd_dm_rsp_t [2:0] dm_n_rsp_i,
    output oxd_lock_req_t lk_n_req_o,
    input logic lk_n_gnt_i,
    input oxd_dm_req_t [2:0] dm_e_req_i,
    output oxd_dm_rsp_t [2:0] dm_e_rsp_o,
    input oxd_lock_req_t lk_e_req_i,
    output logic lk_e_gnt_o,
    input oxd_dm_req_t [2:0] dm_n_req_i,
    output oxd_dm_rsp_t [2:0] dm_n_rsp_o,
    input oxd_lock_req_t lk_n_req_i,
    output logic lk_n_gnt_o,
    input oxd_dm_req_t [2:0] dm_s_req_i,
    output oxd_dm_rsp_t [2:0] dm_s_rsp_o,
    input oxd_lock_req_t lk_s_req_i,
    output logic lk_s_gnt_o,
    input oxd_axis32_t [5:0] ss_s_i,
    output logic [5:0] ss_s_ready_o,
    output oxd_axis32_t [3:0] ss_s_o,
    input logic [3:0] ss_s_ready_i,
    input oxd_axis32_t [3:0] ss_w_i,
    output logic [3:0] ss_w_ready_o,
    output oxd_axis32_t [3:0] ss_w_o,
    input logic [3:0] ss_w_ready_i,
    input oxd_axis32_t [3:0] ss_n_i,
    output logic [3:0] ss_n_ready_o,
    output oxd_axis32_t [5:0] ss_n_o,
    input logic [5:0] ss_n_ready_i,
    input oxd_axis32_t [3:0] ss_e_i,
    output logic [3:0] ss_e_ready_o,
    output oxd_axis32_t [3:0] ss_e_o,
    input logic [3:0] ss_e_ready_i,
    input logic casc_n_valid_i,
    input logic [511:0] casc_n_data_i,
    output logic casc_n_ready_o,
    input logic casc_w_valid_i,
    input logic [511:0] casc_w_data_i,
    output logic casc_w_ready_o,
    output logic casc_s_valid_o,
    output logic [511:0] casc_s_data_o,
    input logic casc_s_ready_i,
    output logic casc_e_valid_o,
    output logic [511:0] casc_e_data_o,
    input logic casc_e_ready_i,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic cfg_err_o,
    output logic irq_o,
    output logic [63:0] timer_o,
    output logic [15:0] evt_core_o,
    output logic core_enable_o,
    output logic core_done_o,
    output logic core_error_halt_o,
    output logic core_stall_o
);


    // Outputs of the instances.
    oxd_dm_req_t [11:0] u_core_dm_req_o;
    oxd_lock_req_t [3:0] u_core_lk_req_o;
    logic u_core_ss_ready_o;
    oxd_axis32_t u_core_ms_o;
    logic u_core_casc_n_ready_o;
    logic u_core_casc_w_ready_o;
    logic u_core_casc_s_valid_o;
    logic [511:0] u_core_casc_s_data_o;
    logic u_core_casc_e_valid_o;
    logic [511:0] u_core_casc_e_data_o;
    logic u_core_bus_req_o;
    logic u_core_bus_we_o;
    logic [19:0] u_core_bus_addr_o;
    logic [31:0] u_core_bus_wdata_o;
    logic [2:0] u_core_cfg_ack_o;
    logic [2:0][31:0] u_core_cfg_rdata_o;
    ct_cevt_t u_core_cevt_o;
    logic u_core_evt_oor_o;
    logic u_core_evt_unavail_o;
    logic u_core_evt_lock_unavail_o;
    logic u_core_core_enable_o;
    logic u_core_core_done_o;
    logic u_core_core_error_halt_o;
    logic u_core_core_stall_o;
    oxd_dm_rsp_t [11:0] u_mem_dm_rsp_o;
    logic [3:0] u_mem_lk_gnt_o;
    logic [1:0] u_mem_s2mm_ready_o;
    oxd_axis32_t [1:0] u_mem_mm2s_o;
    oxd_axis32_t [3:0] u_mem_tok_o;
    logic [3:0] u_mem_cfg_ack_o;
    logic [3:0][31:0] u_mem_cfg_rdata_o;
    dma_evt_t [3:0] u_mem_dma_evt_o;
    logic [3:0] u_mem_dma_err_o;
    logic [7:0] u_mem_conf_o;
    logic u_mem_lk_err_o;
    logic u_ss_core_ready_o;
    logic [1:0] u_ss_dma_ready_o;
    logic u_ss_ctrl_ready_o;
    logic [5:0] u_ss_south_ready_o;
    logic [3:0] u_ss_west_ready_o;
    logic [3:0] u_ss_north_ready_o;
    logic [3:0] u_ss_east_ready_o;
    oxd_axis32_t u_ss_core_o;
    oxd_axis32_t [1:0] u_ss_dma_o;
    oxd_axis32_t u_ss_ctrl_o;
    oxd_axis32_t [3:0] u_ss_south_o;
    oxd_axis32_t [3:0] u_ss_west_o;
    oxd_axis32_t [5:0] u_ss_north_o;
    oxd_axis32_t [3:0] u_ss_east_o;
    logic u_ss_cfg_ack_o;
    logic [31:0] u_ss_cfg_rdata_o;
    noc_pevt_t [7:0] u_ss_evt_o;
    logic u_cp_in_ready_o;
    logic [3:0] u_cp_tok_ready_o;
    oxd_axis32_t u_cp_out_o;
    logic u_cp_acc_req_o;
    logic u_cp_acc_we_o;
    logic [19:0] u_cp_acc_addr_o;
    logic [31:0] u_cp_acc_wdata_o;
    logic u_cp_cfg_ack_o;
    logic [31:0] u_cp_cfg_rdata_o;
    logic u_cp_par_evt_o;
    logic u_cp_err_evt_o;
    logic u_cp_err_o;
    logic u_cfg_cfg_ack_o;
    logic [31:0] u_cfg_cfg_rdata_o;
    logic u_cfg_cfg_err_o;
    logic u_cfg_cp_ack_o;
    logic [31:0] u_cfg_cp_rdata_o;
    logic u_cfg_cp_err_o;
    logic u_cfg_bus_ack_o;
    logic [31:0] u_cfg_bus_rdata_o;
    logic [12:0] u_cfg_t_req_o;
    logic u_cfg_t_we_o;
    logic [19:0] u_cfg_t_addr_o;
    logic [31:0] u_cfg_t_wdata_o;
    logic [3:0] u_evt_cfg_ack_o;
    logic [3:0][31:0] u_evt_cfg_rdata_o;
    logic [63:0] u_evt_timer_o;
    logic [15:0] u_evt_evt_core_o;
    logic u_evt_irq_o;

    // Outputs that nothing or only a part of the design uses.
    /* verilator lint_off UNUSEDSIGNAL */
    logic [1:0] u_ss_trace_ready_o;
    /* verilator lint_on UNUSEDSIGNAL */

    // Inputs that come from several sources.
    oxd_dm_rsp_t [11:0] u_core_dm_rsp_i;
    assign u_core_dm_rsp_i[2:0] = dm_s_rsp_i;
    assign u_core_dm_rsp_i[5:3] = dm_w_rsp_i;
    assign u_core_dm_rsp_i[8:6] = dm_n_rsp_i;
    assign u_core_dm_rsp_i[11:9] = u_mem_dm_rsp_o[2:0];
    logic [3:0] u_core_lk_gnt_i;
    assign u_core_lk_gnt_i[0] = lk_s_gnt_i;
    assign u_core_lk_gnt_i[1] = lk_w_gnt_i;
    assign u_core_lk_gnt_i[2] = lk_n_gnt_i;
    assign u_core_lk_gnt_i[3] = u_mem_lk_gnt_o[0];
    oxd_dm_req_t [11:0] u_mem_dm_req_i;
    assign u_mem_dm_req_i[2:0] = u_core_dm_req_o[11:9];
    assign u_mem_dm_req_i[5:3] = dm_e_req_i;
    assign u_mem_dm_req_i[8:6] = dm_n_req_i;
    assign u_mem_dm_req_i[11:9] = dm_s_req_i;
    oxd_lock_req_t [3:0] u_mem_lk_req_i;
    assign u_mem_lk_req_i[0] = u_core_lk_req_o[3];
    assign u_mem_lk_req_i[1] = lk_e_req_i;
    assign u_mem_lk_req_i[2] = lk_n_req_i;
    assign u_mem_lk_req_i[3] = lk_s_req_i;
    logic [12:0] u_cfg_t_ack_i;
    assign u_cfg_t_ack_i[3:0] = u_mem_cfg_ack_o;
    assign u_cfg_t_ack_i[6:4] = u_core_cfg_ack_o;
    assign u_cfg_t_ack_i[10:7] = u_evt_cfg_ack_o;
    assign u_cfg_t_ack_i[11] = u_ss_cfg_ack_o;
    assign u_cfg_t_ack_i[12] = u_cp_cfg_ack_o;
    logic [12:0][31:0] u_cfg_t_rdata_i;
    assign u_cfg_t_rdata_i[3:0] = u_mem_cfg_rdata_o;
    assign u_cfg_t_rdata_i[6:4] = u_core_cfg_rdata_o;
    assign u_cfg_t_rdata_i[10:7] = u_evt_cfg_rdata_o;
    assign u_cfg_t_rdata_i[11] = u_ss_cfg_rdata_o;
    assign u_cfg_t_rdata_i[12] = u_cp_cfg_rdata_o;

    // Outputs of this module.
    assign dm_s_req_o = u_core_dm_req_o[2:0];
    assign lk_s_req_o = u_core_lk_req_o[0];
    assign dm_w_req_o = u_core_dm_req_o[5:3];
    assign lk_w_req_o = u_core_lk_req_o[1];
    assign dm_n_req_o = u_core_dm_req_o[8:6];
    assign lk_n_req_o = u_core_lk_req_o[2];
    assign dm_e_rsp_o = u_mem_dm_rsp_o[5:3];
    assign lk_e_gnt_o = u_mem_lk_gnt_o[1];
    assign dm_n_rsp_o = u_mem_dm_rsp_o[8:6];
    assign lk_n_gnt_o = u_mem_lk_gnt_o[2];
    assign dm_s_rsp_o = u_mem_dm_rsp_o[11:9];
    assign lk_s_gnt_o = u_mem_lk_gnt_o[3];
    assign ss_s_ready_o = u_ss_south_ready_o;
    assign ss_s_o = u_ss_south_o;
    assign ss_w_ready_o = u_ss_west_ready_o;
    assign ss_w_o = u_ss_west_o;
    assign ss_n_ready_o = u_ss_north_ready_o;
    assign ss_n_o = u_ss_north_o;
    assign ss_e_ready_o = u_ss_east_ready_o;
    assign ss_e_o = u_ss_east_o;
    assign casc_n_ready_o = u_core_casc_n_ready_o;
    assign casc_w_ready_o = u_core_casc_w_ready_o;
    assign casc_s_valid_o = u_core_casc_s_valid_o;
    assign casc_s_data_o = u_core_casc_s_data_o;
    assign casc_e_valid_o = u_core_casc_e_valid_o;
    assign casc_e_data_o = u_core_casc_e_data_o;
    assign cfg_ack_o = u_cfg_cfg_ack_o;
    assign cfg_rdata_o = u_cfg_cfg_rdata_o;
    assign cfg_err_o = u_cfg_cfg_err_o;
    assign core_done_o = u_core_core_done_o;
    assign core_error_halt_o = u_core_core_error_halt_o;
    assign core_enable_o = u_core_core_enable_o;
    assign core_stall_o = u_core_core_stall_o;
    assign timer_o = u_evt_timer_o;
    assign evt_core_o = u_evt_evt_core_o;
    assign irq_o = u_evt_irq_o;

    ct_core u_core (
        .clk(clk),
        .rst_n(rst_n),
        .nbr_i(nbr_i),
        .col_i(col_i),
        .row_i(row_i),
        .cntr_i(u_evt_timer_o),
        .dm_req_o(u_core_dm_req_o),
        .dm_rsp_i(u_core_dm_rsp_i),
        .lk_req_o(u_core_lk_req_o),
        .lk_gnt_i(u_core_lk_gnt_i),
        .ss_i(u_ss_core_o),
        .ss_ready_o(u_core_ss_ready_o),
        .ms_o(u_core_ms_o),
        .ms_ready_i(u_ss_core_ready_o),
        .casc_n_valid_i(casc_n_valid_i),
        .casc_n_data_i(casc_n_data_i),
        .casc_n_ready_o(u_core_casc_n_ready_o),
        .casc_w_valid_i(casc_w_valid_i),
        .casc_w_data_i(casc_w_data_i),
        .casc_w_ready_o(u_core_casc_w_ready_o),
        .casc_s_valid_o(u_core_casc_s_valid_o),
        .casc_s_data_o(u_core_casc_s_data_o),
        .casc_s_ready_i(casc_s_ready_i),
        .casc_e_valid_o(u_core_casc_e_valid_o),
        .casc_e_data_o(u_core_casc_e_data_o),
        .casc_e_ready_i(casc_e_ready_i),
        .bus_req_o(u_core_bus_req_o),
        .bus_we_o(u_core_bus_we_o),
        .bus_addr_o(u_core_bus_addr_o),
        .bus_wdata_o(u_core_bus_wdata_o),
        .bus_ack_i(u_cfg_bus_ack_o),
        .bus_rdata_i(u_cfg_bus_rdata_o),
        .cfg_req_i(u_cfg_t_req_o[6:4]),
        .cfg_we_i(u_cfg_t_we_o),
        .cfg_addr_i(u_cfg_t_addr_o),
        .cfg_wdata_i(u_cfg_t_wdata_o),
        .cfg_ack_o(u_core_cfg_ack_o),
        .cfg_rdata_o(u_core_cfg_rdata_o),
        .cevt_o(u_core_cevt_o),
        .evt_oor_o(u_core_evt_oor_o),
        .evt_unavail_o(u_core_evt_unavail_o),
        .evt_lock_unavail_o(u_core_evt_lock_unavail_o),
        .core_enable_o(u_core_core_enable_o),
        .core_done_o(u_core_core_done_o),
        .core_error_halt_o(u_core_core_error_halt_o),
        .core_stall_o(u_core_core_stall_o)
    );

    ct_mem u_mem (
        .clk(clk),
        .rst_n(rst_n),
        .col_i(col_i),
        .row_i(row_i),
        .dm_req_i(u_mem_dm_req_i),
        .dm_rsp_o(u_mem_dm_rsp_o),
        .lk_req_i(u_mem_lk_req_i),
        .lk_gnt_o(u_mem_lk_gnt_o),
        .s2mm_i(u_ss_dma_o),
        .s2mm_ready_o(u_mem_s2mm_ready_o),
        .mm2s_o(u_mem_mm2s_o),
        .mm2s_ready_i(u_ss_dma_ready_o),
        .tok_o(u_mem_tok_o),
        .tok_ready_i(u_cp_tok_ready_o),
        .cfg_req_i(u_cfg_t_req_o[3:0]),
        .cfg_we_i(u_cfg_t_we_o),
        .cfg_addr_i(u_cfg_t_addr_o),
        .cfg_wdata_i(u_cfg_t_wdata_o),
        .cfg_ack_o(u_mem_cfg_ack_o),
        .cfg_rdata_o(u_mem_cfg_rdata_o),
        .dma_evt_o(u_mem_dma_evt_o),
        .dma_err_o(u_mem_dma_err_o),
        .conf_o(u_mem_conf_o),
        .lk_err_o(u_mem_lk_err_o)
    );

    noc_ss u_ss (
        .clk(clk),
        .rst_n(rst_n),
        .core_i(u_core_ms_o),
        .core_ready_o(u_ss_core_ready_o),
        .dma_i(u_mem_mm2s_o),
        .dma_ready_o(u_ss_dma_ready_o),
        .ctrl_i(u_cp_out_o),
        .ctrl_ready_o(u_ss_ctrl_ready_o),
        .trace_i('0),
        .trace_ready_o(u_ss_trace_ready_o),
        .south_i(ss_s_i),
        .south_ready_o(u_ss_south_ready_o),
        .west_i(ss_w_i),
        .west_ready_o(u_ss_west_ready_o),
        .north_i(ss_n_i),
        .north_ready_o(u_ss_north_ready_o),
        .east_i(ss_e_i),
        .east_ready_o(u_ss_east_ready_o),
        .core_o(u_ss_core_o),
        .core_ready_i(u_core_ss_ready_o),
        .dma_o(u_ss_dma_o),
        .dma_ready_i(u_mem_s2mm_ready_o),
        .ctrl_o(u_ss_ctrl_o),
        .ctrl_ready_i(u_cp_in_ready_o),
        .south_o(u_ss_south_o),
        .south_ready_i(ss_s_ready_i),
        .west_o(u_ss_west_o),
        .west_ready_i(ss_w_ready_i),
        .north_o(u_ss_north_o),
        .north_ready_i(ss_n_ready_i),
        .east_o(u_ss_east_o),
        .east_ready_i(ss_e_ready_i),
        .cfg_req_i(u_cfg_t_req_o[11]),
        .cfg_we_i(u_cfg_t_we_o),
        .cfg_addr_i(u_cfg_t_addr_o),
        .cfg_wdata_i(u_cfg_t_wdata_o),
        .cfg_ack_o(u_ss_cfg_ack_o),
        .cfg_rdata_o(u_ss_cfg_rdata_o),
        .evt_o(u_ss_evt_o)
    );

    noc_ctrl_pkt u_cp (
        .clk(clk),
        .rst_n(rst_n),
        .col_i(col_i),
        .row_i(row_i),
        .in_i(u_ss_ctrl_o),
        .in_ready_o(u_cp_in_ready_o),
        .tok_i(u_mem_tok_o),
        .tok_ready_o(u_cp_tok_ready_o),
        .out_o(u_cp_out_o),
        .out_ready_i(u_ss_ctrl_ready_o),
        .acc_req_o(u_cp_acc_req_o),
        .acc_we_o(u_cp_acc_we_o),
        .acc_addr_o(u_cp_acc_addr_o),
        .acc_wdata_o(u_cp_acc_wdata_o),
        .acc_ack_i(u_cfg_cp_ack_o),
        .acc_rdata_i(u_cfg_cp_rdata_o),
        .acc_err_i(u_cfg_cp_err_o),
        .cfg_req_i(u_cfg_t_req_o[12]),
        .cfg_we_i(u_cfg_t_we_o),
        .cfg_addr_i(u_cfg_t_addr_o),
        .cfg_wdata_i(u_cfg_t_wdata_o),
        .cfg_ack_o(u_cp_cfg_ack_o),
        .cfg_rdata_o(u_cp_cfg_rdata_o),
        .par_evt_o(u_cp_par_evt_o),
        .err_evt_o(u_cp_err_evt_o),
        .err_o(u_cp_err_o)
    );

    ct_cfg u_cfg (
        .clk(clk),
        .rst_n(rst_n),
        .cfg_req_i(cfg_req_i),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_cfg_cfg_ack_o),
        .cfg_rdata_o(u_cfg_cfg_rdata_o),
        .cfg_err_o(u_cfg_cfg_err_o),
        .cp_req_i(u_cp_acc_req_o),
        .cp_we_i(u_cp_acc_we_o),
        .cp_addr_i(u_cp_acc_addr_o),
        .cp_wdata_i(u_cp_acc_wdata_o),
        .cp_ack_o(u_cfg_cp_ack_o),
        .cp_rdata_o(u_cfg_cp_rdata_o),
        .cp_err_o(u_cfg_cp_err_o),
        .bus_req_i(u_core_bus_req_o),
        .bus_we_i(u_core_bus_we_o),
        .bus_addr_i(u_core_bus_addr_o),
        .bus_wdata_i(u_core_bus_wdata_o),
        .bus_ack_o(u_cfg_bus_ack_o),
        .bus_rdata_o(u_cfg_bus_rdata_o),
        .t_req_o(u_cfg_t_req_o),
        .t_we_o(u_cfg_t_we_o),
        .t_addr_o(u_cfg_t_addr_o),
        .t_wdata_o(u_cfg_t_wdata_o),
        .t_ack_i(u_cfg_t_ack_i),
        .t_rdata_i(u_cfg_t_rdata_i)
    );

    ct_evt u_evt (
        .clk(clk),
        .rst_n(rst_n),
        .cevt_i(u_core_cevt_o),
        .evt_oor_i(u_core_evt_oor_o),
        .evt_unavail_i(u_core_evt_unavail_o),
        .evt_lock_unavail_i(u_core_evt_lock_unavail_o),
        .core_done_i(u_core_core_done_o),
        .core_error_halt_i(u_core_core_error_halt_o),
        .pevt_i(u_ss_evt_o),
        .par_evt_i(u_cp_par_evt_o),
        .err_evt_i(u_cp_err_evt_o),
        .cpkt_err_i(u_cp_err_o),
        .dma_evt_i(u_mem_dma_evt_o),
        .dma_err_i(u_mem_dma_err_o),
        .conf_i(u_mem_conf_o),
        .lk_err_i(u_mem_lk_err_o),
        .cfg_req_i(u_cfg_t_req_o[10:7]),
        .cfg_we_i(u_cfg_t_we_o),
        .cfg_addr_i(u_cfg_t_addr_o),
        .cfg_wdata_i(u_cfg_t_wdata_o),
        .cfg_ack_o(u_evt_cfg_ack_o),
        .cfg_rdata_o(u_evt_cfg_rdata_o),
        .timer_o(u_evt_timer_o),
        .evt_core_o(u_evt_evt_core_o),
        .irq_o(u_evt_irq_o)
    );
endmodule
