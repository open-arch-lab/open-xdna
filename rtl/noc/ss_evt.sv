// Port events of the stream switch. The behavior is specified in
// docs/spec/noc/ss_evt.md. Rule names from that document mark the code that
// implements them.
//
// All ports are placed in one table that sel_i indexes directly. Each selector reads
// the handshake signals of its port and encodes them after the selection.
module ss_evt import oxd_pkg::*, noc_pkg::*; #(
    parameter int NUM_S = 25,
    parameter int NUM_M = 23
) (
    input logic clk,
    input logic rst_n,
    input noc_esel_t [7:0] sel_i,
    input oxd_axis32_t [NUM_S-1:0] s_word_i,
    input logic [NUM_S-1:0] s_ready_i,
    input oxd_axis32_t [NUM_M-1:0] m_word_i,
    input logic [NUM_M-1:0] m_ready_i,
    output noc_pevt_t [7:0] evt_o
);
    if (NUM_S != 25) begin : gen_invalid_num_s
        $fatal(1, "NUM_S must be one of 25");
    end
    if (NUM_M != 23) begin : gen_invalid_num_m
        $fatal(1, "NUM_M must be one of 23");
    end

    localparam int unsigned NUM_SEL = 8;
    localparam int unsigned NUM_IDX = 2 ** $bits(sel_i[0].idx);

    typedef struct packed {
        logic exists;
        logic tvalid;
        logic tready;
        logic tlast;
    } port_t;

    // Indexed by the fields mst and idx of a selector.
    port_t     [1:0][NUM_IDX-1:0] ports;
    noc_pevt_t [NUM_SEL-1:0]      evt_d, evt_q;

    // SEVT_NONE: the entries that no port fills stay 0, and so does exists.
    always_comb begin
        ports = '0;
        for (int unsigned s = 0; s < NUM_S; s++)
            ports[0][s] = {1'b1, s_word_i[s].tvalid, s_ready_i[s], s_word_i[s].tlast};
        for (int unsigned m = 0; m < NUM_M; m++)
            ports[1][m] = {1'b1, m_word_i[m].tvalid, m_ready_i[m], m_word_i[m].tlast};
    end

    // SEVT_OUT
    for (genvar k = 0; k < NUM_SEL; k++) begin : gen_sel
        port_t watched;

        assign watched = ports[sel_i[k].mst][sel_i[k].idx];

        // Only idle needs exists, the other events need tvalid, which is 0 without a port.
        assign evt_d[k].idle    = watched.exists && !watched.tvalid;
        assign evt_d[k].running = watched.tvalid && watched.tready;
        assign evt_d[k].stalled = watched.tvalid && !watched.tready;
        assign evt_d[k].tlast   = watched.tvalid && watched.tready && watched.tlast;
    end

    always_ff @(posedge clk) begin
        if (!rst_n)
            evt_q <= '0;
        else
            evt_q <= evt_d;
    end

    assign evt_o = evt_q;

    // The events do not depend on the data.
    logic [NUM_S-1:0] unused_s_tdata;
    logic [NUM_M-1:0] unused_m_tdata;
    for (genvar s = 0; s < NUM_S; s++) begin : gen_unused_s
        assign unused_s_tdata[s] = ^s_word_i[s].tdata;
    end
    for (genvar m = 0; m < NUM_M; m++) begin : gen_unused_m
        assign unused_m_tdata[m] = ^m_word_i[m].tdata;
    end
endmodule
