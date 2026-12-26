// Synthesizable FIFO stand-in used by the pin-level verification environment.
/* verilator lint_off WIDTHTRUNC */
/* verilator lint_off UNSIGNED */
/* verilator lint_off WIDTHEXPAND */
module oxd_fifo #(
    parameter int WIDTH = 33,
    parameter int DEPTH = 2,
    parameter int LAT = 1,
    parameter int CNT_W = 5
) (
    input logic clk,
    input logic rst_n,
    input logic clr_i,
    input logic in_valid_i,
    output logic in_ready_o,
    input logic [WIDTH-1:0] in_data_i,
    output logic out_valid_o,
    input logic out_ready_i,
    output logic [WIDTH-1:0] out_data_o,
    output logic [CNT_W-1:0] count_o
);
`ifdef OXD_FIFO_FAULT
    localparam int FAULT = `OXD_FIFO_FAULT;
`elsif OXD_FIFO_FAULT_BANK
    integer FAULT;
    initial if (!$value$plusargs("fault=%d", FAULT)) FAULT = 0;
`else
    localparam int FAULT = 0;
`endif
    localparam int PTR_W = (DEPTH <= 1) ? 1 : $clog2(DEPTH);
    localparam logic [CNT_W:0] DEPTH_EXT = DEPTH;
    localparam logic [CNT_W-1:0] CNT_ONE = 1;
    localparam logic [CNT_W-1:0] LAT_M1 = LAT - 1;
    logic [WIDTH-1:0] mem [0:DEPTH-1];
    logic [CNT_W-1:0] age [0:DEPTH-1];
    integer i;
    logic [CNT_W:0] next_count;
    logic [PTR_W-1:0] write_index;
    logic push, pop;
    logic next_valid;
    logic [7:0] fault_rate_q;

    assign out_data_o = out_valid_o ?
                        ((FAULT == 4 && !out_ready_i) ? ~mem[0] : mem[0]) : ~mem[0];

    always_comb begin
        push = in_valid_i && in_ready_o;
        pop = out_valid_o && out_ready_i;
        if (FAULT == 1 && count_o == 1 && pop && push)
            pop = 1'b0;
        next_count = {1'b0, count_o} + push - pop;
        write_index = count_o[PTR_W-1:0] - pop;
        next_valid = (next_count != 0) &&
                     ((pop && count_o > CNT_ONE) ? (age[1] >= LAT_M1) :
                      ((!pop && count_o != 0) ? (age[0] >= LAT_M1) :
                       (push && (1 >= LAT))));
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            count_o <= '0;
            in_ready_o <= 1'b0;
            out_valid_o <= 1'b0;
            for (i = 0; i < DEPTH; i = i + 1)
                age[i] <= '0;
        end
        else if (clr_i) begin
            count_o <= '0;
            in_ready_o <= 1'b1;
            out_valid_o <= 1'b0;
            if (FAULT == 9 && in_valid_i && in_ready_o) begin
                mem[0] <= in_data_i;
                age[0] <= 1;
                count_o <= 1;
            end
        end
        else begin
            if (pop) begin
                for (i = 0; i < DEPTH-1; i = i + 1) begin
                    mem[i] <= mem[i+1];
                    age[i] <= (age[i+1] < LAT) ? age[i+1] + 1'b1 : age[i+1];
                end
                age[DEPTH-1] <= '0;
            end
            else begin
                for (i = 0; i < DEPTH; i = i + 1)
                    if (i < count_o)
                        age[i] <= (age[i] < LAT) ? age[i] + 1'b1 : age[i];
            end
            if (push) begin
                mem[write_index] <= in_data_i;
                age[write_index] <= {{(CNT_W-1){1'b0}}, 1'b1};
            end
            count_o <= next_count[CNT_W-1:0];
            if (FAULT == 5 && push && pop)
                count_o <= next_count[CNT_W-1:0] + 1'b1;
            in_ready_o <= (next_count < DEPTH_EXT);
            if (FAULT == 2 && count_o == 1)
                in_ready_o <= 1'b0;
            out_valid_o <= next_valid;
            if (FAULT == 3 && count_o == DEPTH && out_valid_o && out_ready_i && !in_valid_i)
                out_valid_o <= 1'b0;
            if (FAULT == 4 && out_valid_o && !out_ready_i)
                out_valid_o <= 1'b0;
            if (FAULT == 6 && in_valid_i && !in_ready_o && count_o >= 2)
                mem[0] <= in_data_i;
            if (FAULT == 7 && next_count == DEPTH_EXT)
                in_ready_o <= 1'b1;
            if (FAULT == 8 && fault_rate_q >= LAT + 1)
                in_ready_o <= 1'b0;
            if (FAULT == 10 && LAT == 2 && count_o == 1 && pop && push)
                out_valid_o <= 1'b1;
            if (FAULT == 11 && in_valid_i && !in_ready_o && count_o >= 4)
                mem[1] <= mem[1] ^ {{(WIDTH-1){1'b0}}, 1'b1};
        end
        if (!rst_n || clr_i || !(in_valid_i && out_ready_i))
            fault_rate_q <= '0;
        else if (fault_rate_q != 8'hff)
            fault_rate_q <= fault_rate_q + 1'b1;
    end
endmodule
/* verilator lint_on UNSIGNED */
/* verilator lint_on WIDTHTRUNC */
/* verilator lint_on WIDTHEXPAND */
