// Generated from docs/spec/noc/yaml/noc_ss.yaml by scripts/gen_spec.py. Do not edit.
// Instances and wires only. A wire is named after the instance and the port that it belongs to.
module noc_ss import oxd_pkg::*, noc_pkg::*; (
    input logic clk,
    input logic rst_n,
    input oxd_axis32_t core_i,
    output logic core_ready_o,
    input oxd_axis32_t [1:0] dma_i,
    output logic [1:0] dma_ready_o,
    input oxd_axis32_t ctrl_i,
    output logic ctrl_ready_o,
    input oxd_axis32_t [1:0] trace_i,
    output logic [1:0] trace_ready_o,
    input oxd_axis32_t [5:0] south_i,
    output logic [5:0] south_ready_o,
    input oxd_axis32_t [3:0] west_i,
    output logic [3:0] west_ready_o,
    input oxd_axis32_t [3:0] north_i,
    output logic [3:0] north_ready_o,
    input oxd_axis32_t [3:0] east_i,
    output logic [3:0] east_ready_o,
    output oxd_axis32_t core_o,
    input logic core_ready_i,
    output oxd_axis32_t [1:0] dma_o,
    input logic [1:0] dma_ready_i,
    output oxd_axis32_t ctrl_o,
    input logic ctrl_ready_i,
    output oxd_axis32_t [3:0] south_o,
    input logic [3:0] south_ready_i,
    output oxd_axis32_t [3:0] west_o,
    input logic [3:0] west_ready_i,
    output oxd_axis32_t [5:0] north_o,
    input logic [5:0] north_ready_i,
    output oxd_axis32_t [3:0] east_o,
    input logic [3:0] east_ready_i,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output noc_pevt_t [7:0] evt_o
);


    // Outputs of the instances.
    logic [24:0] u_slv_in_ready_o;
    oxd_axis32_t [24:0] u_slv_head_o;
    logic [24:0][5:0] u_slv_req_o;
    logic [24:0][1:0] u_slv_msel_o;
    logic [5:0][24:0] u_arb_gnt_o;
    logic [5:0][1:0] u_arb_msel_o;
    oxd_axis32_t [5:0] u_arb_word_o;
    logic [5:0] u_arb_adv_o;
    logic [24:0] u_join_circ_adv_o;
    logic [5:0][3:0] u_join_sub_o;
    logic [5:0] u_join_arb_ready_o;
    logic [4:0] u_mst_buf_ready_o;
    oxd_axis32_t [4:0] u_mst_out_o;
    logic [17:0] u_mstx_buf_ready_o;
    oxd_axis32_t [17:0] u_mstx_out_o;
    logic u_fifo_in_ready_o;
    logic u_fifo_out_valid_o;
    logic [32:0] u_fifo_out_data_o;
    logic u_cfg_cfg_ack_o;
    logic [31:0] u_cfg_cfg_rdata_o;
    noc_scfg_t [24:0] u_cfg_scfg_o;
    noc_slot_t [99:0] u_cfg_slot_o;
    noc_mcfg_t [22:0] u_cfg_mcfg_o;
    noc_esel_t [7:0] u_cfg_esel_o;
    noc_pevt_t [7:0] u_evt_evt_o;

    // Outputs that nothing or only a part of the design uses.
    /* verilator lint_off UNUSEDSIGNAL */
    logic [4:0] u_fifo_count_o;
    /* verilator lint_on UNUSEDSIGNAL */

    // Inputs that come from several sources.
    noc_scfg_t [24:0] u_slv_cfg_i;
    for (genvar s = 0; s < 25; s++) begin : gen_u_slv_cfg_i
        assign u_slv_cfg_i[s] = u_cfg_scfg_o[s];
    end
    noc_slot_t [24:0][3:0] u_slv_slot_i;
    for (genvar s = 0; s < 25; s++) begin : gen_u_slv_slot_i
        assign u_slv_slot_i[s] = u_cfg_slot_o[s * 4 + 3:s * 4];
    end
    oxd_axis32_t [24:0] u_slv_in_i;
    assign u_slv_in_i[0] = core_i;
    assign u_slv_in_i[1] = dma_i[0];
    assign u_slv_in_i[2] = dma_i[1];
    assign u_slv_in_i[3] = ctrl_i;
    assign u_slv_in_i[4].tvalid = u_fifo_out_valid_o;
    assign u_slv_in_i[4].tlast = u_fifo_out_data_o[32];
    assign u_slv_in_i[4].tdata = u_fifo_out_data_o[31:0];
    for (genvar i = 0; i < 6; i++) begin : gen_u_slv_in_i
        assign u_slv_in_i[i + 5] = south_i[i];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_u_slv_in_i_2
        assign u_slv_in_i[i + 11] = west_i[i];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_u_slv_in_i_3
        assign u_slv_in_i[i + 15] = north_i[i];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_u_slv_in_i_4
        assign u_slv_in_i[i + 19] = east_i[i];
    end
    assign u_slv_in_i[23] = trace_i[0];
    assign u_slv_in_i[24] = trace_i[1];
    logic [24:0][5:0] u_slv_gnt_i;
    for (genvar s = 0; s < 25; s++) begin : gen_u_slv_gnt_i
        for (genvar a = 0; a < 6; a++) begin : gen_a
            assign u_slv_gnt_i[s][a] = u_arb_gnt_o[a][s];
        end
    end
    logic [24:0][5:0] u_slv_arb_adv_i;
    for (genvar s = 0; s < 25; s++) begin : gen_u_slv_arb_adv_i
        for (genvar a = 0; a < 6; a++) begin : gen_a
            assign u_slv_arb_adv_i[s][a] = u_arb_adv_o[a];
        end
    end
    logic [24:0] u_slv_circ_adv_i;
    for (genvar s = 0; s < 25; s++) begin : gen_u_slv_circ_adv_i
        assign u_slv_circ_adv_i[s] = u_join_circ_adv_o[s];
    end
    logic [5:0][24:0] u_arb_req_i;
    for (genvar s = 0; s < 25; s++) begin : gen_u_arb_req_i
        for (genvar a = 0; a < 6; a++) begin : gen_a
            assign u_arb_req_i[a][s] = u_slv_req_o[s][a];
        end
    end
    logic [5:0][24:0][1:0] u_arb_msel_i;
    for (genvar s = 0; s < 25; s++) begin : gen_u_arb_msel_i
        for (genvar a = 0; a < 6; a++) begin : gen_a
            assign u_arb_msel_i[a][s] = u_slv_msel_o[s];
        end
    end
    oxd_axis32_t [5:0][24:0] u_arb_head_i;
    for (genvar s = 0; s < 25; s++) begin : gen_u_arb_head_i
        for (genvar a = 0; a < 6; a++) begin : gen_a
            assign u_arb_head_i[a][s] = u_slv_head_o[s];
        end
    end
    logic [5:0] u_arb_sub_ready_i;
    for (genvar a = 0; a < 6; a++) begin : gen_u_arb_sub_ready_i
        assign u_arb_sub_ready_i[a] = u_join_arb_ready_o[a];
    end
    logic [24:0] u_join_head_valid_i;
    for (genvar s = 0; s < 25; s++) begin : gen_u_join_head_valid_i
        assign u_join_head_valid_i[s] = u_slv_head_o[s].tvalid;
    end
    logic [22:0] u_join_m_ready_i;
    for (genvar m = 0; m < 5; m++) begin : gen_u_join_m_ready_i
        assign u_join_m_ready_i[m] = u_mst_buf_ready_o[m];
    end
    for (genvar m = 0; m < 18; m++) begin : gen_u_join_m_ready_i_2
        assign u_join_m_ready_i[m + 5] = u_mstx_buf_ready_o[m];
    end
    logic [5:0][1:0] u_join_msel_i;
    for (genvar a = 0; a < 6; a++) begin : gen_u_join_msel_i
        assign u_join_msel_i[a] = u_arb_msel_o[a];
    end
    noc_mcfg_t [4:0] u_mst_cfg_i;
    for (genvar m = 0; m < 5; m++) begin : gen_u_mst_cfg_i
        assign u_mst_cfg_i[m] = u_cfg_mcfg_o[m];
    end
    oxd_axis32_t [4:0][24:0] u_mst_head_i;
    for (genvar s = 0; s < 25; s++) begin : gen_u_mst_head_i
        for (genvar m = 0; m < 5; m++) begin : gen_m
            assign u_mst_head_i[m][s] = u_slv_head_o[s];
        end
    end
    logic [4:0][5:0] u_mst_arb_adv_i;
    for (genvar a = 0; a < 6; a++) begin : gen_u_mst_arb_adv_i
        for (genvar m = 0; m < 5; m++) begin : gen_m
            assign u_mst_arb_adv_i[m][a] = u_arb_adv_o[a];
        end
    end
    logic [4:0][5:0][1:0] u_mst_arb_msel_i;
    for (genvar a = 0; a < 6; a++) begin : gen_u_mst_arb_msel_i
        for (genvar m = 0; m < 5; m++) begin : gen_m
            assign u_mst_arb_msel_i[m][a] = u_arb_msel_o[a];
        end
    end
    oxd_axis32_t [4:0][5:0] u_mst_arb_word_i;
    for (genvar a = 0; a < 6; a++) begin : gen_u_mst_arb_word_i
        for (genvar m = 0; m < 5; m++) begin : gen_m
            assign u_mst_arb_word_i[m][a] = u_arb_word_o[a];
        end
    end
    logic [4:0] u_mst_out_ready_i;
    assign u_mst_out_ready_i[0] = core_ready_i;
    assign u_mst_out_ready_i[1] = dma_ready_i[0];
    assign u_mst_out_ready_i[2] = dma_ready_i[1];
    assign u_mst_out_ready_i[3] = ctrl_ready_i;
    assign u_mst_out_ready_i[4] = u_fifo_in_ready_o;
    noc_mcfg_t [17:0] u_mstx_cfg_i;
    for (genvar m = 0; m < 18; m++) begin : gen_u_mstx_cfg_i
        assign u_mstx_cfg_i[m] = u_cfg_mcfg_o[m + 5];
    end
    oxd_axis32_t [17:0][24:0] u_mstx_head_i;
    for (genvar s = 0; s < 25; s++) begin : gen_u_mstx_head_i
        for (genvar m = 0; m < 18; m++) begin : gen_m
            assign u_mstx_head_i[m][s] = u_slv_head_o[s];
        end
    end
    logic [17:0][5:0] u_mstx_arb_adv_i;
    for (genvar a = 0; a < 6; a++) begin : gen_u_mstx_arb_adv_i
        for (genvar m = 0; m < 18; m++) begin : gen_m
            assign u_mstx_arb_adv_i[m][a] = u_arb_adv_o[a];
        end
    end
    logic [17:0][5:0][1:0] u_mstx_arb_msel_i;
    for (genvar a = 0; a < 6; a++) begin : gen_u_mstx_arb_msel_i
        for (genvar m = 0; m < 18; m++) begin : gen_m
            assign u_mstx_arb_msel_i[m][a] = u_arb_msel_o[a];
        end
    end
    oxd_axis32_t [17:0][5:0] u_mstx_arb_word_i;
    for (genvar a = 0; a < 6; a++) begin : gen_u_mstx_arb_word_i
        for (genvar m = 0; m < 18; m++) begin : gen_m
            assign u_mstx_arb_word_i[m][a] = u_arb_word_o[a];
        end
    end
    logic [17:0] u_mstx_out_ready_i;
    for (genvar i = 0; i < 4; i++) begin : gen_u_mstx_out_ready_i
        assign u_mstx_out_ready_i[i] = south_ready_i[i];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_u_mstx_out_ready_i_2
        assign u_mstx_out_ready_i[i + 4] = west_ready_i[i];
    end
    for (genvar i = 0; i < 6; i++) begin : gen_u_mstx_out_ready_i_3
        assign u_mstx_out_ready_i[i + 8] = north_ready_i[i];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_u_mstx_out_ready_i_4
        assign u_mstx_out_ready_i[i + 14] = east_ready_i[i];
    end
    logic [32:0] u_fifo_in_data_i;
    assign u_fifo_in_data_i[32] = u_mst_out_o[4].tlast;
    assign u_fifo_in_data_i[31:0] = u_mst_out_o[4].tdata;
    oxd_axis32_t [24:0] u_evt_s_word_i;
    assign u_evt_s_word_i[0] = core_i;
    assign u_evt_s_word_i[1] = dma_i[0];
    assign u_evt_s_word_i[2] = dma_i[1];
    assign u_evt_s_word_i[3] = ctrl_i;
    assign u_evt_s_word_i[4].tvalid = u_fifo_out_valid_o;
    assign u_evt_s_word_i[4].tlast = u_fifo_out_data_o[32];
    assign u_evt_s_word_i[4].tdata = u_fifo_out_data_o[31:0];
    for (genvar i = 0; i < 6; i++) begin : gen_u_evt_s_word_i
        assign u_evt_s_word_i[i + 5] = south_i[i];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_u_evt_s_word_i_2
        assign u_evt_s_word_i[i + 11] = west_i[i];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_u_evt_s_word_i_3
        assign u_evt_s_word_i[i + 15] = north_i[i];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_u_evt_s_word_i_4
        assign u_evt_s_word_i[i + 19] = east_i[i];
    end
    assign u_evt_s_word_i[23] = trace_i[0];
    assign u_evt_s_word_i[24] = trace_i[1];
    logic [24:0] u_evt_s_ready_i;
    for (genvar s = 0; s < 25; s++) begin : gen_u_evt_s_ready_i
        assign u_evt_s_ready_i[s] = u_slv_in_ready_o[s];
    end
    oxd_axis32_t [22:0] u_evt_m_word_i;
    for (genvar m = 0; m < 5; m++) begin : gen_u_evt_m_word_i
        assign u_evt_m_word_i[m] = u_mst_out_o[m];
    end
    for (genvar m = 0; m < 18; m++) begin : gen_u_evt_m_word_i_2
        assign u_evt_m_word_i[m + 5] = u_mstx_out_o[m];
    end
    logic [22:0] u_evt_m_ready_i;
    assign u_evt_m_ready_i[0] = core_ready_i;
    assign u_evt_m_ready_i[1] = dma_ready_i[0];
    assign u_evt_m_ready_i[2] = dma_ready_i[1];
    assign u_evt_m_ready_i[3] = ctrl_ready_i;
    assign u_evt_m_ready_i[4] = u_fifo_in_ready_o;
    for (genvar i = 0; i < 4; i++) begin : gen_u_evt_m_ready_i
        assign u_evt_m_ready_i[i + 5] = south_ready_i[i];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_u_evt_m_ready_i_2
        assign u_evt_m_ready_i[i + 9] = west_ready_i[i];
    end
    for (genvar i = 0; i < 6; i++) begin : gen_u_evt_m_ready_i_3
        assign u_evt_m_ready_i[i + 13] = north_ready_i[i];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_u_evt_m_ready_i_4
        assign u_evt_m_ready_i[i + 19] = east_ready_i[i];
    end

    // Outputs of this module.
    assign core_ready_o = u_slv_in_ready_o[0];
    assign dma_ready_o[0] = u_slv_in_ready_o[1];
    assign dma_ready_o[1] = u_slv_in_ready_o[2];
    assign ctrl_ready_o = u_slv_in_ready_o[3];
    for (genvar i = 0; i < 6; i++) begin : gen_south_ready_o
        assign south_ready_o[i] = u_slv_in_ready_o[i + 5];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_west_ready_o
        assign west_ready_o[i] = u_slv_in_ready_o[i + 11];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_north_ready_o
        assign north_ready_o[i] = u_slv_in_ready_o[i + 15];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_east_ready_o
        assign east_ready_o[i] = u_slv_in_ready_o[i + 19];
    end
    assign trace_ready_o[0] = u_slv_in_ready_o[23];
    assign trace_ready_o[1] = u_slv_in_ready_o[24];
    assign core_o = u_mst_out_o[0];
    assign dma_o[0] = u_mst_out_o[1];
    assign dma_o[1] = u_mst_out_o[2];
    assign ctrl_o = u_mst_out_o[3];
    for (genvar i = 0; i < 4; i++) begin : gen_south_o
        assign south_o[i] = u_mstx_out_o[i];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_west_o
        assign west_o[i] = u_mstx_out_o[i + 4];
    end
    for (genvar i = 0; i < 6; i++) begin : gen_north_o
        assign north_o[i] = u_mstx_out_o[i + 8];
    end
    for (genvar i = 0; i < 4; i++) begin : gen_east_o
        assign east_o[i] = u_mstx_out_o[i + 14];
    end
    assign cfg_ack_o = u_cfg_cfg_ack_o;
    assign cfg_rdata_o = u_cfg_cfg_rdata_o;
    assign evt_o = u_evt_evt_o;

    for (genvar i = 0; i < 25; i++) begin : gen_u_slv
        ss_slave_port u_slv (
            .clk(clk),
            .rst_n(rst_n),
            .cfg_i(u_slv_cfg_i[i]),
            .slot_i(u_slv_slot_i[i]),
            .in_i(u_slv_in_i[i]),
            .in_ready_o(u_slv_in_ready_o[i]),
            .head_o(u_slv_head_o[i]),
            .req_o(u_slv_req_o[i]),
            .msel_o(u_slv_msel_o[i]),
            .sub_i(u_join_sub_o),
            .gnt_i(u_slv_gnt_i[i]),
            .arb_adv_i(u_slv_arb_adv_i[i]),
            .circ_adv_i(u_slv_circ_adv_i[i])
        );
    end

    for (genvar i = 0; i < 6; i++) begin : gen_u_arb
        ss_arb u_arb (
            .clk(clk),
            .rst_n(rst_n),
            .req_i(u_arb_req_i[i]),
            .msel_i(u_arb_msel_i[i]),
            .head_i(u_arb_head_i[i]),
            .sub_ready_i(u_arb_sub_ready_i[i]),
            .gnt_o(u_arb_gnt_o[i]),
            .msel_o(u_arb_msel_o[i]),
            .word_o(u_arb_word_o[i]),
            .adv_o(u_arb_adv_o[i])
        );
    end

    ss_join u_join (
        .head_valid_i(u_join_head_valid_i),
        .scfg_i(u_cfg_scfg_o),
        .mcfg_i(u_cfg_mcfg_o),
        .m_ready_i(u_join_m_ready_i),
        .msel_i(u_join_msel_i),
        .circ_adv_o(u_join_circ_adv_o),
        .sub_o(u_join_sub_o),
        .arb_ready_o(u_join_arb_ready_o)
    );

    for (genvar i = 0; i < 5; i++) begin : gen_u_mst
        ss_master_port #(.DEPTH(3), .LAT(1)) u_mst (
            .clk(clk),
            .rst_n(rst_n),
            .cfg_i(u_mst_cfg_i[i]),
            .circ_adv_i(u_join_circ_adv_o),
            .head_i(u_mst_head_i[i]),
            .arb_adv_i(u_mst_arb_adv_i[i]),
            .arb_msel_i(u_mst_arb_msel_i[i]),
            .arb_word_i(u_mst_arb_word_i[i]),
            .buf_ready_o(u_mst_buf_ready_o[i]),
            .out_o(u_mst_out_o[i]),
            .out_ready_i(u_mst_out_ready_i[i])
        );
    end

    for (genvar i = 0; i < 18; i++) begin : gen_u_mstx
        ss_master_port u_mstx (
            .clk(clk),
            .rst_n(rst_n),
            .cfg_i(u_mstx_cfg_i[i]),
            .circ_adv_i(u_join_circ_adv_o),
            .head_i(u_mstx_head_i[i]),
            .arb_adv_i(u_mstx_arb_adv_i[i]),
            .arb_msel_i(u_mstx_arb_msel_i[i]),
            .arb_word_i(u_mstx_arb_word_i[i]),
            .buf_ready_o(u_mstx_buf_ready_o[i]),
            .out_o(u_mstx_out_o[i]),
            .out_ready_i(u_mstx_out_ready_i[i])
        );
    end

    oxd_fifo #(.WIDTH(33), .DEPTH(16), .LAT(1)) u_fifo (
        .clk(clk),
        .rst_n(rst_n),
        .clr_i('0),
        .in_valid_i(u_mst_out_o[4].tvalid),
        .in_ready_o(u_fifo_in_ready_o),
        .in_data_i(u_fifo_in_data_i),
        .out_valid_o(u_fifo_out_valid_o),
        .out_ready_i(u_slv_in_ready_o[4]),
        .out_data_o(u_fifo_out_data_o),
        .count_o(u_fifo_count_o)
    );

    ss_cfg u_cfg (
        .clk(clk),
        .rst_n(rst_n),
        .cfg_req_i(cfg_req_i),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_cfg_cfg_ack_o),
        .cfg_rdata_o(u_cfg_cfg_rdata_o),
        .scfg_o(u_cfg_scfg_o),
        .slot_o(u_cfg_slot_o),
        .mcfg_o(u_cfg_mcfg_o),
        .esel_o(u_cfg_esel_o)
    );

    ss_evt u_evt (
        .clk(clk),
        .rst_n(rst_n),
        .sel_i(u_cfg_esel_o),
        .s_word_i(u_evt_s_word_i),
        .s_ready_i(u_evt_s_ready_i),
        .m_word_i(u_evt_m_word_i),
        .m_ready_i(u_evt_m_ready_i),
        .evt_o(u_evt_evt_o)
    );
endmodule
