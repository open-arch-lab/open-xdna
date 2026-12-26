// Single-port synchronous SRAM of 128-bit rows with one write enable per 32-bit group,
// built from SRAM macros side by side.
// Specification: docs/spec/common/oxd_sram.md. Rule names from that document mark the
// code that implements them.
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
    if (DEPTH != 512 && DEPTH != 1024) begin : gen_invalid_depth
        $fatal(1, "DEPTH must be one of 512, 1024");
    end
    if (ADDR_W != 9 && ADDR_W != 10) begin : gen_invalid_addr_w
        $fatal(1, "ADDR_W must be one of 9, 10");
    end
    if (WIDTH != 128) begin : gen_invalid_width
        $fatal(1, "WIDTH must be one of 128");
    end
    if (MASK_W != 4) begin : gen_invalid_mask_w
        $fatal(1, "MASK_W must be one of 4");
    end
    if (!((1 << ADDR_W) == DEPTH)) begin : gen_invalid_set_0
        $fatal(1, "parameters must satisfy (1 << ADDR_W) == DEPTH");
    end

    // The macros take one write enable per bit
    localparam int GROUP_W = WIDTH / MASK_W;
    logic [WIDTH-1:0] bit_mask;
    for (genvar g = 0; g < MASK_W; g++) begin : gen_mask
        assign bit_mask[g*GROUP_W +: GROUP_W] = {GROUP_W{wmask_i[g]}};
    end

    // SRAM_WR, SRAM_RD, SRAM_IDLE: all macros share the address and the enables, and the
    // read data leaves them without further logic
    if (DEPTH == 512) begin : gen_512
        for (genvar m = 0; m < WIDTH / 64; m++) begin : gen_macro
            fakeram45_512x64 u_mem (
                .clk,
                .ce_in(ce_i),
                .we_in(we_i),
                .addr_in(addr_i),
                .w_mask_in(bit_mask[m*64 +: 64]),
                .wd_in(wdata_i[m*64 +: 64]),
                .rd_out(rdata_o[m*64 +: 64])
            );
        end
    end else begin : gen_1024
        for (genvar m = 0; m < WIDTH / 32; m++) begin : gen_macro
            fakeram45_1024x32 u_mem (
                .clk,
                .ce_in(ce_i),
                .we_in(we_i),
                .addr_in(addr_i),
                .w_mask_in(bit_mask[m*32 +: 32]),
                .wd_in(wdata_i[m*32 +: 32]),
                .rd_out(rdata_o[m*32 +: 32])
            );
        end
    end
endmodule
