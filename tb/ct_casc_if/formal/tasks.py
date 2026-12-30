"""Proof tasks for the cascade interface and the shared config port."""

PROOFS = {
    "reset_cfg": [
        "CASC_ENV_RST_PORTS", "CASC_TILE_RST", "CASC_CFG", "CFG_ACK", "CFG_ONCE",
        "CFG_RDATA", "CFG_RAZ_WI",
    ],
    "rx_control": ["CASC_RX_SEL", "CASC_RD_POP*", "CASC_RD_STALL", "CASC_RATE", "CASC_QUIESCE_RX"],
    "pipeline": [
        "CASC_RD_WB", "PIPE_CTL", "PIPE_EMPTY", "PIPE_STEP", "PIPE_WB", "PIPE_STALL",
    ],
    "tx_control": [
        "CASC_TX_SEL", "CASC_WR", "CASC_WR_STALL", "CASC_WR_OFF",
        "CASC_QUIESCE_TX", "PIPE_NO_SPEC",
        "CASC_RST", "CASC_IDLE", "PIPE_IDLE", "PIPE_QUIESCE", "PIPE_ONCE", "HS_HOLD", "HS_NO_WAIT",
    ],
    "tx_data": ["CASC_WR_DATA", "HS_HOLD_DATA"],
    "rx_format": ["CASC_RD_EN", "CASC_RD_WB_ZERO_HALF"],
}

BOUNDED = {}

COVERS = {
    "cover_cfg": (16, ["CASC_CFG_*", "CFG_*"]),
    "cover_rx": (26, ["CASC_RX_*", "CASC_RD_*", "CASC_RATE_*"]),
    "cover_tx": (23, ["CASC_ENV_READY_*", "CASC_ENV_DIR_*", "CASC_WR_*", "CASC_TX_SEL_*", "HS_*"]),
    "cover_reset": (28, [
        "CASC_ENV_RST_*", "CASC_RST_*", "CASC_TILE_RST_*", "CASC_QUIESCE_*", "CASC_IDLE_*",
        "PIPE_RST_*", "PIPE_QUIESCE_*", "PIPE_ENV_QUIESCE_*",
    ]),
    "cover_pipeline": (26, [
        "PIPE_STEP_*", "PIPE_SEQ_*", "PIPE_CTL_*", "PIPE_EMPTY_*", "PIPE_WB_*",
        "PIPE_OPND_HOLD_*", "PIPE_ONCE_*", "PIPE_NO_SPEC_*", "PIPE_STALL_*", "PIPE_IDLE_*",
        "PIPE_ENV_STEP_*", "PIPE_ENV_CTL_*", "PIPE_ENV_OPND_*",
    ]),
}

# The config port stays defined after a direction-change violation.
DEFINES = {
    "reset_cfg": ["NO_CASC_ENV_DIR"],
}

# Each PDR task proves every bit in its 16-bit interval. The 32 intervals
# cover both received directions and, with the writeback selector, both halves.
LANE_BITS = 4
for group in range(512 >> LANE_BITS):
    name = f"rx_lane_{group:02d}"
    PROOFS[name] = ["CASC_RX_PUSH", "HS_ORDER", "PIPE_WB_DATA"]
    DEFINES[name] = [f"CASC_LANE_BITS={LANE_BITS}", f"CASC_LANE_GROUP={group}"]

for name in COVERS:
    DEFINES[name] = ["CASC_COVER", f"CASC_LANE_BITS={LANE_BITS}", "CASC_LANE_GROUP=0"]
