"""Tasks of run.sby. tb/lib/formal/sbyflow.py describes the tables."""

PROOFS = {
    # Check the sweep timeline before using an observed command to check its
    # remaining bank fields and payload in the two independent proof tasks.
    "clear": ["DMARB_ZERO_SWEEP", "DMARB_ZERO_ROW"],
    "clear_stop": ["DMARB_ZERO_STOP_CORE", "DMARB_ZERO_STOP_DMA"],
    "clear_cfg_stop": ["DMARB_ZERO_STOP_CFG"],
    "clear_command": ["DMARB_ZERO_COMMAND", "DMARB_ZERO_SAME_ROW"],
    "clear_data": ["DMARB_ZERO_DATA"],
    "reset": ["DMARB_RST", "DMARB_RST_PORTS", "DMARB_WDONE"],
    "resume": ["DMARB_ZERO_RESUME*"],
    "last_control": ["DMARB_CFG_REG_LAST*", "CFG_ONCE_LAST_CONTROL",
                     "DMARB_ZERO_LAST*", "DMARB_DMA_GNT_LAST_CONTROL", "DMARB_ACC_POST_CLEAR_READ"],
    "forced_priority": ["DMARB_FORCE_PRIORITY", "DMARB_FORCE"],
    "grants": ["DMARB_GNT", "DMARB_DMA_GNT"],
    "grant_request": ["DMARB_PICK_REQUEST", "DMARB_DMA_GNT_IDLE"],
    "priority": ["DMARB_PICK", "DMARB_PTR", "DMARB_FULL_RATE", "DMARB_FAIR"],
    "force_service": ["DMARB_FORCE"],
    "force_supplement": ["DMARB_FORCE_OTHER"],
    "conflict": ["DMARB_CONF"],
    "access": ["DMARB_ACC_ENABLE", "DMARB_ACC_COMMAND", "DMARB_ACC_MASK"],
    "bank_control": ["DMARB_ONE", "DMARB_ACC_IDLE", "DMARB_CFG_ENABLE", "DMARB_CFG_COMMAND", "DMARB_CFG_MASK"],
    "read_control": ["DMARB_RD_CORE", "DMARB_RD_DMA", "DMARB_RD_TAG", "DMARB_GNT_TAG"],
    "write_data": ["DMARB_ACC_DATA"],
    "cfg_data": ["DMARB_CFG_WDATA"],
    "cfg_return": ["DMARB_CFG_RDATA"],
    "read_data": ["DMARB_RD_CORE_DATA", "DMARB_RD_DMA_DATA"],
    "cfg_protocol": ["CFG_ACK", "CFG_ONCE", "CFG_RDATA"],
    "cfg_ack_early": ["CFG_ACK_SCHEDULE"],
    "cfg_ack_due": ["DMARB_CFG_ACK"],
    "cfg_ack_wait": ["DMARB_CFG_ACK_WAIT"],
    "cfg_register": ["DMARB_CFG_REG", "DMARB_CFG_REG_BUSY", "CFG_RAZ_WI"],
    "cfg_bound": ["DMARB_CFG_BOUND"],
    "order": ["DMARB_ORDER_CORE", "DMARB_ORDER_DMA"],
    "order_cfg": ["DMARB_ORDER_CFG"],
}

CFG_PIPE_ASSERTIONS = ["DMARB_FORCE_TIMING", "DMARB_CONF_CFG_PIPE", "CFG_ONCE_PIPE", "DMARB_CFG_PIPE_*"]
PROOFS["cfg_pipeline"] = CFG_PIPE_ASSERTIONS
PROOFS["cfg_after_sweep"] = CFG_PIPE_ASSERTIONS
PROOFS["clear_abort"] = ["DMARB_RST_CLEAR*", "DMARB_ZERO_ABORT_DMA"]
PROOFS["rotation"] = ["DMARB_FAIR_FIRST", "DMARB_FAIR_ROTATION"]

# Individual pipelines are also exercised at the maximum wait and in the
# immediate next transaction. The sweep task starts the wait while stopped.
BOUNDED = {
    "resume": 525,
    "last_control": 522,
    "forced_priority": 22,
    "cfg_bound": 24,
    "cfg_ack_early": 24,
    "cfg_ack_due": 24,
    "grants": 6,
    "priority": 6,
    "force_service": 22,
    "force_supplement": 22,
    "conflict": 22,
    "write_data": 6,
    "cfg_data": 8,
    "access": 8,
    "bank_control": 8,
    "cfg_pipeline": 45,
    "cfg_after_sweep": 558,
    "clear_abort": 522,
    "rotation": 24,
}

