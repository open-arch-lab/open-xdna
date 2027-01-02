"""Closed-loop stimulus and port-level coverage for ct_ifetch."""

import os
import random
from dataclasses import dataclass, field

from ct_ifetch_env import Stream, block_distance
from ct_ifetch_model import PC_MASK, ROW_MASK, packet_length

POINTS = {
    "IF_ENV_ISS_1": "consecutive D packets issued in consecutive cycles",
    "IF_ENV_ISS_2": "issue, interrupt issue at a valid D packet, and resume",
    "IF_ENV_ISS_3": "hold a valid packet for at least 20 cycles and resume",
    "IF_ENV_PM_1": "a full-speed epoch with several delivered packets",
    "IF_ENV_PM_2": "one isolated ready-low cycle with a request pending",
    "IF_ENV_PM_3": "several consecutive ready-low cycles with a request pending",
    "IF_ENV_JUMP_2": "two branch packets exactly six issued packets apart",
    "IF_ENV_ZOL_1_FLUSH": "only clause 1 permits the update, then fetch restarts after the required flush",
    "IF_ENV_ZOL_1_KEEP": "only clause 2 permits the update, with issue and continued delivery",
    "IF_ENV_ZOL_1_OLD_NEAR": "only the old end misses the block limit by one, then flush",
    "IF_ENV_ZOL_1_NEW_NEAR": "only the new end misses the block limit by one, then flush",
    "IF_ENV_ZOL_4": "the new loop end is below A and the modular distance permits retention",
    "IF_ENV_ZOL_4_WRAP": "the minimum distance crosses the 20-bit address boundary",
    "IF_ENV_ZOL_5_FLUSH_JUMP": "A is the first issued target packet after a flush with jump",
    "IF_ENV_ZOL_5_JUMP": "A is the first issued target packet after a standalone jump",
    "IF_ENV_SLOT_1": "the loop end is issued immediately after the last slot",
    "IF_ENV_SLOT_2": "the branch packet is issued immediately after the loop end",
    "IF_SEQ_3": "a delivered packet crosses a program row",
    "IF_SEQ_6": "loop exit followed by two sequential packets",
    "IF_SEQ_7": "a sequential edge wraps the 20-bit PC",
    "IF_FLUSH_2": "a previous request returns on the flush cycle",
    "IF_FLUSH_2_ACCEPT": "a request accepted on the flush cycle returns in the next cycle",
    "IF_FLUSH_3": "back-to-back flushes, followed by delivery from the second PC",
    "IF_FLUSH_3_REPLACE_JUMP": "the second flush supersedes a pending branch and supplies its own",
    "IF_FLUSH_5": "a flush restarts at the row of the current request",
    "IF_FLUSH_6": "an observed old row is refetched with changed bytes after flush",
    "IF_JUMP_4": "loop-start data on the old path returns before a standalone jump",
    "IF_ZOL_NEW_1_EMPTY": "D empty and no unused returned row at the update, then delivery resumes",
    "IF_ZOL_NEW_1_HALF": "one future row at the update during a D stall, then delivery resumes",
    "IF_ZOL_NEW_1_FULL": "a full window at the update during a D stall, then delivery resumes",
    "IF_ZOL_NEW_2": "change the end at a full window to exactly the minimum distance from A",
    "IF_ZOL_NEW_3": "change loop state on three consecutive cycles and continue delivery",
    "IF_ZOL_NEW_3_LAST_COUNT": "three distinct consecutive count writes end in 1 and the loop exits",
    "IF_ZOL_NEW_4_INCREASE": "change only the count from 1 to a larger value and take the loop edge",
    "IF_ZOL_NEW_4_DECREASE": "change only the count from above 1 to 1 and exit the loop",
    "IF_ZOL_NEW_5": "reach a changed loop end and take the new back edge",
    "IF_ZOL_NEW_5_LS_ONLY": "change only the loop start and reach it after the unchanged end",
    "IF_ZOL_NEW_5_FULL_RATE": "reach the new aligned loop end and loop back without a bubble or stall",
    "IF_ZOL_NEW_5_PASS_OLD": "pass the superseded end sequentially with a non-unit count",
    "IF_ZOL_NEW_6": "change loop state while a D packet remains held, then release and continue",
    "IF_ZOL_NEW_7": "continue after an update and then deliver the target of a new jump",
    "IF_SET_LC_1": "set only the count while issuing, followed by another issue on the next cycle",
    "IF_SET_LC_2_FLUSH": "set_lc and flush clear D and link on the next cycle",
    "IF_SET_LC_2_JUMP": "set_lc and jump retain the stalled D packet and clear the old link",
    "IF_SET_LC_2_ALL": "set_lc with both redirects clears D and link on the next cycle",
    "IF_SET_LC_3": "a standalone set_lc preserves a valid link and its PC on the next cycle",
    "IF_ALIGN_ANY_2_PC_BIT0": "an odd flush PC delivers its even packet and a successor",
    "IF_ALIGN_ANY_2_TARGET_BIT0": "an odd jump target delivers its even packet and a successor",
    "IF_ALIGN_ANY_2_LS_BIT0": "a loop back to an odd ls delivers the corresponding even packet",
    "IF_ALIGN_ANY_2_LE_BIT0": "execution continues past the even address below an odd le with lc other than one",
    "IF_PM_WRAP_1": "sequential 0x3FFE to 0x4000 with wrapped memory row",
    "IF_PM_WRAP_2": "a delivered jump target above 16 KiB with wrapped memory row",
    "IF_LINK_1": "a cross-row last slot with its link observable",
    "IF_LINK_FREE_1": "link is available during a multi-cycle penultimate-slot stall",
    "IF_REQ_SPEC_1": "consecutive requests change address without previous acceptance",
    "IF_REQ_SPEC_2": "an accepted and returned row is discarded on a new epoch before use",
    "IF_REQ_IDLE_1": "at least four idle cycles after reset before any flush",
    "IF_REQ_IDLE_2": "request stops during a valid D stall of more than 20 cycles",
    "IF_RST_1": "a read in flight arrives in the first reset cycle and reset clears D, link, and request",
    "IF_RST_1_SOFT_FIRST_ACCEPT": "a read accepted in the first core reset cycle returns during reset",
    "IF_RST_1_TILE_FIRST_CANCEL": "tile reset cancels a read offered in its first cycle",
    "IF_RST_1_RESTART": "old reads arrive during reset and fetching restarts from a different row",
    "IF_RST_2": "reset with a held D packet and a saturated future-row window",
    "IF_LAT_CARRY_2": "an early jump target is the loop end and its successor is delivered",
    "IF_LAT_LE_1": "an aligned loop end lies inside a delivered 16-byte packet with a successor",
    "IF_LAT_LE_2": "a jump completes after delivering a packet containing an aligned loop end",
    "IF_LAT_LINK_1": "all slots are 16-byte packets and their link is visible",
    "IF_LAT_LINK_2": "the link is seen while the penultimate slot is held",
    "IF_LAT_STALL_2": "three consecutive issued packets stall separately",
}

for prefix, choices in {
    "IF_ENV_ZOL_2": ("LS", "LE", "SET_LC", "LS_LE", "LS_SET_LC", "LE_SET_LC", "LS_LE_SET_LC"),
    "IF_ENV_ZOL_3": ("OLD_LIMIT", "OLD_FAR", "NEW_LIMIT", "NEW_FAR"),
    "IF_SEQ_1": ("LAST_SLOT", "MORE_SLOTS", "LOOP_BACK", "SEQUENTIAL"),
    "IF_SEQ_4": ("ONE", "TWO", "MANY"),
    "IF_SEQ_5": ("ZERO", "ONE", "TWO", "LARGE"),
    "IF_FLUSH_1": ("EMPTY", "HALF", "FULL"),
    "IF_JUMP_1": ("VALID", "EMPTY"),
    "IF_JUMP_2": ("ALL_PRESENT", "SOME_MISSING"),
    "IF_JUMP_3": ("FORWARD", "BACKWARD", "SELF"),
    "IF_D_HOLD_1": ("ONE", "MULTIPLE"),
    "IF_D_HOLD_2": ("JUMP", "FLUSH"),
    "IF_D_NEXT_1": ("READY", "BUBBLE"),
    "IF_LINK_3": ("FLUSH_JUMP", "FLUSH_ONLY"),
    "IF_REQ_IDLE_3": ("WAIT", "JUMP"),
    "IF_LAT_FLUSH_1": ("CROSS", "ONE_ROW"),
    "IF_LAT_SEQ_1": ("SHORT", "WIDE_ALIGNED", "WIDE_UNALIGNED", "MIXED"),
    "IF_LAT_ZOL_1": ("ONE", "TWO", "MULTI_ROW"),
    "IF_LAT_JUMP_1": ("ALIGNED", "UNALIGNED"),
    "IF_LAT_JUMP_2": ("ALIGNED", "UNALIGNED"),
    "IF_LAT_CARRY_1": ("SAME_ROW", "NEXT_ROW"),
    "IF_LAT_STALL_1": ("ONE", "TWO", "LONG"),
    "IF_LAT_WAIT_1": ("FIRST", "SEQ", "JUMP", "LOOP"),
}.items():
    for choice in choices:
        POINTS[f"{prefix}_{choice}"] = choice.lower().replace("_", " ")

