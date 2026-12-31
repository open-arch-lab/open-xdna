"""Task selections for the ct_lsu port checker."""

PROOFS = {
    "reset_no_env": ["LSU_RST_PORTS"],
    "one_req": ["LSU_ONE_REQ"],
    "quiesce": ["LSU_QUIESCE"],
    "done_read": ["LSU_DONE_READ_*"],
    "done_write": ["LSU_DONE_WRITE_*"],
    "retry_lda": ["LSU_RETRY_LDA"],
    "retry_ldb": ["LSU_RETRY_LDB"],
    "retry_store": ["LSU_RETRY_STORE"],
    "retry_cv6": ["LSU_RETRY_CV6"],
    "retry_subword": ["LSU_RETRY_SUBWORD"],
    "void": ["LSU_VOID"],
    "commit": ["LSU_COMMIT", "LSU_COMMIT_TAG"],
    "order": ["LSU_ORDER"],
    "stall_south": ["LSU_STALL_SOUTH", "PIPE_STALL_SOUTH"],
    "stall_west": ["LSU_STALL_WEST", "PIPE_STALL_WEST"],
    "stall_north": ["LSU_STALL_NORTH", "PIPE_STALL_NORTH"],
    "stall_local": ["LSU_STALL_LOCAL", "PIPE_STALL_LOCAL"],
    "idle_interface": ["LSU_IDLE_INTERFACE"],
    "idle_packet_lda": ["LSU_IDLE_PACKET_LDA"],
    "idle_packet_ldb": ["LSU_IDLE_PACKET_LDB"],
    "idle_packet_store": ["LSU_IDLE_PACKET_STORE"],
    "idle_packet_cv6": ["LSU_IDLE_PACKET_CV6"],
    "idle_packet_subword": ["LSU_IDLE_PACKET_SUBWORD"],
    "idle_drain_lda": ["LSU_IDLE_DRAIN_LDA"],
    "idle_drain_ldb": ["LSU_IDLE_DRAIN_LDB"],
    "idle_drain_store": ["LSU_IDLE_DRAIN_STORE"],
    "idle_drain_cv6": ["LSU_IDLE_DRAIN_CV6"],
    "idle_drain_subword_south": ["LSU_IDLE_DRAIN_SUBWORD_SOUTH"],
    "idle_drain_subword_west": ["LSU_IDLE_DRAIN_SUBWORD_WEST"],
    "idle_drain_subword_north": ["LSU_IDLE_DRAIN_SUBWORD_NORTH"],
    "idle_drain_subword_local": ["LSU_IDLE_DRAIN_SUBWORD_LOCAL"],
    "idle_drain_subword_e9": ["LSU_IDLE_DRAIN_SUBWORD_E9"],
    "idle_drain_subword_e1_early": ["LSU_IDLE_DRAIN_SUBWORD_E1_EARLY"],
    "idle_drain_subword_e1_10": ["LSU_IDLE_DRAIN_SUBWORD_E1_10"],
    "idle_drain_subword_e1_11": ["LSU_IDLE_DRAIN_SUBWORD_E1_11"],
    "idle_drain_subword_e1_12": ["LSU_IDLE_DRAIN_SUBWORD_E1_12"],
    "idle_drain_subword_e1_13_plus": ["LSU_IDLE_DRAIN_SUBWORD_E1_13_PLUS"],
    "idle_drain_base": ["LSU_IDLE_DRAIN_BASE"],
    "idle_drain_quiesce": ["LSU_IDLE_DRAIN_QUIESCE"],
    "pipeline": ["LSU_WB_IDLE", "PIPE_NO_SPEC"],
}

# Cycle 0 is reset, cycle 1 issues, and E4/E5 first appear at 5/6.
# E10/E11 first appear at 11/12, or 12/13 after one held cycle.
# Clocked properties are observed on the next SBY step. Depth includes
# step zero. Early retries use extra cycles for delayed grants and older
# writes in the batch. The three same-bank handshakes can occur at 6/7/8.
# A normal read drains at 8, the three-write batch drops at 11, and E11
# completion first produces idle at 13. E7 appears at 8 and can hold twice.
BOUNDED = {
    "done_read": 15,
    "done_write": 16,
    "retry_lda": 13,
    "retry_ldb": 13,
    "retry_store": 13,
    "retry_cv6": 14,
    "retry_subword": 16,
    "void": 15,
    "commit": 15,
    "order": 11,
    "stall_south": 15,
    "stall_west": 15,
    "stall_north": 15,
    "stall_local": 15,
    "idle_interface": 15,
    # Access first reaches E5/E7/E11 at cycles 6/8/12. The packet
    # witness checks that cycle with no grant. BMC adds one spare cycle.
    "idle_packet_lda": 9,
    "idle_packet_ldb": 9,
    "idle_packet_store": 9,
    "idle_packet_cv6": 11,
    "idle_packet_subword": 15,
    # Idle rises one cycle after a write grant and two after a read
    # grant. Check cycles 7/9/13 for writes and 8 for reads, plus one.
    "idle_drain_lda": 11,
    "idle_drain_ldb": 11,
    "idle_drain_store": 10,
    "idle_drain_cv6": 12,
    "idle_drain_subword_south": 16,
    "idle_drain_subword_west": 16,
    "idle_drain_subword_north": 16,
    "idle_drain_subword_local": 16,
    "idle_drain_subword_e9": 16,
    "idle_drain_subword_e1_early": 16,
    "idle_drain_subword_e1_10": 16,
    "idle_drain_subword_e1_11": 16,
    "idle_drain_subword_e1_12": 16,
    "idle_drain_subword_e1_13_plus": 16,
    # Also check an empty pipeline and soft reset masking separately.
    "idle_drain_base": 9,
    "idle_drain_quiesce": 9,
    "pipeline": 12,
}

