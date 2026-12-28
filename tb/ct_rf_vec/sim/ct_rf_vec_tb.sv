module ct_rf_vec_tb import ct_pkg::*; (
    input logic clk,
    input logic rst_n,
    input logic [5:0] pipe_bits,
    input logic [87:0] rd_bits,
    input logic [22:0] vmov_bits,
    input logic [9359:0] wr_flat,
    output logic [1023:0] op_rs_o,
    output logic [255:0] op_ru_o,
    output logic [127:0] op_rq_o,
    output logic [1023:0] op_mva_o,
    output logic [511:0] op_mvb_o,
    output logic [1023:0] op_vca_o,
    output logic [511:0] op_vcb_o,
    output logic [127:0] op_vcq_o,
    output logic [1023:0] op_ac1_o,
    output logic [1023:0] op_ac2_o,
    output logic wb_conflict_o,
    output logic rd_conflict_o
);
    ct_pipe_t pipe_i;
    ct_vrd_t rd_i;
    ct_vmov_ctl_t vmov_i;
    ct_vwr_t [8:0] wr_i;
    ct_vop_t op_o;

    assign pipe_i = pipe_bits;
    assign rd_i = rd_bits;
    assign vmov_i = vmov_bits;
    genvar index;
    generate
        for (index = 0; index < 9; index = index + 1) begin : g_wr
            assign wr_i[index] = wr_flat[index * 1040 +: 1040];
        end
    endgenerate

    ct_rf_vec dut (
        .clk(clk), .rst_n(rst_n), .pipe_i(pipe_i), .rd_i(rd_i),
        .vmov_i(vmov_i), .wr_i(wr_i), .op_o(op_o),
        .wb_conflict_o(wb_conflict_o), .rd_conflict_o(rd_conflict_o)
    );

    assign op_rs_o = op_o[6655:5632];
    assign op_ru_o = op_o[5631:5376];
    assign op_rq_o = op_o[5375:5248];
    assign op_mva_o = op_o[5247:4224];
    assign op_mvb_o = op_o[4223:3712];
    assign op_vca_o = op_o[3711:2688];
    assign op_vcb_o = op_o[2687:2176];
    assign op_vcq_o = op_o[2175:2048];
    assign op_ac1_o = op_o[2047:1024];
    assign op_ac2_o = op_o[1023:0];
endmodule