for prefix in ("IF_ENV_JUMP_1", "IF_FLUSH_4", "IF_LINK_2", "IF_LAT_LINK_3"):
    for slots in range(1, 5):
        POINTS[f"{prefix}_SLOTS_{slots}"] = f"{slots} issued slots and their observable result"

for length in range(2, 17, 2):
    POINTS[f"IF_SEQ_2_LENGTH_{length}"] = f"delivered packet of {length} bytes"

for offset in range(0, 16, 2):
    POINTS[f"IF_LAT_FLUSH_2_OFFSET_{offset}"] = f"first packet at row offset {offset}"
    for field_name in ("PC", "TARGET", "LS", "LE"):
        POINTS[f"IF_ALIGN_ANY_1_{field_name}_{offset}"] = f"{field_name} used at row offset {offset}"
    if offset:
        for field_name in ("LS", "LE"):
            POINTS[f"IF_LAT_ZOL_2_{field_name}_{offset}"] = f"loop edge with {field_name} at row offset {offset}"


def queue_depth():
    for assignment in os.environ.get("PARAMS", "").split():
        name, _, value = assignment.partition("=")
        if name == "FQ_DEPTH":
            return int(value, 0)
    return 2


POINTS[f"IF_LAT_STALL_3_DEPTH_{queue_depth()}"] = "stall and deliver a successor at the configured depth"
POINTS[f"IF_ZOL_NEW_8_DEPTH_{queue_depth()}"] = "deliver after a retained update at the configured depth"
EXCLUDED = {}


class Program:
    """Program storage with selectable packet prefixes at halfword boundaries."""

    def __init__(self, rng, pattern="mixed"):
        prefix = {"short": 1, "wide": 0}.get(pattern)
        self.rows = [
            sum(self.halfword(rng, prefix, pattern) << (16 * lane) for lane in range(8))
            for _ in range(ROW_MASK + 1)
        ]

    @staticmethod
    def halfword(rng, prefix, pattern):
        if prefix is None:
            prefix = rng.choice((1, 9, 5)) if pattern == "small" else rng.randrange(16)
        return (rng.getrandbits(12) << 4) | prefix

    def length(self, pc):
        word = self.rows[(pc >> 4) & ROW_MASK]
        return packet_length(word >> (8 * (pc & 15)))

    def successor(self, pc):
        return (pc + self.length(pc)) & PC_MASK

    def walk(self, pc, count):
        for _ in range(count):
            yield pc
            pc = self.successor(pc)


class Driver:
    """Connect a packet consumer and one-cycle program-memory reads to the DUT."""

    def __init__(self, ports, rng, pattern="mixed", ls=0, le=0):
        self.ports, self.rng = ports, rng
        self.stream = Stream()
        self.memory = Program(rng, pattern)
        self.ls, self.le = ls, le
        self.response = None
        self.clocked = False

    def cycle(self, *, issue=True, ready=True, reset=False, soft=False, tile_start=False,
              flush=None, target=None, slots=1, lc=1, set_lc=False, branch=None, rewrite=None):
        # IF_COMB: D and PM request are register-derived and can be read before driving.
        pins = self.ports.now()
        command = self.ports.random(self.ports.inputs["fcmd_i"], self.rng)
        command["flush"], command["jump"] = int(flush is not None), int(target is not None)
        command["set_lc"] = int(set_lc)
        if flush is not None:
            command["pc"] = flush
        if target is not None:
            command.update(target=target, slots=slots)
        if command["flush"] or command["jump"] or set_lc:
            command["lc"] = lc
        ready = bool(ready and not tile_start)
        if rewrite is not None:
            # PM_GRANT / PM_CFG_WR: a write uses the port for this cycle.
            ready = False
        inputs = self.ports.idle(
            rst_n=int(not reset), fcmd_i=command, ls_i=self.ls, le_i=self.le,
            iss_i=int(issue and not reset and flush is None and pins["d_pkt_o"]["valid"]),
            pm_rdy_i=int(ready), pm_rvalid_i=int(self.response is not None),
            pm_rdata_i=self.rng.getrandbits(128) if self.response is None else self.response,
        )
        self.ports.program_memory = self.memory
        self.ports.branch_pc = branch
        self.ports.pm_tile_reset = reset and not soft
        self.ports.pm_write = rewrite
        actual = yield inputs
        self.response = None
        if (self.clocked and (not reset or soft) and ready and actual["pm_req_o"]):
            self.response = self.memory.rows[actual["pm_addr_o"]]
        if rewrite is not None:
            row, word = rewrite
            self.memory.rows[row] = word
        self.clocked = True
        self.stream.advance(inputs, actual["d_pkt_o"])
        return actual

    def reset(self, count=2, soft=False):
        for beat in range(count):
            yield from self.cycle(reset=True, soft=soft, tile_start=not soft and beat > 0)
        if not soft:
            yield from self.cycle(tile_start=True)

    def slots_ok(self, pc, slots):
        return pc is not None and self.le not in self.memory.walk(pc & ~1, slots)


class RandomControl:
    """Change the independent producer/consumer rates in bursts."""

    def __init__(self, rng):
        self.rng = rng
        self.ready_left = self.issue_left = self.command_left = self.update_left = 0
        self.block_ready = self.block_issue = 0

    def cycle(self):
        rng = self.rng
        if not self.ready_left:
            self.ready_rate = rng.choice((1, 1, 1, 0.85, 0.55, 0.2))
            self.ready_left = rng.randrange(35, 190)
        if not self.issue_left:
            self.issue_rate = rng.choice((1, 1, 1, 0.8, 0.45, 0.15))
            self.issue_left = rng.randrange(30, 180)
        if not self.command_left:
            self.command_rate = rng.choice((0.008, 0.02, 0.05, 0.13, 0.28))
            self.command_left = rng.randrange(50, 200)
        if not self.update_left:
            self.update_rate = rng.choice((0, 0.03, 0.12, 0.3, 0.6))
            self.update_left = rng.randrange(40, 160)
        self.update_left -= 1
        self.ready_left -= 1
        self.issue_left -= 1
        self.command_left -= 1
        if not self.block_ready and rng.random() < 0.009:
            self.block_ready = rng.randrange(2, 19)
        if not self.block_issue and rng.random() < 0.013:
            self.block_issue = rng.randrange(2, 44)
        ready = not self.block_ready and rng.random() < self.ready_rate
        issue = not self.block_issue and rng.random() < self.issue_rate
        self.block_ready = max(0, self.block_ready - 1)
        self.block_issue = max(0, self.block_issue - 1)
        return ready, issue, rng.random() < self.command_rate


def address(rng):
    return rng.choice((rng.randrange(1 << 19) * 2, rng.randrange(512) * 2,
                       rng.randrange(1 << 16) * 16, 0x3FF0 + 2 * rng.randrange(16),
                       (1 << 20) - 32 + 2 * rng.randrange(16)))


def loop_count(rng):
    return rng.choice((0, 1, 1, 2, 3, 4, rng.getrandbits(32)))


def update_loop(driver, limit):
    """IF_ENV_ZOL (2): bias new ends towards reachable packet boundaries."""
    rng = driver.rng
    anchor = driver.stream.anchor
    change = rng.randrange(1, 8)
    if change & 2:
        # Even a stream of 2-byte packets reaches the minimum block in 8*limit steps.
        ends = [pc for pc in driver.memory.walk(anchor, 8 * limit + 12)
                if block_distance(pc, anchor) >= limit]
        behind = (anchor - 16 * rng.randrange(1, 5)) & PC_MASK
        driver.le = rng.choice((ends[0], ends[0], ends[1], rng.choice(ends[:12]), behind))
        if rng.random() < 0.05:
            driver.le |= 1
    if change & 1:
        driver.ls = rng.choice((address(rng), anchor, driver.le & ~1, driver.le & ~15))
        driver.ls |= int(rng.random() < 0.1)
    if change & 4:
        return dict(set_lc=True, lc=rng.choice((1, 2, 3, loop_count(rng))))
    return {}


