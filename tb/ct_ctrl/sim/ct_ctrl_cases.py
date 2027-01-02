"""Packet programs, cycle drivers and pin-based coverage for ct_ctrl."""

from dataclasses import dataclass, field
from itertools import permutations
import random

from ct_ctrl_env import TEMPLATES, config, loop_write, split
from ports import Ports


MASK = 0xfffff
ALL = 31
CTRL, STATUS, PBUS = 0x32000, 0x32004, 0x32038
DEBUG = (0x31100, 0x31120, 0x31130, 0x31140, 0x31150, 0x31160, 0x31170, 0x31180)
REGISTERS = DEBUG + (CTRL, STATUS, PBUS)
BOUNDS = (0x30000, 0x314fc, 0x31600, 0x32ffc)
HOLES = tuple(addr + 4 for addr, end in zip((0x2fffc, *DEBUG, 0x315fc, CTRL, STATUS, PBUS),
                                           (*DEBUG, 0x31500, CTRL, STATUS, PBUS, 0x33000))
              if addr + 4 < end)
ZOL = {0: "ls", 8: "le", 10: "lc"}
FQ_DEPTH = Ports("ct_ctrl").params["FQ_DEPTH"]
COMMAND_BITS = ("flush", "jump", "set_lc")
IEV = "call ret vec load store sget sput cget cput acq rel".split()
BRANCH = {
    "j": (1, 0, 0), "jl": (1, 1, 0), "jz": (2, 0, 0), "jnz": (3, 0, 0),
    "jp": (1, 0, 1), "jlp": (1, 1, 1), "jnzd": (3, 0, 1), "ret": (1, 0, 2),
}
STALL_BITS = {**{f"mem{b}": 1 << (11 + b) for b in range(4)},
              **{f"lock{b}": 1 << (7 + b) for b in range(4)},
              "ss": 64, "ms": 32, "scd": 16, "mcd": 8, "lockq": 4, "pbus": 2, "vec": 1}


@dataclass(frozen=True)
class Packet:
    """One D packet, its E1 operands/write intents and optional E2 vextract."""
    op: str = "nop"
    target: int = 0
    a: int = 0
    writes: tuple = ()       # (port, special register number, data)
    late: tuple = ()         # (special register number, data)
    events: tuple = ()
    size: int = 0            # zero selects the shortest fitting template
    length: int = field(init=False)
    bits: int = field(init=False)

    def __post_init__(self):
        slots = {}
        if self.op == "err":
            slots["nop"] = 1
        elif self.op in ("j", "jl", "jz", "jnz"):
            code = {"j": 2, "jl": 4, "jz": 6, "jnz": 0x10006}[self.op]
            slots["lng"] = self.target << 17 | code
        elif self.op in ("jp", "jlp", "jnzd", "ret", "done", "acq", "rel"):
            slots["alu"] = {"jp": 8, "jlp": 0x28, "jnzd": 0x18, "ret": 0x30,
                            "done": 0x10, "acq": 0x404, "rel": 4}[self.op]
        elif self.op.startswith("event"):
            slots["alu"] = int(self.op[-1]) << 18 | 0x20
        for event in self.events:
            key, value = {"load": ("lda", 0xa01), "store": ("st", 0xa00),
                          "sget": ("lda", 0x600), "sput": ("st", 0x7800),
                          "cget": ("lda", 2), "cput": ("st", 0x1f002), "vec": ("vec", 0)}[event]
            slots[key] = value
        if self.late:
            slots["mv"] = (self.late[0] * 8 + 7) << 15 | 0x4035
        # CTRL_ENV_OPND supplies write data separately. Use the matching scalar
        # move where the ISA has one, keeping the branch and event slots intact.
        for port, idx, data in self.writes:
            if idx == 10 and port == 0 and "alu" not in slots and "lng" not in slots:
                slots["alu"] = (data >> 6 & 31) << 15 | 1 << 9 | (data & 63) << 3 | 2
            elif idx == 10 and port == 1 and "lda" not in slots:
                slots["lda"] = (data & 2047) << 10 | 0x2b
            elif port == 2 and "lng" not in slots and not self.late:
                slots["mv"] = (idx * 8 + 7) << 15 | 0xb2
        for length, fixed, fields in TEMPLATES:
            if (not self.size or length == self.size) and slots.keys() <= fields.keys():
                nop = {"mv": 0x38, "vec": 0x1e0}
                bits = fixed | sum(slots.get(k, nop.get(k, 0)) << pos for k, pos in fields.items())
                object.__setattr__(self, "length", length)
                object.__setattr__(self, "bits", bits)
                return
        raise ValueError(f"No valid packet template for {self}")

    def drive(self, pc, inputs):
        inputs["d_pkt_i"] = dict(valid=1, pc=pc, len=self.length, bits=self.bits)
        if self.op == "err":
            inputs["sys_i"]["err"] = 1
            return
        kind, link, source = BRANCH.get(self.op, (0, 0, 0))
        branch = inputs["br_i"]
        branch.update(kind=kind, link=link)
        if kind:
            branch["tsel"] = source
            if not source:
                branch["target"] = self.target
        evt = 1 << int(self.op[-1]) if self.op.startswith("event") else 0
        inputs["sys_i"] = dict(done=int(self.op == "done"), err=0, evt=evt)
        flags = {name: int(name in self.events or name == self.op) for name in IEV}
        flags.update(call=link, vec=int(bool(self.late) or flags["vec"]))
        inputs["iev_i"] = flags


NOP = Packet()
ERROR = Packet("err")
DONE = Packet("done")


def program(packets, start=0):
    image = {}
    for packet in packets:
        image[start & 0x3fff] = packet
        start += packet.length
    return image


class Front:
    """ct_ifetch packet interface with independently variable delivery and link delays."""

    def __init__(self, image):
        self.image = image
        self.pc = None
        self.d = None
        self.remaining = self.delay = 0
        self.refill = False
        self.link = None

    def at(self, pc):
        return self.image.get(pc & 0x3fff, NOP)

    def drive(self, i):
        if self.d:
            self.d.drive(self.pc, i)
        else:
            i["d_pkt_i"]["valid"] = 0
        i["link_valid_i"] = int(self.link is not None and not self.delay)
        if i["link_valid_i"]:
            i["link_pc_i"] = self.link

    def advance(self, o, deliver, latency):
        cmd = o["fcmd_o"]
        if self.delay:
            self.delay -= 1
        # IF_SET_LC. Reload the count even when there is no redirect.
        if cmd["flush"] or cmd["jump"] or cmd["set_lc"]:
            self.count = cmd["lc"]
        if cmd["flush"] or cmd["jump"]:
            self.link = None
            if cmd["flush"]:
                self.pc, self.d = cmd["pc"] & ~1, None
                self.remaining = 0
                self.refill = True
            if cmd["jump"]:
                self.remaining = cmd["slots"]
                self.target = cmd["target"] & ~1
                # Look ahead without consuming D. The return PC uses the
                # sequential address after the final slot, even across a line.
                self.link = self.pc
                for _ in range(self.remaining):
                    self.link = (self.link + self.at(self.link).length) & MASK
                self.delay = latency - 1
            if cmd["flush"]:
                return
        if self.refill:
            # Earliest new PM request at t+1, return at t+2, registered D at t+3.
            self.refill = False
            return

        if self.d and o["pipe_o"]["iss"]:
            sequential = (self.pc + self.d.length) & MASK
            if self.remaining:
                self.remaining -= 1
                self.pc = sequential if self.remaining else self.target
            elif self.pc == o["zol_o"]["le"] and self.count != 1:
                self.pc = o["zol_o"]["ls"] & ~1
                self.count = (self.count - 1) & 0xffffffff
            else:
                self.pc = sequential
            self.d = None
        if self.pc is not None and not self.d and deliver and not (self.remaining == 1 and self.delay):
            self.d = self.at(self.pc)


def write(idx, data, stage=1):
    return dict(we=1, dst=dict(cls=7, idx=idx), data=data, stg=stage)


class Driver:
    """One producer per interface. All state advances on observed handshakes."""

    def __init__(self, ports, rng, image):
        self.ports, self.rng = ports, rng
        self.front = Front(image)
        self.pending = None
        self.requested = True
        self.idle = ALL
        self.new_packet = False
        self.e1 = self.e2 = self.operands = None
        self.debug = {}

    def stage_inputs(self, i):
        if self.operands is None:
            rng = self.rng
            writes = [dict(we=0) for _ in range(3)]
            self.operands = dict(a_i=i["a_i"], bp_i=i["bp_i"], lr_i=i["lr_i"])
            if self.e1:
                packet = self.e1
                if packet.op in ("jz", "jnz", "jnzd"):
                    self.operands["a_i"] = packet.a
                if packet.op in ("jp", "jlp", "jnzd"):
                    self.operands["bp_i"] = packet.target
                if packet.op == "ret":
                    self.operands["lr_i"] = packet.target
                for port in range(3):
                    if rng.random() < .4:
                        cls = rng.randrange(10)
                        indices = (range(32), range(8), range(8), range(8), range(8), range(8),
                                   range(4), (2, 4, 12), range(12), range(10))
                        dst = dict(cls=cls, idx=rng.choice(indices[cls]))
                        writes[port] = dict(we=1, dst=dst, stg=1 if port < 2 else rng.randint(1, 7),
                                            data=rng.getrandbits(32))
                for port, idx, data in packet.writes:
                    writes[port] = write(idx, data)
            if self.e2 and self.e2.late:
                assert not loop_write(writes[2])
                writes[2] = write(*self.e2.late, stage=2)
            self.operands["wr_i"] = writes
        for value, intent in zip(i["wr_i"], self.operands["wr_i"]):
            value.update(intent)
        for key in ("a_i", "bp_i", "lr_i"):
            i[key] = self.operands[key]

    def cycle(self, *, reset=False, request=None, cancel=True, stall=0, idle=ALL,
              deliver=True, latency=2, new_image=None):
        # Latch external waits separately so the monitor can check the driven
        # pins through reset, pause, and release without assuming a deadline.
        self.ports.external_waits = stall
        i = self.ports.noise(self.rng, rst_n=int(not reset), idle_i=idle, cfg_req_i=0)
        i["stall_i"] = dict(mem=stall >> 11, lock=stall >> 7 & 15,
                            **{k: int(bool(stall & v)) for k, v in STALL_BITS.items() if v < 128})
        i.update(self.debug)
        self.front.drive(i)
        if self.pending is None:
            self.pending = request
        if self.pending is not None and not (reset and cancel):
            i["cfg_req_i"] = 1
            i["cfg_we_i"], i["cfg_addr_i"], i["cfg_wdata_i"] = self.pending
        if not reset and self.ports.now()["core_rst_n_o"]:
            self.stage_inputs(i)
        out = yield i
        self.ports.external_waits = None
        if reset or out["cfg_ack_o"]:
            if reset:
                self.requested = True
            elif self.pending and self.pending[:2] == (1, CTRL):
                self.requested = bool(self.pending[2] & 2)
            self.pending = None
        if reset or not out["core_rst_n_o"]:
            self.front = Front(self.front.image if new_image is None else new_image)
            self.e1 = self.e2 = self.operands = None
            self.idle = ALL
            self.new_packet = False
        else:
            pipe = out["pipe_o"]
            self.new_packet = pipe["iss"]
            self.idle = idle
            if pipe["step"]:
                self.e2 = self.e1
                self.e1 = self.front.d if pipe["iss"] else None
                self.operands = None
            self.front.advance(out, deliver, latency)
        return out


