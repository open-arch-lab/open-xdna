"""Require a waveform counterexample at the named assertion for each fault."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "formal"))
from faults import run_faults

MUTANTS = {
    "full_lookahead": ("CASC_RX_SEL", "BUG_RX_LOOKAHEAD"),
    "write_west_bit": ("CASC_RX_PUSH", "BUG_RX_PUSH"),
    "disabled_returns_fifo": ("CASC_RD_EN", "BUG_RD_EN"),
    "full_pop_keeps_full": ("CASC_RD_POP_SPACE", "BUG_FULL_POP_SPACE"),
    "e7_needs_two_words": ("CASC_RD_POP", "BUG_RD_POP"),
    "stall_drops_on_pop": ("CASC_RD_STALL", "BUG_RD_STALL"),
    "high_wrong_stage": ("CASC_RD_WB", "BUG_RD_WB"),
    "high_written_low": ("CASC_RD_WB_ZERO_HALF", "BUG_RD_WB_HALF"),
    "step_suppresses_valid": ("CASC_WR", "BUG_CASC_COMB"),
    "south_data_bit": ("CASC_WR_DATA", "BUG_WR_DATA"),
    "both_tx_ports": ("CASC_TX_SEL", "BUG_TX_SEL"),
    "south_ready_instead_of_selected": ("CASC_WR_STALL", "BUG_WR_STALL"),
    "disabled_waits_for_ready": ("CASC_WR_OFF", "BUG_WR_OFF"),
    "direction_readback_swapped": ("CASC_CFG", "BUG_CFG_SNAPSHOT"),
    "quiesce_pops_again": ("CASC_QUIESCE_RX", "BUG_QUIESCE_RX"),
    "quiesce_retracts_valid": ("CASC_QUIESCE_TX", "BUG_QUIESCE_TX"),
    "e4_ignored_by_idle": ("CASC_IDLE", "BUG_IDLE"),
    "preserve_e1_write": ("CASC_RST", "BUG_CORE_RST"),
    "ready_on_reset_release": ("CASC_ENV_RST_PORTS", "BUG_RESET_READY"),
    "preserve_rx_direction": ("CASC_TILE_RST", "BUG_TILE_RST"),
    "steady_count_increments": ("CASC_RATE", "BUG_RATE"),
    "no_e7_advance_on_bubble": ("PIPE_STEP", "BUG_PIPE_STEP"),
    "unissued_destination": ("PIPE_CTL", "BUG_PIPE_CTL"),
    "empty_writes_back": ("PIPE_EMPTY", "BUG_PIPE_EMPTY"),
    "writeback_attributes_change": ("PIPE_WB", "BUG_PIPE_WB"),
    "held_e7_data_changes": ("PIPE_WB_DATA", "BUG_PIPE_WB_DATA"),
    "dual_ready_repeats_write": ("PIPE_ONCE", "BUG_PIPE_ONCE"),
    "unissued_write": ("PIPE_NO_SPEC", "BUG_PIPE_NO_SPEC"),
    "step_creates_stall": ("PIPE_STALL", "BUG_PIPE_STALL"),
    "blocked_write_reported_idle": ("PIPE_IDLE", "BUG_PIPE_IDLE"),
    "preserve_reads_on_core_reset": ("CASC_RST", "BUG_PIPE_RST"),
    "idle_drops_in_quiesce": ("PIPE_QUIESCE", "BUG_PIPE_QUIESCE"),
    "valid_drops_during_backpressure": ("HS_HOLD", "BUG_HS_HOLD"),
    "data_changes_during_backpressure": ("HS_HOLD_DATA", "BUG_HS_DATA_HOLD"),
    "valid_waits_for_ready": ("HS_NO_WAIT", "BUG_HS_NO_WAIT"),
    "full_fifo_reads_tail_word": ("HS_ORDER", "BUG_HS_ORDER"),
    "read_ack_missing": ("CFG_ACK", "BUG_CFG_ACK"),
    "repeat_ack": ("CFG_ONCE", "BUG_CFG_ONCE"),
    "write_returns_data": ("CFG_RDATA", "BUG_CFG_RDATA"),
    "reserved_write_sticks": ("CFG_RAZ_WI", "BUG_RESERVED_BIT"),
}

if __name__ == "__main__":
    # Full clean proofs are run by make formal. Also check the clean tracked
    # receive bit with the same lane and source set used for fault regression.
    sys.exit(not run_faults(
        "ct_casc_if", MUTANTS, "build/ct_casc_if/negative_formal",
        extra_defines=["CASC_LANE_BITS=4", "CASC_LANE_GROUP=0"],
        clean_rule="CASC_RX_PUSH",
        public_files=[
            "rtl/ct/ct_pkg.sv",
            "rtl/ct/ct_casc_if_pkg.sv",
            "tb/lib/formal/cfg_port.sv",
        ],
    ))