def random_trace(ports, rng):
    """Mix continuous execution, contention, redirects, and resets at arbitrary cycles."""
    address_bits = random.Random()
    address_bits.setstate(rng.getstate())
    limit = ports.params["FQ_DEPTH"] + 4
    for pattern in ("mixed", "short", "wide", "small", "mixed"):
        driver = Driver(ports, rng, pattern, ls=address(rng), le=address(rng))
        rates = RandomControl(rng)
        yield from driver.reset(2, soft=False)
        reset_left = 0
        soft = False
        recover_tile = False
        zol_flush = None
        for _ in range(1200):
            stream = driver.stream
            ready, issue, command = rates.cycle()
            packet = ports.now()["d_pkt_o"]
            if not reset_left and rng.random() < 0.003:
                reset_left = rng.randrange(2, 6)
                soft = bool(rng.getrandbits(1))
                recover_tile = not soft
            if reset_left:
                yield from driver.cycle(ready=ready, reset=True, soft=soft,
                                        tile_start=not soft, flush=zol_flush)
                zol_flush = None
                reset_left -= 1
                continue
            if recover_tile:
                yield from driver.cycle(tile_start=True)
                recover_tile = False
                continue
            args = dict(issue=issue, ready=ready)
            if zol_flush is not None:
                args.update(flush=zol_flush, lc=loop_count(rng))
                zol_flush = None
            elif (not stream.started and rng.random() < 0.24) or (stream.started and command):
                action = rng.random()
                slots = rng.randrange(1, 5)
                start = packet["pc"] if packet["valid"] else stream.next_pc
                if not stream.started or action < 0.34:
                    pc = rng.choice((address(rng), address(rng), driver.ls,
                                     start if start is not None else address(rng)))
                    args.update(flush=pc, lc=loop_count(rng))
                    if rng.random() < 0.48 and driver.slots_ok(pc, slots):
                        args.update(target=address(rng), slots=slots)
                    elif stream.started and rng.random() < 0.1:
                        row = (pc >> 4) & ROW_MASK
                        word = driver.memory.rows[row] ^ (rng.getrandbits(12) << 4)
                        args.update(rewrite=(row, word))
                elif action < 0.56:
                    ls = address(rng)
                    le = list(driver.memory.walk(ls, rng.choice((1, 1, 2, 5, 9, 19))))[-1]
                    change = rng.randrange(3)
                    if change != 0:
                        driver.ls = ls | int(address_bits.random() < 0.10)
                    if address_bits.random() < 0.05:
                        le |= 1
                    pending = driver.memory.walk(start, stream.to_issue) if start is not None else ()
                    if change != 1 and le not in pending:
                        driver.le = le
                    if rng.random() < 0.3:
                        args.update(set_lc=True, lc=loop_count(rng))
                    args["issue"] = False
                    zol_flush = rng.choice((driver.ls, driver.ls, address(rng)))
                elif not stream.to_issue and driver.slots_ok(start, slots):
                    # Choose a branch only when the two immediately preceding
                    # issued PCs cannot be a loop end (branch and first slot).
                    if driver.le not in stream.issued and stream.issued:
                        local = list(driver.memory.walk(start, slots + 2))[-1]
                        args.update(target=rng.choice((address(rng), start, start & ~15, local)),
                                    slots=slots, lc=loop_count(rng),
                                    branch=stream.issued[0])
                if stream.started and ("flush" in args or "target" in args) and rng.random() < 0.25:
                    # A simultaneous redirect can only use IF_ENV_ZOL (1).
                    args.update(set_lc=True, issue=False)
                    zol_flush = rng.choice((driver.ls, address(rng)))
            elif (stream.anchor is not None and block_distance(driver.le, stream.anchor) >= limit
                  and rng.random() < rates.update_rate):
                args.update(update_loop(driver, limit))
            for field in ("flush", "target"):
                if field in args and address_bits.random() < 0.10:
                    args[field] |= 1
            yield from driver.cycle(**args)
        while reset_left:
            yield from driver.cycle(reset=True, soft=soft, tile_start=not soft)
            reset_left -= 1
        if zol_flush is not None:
            yield from driver.cycle(flush=zol_flush, ready=False)
        yield from driver.reset(2, soft=True)
    yield from random_loop_edges(Driver(ports, rng, "wide"), limit)


def random_loop_edges(driver, limit):
    """Give nearby loop decisions time to become visible before the next redirect."""
    rng = driver.rng
    yield from driver.reset(2, soft=True)
    for _ in range(42):
        start = rng.choice((address(rng), address(rng), rng.getrandbits(20))) & ~15
        fill = rng.choice(("empty", "half", "full", "full", "run", "run", "run"))
        distance = rng.choice((limit, limit, limit + 1, limit + 3))
        if fill == "full":
            distance = limit
        end = (start + 16 * distance) & PC_MASK
        driver.ls = (start + 16 * rng.randrange(4)) & PC_MASK
        driver.le = (end + 32) & PC_MASK if fill == "full" else rng.choice((end, end, (end + 32) & PC_MASK))
        old = rng.choice((1, 1, 1, 2, 3, 0xFFFFFFFF))
        yield from driver.cycle(issue=False)
        yield from driver.cycle(flush=start, lc=old)

        # Issue A, then either run freely or hold the next packet. Limit PM
        # grants to A alone for empty, or A, D and one future row for half.
        grants = {"empty": 1, "half": 3}.get(fill)
        hold = rng.randrange(10, 19) if fill in ("half", "full") else 0
        for _ in range(32):
            pins = driver.ports.now()
            offset = (pins["pm_addr_o"] - (start >> 4)) & ROW_MASK if pins["pm_req_o"] else 0
            ready = grants is None or offset < grants
            if driver.stream.anchor is not None:
                if not hold:
                    break
                hold -= 1
            yield from driver.cycle(ready=ready, issue=driver.stream.anchor is None)
        if driver.stream.anchor != start:
            continue
        driver.le = end
        if rng.random() < 0.25:
            driver.ls = address(rng)
        count = rng.choice((2, 3, 4, 0xFFFFFFFF)) if old == 1 else 1
        yield from driver.cycle(set_lc=True, lc=count, issue=fill == "run", ready=grants is None)
        yield from run_cycles(driver, distance + rng.randrange(8, 15))
    yield from driver.reset(2, soft=True)


def run_cycles(driver, count, **signals):
    for _ in range(count):
        yield from driver.cycle(**signals)


def wait_packet(driver, pc=None, **signals):
    """Find a D packet without assuming a particular fetch pipeline latency."""
    for _ in range(32):
        packet = driver.ports.now()["d_pkt_o"]
        if packet["valid"] and (pc is None or packet["pc"] == pc):
            return True
        yield from driver.cycle(**signals)
    return False


def issue_packets(driver, count, **signals):
    for _ in range(count):
        if not (yield from wait_packet(driver, **signals)):
            return
        yield from driver.cycle(**signals)


def flush_cases(driver):
    # Empty, one returned future row, and a saturated D stall before flush.
    start = 0x180
    yield from driver.cycle(flush=start, ready=False)
    yield from driver.cycle(flush=start + 0x100, ready=False)
    yield from run_cycles(driver, 14)
    for fill in ("partial", "full"):
        yield from driver.cycle(flush=start)
        for _ in range(24):
            pins = driver.ports.now()
            row = pins["pm_addr_o"] if pins["pm_req_o"] else None
            ready = fill == "full" or row in (start >> 4, (start >> 4) + 1)
            yield from driver.cycle(issue=False, ready=ready)
        yield from driver.cycle(issue=False, ready=False)
        yield from driver.cycle(flush=start + 0x100, ready=False)
        yield from run_cycles(driver, 14)

    # Restart the request at another address while it is blocked.
    yield from driver.cycle(flush=0x340, ready=False)
    for _ in range(16):
        pins = driver.ports.now()
        if pins["pm_req_o"]:
            yield from driver.cycle(flush=pins["pm_addr_o"] << 4, ready=False)
            break
        yield from driver.cycle(ready=False)
    yield from run_cycles(driver, 10)
    for _ in range(16):
        pins = driver.ports.now()
        if pins["pm_req_o"]:
            yield from driver.cycle(flush=(pins["pm_addr_o"] << 4) + 0x260, ready=False)
            break
        yield from driver.cycle(ready=False)
    yield from run_cycles(driver, 10)

    # Redirect during both acceptance and return. Replacement carries a new jump.
    yield from driver.cycle(flush=0x400, target=0x700, slots=4)
    for _ in range(16):
        if driver.ports.now()["pm_req_o"]:
            yield from driver.cycle(flush=0x500, target=0x800, slots=2)
            yield from driver.cycle(flush=0x600, target=0x900, slots=3)
            break
        yield from driver.cycle()
    yield from run_cycles(driver, 20)

    # The write occupies the PM port and only becomes visible on the next cycle.
    for same_cycle in (True, False):
        start = 0xA00
        yield from driver.cycle(flush=start)
        yield from wait_packet(driver, pc=start)
        row = start >> 4
        variant = driver.memory.rows[row] ^ (0xB53 << 4)
        if same_cycle:
            yield from driver.cycle(flush=start, rewrite=(row, variant))
        else:
            yield from driver.cycle(issue=False, rewrite=(row, variant))
            yield from driver.cycle(flush=start)
        yield from run_cycles(driver, 12)


