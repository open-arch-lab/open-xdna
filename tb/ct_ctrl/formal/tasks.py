"""Proof and cover tasks for ct_ctrl."""

COMMAND_CONTROL = [
    "CTRL_BR_COND", "CTRL_JUMP", "CTRL_CMD_IDLE",
    "CTRL_ZOL_REFETCH_BLOCK", "CTRL_ZOL_REFETCH_COMMAND",
]

PROOFS = {
    "control": [
        "CTRL_RST_*", "CTRL_CORE_RST", "CTRL_PHASE", "CTRL_SOFT_RST", "CTRL_START",
        "CTRL_PAUSE", "CTRL_ISS", "CTRL_STEP", "CTRL_BUBBLE", "CTRL_SEQ",
        "CTRL_LINK_HOLD", "CTRL_DONE", "CTRL_ERR", "CTRL_DRAIN", "CTRL_HALT",
        *COMMAND_CONTROL,
    ],
    "events": ["CTRL_LONG_WAIT", "CTRL_EVT_STALL", "CTRL_EVT_RUN", "CTRL_EVT_PKT", "CTRL_STALL_OUT"],
    "writeback": ["CTRL_LINK", "CTRL_ZOL_WR", "CTRL_ZOL_DEC"],
    "jump_data": ["CTRL_JUMP_LC", "CTRL_BR_TARGET"],
    "refetch_pc": ["CTRL_ZOL_REFETCH_PC"],
    "refetch_data": ["CTRL_ZOL_REFETCH_LC", "CTRL_ZOL_REFETCH_TARGET"],
    "command_without_env": COMMAND_CONTROL,
    "config": ["CFG_ACK", "CFG_ONCE", "CFG_RDATA", "CFG_RAZ_WI", "CTRL_CFG_LAT",
               "CTRL_CFG_VAL", "CTRL_EN_OUT", "CTRL_RUN"],
}

BOUNDED = {}

# Include the reset and startup sequence before reaching late assertion guards.
ACTIVATION_COVER = "cover_assertion_enables"
ACTIVATION_DEPTH = 20

COVERS = {
    "cover_program_restart": (58, ["CTRL_SOFT_RST_3"]),
    "cover_debug_snapshot": (40, ["CTRL_CFG_VAL_2"]),
    "cover_phase": (32, [
        "CTRL_RUN_1*", "CTRL_PHASE_*", "CTRL_RST_OUT_1*", "CTRL_SOFT_RST_1*", "CTRL_SOFT_RST_2*",
        "CTRL_START_*", "CTRL_SEQ_3", "CTRL_RST_1*", "CTRL_CORE_RST_1", "CTRL_EN_OUT_1*",
    ]),
    "cover_drain": (32, [
        "CTRL_DONE_*", "CTRL_ERR_*", "CTRL_DRAIN_1*", "CTRL_HALT_*", "CTRL_STEP_1*", "CTRL_SEQ_2",
    ]),
    "cover_pause": (32, ["CTRL_PAUSE_1*", "CTRL_ISS_1*", "CTRL_BUBBLE_1*", "CTRL_SEQ_1"]),
    "cover_transfers": (26, [
        "CTRL_ENV_FETCH_*", "CTRL_ENV_OPND_1*", "CTRL_BR_COND_*", "CTRL_BR_TARGET_*",
        "CTRL_JUMP_[123]", "CTRL_LINK_*", "CTRL_LINK_HOLD_*", "CTRL_CMD_IDLE_1*",
    ]),
    "cover_events": (32, [
        "CTRL_ENV_STALL_*", "CTRL_ENV_IDLE_1*", "CTRL_LONG_WAIT_*", "CTRL_EVT_STALL_*",
        "CTRL_EVT_RUN_1*", "CTRL_STALL_OUT_1*",
    ]),
    "cover_decode": (20, ["CTRL_ENV_DEC_1*", "CTRL_EVT_PKT_*"]),
    "cover_loops": (34, ["CTRL_ZOL_DEC_*", "CTRL_ZOL_REFETCH_*", "CTRL_ZOL_WR_2"]),
    "cover_write_ports": (18, ["CTRL_ZOL_WR_1*"]),
    "cover_config": (10, ["CFG_ENV_*", "CFG_ACK_*", "CFG_ONCE_*", "CFG_RDATA_*", "CFG_RAZ_WI_*", "CTRL_CFG_LAT_1"]),
    "cover_config_data": (30, ["CTRL_CFG_VAL_1*"]),
    "cover_refetch_without_env": (18, ["CTRL_ZOL_REFETCH_2_SLOT_2_TILE_RESET"]),
    ACTIVATION_COVER: (ACTIVATION_DEPTH, list(dict.fromkeys(
        label for labels in PROOFS.values() for label in labels
    ))),
}

DEFINES = {
    "cover_debug_snapshot": ["COVER_SNAPSHOT_SEQUENCE"],
    "command_without_env": ["NO_FETCH_DECODE_OPND_ASSUME"],
    "cover_refetch_without_env": ["NO_FETCH_DECODE_OPND_ASSUME"],
}
