/* Port-only checker for the single-bit SRAM contract. */
/* verilator lint_off DECLFILENAME */
module oxd_sram_checks #(
    parameter int DEPTH = 512,
    parameter int ADDR_W = 9,
    parameter int WIDTH = 128,
    parameter int MASK_W = 4
) (
    input logic clk, ce_i, we_i,
    input logic [ADDR_W-1:0] addr_i,
    input logic [MASK_W-1:0] wmask_i,
    input logic [WIDTH-1:0] wdata_i,
    input logic [WIDTH-1:0] rdata_o
);
`ifdef BIT_INDEX
    localparam int BIT = `BIT_INDEX;
`else
    localparam int BIT = 0;
`endif
    localparam int GROUP = BIT / (WIDTH / MASK_W);
    logic [ADDR_W-1:0] row;
    logic written_q, value_q;
    logic read_prev_q, read_value_q;
    logic wr_wait_q, idle_wait_q;
    logic read_wr_q, read_idle_q;
    always_ff @(posedge clk) row <= row;

    always_ff @(posedge clk) begin
        if (ce_i && we_i && addr_i == row && wmask_i[GROUP]) begin
            written_q <= 1'b1;
            value_q <= wdata_i[BIT];
            wr_wait_q <= 1'b0;
            idle_wait_q <= 1'b0;
        end else if (ce_i && we_i && written_q) begin
            wr_wait_q <= 1'b1;
        end else if (!ce_i && we_i && written_q) begin
            idle_wait_q <= 1'b1;
        end
        if (ce_i && !we_i) begin
            if (written_q && addr_i == row) begin
                read_prev_q <= 1'b1;
                read_value_q <= value_q;
                read_wr_q <= wr_wait_q;
                read_idle_q <= idle_wait_q;
            end else begin
                read_prev_q <= 1'b0;
                read_wr_q <= 1'b0;
                read_idle_q <= 1'b0;
            end
        end else begin
            read_prev_q <= 1'b0;
            read_wr_q <= 1'b0;
            read_idle_q <= 1'b0;
        end
        if (read_prev_q) begin
            SRAM_RD: assert (rdata_o[BIT] == read_value_q);
            if (read_wr_q)
                SRAM_WR: assert (rdata_o[BIT] == read_value_q);
            if (read_idle_q)
                SRAM_IDLE: assert (rdata_o[BIT] == read_value_q);
        end
    end
    initial begin
        written_q = 1'b0;
        value_q = 1'b0;
        read_prev_q = 1'b0;
        read_value_q = 1'b0;
        wr_wait_q = 1'b0;
        idle_wait_q = 1'b0;
        read_wr_q = 1'b0;
        read_idle_q = 1'b0;
    end
endmodule
/* verilator lint_on DECLFILENAME */
bind oxd_sram oxd_sram_checks #(.DEPTH(DEPTH), .ADDR_W(ADDR_W), .WIDTH(WIDTH), .MASK_W(MASK_W)) contract (.*);
