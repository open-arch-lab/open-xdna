"""First-batch cases and cycle-pattern coverage for ct_lsu."""

from ct_lsu_part1_common import LOCAL, Trial, matches
from ct_lsu_part1_data import (
    LOAD_WIDTH, STORES, alignment, neighbors, req_valid, request_read, scalar_wb,
    subword_distance, subword_position, subword_source, supported_controls, unavailable, unavailable_subword,
    vector_wb, visibility, windows, write_family,
)
from ct_lsu_part1_pipeline import operand_request, pipeline_cases, store_lifetime
from ct_lsu_part1_protocol import (
    adjacent_retry, advancing_bubbles, bank_pair, bubble_grants, independent, initial_matrix, long_wait, ordered,
    random_denial, retry, subword_before_load, void, write_collisions,
)
from ct_lsu_stimulus import Driver, collision_packets, random_packet


def cases():
    yield "LSU_ENV_GNT_1_IMMEDIATE", retry, (0,)
    yield "LSU_ENV_GNT_2_RANDOM_DENIAL", random_denial, ()
    yield "LSU_ENV_GNT_3_LONG_DENIAL", retry, (40,)
    for gnt in ("DENY", "GRANT"):
        for step in ("HOLD", "ADVANCE"):
            yield (f"LSU_ENV_GNT_4_STALL_{gnt}_{step}", initial_matrix, (),
                   dict(initial_step=False, granted=gnt == "GRANT", hold_after=step == "HOLD"))
    for stage in (5, 6):
        yield f"LSU_ENV_RD_1_RETURN_E{stage}", retry, (0,), dict(held=1 if stage == 5 else 0)
    for n in range(8):
        yield f"LSU_ENV_NBR_1_BITMAP_{n}", neighbors, (n,), dict(nbr=n)
    for name in ("READ", "WRITE", "IDLE"):
        yield f"LSU_REQ_VALID_1_{name}", req_valid, (name,)
    for name, kind in (("1_SUBWORD_COLLISION", "SUBWORD"), ("2_CV6_COLLISION", "CV6"),
                       ("3_THREE_WRITES", "THREE"), ("4_UNAVAILABLE_WINNER", "UNAVAILABLE")):
        yield f"LSU_DROP_{name}", write_collisions, (kind,)
    for width in LOAD_WIDTH:
        yield f"LSU_ALIGN_1_LOW_BITS_{width}", alignment, (width,)
    for n in range(8):
        yield f"LSU_DIR_1_WINDOWS_{n}", windows, (n,)
    for n in range(3):
        yield (f"LSU_UNAVAIL_1_MISSING_NBR_{n}", unavailable, (0x40010 + (n << 16), "Q"),
               dict(nbr=7 ^ (1 << n)))
    for name, addr in (("FIRST", 0x80000), ("LAST", 0xFFFFF)):
        yield f"LSU_UNAVAIL_2_HIGH_ADDRESS_{name}", unavailable, (addr, "W")
    yield "LSU_UNAVAIL_3_SUBWORD", unavailable_subword, (), dict(nbr=6)
    for bank in range(32):
        yield f"LSU_BANK_1_ALL_{bank}", bank_pair, (bank,)
    for half in range(2):
        yield f"LSU_BANK_2_WIDE_HALVES_{half}", bank_pair, (half,), dict(wide=True)
    triple = (LOCAL, 0x54010, 0x68000)
    yield "LSU_DONE_1_TOGETHER", independent, (triple, ((0, 1, 2),)), dict(store=True)
    yield "LSU_DONE_1_STAGGERED", independent, (triple, ((0,), (1,), (2,))), dict(store=True)
    yield "LSU_DONE_2_HELD_AFTER", store_lifetime, ("W",), dict(held=4)
    for count in range(1, 5):
        yield f"LSU_RETRY_1_COUNT_{count}", retry, (count,)
    yield "LSU_RETRY_2_OTHER_DONE", independent, ((LOCAL, 0x74010, 0), ((0,), (), (1,))), dict(a_op="Q")
    yield "LSU_FIRST_1_ACCESS_BUSY", adjacent_retry, (LOCAL, 0x74010)
    yield "LSU_FIRST_1_LONG_WAIT", long_wait, ()
    yield "LSU_FIRST_1_VOID_SEEN", void, (1,)
    yield "LSU_FIRST_1_ORDER", ordered, ((0, 1),)
    yield "LSU_FIRST_2_BUBBLE_GRANTS", bubble_grants, ()
    yield "LSU_FIRST_2_ADVANCING_BUBBLES", advancing_bubbles, ()
    for gnt in ("DENY", "GRANT"):
        for step in ("HOLD", "STEP"):
            yield (f"LSU_COMMIT_1_ADVANCE_MATRIX_{gnt}_{step}", initial_matrix, (),
                   dict(initial_step=step == "STEP", granted=gnt == "GRANT"))
    yield "LSU_COMMIT_2_RETRY", retry, (3,)
    yield "LSU_VOID_1_READ", void, (0,)
    yield "LSU_VOID_1_WRITE", void, (0,), dict(store=True)
    yield "LSU_VOID_2_SAME_CYCLE", void, (4,)
    for name, roles in (("LDA_LDB", (0, 1)), ("LDA_ST", (0, 2)), ("LDB_ST", (1, 2))):
        yield f"LSU_ORDER_1_PAIRS_{name}", ordered, (roles,)
    yield "LSU_ORDER_1_ALL", ordered, ((0, 1, 2),), dict(addrs=(LOCAL + 4,) * 3)
    yield "LSU_ORDER_2_SUBWORD_BEFORE_LOAD", subword_before_load, ()
    yield "LSU_ORDER_3_WIDE_BRIDGE", ordered, ((0, 1, 2),), dict(bridge=True)
    yield "LSU_ORDER_4_VOID_PREDECESSOR", ordered, ((0, 1),), dict(void_first=True)
    yield "LSU_ONE_REQ_1_PER_CHANNEL", adjacent_retry, ()
    for n in range(4):
        yield f"LSU_STALL_1_DIRECTION_{n}", retry, (1,), dict(direction=n)
        yield f"PIPE_STALL_1_ALONE_{n}", retry, (1,), dict(direction=n)
    yield "LSU_STALL_2_MULTIPLE", independent, ((0x40000, 0x68000, 0), ((), (0,), (1,))), dict(a_op="Q")
    yield "LSU_STALL_3_OTHER_REASON", retry, (1,), dict(held=2)
    for label, op, n in (("E5", "W", 1), ("CV6", "CV6", 2), ("SUBWORD", "S8", 6)):
        for name, variant, start in (("SAME_ADDRESS", "same", int(op == "S8")),
                                     ("SAME_ADDRESS_BUBBLES", "same bubbles", 2),
                                     ("PARTIAL_OVERLAP", "partial", 0),
                                     ("PARTIAL_OVERLAP_BUBBLES", "partial bubbles", 2)):
            yield f"LSU_VISIBLE_1_{name}_{label}", visibility, (op, variant, range(start, n + 2))
        yield f"LSU_VISIBLE_2_DELAY_{label}", visibility, (op, "delay", (n - 1, n))
    for width, op in (("B8", "U8"), ("B16", "U16"), ("B32", "W"), ("Q", "Q"),
                      ("V128", "V128"), ("V256", "V256"), ("RAW", "RAW")):
        lanes = (0, 1) if op in ("V128", "V256", "RAW") else (0,)
        yield f"LSU_REQ_1_READ_{width}", request_read, (op, lanes)
    for op in STORES:
        yield f"LSU_REQ_1_WRITE_{op}", write_family, (op, range(4))
        yield f"LSU_WDATA_1_SOURCE_{op}", write_family, (op, (3,), True)
    yield "LSU_WDATA_2_APPLICATION", operand_request, ("W",)
    yield "LSU_WDATA_2_ACCESS", operand_request, ("Q",)
    for pos in range(4):
        yield f"LSU_SUBWORD_1_BYTE_{pos}", subword_position, ("S8", pos)
    for pos in range(2):
        yield f"LSU_SUBWORD_1_HALFWORD_{pos}", subword_position, ("S16", pos)
    for gap in range(1, 7):
        yield f"LSU_SUBWORD_2_DISTANCE_{gap}", subword_distance, (gap,)
    yield "LSU_SUBWORD_3_E7_SOURCE", subword_source, ()
    for offset in range(32):
        yield f"LSU_WB_S_1_WORD_{offset}", scalar_wb, ("W", (offset,), (0x09ABCDEF, 0x89ABCDEF), 31)
    for op in ("S8", "U8"):
        yield f"LSU_WB_S_1_BYTE_{op}", scalar_wb, (op, range(32), (0x7F, 0x80), 5)
    for op in ("S16", "U16"):
        yield f"LSU_WB_S_1_HALFWORD_{op}", scalar_wb, (op, range(32), (0x7FFF, 0x8000), 6)
    for op, dest in (("V128", dict(file=0, idx=3, mask=1)), ("V256", dict(file=0, idx=4, mask=2))):
        yield f"LSU_WB_V_1_OP_{op}", vector_wb, (op, (0, 1)), dict(dest=dest)
    yield "LSU_WB_V_1_OP_Q", vector_wb, ("Q", (0,)), dict(dest=dict(file=1, idx=3, mask=1))
    halves = int.from_bytes(bytes([0x12] * 16 + [0xA6] * 16), "little")
    for n in range(2):
        yield f"LSU_WB_V_2_HALVES_{n}", vector_wb, ("V128", (1,), n * 16, halves)
    for n, lane in enumerate(("LDA", "LDB")):
        yield f"LSU_RAW_1_V256_{lane}", vector_wb, ("V256", (n,), 0x4010)
        yield f"LSU_RAW_2_RAW_{lane}", vector_wb, ("RAW", (n,), 0x4010)
    yield "LSU_ST_PEND_3_DROP", write_collisions, ("SUBWORD",), dict(hold=2)
    yield "LSU_IDLE_1_FINAL_DROPPED", write_collisions, ("SUBWORD",)
    yield "LSU_IDLE_1_FINAL_UNAVAIL", unavailable, (0x80000, "W")
    yield "PIPE_ENV_CTL_1_CONTROL_TYPES", supported_controls, ()
    yield from pipeline_cases()


