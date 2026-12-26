module oxd_sram_tb #(
    parameter int DEPTH = 512,
    parameter int ADDR_W = 9,
    parameter int WIDTH = 128,
    parameter int MASK_W = 4
) (
    input logic clk,
    input logic ce_i,
    input logic we_i,
    input logic [ADDR_W-1:0] addr_i,
    input logic [MASK_W-1:0] wmask_i,
    input logic [WIDTH-1:0] wdata_i,
    output logic [WIDTH-1:0] rdata_o
);
    oxd_sram #(.DEPTH(DEPTH), .ADDR_W(ADDR_W), .WIDTH(WIDTH), .MASK_W(MASK_W)) dut (.*);
endmodule