def reset_cases(driver):
    for soft in (True, False):
        yield from driver.cycle(flush=0x200)
        # Seek consecutive memory requests so both directions cross the reset edge.
        for _ in range(24):
            pins = driver.ports.now()
            if driver.response is not None and pins["pm_req_o"]:
                break
            yield from driver.cycle()
        yield from driver.reset(3, soft=soft)
        yield from run_cycles(driver, 7)
        yield from driver.cycle(flush=0xB00)
        yield from run_cycles(driver, 16)

    yield from driver.cycle(flush=0x300)
    yield from wait_packet(driver)
    yield from run_cycles(driver, 24, issue=False)
    yield from driver.reset(2, soft=True)
    yield from run_cycles(driver, 6)


def zol_cases(driver):
    # Read both aligned and unaligned loop edges, including a loop count of two.
    for count, body in ((0, 1), (1, 2), (2, 2), (0x80000000, 5)):
        driver.ls, driver.le = 0x300, 0x300 + 16 * (body - 1)
        yield from driver.cycle(issue=False)
        yield from driver.cycle(flush=driver.ls, lc=count)
        yield from run_cycles(driver, 28)

    for offset in range(2, 16, 2):
        driver.ls, driver.le = 0x400 + offset, 0x440 + offset
        yield from driver.cycle(issue=False)
        yield from driver.cycle(flush=driver.ls, lc=2)
        yield from run_cycles(driver, 27)

    # Introduce a PM denial on the loop edge.
    driver.ls, driver.le = 0x500, 0x540
    yield from driver.cycle(issue=False)
    yield from driver.cycle(flush=driver.ls, lc=2)
    yield from wait_packet(driver, pc=driver.le)
    yield from driver.cycle(ready=False)
    yield from run_cycles(driver, 15)


def update_cases(driver):
    limit = driver.ports.params["FQ_DEPTH"] + 4
    # One block too close on either side only permits IF_ENV_ZOL (1).
    for old, new in ((limit - 1, limit), (limit, limit - 1)):
        driver.ls, driver.le = 0x200, 0x200 + 16 * old
        yield from driver.cycle(issue=False)
        yield from driver.cycle(flush=driver.ls, lc=2)
        yield from issue_packets(driver, 1)
        driver.le = driver.ls + 16 * new
        yield from driver.cycle(issue=False)
        yield from driver.cycle(flush=driver.ls, lc=2)
        yield from run_cycles(driver, 16)

    # Retain A across two edits. The first end is at the modular limit,
    # the second moves it out, so execution must pass the old end.
    start = 0xFFFC0
    driver.ls, driver.le = start, (start + 16 * (limit + 3)) & PC_MASK
    yield from driver.cycle(issue=False)
    yield from driver.cycle(flush=start, lc=3)
    yield from issue_packets(driver, 1)
    driver.le = (start + 16 * limit) & PC_MASK
    yield from driver.cycle(issue=False)
    driver.le += 32
    yield from driver.cycle()
    yield from run_cycles(driver, 20)

    # The first eligible A is the target. Keep its link across a count
    # write, then replace it with each redirect combination and set_lc.
    for redirect in ("jump", "flush", "both"):
        combined = redirect != "jump"
        driver.ls, driver.le = 0x700, 0x780
        yield from driver.cycle(issue=False)
        if not combined:
            yield from driver.cycle(flush=0x100)
            yield from issue_packets(driver, 2)
        yield from driver.cycle(flush=0x100 if combined else None, target=0x700, slots=4)
        yield from wait_packet(driver, pc=0x700)
        yield from driver.cycle()
        yield from driver.cycle(set_lc=True, lc=2)
        yield from issue_packets(driver, 2)
        yield from wait_packet(driver)
        yield from driver.cycle(issue=False, target=0x900 if redirect != "flush" else None,
                                flush=0x500 if redirect != "jump" else None, slots=2, set_lc=True, lc=3)
        yield from driver.cycle(flush=0x400)
        yield from run_cycles(driver, 12)

    # Move just one endpoint and run at full speed through the aligned back edge.
    for change_start in (True, False):
        driver.ls, driver.le = 0x300, 0x300 + 16 * limit
        yield from driver.cycle(issue=False)
        yield from driver.cycle(flush=driver.ls, lc=2)
        yield from issue_packets(driver, 1)
        if change_start:
            driver.ls = 0x320
        else:
            driver.le += 16
        yield from run_cycles(driver, 16)

    # Keep D occupied through the eighth ready cycle and across all three
    # writes. Only the final count makes the next loop end fall through.
    yield from driver.cycle(flush=driver.ls, lc=3)
    yield from issue_packets(driver, 1)
    yield from wait_packet(driver)
    yield from run_cycles(driver, 7, issue=False)
    for count in (2, 4, 1):
        yield from driver.cycle(issue=False, set_lc=True, lc=count)
    yield from run_cycles(driver, 9, issue=False)
    yield from run_cycles(driver, 16)


def jump_cases(driver):
    # Exercise every slot count with a complete transfer and both target alignments.
    for offset in (0, 2):
        for slots in range(1, 5):
            start = 0x100 + offset
            target = 0x400 + offset
            yield from driver.cycle(flush=start, target=target, slots=slots)
            yield from run_cycles(driver, 21)
    # A standalone jump during the post-flush D bubble, with no rows yet returned.
    yield from driver.cycle(flush=0x200, ready=False)
    yield from driver.cycle(target=0x480, slots=3, ready=False)
    yield from run_cycles(driver, 20)
    # Keep the penultimate slot in D while receiving the link.
    yield from driver.cycle(flush=0x300, slots=4, target=0x600)
    yield from wait_packet(driver, pc=0x320)
    yield from run_cycles(driver, 12, issue=False)
    yield from run_cycles(driver, 18)

    for replacement in (None, 0x780):
        yield from driver.cycle(flush=0x500, target=0x740, slots=4)
        yield from wait_packet(driver, pc=0x500)
        yield from driver.cycle(flush=0x700, target=replacement, slots=2)
        yield from run_cycles(driver, 18)

    # Foresee an aligned loop-back, then redirect from the packet before le.
    driver.ls, driver.le = 0x100, 0x180
    yield from driver.cycle(issue=False)
    yield from driver.cycle(flush=0x150, lc=2)
    yield from wait_packet(driver, pc=0x170)
    yield from run_cycles(driver, 16, issue=False)
    yield from driver.cycle(issue=False, target=0x800)
    yield from run_cycles(driver, 21)

    # le is aligned and in the interior of the wide packet starting at 0x1FA.
    driver.ls, driver.le = 0x100, 0x200
    yield from driver.cycle(issue=False)
    yield from driver.cycle(flush=0x1FA)
    yield from issue_packets(driver, 3)
    yield from wait_packet(driver)
    yield from driver.cycle(target=0x800, slots=2)
    yield from run_cycles(driver, 20)


def short_cases(driver):
    # Known dense slot windows exercise same-row and next-row carry.
    for target in (0x108, 0x110):
        yield from driver.cycle(flush=0x100)
        yield from wait_packet(driver, pc=0x100)
        yield from run_cycles(driver, 12, issue=False)
        yield from driver.cycle(target=target, slots=3, ready=False)
        yield from run_cycles(driver, 5, ready=False)
        yield from run_cycles(driver, 16)
        yield from driver.cycle(flush=0x100, target=target, slots=3)
        yield from run_cycles(driver, 18)

    driver.ls, driver.le = 0x200, 0x10A
    yield from driver.cycle(issue=False)
    yield from driver.cycle(flush=0x104, target=0x10A, slots=3, lc=2)
    yield from run_cycles(driver, 20)

    # The first branch follows the loop end. The second branch is the first target.
    driver.ls, driver.le = 0x80, 0x100
    yield from driver.cycle(issue=False)
    yield from driver.cycle(flush=0x100, lc=1)
    yield from issue_packets(driver, 3)
    yield from driver.cycle(target=0x200, slots=4, branch=0x102)
    yield from wait_packet(driver, pc=0x200)
    yield from issue_packets(driver, 2)
    yield from driver.cycle(target=0x402, slots=4, branch=0x200)
    yield from run_cycles(driver, 21)

    for start in (0x3FFE, 0xFFFFE):
        yield from driver.cycle(flush=start)
        yield from run_cycles(driver, 14)
    yield from driver.cycle(flush=0x140, target=0x44204, slots=2)
    yield from run_cycles(driver, 16)
    # Flush into every offset with the first request held by PM.
    for offset in range(0, 16, 2):
        yield from driver.cycle(flush=0x300 + offset)
        yield from run_cycles(driver, 4, ready=False)
        yield from run_cycles(driver, 14)
        yield from driver.cycle(flush=0x500 + offset, target=0x840 + offset, slots=4)
        yield from run_cycles(driver, 15)