class Rate:
    """Change one probability at a time, independently of all other rates."""

    def __init__(self, rng, *choices):
        self.rng, self.choices, self.left = rng, choices, 0

    def next(self):
        if not self.left:
            self.left = self.rng.randint(13, 93)
            self.rate = self.rng.choice(self.choices)
        self.left -= 1
        return self.rate


def random_image(rng):
    """Build short basic blocks with distinct PM offsets and reserved delay slots."""
    bases = [0]
    while len(bases) < 5:
        address = rng.getrandbits(20)
        offset = address & 0x3fff
        if offset < 0x3e00 and all(abs(offset - (base & 0x3fff)) >= 512 for base in bases):
            bases.append(address)

    def unmatched(data):
        # Keep accidental ends outside all executable blocks, including slots.
        if any(0 <= (data & 0x3fff) - (base & 0x3ffe) < 512 for base in bases):
            return data | 1
        return data

    image = {}
    branch_rate = rng.choice((.06, .24, .55))
    write_rate = rng.choice((.06, .17, .36))
    stop_rate = rng.choice((.008, .03, .08))
    for base in bases:
        packets = [NOP]
        if base == 0 and rng.random() < .35:
            count = rng.choice((0, 1, 2, 3, 0xffffffff, rng.getrandbits(32)))
            body = [Packet(size=rng.randrange(2, 17, 2)) for _ in range(rng.randrange(7))]
            end = 18 + sum(p.length for p in body)
            setup = ((0, 10, count), (2, 8, end), (1, 0, rng.choice((18, 19))))
            packets += [Packet(writes=setup, size=16), *body, Packet("event1")]
        elif base == 0 and rng.random() < .06:
            packets = [ERROR]
        distance = 6
        for _ in range(21):
            roll = rng.random()
            if roll < stop_rate:
                packets.append(rng.choice((DONE, ERROR)))
                distance += 1
                continue
            if distance >= 6 and rng.random() < branch_rate:
                op, distance = rng.choice(tuple(BRANCH)), 0
            else:
                op = rng.choice(("nop", "nop", "nop", "acq", "rel", "event0", "event1", "event2", "event3"))
            distance += 1
            events = tuple(k for k in (rng.choice((None, None, "load", "sget", "cget")),
                                       rng.choice((None, None, "store", "sput", "cput")),
                                       rng.choice((None, "vec"))) if k)
            writes, late = [], ()
            free_mv = not packets[-1].late
            if rng.random() < write_rate:
                regs = rng.sample(tuple(ZOL), rng.choice((1, 1, 2, 3 if free_mv else 2)))
                for port, idx in zip(rng.sample(range(3 if free_mv else 2), len(regs)), regs):
                    data = rng.getrandbits(32)
                    if idx == 8:
                        data = unmatched(data)
                    elif idx == 10:
                        data = rng.choice((0, 1, 2, 0xffffffff, data))
                    writes.append((port, idx, data))
            if (op not in ("j", "jl", "jz", "jnz") and all(w[0] != 2 for w in writes)
                    and rng.random() < write_rate):
                idx = rng.choice(tuple(ZOL))
                data = rng.getrandbits(32)
                late = (idx, unmatched(data) if idx == 8 else data)
            a = rng.choice((0, 1, 1 << 31, 0xffffffff, rng.getrandbits(32)))
            if op == "nop" and not writes and not late and rng.random() < .5:
                packets.append(Packet(size=rng.randrange(2, 17, 2)))
            else:
                packets.append(Packet(op, rng.choice(bases[1:]), a, tuple(writes), late, events))
        image.update(program(packets, base & ~1))
    return image


def random_zol_image(rng, depth):
    """Bias writes toward both sides of the KEEP threshold and adjacent steps."""
    limit = depth + 4

    def count():
        return rng.choice((0, 1, 2, 0xffffffff, rng.getrandbits(32)))

    def writer(reg, value, *, op="nop", target=0, late=()):
        ports = rng.sample(range(2 if late or packets[-1].late else 3), 2)
        writes = [(ports[0], reg, value)]
        if reg != 10 and rng.random() < .65:
            writes.append((ports[1], 10, count()))
        return Packet(op, target, rng.choice((0, 1)), tuple(writes), late, size=16)

    # Vary the offset within the block independently of the LE low bits.
    # Odd LE values keep writes and branches away from actual loop ends.
    packets = [Packet(size=16), Packet(size=rng.randrange(2, 17, 2))]
    block = sum(p.length for p in packets) >> 4
    for _ in range(rng.randint(1, 3)):
        # Both LE writes are relative to the packet after the second write.
        for _ in range(2):
            gap = rng.choice((-1, 0, limit - 1, limit, limit, limit + 1, limit + 2))
            end = (block + 2 + gap) << 4 | rng.randrange(1, 16, 2)
            packets.append(writer(8, rng.getrandbits(12) << 20 | end))
        block += 2

    if rng.random() < .3:
        # The last real packet and its delayed write advance during drain.
        packets += [DONE, writer(10, count()), writer(10, count()), NOP,
                    writer(0, rng.getrandbits(32), late=(10, count()))]
        return program(packets)

    target = rng.randrange(0x800, 0x3e00, 2)
    op = rng.choice(("jp", "jlp", "jnzd"))
    packets += [writer(10, count()), writer(10, count(), op=op, target=target)]
    for slot in range(1, 6):
        if rng.random() < .4 or slot == 5:
            packets.append(writer(10, count()) if rng.random() < .7 else Packet(late=(10, count())))
        else:
            packets.append(Packet(size=rng.randrange(2, 17, 2)))
    tail = [writer(10, count()), writer(10, count()), DONE]
    packets += [writer(10, count()), rng.choice((DONE, ERROR))]
    return program(packets) | program(tail, target)


def random_access(driver, out, rng, soft_rate):
    data = rng.getrandbits(32)
    chance = rng.random()
    if driver.requested and chance < .75:
        mode = rng.choice((0, 1, 1, 1, 1, 3))
    elif chance < soft_rate or (out["core_done_o"] or out["core_error_halt_o"]) and chance < .50:
        mode = rng.choice((2, 3))
    elif not out["core_enable_o"] and chance < .70:
        mode = 1
    elif chance < .11:
        mode = 0
    elif chance < .19:
        return 1, PBUS, data
    elif chance < .38:
        addr = rng.randrange(0x30000, 0x33000, 4)
        if 0x31500 <= addr < 0x31600:
            addr = rng.choice(BOUNDS)
        return rng.randrange(2), addr, data
    else:
        return int(rng.random() < .12), rng.choice((*REGISTERS, STATUS, STATUS)), data
    return 1, CTRL, data & ~3 | mode


def random_trace(ports, rng):
    driver = Driver(ports, rng, {})
    deliver = Rate(rng, 1, 1, .85, .5, .2)
    stall = Rate(rng, 0, .08, .25, .55, .87)
    finish = Rate(rng, 1, .6, .18, .04)
    start = Rate(rng, .05, .45, .95)
    access = Rate(rng, .15, .45, .88, 1)
    soft = Rate(rng, .005, .02, .06)
    link = Rate(rng, 2, 3, 7, 23)
    previous_reset = previous_core = True
    for t in range(12000):
        reset = t in (0, 8999, 11999) or rng.random() < (.32 if previous_reset else .004)
        # CTRL_ENV_STALL: make the complete decision before observing any outputs.
        stalls = 0
        if rng.random() < stall.next():
            stalls = rng.choice((1 << rng.randrange(15), rng.getrandbits(15), rng.choice(tuple(STALL_BITS.values()))))
        arrival = rng.random() < deliver.next()
        latency = rng.randint(2, link.next())
        busy, done = start.next(), finish.next()
        idle = driver.idle
        for bit in range(5):
            if driver.new_packet and rng.random() < busy:
                idle &= ~(1 << bit)
            if rng.random() < done:
                idle |= 1 << bit
        request = image = None
        if not reset:
            now = ports.now()
            if not now["core_rst_n_o"] and previous_core:
                image = random_image(rng) if t < 9000 else random_zol_image(rng, ports.params["FQ_DEPTH"])
            previous_core = now["core_rst_n_o"]
            if not driver.pending and rng.random() < access.next():
                request = random_access(driver, now, rng, soft.next())
        else:
            previous_core = True
        yield from driver.cycle(reset=reset, cancel=rng.choice((False, True)), request=request,
                                stall=stalls, idle=idle, deliver=arrival, latency=latency, new_image=image)
        previous_reset = reset


# A point is sampled only after the corresponding outputs have been compared.
EXCLUDED = {
    "CFG_ACK_2": "CTRL_CFG_LAT fixes every response at acceptance + 1. There are no wait states.",
    "CFG_ACK_3": "The first possible reset after acceptance already carries the response (CFG_RDATA_3).",
}
POINTS = {}


