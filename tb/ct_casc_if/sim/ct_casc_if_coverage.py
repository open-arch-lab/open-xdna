"""Functional coverage reconstructed from the wrapper pins and clock edges."""

from collections import deque
from dataclasses import dataclass
from itertools import groupby


READ_CLASSES = ("x", "bmlo", "bmhi", "lo", "hi")
PORTS = "nwse"
EXCLUDED = {
    "PIPE_ISS_1": "The decoder's D-packet valid is outside the cascade interface.",
    "PIPE_WB_1": "The vector register contents and the read port of that register file are external.",
    "PIPE_RBW_1": "Same-packet register read-before-write requires the vector register file.",
    "PIPE_RBW_2": "Cross-packet register read-before-write requires the vector register file.",
    "PIPE_YOUNGEST_1": "There is only one vector writeback port at one cascade pipeline stage.",
    "CFG_ACK_2": "The response latency is fixed at one cycle.",
    "CFG_ACK_3": "There is no intermediate cycle between acceptance and ACK. Reset on ACK is covered.",
    "CFG_RAZ_WI_1": "The only aligned address in the aperture is implemented.",
}

# A suffix is a separately counted condition of the corresponding table row.
SUFFIXES = {
    "CASC_ENV_READY_1": ("high", "random", "low", "violation_during_core_reset"),
    "CASC_ENV_READY_2": ("north_south", "west_east"),
    "CASC_ENV_RST_1": ("",),
    "CASC_ENV_RST_2": ("", "invalid_first_reset"),
    "CASC_ENV_DIR_1": ("input", "output"),
    "CASC_RX_SEL_1": ("n", "w"),
    "CASC_RX_SEL_2": ("n", "w"),
    "CASC_RX_SEL_3": ("", "next_ready"),
    "CASC_RX_PUSH_1": ("empty", "half", "full"),
    "CASC_RX_PUSH_2": ("",),
    "CASC_RD_EN_1": ("third", "fourth"),
    "CASC_RD_EN_2": ("",),
    "CASC_RD_POP_1": ("", "backlog", "youngest_disabled"),
    "CASC_RD_POP_2": ("on_off_on", "off_on_off"),
    "CASC_RD_POP_3": ("e5", "e6", "e7"),
    "CASC_RD_STALL_1": ("before", "exact", "after"),
    "CASC_RD_WB_1": ("vmov", "lo", "hi", "held_once", "held_multiple"),
    "CASC_RD_WB_2": ("",),
    "CASC_WR_1": ("s", "e"),
    "CASC_WR_2": ("s", "e"),
    "CASC_WR_3": ("s", "e"),
    "CASC_TX_SEL_1": ("s", "e"),
    "CASC_WR_STALL_1": ("", "read_released_first", "write_released_first", "released_together"),
    "CASC_WR_OFF_1": ("s", "e"),
    "CASC_CFG_1": ("", "issue_on_accept", "direction_with_waiting_read"),
    "CASC_CFG_2": ("read", "write", "core_control_ignored"),
    "CASC_QUIESCE_1": ("waiting_read", "waiting_write", "pop_on_entry", "push_on_entry",
                       "send_on_entry"),
    "CASC_QUIESCE_2": ("",),
    "CASC_IDLE_1": ("",),
    "CASC_IDLE_2": ("busy", "idle"),
    "CASC_IDLE_3": ("",),
    "CASC_RST_1": ("",),
    "CASC_TILE_RST_1": ("",),
    "CASC_TILE_RST_2": ("", "ready_recovers", "waiting_read", "read_before_writeback", "waiting_write"),
    "CASC_RATE_1": ("n", "w", "refill_while_read_stalled"),
    "PIPE_STEP_1": ("one", "multiple", *(f"e{n}" for n in range(1, 12))),
    "PIPE_STEP_2": ("",),
    "PIPE_STEP_3": ("",),
    "PIPE_ISS_2": ("",),
    "PIPE_SEQ_1": ("",),
    "PIPE_SEQ_2": ("",),
    "PIPE_SEQ_3": ("",),
    "PIPE_CTL_1": ("hold", "advance"),
    "PIPE_EMPTY_1": ("",),
    "PIPE_EMPTY_2": ("read", "write"),
    "PIPE_OPND_HOLD_1": ("e1", "e5"),
    "PIPE_ONCE_1": ("read", "write"),
    "PIPE_ONCE_2": ("read", "write"),
    "PIPE_ONCE_3": ("s", "e"),
    "PIPE_NO_SPEC_1": ("",),
    "PIPE_STALL_1": ("read", "write"),
    "PIPE_STALL_2": ("read", "write"),
    "PIPE_IDLE_1": ("read", "write"),
    "PIPE_IDLE_2": ("",),
    "PIPE_RST_1": ("", *(f"e{n}_{kind}" for n in range(1, 12) for kind in ("core", "tile"))),
    "PIPE_RST_2": ("external_hold", "read_stall", "write_stall"),
    "PIPE_QUIESCE_1": (*(f"read_e{n}" for n in range(1, 8)), "read_complete",
                       "write_new", "write_waiting", "write_complete", "write_disabled"),
    "PIPE_QUIESCE_2": ("read", "write"),
    "PIPE_QUIESCE_3": ("read", "write"),
    "PIPE_ENV_STEP_1": ("",),
    "PIPE_ENV_STEP_2": ("read", "write"),
    "PIPE_ENV_CTL_1": tuple(f"{kind}_{idx}_mcd{mcd}"
                            for kind, size in zip(("none", *READ_CLASSES), (1, 12, 9, 9, 9, 9))
                            for idx in range(size) for mcd in range(2)),
    "PIPE_ENV_OPND_1": ("e1_one", "e1_multiple", "e1_change", "e5_one", "e5_multiple", "e5_change"),
    "PIPE_ENV_QUIESCE_1": ("four", "more", "early_soft_reset", "released_during_reset"),
    "HS_HOLD_1": tuple(f"{port}_{run}" for port in PORTS for run in ("one", "multiple")),
    "HS_HOLD_2": tuple(PORTS),
    "HS_NO_WAIT_1": tuple(PORTS),
    "HS_ORDER_1": tuple(PORTS),
    "HS_ORDER_2": tuple(PORTS),
    "CFG_ENV_HOLD_1": ("accept", "ack"),
    "CFG_ENV_HOLD_2": ("read", "write"),
    "CFG_ENV_ADDR_1": ("first", "last"),
    "CFG_ACK_1": ("read", "write"),
    "CFG_ONCE_1": ("new", "identical"),
    "CFG_ONCE_2": ("",),
    "CFG_ONCE_3": ("",),
    "CFG_RDATA_1": ("",),
    "CFG_RDATA_2": ("",),
    "CFG_RDATA_3": ("read", "write"),
    "CFG_RAZ_WI_2": ("",),
}
POINTS = [f"{name}_{suffix}" if suffix else name
          for name, suffixes in SUFFIXES.items() for suffix in suffixes]


