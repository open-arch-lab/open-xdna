// Joins the receivers of a word in the stream switch. The behavior is specified in
// docs/spec/noc/ss_join.md. Rule names from that document mark the code that
// implements them.
//
// Everything that depends on the configuration alone is decoded first. The later
// inputs enter behind it: msel_i picks one of the decoded receiver sets, m_ready_i
// enters at the leaves of the AND trees, and head_valid_i at their root.
module ss_join import noc_pkg::*; #(
    parameter int NUM_S = 25,
    parameter int NUM_M = 23
) (
    input logic [NUM_S-1:0] head_valid_i,
    input noc_scfg_t [NUM_S-1:0] scfg_i,
    input noc_mcfg_t [NUM_M-1:0] mcfg_i,
    input logic [NUM_M-1:0] m_ready_i,
    input logic [5:0][1:0] msel_i,
    output logic [NUM_S-1:0] circ_adv_o,
    output logic [5:0][3:0] sub_o,
    output logic [5:0] arb_ready_o
);
    if (NUM_S != 25) begin : gen_invalid_num_s
        $fatal(1, "NUM_S must be one of 25");
    end
    if (NUM_M != 23) begin : gen_invalid_num_m
        $fatal(1, "NUM_M must be one of 23");
    end

    localparam int unsigned NUM_ARB  = 6;
    localparam int unsigned NUM_MSEL = 4;

    // Per master port: its mode and the parts S, A and E of sel
    logic [NUM_M-1:0]               circ_en, pkt_en;
    logic [NUM_M-1:0][4:0]          src;
    logic [NUM_M-1:0][2:0]          arb;
    logic [NUM_M-1:0][NUM_MSEL-1:0] msel_en;

    for (genvar m = 0; m < NUM_M; m++) begin : gen_mst
        assign circ_en[m] = mcfg_i[m].en && !mcfg_i[m].pkt;
        assign pkt_en[m]  = mcfg_i[m].en && mcfg_i[m].pkt;
        assign src[m]     = mcfg_i[m].sel[4:0];
        assign arb[m]     = mcfg_i[m].sel[2:0];
        assign msel_en[m] = mcfg_i[m].sel[6:3];
    end

    // ---------------------------------------------------------------------------
    // Circuit switching, one copy per slave port
    // ---------------------------------------------------------------------------
    for (genvar s = 0; s < NUM_S; s++) begin : gen_circ
        logic [NUM_M-1:0] selecting; // Master ports that select s
        logic             connected; // Conditions 2 and 3 of SJN_CIRC

        // The comparison has the width of s, so an S without a slave port matches none.
        for (genvar m = 0; m < NUM_M; m++) begin : gen_selecting
            assign selecting[m] = circ_en[m] && 32'(src[m]) == s;
        end

        assign connected = scfg_i[s].en && !scfg_i[s].pkt && selecting != '0;

        // SJN_CIRC
        assign circ_adv_o[s] = head_valid_i[s] && connected && &(m_ready_i | ~selecting);
    end

    // ---------------------------------------------------------------------------
    // Packet switching, one copy per arbiter
    // ---------------------------------------------------------------------------
    for (genvar a = 0; a < NUM_ARB; a++) begin : gen_pkt
        // receiving[k] holds the master ports that receive (a, k).
        logic [NUM_MSEL-1:0][NUM_M-1:0] receiving;

        // An A of 6 or 7 matches no arbiter.
        for (genvar m = 0; m < NUM_M; m++) begin : gen_receiving
            logic member;

            assign member = pkt_en[m] && 32'(arb[m]) == a;
            for (genvar k = 0; k < NUM_MSEL; k++) begin : gen_msel
                assign receiving[k][m] = member && msel_en[m][k];
            end
        end

        // SJN_SUB
        for (genvar k = 0; k < NUM_MSEL; k++) begin : gen_sub
            assign sub_o[a][k] = receiving[k] != '0;
        end

        // SJN_READY: without a receiver every term is 1, and so is the result.
        assign arb_ready_o[a] = &(m_ready_i | ~receiving[msel_i[a]]);
    end

    // Dropping the header is up to the master port, which has to be ready for it anyway.
    logic [NUM_M-1:0] unused_drop;
    for (genvar m = 0; m < NUM_M; m++) begin : gen_unused_drop
        assign unused_drop[m] = mcfg_i[m].drop;
    end
endmodule
