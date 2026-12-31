// Configuration registers of the stream switch: master and slave ports, packet match
// slots and event selectors. The behavior is specified in docs/spec/noc/ss_cfg.md. Rule
// names from that document mark the code that implements them.
//
// Only the defined fields are stored. Every register has its own address compare, which
// enables the write and gates the register into the read data, so an offset without a
// register needs no logic of its own.
module ss_cfg import noc_pkg::*, ss_cfg_pkg::*; #(
    parameter int NUM_S = 25,
    parameter int NUM_M = 23,
    parameter int NUM_SLOT = 100
) (
    input logic clk,
    input logic rst_n,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    output noc_scfg_t [NUM_S-1:0] scfg_o,
    output noc_slot_t [99:0] slot_o,
    output noc_mcfg_t [NUM_M-1:0] mcfg_o,
    output noc_esel_t [7:0] esel_o
);
    if (NUM_S != 25) begin : gen_invalid_num_s
        $fatal(1, "NUM_S must be one of 25");
    end
    if (NUM_M != 23) begin : gen_invalid_num_m
        $fatal(1, "NUM_M must be one of 23");
    end
    if (NUM_SLOT != 100) begin : gen_invalid_num_slot
        $fatal(1, "NUM_SLOT must be one of 100");
    end

    // One event port selection register holds four selectors.
    localparam int unsigned NUM_EREG = EVENT_PORT_SELECTION_N_COUNT;

    // State of the specification. ereg_q[n][k] is field selk of EVENT_PORT_SELECTION_n.
    noc_mcfg_t [NUM_M-1:0]         mcfg_q;
    noc_scfg_t [NUM_S-1:0]         scfg_q;
    noc_slot_t [NUM_SLOT-1:0]      slot_q;
    noc_esel_t [NUM_EREG-1:0][3:0] ereg_q;

    // Output registers of the configuration port
    logic        cfg_ack_q;
    logic [31:0] cfg_rdata_q, cfg_rdata_d;

    // ---------------------------------------------------------------------------
    // Address decode
    // ---------------------------------------------------------------------------
    logic                cfg_active, cfg_rd, cfg_wr;
    logic [11:0]         offset;
    logic [NUM_M-1:0]    at_mcfg;
    logic [NUM_S-1:0]    at_scfg;
    logic [NUM_SLOT-1:0] at_slot;
    logic [NUM_EREG-1:0] at_ereg;

    // CFG_ONCE: the request seen during the acknowledge belongs to the finished access.
    assign cfg_active = cfg_req_i && !cfg_ack_q;
    assign cfg_rd     = cfg_active && !cfg_we_i;
    assign cfg_wr     = cfg_active && cfg_we_i;

    // The base address of the tile type is not decoded.
    assign offset = cfg_addr_i[11:0];

    // CFG_RAZ_WI: an offset that matches none of these reads 0 and ignores writes.
    for (genvar m = 0; m < NUM_M; m++) begin : gen_at_mcfg
        assign at_mcfg[m] = offset == 12'(MASTER_CONFIG_M_OFFSET + m * MASTER_CONFIG_M_STRIDE);
    end
    for (genvar s = 0; s < NUM_S; s++) begin : gen_at_scfg
        assign at_scfg[s] = offset == 12'(SLAVE_CONFIG_S_OFFSET + s * SLAVE_CONFIG_S_STRIDE);
    end
    for (genvar n = 0; n < NUM_SLOT; n++) begin : gen_at_slot
        assign at_slot[n] = offset == 12'(SLAVE_SLOT_N_OFFSET + n * SLAVE_SLOT_N_STRIDE);
    end
    for (genvar n = 0; n < NUM_EREG; n++) begin : gen_at_ereg
        assign at_ereg[n]
            = offset == 12'(EVENT_PORT_SELECTION_N_OFFSET + n * EVENT_PORT_SELECTION_N_STRIDE);
    end

    // ---------------------------------------------------------------------------
    // Fields of the write data
    // ---------------------------------------------------------------------------
    noc_mcfg_t       wr_mcfg;
    noc_scfg_t       wr_scfg;
    noc_slot_t       wr_slot;
    noc_esel_t [3:0] wr_ereg;

    assign wr_mcfg.en   = cfg_wdata_i[MASTER_CONFIG_M_ENABLE_LSB];
    assign wr_mcfg.pkt  = cfg_wdata_i[MASTER_CONFIG_M_PACKET_LSB];
    assign wr_mcfg.drop = cfg_wdata_i[MASTER_CONFIG_M_DROP_HEADER_LSB];
    assign wr_mcfg.sel  = cfg_wdata_i[MASTER_CONFIG_M_SELECT_MSB:MASTER_CONFIG_M_SELECT_LSB];

    assign wr_scfg.en  = cfg_wdata_i[SLAVE_CONFIG_S_ENABLE_LSB];
    assign wr_scfg.pkt = cfg_wdata_i[SLAVE_CONFIG_S_PACKET_LSB];

    assign wr_slot.en   = cfg_wdata_i[SLAVE_SLOT_N_ENABLE_LSB];
    assign wr_slot.id   = cfg_wdata_i[SLAVE_SLOT_N_ID_MSB:SLAVE_SLOT_N_ID_LSB];
    assign wr_slot.mask = cfg_wdata_i[SLAVE_SLOT_N_MASK_MSB:SLAVE_SLOT_N_MASK_LSB];
    assign wr_slot.msel = cfg_wdata_i[SLAVE_SLOT_N_MSEL_MSB:SLAVE_SLOT_N_MSEL_LSB];
    assign wr_slot.arb  = cfg_wdata_i[SLAVE_SLOT_N_ARBITER_MSB:SLAVE_SLOT_N_ARBITER_LSB];

    // A selector field has the layout of noc_esel_t: mst above idx.
    assign wr_ereg[0] = cfg_wdata_i[EVENT_PORT_SELECTION_N_SEL0_MSB
                                    :EVENT_PORT_SELECTION_N_SEL0_LSB];
    assign wr_ereg[1] = cfg_wdata_i[EVENT_PORT_SELECTION_N_SEL1_MSB
                                    :EVENT_PORT_SELECTION_N_SEL1_LSB];
    assign wr_ereg[2] = cfg_wdata_i[EVENT_PORT_SELECTION_N_SEL2_MSB
                                    :EVENT_PORT_SELECTION_N_SEL2_LSB];
    assign wr_ereg[3] = cfg_wdata_i[EVENT_PORT_SELECTION_N_SEL3_MSB
                                    :EVENT_PORT_SELECTION_N_SEL3_LSB];

    // ---------------------------------------------------------------------------
    // Read data
    // ---------------------------------------------------------------------------
    // SCFG_READ: the registers as words. The bits that no field defines stay 0.
    logic [NUM_M-1:0][31:0]    mcfg_word;
    logic [NUM_S-1:0][31:0]    scfg_word;
    logic [NUM_SLOT-1:0][31:0] slot_word;
    logic [NUM_EREG-1:0][31:0] ereg_word;

    always_comb begin
        mcfg_word = '0;
        for (int unsigned m = 0; m < NUM_M; m++) begin
            mcfg_word[m][MASTER_CONFIG_M_ENABLE_LSB]      = mcfg_q[m].en;
            mcfg_word[m][MASTER_CONFIG_M_PACKET_LSB]      = mcfg_q[m].pkt;
            mcfg_word[m][MASTER_CONFIG_M_DROP_HEADER_LSB] = mcfg_q[m].drop;
            mcfg_word[m][MASTER_CONFIG_M_SELECT_MSB:MASTER_CONFIG_M_SELECT_LSB] = mcfg_q[m].sel;
        end
    end

    always_comb begin
        scfg_word = '0;
        for (int unsigned s = 0; s < NUM_S; s++) begin
            scfg_word[s][SLAVE_CONFIG_S_ENABLE_LSB] = scfg_q[s].en;
            scfg_word[s][SLAVE_CONFIG_S_PACKET_LSB] = scfg_q[s].pkt;
        end
    end

    always_comb begin
        slot_word = '0;
        for (int unsigned n = 0; n < NUM_SLOT; n++) begin
            slot_word[n][SLAVE_SLOT_N_ENABLE_LSB]                           = slot_q[n].en;
            slot_word[n][SLAVE_SLOT_N_ID_MSB:SLAVE_SLOT_N_ID_LSB]           = slot_q[n].id;
            slot_word[n][SLAVE_SLOT_N_MASK_MSB:SLAVE_SLOT_N_MASK_LSB]       = slot_q[n].mask;
            slot_word[n][SLAVE_SLOT_N_MSEL_MSB:SLAVE_SLOT_N_MSEL_LSB]       = slot_q[n].msel;
            slot_word[n][SLAVE_SLOT_N_ARBITER_MSB:SLAVE_SLOT_N_ARBITER_LSB] = slot_q[n].arb;
        end
    end

    always_comb begin
        ereg_word = '0;
        for (int unsigned n = 0; n < NUM_EREG; n++) begin
            ereg_word[n][EVENT_PORT_SELECTION_N_SEL0_MSB:EVENT_PORT_SELECTION_N_SEL0_LSB]
                = ereg_q[n][0];
            ereg_word[n][EVENT_PORT_SELECTION_N_SEL1_MSB:EVENT_PORT_SELECTION_N_SEL1_LSB]
                = ereg_q[n][1];
            ereg_word[n][EVENT_PORT_SELECTION_N_SEL2_MSB:EVENT_PORT_SELECTION_N_SEL2_LSB]
                = ereg_q[n][2];
            ereg_word[n][EVENT_PORT_SELECTION_N_SEL3_MSB:EVENT_PORT_SELECTION_N_SEL3_LSB]
                = ereg_q[n][3];
        end
    end

    // CFG_RDATA. At most one register is selected, and none without a read.
    always_comb begin
        cfg_rdata_d = '0;
        for (int unsigned m = 0; m < NUM_M; m++)
            cfg_rdata_d |= mcfg_word[m] & {32{at_mcfg[m]}};
        for (int unsigned s = 0; s < NUM_S; s++)
            cfg_rdata_d |= scfg_word[s] & {32{at_scfg[s]}};
        for (int unsigned n = 0; n < NUM_SLOT; n++)
            cfg_rdata_d |= slot_word[n] & {32{at_slot[n]}};
        for (int unsigned n = 0; n < NUM_EREG; n++)
            cfg_rdata_d |= ereg_word[n] & {32{at_ereg[n]}};
        if (!cfg_rd)
            cfg_rdata_d = '0;
    end

    // ---------------------------------------------------------------------------
    // Registers
    // ---------------------------------------------------------------------------
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            cfg_ack_q   <= 1'b0;
            cfg_rdata_q <= '0;
        end else begin
            cfg_ack_q   <= cfg_active; // SCFG_ACK, CFG_ACK
            cfg_rdata_q <= cfg_rdata_d;
        end
    end

    // SCFG_WRITE
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            mcfg_q <= '0;
            scfg_q <= '0;
            slot_q <= '0;
            ereg_q <= '0;
        end else if (cfg_wr) begin
            for (int unsigned m = 0; m < NUM_M; m++)
                if (at_mcfg[m])
                    mcfg_q[m] <= wr_mcfg;
            for (int unsigned s = 0; s < NUM_S; s++)
                if (at_scfg[s])
                    scfg_q[s] <= wr_scfg;
            for (int unsigned n = 0; n < NUM_SLOT; n++)
                if (at_slot[n])
                    slot_q[n] <= wr_slot;
            for (int unsigned n = 0; n < NUM_EREG; n++)
                if (at_ereg[n])
                    ereg_q[n] <= wr_ereg;
        end
    end

    assign cfg_ack_o   = cfg_ack_q;
    assign cfg_rdata_o = cfg_rdata_q;

    // SCFG_OUT. Selector 4n + k is field selk of register n, which is the packed order.
    assign mcfg_o = mcfg_q;
    assign scfg_o = scfg_q;
    assign slot_o = slot_q;
    assign esel_o = ereg_q;

    // The address bits above the offset, and the write data bits that no register defines.
    logic unused_inputs;
    assign unused_inputs = ^{cfg_addr_i[19:12], cfg_wdata_i[23:22], cfg_wdata_i[15:14]};
endmodule
