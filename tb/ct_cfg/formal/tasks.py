"""Proof tasks for the ct_cfg port contract."""

CONTROL = [
    "CFGM_MAP", "CFGM_REQ_CMD", "CFGM_REQ_HOLD", "CFGM_REQ_DROP", "CFGM_REQ_IDLE",
    "CFGM_PICK", "CFGM_DONE", "CFGM_NONE", "CFGM_ACK", "CFGM_ERR", "CFGM_IDLE_OUT",
    "CFGM_ONE", "CFGM_FAIR", "CFGM_ATOMIC", "CFGM_ATOMIC_COMPLETE",
    "CFGM_RST_ABORT", "CFG_ENV_ADDR", "CFG_ACK", "CFG_ONCE", "CFG_ONCE_NONE",
    "CFG_RAZ_WI_NO_TARGET",
]
REQUEST_DATA = ["CFGM_REQ_WDATA", "CFGM_REQ_HOLD_WDATA", "CFGM_IDLE_OUT_WDATA"]
RESPONSE_ZERO = ["CFGM_ACK_RDATA", "CFG_RDATA", "CFG_RAZ_WI_RDATA"]

PROOFS = {
    "reset": ["CFGM_RST_PORTS"],
    "control": CONTROL,
    "request_data": REQUEST_DATA,
    "response_data": ["CFGM_DONE_RDATA"],
    "response_zero": RESPONSE_ZERO,
    "violation_control": CONTROL,
}

BOUNDED = {}
COVERS = {
    "cover_map_edges": (6, ["CFGM_MAP_1_FIRST", "CFGM_MAP_1_LAST"]),
    "cover_map_neighbors": (6, ["CFGM_MAP_1_BELOW", "CFGM_MAP_1_ABOVE"]),
    "cover_target_addr": (6, ["CFG_ENV_ADDR_1*"]),
    "cover_target_req": (6, ["CFGM_REQ_1*", "CFGM_REQ_2"]),
    "cover_arbitration": (10, ["CFGM_PICK_1*", "CFGM_ONE_1", "CFGM_FAIR_1"]),
    "cover_source": (8, ["CFGM_DONE_1*", "CFGM_NONE_1", "CFG_ENV_HOLD_*", "CFG_RDATA_*"]),
    "cover_delays": (30, ["CFGM_ENV_T_1*", "CFG_ACK_1", "CFG_ACK_2"]),
    "cover_sequences": (13, ["CFGM_NONE_2", "CFGM_ACK_1*", "CFGM_ERR_1",
                             "CFGM_IDLE_OUT_1", "CFGM_ATOMIC_1", "CFG_ONCE_*"]),
    "cover_reset": (9, ["CFGM_RST_1*", "CFG_ACK_3"]),
    "cover_holes": (7, ["CFG_RAZ_WI_1*"]),
}

# The violating cycle still has defined registered outputs. The checker ends
# comparisons on the next cycle and resumes immediately after reset.
DEFINES = {
    "reset": ["NO_ENV_ASSUME"],
    "request_data": ["NO_ENV_ASSUME"],
    "response_data": ["NO_ENV_ASSUME"],
    "response_zero": ["NO_ENV_ASSUME"],
    "violation_control": ["NO_ENV_ASSUME"],
}

DEFINES.update({task: ["CT_CFG_COVER"] for task in COVERS})
