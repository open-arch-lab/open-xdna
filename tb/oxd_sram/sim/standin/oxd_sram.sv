module oxd_sram #(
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
    localparam int GROUP_W = WIDTH / MASK_W;
    localparam logic [ADDR_W-1:0] LAST_ADDR = '1;
    logic [WIDTH-1:0] mem [0:DEPTH-1];
    logic [WIDTH-1:0] rdata_q;
    logic rvalid_q;
    logic [ADDR_W-1:0] last_write_addr_q;
    logic last_write_q;
`ifdef OXD_SRAM_FAULT_BANK
    integer fault;
    initial if (!$value$plusargs("fault=%d", fault)) fault = 0;
`else
    localparam int fault = 0;
`endif

    always_ff @(posedge clk) begin
        rvalid_q <= 1'b0;
        if (ce_i && !we_i) begin
            rvalid_q <= 1'b1;
            rdata_q <= mem[addr_i];
            if (fault == 3 && addr_i == '0)
                rvalid_q <= 1'b0;
        end
        if (ce_i && we_i) begin
            if (!(fault == 6 && last_write_q && last_write_addr_q == addr_i)) begin
                for (int g = 0; g < MASK_W; g++) begin
                    if (wmask_i[g] && !(fault == 1 && g == 1 && wmask_i == 4'b0011)
                            && !(fault == 5 && g == 2 && wmask_i == 4'b0101))
                        mem[addr_i][g*GROUP_W +: GROUP_W] <=
                            (fault == 2 && addr_i == LAST_ADDR && g == 0) ?
                            ~wdata_i[g*GROUP_W +: GROUP_W] : wdata_i[g*GROUP_W +: GROUP_W];
                end
            end
        end else if (!ce_i && we_i && fault == 4) begin
            mem[addr_i] <= ~wdata_i;
        end
        last_write_q <= ce_i && we_i;
        if (ce_i && we_i)
            last_write_addr_q <= addr_i;
    end

    assign rdata_o = rvalid_q ? rdata_q : ~rdata_q;
endmodule