COVERS = {
    "cover_first": (5, ["DMARB_PICK_1*"]),
    "cover_grants": (6, ["DMARB_GNT_1*", "DMARB_DMA_GNT_1*"]),
    "cover_rate": (6, ["DMARB_FULL_RATE_1*"]),
    "cover_pick": (7, ["DMARB_PICK_2*", "DMARB_PICK_3*", "DMARB_PICK_4*", "DMARB_PICK_5*", "DMARB_ONE_1*", "DMARB_FAIR_1*", "DMARB_FAIR_2*"]),
    "cover_commit": (7, ["DMARB_ENV_CORE_1*", "DMARB_PTR_1*", "DMARB_PTR_2*", "DMARB_PTR_3*", "DMARB_ACC_1*", "DMARB_ACC_2*", "DMARB_ACC_3*", "DMARB_ACC_4*"]),
    "cover_conf": (7, ["DMARB_CONF_1*", "DMARB_CONF_2*", "DMARB_CONF_3*", "DMARB_CONF_4*", "DMARB_WDONE_1*", "DMARB_RST_1*"]),
    "cover_read": (8, ["DMARB_RD_1*", "DMARB_RD_2*", "DMARB_ENV_SRAM_1*", "DMARB_ORDER_1*"]),
    "cover_cfg": (12, ["DMARB_CFG_1*", "DMARB_CFG_2*", "DMARB_CFG_3*", "DMARB_CFG_REG_2*",
        "CFG_ENV_*", "CFG_ACK_1*", "CFG_ACK_2*", "CFG_ACK_3*", "CFG_ONCE_*", "CFG_RDATA_*", "CFG_RAZ_WI_2*"]),
    "cover_force": (24, ["DMARB_FORCE_1*", "DMARB_FORCE_2*", "DMARB_FORCE_3*", "DMARB_CFG_BOUND_1*"]),
    "cover_sweep_start": (9, ["DMARB_CFG_REG_1_BEFORE", "DMARB_CFG_REG_1_DURING", "DMARB_ZERO_2*"]),
    "cover_sweep_end": (521, ["DMARB_CFG_REG_1_AFTER", "DMARB_ZERO_3_CONTINUOUS", "DMARB_ZERO_4_IGNORED"]),
    "cover_last_control": (519, ["DMARB_CFG_REG_1_LAST_ROW_READ", "DMARB_ZERO_4_LAST_ROW_WRITE"]),
    "cover_resume": (524, ["DMARB_ZERO_3_RESUME_CONTEND", "DMARB_ZERO_3_CFG_RESUME*"]),
    "cover_readback": (1033, ["DMARB_ZERO_1*"]),
    "cover_abort": (266, ["DMARB_RST_2*"]),
}

DIRECT = {
    "resume": "RESUME",
    "last_control": "LAST_CTRL",
    "cfg_pipeline": "CFG_PIPE",
    "cfg_after_sweep": "CFG_PIPE",
    "clear_abort": "CLEAR_ABORT",
    "rotation": "ROTATE",
    "cover_last_control": "LAST_CTRL",
    "forced_priority": "FORCE",
    "cover_force": "FORCE",
    "cover_resume": "RESUME",
    "cover_sweep_start": "SWEEP",
    "cover_sweep_end": "SWEEP",
    "cover_readback": "SWEEP",
    "cover_abort": "ABORT",
}

DEFINES = {task: ["DMARB_COVERAGE"] for task in COVERS}
for task, profile in DIRECT.items():
    DEFINES.setdefault(task, []).append(f"DMARB_DIRECT_{profile}")
DEFINES["cfg_after_sweep"].append("DMARB_CFG_PIPE_SWEEP")
DEFINES["forced_priority"].append("DMARB_FORCE_SEQUENCE")
DEFINES["resume"].append("DMARB_RESUME_FOLLOWUP")
for task in ("forced_priority", "resume", "cover_resume"):
    DEFINES[task].append("DMARB_REFERENCE_COMMIT")
for task in ("order", "order_cfg", "cover_read"):
    DEFINES.setdefault(task, []).append("DMARB_SRAM_MODEL")
