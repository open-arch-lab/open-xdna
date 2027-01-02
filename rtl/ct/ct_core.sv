// Generated from docs/spec/ct/yaml/ct_core.yaml by scripts/gen_spec.py. Do not edit.
// Instances and wires only. A wire is named after the instance and the port that it belongs to.
module ct_core import oxd_pkg::*, ct_pkg::*; #(
    parameter int TIER2 = 1,
    parameter int FQ_DEPTH = 2,
    parameter int LOCK_Q_DEPTH = 8
) (
    input logic clk,
    input logic rst_n,
    input logic [2:0] nbr_i,
    input logic [6:0] col_i,
    input logic [4:0] row_i,
    input logic [63:0] cntr_i,
    output oxd_dm_req_t [11:0] dm_req_o,
    input oxd_dm_rsp_t [11:0] dm_rsp_i,
    output oxd_lock_req_t [3:0] lk_req_o,
    input logic [3:0] lk_gnt_i,
    input oxd_axis32_t ss_i,
    output logic ss_ready_o,
    output oxd_axis32_t ms_o,
    input logic ms_ready_i,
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
    output logic bus_req_o,
    output logic bus_we_o,
    output logic [19:0] bus_addr_o,
    output logic [31:0] bus_wdata_o,
    input logic bus_ack_i,
    input logic [31:0] bus_rdata_i,
    input logic [2:0] cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic [2:0] cfg_ack_o,
    output logic [2:0][31:0] cfg_rdata_o,
    output ct_cevt_t cevt_o,
    output logic evt_oor_o,
    output logic evt_unavail_o,
    output logic evt_lock_unavail_o,
    output logic core_enable_o,
    output logic core_done_o,
    output logic core_error_halt_o,
    output logic core_stall_o
);
    if (TIER2 != 0 && TIER2 != 1) begin : gen_invalid_tier2
        $fatal(1, "TIER2 must be one of 0, 1");
    end
    if (FQ_DEPTH != 2 && FQ_DEPTH != 3) begin : gen_invalid_fq_depth
        $fatal(1, "FQ_DEPTH must be one of 2, 3");
    end
    if (LOCK_Q_DEPTH != 7 && LOCK_Q_DEPTH != 8) begin : gen_invalid_lock_q_depth
        $fatal(1, "LOCK_Q_DEPTH must be one of 7, 8");
    end
    if (!(TIER2 == 1 || FQ_DEPTH == 2 && LOCK_Q_DEPTH == 8)) begin : gen_invalid_set_0
        $fatal(1, "parameters must satisfy TIER2 == 1 || FQ_DEPTH == 2 && LOCK_Q_DEPTH == 8");
    end

    // Outputs of the instances.
    ct_dpkt_t u_ifetch_d_pkt_o;
    logic u_ifetch_link_valid_o;
    logic [19:0] u_ifetch_link_pc_o;
    logic u_ifetch_pm_req_o;
    logic [9:0] u_ifetch_pm_addr_o;
    logic u_pm_pm_rdy_o;
    logic u_pm_pm_rvalid_o;
    logic [127:0] u_pm_pm_rdata_o;
    logic u_pm_cfg_ack_o;
    logic [31:0] u_pm_cfg_rdata_o;
    logic u_pm_sram_ce_o;
    logic u_pm_sram_we_o;
    logic [9:0] u_pm_sram_addr_o;
    logic [3:0] u_pm_sram_wmask_o;
    logic [127:0] u_pm_sram_wdata_o;
    logic [127:0] u_pm_ram_rdata_o;
    ct_rd_t u_decode_rd_o;
    ct_agrd_t [2:0] u_decode_agrd_o;
    ct_agu_ctl_t [2:0] u_decode_agu_o;
    ct_alu_ctl_t u_decode_alu_o;
    ct_mov_ctl_t u_decode_mov_o;
    ct_mova_ctl_t u_decode_mova_o;
    ct_br_ctl_t u_decode_br_o;
    ct_sys_ctl_t u_decode_sys_o;
    ct_iev_t u_decode_iev_o;
    ct_lk_ctl_t u_decode_lk_o;
    ct_ss_ctl_t u_decode_ss_o;
    ct_ms_ctl_t u_decode_ms_o;
    ct_tm_ctl_t u_decode_tm_o;
    ct_ls_ctl_t [2:0] u_decode_ls_o;
    ct_scd_ctl_t u_decode_scd_o;
    logic u_decode_mcd_o;
    ct_vmov_ctl_t u_decode_vmov_o;
    ct_vrd_t u_decode_vrd_o;
    ct_t2_t u_decode_t2_o;
    ct_pipe_t u_ctrl_pipe_o;
    ct_fcmd_t u_ctrl_fcmd_o;
    ct_zol_t u_ctrl_zol_o;
    ct_swr_t u_ctrl_lr_wr_o;
    logic u_ctrl_core_rst_n_o;
    logic u_ctrl_quiesce_o;
    logic u_ctrl_long_wait_o;
    logic u_ctrl_pbus_en_o;
    ct_cevt_t u_ctrl_cevt_o;
    logic u_ctrl_core_enable_o;
    logic u_ctrl_core_done_o;
    logic u_ctrl_core_error_halt_o;
    logic u_ctrl_core_stall_o;
    logic u_ctrl_cfg_ack_o;
    logic [31:0] u_ctrl_cfg_rdata_o;
    ct_op_t u_rfs_op_o;
    ct_agop_t [2:0] u_rfs_agop_o;
    ct_swr_t u_alu_wr_o;
    ct_swr_t u_alu_wr31_o;
    ct_swr_t u_alu_mul_o;
    ct_bitu_t u_alu_carry_o;
    ct_swr_t u_mov_mova_o;
    ct_swr_t u_mov_wr_o;
    ct_swr_t u_mov_wrh_o;
    logic [2:0][19:0] u_agu_addr_o;
    ct_agwr_t [2:0] u_agu_wr_o;
    oxd_dm_req_t [11:0] u_lsu_dm_req_o;
    ct_swr_t u_lsu_swr_o;
    ct_vwr_t u_lsu_vwra_o;
    ct_vwr_t u_lsu_vwrb_o;
    logic [255:0] u_lsu_raw_a_o;
    logic [255:0] u_lsu_raw_b_o;
    logic [255:0] u_lsu_raw_b6_o;
    logic [3:0] u_lsu_stall_o;
    logic [9:0] u_lsu_st_pend_o;
    logic u_lsu_evt_oor_o;
    logic u_lsu_evt_unavail_o;
    logic u_lsu_idle_o;
    oxd_lock_req_t [3:0] u_lockq_lk_req_o;
    logic [3:0] u_lockq_stall_o;
    logic u_lockq_full_o;
    logic u_lockq_evt_unavail_o;
    logic u_lockq_idle_o;
    logic u_strm_ss_ready_o;
    oxd_axis32_t u_strm_ms_o;
    ct_swr_t u_strm_wr_o;
    ct_ssu_t u_strm_ss0_o;
    ct_bitu_t u_strm_ms0_o;
    logic u_strm_stall_ss_o;
    logic u_strm_stall_ms_o;
    logic u_strm_idle_o;
    logic u_casc_casc_n_ready_o;
    logic u_casc_casc_w_ready_o;
    logic u_casc_casc_s_valid_o;
    logic [511:0] u_casc_casc_s_data_o;
    logic u_casc_casc_e_valid_o;
    logic [511:0] u_casc_casc_e_data_o;
    ct_vwr_t u_casc_vwr_o;
    logic u_casc_stall_scd_o;
    logic u_casc_stall_mcd_o;
    logic u_casc_idle_o;
    logic u_casc_cfg_ack_o;
    logic [31:0] u_casc_cfg_rdata_o;
    ct_cr_t u_csr_cr_o;
    ct_sr_t u_csr_sr_o;
    logic u_pbus_bus_req_o;
    logic u_pbus_bus_we_o;
    logic [19:0] u_pbus_bus_addr_o;
    logic [31:0] u_pbus_bus_wdata_o;
    ct_swr_t u_pbus_wr_o;
    logic u_pbus_stall_o;
    logic u_pbus_idle_o;
    ct_vop_t u_rfv_op_o;
    logic [255:0] u_rfv_r4_o;
    ct_vwr_t u_vmv_vwr_m_o;
    ct_vwr_t u_vmv_vwr_c_o;
    ct_swr_t [1:0] u_vmv_swr_o;
    ct_t2flag_t u_vmv_flag_o;
    ct_vwr_t u_vmac_vwr_o;
    ct_t2flag_t u_vmac_flag_o;
    logic [255:0] u_vcvt_cv4_o;
    logic [255:0] u_vcvt_cv6_o;
    ct_vwr_t u_vcvt_vwr_a_o;
    ct_vwr_t u_vcvt_vwr_u_o;
    ct_t2flag_t u_vcvt_flag_o;
    logic u_dcmp_skip_o;
    logic u_dcmp_stall_o;
    ct_t2flag_t u_dcmp_flag_o;
    ct_swr_t u_dcmp_dp_wr_o;
    ct_vwr_t u_dcmp_vwr_b_o;
    ct_qhwr_t u_dcmp_qwr_o;

    // Outputs that nothing or only a part of the design uses.
    /* verilator lint_off UNUSEDSIGNAL */
    logic u_rfs_wb_conflict_o;
    logic u_mov_conflict_o;
    logic u_rfv_wb_conflict_o;
    logic u_rfv_rd_conflict_o;
    /* verilator lint_on UNUSEDSIGNAL */

    // Logic of this module.
    logic core_rst_n;
    assign core_rst_n = &{rst_n, u_ctrl_core_rst_n_o};

    // Inputs that come from several sources.
    ct_swr_t [2:0] u_ctrl_wr_i;
    assign u_ctrl_wr_i[0] = u_alu_wr_o;
    assign u_ctrl_wr_i[1] = u_mov_mova_o;
    assign u_ctrl_wr_i[2] = u_mov_wr_o;
    ct_stall_t u_ctrl_stall_i;
    assign u_ctrl_stall_i.mem = u_lsu_stall_o;
    assign u_ctrl_stall_i.lock = u_lockq_stall_o;
    assign u_ctrl_stall_i.ss = u_strm_stall_ss_o;
    assign u_ctrl_stall_i.ms = u_strm_stall_ms_o;
    assign u_ctrl_stall_i.scd = u_casc_stall_scd_o;
    assign u_ctrl_stall_i.mcd = u_casc_stall_mcd_o;
    assign u_ctrl_stall_i.lockq = u_lockq_full_o;
    assign u_ctrl_stall_i.pbus = u_pbus_stall_o;
    assign u_ctrl_stall_i.vec = u_dcmp_stall_o;
    logic [4:0] u_ctrl_idle_i;
    assign u_ctrl_idle_i[0] = u_lsu_idle_o;
    assign u_ctrl_idle_i[1] = u_lockq_idle_o;
    assign u_ctrl_idle_i[2] = u_strm_idle_o;
    assign u_ctrl_idle_i[3] = u_casc_idle_o;
    assign u_ctrl_idle_i[4] = u_pbus_idle_o;
    ct_swr_t [10:0] u_rfs_wr_i;
    assign u_rfs_wr_i[0] = u_alu_wr_o;
    assign u_rfs_wr_i[1] = u_alu_wr31_o;
    assign u_rfs_wr_i[2] = u_alu_mul_o;
    assign u_rfs_wr_i[3] = u_mov_mova_o;
    assign u_rfs_wr_i[4] = u_lsu_swr_o;
    assign u_rfs_wr_i[5] = u_strm_wr_o;
    assign u_rfs_wr_i[6] = u_pbus_wr_o;
    assign u_rfs_wr_i[7] = u_mov_wr_o;
    assign u_rfs_wr_i[8] = u_mov_wrh_o;
    assign u_rfs_wr_i[9] = u_ctrl_lr_wr_o;
    assign u_rfs_wr_i[10] = u_dcmp_dp_wr_o;
    ct_agwr_t [2:0] u_rfs_agwr_i;
    assign u_rfs_agwr_i[0] = u_agu_wr_o[0];
    assign u_rfs_agwr_i[1] = u_agu_wr_o[1];
    assign u_rfs_agwr_i[2] = u_agu_wr_o[2];
    logic [31:0] u_mov_core_id_i;
    assign u_mov_core_id_i[4:0] = row_i;
    assign u_mov_core_id_i[15:5] = '0;
    assign u_mov_core_id_i[22:16] = col_i;
    assign u_mov_core_id_i[31:23] = '0;
    ct_agu_ctl_t [2:0] u_agu_ctl_i;
    assign u_agu_ctl_i[0] = u_decode_agu_o[0];
    assign u_agu_ctl_i[1] = u_decode_agu_o[1];
    assign u_agu_ctl_i[2] = u_decode_agu_o[2];
    ct_agop_t [2:0] u_agu_op_i;
    assign u_agu_op_i[0] = u_rfs_agop_o[0];
    assign u_agu_op_i[1] = u_rfs_agop_o[1];
    assign u_agu_op_i[2] = u_rfs_agop_o[2];
    logic [2:0] u_agu_skip_i;
    assign u_agu_skip_i[1] = u_dcmp_skip_o;
    assign u_agu_skip_i[0] = '0;
    assign u_agu_skip_i[2] = '0;
    logic [2:0][19:0] u_lsu_addr_i;
    assign u_lsu_addr_i[0] = u_agu_addr_o[0];
    assign u_lsu_addr_i[1] = u_agu_addr_o[1];
    assign u_lsu_addr_i[2] = u_agu_addr_o[2];
    logic [31:0] u_strm_core_id_i;
    assign u_strm_core_id_i[4:0] = row_i;
    assign u_strm_core_id_i[15:5] = '0;
    assign u_strm_core_id_i[22:16] = col_i;
    assign u_strm_core_id_i[31:23] = '0;
    ct_swr_t [1:0] u_csr_wr_i;
    assign u_csr_wr_i[0] = u_alu_wr_o;
    assign u_csr_wr_i[1] = u_mov_wr_o;
    ct_t2flag_t [3:0] u_csr_flag_i;
    assign u_csr_flag_i[0] = u_vmv_flag_o;
    assign u_csr_flag_i[1] = u_vmac_flag_o;
    assign u_csr_flag_i[2] = u_vcvt_flag_o;
    assign u_csr_flag_i[3] = u_dcmp_flag_o;
    ct_vwr_t [8:0] u_rfv_wr_i;
    assign u_rfv_wr_i[0] = u_lsu_vwra_o;
    assign u_rfv_wr_i[1] = u_casc_vwr_o;
    assign u_rfv_wr_i[2] = u_vcvt_vwr_a_o;
    assign u_rfv_wr_i[3] = u_lsu_vwrb_o;
    assign u_rfv_wr_i[4] = u_dcmp_vwr_b_o;
    assign u_rfv_wr_i[5] = u_vmv_vwr_m_o;
    assign u_rfv_wr_i[6] = u_vmac_vwr_o;
    assign u_rfv_wr_i[7] = u_vmv_vwr_c_o;
    assign u_rfv_wr_i[8] = u_vcvt_vwr_u_o;

    // Outputs of this module.
    assign dm_req_o = u_lsu_dm_req_o;
    assign lk_req_o = u_lockq_lk_req_o;
    assign ss_ready_o = u_strm_ss_ready_o;
    assign ms_o = u_strm_ms_o;
    assign casc_n_ready_o = u_casc_casc_n_ready_o;
    assign casc_w_ready_o = u_casc_casc_w_ready_o;
    assign casc_s_valid_o = u_casc_casc_s_valid_o;
    assign casc_s_data_o = u_casc_casc_s_data_o;
    assign casc_e_valid_o = u_casc_casc_e_valid_o;
    assign casc_e_data_o = u_casc_casc_e_data_o;
    assign bus_req_o = u_pbus_bus_req_o;
    assign bus_we_o = u_pbus_bus_we_o;
    assign bus_addr_o = u_pbus_bus_addr_o;
    assign bus_wdata_o = u_pbus_bus_wdata_o;
    assign cfg_ack_o[0] = u_pm_cfg_ack_o;
    assign cfg_ack_o[1] = u_ctrl_cfg_ack_o;
    assign cfg_ack_o[2] = u_casc_cfg_ack_o;
    assign cfg_rdata_o[0] = u_pm_cfg_rdata_o;
    assign cfg_rdata_o[1] = u_ctrl_cfg_rdata_o;
    assign cfg_rdata_o[2] = u_casc_cfg_rdata_o;
    assign cevt_o = u_ctrl_cevt_o;
    assign evt_oor_o = u_lsu_evt_oor_o;
    assign evt_unavail_o = u_lsu_evt_unavail_o;
    assign evt_lock_unavail_o = u_lockq_evt_unavail_o;
    assign core_enable_o = u_ctrl_core_enable_o;
    assign core_done_o = u_ctrl_core_done_o;
    assign core_error_halt_o = u_ctrl_core_error_halt_o;
    assign core_stall_o = u_ctrl_core_stall_o;

    ct_ifetch #(.FQ_DEPTH(FQ_DEPTH)) u_ifetch (
        .clk(clk),
        .rst_n(core_rst_n),
        .fcmd_i(u_ctrl_fcmd_o),
        .ls_i(u_ctrl_zol_o.ls),
        .le_i(u_ctrl_zol_o.le),
        .iss_i(u_ctrl_pipe_o.iss),
        .d_pkt_o(u_ifetch_d_pkt_o),
        .link_valid_o(u_ifetch_link_valid_o),
        .link_pc_o(u_ifetch_link_pc_o),
        .pm_req_o(u_ifetch_pm_req_o),
        .pm_addr_o(u_ifetch_pm_addr_o),
        .pm_rdy_i(u_pm_pm_rdy_o),
        .pm_rvalid_i(u_pm_pm_rvalid_o),
        .pm_rdata_i(u_pm_pm_rdata_o)
    );

    ct_pm u_pm (
        .clk(clk),
        .rst_n(rst_n),
        .pm_req_i(u_ifetch_pm_req_o),
        .pm_addr_i(u_ifetch_pm_addr_o),
        .pm_rdy_o(u_pm_pm_rdy_o),
        .pm_rvalid_o(u_pm_pm_rvalid_o),
        .pm_rdata_o(u_pm_pm_rdata_o),
        .cfg_req_i(cfg_req_i[0]),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_pm_cfg_ack_o),
        .cfg_rdata_o(u_pm_cfg_rdata_o),
        .sram_ce_o(u_pm_sram_ce_o),
        .sram_we_o(u_pm_sram_we_o),
        .sram_addr_o(u_pm_sram_addr_o),
        .sram_wmask_o(u_pm_sram_wmask_o),
        .sram_wdata_o(u_pm_sram_wdata_o),
        .sram_rdata_i(u_pm_ram_rdata_o)
    );

    oxd_sram #(.DEPTH(1024), .ADDR_W(10)) u_pm_ram (
        .clk(clk),
        .ce_i(u_pm_sram_ce_o),
        .we_i(u_pm_sram_we_o),
        .addr_i(u_pm_sram_addr_o),
        .wmask_i(u_pm_sram_wmask_o),
        .wdata_i(u_pm_sram_wdata_o),
        .rdata_o(u_pm_ram_rdata_o)
    );

    ct_decode #(.TIER2(TIER2)) u_decode (
        .pkt_i(u_ifetch_d_pkt_o.bits),
        .rd_o(u_decode_rd_o),
        .agrd_o(u_decode_agrd_o),
        .agu_o(u_decode_agu_o),
        .alu_o(u_decode_alu_o),
        .mov_o(u_decode_mov_o),
        .mova_o(u_decode_mova_o),
        .br_o(u_decode_br_o),
        .sys_o(u_decode_sys_o),
        .iev_o(u_decode_iev_o),
        .lk_o(u_decode_lk_o),
        .ss_o(u_decode_ss_o),
        .ms_o(u_decode_ms_o),
        .tm_o(u_decode_tm_o),
        .ls_o(u_decode_ls_o),
        .scd_o(u_decode_scd_o),
        .mcd_o(u_decode_mcd_o),
        .vmov_o(u_decode_vmov_o),
        .vrd_o(u_decode_vrd_o),
        .t2_o(u_decode_t2_o)
    );

    ct_ctrl #(.FQ_DEPTH(FQ_DEPTH)) u_ctrl (
        .clk(clk),
        .rst_n(rst_n),
        .d_pkt_i(u_ifetch_d_pkt_o),
        .br_i(u_decode_br_o),
        .sys_i(u_decode_sys_o),
        .iev_i(u_decode_iev_o),
        .a_i(u_rfs_op_o.a),
        .bp_i(u_rfs_op_o.bp),
        .lr_i(u_rfs_op_o.lr),
        .sp_i(u_rfs_agop_o[0].sp),
        .cr_i(u_csr_cr_o),
        .sr_i(u_csr_sr_o),
        .wr_i(u_ctrl_wr_i),
        .stall_i(u_ctrl_stall_i),
        .idle_i(u_ctrl_idle_i),
        .link_valid_i(u_ifetch_link_valid_o),
        .link_pc_i(u_ifetch_link_pc_o),
        .pipe_o(u_ctrl_pipe_o),
        .fcmd_o(u_ctrl_fcmd_o),
        .zol_o(u_ctrl_zol_o),
        .lr_wr_o(u_ctrl_lr_wr_o),
        .core_rst_n_o(u_ctrl_core_rst_n_o),
        .quiesce_o(u_ctrl_quiesce_o),
        .long_wait_o(u_ctrl_long_wait_o),
        .pbus_en_o(u_ctrl_pbus_en_o),
        .cevt_o(u_ctrl_cevt_o),
        .core_enable_o(u_ctrl_core_enable_o),
        .core_done_o(u_ctrl_core_done_o),
        .core_error_halt_o(u_ctrl_core_error_halt_o),
        .core_stall_o(u_ctrl_core_stall_o),
        .cfg_req_i(cfg_req_i[1]),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_ctrl_cfg_ack_o),
        .cfg_rdata_o(u_ctrl_cfg_rdata_o)
    );

    ct_rf_scalar u_rfs (
        .clk(clk),
        .rst_n(core_rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .rd_i(u_decode_rd_o),
        .agrd_i(u_decode_agrd_o),
        .wr_i(u_rfs_wr_i),
        .agwr_i(u_rfs_agwr_i),
        .op_o(u_rfs_op_o),
        .agop_o(u_rfs_agop_o),
        .wb_conflict_o(u_rfs_wb_conflict_o)
    );

    ct_alu u_alu (
        .clk(clk),
        .rst_n(core_rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .ctl_i(u_decode_alu_o),
        .a_i(u_rfs_op_o.a),
        .b_i(u_rfs_op_o.b),
        .r27_i(u_rfs_op_o.r27),
        .r31_i(u_rfs_op_o.r31),
        .carry_i(u_csr_sr_o.carry),
        .wr_o(u_alu_wr_o),
        .wr31_o(u_alu_wr31_o),
        .mul_o(u_alu_mul_o),
        .carry_o(u_alu_carry_o)
    );

    ct_mov u_mov (
        .clk(clk),
        .rst_n(core_rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .ctl_i(u_decode_mov_o),
        .mova_i(u_decode_mova_o),
        .src_i(u_rfs_op_o.mv),
        .cr_i(u_csr_cr_o),
        .sr_i(u_csr_sr_o),
        .zol_i(u_ctrl_zol_o),
        .core_id_i(u_mov_core_id_i),
        .cntr_i(cntr_i),
        .vx_i(u_vmv_swr_o),
        .mova_o(u_mov_mova_o),
        .wr_o(u_mov_wr_o),
        .wrh_o(u_mov_wrh_o),
        .conflict_o(u_mov_conflict_o)
    );

    for (genvar i = 0; i < 3; i++) begin : gen_u_agu
        ct_agu u_agu (
            .clk(clk),
            .rst_n(core_rst_n),
            .pipe_i(u_ctrl_pipe_o),
            .ctl_i(u_agu_ctl_i[i]),
            .op_i(u_agu_op_i[i]),
            .skip_i(u_agu_skip_i[i]),
            .addr_o(u_agu_addr_o[i]),
            .wr_o(u_agu_wr_o[i])
        );
    end

    ct_lsu u_lsu (
        .clk(clk),
        .rst_n(core_rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .nbr_i(nbr_i),
        .ctl_i(u_decode_ls_o),
        .addr_i(u_lsu_addr_i),
        .skip_b_i(u_dcmp_skip_o),
        .st_i(u_rfs_op_o.st),
        .sb_i(u_rfs_op_o.sb),
        .vs_i(u_rfv_op_o.rs[255:0]),
        .v4_i(u_rfv_r4_o),
        .vq_i(u_rfv_op_o.rq),
        .cv4_i(u_vcvt_cv4_o),
        .cv6_i(u_vcvt_cv6_o),
        .long_wait_i(u_ctrl_long_wait_o),
        .quiesce_i(u_ctrl_quiesce_o),
        .dm_req_o(u_lsu_dm_req_o),
        .dm_rsp_i(dm_rsp_i),
        .swr_o(u_lsu_swr_o),
        .vwra_o(u_lsu_vwra_o),
        .vwrb_o(u_lsu_vwrb_o),
        .raw_a_o(u_lsu_raw_a_o),
        .raw_b_o(u_lsu_raw_b_o),
        .raw_b6_o(u_lsu_raw_b6_o),
        .stall_o(u_lsu_stall_o),
        .st_pend_o(u_lsu_st_pend_o),
        .evt_oor_o(u_lsu_evt_oor_o),
        .evt_unavail_o(u_lsu_evt_unavail_o),
        .idle_o(u_lsu_idle_o)
    );

    ct_lockq #(.LOCK_Q_DEPTH(LOCK_Q_DEPTH)) u_lockq (
        .clk(clk),
        .rst_n(core_rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .nbr_i(nbr_i),
        .ctl_i(u_decode_lk_o),
        .a_i(u_rfs_op_o.a[5:0]),
        .b_i(u_rfs_op_o.b[6:0]),
        .r26_i(u_rfs_op_o.r26[0]),
        .st_pend_i(u_lsu_st_pend_o),
        .quiesce_i(u_ctrl_quiesce_o),
        .lk_req_o(u_lockq_lk_req_o),
        .lk_gnt_i(lk_gnt_i),
        .stall_o(u_lockq_stall_o),
        .full_o(u_lockq_full_o),
        .evt_unavail_o(u_lockq_evt_unavail_o),
        .idle_o(u_lockq_idle_o)
    );

    ct_stream_if u_strm (
        .clk(clk),
        .rst_n(core_rst_n),
        .tile_rst_n(rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .ss_ctl_i(u_decode_ss_o),
        .ms_ctl_i(u_decode_ms_o),
        .st_i(u_rfs_op_o.st),
        .cm_i(u_rfs_op_o.cm),
        .r28_i(u_rfs_op_o.r28[0]),
        .core_id_i(u_strm_core_id_i),
        .quiesce_i(u_ctrl_quiesce_o),
        .ss_i(ss_i),
        .ss_ready_o(u_strm_ss_ready_o),
        .ms_o(u_strm_ms_o),
        .ms_ready_i(ms_ready_i),
        .wr_o(u_strm_wr_o),
        .ss0_o(u_strm_ss0_o),
        .ms0_o(u_strm_ms0_o),
        .stall_ss_o(u_strm_stall_ss_o),
        .stall_ms_o(u_strm_stall_ms_o),
        .idle_o(u_strm_idle_o)
    );

    ct_casc_if u_casc (
        .clk(clk),
        .rst_n(core_rst_n),
        .tile_rst_n(rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .scd_i(u_decode_scd_o),
        .mcd_i(u_decode_mcd_o),
        .data_i(u_rfv_op_o.rs[511:0]),
        .scd_en_i(u_csr_cr_o.scd_en),
        .mcd_en_i(u_csr_cr_o.mcd_en),
        .quiesce_i(u_ctrl_quiesce_o),
        .casc_n_valid_i(casc_n_valid_i),
        .casc_n_data_i(casc_n_data_i),
        .casc_n_ready_o(u_casc_casc_n_ready_o),
        .casc_w_valid_i(casc_w_valid_i),
        .casc_w_data_i(casc_w_data_i),
        .casc_w_ready_o(u_casc_casc_w_ready_o),
        .casc_s_valid_o(u_casc_casc_s_valid_o),
        .casc_s_data_o(u_casc_casc_s_data_o),
        .casc_s_ready_i(casc_s_ready_i),
        .casc_e_valid_o(u_casc_casc_e_valid_o),
        .casc_e_data_o(u_casc_casc_e_data_o),
        .casc_e_ready_i(casc_e_ready_i),
        .vwr_o(u_casc_vwr_o),
        .stall_scd_o(u_casc_stall_scd_o),
        .stall_mcd_o(u_casc_stall_mcd_o),
        .idle_o(u_casc_idle_o),
        .cfg_req_i(cfg_req_i[2]),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_casc_cfg_ack_o),
        .cfg_rdata_o(u_casc_cfg_rdata_o)
    );

    ct_csr u_csr (
        .clk(clk),
        .rst_n(core_rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .wr_i(u_csr_wr_i),
        .carry_i(u_alu_carry_o),
        .ms0_i(u_strm_ms0_o),
        .ss0_i(u_strm_ss0_o),
        .flag_i(u_csr_flag_i),
        .cr_o(u_csr_cr_o),
        .sr_o(u_csr_sr_o)
    );

    ct_pbus u_pbus (
        .clk(clk),
        .rst_n(core_rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .ctl_i(u_decode_tm_o),
        .addr_a_i(u_agu_addr_o[0]),
        .addr_s_i(u_agu_addr_o[2]),
        .data_i(u_rfs_op_o.st),
        .en_i(u_ctrl_pbus_en_o),
        .quiesce_i(u_ctrl_quiesce_o),
        .bus_req_o(u_pbus_bus_req_o),
        .bus_we_o(u_pbus_bus_we_o),
        .bus_addr_o(u_pbus_bus_addr_o),
        .bus_wdata_o(u_pbus_bus_wdata_o),
        .bus_ack_i(bus_ack_i),
        .bus_rdata_i(bus_rdata_i),
        .wr_o(u_pbus_wr_o),
        .stall_o(u_pbus_stall_o),
        .idle_o(u_pbus_idle_o)
    );

    ct_rf_vec u_rfv (
        .clk(clk),
        .rst_n(core_rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .rd_i(u_decode_vrd_o),
        .vmov_i(u_decode_vmov_o),
        .wr_i(u_rfv_wr_i),
        .qwr_i(u_dcmp_qwr_o),
        .op_o(u_rfv_op_o),
        .r4_o(u_rfv_r4_o),
        .wb_conflict_o(u_rfv_wb_conflict_o),
        .rd_conflict_o(u_rfv_rd_conflict_o)
    );

    ct_vmv #(.TIER2(TIER2)) u_vmv (
        .clk(clk),
        .rst_n(core_rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .t2_i(u_decode_t2_o),
        .op_i(u_rfv_op_o),
        .sop_i(u_rfs_op_o),
        .cr_i(u_csr_cr_o),
        .vwr_m_o(u_vmv_vwr_m_o),
        .vwr_c_o(u_vmv_vwr_c_o),
        .swr_o(u_vmv_swr_o),
        .flag_o(u_vmv_flag_o)
    );

    ct_vmac #(.TIER2(TIER2)) u_vmac (
        .clk(clk),
        .rst_n(core_rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .t2_i(u_decode_t2_o),
        .op_i(u_rfv_op_o),
        .conf_i(u_rfs_op_o.vc),
        .cr_i(u_csr_cr_o),
        .vwr_o(u_vmac_vwr_o),
        .flag_o(u_vmac_flag_o)
    );

    ct_vcvt #(.TIER2(TIER2)) u_vcvt (
        .clk(clk),
        .rst_n(core_rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .t2_i(u_decode_t2_o),
        .op_i(u_rfv_op_o),
        .s1_i(u_rfs_op_o.s1s),
        .s7_i(u_rfs_op_o.s7),
        .cr_i(u_csr_cr_o),
        .raw_a_i(u_lsu_raw_a_o),
        .cv4_o(u_vcvt_cv4_o),
        .cv6_o(u_vcvt_cv6_o),
        .vwr_a_o(u_vcvt_vwr_a_o),
        .vwr_u_o(u_vcvt_vwr_u_o),
        .flag_o(u_vcvt_flag_o)
    );

    ct_dcmp #(.TIER2(TIER2)) u_dcmp (
        .clk(clk),
        .rst_n(core_rst_n),
        .pipe_i(u_ctrl_pipe_o),
        .t2_i(u_decode_t2_o),
        .addr_i(u_agu_addr_o[1]),
        .raw_b6_i(u_lsu_raw_b6_o),
        .raw_b_i(u_lsu_raw_b_o),
        .ru_i(u_rfv_op_o.ru),
        .unpack_sign_i(u_csr_cr_o.unpack_sign),
        .dp_i(u_rfs_op_o.dp),
        .skip_o(u_dcmp_skip_o),
        .stall_o(u_dcmp_stall_o),
        .flag_o(u_dcmp_flag_o),
        .dp_wr_o(u_dcmp_dp_wr_o),
        .vwr_b_o(u_dcmp_vwr_b_o),
        .qwr_o(u_dcmp_qwr_o)
    );
endmodule
