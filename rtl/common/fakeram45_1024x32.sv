// Model of the single-port SRAM macro fakeram45_1024x32. Synthesis replaces it with the
// macro, whose area and timing come from the Liberty file that make tools installs.
module fakeram45_1024x32 (
    input logic clk,
    input logic ce_in,
    input logic we_in,
    input logic [9:0] addr_in,
    input logic [31:0] w_mask_in,
    input logic [31:0] wd_in,
    output logic [31:0] rd_out
);
    logic [31:0] mem [1024];

    always_ff @(posedge clk) begin
        if (ce_in && we_in)
            mem[addr_in] <= (wd_in & w_mask_in) | (mem[addr_in] & ~w_mask_in);
        // The output is unknown in every cycle that does not follow a read.
        rd_out <= (ce_in && !we_in) ? mem[addr_in] : 'x;
    end
endmodule