def point(name, description, variants=()):
    if variants:
        for variant in variants:
            POINTS[f"{name}_{str(variant).upper()}"] = f"{description} ({variant})"
    else:
        POINTS[name] = description


PHASES = ("reset", "run", "quiesce")
REG_NAMES = ("pc", "sp", "lr", "ls", "le", "lc", "cr", "sr", "control", "status", "pbus")
STATUS_FIELDS = dict(pbus=21, done=20, error=19, mcd=15, scd=14, ms=12, ss=10,
                     lock=6, mem=2, reset=1, enable=0)
STALL_EVENTS = dict(mem="mem", lock="lock", ss="strm", ms="strm", scd="casc", mcd="casc")
DECODE_OPS = (*BRANCH, "none", "done", "err", "event0", "event1", "event2", "event3", *IEV)
point("CTRL_ENV_FETCH_1", "At least 16 consecutive issues with uninterrupted delivery")
point("CTRL_ENV_FETCH_2", "Several different delivery gaps followed by issue without a redirect")
point("CTRL_ENV_FETCH_3", "At least ten cycles waiting for link in E4 before the write")
point("CTRL_ENV_DEC_1", "D control observed through issue or error drain", DECODE_OPS)
point("CTRL_ENV_OPND_1", "Held E1 operands and live loop write through stall and release")
point("CTRL_ENV_OPND_2", "Vextract reaches E2 and writes through port 2")
point("CTRL_ENV_STALL_1", "One isolated stall bit blocks issue and raises core stall", STALL_BITS)
point("CTRL_ENV_STALL_2", "Several reasons block a ready packet together")
point("CTRL_ENV_IDLE_1", "Last idle bit rises before reset or halt", range(5))
point("CTRL_RUN_1", "Only this run qualification is missing", ("phase", "enable", "started", "halted"))
point("CTRL_PHASE_1", "Observed phase transition", ("reset_run", "run_quiesce", "quiesce_reset"))
point("CTRL_PHASE_2", "Software holds reset longer than the minimum")
point("CTRL_PHASE_3", "Quiesce length before reset", ("minimum", "long"))
point("CTRL_RST_OUT_1", "Observed reset and quiesce pins", PHASES)
point("CTRL_SOFT_RST_1", "One or several intervening cycles between set and clear, then RUN", ("one", "many"))
point("CTRL_SOFT_RST_2", "Completed soft reset requested while", ("running", "halted", "paused"))
point("CTRL_SOFT_RST_3", "Same program and issue PCs through DONE halt on both sides of soft reset")
point("CTRL_START_1", "One control write clears reset and sets enable, first packet issues")
point("CTRL_START_2", "Reset cleared before enabling, first packet issues")
point("CTRL_START_3", "Enable already high in RESET, first packet issues")
point("CTRL_PAUSE_1", "Pause and resume at branch or slot, reach target and DONE", range(6))
point("CTRL_PAUSE_1", "Pause and resume around refetch, reach successor and DONE",
      ("write", "ban1", "ban2", "fetch"))
point("CTRL_PAUSE_1", "Pause and resume during drain through halt", [f"drain{n}" for n in range(12)])
point("CTRL_PAUSE_1", "Pause during a held stall, resume and complete", ("stall",))
point("CTRL_ISS_1", "Only one issue qualification fails",
      ("run", "stall", "link", "valid", "refetch", "drain", "error"))
point("CTRL_STEP_1", "Drain before step eleven", ("stalled", "advancing"))
point("CTRL_BUBBLE_1", "No step in the gap between issues", ("one", "many"))
point("CTRL_SEQ_1", "Sequence wraps from 15 to 0")
point("CTRL_SEQ_2", "Same sequence from first drain cycle through halt")
point("CTRL_SEQ_3", "First issue after soft reset starts at zero")
point("CTRL_BR_COND_1", "E1 decision observed on next command",
      ("none", "always", "z_true", "z_false", "nz_true", "nz_false"))
point("CTRL_BR_COND_2", "Conditional decision uses bit 31 alone")
point("CTRL_BR_TARGET_1", "Distinct E1 target source appears on jump", ("imm", "p", "lr"))
point("CTRL_JUMP_1", "Taken branch held by stall for at least two cycles")
point("CTRL_JUMP_2", "Two taken transfers exactly six issues apart")
point("CTRL_JUMP_3", "Branch writes LC and produces jump with the updated count")
point("CTRL_LINK_1", "E4 writes LR and advances", ("direct", "indirect"))
point("CTRL_LINK_2", "Delay slots span a PM line and link writes the sequential return PC")
point("CTRL_LINK_HOLD_1", "Link valid when entering E4 or rises after a wait",
      ("entry", "other_stall", "link_only"))
point("CTRL_LINK_HOLD_2", "Drain advances past E4 call without link or LR write")
point("CTRL_ZOL_WR_1", "Loop write observed on following cycle",
      [f"p{port}_{name}" for port in range(3) for name in ZOL.values()])
point("CTRL_ZOL_WR_2", "Only E2 writes a loop register")
point("CTRL_ZOL_WR_3", "E1 and E2 write together", ("different", "same"))
point("CTRL_ZOL_WR_4", "Live loop write stalled with old value, then committed")
point("CTRL_ZOL_DEC_1", "Loop count after advancing past LE", ("zero", "one", "two", "large"))
point("CTRL_ZOL_DEC_2", "Stalled at LE before decrement")
point("CTRL_ZOL_DEC_3", "Predecessor wrote LC, refetch, then advance past LE")
point("CTRL_ZOL_SET_1", "Port writes LC and the next command sets the count", range(3))
point("CTRL_ZOL_SET_2", "E2 vextract supplies the count in the command")
point("CTRL_ZOL_SET_3", "LC and another register written in the same step", ("ls", "le"))
point("CTRL_ZOL_SET_4", "Taken branch itself writes the count on jump")
point("CTRL_ZOL_SET_5", "Two consecutive cycles write distinct counts and produce consecutive commands")
point("CTRL_ZOL_SET_6", "Set the count at loop end P before the decremented refetch count")
point("CTRL_ZOL_KEEP_1", "Empty P during drain forces refetch")
point("CTRL_ZOL_KEEP_2", "Nonempty P fails only one keep condition", ("slot", "distance"))
point("CTRL_ZOL_KEEP_3", "Only the selected LE is at the boundary, the other is farther away",
      ("old_near", "old_far", "new_near", "new_far"))
point("CTRL_ZOL_KEEP_4", "Unchanged LE before P", ("same_block", "earlier_block"))
point("CTRL_ZOL_KEEP_5", "One loop register changes, next packet issues without refetch", ZOL.values())
point("CTRL_ZOL_KEEP_6", "Adjacent writing packets and their refetch outcomes",
      ("2_kept", "3_kept", "2_one_refetch", "3_one_refetch"))
point("CTRL_ZOL_KEEP_7", "Fetch retained with P at a taken branch or its target", ("branch", "target"))
point("CTRL_ZOL_KEEP_8", "Fetch retained after an untaken conditional branch")
point("CTRL_ZOL_KEEP_9", "Ready D stalled at t+1 issues on release without refetch")
point("CTRL_ZOL_KEEP_10", "Observe the decision at distance six for the active FQ_DEPTH", (FQ_DEPTH,))
point("CTRL_ZOL_REFETCH_1", "Flush two cycles after write with successor",
      ("empty", "last", "slot", "loop", "linear"))
point("CTRL_ZOL_REFETCH_2", "Refetch with numbered slot P", range(1, 6))
point("CTRL_ZOL_REFETCH_3", "Taken branch has its own E1 loop write")
point("CTRL_ZOL_REFETCH_4", "E2 write produces refetch with E1", ("ordinary", "branch", "slot"))
point("CTRL_ZOL_REFETCH_5", "Adjacent issued packets each write and cause refetch", (2, 3))
point("CTRL_ZOL_REFETCH_6", "Stall on blocked cycle, flush still on time", (1, 2))
point("CTRL_ZOL_REFETCH_7", "Refetch while draining")
point("CTRL_CMD_IDLE_1", "No unrequested command bit in any cycle")
point("CTRL_CMD_IDLE_2", "Only this command bit is asserted", COMMAND_BITS)
point("CTRL_DONE_1", "DONE followed within four issues by", ("branch", "loop", "done"))
point("CTRL_DONE_2", "Unimplemented fifth packet held until DONE halt")
point("CTRL_ERR_1", "First packet errors and reaches error halt")
point("CTRL_ERR_2", "Unimplemented delay slot reaches error halt")
point("CTRL_ERR_3", "Error replaces DONE at following position", range(1, 5))
point("CTRL_ERR_4", "Blocked wrong-path error flushed, different PC issues without error halt")
point("CTRL_DRAIN_1", "All eleven drain advances individually stalled before release")
point("CTRL_HALT_1", "Idle ready throughout drain or late after eleven steps", ("early", "late"))
point("CTRL_HALT_2", "Halt output rises", ("done", "error"))
point("CTRL_LONG_WAIT_1", "Single stall field causes long wait", ("lock", "ss", "ms", "scd", "mcd", "lockq", "pbus"))
point("CTRL_LONG_WAIT_2", "Isolated short stall does not cause long wait", ("mem", "vec"))
point("CTRL_EVT_STALL_1", "Isolated stall generates event on next cycle", STALL_EVENTS)
point("CTRL_EVT_STALL_2", "Paused stall generates no event")
point("CTRL_EVT_RUN_1", "Active and disabled change after", ("start", "pause", "halt"))
point("CTRL_EVT_PKT_1", "One event pulse after a multi-cycle E1 stall")
point("CTRL_EVT_PKT_2", "E1 event reaches registered output", (*IEV, "event0", "event1", "event2", "event3", "pm_oor"))
point("CTRL_EVT_PKT_3", "PM boundary event sample", ("3ffe", "4000"))
point("CTRL_STALL_OUT_1", "Registered core stall after", ("stall", "clear", "disabled"))
point("CTRL_EN_OUT_1", "Enable bit visible on response", ("core0", "core1", "pbus0", "pbus1"))
point("CTRL_CFG_LAT_1", "Write followed immediately by a read of the same register")
point("CTRL_CFG_VAL_1", "Read nonzero register field", (*REG_NAMES[:8], "control_reset", "control_enable", "pbus"))
point("CTRL_CFG_VAL_1", "Read set status field", ["status_" + k for k in STATUS_FIELDS])
point("CTRL_CFG_VAL_2", "All debug registers read during one uninterrupted pause")
point("CTRL_RST_1", "Tile reset during phase, reset state observed", PHASES)
point("CTRL_CORE_RST_1", "Every cycle of soft reset through RUN holds the core in reset")
point("CFG_ENV_HOLD_1", "Request held from acceptance through response", ("wait", "ack"))
point("CFG_ENV_HOLD_2", "Request withdrawn at first reset while response arrives")
point("CFG_ENV_ADDR_1", "Completed access to range boundary", [f"{a:x}" for a in BOUNDS])
point("CFG_ACK_1", "Pulse exactly one cycle after acceptance")
point("CFG_ONCE_1", "New request immediately after response", ("changed", "identical"))
point("CFG_ONCE_2", "Request stays high into reset just after response")
point("CFG_ONCE_3", "Several idle cycles after response")
point("CFG_RDATA_1", "Nonzero read response")
point("CFG_RDATA_2", "Zero response to write")
point("CFG_RDATA_3", "Read response in first reset cycle")
point("CFG_RAZ_WI_1", "Completed access in unimplemented interval",
      [f"{addr:x}_{op}" for addr in HOLES for op in ("read", "write")])
