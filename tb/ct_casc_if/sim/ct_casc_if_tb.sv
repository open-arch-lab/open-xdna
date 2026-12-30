// Connects ct_casc_if to plain vectors with the names of its ports.
module ct_casc_if_tb import ct_pkg::*; #(
    parameter int CASC_FIFO_DEPTH = 2
) (
    input logic clk,
    input logic rst_n,
    input logic tile_rst_n,
    input logic [$bits(ct_pipe_t)-1:0] pipe_i,
    input logic [$bits(ct_scd_ctl_t)-1:0] scd_i,
    input logic mcd_i,
    input logic [511:0] data_i,
    input logic scd_en_i,
    input logic mcd_en_i,
    input logic quiesce_i,
    input logic casc_n_valid_i,
    input logic [511:0] casc_n_data_i,
    output logic casc_n_ready_o,
    input logic casc_w_valid_i,
    input logic [511:0] casc_w_data_i,
    output logic casc_w_ready_o,
    output logic casc_s_valid_o,
    output logic [511:0] casc_s_data_o,
    input logic casc_s_ready_i,
    output logic casc_e_valid_o,
    output logic [511:0] casc_e_data_o,
    input logic casc_e_ready_i,
    output logic [$bits(ct_vwr_t)-1:0] vwr_o,
    output logic stall_scd_o,
    output logic stall_mcd_o,
    output logic idle_o,
    input logic cfg_req_i,
    input logic cfg_we_i,
    input logic [19:0] cfg_addr_i,
    input logic [31:0] cfg_wdata_i,
    output logic cfg_ack_o,
    output logic [31:0] cfg_rdata_o,
    input logic ready_tracks_valid,
    input logic valid_tracks_ready
);
    function automatic logic source_pin(input logic offer, peer, track);
        return offer && (!track || peer);
    endfunction

    // Try both values of the peer pin, holding the source's own offer fixed.
    // An edge log alone cannot distinguish causal dependence from coincidence.
    wire ready_source_bad = source_pin(casc_s_ready_i, 1'b0, ready_tracks_valid) !=
                            source_pin(casc_s_ready_i, 1'b1, ready_tracks_valid);
    wire valid_source_bad = source_pin(casc_n_valid_i, 1'b0, valid_tracks_ready) !=
                            source_pin(casc_n_valid_i, 1'b1, valid_tracks_ready);
    wire north_valid = source_pin(casc_n_valid_i, casc_n_ready_o, valid_tracks_ready);
    wire south_ready = source_pin(casc_s_ready_i, !casc_s_valid_o, ready_tracks_valid);

    ct_casc_if #(.CASC_FIFO_DEPTH(CASC_FIFO_DEPTH)) dut (
        .clk(clk),
        .rst_n(rst_n),
        .tile_rst_n(tile_rst_n),
        .pipe_i(pipe_i),
        .scd_i(scd_i),
        .mcd_i(mcd_i),
        .data_i(data_i),
        .scd_en_i(scd_en_i),
        .mcd_en_i(mcd_en_i),
        .quiesce_i(quiesce_i),
        .casc_n_valid_i(north_valid),
        .casc_n_data_i(casc_n_data_i),
        .casc_n_ready_o(casc_n_ready_o),
        .casc_w_valid_i(casc_w_valid_i),
        .casc_w_data_i(casc_w_data_i),
        .casc_w_ready_o(casc_w_ready_o),
        .casc_s_valid_o(casc_s_valid_o),
        .casc_s_data_o(casc_s_data_o),
        .casc_s_ready_i(south_ready),
        .casc_e_valid_o(casc_e_valid_o),
        .casc_e_data_o(casc_e_data_o),
        .casc_e_ready_i(casc_e_ready_i),
        .vwr_o(vwr_o),
        .stall_scd_o(stall_scd_o),
        .stall_mcd_o(stall_mcd_o),
        .idle_o(idle_o),
        .cfg_req_i(cfg_req_i),
        .cfg_we_i(cfg_we_i),
        .cfg_addr_i(cfg_addr_i),
        .cfg_wdata_i(cfg_wdata_i),
        .cfg_ack_o(cfg_ack_o),
        .cfg_rdata_o(cfg_rdata_o)
    );
endmodule