COVERS = {
    "cover_done": (16, ["LSU_DONE_*"]),
    "cover_retry": (16, ["LSU_RETRY_*", "LSU_VOID_*"]),
    "cover_commit": (15, ["LSU_COMMIT_*"]),
    "cover_order": (11, ["LSU_ORDER_*"]),
    "cover_stall": (15, ["LSU_STALL_*", "PIPE_STALL_*"]),
    "cover_idle": (15, ["LSU_IDLE_1_READ", "LSU_IDLE_1_DROPPED", "LSU_IDLE_1_UNAVAILABLE",
                        "LSU_IDLE_2_WAIT", "LSU_IDLE_2_REQUEST"]),
    "cover_idle_packet_e4": (BOUNDED["idle_packet_lda"], [
        "LSU_IDLE_1_PACKET_LDA", "LSU_IDLE_1_PACKET_LDB", "LSU_IDLE_1_PACKET_STORE",
    ]),
    "cover_idle_packet_cv6": (BOUNDED["idle_packet_cv6"], ["LSU_IDLE_1_PACKET_CV6"]),
    "cover_idle_packet_subword": (BOUNDED["idle_packet_subword"], ["LSU_IDLE_1_PACKET_SUBWORD"]),
    "cover_idle_drain_read": (BOUNDED["idle_drain_lda"], ["LSU_IDLE_1_DRAIN_LDA", "LSU_IDLE_1_DRAIN_LDB"]),
    "cover_idle_drain_store": (BOUNDED["idle_drain_store"], ["LSU_IDLE_1_DRAIN_STORE"]),
    "cover_idle_drain_cv6": (BOUNDED["idle_drain_cv6"], ["LSU_IDLE_1_DRAIN_CV6"]),
    "cover_idle_drain_subword_south": (BOUNDED["idle_drain_subword_south"], ["LSU_IDLE_1_DRAIN_SUBWORD_SOUTH"]),
    "cover_idle_drain_subword_west": (BOUNDED["idle_drain_subword_west"], ["LSU_IDLE_1_DRAIN_SUBWORD_WEST"]),
    "cover_idle_drain_subword_north": (BOUNDED["idle_drain_subword_north"], ["LSU_IDLE_1_DRAIN_SUBWORD_NORTH"]),
    "cover_idle_drain_subword_local": (BOUNDED["idle_drain_subword_local"], ["LSU_IDLE_1_DRAIN_SUBWORD_LOCAL"]),
    "cover_idle_drain_subword_e9": (BOUNDED["idle_drain_subword_e9"], ["LSU_IDLE_1_DRAIN_SUBWORD_E9"]),
    "cover_idle_drain_subword_e1_early": (
        BOUNDED["idle_drain_subword_e1_early"], ["LSU_IDLE_1_DRAIN_SUBWORD_E1_EARLY"],
    ),
    "cover_idle_drain_subword_e1_10": (
        BOUNDED["idle_drain_subword_e1_10"], ["LSU_IDLE_1_DRAIN_SUBWORD_E1_10"],
    ),
    "cover_idle_drain_subword_e1_11": (
        BOUNDED["idle_drain_subword_e1_11"], ["LSU_IDLE_1_DRAIN_SUBWORD_E1_11"],
    ),
    "cover_idle_drain_subword_e1_12": (
        BOUNDED["idle_drain_subword_e1_12"], ["LSU_IDLE_1_DRAIN_SUBWORD_E1_12"],
    ),
    "cover_idle_drain_subword_e1_13_plus": (
        BOUNDED["idle_drain_subword_e1_13_plus"], ["LSU_IDLE_1_DRAIN_SUBWORD_E1_13_PLUS"],
    ),
    "cover_idle_drain_base": (BOUNDED["idle_drain_base"], ["LSU_IDLE_1_DRAIN_BASE", "LSU_IDLE_2_DRAIN_QUIESCE"]),
    "cover_pipeline": (12, ["LSU_WB_IDLE_*", "PIPE_NO_SPEC_*"]),
    "cover_reset": (15, ["LSU_RST_*"]),
    "cover_small": (12, ["LSU_ONE_REQ_*", "LSU_QUIESCE_*"]),
}

DEFINES = {"reset_no_env": ["NO_ENV_ASSUME"]}
