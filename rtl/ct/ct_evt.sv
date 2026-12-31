// Generated from docs/spec/ct/yaml/ct_evt.yaml by scripts/gen_spec.py. Do not edit.
// Instances and wires only. A wire is named after the instance and the port that it belongs to.
module ct_evt import ct_pkg::*, dma_pkg::*, noc_pkg::*; (
    input logic clk,
    input logic rst_n,
    input ct_cevt_t cevt_i,
    input logic evt_oor_i,
    input logic evt_unavail_i,
    input logic evt_lock_unavail_i,
    input logic core_done_i,
    input logic core_error_halt_i,
    input noc_pevt_t [7:0] pevt_i,
    input logic par_evt_i,
    input logic err_evt_i,
    input logic cpkt_err_i,
    input dma_evt_t [3:0] dma_evt_i,
    input logic [3:0] dma_err_i,
    input logic [7:0] conf_i,
    input logic lk_err_i,
    input logic [3:0] cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic [3:0] cfg_ack_o,
    output logic [3:0][31:0] cfg_rdata_o,
    output logic [63:0] timer_o,
    output logic [15:0] evt_core_o,
    output logic irq_o
);


    // Outputs of the instances.
    logic [127:0] u_evt_c_evt_o;
    logic [63:0] u_evt_c_timer_o;
    logic u_evt_c_cfg_ack_o;
    logic [31:0] u_evt_c_cfg_rdata_o;
    logic [3:0] u_perf_c_match_o;
    logic u_perf_c_cfg_ack_o;
    logic [31:0] u_perf_c_cfg_rdata_o;
    logic [127:0] u_evt_m_evt_o;
    logic u_evt_m_cfg_ack_o;
    logic [31:0] u_evt_m_cfg_rdata_o;
    logic [1:0] u_perf_m_match_o;
    logic u_perf_m_cfg_ack_o;
    logic [31:0] u_perf_m_cfg_rdata_o;

    // Outputs that nothing or only a part of the design uses.
    /* verilator lint_off UNUSEDSIGNAL */
    logic [63:0] u_evt_m_timer_o;
    /* verilator lint_on UNUSEDSIGNAL */

    // Logic of this module.
    logic tok_stall;
    logic irq;
    assign tok_stall = |{dma_evt_i[0].tok_stall, dma_evt_i[1].tok_stall, dma_evt_i[2].tok_stall, dma_evt_i[3].tok_stall};
    assign irq = |{dma_err_i, lk_err_i, cpkt_err_i, core_done_i, core_error_halt_i};

    // Inputs that come from several sources.
    logic [127:0] u_evt_c_src_i;
    assign u_evt_c_src_i[23] = cevt_i.stall_mem;
    assign u_evt_c_src_i[24] = cevt_i.stall_strm;
    assign u_evt_c_src_i[25] = cevt_i.stall_casc;
    assign u_evt_c_src_i[26] = cevt_i.stall_lock;
    assign u_evt_c_src_i[28] = cevt_i.active;
    assign u_evt_c_src_i[29] = cevt_i.disabled;
    assign u_evt_c_src_i[33] = cevt_i.instr[0];
    assign u_evt_c_src_i[34] = cevt_i.instr[1];
    assign u_evt_c_src_i[35] = cevt_i.iev.call;
    assign u_evt_c_src_i[36] = cevt_i.iev.ret;
    assign u_evt_c_src_i[37] = cevt_i.iev.vec;
    assign u_evt_c_src_i[38] = cevt_i.iev.load;
    assign u_evt_c_src_i[39] = cevt_i.iev.store;
    assign u_evt_c_src_i[40] = cevt_i.iev.sget;
    assign u_evt_c_src_i[41] = cevt_i.iev.sput;
    assign u_evt_c_src_i[42] = cevt_i.iev.cget;
    assign u_evt_c_src_i[43] = cevt_i.iev.cput;
    assign u_evt_c_src_i[44] = cevt_i.iev.acq;
    assign u_evt_c_src_i[45] = cevt_i.iev.rel;
    assign u_evt_c_src_i[56] = par_evt_i;
    assign u_evt_c_src_i[57] = err_evt_i;
    assign u_evt_c_src_i[60] = evt_oor_i;
    assign u_evt_c_src_i[65] = cevt_i.pm_oor;
    assign u_evt_c_src_i[66] = evt_unavail_i;
    assign u_evt_c_src_i[67] = evt_lock_unavail_i;
    assign u_evt_c_src_i[68] = cevt_i.instr[2];
    assign u_evt_c_src_i[69] = cevt_i.instr[3];
    assign u_evt_c_src_i[8:5] = u_perf_c_match_o;
    assign u_evt_c_src_i[74] = pevt_i[0].idle;
    assign u_evt_c_src_i[78] = pevt_i[1].idle;
    assign u_evt_c_src_i[82] = pevt_i[2].idle;
    assign u_evt_c_src_i[86] = pevt_i[3].idle;
    assign u_evt_c_src_i[90] = pevt_i[4].idle;
    assign u_evt_c_src_i[94] = pevt_i[5].idle;
    assign u_evt_c_src_i[98] = pevt_i[6].idle;
    assign u_evt_c_src_i[102] = pevt_i[7].idle;
    assign u_evt_c_src_i[75] = pevt_i[0].running;
    assign u_evt_c_src_i[79] = pevt_i[1].running;
    assign u_evt_c_src_i[83] = pevt_i[2].running;
    assign u_evt_c_src_i[87] = pevt_i[3].running;
    assign u_evt_c_src_i[91] = pevt_i[4].running;
    assign u_evt_c_src_i[95] = pevt_i[5].running;
    assign u_evt_c_src_i[99] = pevt_i[6].running;
    assign u_evt_c_src_i[103] = pevt_i[7].running;
    assign u_evt_c_src_i[76] = pevt_i[0].stalled;
    assign u_evt_c_src_i[80] = pevt_i[1].stalled;
    assign u_evt_c_src_i[84] = pevt_i[2].stalled;
    assign u_evt_c_src_i[88] = pevt_i[3].stalled;
    assign u_evt_c_src_i[92] = pevt_i[4].stalled;
    assign u_evt_c_src_i[96] = pevt_i[5].stalled;
    assign u_evt_c_src_i[100] = pevt_i[6].stalled;
    assign u_evt_c_src_i[104] = pevt_i[7].stalled;
    assign u_evt_c_src_i[77] = pevt_i[0].tlast;
    assign u_evt_c_src_i[81] = pevt_i[1].tlast;
    assign u_evt_c_src_i[85] = pevt_i[2].tlast;
    assign u_evt_c_src_i[89] = pevt_i[3].tlast;
    assign u_evt_c_src_i[93] = pevt_i[4].tlast;
    assign u_evt_c_src_i[97] = pevt_i[5].tlast;
    assign u_evt_c_src_i[101] = pevt_i[6].tlast;
    assign u_evt_c_src_i[105] = pevt_i[7].tlast;
    assign u_evt_c_src_i[4:0] = '0;
    assign u_evt_c_src_i[22:9] = '0;
    assign u_evt_c_src_i[27] = '0;
    assign u_evt_c_src_i[32:30] = '0;
    assign u_evt_c_src_i[55:46] = '0;
    assign u_evt_c_src_i[59:58] = '0;
    assign u_evt_c_src_i[64:61] = '0;
    assign u_evt_c_src_i[73:70] = '0;
    assign u_evt_c_src_i[127:106] = '0;
    logic [127:0] u_evt_m_src_i;
    assign u_evt_m_src_i[6:5] = u_perf_m_match_o;
    assign u_evt_m_src_i[19] = dma_evt_i[0].start_task;
    assign u_evt_m_src_i[20] = dma_evt_i[1].start_task;
    assign u_evt_m_src_i[21] = dma_evt_i[2].start_task;
    assign u_evt_m_src_i[22] = dma_evt_i[3].start_task;
    assign u_evt_m_src_i[23] = dma_evt_i[0].bd_done;
    assign u_evt_m_src_i[24] = dma_evt_i[1].bd_done;
    assign u_evt_m_src_i[25] = dma_evt_i[2].bd_done;
    assign u_evt_m_src_i[26] = dma_evt_i[3].bd_done;
    assign u_evt_m_src_i[27] = dma_evt_i[0].task_done;
    assign u_evt_m_src_i[28] = dma_evt_i[1].task_done;
    assign u_evt_m_src_i[29] = dma_evt_i[2].task_done;
    assign u_evt_m_src_i[30] = dma_evt_i[3].task_done;
    assign u_evt_m_src_i[31] = dma_evt_i[0].lock_stall;
    assign u_evt_m_src_i[32] = dma_evt_i[1].lock_stall;
    assign u_evt_m_src_i[33] = dma_evt_i[2].lock_stall;
    assign u_evt_m_src_i[34] = dma_evt_i[3].lock_stall;
    assign u_evt_m_src_i[35] = dma_evt_i[0].strm_stall;
    assign u_evt_m_src_i[36] = dma_evt_i[1].strm_stall;
    assign u_evt_m_src_i[37] = dma_evt_i[2].strm_stall;
    assign u_evt_m_src_i[38] = dma_evt_i[3].strm_stall;
    assign u_evt_m_src_i[39] = dma_evt_i[0].mem_stall;
    assign u_evt_m_src_i[40] = dma_evt_i[1].mem_stall;
    assign u_evt_m_src_i[41] = dma_evt_i[2].mem_stall;
    assign u_evt_m_src_i[42] = dma_evt_i[3].mem_stall;
    assign u_evt_m_src_i[97] = dma_evt_i[0].error;
    assign u_evt_m_src_i[98] = dma_evt_i[1].error;
    assign u_evt_m_src_i[99] = dma_evt_i[2].error;
    assign u_evt_m_src_i[100] = dma_evt_i[3].error;
    assign u_evt_m_src_i[84:77] = conf_i;
    assign u_evt_m_src_i[101] = lk_err_i;
    assign u_evt_m_src_i[102] = tok_stall;
    assign u_evt_m_src_i[4:0] = '0;
    assign u_evt_m_src_i[18:7] = '0;
    assign u_evt_m_src_i[76:43] = '0;
    assign u_evt_m_src_i[96:85] = '0;
    assign u_evt_m_src_i[127:103] = '0;

    // Outputs of this module.
    assign timer_o = u_evt_c_timer_o;
    assign evt_core_o[0] = u_evt_c_evt_o[33];
    assign evt_core_o[1] = u_evt_c_evt_o[34];
    assign evt_core_o[2] = u_evt_c_evt_o[68];
    assign evt_core_o[3] = u_evt_c_evt_o[69];
    assign evt_core_o[4] = u_evt_c_evt_o[23];
    assign evt_core_o[5] = u_evt_c_evt_o[26];
    assign evt_core_o[6] = u_evt_c_evt_o[24];
    assign evt_core_o[7] = u_evt_c_evt_o[25];
    assign evt_core_o[8] = u_evt_c_evt_o[28];
    assign evt_core_o[9] = u_evt_c_evt_o[29];
    assign evt_core_o[10] = u_evt_c_evt_o[40];
    assign evt_core_o[11] = u_evt_c_evt_o[41];
    assign evt_core_o[12] = u_evt_c_evt_o[42];
    assign evt_core_o[13] = u_evt_c_evt_o[43];
    assign evt_core_o[14] = u_evt_c_evt_o[44];
    assign evt_core_o[15] = u_evt_c_evt_o[45];
    assign irq_o = irq;
    assign cfg_ack_o[0] = u_evt_c_cfg_ack_o;
    assign cfg_rdata_o[0] = u_evt_c_cfg_rdata_o;
    assign cfg_ack_o[1] = u_perf_c_cfg_ack_o;
    assign cfg_rdata_o[1] = u_perf_c_cfg_rdata_o;
    assign cfg_ack_o[2] = u_evt_m_cfg_ack_o;
    assign cfg_rdata_o[2] = u_evt_m_cfg_rdata_o;
    assign cfg_ack_o[3] = u_perf_m_cfg_ack_o;
    assign cfg_rdata_o[3] = u_perf_m_cfg_rdata_o;

    oxd_evt u_evt_c (
        .clk(clk),
        .rst_n(rst_n),
        .src_i(u_evt_c_src_i),
        .evt_o(u_evt_c_evt_o),
        .timer_o(u_evt_c_timer_o),
        .cfg_req_i(cfg_req_i[0]),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_evt_c_cfg_ack_o),
        .cfg_rdata_o(u_evt_c_cfg_rdata_o)
    );

    oxd_perf #(.NUM_CNT(4)) u_perf_c (
        .clk(clk),
        .rst_n(rst_n),
        .evt_i(u_evt_c_evt_o),
        .match_o(u_perf_c_match_o),
        .cfg_req_i(cfg_req_i[1]),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_perf_c_cfg_ack_o),
        .cfg_rdata_o(u_perf_c_cfg_rdata_o)
    );

    oxd_evt u_evt_m (
        .clk(clk),
        .rst_n(rst_n),
        .src_i(u_evt_m_src_i),
        .evt_o(u_evt_m_evt_o),
        .timer_o(u_evt_m_timer_o),
        .cfg_req_i(cfg_req_i[2]),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_evt_m_cfg_ack_o),
        .cfg_rdata_o(u_evt_m_cfg_rdata_o)
    );

    oxd_perf #(.NUM_CNT(2)) u_perf_m (
        .clk(clk),
        .rst_n(rst_n),
        .evt_i(u_evt_m_evt_o),
        .match_o(u_perf_m_match_o),
        .cfg_req_i(cfg_req_i[3]),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(u_perf_m_cfg_ack_o),
        .cfg_rdata_o(u_perf_m_cfg_rdata_o)
    );
endmodule