point("CFG_RAZ_WI_2", "Write all ones then read with reserved bits zero",
      [name for name in REG_NAMES if name != "lc"])

# Interactions beyond the verification table.
point("CTRL_ZOL_WR_1", "Three distinct destinations in one step",
      ["_".join(order) for order in permutations(ZOL.values())])
point("CTRL_ZOL_REFETCH_1", "Back-to-back drain writes with overlapping refetch", ("overlap",))
point("CTRL_ZOL_SET_2", "Delayed LC write overlaps a drain flush, both flags visible", ("flush",))
point("CTRL_ZOL_SET_5", "Two consecutive writes of the same count both set LC", ("same",))
point("CTRL_ZOL_SET_5", "Adjacent count writes separated by a stall with no repeated command", ("stall",))
point("CTRL_ZOL_KEEP_3", "Block subtraction wraps across address zero at the boundary",
      ("wrap_near", "wrap_far"))
point("CTRL_ZOL_KEEP_5", "Retained count controls a later loop back and exit", ("loop",))
point("CTRL_ERR_4", "Error immediately after a retained update drains to error halt", ("kept",))
point("CTRL_JUMP_3", "Branch writes only a bound, jump carries unchanged nonreset LC", ("ls", "le"))
point("CTRL_ERR_2", "Error while waiting for LR still drains", ("link",))
point("CTRL_ERR_1", "Stalled error enters drain before stall release", ("stall",))
point("CTRL_HALT_2", "Halt survives enable clear and set", ("sticky",))
point("CTRL_START_1", "Exactly four active reset cycles before RUN", ("minimum",))
point("CTRL_CFG_VAL_1", "Read captures old LC on same edge as writeback", ("old_lc",))
point("CTRL_CFG_VAL_1", "Read captures old PC on same edge as issue", ("old_pc",))
point("CTRL_SEQ_1", "Stall at 15 followed by wrap", ("stall",))
point("CTRL_BR_TARGET_1", "Odd target preserved on command, fetched aligned", ("odd",))
point("CTRL_LINK_HOLD_1", "Link write stays visible across stall and release", ("held",))
point("CTRL_SOFT_RST_2", "Soft reset interrupts incomplete drain", ("draining",))
point("CTRL_LONG_WAIT_1", "Long wait during pause while core stall stays low", ("pause",))
point("CTRL_ZOL_DEC_1", "Counter wraps then loop body issues again", ("wrap",))
point("CTRL_ZOL_REFETCH_1", "Sequential refetch PC wraps at 20 bits", ("wrap",))
point("CTRL_CFG_VAL_1", "Standalone direction sampled in status",
      [f"status_{field}{bit}" for field in ("mem", "lock") for bit in range(4)])
point("CTRL_HALT_1", "All idle at the eleventh step, halt only two cycles later", ("eleven",))
point("CTRL_ISS_1", "A ready D packet issues on the first cycle after a stall", ("release",))
point("CTRL_LINK_1", "LR write during a paused E4 and again on resume", ("pause",))


class Beat:
    """One observation. A stage points back to the cycle that issued its packet."""

    def __init__(self, t, record):
        self.t = t
        self.i, self.o = record["in"], record["out"]
        self.d, self.br, self.sys = self.i["d_pkt_i"], self.i["br_i"], self.i["sys_i"]
        self.pc = self.d["pc"]
        self.pipe, self.cmd, self.zol = self.o["pipe_o"], self.o["fcmd_o"], self.o["zol_o"]
        self.iss, self.step = self.pipe["iss"], self.pipe["step"]
        self.writes = [(p, w) for p, w in enumerate(self.i["wr_i"]) if loop_write(w)]
        self.stalls = {k: v for k, v in self.i["stall_i"].items() if v}
        self.phase = "reset" if not self.o["core_rst_n_o"] else "quiesce" if self.o["quiesce_o"] else "run"
        self.halt = self.o["core_done_o"] or self.o["core_error_halt_o"]
        self.enable = self.o["core_enable_o"]
        self.live = self.i["rst_n"]
        self.access = config(self.i) if self.live and self.i["cfg_req_i"] and not self.o["cfg_ack_o"] else None
        self.control = self.access[2] & 3 if self.access and self.access[:2] == (1, CTRL) else None
        self.slot = 0
        self.refetch = False
        self.distances = ()
        self.leave = None
        self.jump = False
        self.last = None
        self.follow = None

    @property
    def call(self):
        return self.e4 and self.e4.br["link"]

    @property
    def ready(self):
        return self.d["valid"] and not self.sys["err"]

    @property
    def link_wait(self):
        return bool(self.call and not self.i["link_valid_i"] and not self.drain)

    @property
    def pulse(self):
        event = self.o["cevt_o"]
        return event["instr"] or any(event["iev"].values()) or event["pm_oor"]


def observations(cycles):
    beats = [Beat(t, record) for t, record in enumerate(cycles)]
    for a, b in zip(beats, beats[1:]):
        a.follow, b.last = b, a
    stages = [None] * 4
    started = False
    issued = blocked = drained = 0
    done = error = None
    for b in beats:
        if not b.live or b.phase == "reset":
            stages = [None] * 4
            started = False
            issued = blocked = drained = 0
            done = error = None
        b.start = b.live and not started and b.cmd["flush"]
        started |= bool(b.start)
        b.started = started
        b.run = b.live and started and b.enable and b.phase == "run" and not b.halt
        b.number, b.blocked = issued, blocked
        b.e1, b.e2, _, b.e4 = stages
        b.drain = error is not None or (done is not None and issued == done.number + 5)
        b.drained = drained
        b.fault = b.run and not b.drain and not blocked and b.d["valid"] and b.sys["err"]
        if not b.live:
            continue
        if b.fault:
            error = b
        blocked = max(0, blocked - 1)
        if b.step:
            if b.drain:
                drained += 1
            if b.e1:
                b.e1.leave = b
                b.e1.jump = bool(b.iss and b.follow and b.follow.cmd["jump"] and not b.follow.cmd["flush"])
                if b.e1.jump:
                    b.slot = 1
                elif 0 < b.e1.slot < 5:
                    b.slot = b.e1.slot + 1
            if b.writes and b.follow:
                # P is the packet issued on this edge, or empty in drain.
                if b.iss:
                    b.distances = tuple(((end >> 4) - (b.pc >> 4)) & 0xffff
                                        for end in (b.zol["le"], b.follow.zol["le"]))
                b.refetch = not b.iss or bool(b.slot) or min(b.distances) < FQ_DEPTH + 4
                if b.refetch:
                    blocked = 2
            stages = [b if b.iss else None] + stages[:3]
        if b.iss:
            issued += 1
            if b.sys["done"] and done is None:
                done = b
    return beats


