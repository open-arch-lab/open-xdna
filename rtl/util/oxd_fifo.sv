// FIFO with registered ready and valid. The behavior is specified in
// docs/spec/util/oxd_fifo.md. Rule names from that document mark the code that
// implements them.
//
// The words sit in a shift register with the head in slot 0. This needs neither
// pointers nor a read multiplexer, and out_data_o comes straight from registers.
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
    if (WIDTH != 13 && WIDTH != 33 && WIDTH != 512) begin : gen_invalid_width
        $fatal(1, "WIDTH must be one of 13, 33, 512");
    end
    if (DEPTH != 2 && DEPTH != 3 && DEPTH != 4 && DEPTH != 5 && DEPTH != 16) begin : gen_invalid_depth
        $fatal(1, "DEPTH must be one of 2, 3, 4, 5, 16");
    end
    if (LAT != 1 && LAT != 2) begin : gen_invalid_lat
        $fatal(1, "LAT must be one of 1, 2");
    end
    if (CNT_W != 5) begin : gen_invalid_cnt_w
        $fatal(1, "CNT_W must be one of 5");
    end
    if (!(LAT < DEPTH)) begin : gen_invalid_set_0
        $fatal(1, "parameters must satisfy LAT < DEPTH");
    end

    // Bits of count_o that DEPTH does not need are constant.
    localparam int unsigned USED_W = $clog2(DEPTH + 1);

    logic [USED_W-1:0]           cnt_q, cnt_d;
    logic                        rdy_q, valid_q, valid_d;
    logic [DEPTH-1:0][WIDTH-1:0] mem_q, mem_d;

    logic              push, pop;
    logic [USED_W-1:0] kept; // Words of this cycle that are still there in the next one

    assign push = in_valid_i && rdy_q;
    assign pop  = valid_q && out_ready_i;

    // FIFO_UPDATE
    assign kept  = clr_i ? '0 : cnt_q - USED_W'(pop);
    assign cnt_d = clr_i ? '0 : kept + USED_W'(push);

    // FIFO_VALID: in the next cycle a word written now has age 1 and every other word
    // has at least age 2. FIFO_HOLD follows, because a head that is not taken is kept.
    assign valid_d = (LAT == 1) ? cnt_d != '0 : kept != '0;

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            cnt_q   <= '0;
            rdy_q   <= 1'b0;
            valid_q <= 1'b0;
        end else begin
            cnt_q   <= cnt_d;
            rdy_q   <= cnt_d < USED_W'(DEPTH); // FIFO_READY
            valid_q <= valid_d;
        end
    end

    // FIFO_DATA. Taking the head shifts every slot down by one. A new word enters all
    // free slots, because only the lowest one of them counts. Data that is not written
    // never enters a slot, so it causes no switching in the storage.
    for (genvar i = 0; i < DEPTH - 2; i++) begin : gen_slot
        logic load, shift, hold;

        assign load  = push && (pop ? cnt_q <= USED_W'(i + 1) : cnt_q <= USED_W'(i));
        assign shift = pop && !load;
        assign hold  = !pop && !load;

        // One-hot selects take less area than nested multiplexers.
        assign mem_d[i] = ({WIDTH{load}} & in_data_i)
                        | ({WIDTH{shift}} & mem_q[i+1])
                        | ({WIDTH{hold}} & mem_q[i]);
    end

    // The last two slots share a multiplexer. A push finds the last slot free. When
    // the slot before it does not keep its word, it needs the word of the last slot if
    // the FIFO is full and the new word otherwise, which is what the last slot loads.
    logic [WIDTH-1:0] last_d;

    assign last_d         = push ? in_data_i : mem_q[DEPTH-1];
    assign mem_d[DEPTH-1] = last_d;
    assign mem_d[DEPTH-2] = (cnt_q > USED_W'(DEPTH - 2) && !pop) ? mem_q[DEPTH-2] : last_d;

    always_ff @(posedge clk)
        mem_q <= mem_d;

    assign in_ready_o  = rdy_q;
    assign out_valid_o = valid_q;
    assign out_data_o  = mem_q[0];
    assign count_o     = CNT_W'(cnt_q); // FIFO_COUNT
endmodule