# A label selects a candidate only. Every recorded cycle must match the candidate's pin predicates.
checks_by_trace = {}


def directed(ports):
    checks_by_trace.clear()
    for name, run, args, *options in cases():
        checks = []
        kwargs = options[0].copy() if options else {}
        trial = Trial(ports, checks, nbr=kwargs.pop("nbr", 7))
        checks_by_trace["part1 " + name] = (name, trial)
        yield name, run(trial, *args, **kwargs)


def sample(cycles, hit):
    entry = checks_by_trace.get(cycles[0]["label"]) if cycles else None
    if entry is not None:
        name, trial = entry
        if matches(cycles, trial.checks) and all(check(cycles) for check in trial.witnesses):
            hit(name)


def random_trace(ports, rng):
    d = Driver(ports, rng)
    yield from d.reset(nbr=rng.randrange(8))
    queue = []
    offered = None
    for cycle in range(3400):
        if cycle % 57 == 0:
            offer_rate = rng.choice((0.35, 0.75, 1.0))
            hot = rng.randrange(0x40000, 0x80000, 32)
        if cycle % 43 == 0:
            grant_rate = rng.choice((0.15, 0.5, 0.8, 1.0))
        if cycle % 67 == 0:
            hold_rate = rng.choice((0.0, 0.1, 0.35))
        if rng.random() < 0.012:
            yield from d.reset(nbr=rng.randrange(8), grant=grant_rate, peer_reset=rng.random() < 0.5)
            offered, queue = None, []
        elif rng.random() < 0.006:
            yield from d.soft_reset(rng.choice((4, 7)), grant=grant_rate)
            offered, queue = None, []
        else:
            if offered is None:
                if not queue and rng.random() < 0.045:
                    queue = collision_packets(d, hot)
                if queue:
                    offered = queue.pop(0)
                elif rng.random() < offer_rate:
                    offered = random_packet(d, hot)
            yield from d.tick(offered, grant=grant_rate, advance=rng.random() >= hold_rate,
                              long_wait=rng.random() < 0.17)
            if d.inputs["pipe_i"]["iss"]:
                offered = None
    yield from d.drain()
    yield from d.reset()