def sample_config(beats, mark):
    paused = set()
    snapshot = None
    status_mask = sum(1 << bit for bit in STATUS_FIELDS.values()) | 0x3fc
    masks = dict(zip(REGISTERS, (MASK, MASK, MASK, MASK, MASK, 0xffffffff, 0xfffffff,
                                0x7fffff, 3, status_mask, 1)))
    for b in beats[:-1]:
        n = b.follow
        state = (b.zol, b.pipe["seq"], b.i["sp_i"], b.i["lr_i"], b.i["cr_i"], b.i["sr_i"])
        if b.enable or not b.started or b.phase != "run" or b.halt or state != snapshot:
            paused.clear()
        snapshot = state
        if not b.access or not n.o["cfg_ack_o"]:
            continue
        we, addr, data = b.access
        result = n.o["cfg_rdata_o"]
        after = n.follow
        if after and not after.o["cfg_ack_o"]:
            mark("CFG_ACK_1")
        if not n.live:
            if not n.i["cfg_req_i"]:
                mark("CFG_ENV_HOLD_2")
            if not we and result:
                mark("CFG_RDATA_3")
        elif n.i["cfg_req_i"] and config(n.i) == b.access:
            mark("CFG_ENV_HOLD_1", "wait")
            mark("CFG_ENV_HOLD_1", "ack")
        if addr in BOUNDS:
            mark("CFG_ENV_ADDR_1", f"{addr:x}")
        if we and result == 0:
            mark("CFG_RDATA_2")
        if not we and result:
            mark("CFG_RDATA_1")
        if addr in HOLES and not result:
            mark("CFG_RAZ_WI_1", f"{addr:x}_{'write' if we else 'read'}")
        if we and addr in (CTRL, PBUS):
            output = "core_enable_o" if addr == CTRL else "pbus_en_o"
            if n.o[output] == data & 1:
                mark("CTRL_EN_OUT_1", ("core" if addr == CTRL else "pbus") + str(data & 1))
        if not we and addr in REGISTERS:
            if addr in DEBUG:
                if result:
                    mark("CTRL_CFG_VAL_1", REG_NAMES[REGISTERS.index(addr)])
                if b.started and not b.enable and not b.halt and b.phase == "run" and n.live and not n.enable:
                    paused.add(addr)
                    if paused == set(DEBUG):
                        mark("CTRL_CFG_VAL_2")
                if addr == 0x31160 and b.step and b.writes and result == b.zol["lc"] != n.zol["lc"]:
                    mark("CTRL_CFG_VAL_1", "old_lc")
                if addr == 0x31100 and b.iss and b.e1 and result == b.e1.pc != b.pc:
                    mark("CTRL_CFG_VAL_1", "old_pc")
            elif addr == STATUS:
                for field, bit in STATUS_FIELDS.items():
                    if result >> bit & (15 if field in ("mem", "lock") else 1):
                        mark("CTRL_CFG_VAL_1", "status_" + field)
                    if field in ("mem", "lock") and len(b.stalls) == 1:
                        direction = b.stalls.get(field, 0)
                        if direction.bit_count() == 1 and result >> bit & 15 == direction:
                            mark("CTRL_CFG_VAL_1", f"status_{field}{direction.bit_length() - 1}")
            elif addr == CTRL:
                if result & 2:
                    mark("CTRL_CFG_VAL_1", "control_reset")
                if result & 1:
                    mark("CTRL_CFG_VAL_1", "control_enable")
            elif result & 1:
                mark("CTRL_CFG_VAL_1", "pbus")
        if not n.live or not after or not n.i["cfg_req_i"] or config(n.i) != b.access:
            continue
        if after.access and after.follow and after.follow.o["cfg_ack_o"]:
            mark("CFG_ONCE_1", "identical" if b.access == after.access else "changed")
            if we and after.access[:2] == (0, addr) and addr in REGISTERS:
                mark("CTRL_CFG_LAT_1")
                if data == 0xffffffff and addr != 0x31160 and not after.follow.o["cfg_rdata_o"] & ~masks[addr]:
                    mark("CFG_RAZ_WI_2", REG_NAMES[REGISTERS.index(addr)])
        if not after.live and after.i["cfg_req_i"] and config(after.i) == b.access and after.follow:
            if not after.follow.o["cfg_ack_o"]:
                mark("CFG_ONCE_2")
        quiet = beats[b.t + 2:b.t + 5]
        if len(quiet) == 3 and all(x.live and not x.i["cfg_req_i"] and not x.o["cfg_ack_o"] for x in quiet):
            mark("CFG_ONCE_3")


def sample_phases(beats, mark):
    reset_age = quiesce_age = 0
    request = 1
    setting = clear = None
    soft = pending_soft = False
    start_style = None
    enabled_in_reset = False
    last_program = []
    program_now = []
    completed = False
    for b in beats[:-1]:
        n = b.follow
        if not b.live:
            if b.last and b.last.live and n.phase == "reset" and not n.enable and n.pipe["seq"] == 0:
                mark("CTRL_RST_1", b.phase)
            reset_age = quiesce_age = 0
            request = 1
            setting = clear = start_style = None
            enabled_in_reset = soft = pending_soft = False
            last_program, program_now = [], []
            completed = False
            continue
        mark("CTRL_RST_OUT_1", b.phase)
        if b.phase == "reset":
            reset_age += 1
            enabled_in_reset |= bool(b.enable)
            if request and reset_age > 4 and n.phase == "reset":
                mark("CTRL_PHASE_2")
            if n.phase == "run" and not request and reset_age >= 4:
                mark("CTRL_PHASE_1", "reset_run")
                if soft:
                    window = beats[b.t - reset_age + 1:b.t + 1]
                    if all(not any(x.pipe.values()) and not x.halt and not any(x.cmd[k] for k in COMMAND_BITS)
                           for x in window):
                        mark("CTRL_CORE_RST_1")
                    if setting and clear and clear.t > setting.t:
                        mark("CTRL_SOFT_RST_1", "one" if clear.t - setting.t == 2 else "many")
                        state = ("halted" if setting.halt else "running" if setting.run
                                 else "paused" if setting.started and not setting.enable else None)
                        if state:
                            mark("CTRL_SOFT_RST_2", state)
                        if setting.drain and setting.drained < 11:
                            mark("CTRL_SOFT_RST_2", "draining")
                    pending_soft = True
                    soft = False
                setting = None
        elif b.phase == "run":
            if n.phase == "quiesce" and request:
                mark("CTRL_PHASE_1", "run_quiesce")
                quiesce_age = 0
        else:
            quiesce_age += 1
            if n.phase == "reset" and quiesce_age >= 2 and b.i["idle_i"] == ALL:
                mark("CTRL_PHASE_1", "quiesce_reset")
                if quiesce_age == 2:
                    mark("CTRL_PHASE_3", "minimum")
                if quiesce_age >= 10:
                    mark("CTRL_PHASE_3", "long")
                last_program, program_now = program_now if completed else [], []
                completed = False
                soft = True
                reset_age = 0
                enabled_in_reset = False

        if b.control is not None:
            if b.control & 2 and not request and b.phase == "run":
                setting, clear = b, None
            if request and not b.control & 2:
                clear = b
                start_style = 1 if not b.enable and b.control & 1 else None
            elif clear and clear.control == 0 and b.control == 1 and not b.enable:
                start_style = 2
            request = b.control >> 1

        if b.iss:
            program_now.append((b.pc, b.d["bits"]))
            if b.number == 0 and b.pipe["seq"] == 0 and b.pc == 0:
                if start_style:
                    mark(f"CTRL_START_{start_style}")
                    if start_style == 1 and reset_age == 4:
                        mark("CTRL_START_1", "minimum")
                if enabled_in_reset:
                    mark("CTRL_START_3")
                if pending_soft:
                    mark("CTRL_SEQ_3")
                    pending_soft = False
                start_style = None
        if b.o["core_done_o"] and program_now and not completed:
            completed = True
            if program_now == last_program and len(program_now) >= 5:
                mark("CTRL_SOFT_RST_3")
        if b.last and b.i["idle_i"] == ALL and (n.halt and not b.halt or b.phase == "quiesce" and n.phase == "reset"):
            mask = ALL ^ b.last.i["idle_i"]
            if mask.bit_count() == 1:
                mark("CTRL_ENV_IDLE_1", mask.bit_length() - 1)


def sample_commands(beats, mark):
    # Each bit has its own causes. An active command does not excuse another bit.
    commands_idle = True
    reset_request = 1
    for b in beats[:-1]:
        cmd = b.follow.cmd
        active = {key for key in COMMAND_BITS if cmd[key]}
        if not b.live:
            reset_request = 1
            commands_idle &= not active
            continue
        start = b.phase == "run" and b.enable and not b.started and not reset_request
        refetch = b.last and b.last.live and b.last.refetch
        kind = b.e1.br["kind"] if b.e1 else 0
        taken = kind == 1 or kind == 2 and not b.i["a_i"] or kind == 3 and b.i["a_i"]
        if not start and not refetch:
            commands_idle &= not cmd["flush"]
        if not (b.iss and taken or refetch and 1 <= b.last.slot <= 4):
            commands_idle &= not cmd["jump"]
        if not b.step or not any(w["dst"]["idx"] == 10 for _, w in b.writes):
            commands_idle &= not cmd["set_lc"]
        if len(active) == 1:
            mark("CTRL_CMD_IDLE_2", next(iter(active)))
        if b.control is not None:
            reset_request = b.control >> 1
    if len(beats) > 1 and commands_idle:
        mark("CTRL_CMD_IDLE_1")


def sample_flow(beats, mark):
    consecutive = gap = 0
    gaps = set()
    for b in beats[:-1]:
        n = b.follow
        if not b.live:
            consecutive = gap = 0
            continue
        if b.iss:
            consecutive += 1
            if b.last and b.last.run and b.last.stalls and b.last.d == b.d and not b.last.step:
                mark("CTRL_ISS_1", "release")
            if consecutive >= 16:
                mark("CTRL_ENV_FETCH_1")
            if gap:
                gaps.add(gap)
                mark("CTRL_BUBBLE_1", "one" if gap == 1 else "many")
                if len(gaps) > 1:
                    mark("CTRL_ENV_FETCH_2")
            gap = 0
            if b.pipe["seq"] == 15 and not n.pipe["seq"]:
                mark("CTRL_SEQ_1")
                if b.last.stalls and not b.last.step:
                    mark("CTRL_SEQ_1", "stall")
        else:
            consecutive = 0
            if (b.run and not b.drain and not b.step and not b.d["valid"] and not b.blocked
                    and not b.stalls and not b.link_wait and not b.cmd["flush"] and not b.cmd["jump"]
                    and (gap or b.last.iss)):
                gap += 1
            else:
                gap = 0

        event = n.o["cevt_o"]
        flags = dict(phase=b.phase == "run", enable=b.enable, started=b.started, halted=not b.halt)
        missing = [k for k, v in flags.items() if not v]
        if len(missing) == 1 and event["disabled"] and not event["active"] and not b.step:
            mark("CTRL_RUN_1", missing[0])
        gates = dict(run=b.run, stall=not b.stalls, link=not b.link_wait, valid=b.d["valid"],
                     refetch=not b.blocked, drain=not b.drain, error=not b.sys["err"])
        missing = [k for k, v in gates.items() if not v]
        if len(missing) == 1 and not b.iss:
            mark("CTRL_ISS_1", missing[0])
        if b.drain and b.run and b.drained < 11:
            if b.stalls and not b.step:
                mark("CTRL_STEP_1", "stalled")
            if not b.stalls and b.step:
                mark("CTRL_STEP_1", "advancing")

        stalled = n.o["core_stall_o"]
        if b.run and not b.stalls and not stalled:
            mark("CTRL_STALL_OUT_1", "clear")
        if b.stalls and not b.run and not stalled:
            mark("CTRL_STALL_OUT_1", "disabled")
        if b.run and b.stalls and stalled:
            mark("CTRL_STALL_OUT_1", "stall")
            if b.ready and not b.blocked and not b.link_wait and not b.drain and not b.step:
                if sum(v.bit_count() for v in b.stalls.values()) > 1:
                    mark("CTRL_ENV_STALL_2")
                else:
                    field, value = next(iter(b.stalls.items()))
                    suffix = str(value.bit_length() - 1) if field in ("mem", "lock") else ""
                    mark("CTRL_ENV_STALL_1", field + suffix)
        if len(b.stalls) == 1:
            key, value = next(iter(b.stalls.items()))
            if value.bit_count() == 1:
                if key in ("mem", "vec") and not n.o["long_wait_o"]:
                    mark("CTRL_LONG_WAIT_2", key)
                if key not in ("mem", "vec") and n.o["long_wait_o"]:
                    mark("CTRL_LONG_WAIT_1", key)
                if b.run and key in STALL_EVENTS and event["stall_" + STALL_EVENTS[key]]:
                    mark("CTRL_EVT_STALL_1", key)
        if b.started and b.phase == "run" and not b.enable and not b.halt and b.stalls:
            if not any(event["stall_" + k] for k in set(STALL_EVENTS.values())):
                mark("CTRL_EVT_STALL_2")
            if n.o["long_wait_o"] and not stalled:
                mark("CTRL_LONG_WAIT_1", "pause")
        if b.o["cevt_o"]["active"] != event["active"] and event["disabled"] != event["active"]:
            if b.start and event["active"]:
                mark("CTRL_EVT_RUN_1", "start")
            if b.halt and not event["active"]:
                mark("CTRL_EVT_RUN_1", "halt")
            if not b.enable and b.started and not b.halt and not event["active"]:
                mark("CTRL_EVT_RUN_1", "pause")