def low_bit_cases(driver):
    yield from driver.cycle(flush=0x151)
    yield from issue_packets(driver, 8)

    yield from driver.cycle(flush=0x160, target=0x501, slots=4)
    yield from run_cycles(driver, 18)

    driver.ls, driver.le = 0x201, 0x210
    yield from driver.cycle(issue=False)
    yield from driver.cycle(flush=0x200, lc=2)
    yield from run_cycles(driver, 28)

    driver.ls, driver.le = 0x400, 0x211
    yield from driver.cycle(issue=False)
    yield from driver.cycle(flush=0x210, lc=2)
    yield from run_cycles(driver, 14)


def stall_cases(driver):
    yield from driver.cycle(flush=0x100)
    for count in (1, 2, 3, 1, 28):
        yield from wait_packet(driver)
        yield from run_cycles(driver, count, issue=False)
        yield from driver.cycle()
    yield from wait_packet(driver)
    yield from run_cycles(driver, 24, issue=False)
    yield from run_cycles(driver, 3, issue=False, ready=False)
    yield from driver.cycle(issue=False, target=0x9C0, slots=1)
    yield from run_cycles(driver, 20, issue=False)
    yield from run_cycles(driver, 20)
    yield from wait_packet(driver)
    yield from run_cycles(driver, 4, issue=False)
    yield from driver.cycle(flush=0x180)
    yield from run_cycles(driver, 16)
    for waits in (1, 5):
        yield from driver.cycle(flush=0x120)
        for _ in range(16):
            if driver.ports.now()["pm_req_o"]:
                break
            yield from driver.cycle()
        yield from run_cycles(driver, waits, ready=False)
        yield from run_cycles(driver, 15)
        yield from run_cycles(driver, waits, ready=False)
        yield from run_cycles(driver, 15)


def directed(ports):
    def trace(scenario, pattern, seed):
        driver = Driver(ports, random.Random(seed), pattern, ls=0xD00, le=0xD80)
        yield from driver.reset(2, soft=True)
        yield from scenario(driver)
        yield from driver.reset(2, soft=True)

    return [
        ("flush and program rewrite", trace(flush_cases, "wide", 11)),
        ("reset and restart", trace(reset_cases, "wide", 12)),
        ("loop lengths and offsets", trace(zol_cases, "wide", 13)),
        ("branch and link", trace(jump_cases, "wide", 14)),
        ("dense slots and address wrap", trace(short_cases, "short", 15)),
        ("D stalls and PM denial", trace(stall_cases, "wide", 16)),
        ("address bit zero", trace(low_bit_cases, "short", 17)),
        ("loop update boundaries and link", trace(update_cases, "wide", 18)),
    ]


def packet_rows(pc, length):
    row = (pc >> 4) & ROW_MASK
    return (row, (row + 1) & ROW_MASK) if (pc & 15) + length > 16 else (row,)


@dataclass
class Transfer:
    cycle: int
    count: int
    target: int
    standalone: bool
    had_packet: bool
    data_ready: set
    branch: tuple | None
    loop_prefetch: bool
    held: bool
    odd_target: bool
    slots: list = field(default_factory=list)
    issued_slots: int = 0
    penultimate_stalls: int = 0
    link_pc: int | None = None
    link_during_stall: bool = False
    target_seen: bool = False
    wait: bool = False
    idle_after_jump: bool = False
    after_update: bool = False


@dataclass
class LoopUpdate:
    cycle: int
    fields: str
    old_le: int
    le: int
    ls: int
    old_lc: int
    lc: int
    distances: tuple | None


