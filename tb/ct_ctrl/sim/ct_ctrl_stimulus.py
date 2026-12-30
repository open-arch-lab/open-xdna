"""Cycle drivers for the fetch, execution and configuration interfaces."""

import random
from dataclasses import dataclass

from ct_ctrl_program import (
    ADDRESS_MASK, ERR, NOP, NOPS, TRANSACTIONS, VMOV, Program, alu, branch,
    branch_mova, decode, mova_lc, movx_lc, movxm, random_program, refetch_program,
)

CONTROL = 0x32000
STATUS = 0x32004
PBUS = 0x32038

STALL_FIELD = (("vec", 1), ("pbus", 1), ("lockq", 1), ("mcd", 1), ("scd", 1),
               ("ms", 1), ("ss", 1), ("lock", 4), ("mem", 4))
CFG_FIELDS = ("cfg_we_i", "cfg_addr_i", "cfg_wdata_i")
OPERANDS = ("a_i", "bp_i", "lr_i")


def stall_fields(bits):
    fields = {}
    for name, width in STALL_FIELD:
        fields[name] = bits & ((1 << width) - 1)
        bits >>= width
    return fields


def cfg_address(address):
    return (address & 3 == 0 and 0x30000 <= address <= 0x32fff
            and not 0x31500 <= address <= 0x315ff)


def zol_writes(values):
    for port, write in enumerate(values["wr_i"]):
        dst = write["dst"]
        if write["we"] and dst["cls"] == 7 and dst["idx"] in (0, 8, 10):
            yield port, dst["idx"], write["data"], write["stg"]


class Frontend:
    """The D register, delivery cursor, loop count and link lookahead."""

    def __init__(self, rng, program, fast):
        self.rng = rng
        self.program = program
        self.fast = fast
        self.pm_holds = set()
        self.lookahead = None
        self.reset()

    def reset(self):
        self.packet = None
        self.pc = None
        self.remaining = 0
        self.target = 0
        self.count = 1
        self.link_pc = None
        self.link_at = None
        self.link_delay = None
        self.link_credit = 0
        self.command_cycle = -2
        self.delay = 0
        self.pm_busy_until = -1
        self.pm_deferred = False
        self.pm_wait = False

    def produce(self, cycle, pressure):
        # Program-memory backpressure runs even while D is occupied.
        if not self.fast and cycle > self.pm_busy_until and self.rng.random() > pressure:
            self.pm_busy_until = cycle + self.rng.randint(1, 4)
        self.pm_wait = self.pm_deferred or cycle in self.pm_holds or cycle < self.pm_busy_until
        if self.pc is None:
            return
        if self.pm_wait and self.packet is not None:
            self.link_credit += 1
        if self.packet is None and not self.pm_wait:
            if self.delay == 0:
                self.packet = self.program.read(self.pc)
            else:
                self.delay -= 1

        if self.remaining in (1, 2) and self.packet and self.link_at is None and not self.pm_wait:
            if self.link_delay is None:
                limit = min(self.link_credit, 3)
                self.link_delay = self.rng.randint(0, limit) if self.lookahead is None else min(limit, self.lookahead)
                self.link_credit -= self.link_delay
            if self.link_delay:
                self.link_delay -= 1
            else:
                final = self.packet
                if self.remaining == 2:
                    final = self.program.read((final.pc + final.length) & ADDRESS_MASK)
                self.link_pc = (final.pc + final.length) & ADDRESS_MASK
                self.link_at = max(self.command_cycle + 2, cycle)
        if self.remaining == 1 and not self.link_valid(cycle):
            self.packet = None

    def link_valid(self, cycle):
        return self.link_at is not None and cycle >= self.link_at

    def advance(self, cycle, command, issued, zol, unknown_flush_pc):
        if command["flush"]:
            self.pc = command["pc"] & ADDRESS_MASK
            self.packet = None
            # Stall PM until the next usable command if the refetch PC is unspecified.
            self.pm_deferred = unknown_flush_pc
            # Earliest fresh request is t+1 and its data arrives in t+2.
            # A registered D packet is visible in t+3 or later.
            packet = self.program.read(self.pc)
            self.delay = 2 + int((self.pc & 15) + packet.length > 16)
            self.link_credit = 0
        if command["flush"] or command["jump"]:
            self.remaining = command["slots"] if command["jump"] else 0
            self.target = command["target"] if command["jump"] else 0
            self.count = command["lc"]
            self.link_at = self.link_pc = None
            self.link_delay = None
            self.command_cycle = cycle
        if issued and self.packet is not None:
            pc = (self.packet.pc + self.packet.length) & ADDRESS_MASK
            if self.remaining:
                self.remaining -= 1
                if self.remaining == 0:
                    pc = self.target
            elif self.packet.pc == zol["le"] and self.count != 1:
                pc = zol["ls"]
                self.count = (self.count - 1) & 0xffffffff
            self.pc, self.packet = pc, None