def sets_count(b):
    """Count commands whose data is defined, including a simultaneous jump."""
    n = b.follow
    return (b.live and b.step and n and n.live and n.cmd["set_lc"] and not n.cmd["flush"]
            and n.cmd["lc"] == n.zol["lc"] and any(w["dst"]["idx"] == 10 for _, w in b.writes))


def sample_set(b, first, second, mark):
    n = b.follow
    if b.drain and 10 in second and n.cmd["flush"] and n.cmd["set_lc"]:
        mark("CTRL_ZOL_SET_2", "flush")
    if not sets_count(b):
        return
    for port, w in b.writes:
        if w["dst"]["idx"] != 10 or w["data"] != n.cmd["lc"]:
            continue
        if w["stg"] == 1:
            mark("CTRL_ZOL_SET_1", port)
        elif 10 not in first:
            mark("CTRL_ZOL_SET_2")
    for idx in (0, 8):
        if idx in first or idx in second:
            mark("CTRL_ZOL_SET_3", ZOL[idx])
    if b.e1 and b.e1.jump and first.get(10) == n.cmd["lc"] and b.zol["lc"] != n.cmd["lc"]:
        mark("CTRL_ZOL_SET_4")
        mark("CTRL_JUMP_3")
    if sets_count(n):
        mark("CTRL_ZOL_SET_5", "same" if n.cmd["lc"] == n.follow.cmd["lc"] else None)
    if (n.stalls and not n.step and b.iss and b.leave and sets_count(b.leave)
            and n.follow and not n.follow.cmd["set_lc"] and n.cmd["lc"] != b.leave.follow.cmd["lc"]):
        mark("CTRL_ZOL_SET_5", "stall")
    if (b.iss and b.pc == n.zol["le"] and n.zol["lc"] != 1 and n.follow and n.follow.live
            and n.follow.cmd["flush"] and n.follow.cmd["lc"] == (n.cmd["lc"] - 1) & 0xffffffff):
        mark("CTRL_ZOL_SET_6")


def retained_loop(b):
    """Follow P through both visits to LE, including the issue after each one."""
    start = b.follow.zol["ls"] & ~1
    end = b.follow.zol["le"]
    if not sets_count(b) or b.zol["lc"] != 1 or b.follow.zol["lc"] != 2:
        return False
    packet = b
    returned = False
    while packet.leave and packet.leave.iss:
        nxt = packet.leave
        if nxt.writes or packet.jump:
            return False
        if packet.pc == end:
            if returned:
                return nxt.zol["lc"] == 1 and nxt.pc == (end + packet.d["len"]) & MASK
            if nxt.pc != start or nxt.zol["lc"] != 2:
                return False
            returned = True
        packet = nxt
    return False


def sample_keep(b, mark):
    # Called after observing the two cycles that would have been blocked.
    n = b.follow
    if not b.iss:
        if b.drain and n.e1 is None:
            mark("CTRL_ZOL_KEEP_1")
        return
    limit = FQ_DEPTH + 4
    old, new = b.distances
    nearest = min(old, new)
    if b.slot:
        if nearest >= limit:
            mark("CTRL_ZOL_KEEP_2", "slot")
        return
    if nearest < limit:
        mark("CTRL_ZOL_KEEP_2", "distance")
    if nearest == 6 and (b.refetch or n.iss):
        mark("CTRL_ZOL_KEEP_10", FQ_DEPTH)
    if b.zol["le"] == n.zol["le"] < b.pc:
        mark("CTRL_ZOL_KEEP_4", "same_block" if not old else "earlier_block")
    if (b.refetch or n.iss) and nearest in (limit - 1, limit) and max(old, new) > limit:
        which = "old" if old < new else "new"
        side = "far" if nearest == limit else "near"
        mark("CTRL_ZOL_KEEP_3", f"{which}_{side}")
        if (b.zol if old < new else n.zol)["le"] < b.pc:
            mark("CTRL_ZOL_KEEP_3", f"wrap_{side}")
    if b.refetch:
        return
    if (n.stalls and n.ready and n.run and not n.link_wait and not n.step and b.leave.d == n.d
            and b.leave.last.stalls):
        mark("CTRL_ZOL_KEEP_9")
    if not n.iss:
        return
    if len(b.writes) == 1:
        name = ZOL[b.writes[0][1]["dst"]["idx"]]
        if b.zol[name] != n.zol[name]:
            mark("CTRL_ZOL_KEEP_5", name)
        if name == "lc" and retained_loop(b):
            mark("CTRL_ZOL_KEEP_5", "loop")
    if b.jump:
        mark("CTRL_ZOL_KEEP_7", "branch")
    if b.e1 and b.e1.slot == 5:
        mark("CTRL_ZOL_KEEP_7", "target")
    if b.e1 and b.e1.br["kind"] in (2, 3) and not b.e1.jump:
        mark("CTRL_ZOL_KEEP_8")