@dataclass(eq=False)
class Packet:
    issue: int
    seq: int
    ordinal: int
    read: dict | None
    write: bool
    enable: int | None = None
    e5: int | None = None
    e7: int | None = None
    popped: tuple | None = None
    pop_at: int | None = None
    buffered_while_disabled: tuple | None = None
    written: int | None = None
    sent: int | None = None
    discarded: bool = False


@dataclass
class Beat:
    i: dict
    o: dict
    n: int
    pipe: tuple
    direction: int
    count: int
    tx_pending: bool
    accept: tuple | None
    ack: tuple | None
    push: tuple | None
    pop: Packet | None

    @property
    def active(self):
        return self.n > 0 and self.i["rst_n"] and self.i["tile_rst_n"]

    @property
    def advancing(self):
        return self.active and self.i["pipe_i"]["step"]

    @property
    def tx(self):
        return "e" if self.direction & 2 else "s"

    @property
    def rx(self):
        return "w" if self.direction & 1 else "n"

    def valid(self, side):
        return (self.i if side in "nw" else self.o)[f"casc_{side}_valid_{'i' if side in 'nw' else 'o'}"]

    def ready(self, side):
        return (self.o if side in "nw" else self.i)[f"casc_{side}_ready_{'o' if side in 'nw' else 'i'}"]

    def data(self, side):
        return (self.i if side in "nw" else self.o)[f"casc_{side}_data_{'i' if side in 'nw' else 'o'}"]

    def handshake(self, side):
        return self.valid(side) and self.ready(side)


