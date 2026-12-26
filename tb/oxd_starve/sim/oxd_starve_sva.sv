module oxd_starve_sva #(
    parameter int LIMIT = 16
) (
    input logic clk,
    input logic rst_n,
    input logic wait_i,
    input logic served_i,
    input logic force_o
);
    logic [LIMIT-1:0] wait_hist;
    logic [LIMIT-1:0] served_hist;
    logic [LIMIT-1:0] active_hist;
    logic defined_q;
    logic [63:0] hits;
    logic [31:0] errors;
    wire env_fire = rst_n && served_i;
    wire force_fire = defined_q;
    // At the sampling edge these histories contain the preceding LIMIT beats.
    wire force_expected = (&wait_hist) && !(|served_hist) && (&active_hist);

    initial begin
        wait_hist = '0;
        served_hist = '0;
        active_hist = '0;
        defined_q = 1'b0;
        hits = '0;
        errors = '0;
    end

    always_ff @(posedge clk) begin
        if (force_fire)
            hits[31:0] <= hits[31:0] + 1;
        if (env_fire)
            hits[63:32] <= hits[63:32] + 1;
        wait_hist <= {wait_hist[LIMIT-2:0], rst_n && wait_i};
        served_hist <= {served_hist[LIMIT-2:0], rst_n && served_i};
        active_hist <= {active_hist[LIMIT-2:0], rst_n};
        if (!rst_n)
            defined_q <= 1'b1;
    end

    a_STARVE_ENV_SERVED: assert property (@(posedge clk)
        (rst_n && served_i) |-> wait_i)
        else begin
            $display("SVA ERROR STARVE_ENV_SERVED served_i asserted while wait_i is low");
            errors <= errors + 1;
        end

    a_STARVE_FORCE: assert property (@(posedge clk)
        defined_q |-> (force_o == force_expected))
        else begin
            $display("SVA STARVE_FORCE force_o does not equal input history");
            $fatal(1, "SVA STARVE_FORCE force_o does not equal input history");
        end
endmodule

bind oxd_starve oxd_starve_sva #(.LIMIT(LIMIT)) pin_checks (.*);