def sample_packets(beats, mark):
    last_branch = None
    writers = []
    for b in beats[:-1]:
        n = b.follow
        if not b.live or b.phase == "reset":
            last_branch = None
            writers.clear()
            continue
        if b.e4 and b.call and b.step:
            held = beats[b.e4.t + 1:b.t + 1]
            held = [x for x in held if x.e4 is b.e4]
            if b.drain and not b.i["link_valid_i"] and not b.o["lr_wr_o"]["we"]:
                mark("CTRL_LINK_HOLD_2")
            if b.o["lr_wr_o"]["we"] and b.i["link_valid_i"]:
                mark("CTRL_LINK_1", "direct" if b.e4.br["tsel"] == 0 else "indirect")
                if held[0].i["link_valid_i"]:
                    mark("CTRL_LINK_HOLD_1", "entry")
                if sum(bool(x.link_wait) for x in held) >= 10:
                    mark("CTRL_ENV_FETCH_3")
                for x in held[1:]:
                    if x.i["link_valid_i"] and not x.last.i["link_valid_i"]:
                        if x.last.stalls and x.stalls and x.o["lr_wr_o"]["we"]:
                            mark("CTRL_LINK_HOLD_1", "other_stall")
                        if not x.last.stalls and x.last.ready and x.last.run and x.last.link_wait and not x.last.blocked:
                            mark("CTRL_LINK_HOLD_1", "link_only")
                if any(x.stalls and x.o["lr_wr_o"]["we"] for x in held[:-1]):
                    mark("CTRL_LINK_HOLD_1", "held")
                if any(not x.enable and x.o["lr_wr_o"]["we"] for x in held[:-1]):
                    mark("CTRL_LINK_1", "pause")
                slots = [x for x in following_issues(b.e4, beats) if x.slot]
                if len(slots) == 5:
                    end = slots[-1].pc + slots[-1].d["len"]
                    crosses = any(x.pc % 16 + x.d["len"] > 16 for x in slots)
                    if crosses and b.o["lr_wr_o"]["data"] == end & MASK:
                        mark("CTRL_LINK_2")

        if not b.step:
            continue
        p = b.e1
        if p:
            waited = beats[p.t + 1:b.t]
            stalls = sum(bool(x.stalls) for x in waited)
            kind = p.br["kind"]
            if kind:
                op = next(k for k, fields in BRANCH.items()
                          if fields == (kind, p.br["link"], p.br["tsel"]))
                mark("CTRL_ENV_DEC_1", op)
            else:
                mark("CTRL_ENV_DEC_1", "none")
            if p.sys["done"]:
                mark("CTRL_ENV_DEC_1", "done")
            event = n.o["cevt_o"]
            for key in IEV:
                if p.i["iev_i"][key] and event["iev"][key]:
                    mark("CTRL_ENV_DEC_1", key)
                    mark("CTRL_EVT_PKT_2", key)
            if p.sys["evt"] and event["instr"] == p.sys["evt"]:
                key = f"event{event['instr'].bit_length() - 1}"
                mark("CTRL_ENV_DEC_1", key)
                mark("CTRL_EVT_PKT_2", key)
            if event["pm_oor"]:
                mark("CTRL_EVT_PKT_2", "pm_oor")
            if p.pc in (0x3ffe, 0x4000) and event["pm_oor"] == int(p.pc == 0x4000):
                mark("CTRL_EVT_PKT_3", f"{p.pc:x}")
            if (p.sys["evt"] and stalls >= 2 and n.pulse and n.follow and not n.follow.pulse
                    and all(not x.follow.pulse for x in waited)):
                mark("CTRL_EVT_PKT_1")

            if b.iss:
                taken = kind == 1 or kind == 2 and not b.i["a_i"] or kind == 3 and b.i["a_i"]
                if p.jump == bool(taken):
                    decision = ("none", "always", "z", "nz")[kind]
                    if kind >= 2:
                        decision += "_true" if taken else "_false"
                        if b.i["a_i"] == 1 << 31:
                            mark("CTRL_BR_COND_2")
                    mark("CTRL_BR_COND_1", decision)
                if p.jump:
                    targets = (p.br["target"], b.i["bp_i"], b.i["lr_i"])
                    src = p.br["tsel"]
                    if len(set(targets)) == 3 and n.cmd["target"] == targets[src]:
                        mark("CTRL_BR_TARGET_1", ("imm", "p", "lr")[src])
                    if stalls >= 2:
                        mark("CTRL_JUMP_1")
                    if last_branch is not None and p.number == last_branch.number + 6:
                        mark("CTRL_JUMP_2")
                    last_branch = p
                    slots = following_issues(p, beats)
                    if len(slots) == 6 and n.cmd["target"] & 1 and slots[-1].pc == n.cmd["target"] & ~1:
                        mark("CTRL_BR_TARGET_1", "odd")

            if p.pc == b.zol["le"] and not b.writes:
                count = b.zol["lc"]
                if count in (0, 1, 2) or count >= 0x80000000:
                    mark("CTRL_ZOL_DEC_1", {0: "zero", 1: "one", 2: "two"}.get(count, "large"))
                if count != 1 and n.zol["lc"] != count:
                    if stalls:
                        mark("CTRL_ZOL_DEC_2")
                    if p.step and any(w["stg"] == 1 and w["dst"]["idx"] == 10 for _, w in p.writes):
                        mark("CTRL_ZOL_DEC_3")
                    if count == 0 and n.zol["lc"] == 0xffffffff and b.iss and b.pc == b.zol["ls"]:
                        mark("CTRL_ZOL_DEC_1", "wrap")

        if not b.writes:
            continue
        first, second = {}, {}
        for port, w in b.writes:
            idx = w["dst"]["idx"]
            (first if w["stg"] == 1 else second)[idx] = w["data"]
            if n.zol[ZOL[idx]] == w["data"] & (0xffffffff if idx == 10 else MASK):
                mark("CTRL_ZOL_WR_1", f"p{port}_{ZOL[idx]}")
        if len(first) == 3:
            mark("CTRL_ZOL_WR_1", "_".join(ZOL[k] for k in first))
        if second and b.e2 and split(b.e2.d["bits"]).get("mv", 0) & 63 == 0x35:
            mark("CTRL_ENV_OPND_2")
            if not first:
                mark("CTRL_ZOL_WR_2")
            for idx, value in first.items():
                if idx not in second:
                    mark("CTRL_ZOL_WR_3", "different")
                elif value != second[idx]:
                    mark("CTRL_ZOL_WR_3", "same")
        if p and b.zol != n.zol and b.last.e1 is p and b.last.stalls and b.last.zol == b.zol:
            if b.last.writes == b.writes and all(b.i[k] == b.last.i[k] for k in ("a_i", "bp_i", "lr_i")):
                mark("CTRL_ENV_OPND_1")
                mark("CTRL_ZOL_WR_4")

        sample_set(b, first, second, mark)
        flush = n.follow
        if not flush or not n.live or not flush.live:
            continue
        if b.refetch:
            if n.iss or flush.iss or not flush.cmd["flush"]:
                continue
        elif flush.cmd["flush"] or not b.leave or not b.leave.iss:
            continue
        sample_keep(b, mark)
        if p and first:
            if writers and writers[-1].e1.number + 1 != p.number:
                writers.clear()
            writers = writers[-2:] + [b]
            for size in range(2, len(writers) + 1):
                window = writers[-size:]
                refetches = sum(w.refetch for w in window)
                if refetches == size:
                    mark("CTRL_ZOL_REFETCH_5", size)
                elif refetches <= 1 and all(w.iss for w in window):
                    mark("CTRL_ZOL_KEEP_6", f"{size}_one_refetch" if refetches else f"{size}_kept")
        if not b.refetch:
            continue
        if n.stalls:
            mark("CTRL_ZOL_REFETCH_6", 1)
        if flush.stalls:
            mark("CTRL_ZOL_REFETCH_6", 2)
        if n.step and n.writes and flush.follow and flush.follow.cmd["flush"]:
            mark("CTRL_ZOL_REFETCH_1", "overlap")
        if not b.iss:
            mark("CTRL_ZOL_REFETCH_1", "empty")
            if b.drain:
                mark("CTRL_ZOL_REFETCH_7")
        elif b.slot:
            mark("CTRL_ZOL_REFETCH_1", "last" if b.slot == 5 else "slot")
            mark("CTRL_ZOL_REFETCH_2", b.slot)
        elif b.pc == n.zol["le"] and n.zol["lc"] != 1:
            mark("CTRL_ZOL_REFETCH_1", "loop")
        else:
            mark("CTRL_ZOL_REFETCH_1", "linear")
            if b.pc + b.d["len"] > MASK and flush.cmd["pc"] == (b.pc + b.d["len"]) & MASK:
                mark("CTRL_ZOL_REFETCH_1", "wrap")
        if p and p.jump and first:
            mark("CTRL_ZOL_REFETCH_3")
            if (len(b.writes) == 1 and 10 not in first and not n.cmd["set_lc"]
                    and n.cmd["lc"] == b.zol["lc"] != 1):
                mark("CTRL_JUMP_3", ZOL[next(iter(first))])
        if p and second:
            if p.jump or p.slot or not p.br["kind"]:
                mark("CTRL_ZOL_REFETCH_4", "branch" if p.jump else "slot" if p.slot else "ordinary")


def following_issues(branch, beats):
    """Return the following issues up to and including the target, stopping at reset."""
    following = []
    for t in range(branch.t + 1, len(beats)):
        b = beats[t]
        if not b.live or b.phase == "reset" or len(following) == 6:
            break
        if b.iss:
            following.append(b)
    return following


def sample_halt(epoch, mark):
    """Defer error, DONE and pause credits until the stopping cause is visible."""
    issues = [b for b in epoch if b.iss]
    halt = next((b for b in epoch if b.halt), None)
    fault = next((b for b in epoch if b.fault), None)
    done = next((b for b in issues if b.sys["done"]), None)
    for b in epoch:
        if b.blocked and b.d["valid"] and b.sys["err"]:
            successor = next((p for p in issues if p.t > b.t), None)
            if successor and successor.pc != b.pc and successor.leave and not successor.leave.halt:
                mark("CTRL_ERR_4")
    if not halt:
        return
    drain = [b for b in epoch if b.drain and b.t < halt.t]
    if sum(b.step for b in drain) != 11:
        return
    mark("CTRL_HALT_2", "done" if halt.o["core_done_o"] else "error")
    if all(b.pipe["seq"] == halt.pipe["seq"] for b in drain):
        mark("CTRL_SEQ_2")
    if all(b.i["idle_i"] == ALL for b in drain):
        mark("CTRL_HALT_1", "early")
    if (drain[-2].step and drain[-2].drained == 10 and drain[-2].i["idle_i"] == ALL
            and drain[-1].drained == 11 and not drain[-1].step and drain[-1].i["idle_i"] == ALL):
        mark("CTRL_HALT_1", "eleven")
    if sum(b.drained == 11 and b.run and b.i["idle_i"] != ALL for b in drain) >= 8:
        mark("CTRL_HALT_1", "late")
    if {b.drained for b in drain if b.stalls and b.run and not b.step} >= set(range(11)):
        mark("CTRL_DRAIN_1")
    disabled = False
    for b in epoch:
        if b.halt:
            if disabled and b.enable and not b.step:
                mark("CTRL_HALT_2", "sticky")
            disabled |= not b.enable

    if fault and halt.o["core_error_halt_o"]:
        mark("CTRL_ENV_DEC_1", "err")
        if (fault.last and fault.last.iss and fault.last.writes and not fault.last.refetch
                and not fault.follow.cmd["flush"]):
            mark("CTRL_ERR_4", "kept")
        if not issues:
            mark("CTRL_ERR_1")
            if fault.stalls and fault.follow.drain and fault.follow.step:
                mark("CTRL_ERR_1", "stall")
        if fault.e1 and (0 < fault.e1.slot < 5 or fault.e1.br["kind"] == 1):
            mark("CTRL_ERR_2")
            if fault.link_wait and any(b.call and b.step for b in drain):
                mark("CTRL_ERR_2", "link")
        if done and 1 <= fault.number - done.number <= 4:
            mark("CTRL_ERR_3", fault.number - done.number)
    if not done or not halt.o["core_done_o"] or len(issues) != done.number + 5:
        return
    for p in issues[-4:]:
        if p.jump:
            mark("CTRL_DONE_1", "branch")
        if p.sys["done"]:
            mark("CTRL_DONE_1", "done")
        if p.leave and p.leave.zol["le"] == p.pc and p.leave.zol["lc"] != 1:
            mark("CTRL_DONE_1", "loop")
    if all(x.d["valid"] and x.sys["err"] for x in drain):
        mark("CTRL_DONE_2")

    for b in epoch:
        if not (b.last and b.last.run and not b.enable and b.phase == "run" and b.started):
            continue
        resume = next((x for x in epoch if x.t > b.t and x.run), None)
        if not resume or resume.t >= halt.t or resume.pipe["seq"] != b.pipe["seq"]:
            continue
        if b.drain:
            if resume.drained == b.drained:
                mark("CTRL_PAUSE_1", "drain" + str(b.drained))
            continue
        if b.stalls and resume.stalls and b.e1 and b.e1.leave and b.e1.leave.t > resume.t:
            mark("CTRL_PAUSE_1", "stall")
        for p in issues:
            if p.jump and p.number <= b.number - 1 <= p.number + 5:
                sequence = issues[p.number + 1:p.number + 7]
                if len(sequence) == 6 and sequence[-1].pc == p.leave.follow.cmd["target"] & ~1:
                    mark("CTRL_PAUSE_1", b.number - 1 - p.number)
        for p in issues:
            if not p.refetch or not p.follow or not p.follow.follow:
                continue
            cmd = p.follow.follow.cmd
            if not cmd["flush"] or p.number + 1 >= len(issues) or issues[p.number + 1].pc != cmd["pc"] & ~1:
                continue
            if b.e1 and b.e1.leave is p:
                mark("CTRL_PAUSE_1", "write")
            if b.t - p.t in (1, 2, 3):
                mark("CTRL_PAUSE_1", ("ban1", "ban2", "fetch")[b.t - p.t - 1])