def history(cycles):
    fifo = deque()
    pipeline = (None,) * 11
    ordinal = direction = 0
    cfg_ack = None
    quiet = False
    beats = []
    packets = []
    for cycle in cycles:
        i, o, n = cycle["in"], cycle["out"], cycle["index"]
        core, tile, pipe = i["rst_n"], i["tile_rst_n"], i["pipe_i"]
        e1, e5, e6, e7 = (pipeline[k - 1] for k in (1, 5, 6, 7))
        owed = bool(e1 and e1.write and e1.sent is None and not e1.discarded)
        cfg = None
        if tile and i["cfg_req_i"] and cfg_ack is None:
            cfg = (i["cfg_we_i"], i["cfg_addr_i"], i["cfg_wdata_i"])
        b = Beat(i, o, n, pipeline, direction, len(fifo), owed, cfg, cfg_ack, None, None)
        beats.append(b)
        if n and tile and b.handshake(b.rx):
            b.push = (n, b.data(b.rx))
        if e5 and e5.read and e5.e5 is None and core:
            e5.e5 = n
            e5.enable = i["scd_en_i"]
            if not e5.enable and fifo:
                e5.buffered_while_disabled = fifo[0]
        if e7 and e7.read and e7.e7 is None:
            e7.e7 = n
        if core and not quiet and fifo:
            b.pop = next((p for p in (e7, e6, e5) if p and p.enable and p.popped is None), None)
            if b.pop:
                b.pop.popped = fifo.popleft()
                b.pop.pop_at = n
        if b.push:
            fifo.append(b.push)

        if core and owed:
            if b.handshake(b.tx):
                e1.sent = n
            elif not i["mcd_en_i"]:
                e1.discarded = True
        if b.advancing and e7 and e7.read and o["vwr_o"]["we"] and not o["stall_scd_o"]:
            data = e7.popped[1] if e7.popped else 0
            if o["vwr_o"]["data"] == data << (512 if e7.read["zlo"] else 0):
                e7.written = n

        quiet = core and i["quiesce_i"]
        if not core:
            pipeline, ordinal = (None,) * 11, 0
        elif pipe["step"]:
            packet = None
            if pipe["iss"]:
                packet = Packet(n, pipe["seq"], ordinal, i["scd_i"] if i["scd_i"]["valid"] else None,
                                bool(i["mcd_i"]))
                ordinal += 1
                packets.append(packet)
            pipeline = (packet, *pipeline[:-1])
        cfg_ack = cfg
        if not tile:
            fifo.clear()
            direction = 0
        elif cfg and cfg[0]:
            direction = cfg[2] & 3
    return beats, packets


def groups(beats, predicate):
    for yes, section in groupby(beats, predicate):
        if yes:
            yield list(section)


def read_kind(ctl):
    if ctl["zlo"]:
        return "hi"
    if ctl["zhi"]:
        return "lo"
    if ctl["dst"]["file"] == 0:
        return "x"
    return "bmlo" if ctl["dst"]["mask"] == 3 else "bmhi"


