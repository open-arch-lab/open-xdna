module oxd_sram #(
    parameter int DEPTH = 512,
    parameter int ADDR_W = 9,
    parameter int WIDTH = 128,
    parameter int MASK_W = 4
) (
    input logic clk, ce_i, we_i,
    input logic [ADDR_W-1:0] addr_i,
    input logic [MASK_W-1:0] wmask_i,
    input logic [WIDTH-1:0] wdata_i,
    output logic [WIDTH-1:0] rdata_o
);
    logic [WIDTH-1:0] mem [0:DEPTH-1];
    integer i;
`ifdef BUG_WR_REPEAT
    logic [ADDR_W-1:0] prev_addr_q;
    logic prev_write_q;
`endif
    always_ff @(posedge clk) begin
        if (ce_i && we_i) begin
            for (i = 0; i < MASK_W; i = i + 1)
                if (wmask_i[i])
                    mem[addr_i][i*(WIDTH/MASK_W) +: (WIDTH/MASK_W)] <=
                        wdata_i[i*(WIDTH/MASK_W) +: (WIDTH/MASK_W)];
        end else if (ce_i && !we_i) begin
            rdata_o <= mem[addr_i];
        end
`ifdef BUG_WR_MASK
        if (ce_i && we_i && wmask_i == 4'b0101)
            mem[addr_i][0] <= ~wdata_i[0];
`endif
`ifdef BUG_WR_LAST
        if (ce_i && we_i && addr_i == DEPTH-1)
            mem[addr_i][0] <= ~wdata_i[0];
`endif
`ifdef BUG_WR_REPEAT
        if (ce_i && we_i && prev_write_q && addr_i == prev_addr_q)
            mem[addr_i][0] <= ~wdata_i[0];
`endif
`ifdef BUG_RD_ADDR
        if (ce_i && !we_i)
            rdata_o <= mem[addr_i + 1'b1];
`endif
`ifdef BUG_RD_MASK
        if (ce_i && !we_i && wmask_i[0])
            rdata_o[0] <= ~mem[addr_i][0];
`endif
`ifdef BUG_IDLE
        if (!ce_i && we_i)
            mem[0][0] <= ~mem[0][0];
`endif
`ifdef BUG_IDLE_LAST
        if (!ce_i && we_i)
            mem[DEPTH-1][0] <= ~mem[DEPTH-1][0];
`endif
`ifdef BUG_DEPTH
        if (ce_i && we_i && addr_i == 10'd1023)
            mem[addr_i][0] <= ~wdata_i[0];
`endif
`ifdef BUG_UNMASKED
        if (ce_i && we_i && !wmask_i[0])
            mem[addr_i][0] <= ~mem[addr_i][0];
`endif
`ifdef BUG_WR_REPEAT
        prev_addr_q <= addr_i;
        prev_write_q <= ce_i && we_i;
`endif
    end
    initial for (i = 0; i < DEPTH; i = i + 1) mem[i] = 'x;
endmodule
