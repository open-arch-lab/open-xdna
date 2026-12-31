// Generated from docs/spec/dma/yaml/dma_engine.yaml by scripts/gen_spec.py. Do not edit.
// Instances and wires only. A wire is named after the instance and the port that it belongs to.
module dma_engine import oxd_pkg::*, dma_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [6:0] col_i,
    input logic [4:0] row_i,
    input oxd_axis32_t [1:0] s2mm_i,
    output logic [1:0] s2mm_ready_o,
    output oxd_axis32_t [1:0] mm2s_o,
    input logic [1:0] mm2s_ready_i,
    output oxd_bank_req_t [3:0] mem_req_o,
    input oxd_bank_rsp_t [3:0] mem_rsp_i,
    output oxd_lock_req_t [3:0] lk_req_o,
    input logic [3:0] lk_gnt_i,
    input logic [3:0] lk_pend_i,
    output oxd_axis32_t [3:0] tok_o,
    input logic [3:0] tok_ready_i,
    input logic [1:0] cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic [1:0] cfg_ack_o,
    output logic [1:0][31:0] cfg_rdata_o,
    output logic [3:0] err_o,
    output dma_evt_t [3:0] evt_o
);


    // Outputs of the instances.
    logic [3:0] u_bd_gnt_o;
    logic [3:0] u_bd_valid_o;
    dma_bd_t u_bd_bd_o;
    logic u_bd_cfg_ack_o;
    logic [31:0] u_bd_cfg_rdata_o;
    logic u_cfg_cfg_ack_o;
    logic [31:0] u_cfg_cfg_rdata_o;
    dma_ctl_t [3:0] u_cfg_ctl_o;
    logic [3:0] u_cfg_rst_req_o;
    logic [3:0] u_cfg_tq_push_o;
    dma_task_t u_cfg_tq_task_o;
    logic [3:0] u_cfg_err_o;
    logic [3:0] u_cfg_evt_err_o;
    logic [3:0] u_cfg_evt_strm_o;
    logic [3:0] u_cfg_evt_mem_o;
    logic [3:0] u_cfg_evt_lock_o;
    logic [3:0] u_cfg_evt_tok_o;
    logic [3:0] u_tq_in_ready_o;
    logic [3:0] u_tq_out_valid_o;
    logic [3:0][12:0] u_tq_out_data_o;
    logic [3:0][4:0] u_tq_count_o;
    logic [3:0] u_ctl_tq_pop_o;
    logic [3:0] u_ctl_bd_req_o;
    logic [3:0][3:0] u_ctl_bd_id_o;
    logic [3:0] u_ctl_load_o;
    logic [3:0][1:0] u_ctl_load_rec_o;
    logic [3:0] u_ctl_run_o;
    oxd_lock_req_t [3:0] u_ctl_lk_req_o;
    logic [3:0] u_ctl_tok_set_o;
    logic [3:0][7:0] u_ctl_tok_cid_o;
    logic [3:0] u_ctl_flush_o;
    dma_st_t [3:0] u_ctl_st_o;
    logic [3:0] u_ctl_evt_start_o;
    logic [3:0] u_ctl_evt_bd_o;
    logic [3:0] u_ctl_evt_task_o;
    dma_seg_t [3:0] u_ag_seg_o;
    logic [1:0] u_s2_seg_ready_o;
    logic [1:0] u_s2_in_ready_o;
    oxd_bank_req_t [1:0] u_s2_mem_req_o;
    logic [1:0] u_s2_seg_done_o;
    logic [1:0][1:0] u_s2_seg_rec_o;
    logic [1:0] u_s2_idle_o;
    logic [1:0][13:0] u_s2_count_o;
    logic [1:0] u_s2_starve_o;
    logic [1:0] u_s2_blocked_o;
    logic [1:0] u_m2_seg_ready_o;
    oxd_bank_req_t [1:0] u_m2_mem_req_o;
    logic [1:0] u_m2_seg_done_o;
    logic [1:0][1:0] u_m2_seg_rec_o;
    oxd_axis32_t [1:0] u_m2_out_o;
    logic [1:0] u_m2_strm_done_o;
    logic [1:0][1:0] u_m2_strm_rec_o;
    logic [1:0] u_m2_idle_o;
    logic [1:0] u_m2_blocked_o;
    logic [1:0] u_m2_starve_o;
    oxd_axis32_t [3:0] u_tok_tok_o;
    logic [3:0] u_tok_pend_o;
    logic [3:0] u_tok_done_o;

    // Outputs that nothing or only a part of the design uses.
    /* verilator lint_off UNUSEDSIGNAL */
    logic [3:0] u_ctl_close_o;
    /* verilator lint_on UNUSEDSIGNAL */

    // Inputs that come from several sources.
    logic [3:0] u_bd_req_i;
    assign u_bd_req_i[0] = u_ctl_bd_req_o[0];
    assign u_bd_req_i[1] = u_ctl_bd_req_o[1];
    assign u_bd_req_i[2] = u_ctl_bd_req_o[2];
    assign u_bd_req_i[3] = u_ctl_bd_req_o[3];
    logic [3:0][3:0] u_bd_id_i;
    assign u_bd_id_i[0] = u_ctl_bd_id_o[0];
    assign u_bd_id_i[1] = u_ctl_bd_id_o[1];
    assign u_bd_id_i[2] = u_ctl_bd_id_o[2];
    assign u_bd_id_i[3] = u_ctl_bd_id_o[3];
    logic [3:0] u_cfg_tq_ready_i;
    assign u_cfg_tq_ready_i[0] = u_tq_in_ready_o[0];
    assign u_cfg_tq_ready_i[1] = u_tq_in_ready_o[1];
    assign u_cfg_tq_ready_i[2] = u_tq_in_ready_o[2];
    assign u_cfg_tq_ready_i[3] = u_tq_in_ready_o[3];
    logic [3:0][4:0] u_cfg_tq_count_i;
    assign u_cfg_tq_count_i[0] = u_tq_count_o[0];
    assign u_cfg_tq_count_i[1] = u_tq_count_o[1];
    assign u_cfg_tq_count_i[2] = u_tq_count_o[2];
    assign u_cfg_tq_count_i[3] = u_tq_count_o[3];
    dma_st_t [3:0] u_cfg_st_i;
    assign u_cfg_st_i[0] = u_ctl_st_o[0];
    assign u_cfg_st_i[1] = u_ctl_st_o[1];
    assign u_cfg_st_i[2] = u_ctl_st_o[2];
    assign u_cfg_st_i[3] = u_ctl_st_o[3];
    logic [3:0] u_cfg_strm_stall_i;
    assign u_cfg_strm_stall_i[0] = u_s2_starve_o[0];
    assign u_cfg_strm_stall_i[1] = u_s2_starve_o[1];
    assign u_cfg_strm_stall_i[2] = u_m2_blocked_o[0];
    assign u_cfg_strm_stall_i[3] = u_m2_blocked_o[1];
    logic [3:0] u_cfg_mem_stall_i;
    assign u_cfg_mem_stall_i[0] = u_s2_blocked_o[0];
    assign u_cfg_mem_stall_i[1] = u_s2_blocked_o[1];
    assign u_cfg_mem_stall_i[2] = u_m2_starve_o[0];
    assign u_cfg_mem_stall_i[3] = u_m2_starve_o[1];
    logic [1:0][13:0] u_cfg_count_i;
    assign u_cfg_count_i[0] = u_s2_count_o[0];
    assign u_cfg_count_i[1] = u_s2_count_o[1];
    logic [3:0] u_tq_clr_i;
    assign u_tq_clr_i[0] = u_cfg_rst_req_o[0];
    assign u_tq_clr_i[1] = u_cfg_rst_req_o[1];
    assign u_tq_clr_i[2] = u_cfg_rst_req_o[2];
    assign u_tq_clr_i[3] = u_cfg_rst_req_o[3];
    logic [3:0] u_tq_in_valid_i;
    assign u_tq_in_valid_i[0] = u_cfg_tq_push_o[0];
    assign u_tq_in_valid_i[1] = u_cfg_tq_push_o[1];
    assign u_tq_in_valid_i[2] = u_cfg_tq_push_o[2];
    assign u_tq_in_valid_i[3] = u_cfg_tq_push_o[3];
    logic [3:0] u_tq_out_ready_i;
    assign u_tq_out_ready_i[0] = u_ctl_tq_pop_o[0];
    assign u_tq_out_ready_i[1] = u_ctl_tq_pop_o[1];
    assign u_tq_out_ready_i[2] = u_ctl_tq_pop_o[2];
    assign u_tq_out_ready_i[3] = u_ctl_tq_pop_o[3];
    logic [3:0] u_ctl_mm2s_i;
    assign u_ctl_mm2s_i[0] = '0;
    assign u_ctl_mm2s_i[1] = '0;
    assign u_ctl_mm2s_i[2] = 1'd1;
    assign u_ctl_mm2s_i[3] = 1'd1;
    dma_ctl_t [3:0] u_ctl_ctl_i;
    assign u_ctl_ctl_i[0] = u_cfg_ctl_o[0];
    assign u_ctl_ctl_i[1] = u_cfg_ctl_o[1];
    assign u_ctl_ctl_i[2] = u_cfg_ctl_o[2];
    assign u_ctl_ctl_i[3] = u_cfg_ctl_o[3];
    logic [3:0] u_ctl_rst_req_i;
    assign u_ctl_rst_req_i[0] = u_cfg_rst_req_o[0];
    assign u_ctl_rst_req_i[1] = u_cfg_rst_req_o[1];
    assign u_ctl_rst_req_i[2] = u_cfg_rst_req_o[2];
    assign u_ctl_rst_req_i[3] = u_cfg_rst_req_o[3];
    logic [3:0] u_ctl_tq_valid_i;
    assign u_ctl_tq_valid_i[0] = u_tq_out_valid_o[0];
    assign u_ctl_tq_valid_i[1] = u_tq_out_valid_o[1];
    assign u_ctl_tq_valid_i[2] = u_tq_out_valid_o[2];
    assign u_ctl_tq_valid_i[3] = u_tq_out_valid_o[3];
    dma_task_t [3:0] u_ctl_tq_task_i;
    assign u_ctl_tq_task_i[0] = u_tq_out_data_o[0];
    assign u_ctl_tq_task_i[1] = u_tq_out_data_o[1];
    assign u_ctl_tq_task_i[2] = u_tq_out_data_o[2];
    assign u_ctl_tq_task_i[3] = u_tq_out_data_o[3];
    logic [3:0] u_ctl_bd_gnt_i;
    assign u_ctl_bd_gnt_i[0] = u_bd_gnt_o[0];
    assign u_ctl_bd_gnt_i[1] = u_bd_gnt_o[1];
    assign u_ctl_bd_gnt_i[2] = u_bd_gnt_o[2];
    assign u_ctl_bd_gnt_i[3] = u_bd_gnt_o[3];
    logic [3:0] u_ctl_bd_valid_i;
    assign u_ctl_bd_valid_i[0] = u_bd_valid_o[0];
    assign u_ctl_bd_valid_i[1] = u_bd_valid_o[1];
    assign u_ctl_bd_valid_i[2] = u_bd_valid_o[2];
    assign u_ctl_bd_valid_i[3] = u_bd_valid_o[3];
    dma_seg_t [3:0] u_ctl_seg_i;
    assign u_ctl_seg_i[0] = u_ag_seg_o[0];
    assign u_ctl_seg_i[1] = u_ag_seg_o[1];
    assign u_ctl_seg_i[2] = u_ag_seg_o[2];
    assign u_ctl_seg_i[3] = u_ag_seg_o[3];
    logic [3:0] u_ctl_seg_ready_i;
    assign u_ctl_seg_ready_i[0] = u_s2_seg_ready_o[0];
    assign u_ctl_seg_ready_i[1] = u_s2_seg_ready_o[1];
    assign u_ctl_seg_ready_i[2] = u_m2_seg_ready_o[0];
    assign u_ctl_seg_ready_i[3] = u_m2_seg_ready_o[1];
    logic [3:0] u_ctl_seg_done_i;
    assign u_ctl_seg_done_i[0] = u_s2_seg_done_o[0];
    assign u_ctl_seg_done_i[1] = u_s2_seg_done_o[1];
    assign u_ctl_seg_done_i[2] = u_m2_seg_done_o[0];
    assign u_ctl_seg_done_i[3] = u_m2_seg_done_o[1];
    logic [3:0][1:0] u_ctl_seg_rec_i;
    assign u_ctl_seg_rec_i[0] = u_s2_seg_rec_o[0];
    assign u_ctl_seg_rec_i[1] = u_s2_seg_rec_o[1];
    assign u_ctl_seg_rec_i[2] = u_m2_seg_rec_o[0];
    assign u_ctl_seg_rec_i[3] = u_m2_seg_rec_o[1];
    logic [3:0] u_ctl_strm_done_i;
    assign u_ctl_strm_done_i[0] = '0;
    assign u_ctl_strm_done_i[1] = '0;
    assign u_ctl_strm_done_i[2] = u_m2_strm_done_o[0];
    assign u_ctl_strm_done_i[3] = u_m2_strm_done_o[1];
    logic [3:0][1:0] u_ctl_strm_rec_i;
    assign u_ctl_strm_rec_i[0] = '0;
    assign u_ctl_strm_rec_i[1] = '0;
    assign u_ctl_strm_rec_i[2] = u_m2_strm_rec_o[0];
    assign u_ctl_strm_rec_i[3] = u_m2_strm_rec_o[1];
    logic [3:0] u_ctl_lk_gnt_i;
    assign u_ctl_lk_gnt_i[0] = lk_gnt_i[0];
    assign u_ctl_lk_gnt_i[1] = lk_gnt_i[1];
    assign u_ctl_lk_gnt_i[2] = lk_gnt_i[2];
    assign u_ctl_lk_gnt_i[3] = lk_gnt_i[3];
    logic [3:0] u_ctl_lk_pend_i;
    assign u_ctl_lk_pend_i[0] = lk_pend_i[0];
    assign u_ctl_lk_pend_i[1] = lk_pend_i[1];
    assign u_ctl_lk_pend_i[2] = lk_pend_i[2];
    assign u_ctl_lk_pend_i[3] = lk_pend_i[3];
    logic [3:0] u_ctl_tok_pend_i;
    assign u_ctl_tok_pend_i[0] = u_tok_pend_o[0];
    assign u_ctl_tok_pend_i[1] = u_tok_pend_o[1];
    assign u_ctl_tok_pend_i[2] = u_tok_pend_o[2];
    assign u_ctl_tok_pend_i[3] = u_tok_pend_o[3];
    logic [3:0] u_ctl_tok_done_i;
    assign u_ctl_tok_done_i[0] = u_tok_done_o[0];
    assign u_ctl_tok_done_i[1] = u_tok_done_o[1];
    assign u_ctl_tok_done_i[2] = u_tok_done_o[2];
    assign u_ctl_tok_done_i[3] = u_tok_done_o[3];
    logic [3:0] u_ctl_dp_idle_i;
    assign u_ctl_dp_idle_i[0] = u_s2_idle_o[0];
    assign u_ctl_dp_idle_i[1] = u_s2_idle_o[1];
    assign u_ctl_dp_idle_i[2] = u_m2_idle_o[0];
    assign u_ctl_dp_idle_i[3] = u_m2_idle_o[1];
    logic [3:0] u_ag_clr_i;
    assign u_ag_clr_i[0] = u_ctl_flush_o[0];
    assign u_ag_clr_i[1] = u_ctl_flush_o[1];
    assign u_ag_clr_i[2] = u_ctl_flush_o[2];
    assign u_ag_clr_i[3] = u_ctl_flush_o[3];
    logic [3:0] u_ag_load_i;
    assign u_ag_load_i[0] = u_ctl_load_o[0];
    assign u_ag_load_i[1] = u_ctl_load_o[1];
    assign u_ag_load_i[2] = u_ctl_load_o[2];
    assign u_ag_load_i[3] = u_ctl_load_o[3];
    logic [3:0][1:0] u_ag_rec_i;
    assign u_ag_rec_i[0] = u_ctl_load_rec_o[0];
    assign u_ag_rec_i[1] = u_ctl_load_rec_o[1];
    assign u_ag_rec_i[2] = u_ctl_load_rec_o[2];
    assign u_ag_rec_i[3] = u_ctl_load_rec_o[3];
    logic [3:0] u_ag_run_i;
    assign u_ag_run_i[0] = u_ctl_run_o[0];
    assign u_ag_run_i[1] = u_ctl_run_o[1];
    assign u_ag_run_i[2] = u_ctl_run_o[2];
    assign u_ag_run_i[3] = u_ctl_run_o[3];
    logic [3:0] u_ag_seg_ready_i;
    assign u_ag_seg_ready_i[0] = u_s2_seg_ready_o[0];
    assign u_ag_seg_ready_i[1] = u_s2_seg_ready_o[1];
    assign u_ag_seg_ready_i[2] = u_m2_seg_ready_o[0];
    assign u_ag_seg_ready_i[3] = u_m2_seg_ready_o[1];
    logic [1:0] u_s2_flush_i;
    assign u_s2_flush_i[0] = u_ctl_flush_o[0];
    assign u_s2_flush_i[1] = u_ctl_flush_o[1];
    dma_seg_t [1:0] u_s2_seg_i;
    assign u_s2_seg_i[0] = u_ag_seg_o[0];
    assign u_s2_seg_i[1] = u_ag_seg_o[1];
    oxd_axis32_t [1:0] u_s2_in_i;
    assign u_s2_in_i[0] = s2mm_i[0];
    assign u_s2_in_i[1] = s2mm_i[1];
    oxd_bank_rsp_t [1:0] u_s2_mem_rsp_i;
    assign u_s2_mem_rsp_i[0] = mem_rsp_i[0];
    assign u_s2_mem_rsp_i[1] = mem_rsp_i[1];
    logic [1:0] u_m2_flush_i;
    assign u_m2_flush_i[0] = u_ctl_flush_o[2];
    assign u_m2_flush_i[1] = u_ctl_flush_o[3];
    logic [1:0] u_m2_close_i;
    assign u_m2_close_i[0] = u_ctl_close_o[2];
    assign u_m2_close_i[1] = u_ctl_close_o[3];
    logic [1:0] u_m2_load_i;
    assign u_m2_load_i[0] = u_ctl_load_o[2];
    assign u_m2_load_i[1] = u_ctl_load_o[3];
    logic [1:0][1:0] u_m2_load_rec_i;
    assign u_m2_load_rec_i[0] = u_ctl_load_rec_o[2];
    assign u_m2_load_rec_i[1] = u_ctl_load_rec_o[3];
    dma_seg_t [1:0] u_m2_seg_i;
    assign u_m2_seg_i[0] = u_ag_seg_o[2];
    assign u_m2_seg_i[1] = u_ag_seg_o[3];
    oxd_bank_rsp_t [1:0] u_m2_mem_rsp_i;
    assign u_m2_mem_rsp_i[0] = mem_rsp_i[2];
    assign u_m2_mem_rsp_i[1] = mem_rsp_i[3];
    logic [1:0] u_m2_out_ready_i;
    assign u_m2_out_ready_i[0] = mm2s_ready_i[0];
    assign u_m2_out_ready_i[1] = mm2s_ready_i[1];
    logic [3:0] u_tok_mm2s_i;
    assign u_tok_mm2s_i[0] = '0;
    assign u_tok_mm2s_i[1] = '0;
    assign u_tok_mm2s_i[2] = 1'd1;
    assign u_tok_mm2s_i[3] = 1'd1;
    logic [3:0] u_tok_ch_i;
    assign u_tok_ch_i[0] = '0;
    assign u_tok_ch_i[1] = 1'd1;
    assign u_tok_ch_i[2] = '0;
    assign u_tok_ch_i[3] = 1'd1;
    logic [3:0] u_tok_set_i;
    assign u_tok_set_i[0] = u_ctl_tok_set_o[0];
    assign u_tok_set_i[1] = u_ctl_tok_set_o[1];
    assign u_tok_set_i[2] = u_ctl_tok_set_o[2];
    assign u_tok_set_i[3] = u_ctl_tok_set_o[3];
    logic [3:0][7:0] u_tok_cid_i;
    assign u_tok_cid_i[0] = u_ctl_tok_cid_o[0];
    assign u_tok_cid_i[1] = u_ctl_tok_cid_o[1];
    assign u_tok_cid_i[2] = u_ctl_tok_cid_o[2];
    assign u_tok_cid_i[3] = u_ctl_tok_cid_o[3];
    logic [3:0] u_tok_tok_ready_i;
    assign u_tok_tok_ready_i[0] = tok_ready_i[0];
    assign u_tok_tok_ready_i[1] = tok_ready_i[1];
    assign u_tok_tok_ready_i[2] = tok_ready_i[2];
    assign u_tok_tok_ready_i[3] = tok_ready_i[3];

    // Outputs of this module.
    assign cfg_ack_o[0] = u_bd_cfg_ack_o;
    assign cfg_ack_o[1] = u_cfg_cfg_ack_o;
    assign cfg_rdata_o[0] = u_bd_cfg_rdata_o;
    assign cfg_rdata_o[1] = u_cfg_cfg_rdata_o;
    assign s2mm_ready_o[0] = u_s2_in_ready_o[0];
    assign s2mm_ready_o[1] = u_s2_in_ready_o[1];
    assign mm2s_o[0] = u_m2_out_o[0];
    assign mm2s_o[1] = u_m2_out_o[1];
    assign mem_req_o[0] = u_s2_mem_req_o[0];
    assign mem_req_o[1] = u_s2_mem_req_o[1];
    assign mem_req_o[2] = u_m2_mem_req_o[0];
    assign mem_req_o[3] = u_m2_mem_req_o[1];
    assign lk_req_o[0] = u_ctl_lk_req_o[0];
    assign lk_req_o[1] = u_ctl_lk_req_o[1];
    assign lk_req_o[2] = u_ctl_lk_req_o[2];
    assign lk_req_o[3] = u_ctl_lk_req_o[3];
    assign tok_o[0] = u_tok_tok_o[0];
    assign tok_o[1] = u_tok_tok_o[1];
    assign tok_o[2] = u_tok_tok_o[2];
    assign tok_o[3] = u_tok_tok_o[3];
    assign err_o = u_cfg_err_o;
    assign evt_o[0].start_task = u_ctl_evt_start_o[0];
    assign evt_o[1].start_task = u_ctl_evt_start_o[1];
    assign evt_o[2].start_task = u_ctl_evt_start_o[2];
    assign evt_o[3].start_task = u_ctl_evt_start_o[3];
    assign evt_o[0].bd_done = u_ctl_evt_bd_o[0];
    assign evt_o[1].bd_done = u_ctl_evt_bd_o[1];
    assign evt_o[2].bd_done = u_ctl_evt_bd_o[2];
    assign evt_o[3].bd_done = u_ctl_evt_bd_o[3];
    assign evt_o[0].task_done = u_ctl_evt_task_o[0];
    assign evt_o[1].task_done = u_ctl_evt_task_o[1];
    assign evt_o[2].task_done = u_ctl_evt_task_o[2];
    assign evt_o[3].task_done = u_ctl_evt_task_o[3];
    assign evt_o[0].lock_stall = u_cfg_evt_lock_o[0];
    assign evt_o[1].lock_stall = u_cfg_evt_lock_o[1];
    assign evt_o[2].lock_stall = u_cfg_evt_lock_o[2];
    assign evt_o[3].lock_stall = u_cfg_evt_lock_o[3];
    assign evt_o[0].strm_stall = u_cfg_evt_strm_o[0];
    assign evt_o[1].strm_stall = u_cfg_evt_strm_o[1];
    assign evt_o[2].strm_stall = u_cfg_evt_strm_o[2];
    assign evt_o[3].strm_stall = u_cfg_evt_strm_o[3];
    assign evt_o[0].mem_stall = u_cfg_evt_mem_o[0];
    assign evt_o[1].mem_stall = u_cfg_evt_mem_o[1];
    assign evt_o[2].mem_stall = u_cfg_evt_mem_o[2];
    assign evt_o[3].mem_stall = u_cfg_evt_mem_o[3];
    assign evt_o[0].error = u_cfg_evt_err_o[0];
    assign evt_o[1].error = u_cfg_evt_err_o[1];
    assign evt_o[2].error = u_cfg_evt_err_o[2];
    assign evt_o[3].error = u_cfg_evt_err_o[3];
    assign evt_o[0].tok_stall = u_cfg_evt_tok_o[0];
    assign evt_o[1].tok_stall = u_cfg_evt_tok_o[1];
    assign evt_o[2].tok_stall = u_cfg_evt_tok_o[2];
    assign evt_o[3].tok_stall = u_cfg_evt_tok_o[3];

    dma_bd_store u_bd (
        .clk(clk),
        .rst_n(rst_n),
        .req_i(u_bd_req_i),
        .id_i(u_bd_id_i),
        .gnt_o(u_bd_gnt_o),
        .valid_o(u_bd_valid_o),
        .bd_o(u_bd_bd_o),
        .cfg_req_i(cfg_req_i[0]),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_bd_cfg_ack_o),
        .cfg_rdata_o(u_bd_cfg_rdata_o)
    );

    dma_cfg u_cfg (
        .clk(clk),
        .rst_n(rst_n),
        .cfg_req_i(cfg_req_i[1]),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_cfg_cfg_ack_o),
        .cfg_rdata_o(u_cfg_cfg_rdata_o),
        .ctl_o(u_cfg_ctl_o),
        .rst_req_o(u_cfg_rst_req_o),
        .tq_push_o(u_cfg_tq_push_o),
        .tq_task_o(u_cfg_tq_task_o),
        .tq_ready_i(u_cfg_tq_ready_i),
        .tq_count_i(u_cfg_tq_count_i),
        .st_i(u_cfg_st_i),
        .strm_stall_i(u_cfg_strm_stall_i),
        .mem_stall_i(u_cfg_mem_stall_i),
        .count_i(u_cfg_count_i),
        .err_o(u_cfg_err_o),
        .evt_err_o(u_cfg_evt_err_o),
        .evt_strm_o(u_cfg_evt_strm_o),
        .evt_mem_o(u_cfg_evt_mem_o),
        .evt_lock_o(u_cfg_evt_lock_o),
        .evt_tok_o(u_cfg_evt_tok_o)
    );

    for (genvar i = 0; i < 4; i++) begin : gen_u_tq
        oxd_fifo #(.WIDTH(13), .DEPTH(4), .LAT(1)) u_tq (
            .clk(clk),
            .rst_n(rst_n),
            .clr_i(u_tq_clr_i[i]),
            .in_valid_i(u_tq_in_valid_i[i]),
            .in_ready_o(u_tq_in_ready_o[i]),
            .in_data_i(u_cfg_tq_task_o),
            .out_valid_o(u_tq_out_valid_o[i]),
            .out_ready_i(u_tq_out_ready_i[i]),
            .out_data_o(u_tq_out_data_o[i]),
            .count_o(u_tq_count_o[i])
        );
    end

    for (genvar i = 0; i < 4; i++) begin : gen_u_ctl
        dma_chan_ctrl u_ctl (
            .clk(clk),
            .rst_n(rst_n),
            .mm2s_i(u_ctl_mm2s_i[i]),
            .ctl_i(u_ctl_ctl_i[i]),
            .rst_req_i(u_ctl_rst_req_i[i]),
            .tq_valid_i(u_ctl_tq_valid_i[i]),
            .tq_task_i(u_ctl_tq_task_i[i]),
            .tq_pop_o(u_ctl_tq_pop_o[i]),
            .bd_req_o(u_ctl_bd_req_o[i]),
            .bd_id_o(u_ctl_bd_id_o[i]),
            .bd_gnt_i(u_ctl_bd_gnt_i[i]),
            .bd_valid_i(u_ctl_bd_valid_i[i]),
            .bd_i(u_bd_bd_o),
            .load_o(u_ctl_load_o[i]),
            .load_rec_o(u_ctl_load_rec_o[i]),
            .run_o(u_ctl_run_o[i]),
            .seg_i(u_ctl_seg_i[i]),
            .seg_ready_i(u_ctl_seg_ready_i[i]),
            .seg_done_i(u_ctl_seg_done_i[i]),
            .seg_rec_i(u_ctl_seg_rec_i[i]),
            .strm_done_i(u_ctl_strm_done_i[i]),
            .strm_rec_i(u_ctl_strm_rec_i[i]),
            .lk_req_o(u_ctl_lk_req_o[i]),
            .lk_gnt_i(u_ctl_lk_gnt_i[i]),
            .lk_pend_i(u_ctl_lk_pend_i[i]),
            .tok_set_o(u_ctl_tok_set_o[i]),
            .tok_cid_o(u_ctl_tok_cid_o[i]),
            .tok_pend_i(u_ctl_tok_pend_i[i]),
            .tok_done_i(u_ctl_tok_done_i[i]),
            .flush_o(u_ctl_flush_o[i]),
            .close_o(u_ctl_close_o[i]),
            .dp_idle_i(u_ctl_dp_idle_i[i]),
            .st_o(u_ctl_st_o[i]),
            .evt_start_o(u_ctl_evt_start_o[i]),
            .evt_bd_o(u_ctl_evt_bd_o[i]),
            .evt_task_o(u_ctl_evt_task_o[i])
        );
    end

    for (genvar i = 0; i < 4; i++) begin : gen_u_ag
        dma_agen u_ag (
            .clk(clk),
            .rst_n(rst_n),
            .clr_i(u_ag_clr_i[i]),
            .load_i(u_ag_load_i[i]),
            .bd_i(u_bd_bd_o),
            .rec_i(u_ag_rec_i[i]),
            .run_i(u_ag_run_i[i]),
            .seg_o(u_ag_seg_o[i]),
            .seg_ready_i(u_ag_seg_ready_i[i])
        );
    end

    for (genvar i = 0; i < 2; i++) begin : gen_u_s2
        dma_s2mm_dp u_s2 (
            .clk(clk),
            .rst_n(rst_n),
            .flush_i(u_s2_flush_i[i]),
            .seg_i(u_s2_seg_i[i]),
            .seg_ready_o(u_s2_seg_ready_o[i]),
            .in_i(u_s2_in_i[i]),
            .in_ready_o(u_s2_in_ready_o[i]),
            .mem_req_o(u_s2_mem_req_o[i]),
            .mem_rsp_i(u_s2_mem_rsp_i[i]),
            .seg_done_o(u_s2_seg_done_o[i]),
            .seg_rec_o(u_s2_seg_rec_o[i]),
            .idle_o(u_s2_idle_o[i]),
            .count_o(u_s2_count_o[i]),
            .starve_o(u_s2_starve_o[i]),
            .blocked_o(u_s2_blocked_o[i])
        );
    end

    for (genvar i = 0; i < 2; i++) begin : gen_u_m2
        dma_mm2s_dp u_m2 (
            .clk(clk),
            .rst_n(rst_n),
            .col_i(col_i),
            .row_i(row_i),
            .flush_i(u_m2_flush_i[i]),
            .close_i(u_m2_close_i[i]),
            .load_i(u_m2_load_i[i]),
            .load_rec_i(u_m2_load_rec_i[i]),
            .bd_i(u_bd_bd_o),
            .seg_i(u_m2_seg_i[i]),
            .seg_ready_o(u_m2_seg_ready_o[i]),
            .mem_req_o(u_m2_mem_req_o[i]),
            .mem_rsp_i(u_m2_mem_rsp_i[i]),
            .seg_done_o(u_m2_seg_done_o[i]),
            .seg_rec_o(u_m2_seg_rec_o[i]),
            .out_o(u_m2_out_o[i]),
            .out_ready_i(u_m2_out_ready_i[i]),
            .strm_done_o(u_m2_strm_done_o[i]),
            .strm_rec_o(u_m2_strm_rec_o[i]),
            .idle_o(u_m2_idle_o[i]),
            .blocked_o(u_m2_blocked_o[i]),
            .starve_o(u_m2_starve_o[i])
        );
    end

    for (genvar i = 0; i < 4; i++) begin : gen_u_tok
        dma_token u_tok (
            .clk(clk),
            .rst_n(rst_n),
            .col_i(col_i),
            .row_i(row_i),
            .mm2s_i(u_tok_mm2s_i[i]),
            .ch_i(u_tok_ch_i[i]),
            .set_i(u_tok_set_i[i]),
            .cid_i(u_tok_cid_i[i]),
            .tok_o(u_tok_tok_o[i]),
            .tok_ready_i(u_tok_tok_ready_i[i]),
            .pend_o(u_tok_pend_o[i]),
            .done_o(u_tok_done_o[i])
        );
    end
endmodule