def flow_coverage(beats, mark):
    live = [b for b in beats if b.active]
    for port in PORTS:
        waiting = lambda b: b.active and b.valid(port) and not b.ready(port)
        for run in groups(beats, waiting):
            after = run[-1].n + 1
            if after >= len(beats):
                continue
            release = beats[after]
            if release.active and release.handshake(port) and release.data(port) == run[0].data(port):
                mark("HS_HOLD_1", f"{port}_{'one' if len(run) == 1 else 'multiple'}")
                if after + 1 < len(beats):
                    following = beats[after + 1]
                    if following.active and following.valid(port) and following.data(port) != release.data(port):
                        mark("HS_HOLD_2", port)
            before = beats[max(0, run[0].n - 8):run[0].n]
            if (len(before) == 8 and all(b.active and not b.valid(port) and not b.ready(port)
                                         for b in before)):
                mark("HS_NO_WAIT_1", port)
        if any(len(run) >= 16 for run in groups(beats, lambda b: b.active and b.handshake(port))):
            mark("HS_ORDER_1", port)
        combinations = {(b.valid(port), b.ready(port)) for b in live}
        if {(1, 0), (0, 1), (1, 1)} <= combinations and sum(b.handshake(port) for b in live) >= 3:
            mark("HS_ORDER_2", port)

    if len(live) >= 16 and all(b.ready("s") and b.ready("e") for b in live):
        mark("CASC_ENV_READY_1", "high")
    if any(len(run) >= 16 for run in groups(beats, lambda b: b.active and not b.ready(b.tx))):
        mark("CASC_ENV_READY_1", "low")
    if any(sum(b.ready(side) != a.ready(side) for a, b in zip(live, live[1:])) >= 8 for side in "se"):
        mark("CASC_ENV_READY_1", "random")
    for rx, tx, name in (("n", "s", "north_south"), ("w", "e", "west_east")):
        if (live and all(not b.valid(rx) and not b.ready(tx) for b in beats)
                and any(b.rx == rx and b.o["stall_scd_o"] for b in live)
                and any(b.tx == tx and b.o["stall_mcd_o"] for b in live)):
            mark("CASC_ENV_READY_2", name)

    for side in "nw":
        if any(b.handshake(side) and b.rx == side for b in live):
            mark("CASC_RX_SEL_1", side)
        if any(len(run) >= 8 for run in groups(beats, lambda b: b.active and b.rx != side
                                             and b.valid(side) and not b.ready(side))):
            mark("CASC_RX_SEL_2", side)
        if any(len(run) >= 16 for run in groups(beats, lambda b: b.advancing and b.rx == side and b.count == 1
                                              and b.push and b.pop and b.pop.written is not None)):
            mark("CASC_RATE_1", side)

    for b, a in zip(beats, beats[1:]):
        if b.active and b.pop and b.count == 2 and not b.ready(b.rx):
            mark("CASC_RX_SEL_3")
            if a.active and a.ready(a.rx):
                mark("CASC_RX_SEL_3", "next_ready")
        if b.push and a.count == b.count + 1:
            mark("CASC_RX_PUSH_1", ("empty", "half")[b.count])
        if b.active and b.count == 2 and b.valid(b.rx) and not b.ready(b.rx):
            mark("CASC_RX_PUSH_1", "full")
        if b.push and b.pop and b.pop.written is not None:
            mark("CASC_RX_PUSH_2")
            if b.active and b.count == 1 and b.o["stall_scd_o"]:
                mark("CASC_RATE_1", "refill_while_read_stalled")


def config_coverage(beats, mark):
    writes_when_idle = set()
    last = None
    all_ones_write = False
    for b, a in zip(beats, beats[1:]):
        if not b.i["tile_rst_n"]:
            last = None
            all_ones_write = False
        if b.accept:
            write, _, data = b.accept
            desc = "write" if write else "read"
            if a.ack == b.accept and a.o["cfg_ack_o"]:
                mark("CFG_ACK_1", desc)
                mark("CFG_ENV_HOLD_1", "accept")
                mark("CFG_ENV_ADDR_1", "first")
                mark("CFG_ENV_ADDR_1", "last")
                if b.i["quiesce_i"] and not b.i["rst_n"]:
                    mark("CASC_CFG_2", desc)
                    if b.i["pipe_i"]["step"] and b.i["pipe_i"]["iss"] and (
                        b.i["scd_i"]["valid"] and not b.i["scd_i"]["dst"]["mask"]
                    ):
                        mark("CASC_CFG_2", "core_control_ignored")
                if write and b.o["idle_o"]:
                    writes_when_idle.add((b.direction, data & 3))
                if write and b.i["pipe_i"]["iss"] and b.i["mcd_i"] and a.o[f"casc_{a.tx}_valid_o"]:
                    mark("CASC_CFG_1", "issue_on_accept")
                if write and b.direction != data & 3 and b.o["stall_scd_o"]:
                    mark("CASC_CFG_1", "direction_with_waiting_read")
            if last and last[0] == b.n - 2:
                mark("CFG_ONCE_1", "identical" if b.accept == last[1] else "new")
                if last[1][0] and not write:
                    mark("CASC_CFG_1")
            last = (b.n, b.accept)
        if b.ack and b.o["cfg_ack_o"]:
            write, addr, data = b.ack
            if b.i["tile_rst_n"] and (b.i["cfg_req_i"], b.i["cfg_we_i"], b.i["cfg_addr_i"],
                                      b.i["cfg_wdata_i"]) == (1, write, addr, data):
                mark("CFG_ENV_HOLD_1", "ack")
            if (not b.i["tile_rst_n"] and b.n and beats[b.n - 1].i["tile_rst_n"]
                    and not b.i["cfg_req_i"]):
                desc = "write" if write else "read"
                mark("CFG_ENV_HOLD_2", desc)
                mark("CFG_RDATA_3", desc)
            if not a.i["tile_rst_n"] and b.i["tile_rst_n"] and a.i["cfg_req_i"] and (
                a.i["cfg_we_i"], a.i["cfg_addr_i"], a.i["cfg_wdata_i"]
            ) == b.ack:
                mark("CFG_ONCE_2")
            if len(beats[b.n + 1:b.n + 4]) == 3 and all(
                x.i["tile_rst_n"] and not x.i["cfg_req_i"] and not x.o["cfg_ack_o"]
                for x in beats[b.n + 1:b.n + 4]
            ):
                mark("CFG_ONCE_3")
            if write and b.o["cfg_rdata_o"] == 0:
                mark("CFG_RDATA_2")
                all_ones_write = data == 0xffffffff
            if not write and b.o["cfg_rdata_o"]:
                mark("CFG_RDATA_1")
                if all_ones_write and b.o["cfg_rdata_o"] == 3:
                    mark("CFG_RAZ_WI_2")
    for bit, desc in ((1, "input"), (2, "output")):
        if any((before ^ after) & bit and (after, before) in writes_when_idle
               for before, after in writes_when_idle):
            mark("CASC_ENV_DIR_1", desc)