def sample(cycles, hit):
    def mark(name, variant=None):
        hit(name if variant is None else f"{name}_{str(variant).upper()}")

    beats = observations(cycles)
    sample_config(beats, mark)
    sample_phases(beats, mark)
    sample_commands(beats, mark)
    sample_flow(beats, mark)
    sample_packets(beats, mark)
    epoch = []
    for b in beats:
        if not b.live or b.phase == "reset":
            if epoch:
                sample_halt(epoch, mark)
                epoch = []
        else:
            epoch.append(b)
    if epoch:
        sample_halt(epoch, mark)


def control(value):
    return 1, CTRL, value


def boot(driver, separate=False):
    yield from driver.cycle(reset=True)
    if separate:
        yield from driver.cycle(request=control(0))
        for _ in range(5):
            yield from driver.cycle()
    yield from driver.cycle(request=control(1))
    for _ in range(12):
        if driver.front.d:
            return
        yield from driver.cycle()
    raise RuntimeError("No packet after start")


def timed(ports, image, length=38, *, stalls=None, requests=None, pauses=(), latency=2,
          idle_at=0, gaps=(), reset_at=(), separate=False):
    """Schedule exceptional inputs by cycles relative to the first packet."""
    driver = Driver(ports, random.Random(731), image if isinstance(image, dict) else program(image))
    yield from boot(driver, separate)
    bus = dict(requests or {})
    for t in pauses:
        bus[t] = control(0)
        bus[t + 2] = control(1)
    for t in range(length):
        yield from driver.cycle(stall=(stalls or {}).get(t, 0), request=bus.get(t),
                                idle=ALL if not t or t >= idle_at else 0, reset=t in reset_at,
                                deliver=t not in gaps, latency=latency)


def register_test(ports):
    driver = Driver(ports, random.Random(42), program([NOP, Packet(writes=((0, 10, 7), (2, 8, 0x3ff))),
                                                      Packet(writes=((2, 0, 0x12345),)), NOP]))
    yield from boot(driver, separate=True)
    for t in range(12):
        yield from driver.cycle(request={2: (0, 0x31160, 0), 7: (0, DEBUG[0], 0), 10: control(0)}.get(t))
    yield from driver.cycle()
    # Freeze the external debug state as well as the pipeline.
    driver.debug = {k: ports.random(ports.inputs[k], driver.rng) for k in ("cr_i", "sr_i", "sp_i")}

    def access(we, addr, data=0):
        yield from driver.cycle(request=(we, addr, data), stall=0x7fff if addr == STATUS else 0)
        yield from driver.cycle()

    for addr in DEBUG:
        yield from access(0, addr)
    for stall in STALL_BITS.values():
        yield from driver.cycle(request=(0, STATUS, 0), stall=stall)
        yield from driver.cycle()
    for addr in sorted(set(BOUNDS + HOLES)):
        yield from access(1, addr, 0xffffffff)
        yield from access(0, addr)
    for addr in REGISTERS:
        yield from access(1, addr, 0xffffffff)
        yield from access(0, addr)
    yield from access(0, CTRL)
    yield from access(0, CTRL)
    yield from driver.cycle(reset=True, request=(0, CTRL, 0), cancel=False)
    yield from driver.cycle(request=(0, CTRL, 123))
    yield from driver.cycle(reset=True)
    yield from driver.cycle()


def last_idle(ports, bit):
    driver = Driver(ports, random.Random(19), program([NOP] * 8))
    yield from boot(driver)
    for t in range(22):
        # The final running issue can still start a transaction.
        yield from driver.cycle(request={1: control(3), 3: control(1)}.get(t),
                                idle=ALL ^ (1 << bit) if 2 <= t < 14 else ALL)


def transfer(op, target=0x200, *, a=0, slots=None, tail=None, before=None):
    return (program((before or [NOP]) + [Packet(op, target, a)] + (slots or [NOP] * 5))
            | program(tail or [DONE], target & ~1))


def directed(ports):
    yield "registers", register_test(ports)
    for bit in range(5):
        yield f"idle {bit}", last_idle(ports, bit)
    yield "soft restart", timed(ports, [NOP, Packet("event2"), DONE, NOP, DONE, NOP, NOP, ERROR], 63,
                                requests={20: (0, STATUS, 0), 22: control(0), 24: control(1),
                                          26: control(3), 28: control(1)})
    yield "reset during quiesce", timed(ports, [NOP], 12, requests={2: control(2)}, reset_at=(5,))
    yield "soft during drain", timed(ports, [DONE], 27, requests={7: control(2), 13: control(1)})
    yield "reset paused", timed(ports, [NOP], 22, requests={1: control(0), 5: control(2), 8: control(1)})

    for slot in range(6):
        yield f"pause transfer {slot}", timed(ports, transfer("jl"), pauses=(1 + slot,))
    store = Packet(writes=((2, 10, 0x80501234),))
    for t in range(1, 5):
        yield f"pause refetch {t}", timed(ports, [NOP, store, NOP, DONE], pauses=(t,))
    yield "pause in stall", timed(ports, transfer("jnzd", a=1 << 31), pauses=(2,),
                                  stalls={t: 4 for t in range(2, 6)}, latency=7)
    for count in range(12):
        yield f"pause drain {count}", timed(ports, [DONE], pauses=(count + 4,))
    yield "stall every drain step", timed(ports, [DONE], 46, idle_at=38,
                                         stalls={5 + 2 * t: 1 << t for t in range(11)})

    yield "minimum branch spacing", timed(ports, transfer("jp", 0x201, tail=[Packet("j", 0x3ffe)]), 28)
    yield "wrapped refetch", timed(ports, transfer("j", 0xffffa, tail=[store, NOP]), 24)
    limit = ports.params["FQ_DEPTH"] + 4
    # P starts at offset 8, exactly limit - 1 blocks below address zero.
    # LE's offset is larger just below the threshold and smaller at it.
    target = (8 - (limit + 1) * 16) & MASK
    for boundary in (0x0e, 0x12):
        for old, new in ((boundary, 0x24), (0x24, boundary)):
            tail = [Packet(writes=((2, 8, end),), size=16) for end in (old, new)]
            yield f"wrapped distance {old} {new}", timed(ports, transfer("j", target, tail=tail + [NOP, DONE]))
    # A retained count must affect fetch when the distant loop end arrives.
    bounds = Packet(writes=((1, 0, 48), (2, 8, 48 + limit * 16)), size=16)
    count = Packet(writes=((0, 10, 2),), size=16)
    body = [Packet(size=16)] * limit + [NOP]
    yield "retained loop", timed(ports, [Packet(size=16), bounds, count, *body, DONE], 44)
    fallthrough = Packet("jnzd", 0x200, a=0, writes=((2, 10, 3),))
    yield "retained error", timed(ports, [Packet(size=16), fallthrough, store, NOP, ERROR])
    for idx in (0, 8):
        branch = Packet("jp", 0x300, writes=((2, idx, 0x400),))
        path = [Packet(size=16), store, store, branch] + [NOP] * 5
        yield f"jump writing {ZOL[idx]}", timed(ports, program(path) | program([DONE], 0x300))
    yield "late indirect link", timed(ports, transfer("jlp", slots=[Packet(size=16)] * 5), 56, latency=18)
    yield "link inside stall", timed(ports, transfer("jl"), stalls={5: 1, 6: 1, 7: 1}, latency=3)
    yield "error at link wait", timed(ports, transfer("jl", slots=[NOP] * 3 + [ERROR, NOP]), latency=17)
    for op in ("jz", "jnz"):
        for a in (0, 1 << 31):
            yield f"condition {op} {a}", timed(ports, transfer(op, a=a), 16, stalls={2: 2, 3: 2})
    yield "stalled sequence wrap", timed(ports, [NOP] * 14 + [Packet("event3")], 24,
                                         stalls={15: 0x40, 16: 0x40}, gaps=(4, 7, 8))
    yield "stalled first error", timed(ports, [ERROR], 26, stalls={0: 0x100}, requests={15: (0, STATUS, 0)})
    for pos in range(1, 6):
        yield f"error after done {pos}", timed(ports, [DONE] + [NOP] * (pos - 1) + [ERROR], 22)
    yield "jump after done", timed(ports, [DONE, Packet("j", 0x350), NOP, NOP, NOP], 24)
    # LE is the successor P. The discarded sequential path holds an error.
    for count in (0, 1, 2, 0x80000000):
        setup = Packet(writes=((0, 10, count), (1, 0, 0x80), (2, 8, 18)), size=16)
        image = program([NOP, setup, NOP, ERROR]) | program([DONE], 0x80)
        yield f"refetch at end {count}", timed(ports, image, 31, stalls={3: 4, 4: 16, 6: 1, 7: 1})
    setup = Packet(writes=((0, 10, 2), (1, 0, 0x200), (2, 8, 22)), size=16)
    yield "done at loop", timed(ports, [NOP, setup, DONE, NOP], 28)
    for order in permutations(ZOL):
        writes = tuple((port, idx, 0xabcd0011 + 2 * port) for port, idx in enumerate(order))
        yield "triple " + " ".join(ZOL[n] for n in order), timed(
            ports, [NOP, Packet(writes=writes), store, store, DONE], 24, stalls={2: 8, 3: 8})
    for slot in range(1, 6):
        path = [Packet("jp", 0x300, writes=store.writes if slot == 1 else ())]
        path += [store if k == slot - 1 else NOP for k in range(1, 6)]
        yield f"slot refetch {slot}", timed(ports, program([NOP] + path) | program([DONE], 0x300))
    late = Packet(late=(10, 0xfedcba98))
    for idx in (0, 10):
        yield f"stage collision {idx}", timed(ports, [NOP, late, Packet(writes=((0, idx, 3),)), DONE])
    yield "E2 at branch", timed(ports, transfer("jp", before=[NOP, late]))
    yield "E2 in slot", timed(ports, transfer("j", slots=[late] + [NOP] * 4))
    yield "overlap in drain", timed(ports, [DONE, NOP, NOP, NOP, Packet(writes=((0, 10, 5),), late=(8, 121))])
    yield "set during flush", timed(ports, [DONE, NOP, NOP, NOP, Packet(writes=((0, 10, 5),), late=(10, 6))])
