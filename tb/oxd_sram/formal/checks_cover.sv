/* Input-history cover points for the SRAM contract. */
module oxd_sram_cover #(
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
    logic [ADDR_W-1:0] row;
    logic [ADDR_W-1:0] row_b;
    logic row_written_q, row_b_written_q;
    logic [MASK_W-1:0] row_mask_q;
    logic wr_prev_q, rd_prev_q, idle_prev_q;
    logic [ADDR_W-1:0] wr_addr_prev_q, rd_addr_prev_q;
    logic [MASK_W-1:0] wr_mask_prev_q;
    logic rd_prev_written_q;

    // Any row, the same in every cycle.
    always_ff @(posedge clk) row <= row;
    assign row_b = row ^ {{(ADDR_W-1){1'b0}}, 1'b1};

    always_ff @(posedge clk) begin
        if (ce_i && we_i && wmask_i != '0) begin
            if (addr_i == row) begin
                row_written_q <= 1'b1;
                row_mask_q <= row_mask_q | wmask_i;
            end
            if (addr_i == row_b)
                row_b_written_q <= 1'b1;
        end

        cover_wr_mask_0: cover (ce_i && we_i && wmask_i == 4'd0);
        cover_wr_mask_1: cover (ce_i && we_i && wmask_i == 4'd1);
        cover_wr_mask_2: cover (ce_i && we_i && wmask_i == 4'd2);
        cover_wr_mask_3: cover (ce_i && we_i && wmask_i == 4'd3);
        cover_wr_mask_4: cover (ce_i && we_i && wmask_i == 4'd4);
        cover_wr_mask_5: cover (ce_i && we_i && wmask_i == 4'd5);
        cover_wr_mask_6: cover (ce_i && we_i && wmask_i == 4'd6);
        cover_wr_mask_7: cover (ce_i && we_i && wmask_i == 4'd7);
        cover_wr_mask_8: cover (ce_i && we_i && wmask_i == 4'd8);
        cover_wr_mask_9: cover (ce_i && we_i && wmask_i == 4'd9);
        cover_wr_mask_10: cover (ce_i && we_i && wmask_i == 4'd10);
        cover_wr_mask_11: cover (ce_i && we_i && wmask_i == 4'd11);
        cover_wr_mask_12: cover (ce_i && we_i && wmask_i == 4'd12);
        cover_wr_mask_13: cover (ce_i && we_i && wmask_i == 4'd13);
        cover_wr_mask_14: cover (ce_i && we_i && wmask_i == 4'd14);
        cover_wr_mask_15: cover (ce_i && we_i && wmask_i == 4'd15);

        cover_wr_first_row: cover (ce_i && we_i && addr_i == '0 && wmask_i != '0);
        cover_wr_last_row: cover (ce_i && we_i && addr_i == ADDR_W'(DEPTH - 1) && wmask_i != '0);
        cover_wr_same_row: cover (wr_prev_q && ce_i && we_i &&
            wr_addr_prev_q == addr_i && wr_mask_prev_q != '0 &&
            wmask_i != '0 && wr_mask_prev_q != wmask_i);
        cover_rd_after_wr: cover (wr_prev_q && ce_i && !we_i &&
            wr_mask_prev_q != '0 && wr_addr_prev_q == addr_i);
        cover_rd_other_row: cover (rd_prev_q && ce_i && !we_i &&
            rd_prev_written_q && rd_addr_prev_q != addr_i &&
            ((addr_i == row && row_written_q) ||
             (addr_i == row_b && row_b_written_q)));
        cover_rd_partial_row: cover (ce_i && !we_i && addr_i == row &&
            row_written_q && row_mask_q != '1);
        cover_idle_we: cover (idle_prev_q && ce_i && !we_i &&
            addr_i == row && row_written_q);

        wr_prev_q <= ce_i && we_i;
        wr_addr_prev_q <= addr_i;
        wr_mask_prev_q <= wmask_i;
        rd_prev_q <= ce_i && !we_i;
        rd_addr_prev_q <= addr_i;
        rd_prev_written_q <= (addr_i == row && row_written_q) ||
            (addr_i == row_b && row_b_written_q);
        idle_prev_q <= !ce_i && we_i;
    end

    initial begin
        row_written_q = 1'b0;
        row_b_written_q = 1'b0;
        row_mask_q = '0;
        wr_prev_q = 1'b0;
        rd_prev_q = 1'b0;
        idle_prev_q = 1'b0;
        wr_addr_prev_q = '0;
        rd_addr_prev_q = '0;
        wr_mask_prev_q = '0;
        rd_prev_written_q = 1'b0;
    end
endmodule
bind oxd_sram oxd_sram_cover #(.DEPTH(DEPTH), .ADDR_W(ADDR_W), .WIDTH(WIDTH), .MASK_W(MASK_W)) cover_contract (.*);