def transaction_coverage(beats, packets, mark):
    reads = [p for p in packets if p.read and p.written is not None]
    for p in reads:
        kind = read_kind(p.read)
        mark("CASC_RD_WB_1", "vmov" if kind in ("x", "bmlo", "bmhi") else kind)
        if not p.enable:
            mark("CASC_RD_WB_2")
        if p.popped:
            arrival = p.popped[0]
            phase = next((k for k in (5, 6, 7) if beats[arrival].pipe[k - 1] is p), None)
            if phase:
                mark("CASC_RD_POP_3", f"e{phase}")
            mark("CASC_RD_STALL_1", "before" if arrival < p.e7 else "after" if arrival > p.e7 else "exact")
        if p.buffered_while_disabled and any(
            later.issue > p.issue and later.popped == p.buffered_while_disabled for later in reads
        ):
            mark("CASC_RD_EN_2")
        if p.popped and p.written > p.e7:
            mark("CASC_RD_WB_1", "held_once" if p.written == p.e7 + 1 else "held_multiple")
        retirement = p.pop_at if p.enable else p.e5
        if not beats[p.issue + 1].o["idle_o"] and beats[retirement + 1].o["idle_o"]:
            mark("PIPE_IDLE_1", "read")

    for a, b, c in zip(reads, reads[1:], reads[2:]):
        if [a.ordinal + 1, a.ordinal + 2] != [b.ordinal, c.ordinal]:
            continue
        advances = [x for x in beats[a.issue:c.issue + 1] if x.advancing]
        if len(advances) != 3:
            continue
        if a.enable and b.enable and c.enable:
            mark("CASC_RD_POP_1")
        if (a.enable, b.enable, c.enable) in ((1, 0, 1), (0, 1, 0)):
            mark("CASC_RD_POP_2", "on_off_on" if a.enable else "off_on_off")

    for b, a in zip(beats, beats[1:]):
        if b.advancing and b.pipe[0] and not b.pipe[0].read and not b.pipe[0].write and (
            b.i["scd_en_i"] != a.i["scd_en_i"]
        ):
            for p in reads:
                distance = b.pipe[0].ordinal - p.ordinal
                if distance in (3, 4) and p.issue < b.n and abs(p.e5 - a.n) <= 1:
                    mark("CASC_RD_EN_1", "third" if distance == 3 else "fourth")
        if b.pop and b.pop.written is not None:
            if b.advancing:
                mark("PIPE_ONCE_2", "read")
            elif a.active and not a.advancing and b.n + 2 < len(beats):
                if b.pop in beats[b.n + 2].pipe and b.pop.written > b.n + 2:
                    mark("PIPE_ONCE_1", "read")
        if all(p and p.read for p in b.pipe[4:7]) and not b.advancing and b.o["stall_scd_o"]:
            if all(p.written is not None for p in b.pipe[4:7]):
                mark("CASC_RD_POP_1", "backlog")
                if b.pipe[4].enable == 0:
                    mark("CASC_RD_POP_1", "youngest_disabled")
        prev_stalls = (b.o["stall_scd_o"], b.o["stall_mcd_o"])
        if b.active and prev_stalls == (1, 1):
            mark("CASC_WR_STALL_1")
            if a.active:
                stalls = (a.o["stall_scd_o"], a.o["stall_mcd_o"])
                releases = {(0, 1): "read_released_first", (1, 0): "write_released_first",
                            (0, 0): "released_together"}
                if stalls in releases:
                    mark("CASC_WR_STALL_1", releases[stalls])

        if not b.active:
            continue
        for name, stall in zip(("read", "write"), prev_stalls):
            if stall and sum(prev_stalls) == 1:
                mark("PIPE_STALL_1", name)
            if stall and not b.advancing:
                mark("PIPE_ENV_STEP_2", name)
            if stall and a.advancing and not (a.o["stall_scd_o"] or a.o["stall_mcd_o"]):
                mark("PIPE_STALL_2", name)

    for p in packets:
        if not p.write or p.issue + 1 >= len(beats):
            continue
        first = beats[p.issue + 1]
        if not first.active:
            continue
        if p.discarded and not first.ready(first.tx) and not first.i["mcd_en_i"]:
            mark("CASC_WR_OFF_1", first.tx)
        if p.sent is None:
            continue
        if (not first.o["idle_o"] and p.sent + 1 < len(beats)
                and beats[p.sent + 1].o["idle_o"]):
            mark("PIPE_IDLE_1", "write")
        mark("CASC_TX_SEL_1", first.tx)
        if p.sent == first.n:
            mark("CASC_WR_1", first.tx)
        if p.sent >= first.n + 2 and all(
            b.valid(b.tx) and not b.ready(b.tx) for b in beats[first.n:p.sent]
        ):
            mark("CASC_WR_2", first.tx)
        if beats[p.sent].advancing:
            mark("PIPE_ONCE_2", "write")
        held = []
        for b in beats[p.sent + 1:]:
            if not b.active or b.pipe[0] is not p:
                break
            held.append(b)
        if held and all(not b.valid(b.tx) for b in held):
            if all(not b.i["quiesce_i"] for b in held):
                mark("CASC_WR_3", first.tx)
            if len(held) >= 2:
                mark("PIPE_ONCE_1", "write")
            if sum(a.ready(first.tx) != b.ready(first.tx) for a, b in zip(held, held[1:])) >= 2:
                mark("PIPE_ONCE_3", first.tx)


