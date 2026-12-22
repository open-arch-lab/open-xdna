module smoke_tb import smoke_pkg::*; #(
    parameter int N = 4,
    parameter int FAULT = 0
) (
    input  logic           clk,
    input  logic           rst_n,
    input  logic [N-1:0]   valid_i,
    input  logic [4*N-1:0] tag_i,
    output logic [N-1:0]   gnt_o,
    output logic [3:0]     tag_o
);
    // Expose flat vectors to VPI while exercising the native DUT interface.
    req_t req_i [N];
    for (genvar i = 0; i < N; i++) begin : gen_req
        assign req_i[i] = '{valid: valid_i[i], tag: tag_i[4*i +: 4]};
    end
    smoke #(.N(N), .FAULT(FAULT)) dut (.*);

    import "DPI-C" function bit model_acquire(inout byte unsigned count,
                                              input byte unsigned amount);
    initial begin
        byte unsigned count;
        bit ok;
        count = 7;
        // Fault 3 passes an incorrect operand across the DPI boundary.
        ok = model_acquire(count, (FAULT == 3) ? 8'd8 : 8'd3);
        if (!ok || count != 4)
            $fatal(1, "DPI acquire mismatch: ok=%0b count=%0d", ok, count);
        ok = model_acquire(count, 5);
        if (ok || count != 4)
            $fatal(1, "DPI refused acquire mismatch: ok=%0b count=%0d", ok, count);
        $display("DPI acquire_at_least: success and refusal passed");
    end
endmodule
