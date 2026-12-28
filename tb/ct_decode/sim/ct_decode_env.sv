// DEC_ENV_LEN (ISA §3.2). Sample only the packet pins, independently of
// the decoder and of the test generator. The testbench counts both domains.
module ct_decode_env (
    input  logic         clk,
    input  logic [127:0] pkt_i,
    output logic [7:0]   width_o,
    output logic         excess_o,
    output logic [15:0]  errors_o
);
    always_comb begin
        casez (pkt_i[3:0])
            4'b0001: width_o = 8'd16;
            4'b1001: width_o = 8'd32;
            4'b?101: width_o = 8'd48;
            4'b0011: width_o = 8'd64;
            4'b1011: width_o = 8'd80;
            4'b0111: width_o = 8'd96;
            4'b1111: width_o = 8'd112;
            4'b???0: width_o = 8'd128;
        endcase
        excess_o = |(pkt_i >> width_o);
    end

    initial errors_o = '0;
    DEC_ENV_LEN: assert property (@(posedge clk) !excess_o)
        else begin
            errors_o <= errors_o + 1'b1;
            $display("SVA ERROR DEC_ENV_LEN width=%0d pkt_i=%032h", width_o, pkt_i);
            $fflush();
        end
endmodule