def pipeline_coverage(beats, packets, mark):
    def stalled(b):
        return b.o["stall_scd_o"] or b.o["stall_mcd_o"]

    steps = [b for b in beats if b.advancing]
    pending_d = lambda b: b.i["scd_i"]["valid"] or b.i["mcd_i"]
    for b in beats:
        if b.active and not b.i["pipe_i"]["iss"] and pending_d(b):
            mark("PIPE_CTL_1", "advance" if b.advancing else "hold")
            if stalled(b):
                mark("PIPE_ISS_2")
    if any(len(run) >= 8 for run in groups(beats, lambda b: b.active and pending_d(b)
                                         and not b.i["pipe_i"]["iss"] and not any(b.pipe))):
        mark("PIPE_NO_SPEC_1")
    if any(len(run) >= 11 for run in groups(beats, lambda b: b.advancing)):
        mark("PIPE_STEP_2")
    issues = [b.i["pipe_i"]["iss"] for b in steps]
    if any(issues[n:n + 6] == [1, 0, 1, 0, 1, 0] for n in range(len(issues) - 5)):
        mark("PIPE_STEP_3")
    if any(len(run) >= 11 for run in groups(steps, lambda b: not b.i["pipe_i"]["iss"])):
        mark("PIPE_EMPTY_1")
    for a, b, c in zip(steps, steps[1:], steps[2:]):
        if a.i["pipe_i"]["iss"] and not b.i["pipe_i"]["iss"] and c.i["pipe_i"]["iss"]:
            if a.i["scd_i"]["valid"] and c.i["scd_i"]["valid"]:
                mark("PIPE_EMPTY_2", "read")
            if a.i["mcd_i"] and c.i["mcd_i"]:
                mark("PIPE_EMPTY_2", "write")
    for a, b in zip(packets, packets[1:]):
        if a.seq == 15 and b.seq == 0 and b.ordinal == a.ordinal + 1:
            mark("PIPE_SEQ_1")
        if b.ordinal == a.ordinal + 1 and any(
            x.advancing and not x.i["pipe_i"]["iss"] for x in beats[a.issue + 1:b.issue]
        ):
            mark("PIPE_SEQ_2")
    for p in packets:
        if p.ordinal == 0 and p.seq == 0 and any(
            not b.i["rst_n"] and b.i["tile_rst_n"] for b in beats[:p.issue]
        ):
            mark("PIPE_SEQ_3")
        mark("PIPE_ENV_CTL_1", f"{read_kind(p.read) if p.read else 'none'}_"
             f"{p.read['dst']['idx'] if p.read else 0}_mcd{int(p.write)}")

    external_step = [b.advancing for b in beats if b.active and not stalled(b) and not b.i["quiesce_i"]]
    if external_step.count(False) >= 3 and any(
        external_step[n:n + 5] == [True, False, False, True, False]
        for n in range(len(external_step) - 4)
    ):
        mark("PIPE_ENV_STEP_1")
    for run in groups(beats, lambda b: b.active and not b.advancing):
        following = beats[run[-1].n + 1:run[-1].n + 2]
        if not following or not following[0].advancing:
            continue
        for k, p in enumerate(run[0].pipe, 1):
            if p and (p.read or p.write):
                mark("PIPE_STEP_1", f"e{k}")
        if all(run[0].pipe):
            mark("PIPE_STEP_1", "one" if len(run) == 1 else "multiple")
        for k, field in ((1, "data_i"), (5, "scd_en_i")):
            p = run[0].pipe[k - 1]
            if p and (p.write if k == 1 else p.read):
                if len({b.i[field] for b in [*run, *following]}) == 1:
                    mark("PIPE_ENV_OPND_1", f"e{k}_{'one' if len(run) == 1 else 'multiple'}")
                    if len(run) >= 2:
                        mark("PIPE_OPND_HOLD_1", f"e{k}")
                    after = run[-1].n + 2
                    if after < len(beats) and beats[after].active and beats[after].i[field] != run[0].i[field]:
                        next_p = beats[after].pipe[k - 1]
                        if next_p and (next_p.write if k == 1 else next_p.read):
                            mark("PIPE_ENV_OPND_1", f"e{k}_change")

    for b, a in zip(beats, beats[1:]):
        if b.active and any(b.pipe) and a.active and not any(a.pipe) and a.o["idle_o"]:
            mark("PIPE_IDLE_2")
            mark("CASC_IDLE_1")
        if b.n and b.i["tile_rst_n"] and not b.i["rst_n"]:
            mark("CASC_ENV_RST_1")
            if b.push:
                mark("CASC_TILE_RST_1")
        if b.n and not b.i["tile_rst_n"] and not b.i["rst_n"]:
            mark("CASC_ENV_RST_2")
            if b.count == 2 and not a.ready("n") and not a.ready("w"):
                mark("CASC_TILE_RST_2")
                if a.n + 1 < len(beats) and beats[a.n + 1].ready("n"):
                    mark("CASC_TILE_RST_2", "ready_recovers")
        if not b.i["rst_n"] and b.n and beats[b.n - 1].i["rst_n"]:
            for k, p in enumerate(b.pipe, 1):
                if p and (p.read or p.write):
                    mark("PIPE_RST_1", f"e{k}_{'core' if b.i['tile_rst_n'] else 'tile'}")
            if all(b.pipe):
                mark("PIPE_RST_1")
            if all(p and (p.read or p.write) for p in b.pipe):
                mark("CASC_RST_1")
            prev = beats[b.n - 1]
            if not prev.advancing and any(prev.pipe):
                if prev.o["stall_scd_o"]:
                    mark("PIPE_RST_2", "read_stall")
                if prev.o["stall_mcd_o"]:
                    mark("PIPE_RST_2", "write_stall")
                if not stalled(prev):
                    mark("PIPE_RST_2", "external_hold")


