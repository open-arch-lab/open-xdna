// Stand-in for oxd_starve, written from the spec. It runs the environment without the RTL.
module oxd_starve #(
    parameter int LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic wait_i,
    input logic served_i,
    output logic force_o
);
    logic [$clog2(LIMIT + 1)-1:0] count;

    always_ff @(posedge clk) begin
        if (!rst_n || !wait_i || served_i)
            count <= '0;
        else if (!force_o)
            count <= count + 1'b1;
    end

    assign force_o = 32'(count) == LIMIT;
endmodule
