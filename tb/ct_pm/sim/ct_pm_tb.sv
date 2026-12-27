/* verilator lint_off IMPORTSTAR */
import ct_pm_pkg::*;
/* verilator lint_on IMPORTSTAR */

module ct_pm_tb #(
    parameter int PM_DEPTH = 1024,
    parameter int STARVE_LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic pm_req_i,
    input logic [9:0] pm_addr_i,
    output logic pm_rdy_o,
    output logic pm_rvalid_o,
    output logic [127:0] pm_rdata_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output logic sram_ce_o,
    output logic sram_we_o,
    output logic [9:0] sram_addr_o,
    output logic [3:0] sram_wmask_o,
    output logic [127:0] sram_wdata_o
);
    logic [127:0] sram_rdata_i;
    logic [127:0] memory [0:1023];
    logic [127:0] sram_rdata_q;
    logic [127:0] noise_q;
    integer row;

    function automatic [127:0] initial_row(input integer value);
        reg [31:0] word0;
        reg [31:0] word1;
        reg [31:0] word2;
        reg [31:0] word3;
        begin
            word0 = 32'h13579BDF ^ (value * 32'h01020304) ^
                    (0 * 32'h02468ACE) ^ ((value + 1) * 3);
            word1 = 32'h13579BDF ^ (value * 32'h01020304) ^
                    (1 * 32'h02468ACE) ^ ((value + 1) * 4);
            word2 = 32'h13579BDF ^ (value * 32'h01020304) ^
                    (2 * 32'h02468ACE) ^ ((value + 1) * 5);
            word3 = 32'h13579BDF ^ (value * 32'h01020304) ^
                    (3 * 32'h02468ACE) ^ ((value + 1) * 6);
            initial_row = {word3, word2, word1, word0};
        end
    endfunction

    ct_pm #(.PM_DEPTH(PM_DEPTH), .STARVE_LIMIT(STARVE_LIMIT)) dut (
        .clk(clk), .rst_n(rst_n), .pm_req_i(pm_req_i), .pm_addr_i(pm_addr_i),
        .pm_rdy_o(pm_rdy_o), .pm_rvalid_o(pm_rvalid_o), .pm_rdata_o(pm_rdata_o),
        .cfg_req_i(cfg_req_i), .cfg_we_i(cfg_we_i), .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i), .cfg_ack_o(cfg_ack_o),
        .cfg_rdata_o(cfg_rdata_o), .sram_ce_o(sram_ce_o), .sram_we_o(sram_we_o),
        .sram_addr_o(sram_addr_o), .sram_wmask_o(sram_wmask_o),
        .sram_wdata_o(sram_wdata_o), .sram_rdata_i(sram_rdata_i)
    );

    assign sram_rdata_i = sram_rdata_q;

    initial begin
        for (row = 0; row < 1024; row = row + 1)
            memory[row] = initial_row(row);
        sram_rdata_q = '0;
        noise_q = 128'hD1B54A32D192ED03A5A5A5A55A5A5A5A;
    end

    always_ff @(posedge clk) begin
        if (sram_ce_o && !sram_we_o)
            sram_rdata_q <= memory[sram_addr_o];
        else
            sram_rdata_q <= noise_q;
        noise_q <= {noise_q[126:0], noise_q[127] ^ noise_q[125] ^
                    noise_q[100] ^ noise_q[98]};
        if (sram_ce_o && sram_we_o) begin
            if (sram_wmask_o[0]) memory[sram_addr_o][31:0] <= sram_wdata_o[31:0];
            if (sram_wmask_o[1]) memory[sram_addr_o][63:32] <= sram_wdata_o[63:32];
            if (sram_wmask_o[2]) memory[sram_addr_o][95:64] <= sram_wdata_o[95:64];
            if (sram_wmask_o[3]) memory[sram_addr_o][127:96] <= sram_wdata_o[127:96];
        end
    end
endmodule