def quiesce_coverage(beats, packets, mark):
    for interval in groups(beats, lambda b: bool(b.i["quiesce_i"])):
        first = interval[0]
        if not first.active:
            continue
        reset = [b for b in interval if not b.i["rst_n"]]
        if len(reset) >= 4:
            mark("PIPE_ENV_QUIESCE_1", "four" if len(reset) == 4 else "more")
        last = interval[-1].n
        if reset:
            if any(p.written is not None and p.issue > last for p in packets):
                mark("PIPE_QUIESCE_3", "read")
            if any(p.sent is not None and p.issue > last for p in packets):
                mark("PIPE_QUIESCE_3", "write")
            if any(p.written is not None and p.issue > last and p.popped and p.popped[0] < reset[0].n
                   for p in packets):
                mark("CASC_QUIESCE_2")
            edge = reset[0]
            if (edge.n > first.n and len(reset) >= 4 and not edge.o["idle_o"]
                    and all(not b.i["tile_rst_n"] for b in interval[edge.n - first.n:])
                    and beats[edge.n - 1].o["stall_mcd_o"]
                    and any(p.issue == last + 1 and p.sent == last + 2 and p.written is not None
                            and p.popped and p.popped[0] > last for p in packets)):
                e7 = edge.pipe[6]
                if e7 and e7.read and edge.o["vwr_o"]["we"]:
                    if edge.o["stall_scd_o"] and e7.pop_at is None:
                        mark("CASC_TILE_RST_2", "waiting_read")
                    if e7.pop_at is not None and e7.pop_at < edge.n and e7.written is None:
                        mark("CASC_TILE_RST_2", "read_before_writeback")
                elif edge.tx_pending and not edge.ready(edge.tx):
                    mark("CASC_TILE_RST_2", "waiting_write")
        if any(b.active and not b.o["idle_o"] for b in interval):
            mark("CASC_IDLE_2", "busy")
        if any(b.active and b.o["idle_o"] for b in interval):
            mark("CASC_IDLE_2", "idle")
        for k, p in enumerate(first.pipe[:7], 1):
            if p and p.read:
                mark("PIPE_QUIESCE_1", f"read_e{k}")
                if p.pop_at is not None and p.pop_at < first.n:
                    mark("PIPE_QUIESCE_1", "read_complete")
                if k >= 5 and p.enable and not first.count and (
                    p.pop_at is None or p.pop_at >= first.n
                ):
                    mark("CASC_QUIESCE_1", "waiting_read")
        if first.pop:
            mark("CASC_QUIESCE_1", "pop_on_entry")
        if first.push:
            mark("CASC_QUIESCE_1", "push_on_entry")
        writer = first.pipe[0]
        if writer and writer.write:
            if first.tx_pending:
                if not first.i["mcd_en_i"]:
                    mark("CASC_IDLE_3")
                    mark("PIPE_QUIESCE_1", "write_disabled")
                elif writer.issue == first.n - 1:
                    mark("PIPE_QUIESCE_1", "write_new")
                else:
                    mark("PIPE_QUIESCE_1", "write_waiting")
                    mark("CASC_QUIESCE_1", "waiting_write")
                if first.handshake(first.tx):
                    mark("CASC_QUIESCE_1", "send_on_entry")
                if writer.sent is not None and writer.sent - first.n >= 16:
                    mark("PIPE_QUIESCE_2", "write")
            else:
                mark("PIPE_QUIESCE_1", "write_complete")
        arrival = next((b for b in interval if b.push), None)
        if arrival and arrival.n >= first.n + 16 and all(
            b.active and b.o["stall_scd_o"] for b in beats[first.n:arrival.n + 1]
        ):
            mark("PIPE_QUIESCE_2", "read")


def sample(cycles, hit):
    """Record pin witnesses without using scenario names or generator state."""
    beats, packets = history(cycles)

    def mark(base, suffix=""):
        hit(f"{base}_{suffix}" if suffix else base)

    flow_coverage(beats, mark)
    config_coverage(beats, mark)
    transaction_coverage(beats, packets, mark)
    pipeline_coverage(beats, packets, mark)
    quiesce_coverage(beats, packets, mark)