class Sampler:
    """Recognize completed scenarios using only recorded port histories."""

    def __init__(self, hit):
        self.hit = hit
        self.depth = queue_depth()
        self.previous = None
        self.accepted = None
        self.words = {}
        self.reset_cycle = None
        self.after_reset = False
        self.reset_row = None
        self.idle_cycles = 0
        self.reset_hits = ()
        self.epoch = None
        self.ready_run = 0
        self.wait_run = 0
        self.wait_requested = False
        self.pending_zol = None
        self.issued = []
        self.last_branch = None
        self.last_slot_issue = None
        self.stalls = self.stalled_packets = self.quiet_ready = self.issue_run = 0
        self.resume = None

    def clear_epoch(self, t, command, flags, source):
        self.epoch = (t, command)
        self.flush_flags = flags
        self.old_word = self.words.get((command["pc"] >> 4) & ROW_MASK)
        self.source = source
        self.rows = set()
        self.used = set()
        self.delivered = []
        self.last = None
        self.last_branch = self.last_slot_issue = None
        self.issued = []
        self.transfer = None
        self.clear_updates()
        self.after_target = None
        self.link_replacement = None
        self.lc = command["lc"]
        self.initial_lc = self.lc
        self.loops = self.exit_length = 0
        self.interior_le = False
        self.last_odd_loop_end = False
        self.loop_start = 0
        self.tight = True
        self.first_denial = self.request_seen = self.edge_wait = False
        self.loop_body = None
        self.seq_run = []
        self.stalls = self.stalled_packets = self.quiet_ready = self.issue_run = 0
        self.resume = None

    def start_transfer(self, t, command, packet, inputs, standalone):
        branch = self.issued[-2] if standalone and len(self.issued) >= 2 else None
        le = inputs["le_i"]
        ls = inputs["ls_i"] & ~1
        loop_prefetch = (self.lc != 1 and le % 16 == 0 and packet["valid"] and packet["pc"] < le
                         and packet["pc"] >> 4 != ls >> 4 and ls >> 4 != le >> 4
                         and {(ls >> 4) & ROW_MASK, (le >> 4) & ROW_MASK} <= self.rows
                         and not any(pc == le for _, pc, _ in self.delivered))
        self.transfer = Transfer(t, command["slots"], command["target"] & ~1, standalone,
                                 bool(packet["valid"]), set(self.rows), branch,
                                 loop_prefetch, self.stalls > 0, bool(command["target"] & 1))
        self.transfer.after_update = self.continued
        self.clear_updates()
        if standalone and packet["valid"]:
            self.transfer.slots.append((t, packet["pc"], packet["len"]))

    def queue_window(self, packet):
        """Count contiguous returned future rows, excluding the held packet's rows."""
        if not self.epoch or not packet["valid"] or self.transfer and not self.transfer.target_seen:
            return 0
        rows = packet_rows(packet["pc"], packet["len"])
        count = 0
        start = rows[-1] + 1
        for offset in range(self.depth + 1):
            if ((start + offset) & ROW_MASK) not in self.rows:
                break
            count += 1
        return count

    def clear_updates(self):
        self.update = None
        self.update_run = 0
        self.count_writes = ()
        self.kept_flags = set()
        self.continued = False

    def read_update(self, t, inputs):
        """Use only issues through t-1, including any slot issued on the jump cycle."""
        old, command = self.previous["in"], inputs["fcmd_i"]
        ls, le = inputs["ls_i"] & ~1, inputs["le_i"]
        fields = [name for name, changed in (("LS", ls != old["ls_i"] & ~1),
                                              ("LE", le != old["le_i"]),
                                              ("SET_LC", command["set_lc"])) if changed]
        if not fields:
            return None
        distances = None
        if self.issued and (not self.transfer or
                            (self.transfer.issued_slots == self.transfer.count
                             and self.last_slot_issue < len(self.issued) - 1)):
            anchor = self.issued[-1][1]
            distances = tuple(block_distance(end, anchor) for end in (old["le_i"], le))
        return LoopUpdate(t, "_".join(fields), old["le_i"], le, ls, self.lc,
                          command["lc"] if command["set_lc"] else self.lc, distances)

    def keep_update(self, update, inputs, outputs, window):
        """Collect IF_ENV_ZOL (2) witnesses until a later packet reaches D."""
        limit = self.depth + 4
        packet = outputs["d_pkt_o"]
        flags = self.kept_flags
        flags.add(f"IF_ENV_ZOL_2_{update.fields}")
        flags.add(f"IF_ZOL_NEW_8_DEPTH_{self.depth}")
        if inputs["iss_i"]:
            flags.add("IF_ENV_ZOL_1_KEEP")
        if update.le != update.old_le:
            for name, distance in zip(("OLD", "NEW"), update.distances):
                flags.add(f"IF_ENV_ZOL_3_{name}_{'LIMIT' if distance == limit else 'FAR'}")
            if update.le >> 4 < self.issued[-1][1] >> 4:
                flags.add("IF_ENV_ZOL_4")
                if update.distances[1] == limit:
                    flags.add("IF_ENV_ZOL_4_WRAP")
        if (self.transfer and self.previous["in"]["iss_i"] and self.last_slot_issue == len(self.issued) - 2
                and self.issued[-1][1] == self.transfer.target):
            flags.add("IF_ENV_ZOL_5_JUMP" if self.transfer.standalone else "IF_ENV_ZOL_5_FLUSH_JUMP")

        # Use whole-row packets and previously unused rows to avoid counting
        # bytes in D or old rows left in the history by a prior loop iteration.
        unused = self.rows - self.used
        if (not self.transfer and len(self.issued) == 1 and not inputs["pm_rvalid_i"]
                and self.last[2] == 16 and self.last[1] % 16 == 0):
            if not packet["valid"] and not unused:
                flags.add("IF_ZOL_NEW_1_EMPTY")
            elif self.stalls and not inputs["iss_i"] and packet["valid"]:
                head = (packet["pc"] >> 4) + 1
                future = {(head + k) & ROW_MASK for k in range(window)}
                if window == 1 and future == unused:
                    flags.add("IF_ZOL_NEW_1_HALF")
                if window >= self.depth and future <= unused and not outputs["pm_req_o"]:
                    flags.add("IF_ZOL_NEW_1_FULL")
                    if update.le != update.old_le and update.distances[1] == limit:
                        flags.add("IF_ZOL_NEW_2")
        consecutive = self.update and self.update.cycle + 1 == update.cycle
        self.update_run = self.update_run + 1 if consecutive else 1
        if (update.fields == "SET_LC" and update.lc != update.old_lc
                and packet["valid"] and not inputs["iss_i"]):
            prior_counts = self.count_writes[-2:] if consecutive else ()
            self.count_writes = (*prior_counts, update.lc)
        else:
            self.count_writes = ()
        if update.fields == "SET_LC" and update.lc == update.old_lc:
            self.update_run = 0
        if self.update_run >= 3:
            flags.add("IF_ZOL_NEW_3")
        self.update = update

    def update_result(self, t, inputs, outputs, fresh):
        """Observe D and link after a retained update, then the actual loop decision."""
        update = self.update
        if not update:
            return
        packet = outputs["d_pkt_o"]
        if t == update.cycle + 1:
            prior = self.previous
            if (self.stalls >= 2 and packet["valid"] and packet == prior["out"]["d_pkt_o"]):
                self.kept_flags.add("IF_ZOL_NEW_6")
            if update.fields == "SET_LC" and update.old_lc != update.lc:
                if prior["in"]["iss_i"] and fresh and inputs["iss_i"]:
                    self.hit("IF_SET_LC_1")
                if (prior["out"]["link_valid_o"] and outputs["link_valid_o"]
                        and outputs["link_pc_o"] == prior["out"]["link_pc_o"]):
                    self.hit("IF_SET_LC_3")
        if not fresh:
            return
        for flag in self.kept_flags:
            self.hit(flag)
        self.kept_flags.clear()
        self.continued = True
        last_t, last_pc, last_length = self.last
        sequential = (last_pc + last_length) & PC_MASK
        if last_t <= update.cycle or update.ls == sequential:
            return
        if last_pc == update.le:
            self.update = None
            if packet["pc"] == update.ls and self.loop_edge_due:
                if update.fields == "SET_LC" and update.old_lc == 1 and update.lc > 1:
                    self.hit("IF_ZOL_NEW_4_INCREASE")
                if update.fields == "LS":
                    self.hit("IF_ZOL_NEW_5_LS_ONLY")
                if update.old_le != update.le:
                    self.hit("IF_ZOL_NEW_5")
                    continuous = last_t - self.delivered[0][0] == len(self.delivered) - 1
                    if self.tight and continuous and t == last_t + 1 and not (update.ls | update.le) & 15:
                        self.hit("IF_ZOL_NEW_5_FULL_RATE")
            elif (packet["pc"] == sequential and update.fields == "SET_LC"
                  and update.old_lc > 1 and update.lc == 1):
                self.hit("IF_ZOL_NEW_4_DECREASE")
                if len(set(self.count_writes)) == 3:
                    self.hit("IF_ZOL_NEW_3_LAST_COUNT")
        elif last_pc == update.old_le and self.lc != 1 and packet["pc"] == sequential:
            self.hit("IF_ZOL_NEW_5_PASS_OLD")

    def flushed_update(self, update, inputs, outputs):
        """IF_ENV_ZOL (1) must span two non-issuing cycles. Credit after restart."""
        prior = self.previous
        command = prior["in"]["fcmd_i"]
        flags = []
        if prior["in"]["iss_i"] or inputs["iss_i"]:
            return flags
        redirect = command["flush"] or command["jump"]
        limit = self.depth + 4
        if redirect or update.distances is None or min(update.distances) < limit:
            flags.append("IF_ENV_ZOL_1_FLUSH")
        if not redirect and update.distances:
            old, new = update.distances
            if old == limit - 1 and new >= limit:
                flags.append("IF_ENV_ZOL_1_OLD_NEAR")
            if new == limit - 1 and old >= limit:
                flags.append("IF_ENV_ZOL_1_NEW_NEAR")
        if (command["set_lc"] and prior["out"]["link_valid_o"] and prior["out"]["d_pkt_o"]["valid"]
                and not outputs["link_valid_o"]):
            packet = outputs["d_pkt_o"]
            if command["flush"] and not packet["valid"]:
                flags.append("IF_SET_LC_2_ALL" if command["jump"] else "IF_SET_LC_2_FLUSH")
            elif command["jump"] and not command["flush"] and packet == prior["out"]["d_pkt_o"]:
                flags.append("IF_SET_LC_2_JUMP")
        return flags

    def observe_reset(self, t, inputs, outputs, packet, response_row, window):
        if self.reset_cycle is None:
            self.reset_cycle = t
            self.after_reset = True
            self.reset_row = response_row
            self.reset_hits = ("IF_RST_1",) if response_row is not None else ()
            if self.stalls and window >= self.depth and not outputs["pm_req_o"]:
                self.reset_hits += ("IF_RST_2",)
            if self.epoch and self.rows - self.used:
                self.reset_hits += ("IF_REQ_SPEC_2",)
            self.reset_offer = bool(outputs["pm_req_o"] and inputs["pm_rdy_i"])
        elif not (packet["valid"] or outputs["pm_req_o"] or outputs["link_valid_o"]):
            for name in self.reset_hits:
                self.hit(name)
            self.reset_hits = ()
            if t == self.reset_cycle + 1 and self.reset_offer:
                name = "SOFT_FIRST_ACCEPT" if response_row is not None else "TILE_FIRST_CANCEL"
                self.hit(f"IF_RST_1_{name}")
        self.epoch = None
        self.pending_zol = None
        self.idle_cycles = 0
        self.resume = None

    def observe_flush(self, t, inputs, outputs, response_row, window):
        command = inputs["fcmd_i"]
        flags = []
        if not self.epoch or (not self.rows and self.accepted is None):
            flags.append("IF_FLUSH_1_EMPTY")
        if window == 1 and self.stalls:
            flags.append("IF_FLUSH_1_HALF")
        if window >= self.depth and self.stalls and not outputs["pm_req_o"]:
            flags.append("IF_FLUSH_1_FULL")
        if response_row is not None:
            flags.append("IF_FLUSH_2")
            if self.previous["in"]["fcmd_i"]["flush"] and not outputs["d_pkt_o"]["valid"]:
                flags.append("IF_FLUSH_2_ACCEPT")
        if outputs["pm_req_o"] and outputs["pm_addr_o"] == (command["pc"] >> 4) & ROW_MASK:
            flags.append("IF_FLUSH_5")
        if self.epoch and (self.rows | ({response_row} if response_row is not None else set())) - self.used:
            flags.append("IF_REQ_SPEC_2")
        if self.pending_zol:
            flags.extend(self.flushed_update(self.pending_zol, inputs, outputs))
        if self.stalls and outputs["d_pkt_o"]["valid"]:
            flags.append("IF_D_HOLD_2_FLUSH")
        previous_transfer = self.transfer if self.epoch else None
        if self.previous and self.previous["in"]["fcmd_i"]["flush"] and self.previous["in"]["rst_n"]:
            if self.epoch:
                flags += [flag for flag in self.flush_flags if flag in ("IF_FLUSH_2", "IF_FLUSH_2_ACCEPT")]
            flags.append("IF_FLUSH_3")
            if previous_transfer and command["jump"]:
                flags.append("IF_FLUSH_3_REPLACE_JUMP")
        source = self.reset_row
        self.reset_row = None
        self.clear_epoch(t, command, flags, source)
        if previous_transfer:
            self.link_replacement = "FLUSH_JUMP" if command["jump"] else "FLUSH_ONLY"
        if command["jump"]:
            self.start_transfer(t, command, outputs["d_pkt_o"], inputs, standalone=False)

    def deliver_first(self, t, pc, length, packet, command):
        flush_t, _ = self.epoch
        if pc != command["pc"] & ~1:
            return
        for flag in self.flush_flags:
            self.hit(flag)
        self.hit(f"IF_ALIGN_ANY_1_PC_{pc & 15}")
        if t > flush_t + 1 and self.tight:
            self.hit(f"IF_LAT_FLUSH_2_OFFSET_{pc & 15}")
            self.hit("IF_LAT_FLUSH_1_CROSS" if len(packet_rows(pc, length)) == 2 else "IF_LAT_FLUSH_1_ONE_ROW")
        if self.first_denial:
            self.hit("IF_LAT_WAIT_1_FIRST")
        row = (pc >> 4) & ROW_MASK
        if self.source is not None and self.source != row and row in self.rows:
            self.hit("IF_RST_1_RESTART")
        new_word = self.words.get(row)
        width = 8 * min(16 - (pc & 15), length)
        shift = 8 * (pc & 15)
        mask = (1 << width) - 1
        if (row in self.rows and self.old_word is not None and new_word is not None
                and ((self.old_word ^ new_word) >> shift) & mask
                and packet["bits"] & mask == (new_word >> shift) & mask):
            self.hit("IF_FLUSH_6")
        if self.link_replacement == "FLUSH_ONLY":
            self.hit("IF_LINK_3_FLUSH_ONLY")

    def link_result(self, transfer):
        if len(transfer.slots) != transfer.count or transfer.link_pc is None:
            return
        _, pc, length = transfer.slots[-1]
        if transfer.link_pc != (pc + length) & PC_MASK:
            return
        self.hit(f"IF_LINK_2_SLOTS_{transfer.count}")
        self.hit(f"IF_LAT_LINK_3_SLOTS_{transfer.count}")
        if len(packet_rows(pc, length)) == 2:
            self.hit("IF_LINK_1")
        if all(size == 16 for _, _, size in transfer.slots):
            self.hit("IF_LAT_LINK_1")
        if transfer.link_during_stall and transfer.penultimate_stalls:
            self.hit("IF_LAT_LINK_2")
            if transfer.penultimate_stalls >= 2:
                self.hit("IF_LINK_FREE_1")

    def jump_target(self, t, pc, le):
        transfer = self.transfer
        if pc != transfer.target:
            return
        transfer.target_seen = True
        self.after_target = (transfer, t, pc, le)
        first_pc = transfer.slots[0][1]
        self.hit("IF_SEQ_1_LAST_SLOT")
        if transfer.count > 1:
            self.hit("IF_SEQ_1_MORE_SLOTS")
        self.hit(f"IF_ENV_JUMP_1_SLOTS_{transfer.count}")
        self.hit(f"IF_ALIGN_ANY_1_TARGET_{pc & 15}")
        if pc > 0x4000 and ((pc >> 4) & ROW_MASK) in self.rows:
            self.hit("IF_PM_WRAP_2")
        if transfer.standalone:
            if transfer.after_update:
                self.hit("IF_ZOL_NEW_7")
            self.hit("IF_JUMP_1_VALID" if transfer.had_packet else "IF_JUMP_1_EMPTY")
            direction = "SELF" if pc == first_pc else "FORWARD" if pc > first_pc else "BACKWARD"
            self.hit(f"IF_JUMP_3_{direction}")
            needed = {row for _, address, length in transfer.slots for row in packet_rows(address, length)}
            if needed - transfer.data_ready:
                self.hit("IF_JUMP_2_SOME_MISSING")
            elif all(self.last_fetch.get(row, -1) < transfer.cycle for row in needed):
                self.hit("IF_JUMP_2_ALL_PRESENT")
            if transfer.loop_prefetch:
                self.hit("IF_JUMP_4")
            if transfer.held:
                self.hit("IF_D_HOLD_2_JUMP")
            if transfer.idle_after_jump:
                self.hit("IF_REQ_IDLE_3_JUMP")
            if transfer.branch:
                branch_number, _, predecessor = transfer.branch
                if predecessor == le:
                    self.hit("IF_ENV_SLOT_2")
                if self.last_branch is not None and branch_number - self.last_branch == 6:
                    self.hit("IF_ENV_JUMP_2")
                self.last_branch = branch_number
        else:
            self.hit(f"IF_FLUSH_4_SLOTS_{transfer.count}")
            if self.link_replacement == "FLUSH_JUMP":
                self.hit("IF_LINK_3_FLUSH_JUMP")
        if self.interior_le:
            self.hit("IF_LAT_LE_2")
        if transfer.wait or self.edge_wait:
            self.hit("IF_LAT_WAIT_1_JUMP")
        if self.tight:
            self.hit("IF_LAT_JUMP_2_ALIGNED" if pc % 16 == 0 else "IF_LAT_JUMP_2_UNALIGNED")
            if all(size == 16 for _, _, size in transfer.slots):
                alignment = "ALIGNED" if all(address % 16 == 0 for _, address, _ in transfer.slots) else "UNALIGNED"
                self.hit(f"IF_LAT_JUMP_1_{alignment}")

    def loop_edge(self, start, le):
        ls = start & ~1
        self.hit("IF_SEQ_1_LOOP_BACK")
        if start & 1:
            self.hit("IF_ALIGN_ANY_2_LS_BIT0")
        self.hit(f"IF_ALIGN_ANY_1_LS_{ls & 15}")
        self.hit(f"IF_ALIGN_ANY_1_LE_{le & 15}")
        if self.edge_wait:
            self.hit("IF_LAT_WAIT_1_LOOP")
        self.loops += 1
        if self.initial_lc == 0 and self.loops >= 2:
            self.hit("IF_SEQ_5_ZERO")
        if self.initial_lc >= 1 << 31:
            self.hit("IF_SEQ_5_LARGE")
        if self.loop_body:
            size, rows = self.loop_body
            body = "ONE" if size == 1 else "TWO" if size == 2 else "MANY"
            self.hit(f"IF_SEQ_4_{body}")
            if self.tight and (ls | le) % 16 == 0:
                if size <= 2:
                    self.hit(f"IF_LAT_ZOL_1_{body}")
                elif len(rows) >= 3:
                    self.hit("IF_LAT_ZOL_1_MULTI_ROW")
        if self.tight:
            if ls & 15:
                self.hit(f"IF_LAT_ZOL_2_LS_{ls & 15}")
            if le & 15:
                self.hit(f"IF_LAT_ZOL_2_LE_{le & 15}")

    def sequential_edge(self, t, packet, inputs):
        last_t, last_pc, last_len = self.last
        pc = packet["pc"]
        if pc != (last_pc + last_len) & PC_MASK:
            self.seq_run = []
            self.exit_length = 0
            return
        self.hit("IF_SEQ_1_SEQUENTIAL")
        if self.last_odd_loop_end:
            self.hit("IF_ALIGN_ANY_2_LE_BIT0")
        if last_pc + last_len > PC_MASK:
            self.hit("IF_SEQ_7")
        if last_pc == 0x3FFE and pc == 0x4000 and 0 in self.rows:
            self.hit("IF_PM_WRAP_1")
        if self.edge_wait:
            self.hit("IF_LAT_WAIT_1_SEQ")
        if self.last_was_exit:
            self.exit_length = 1
            if self.initial_lc == 1:
                self.hit("IF_SEQ_5_ONE")
            if self.initial_lc == 2 and self.loops:
                self.hit("IF_SEQ_5_TWO")
        elif self.exit_length:
            self.exit_length += 1
            if self.exit_length == 2:
                self.hit("IF_SEQ_6")
        if self.tight and t == last_t + 1 and inputs["iss_i"]:
            self.seq_run.append((pc, packet["len"]))
            if len(self.seq_run) >= 8:
                lengths = {size for _, size in self.seq_run[-8:]}
                if lengths == {2}:
                    self.hit("IF_LAT_SEQ_1_SHORT")
                elif lengths == {16}:
                    alignment = "ALIGNED" if pc % 16 == 0 else "UNALIGNED"
                    self.hit(f"IF_LAT_SEQ_1_WIDE_{alignment}")
                elif len(lengths) > 1:
                    self.hit("IF_LAT_SEQ_1_MIXED")
        else:
            self.seq_run = []

    def deliver(self, t, packet, inputs):
        pc, length = packet["pc"], packet["len"]
        raw_ls, le = inputs["ls_i"], inputs["le_i"]
        ls = raw_ls & ~1
        rows = packet_rows(pc, length)
        if len(rows) == 2:
            self.hit("IF_SEQ_3")
        self.hit(f"IF_SEQ_2_LENGTH_{length}")
        self.used.update(rows)
        transfer = self.transfer
        in_slots = False
        is_loop = self.last is not None and self.loop_edge_due and pc == self.loop_start & ~1
        if self.after_target:
            previous, target_t, target_pc, target_le = self.after_target
            if previous.odd_target:
                self.hit("IF_ALIGN_ANY_2_TARGET_BIT0")
            last_t, last_pc, last_len = previous.slots[-1]
            gap = target_t - self.issue_cycle.get(last_t, last_t) - 1
            if 0 <= gap < 5 and previous.count < 4 and self.tight:
                last_row, target_row = last_pc >> 4, target_pc >> 4
                if target_row == last_row:
                    self.hit("IF_LAT_CARRY_1_SAME_ROW")
                if target_row == ((last_pc + last_len - 1) >> 4) + 1:
                    self.hit("IF_LAT_CARRY_1_NEXT_ROW")
                if target_pc == target_le:
                    self.hit("IF_LAT_CARRY_2")
            self.after_target = None
        if not self.last:
            self.deliver_first(t, pc, length, packet, self.epoch[1])
        if transfer and not transfer.target_seen:
            if len(transfer.slots) < transfer.count:
                transfer.slots.append((t, pc, length))
                in_slots = True
            else:
                self.jump_target(t, pc, le)
                is_loop = False
        elif is_loop:
            self.loop_edge(self.loop_start, self.last[1])
            self.seq_run = []
        elif self.last:
            self.sequential_edge(t, packet, inputs)
        if len(self.delivered) == 1:
            command = self.epoch[1]
            if command["pc"] & 1 and self.last[1] == command["pc"] & ~1 and not pc & 1:
                self.hit("IF_ALIGN_ANY_2_PC_BIT0")
        if self.last and self.last_inside_aligned:
            self.hit("IF_LAT_LE_1")
        prior_le = self.previous["in"]["le_i"]  # IF_LAT_LE samples the end before delivery.
        self.last_inside_aligned = length == 16 and prior_le % 16 == 0 and 0 < ((prior_le - pc) & PC_MASK) < length
        self.interior_le |= self.last_inside_aligned
        if pc == ls:
            self.loop_body = (0, set())
        elif self.last and pc != (self.last[1] + self.last[2]) & PC_MASK:
            self.loop_body = None
        if self.loop_body:
            count, touched = self.loop_body
            self.loop_body = (count + 1, touched | set(rows))
        self.last_was_exit = pc == le and not in_slots and self.lc == 1
        self.loop_edge_due = pc == le and not in_slots and self.lc != 1
        self.last_odd_loop_end = (bool(le & 1) and pc == le & ~1 and not in_slots
                                  and self.lc != 1 and ls != (pc + length) & PC_MASK)
        if self.loop_edge_due:
            self.loop_start = raw_ls
            self.lc = (self.lc - 1) & 0xFFFFFFFF
        self.last = (t, pc, length)
        self.delivered.append(self.last)
        self.edge_wait = False

    def observe_issue(self, t, inputs, packet):
        self.issue_run = self.issue_run + 1 if inputs["iss_i"] else 0
        if self.issue_run >= 3:
            self.hit("IF_ENV_ISS_1")
        if packet["valid"] and not inputs["iss_i"]:
            self.stalls += 1
            self.quiet_ready += inputs["pm_rdy_i"]
            return
        if not inputs["iss_i"]:
            self.stalls = self.quiet_ready = 0
            return
        if self.last:
            self.issue_cycle[self.last[0]] = t
        pc = packet["pc"]
        predecessor = self.issued[-1][1] if self.issued else None
        self.issued.append((len(self.issued), pc, predecessor))
        if self.last_slot_issue == len(self.issued) - 2 and pc == inputs["le_i"]:
            self.hit("IF_ENV_SLOT_1")
        if self.transfer and self.transfer.issued_slots < self.transfer.count:
            self.transfer.issued_slots += 1
            if self.transfer.issued_slots == self.transfer.count:
                self.last_slot_issue = len(self.issued) - 1
        if self.stalls:
            self.hit("IF_D_HOLD_1_ONE" if self.stalls == 1 else "IF_D_HOLD_1_MULTIPLE")
            if self.previous and self.stalls >= 20:
                self.hit("IF_ENV_ISS_3")
            if len(self.issued) > 1:
                self.hit("IF_ENV_ISS_2")
            self.resume = self.stalls, self.stalled_packets + 1
            self.stalled_packets += 1
        else:
            self.stalled_packets = 0
        self.stalls = self.quiet_ready = 0

    def observe(self, cycle):
        t, inputs, outputs = cycle["index"], cycle["in"], cycle["out"]
        packet, command = outputs["d_pkt_o"], inputs["fcmd_i"]
        ready, req = inputs["pm_rdy_i"], outputs["pm_req_o"]
        active, flush, jump = inputs["rst_n"], command["flush"], command["jump"]
        if self.previous is None:
            self.last_fetch = {}
            self.issue_cycle = {}
        prior = self.previous
        response_row = self.accepted if inputs["pm_rvalid_i"] else None
        if response_row is not None:
            self.words[response_row] = inputs["pm_rdata_i"]
        if prior and prior["in"]["rst_n"] and prior["out"]["pm_req_o"] and not prior["in"]["pm_rdy_i"]:
            if req and outputs["pm_addr_o"] != prior["out"]["pm_addr_o"]:
                self.hit("IF_REQ_SPEC_1")
        if ready:
            if self.wait_requested:
                if self.ready_run and self.wait_run == 1:
                    self.hit("IF_ENV_PM_2")
                if self.wait_run > 1:
                    self.hit("IF_ENV_PM_3")
            self.ready_run = (self.ready_run if not self.wait_run else 0) + 1
            self.wait_run = 0
            self.wait_requested = False
        else:
            self.wait_run += 1
            self.wait_requested |= bool(req and active)

        window = self.queue_window(packet)
        update = self.read_update(t, inputs) if active and self.epoch else None
        if not active:
            self.observe_reset(t, inputs, outputs, packet, response_row, window)
        elif flush:
            self.observe_flush(t, inputs, outputs, response_row, window)
        elif self.epoch is None:
            idle = not (packet["valid"] or req or outputs["link_valid_o"])
            self.idle_cycles = self.idle_cycles + 1 if idle else 0
            if self.after_reset and self.idle_cycles >= 4:
                self.hit("IF_REQ_IDLE_1")
        else:
            fresh = packet["valid"] and (not prior["out"]["d_pkt_o"]["valid"] or prior["in"]["iss_i"])
            self.update_result(t, inputs, outputs, fresh)
            if (prior["in"]["fcmd_i"]["flush"] and response_row is not None
                    and not packet["valid"]):
                self.flush_flags.append("IF_FLUSH_2_ACCEPT")
            if fresh:
                self.deliver(t, packet, inputs)
                if len(self.delivered) >= 8 and self.tight:
                    self.hit("IF_ENV_PM_1")
                if self.resume is not None:
                    stalls, packets = self.resume
                    self.hit(f"IF_LAT_STALL_3_DEPTH_{self.depth}")
                    if stalls in (1, 2) or stalls >= 8:
                        duration = "ONE" if stalls == 1 else "TWO" if stalls == 2 else "LONG"
                        self.hit(f"IF_LAT_STALL_1_{duration}")
                    if packets >= 3:
                        self.hit("IF_LAT_STALL_2")
                    self.resume = None
            if prior["in"]["iss_i"]:
                self.hit("IF_D_NEXT_1_READY" if packet["valid"] else "IF_D_NEXT_1_BUBBLE")
            if jump:
                self.start_transfer(t, command, packet, inputs, standalone=True)
            elif update and update.distances and min(update.distances) >= self.depth + 4:
                self.keep_update(update, inputs, outputs, window)
            if jump or command["set_lc"]:
                self.lc = self.initial_lc = command["lc"]
                self.loops = self.exit_length = self.quiet_ready = 0
            transfer = self.transfer
            if transfer and t > transfer.cycle:
                if not ready:
                    transfer.wait = True
                if (transfer.held and not transfer.issued_slots and packet["valid"]
                        and self.quiet_ready >= 8 and not req):
                    transfer.idle_after_jump = True
                if not transfer.target_seen and len(transfer.slots) == transfer.count - 1 and packet["valid"]:
                    if not inputs["iss_i"]:
                        transfer.penultimate_stalls += 1
                    transfer.link_during_stall |= bool(outputs["link_valid_o"] and not inputs["iss_i"])
                if outputs["link_valid_o"]:
                    transfer.link_pc = outputs["link_pc_o"]
                self.link_result(transfer)
            if not ready:
                self.edge_wait = True
                if req and not self.request_seen:
                    self.first_denial = True
            self.request_seen |= bool(req and ready)
            if self.stalls >= 20 and packet["valid"] and not req and self.quiet_ready >= 8:
                if self.stalls > 20:
                    self.hit("IF_REQ_IDLE_2")
                if not ready:
                    self.hit("IF_REQ_IDLE_3_WAIT")
            self.tight &= bool(ready and (not packet["valid"] or inputs["iss_i"]))
            self.observe_issue(t, inputs, packet)
            if update:
                self.quiet_ready = 0
            if response_row is not None and not prior["in"]["fcmd_i"]["flush"]:
                self.rows.add(response_row)
                self.last_fetch[response_row] = t

        self.pending_zol = update
        if active:
            self.reset_cycle = None
            if flush:
                self.after_reset = False
        self.accepted = outputs["pm_addr_o"] if ready and req else None
        self.previous = cycle


def sample(cycles, hit):
    sampler = Sampler(hit)
    for cycle in cycles:
        sampler.observe(cycle)
