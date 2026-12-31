"""Tasks of run.sby. tb/lib/formal/sbyflow.py describes the tables."""

PROOFS = {
    "reset": ["LKQ_RST_PORTS", "PIPE_RST_EMPTY"],
    "events": ["LKQ_EVT", "LKQ_COND_EVENT"],
    "quiet": ["LKQ_QUIESCE_REQUESTS", "PIPE_QUIESCE"],
    "payload": ["LKQ_REQ_VALID_HOLD"],
    "tag_hold": ["LKQ_REQ_TAG_HOLD"],
    "idle_protocol": ["LKQ_IDLE"],
    "flow": ["LKQ_ENQ_FIFO", "LKQ_REQ_OP"],
    "request": ["LKQ_READY_RELEASE"],
    "acquire_start": ["LKQ_READY_ACQUIRE"],
    "unavailable": ["LKQ_UNAVAIL_REQUEST"],
    "handshake": ["LKQ_REQ_HOLD", "LKQ_GAP"],
    "issue": ["PIPE_NO_SPEC", "PIPE_OPND_HOLD_REQ"],
    "full_idle": ["LKQ_FULL", "PIPE_IDLE", "LKQ_COND_E1"],
    "pipe_control": ["PIPE_CTL", "PIPE_STEP", "PIPE_ISS"],
    "stall": ["LKQ_STALL_PENDING"],
    "stall_clear": ["PIPE_STALL_CLEAR"],
    "empty_stall": ["PIPE_EMPTY"],
    "retire": ["LKQ_DONE", "PIPE_ONCE"],
    "tag": ["LKQ_REQ_TAG"],
    "late": ["LKQ_QUIESCE_LATE"],
    "no_stall": ["LKQ_NO_STALL"],
    "enqueue_overlap": ["LKQ_ENQ_REPLACE"],
    "done_at_e8": ["LKQ_DONE_E8"],
    "idle_reentry": ["PIPE_IDLE_NO_RESTART"],
    "operand_hold": ["PIPE_OPND_HOLD_PAYLOAD"],
    "tag_wrap": ["LKQ_REQ_TAG_WRAP"],
}

# The first request after a full queue's oldest entry retires past E11
# is observable at step 16, counting the initial reset sample as step 1.
BOUNDED = {
    "flow": 24,
    "request": 17,
    "acquire_start": 24,
    "unavailable": 24,
    "handshake": 24,
    "issue": 24,
    "full_idle": 24,
    "pipe_control": 24,
    "stall": 17,
    "stall_clear": 17,
    "empty_stall": 24,
    "retire": 24,
    "tag": 19,
    "tag_hold": 24,
    "late": 24,
    "no_stall": 24,
    "enqueue_overlap": 17,
    "done_at_e8": 18,
    "operand_hold": 19,
    "tag_wrap": 23,
}

COVERS = {
    "request_cover": (BOUNDED["request"], ["LKQ_READY_1_*", "LKQ_READY_2_*",
                                         "LKQ_READY_3_*", "LKQ_READY_4_*"]),
    "stall_cover": (BOUNDED["stall"], ["LKQ_STALL_1_exact_e8", "LKQ_STALL_1_late_e8",
                                     "LKQ_STALL_3_*", "PIPE_STALL_1_*"]),
    "stall_clear_cover": (BOUNDED["stall_clear"], ["LKQ_STALL_1_before_e8", "LKQ_STALL_2_*",
                                                 "PIPE_STALL_2_*"]),
    "tag_cover": (BOUNDED["tag"], ["LKQ_REQ_1_tag_zero", "LKQ_REQ_1_tag_one",
                                 "LKQ_REQ_1_tag_after_full"]),
    "tag_wrap_cover": (BOUNDED["tag_wrap"], ["LKQ_REQ_1_tag_wrap"]),
    "queue_cover": (19, ["LKQ_COND_*", "LKQ_ENQ_*", "LKQ_FULL_*", "LKQ_UNAVAIL_*",
                         "LKQ_GAP_*", "LKQ_EVT_*"]),
    "lock_cover": (17, ["LKQ_REQ_VALID_*", "LKQ_ENV_GNT_*", "LKQ_REQ_2_*", "LKQ_REQ_3_*",
                        "LKQ_DONE_*", "LKQ_NO_STALL_*", "PIPE_ONCE_*"]),
    "input_cover": (16, ["LKQ_ENV_PEND_*", "LKQ_ENV_NBR_*", "PIPE_CTL_*",
                         "PIPE_ENV_STEP_*", "PIPE_ENV_OPND_*"]),
    "pipeline_cover": (19, ["PIPE_STEP_*", "PIPE_ISS_*", "PIPE_EMPTY_*",
                            "PIPE_OPND_HOLD_*", "PIPE_NO_SPEC_*", "PIPE_IDLE_*", "LKQ_IDLE_1_*"]),
    "reset_cover": (20, ["LKQ_RST_*", "PIPE_RST_*", "LKQ_QUIESCE_*",
                         "PIPE_QUIESCE_*", "PIPE_ENV_QUIESCE_*", "LKQ_IDLE_2_*"]),
    **{f"control_cover_{group}": (3, ["PIPE_ENV_CTL_1_*"]) for group in range(4)},
}

DEFINES = {
    "reset": ["NO_ENV_GNT"],
    **{task: ["BOUNDED_WITNESSES"] for task in COVERS},
}
for group in range(4):
    DEFINES[f"control_cover_{group}"].append(f"COVER_CTL_GROUP={group}")