@dataclass
class Transaction:
    unit: int
    access_stage: int
    latency: int
    stage: int = 1
    completion: int | None = None

    def pending(self, cycle):
        return self.completion is None or cycle < self.completion


class Driver:
    def __init__(self, ports, rng, program, *, fast=False, config=None, stalls=None):
        self.ports = ports
        self.rng = rng
        self.front = Frontend(random.Random(rng.getrandbits(64)), program, fast)
        self.fast = fast
        self.cycle = 0
        self.reset_left = 2
        self.output = None
        self.config = dict(config or {})
        self.stalls = dict(stalls or {})
        self.regs = [item["offset"] for item in ports.data["registers"]]
        self.holes = [addr for addr in range(0x30000, 0x33000, 4)
                      if cfg_address(addr) and addr not in self.regs]
        self.request = None
        self.control = 2
        self.backend = None
        self.d_controls = None
        self.empty_operands = None
        self.jobs = []
        self.new_work = None
        self.wait_mask = self.wait_left = 0
        self.stall_schedule = 0
        self.stall_until = 0
        self.restart_at = 0
        self.resets = {}
        self.reset_inputs = {}
        self.latency = None

    def packet_operands(self, packet):
        rng = self.rng
        raw = {name: rng.getrandbits(32 if name == "a_i" else 20) for name in OPERANDS}
        raw["wr_i"] = self.ports.random(self.ports.inputs["wr_i"], rng)
        for write in raw["wr_i"]:
            if write["we"]:
                write.update(stg=rng.randint(1, 11))
                if packet is None or (write["dst"]["cls"] == 7 and write["dst"]["idx"] in (0, 8, 10)):
                    write["we"] = 0
        if packet is not None:
            br, _, _, writes = decode(packet.bits)
            source = self.front.program.source.get(packet.pc & 0x3fff)
            if br["kind"] in (2, 3):
                raw["a_i"] = rng.choice((0, 0x80000000, rng.getrandbits(32)))
                raw["a_i"] = self.front.program.condition.get(packet.pc & 0x3fff, raw["a_i"])
            if source is not None and br["kind"]:
                for name, selector in (("bp_i", 1), ("lr_i", 2)):
                    if br["tsel"] == selector:
                        raw[name] = source
            for port, idx, data in writes:
                raw["wr_i"][port] = dict(we=1, dst=dict(cls=7, idx=idx),
                                         data=source if data is None else data, stg=1)
        return raw

    def configuration(self):
        if self.request is not None:
            return self.request
        if self.cycle in self.config:
            return self.config[self.cycle]
        if self.fast:
            return None
        rng = self.rng
        phase_reset = self.output is not None and not self.output["core_rst_n_o"]
        halted = self.output and (self.output["core_done_o"] or self.output["core_error_halt_o"])
        if rng.random() < (0.65 if self.output and self.output["quiesce_o"] else 0.27):
            if (self.cycle >= self.restart_at and self.control & 2
                    and rng.random() < 0.75):
                return 1, CONTROL, 1
            if halted and not phase_reset and rng.random() < 0.22:
                return 1, CONTROL, 3
            if not self.control & 1 and rng.random() < 0.35:
                return 1, CONTROL, 1
            if rng.random() < 0.025:
                return 1, CONTROL, rng.choice((0, 1, 2, 3))
            addresses = (self.holes if rng.random() < 0.12 else
                         self.regs + [0x30000, 0x314fc, 0x31600, 0x32ffc])
            address = rng.choice(addresses)
            write = rng.randrange(2)
            return write if address != CONTROL else 0, address, rng.getrandbits(32)
        return None

    def values(self):
        rng = self.rng
        if self.cycle in self.resets:
            self.reset_left = self.resets[self.cycle]
        if (not self.fast and self.reset_left == 0 and self.cycle > 3
                and rng.random() < 0.003):
            self.reset_left = rng.randint(2, 4)
            self.restart_at = self.cycle + self.reset_left + rng.randrange(8)

        values = self.ports.noise(rng, rst_n=int(self.reset_left == 0))
        self.front.produce(self.cycle, self.fetch_pressure)
        packet = self.front.packet
        values["d_pkt_i"]["valid"] = int(packet is not None)
        if packet:
            values["d_pkt_i"].update(pc=packet.pc, len=packet.length, bits=packet.bits)
            if self.d_controls is None:
                br, sys, iev, _ = decode(packet.bits)
                if br["kind"] == 0:
                    br["tsel"] = values["br_i"]["tsel"]
                if br["kind"] == 0 or br["tsel"] != 0:
                    br["target"] = values["br_i"]["target"]
                self.d_controls = br, sys, iev
            values["br_i"], values["sys_i"], values["iev_i"] = self.d_controls
        values["link_valid_i"] = int(self.front.link_valid(self.cycle))
        if values["link_valid_i"]:
            values["link_pc_i"] = self.front.link_pc

        if values["rst_n"]:
            if self.backend is not None:
                values.update(self.backend)
            else:
                if self.empty_operands is None:
                    self.empty_operands = self.packet_operands(None)
                values.update(self.empty_operands)

        if self.fast:
            self.wait_mask = self.stalls.get(self.cycle, 0)
        elif self.wait_left == 0:
            self.wait_mask = 0
            if rng.random() < (0.28 if self.cycle // 83 % 2 else 0.11):
                self.wait_mask = 1 << rng.randrange(15) if rng.randrange(3) else rng.randrange(1, 32768)
                self.wait_left = rng.randint(2, 8)
                self.stall_until = self.cycle + self.wait_left - 1
        if not self.fast and self.cycle >= self.stall_until:
            self.wait_mask = 0
        outstanding = [job for job in self.jobs if job.pending(self.cycle)]
        pbus_wait = any(job.unit == 4 and job.stage >= job.access_stage for job in outstanding)
        self.stall_schedule = self.wait_mask | (int(pbus_wait) << 1)
        values["stall_i"] = stall_fields(self.stall_schedule)
        active_units = {job.unit for job in outstanding}
        values["idle_i"] = 31 ^ sum(1 << unit for unit in active_units)
        if values["rst_n"]:
            self.request = self.configuration()
            values["cfg_req_i"] = int(self.request is not None)
            if self.request:
                values.update(zip(CFG_FIELDS, self.request))
        else:
            values.update(self.reset_inputs.get(self.cycle, {}))
        return values

    @property
    def fetch_pressure(self):
        return 1 if self.fast else (0.93 if self.cycle // 157 % 2 else 0.76)

    def advance(self, values, output, unknown_flush_pc):
        self.new_work = None
        self.wait_left = max(0, self.wait_left - 1)
        if not values["rst_n"]:
            self.reset_left -= 1
            self.request = None
            self.control = 2
            self.front.reset()
            self.backend = self.empty_operands = self.d_controls = None
            self.jobs = []
            if not self.reset_left and not self.fast and self.cycle > 2:
                self.front.program = random_program(self.rng)
        elif output:
            if output["cfg_ack_o"] and self.request:
                we, address, data = self.request
                if we and address == CONTROL:
                    self.control = data & 3
                self.request = None

            pipe = output["pipe_o"]
            if not output["core_rst_n_o"]:
                self.front.reset()
                self.backend = self.empty_operands = None
                self.d_controls = None
                self.jobs = []
            else:
                issued = self.front.packet if pipe["iss"] else None
                if pipe["step"]:
                    self.backend = self.packet_operands(issued) if issued else None
                    self.empty_operands = None
                self.advance_transactions(output, issued)
                self.front.advance(self.cycle, output["fcmd_o"], pipe["iss"],
                                   output["zol_o"], unknown_flush_pc)
                if pipe["iss"] or output["fcmd_o"]["flush"]:
                    self.d_controls = None
        self.output = output
        self.cycle += 1

    def advance_transactions(self, output, issued):
        unfinished = []
        for job in self.jobs:
            if not job.pending(self.cycle):
                continue
            if job.completion is None:
                if output["quiesce_o"]:
                    continue
                enabled = job.unit != 4 or output["pbus_en_o"]
                if enabled and job.stage >= job.access_stage:
                    job.completion = self.cycle + job.latency
            job.stage += output["pipe_o"]["step"]
            unfinished.append(job)
        self.jobs = unfinished
        if issued and issued.bits in TRANSACTIONS:
            _, unit, stage = TRANSACTIONS[issued.bits]
            latency = self.latency if self.latency is not None else self.rng.choice((4, 7, 12, 20))
            self.new_work = unit, stage, latency
            self.jobs.append(Transaction(unit, stage, latency))


def directed(ports):
    rng = random.Random(1)
    yield "refetch at t+2", Driver(ports, rng, refetch_program(), fast=True,
                                  config={2: (1, CONTROL, 1)}), 23
    yield "refetch at t+2 with stalls", Driver(ports, rng, refetch_program(), fast=True,
                                              config={2: (1, CONTROL, 1)},
                                              stalls={13: 1, 14: 1 << 2}), 23
    yield "late RESET release", Driver(ports, rng, Program(), fast=True,
                                       config={9: (1, CONTROL, 1)}), 19

    conditional = Program()
    conditional.put(0, NOP)
    conditional.put(4, branch("z", 0x40), condition=0x80000000)
    conditional.put(10, NOP)
    conditional.put(14, branch("nz", 0x40), condition=0x80000000)
    for pc in (20, 24, 28, 32, 36, 0x40):
        conditional.put(pc, NOP)
    yield "conditional branches and PC read", Driver(ports, rng, conditional, fast=True,
                                                      config={2: (1, CONTROL, 1),
                                                              19: (0, 0x31100, 0)}), 24

    call = Program()
    call.put(0, NOP)
    call.put(4, branch("callp"), source=0x4040)
    call.put(8, movx_lc(2))
    for pc in (12, 16, 20, 24, 0x4040):
        call.put(pc, alu(0x20))
    yield "call and delay-slot write", Driver(ports, rng, call, fast=True,
                                              config={2: (1, CONTROL, 1)}), 26

    loop = Program()
    loop.put(0, NOP)
    loop.put(4, movxm(0, 20))
    loop.put(10, movxm(8, 20))
    loop.put(16, mova_lc(2))
    loop.put(20, alu(0x20))
    yield "refetch to loop start", Driver(ports, rng, loop, fast=True,
                                          config={2: (1, CONTROL, 1)}), 31

    done = Program()
    for pc, bits in enumerate((alu(0x10), alu(0x20), alu(0x10), movx_lc(3), mova_lc(4), ERR)):
        done.put(pc * 4, bits)
    yield "done while refetching", Driver(ports, rng, done, fast=True,
                                          config={2: (1, CONTROL, 1)}), 30

    error = Program()
    error.put(0, ERR)
    yield "error during stall", Driver(ports, rng, error, fast=True,
                                       config={2: (1, CONTROL, 1)},
                                       stalls={10: (1 << 11) | (1 << 7) | (1 << 6) | 2}), 26

    commands = {2: (1, CONTROL, 1), 10: (1, CONTROL, 0), 12: (1, CONTROL, 1),
                15: (1, CONTROL, 3), 17: (1, CONTROL, 1), 19: (1, PBUS, 1),
                21: (0, PBUS, 0), 23: (0, STATUS, 0)}
    yield "pause and soft reset", Driver(ports, rng, Program(), fast=True, config=commands), 31


def random_trace(ports, rng):
    return Driver(ports, rng, random_program(rng)), 6000


def violations(ports):
    rng = random.Random(7)
    enable = {2: (1, CONTROL, 1)}

    def driver(config=enable, stalls=None):
        return Driver(ports, rng, refetch_program(), fast=True, config=config, stalls=stalls)

    def change_frozen_write(x, _):
        x["wr_i"][2]["data"] ^= 1

    def feed_back_enable(x, dut):
        x["stall_i"]["vec"] = int(dut.core_enable_o.value)

    yield "CTRL_ENV_FETCH", 12, lambda x, _: x["d_pkt_i"].update(valid=0), driver(stalls={11: 1})
    yield "CTRL_ENV_DEC", 10, lambda x, _: x["sys_i"].update(evt=1), driver()
    yield "CTRL_ENV_OPND", 13, change_frozen_write, driver(stalls={12: 1})
    yield "CTRL_ENV_STALL", 11, feed_back_enable, driver()
    yield "CTRL_ENV_IDLE", 13, lambda x, _: x.update(idle_i=30), driver(enable | {10: (1, CONTROL, 3)})
    yield "CFG_ENV_HOLD", 3, lambda x, _: x.update(cfg_wdata_i=0), driver()
    yield "CFG_ENV_ADDR", 2, lambda x, _: x.update(cfg_addr_i=0x31500), driver()


def directed_extra(ports):
    """Exercise commit boundaries with reproducible programs and external schedules."""
    from ct_ctrl_coverage import BOUNDS, HOLES, REGISTERS, STALL_BITS

    rng = random.Random(11)
    boot = {2: (1, CONTROL, 1)}

    def trace(label, program, cycles, config=None, stalls=None, pm=(), lookahead=None,
              resets=None, reset_inputs=None, latency=None):
        driver = Driver(ports, rng, program, fast=True,
                        config=boot if config is None else config, stalls=stalls)
        driver.front.pm_holds.update(pm)
        driver.front.lookahead = lookahead
        driver.resets = resets or {}
        driver.reset_inputs = reset_inputs or {}
        driver.latency = latency
        return label, driver, cycles

    def pause(accept, clear=None):
        return boot | {accept: (1, CONTROL, 0),
                       (accept + 2 if clear is None else clear): (1, CONTROL, 1)}

    def sequential(ops):
        program = Program()
        pc = 0
        for bits in ops:
            pc = program.put(pc, bits)
        return program

    def transfer(kind, *, condition=None, slot_write=0, chain=False, target=0x80, error_slot=0):
        program = Program()
        op = branch_mova(target, 2) if slot_write < 0 else branch(kind, target)
        program.put(0, NOP)
        pc = program.put(4, op, source=target, condition=condition)
        for slot in range(1, 6):
            if slot == error_slot:
                bits = ERR
            elif slot == slot_write:
                bits = movx_lc(2)
            else:
                bits = NOP
            pc = program.put(pc, bits)
        if target == 0x3ffe:
            program.put(target, NOPS[0])
        elif chain:
            program.put(target, branch("j", 0xa0))
        else:
            program.put(target, alu(0x20))
        return program

    def loop_program(lc, *, bad_path=False, with_done=False):
        le = 0x40 if with_done else (20 if bad_path else 0x24)
        ls = 0x60 if with_done else (0x40 if bad_path else 0x20)
        program = sequential((NOP, movxm(0, ls), movxm(8, le), mova_lc(lc)))
        if with_done:
            program.put(0x38, alu(0x10))
        if bad_path:
            program.put(20, NOP)
            program.put(24, ERR)
        else:
            program.put(le, alu(0x20))
        program.put(ls, alu(0x20))
        return program

    yield trace("fetch and decoded instruction classes",
                sequential([*NOPS, *(alu(0x20 | n << 18) for n in range(4)), *TRANSACTIONS, VMOV]),
                115, boot | {4: (1, PBUS, 1)}, pm={12, 17, 18}, stalls={19: 1, 20: 1})
    for kind, condition in (("j", None), ("call", None), ("z", 0), ("z", 1 << 31),
                            ("nz", 0), ("nz", 1 << 31), ("p", None), ("callp", None),
                            ("jnzd", 0), ("jnzd", 1 << 31), ("ret", None)):
        yield trace(f"{kind} condition {condition}", transfer(kind, condition=condition), 30)
    yield trace("nearest transfers after five slots", transfer("j", chain=True), 32, stalls={12: 1, 13: 1})
    yield trace("retired PC at program memory boundary", transfer("j", target=0x3ffe), 28)
    yield trace("link available before advance", transfer("call"), 34, stalls={15: 1, 16: 1})
    yield trace("link available after E4 wait", transfer("call"), 35,
                pm={15, 16, 17}, stalls={14: 1, 15: 1, 16: 1, 17: 1}, lookahead=3)
    yield trace("branch without issue during error", transfer("j", error_slot=2), 38,
                config=boot | {32: (0, STATUS, 0)})
    for slot in (-1, 1, 2, 3, 4, 5):
        yield trace(f"refetch after delay-slot writer {slot}", transfer("j", slot_write=slot), 42)
    yield trace("three consecutive loop writers",
                sequential((NOP, movxm(0, 0x60), movxm(8, 0x62), movxm(10, 7), alu(0x20), NOP)),
                45, stalls={12: 1, 13: 1, 15: 2, 16: 2},
                config=boot | {33: (0, 0x31140, 0), 35: (0, 0x31150, 0), 37: (0, 0x31160, 0)})
    for lc in (0, 1, 2, -1):
        yield trace(f"loop count {lc}", loop_program(lc), 62, stalls={34: 1, 35: 1})
    yield trace("err discarded on loop refetch", loop_program(2, bad_path=True), 52)
    yield trace("loop end during done tail", loop_program(2, with_done=True), 80)

    done = alu(0x10)
    done_tail = sequential((done, NOP, done, NOP, NOP, ERR))
    yield trace("drain interrupted at all advance counts", done_tail, 52,
                stalls={15 + 2 * n: 1 << (n % 15) for n in range(11)})
    yield trace("done and transfer during tail", sequential((done, branch("call", 0x80), NOP, NOP, NOP, ERR)),
                47, config=boot | {36: (0, STATUS, 0)})
    yield trace("draining call without a link", sequential((done, NOP, branch("call", 0x80), NOP, NOP, NOP)), 43)
    load = next(bits for bits, (event, _, _) in TRANSACTIONS.items() if event == "load")
    yield trace("wait for idle after drain", sequential((done, NOP, NOP, NOP, load, ERR)), 72,
                latency=25, config=boot | {54: (0, STATUS, 0)})
    for slot in range(1, 5):
        yield trace(f"err in done tail {slot}", sequential((done, *([NOP] * (slot - 1)), ERR)), 41,
                    config=boot | {38: (0, STATUS, 0)})

    for accept, program, stalls in ((11, transfer("j"), {}), (12, transfer("j"), {}),
                                    (11, refetch_program(), {}), (12, refetch_program(), {}),
                                    (13, refetch_program(), {}), (12, Program(), {13: 1})):
        yield trace(f"pause before response at {accept + 1}", program, 38,
                    config=pause(accept, accept + 4), stalls=stalls)
    for count in range(12):
        yield trace(f"pause at drain advance {count}", done_tail, 44, config=pause(14 + count))

    yield trace("enable after releasing reset", Program(), 24,
                config={2: (1, CONTROL, 0), 4: (0, STATUS, 0), 9: (1, CONTROL, 1)})
    yield trace("enable while holding reset", Program(), 30,
                config={2: (1, CONTROL, 3), 9: (1, CONTROL, 1)})
    for context, program, config in (
        ("running", Program(), boot | {12: (1, CONTROL, 3), 16: (1, CONTROL, 1)}),
        ("paused", Program(), boot | {10: (1, CONTROL, 0), 14: (1, CONTROL, 2), 18: (1, CONTROL, 1)}),
        ("halted", done_tail, boot | {31: (1, CONTROL, 3), 36: (1, CONTROL, 1)}),
    ):
        yield trace(f"soft reset from {context}", program, 65, config=config)
    yield trace("wait in quiesce for outstanding memory",
                sequential((load, NOP, NOP, NOP, NOP, NOP)), 64,
                config=boot | {15: (1, CONTROL, 3), 17: (1, CONTROL, 1)}, latency=24)
    yield trace("tile reset in RESET", Program(), 26, config={8: (1, CONTROL, 1)}, resets={4: 2})
    yield trace("tile reset in QUIESCE", Program(), 32,
                config=boot | {12: (1, CONTROL, 3), 22: (1, CONTROL, 1)}, resets={15: 2})
    yield trace("occupied pipeline at tile reset", Program(), 43,
                config=boot | {28: (1, CONTROL, 1)}, stalls={22: 1}, resets={23: 2})

    stall_values = {12 + 2 * index: 1 << index for index in range(len(STALL_BITS))}
    yield trace("isolated stall causes", sequential((alu(0x20), alu(0x20), alu(0x20))), 56,
                config=boot | {42: (1, CONTROL, 0), 46: (1, CONTROL, 1)},
                stalls=stall_values | {11: 1, 43: 1, 44: 1, 45: 1, 50: 0x7fff})
    yield trace("event held in E1", sequential((alu(0x20), NOP, NOP)), 22, stalls={11: 1, 12: 1})

    addresses = sorted(set(HOLES) | set(BOUNDS))
    transactions = [(1, address, 0xffffffff) for address in addresses]
    transactions += [(0, address, 0) for address in addresses]
    transactions += [(1, PBUS, 0xffffffff), (0, PBUS, 0), (1, PBUS, 0), (0, PBUS, 0),
                     (1, CONTROL, 0xffffffff), (0, CONTROL, 0), (1, CONTROL, 1)]
    transaction_config = {2 + 2 * index: tx for index, tx in enumerate(transactions)}
    yield trace("aligned configuration ranges and holes", Program(), len(transactions) * 2 + 24,
                config=transaction_config)
    debug = {16 + n * 2: (0, addr, 0) for n, addr in enumerate(REGISTERS)}
    debug.update({2: (1, CONTROL, 1), 12: (0, STATUS, 0), 14: (1, CONTROL, 0),
                  16 + len(REGISTERS) * 2: (1, CONTROL, 1)})
    yield trace("read configuration while paused", refetch_program(), 58,
                config=debug, stalls={12: 0x7fff})
    yield trace("configuration response at reset", Program(), 19, config={2: (0, CONTROL, 0)},
                resets={3: 2}, reset_inputs={3: {"cfg_req_i": 0}})
    held = {"cfg_req_i": 1, "cfg_addr_i": CONTROL, "cfg_we_i": 0, "cfg_wdata_i": 0}
    yield trace("configuration request held into reset", Program(), 19, config={2: (0, CONTROL, 0)},
                resets={4: 2}, reset_inputs={4: held})
    yield trace("consecutive identical configuration reads", Program(), 18,
                config={2: (0, CONTROL, 0), 4: (0, CONTROL, 0)})
