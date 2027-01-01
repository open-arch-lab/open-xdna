"""Core programs and pin-level stimulus."""

import json
import os
import random
from pathlib import Path

from ct_core_coverage import plan, sample as sample_ports
from ct_core_devices import DataMemory, LockBank, ProcessorBus, Sink, Source
from ct_core_model import CASC, CONTROL, PBUS, PM_BASE, PM_ZERO
from ct_core_generate import (ENCODINGS, LOCK_MEMORY_CASES, TEMPLATES, ERROR_WORD, Image, catalog,
                              interfaces, isolated, lock_memory, loop_and_call, mixed_program,
                              nonblocking, packet_writebacks, scalar_program, timer_program, unavailable)

from ct_core_isa import TIER2
from ct_core_vectors import STREAM_BASE, initial_data, vector_program, isolated_vector

PROGRAMS = json.loads(Path(__file__).with_name("programs.json").read_text())
VECTOR_PROGRAMS = json.loads(Path(__file__).with_name("vector_programs.json").read_text()) if TIER2 else {}
PROGRAMS.update(VECTOR_PROGRAMS)
THREE_SPEEDS = {"a_zol", "r0.O2"}
# Keep the two long batches selectable by name for focused runs.
LONG_BATCHES = {
    "long_a": ("v_alu.Os", "v_bf.Os", "v_conv.O2", "v_cvt.Os"),
    "long_b": ("v_fft.O2", "v_mat.O2", "v_perm.O2", "v_sparse.O2"),
}
LONG = {name: group for group, workloads in LONG_BATCHES.items() for name in workloads}
MAIN = tuple(name for name in PROGRAMS if name not in LONG)
SHORT = os.environ.get("SHORT") == "1" and not os.environ.get("ONLY", "").startswith("long_")
POINTS = plan(MAIN if SHORT else PROGRAMS)

# The test-point enumerator already omits netlist and synthesis rules.
EXCLUDED = ({"CCORE_ISA_3": "Separate TIER2=0 run of the entire tier-one catalog"} if TIER2 else
            {"CCORE_ISA_2": "4x and SRS require TIER2=1"})
STRUCTURAL_CHECKS = {
    "CCORE_NET": "Generated netlist compared with the YAML connections",
    "CCORE_LOOP_FREE": "Synthesis and static timing analysis",
    "CCORE_COMB": "Static timing input-to-output path audit",
}


def words(image):
    return {int(start, 0) + index * 4: int(word, 16)
            for start, string in image.items() for index, word in enumerate(string.split())}


class Trace:
    def __init__(self, ports, rng, speed=0, image=None, straps=7):
        self.ports = ports
        self.speed = speed
        self.rng = rng
        self.strap = dict(nbr_i=straps, col_i=3, row_i=5)
        self.time = 0
        self.idle = ports.idle()
        self.memory = DataMemory(image or {}, rng, self.delay)
        self.ports.memory_unknown = {}
        self.ports.dm_word = self.memory.word
        self.lock = LockBank(self.delay)
        self.bus = ProcessorBus(self.delay)
        self.sources = {}
        self.sinks = {}
        self.io = False
        self.timer = None
        self.configuration = [0, 0, 0]

    def delay(self):
        if self.speed == 1:
            return self.rng.randrange(5)
        return 20 if self.speed == 2 else 0

    def peers(self, direction):
        self.sources["ss"] = Source([(0x4d8e1200 + i, i & 1) for i in range(32)], self.delay)
        self.sources[direction] = Source([((1 << 479) + 0x90123) * (i + 1) for i in range(32)], self.delay)
        self.sinks = {name: Sink(self.delay) for name in ("ms", "s", "e")}
        self.io = True

    def tick(self, **changes):
        counter = self.time if self.timer is None else self.timer
        if callable(counter):
            counter = counter(self.time)
        values = self.idle | self.strap | {"dm_rsp_i": self.memory.drive(), "cntr_i": counter}
        if self.io:
            values.update(self.bus.drive())
            values["lk_gnt_i"] = self.lock.grants
            for name, source in self.sources.items():
                datum = source.drive()
                if name == "ss":
                    if datum is not None:
                        values["ss_i"] = dict(tvalid=1, tdata=datum[0], tlast=datum[1])
                elif self.strap["nbr_i"] & (4 if name == "n" else 2):
                    values[f"casc_{name}_valid_i"] = int(datum is not None)
                    values[f"casc_{name}_data_i"] = datum or 0
            values["ms_ready_i"] = self.sinks["ms"].drive()
            values["casc_s_ready_i"] = self.sinks["s"].drive() if self.strap["nbr_i"] & 1 else 0
            values["casc_e_ready_i"] = self.sinks["e"].drive()
        values.update(changes)
        self.driven = values
        out = yield values
        reset = not values["rst_n"]
        self.memory.step(out["dm_req_o"], reset)
        if self.io:
            self.lock.step(out["lk_req_o"], reset)
            self.bus.step(out, reset)
            for name, source in self.sources.items():
                ready = out["ss_ready_o"] if name == "ss" else (
                    out[f"casc_{name}_ready_o"] and values[f"casc_{name}_valid_i"])
                source.step(ready, reset)
            ms = out["ms_o"]
            self.sinks["ms"].step((ms["tdata"], ms["tlast"]) if ms["tvalid"] else None, reset)
            for name in ("s", "e"):
                datum = out[f"casc_{name}_data_o"] if out[f"casc_{name}_valid_o"] else None
                self.sinks[name].step(datum, reset)
        self.time += 1
        return out

    def reset(self, cycles=4, straps=None):
        for index in range(cycles):
            if index == 1 and straps is not None:
                self.strap = dict(nbr_i=straps, col_i=3 + straps % 3, row_i=5 + straps % 2)
            yield from self.tick(rst_n=0)
        yield from self.tick()
        yield from self.tick()

    def cfg(self, port, address, value=None):
        for _ in range(1100):
            out = yield from self.tick(cfg_req_i=1 << port, cfg_we_i=int(value is not None),
                                       cfg_addr_i=address, cfg_wdata_i=value or 0)
            if out["cfg_ack_o"] & (1 << port):
                self.configuration[port] += 1
                return out["cfg_rdata_o"][port]
        raise AssertionError(f"configuration timeout at {address:#x}")

    def load(self, image):
        for address, value in sorted(image.items()):
            yield from self.cfg(0, PM_BASE + address, value)

    def idle_for(self, cycles):
        for _ in range(cycles):
            yield from self.tick()

    def finish(self, limit=100000, error=False):
        silent = 0
        for _ in range(limit):
            out = yield from self.tick()
            event = out["cevt_o"]
            if (event["instr"] or any(event["iev"].values()) or self.driven["lk_gnt_i"]
                    or self.driven["bus_ack_i"] or any(r["gnt"] for r in self.driven["dm_rsp_i"])
                    or out["ms_o"]["tvalid"] and self.driven["ms_ready_i"]
                    or out["ss_ready_o"] and self.driven["ss_i"]["tvalid"]):
                silent = 0
            else:
                silent += 1
            assert silent < 2048, f"No progress for {silent} clocks at {self.time}"
            if error:
                assert not out["core_done_o"], "invalid instruction caused normal halt"
                if out["core_error_halt_o"]:
                    return
            else:
                assert not out["core_error_halt_o"], "unexpected instruction error"
                if out["core_done_o"]:
                    return
        waiting = [name for name, value in out["cevt_o"].items()
                   if name.startswith("stall_") and value]
        activity = transaction_counts(self)
        raise AssertionError(f"Program did not halt after {limit} cycles at t={self.time}, "
                             f"stall={waiting}, counts={activity}")


def signature(trace, start=0):
    memory = trace.memory
    ordered = [[] for _ in range(12)]
    for tx in memory.transactions[start:]:
        ordered[tx[0]].append(tx)
    return ordered, tuple(memory.writes), memory.words


def compiled_delay():
    count = 0

    def next_delay():
        nonlocal count
        count += 1
        return 20 if count % 8 == 1 else 2

    return next_delay


def compiled(ports, name):
    program = PROGRAMS[name]
    image = words(program["program_memory"])
    # The common startup JL at 0x08 has a return point at 0x18. Combine
    # NOP5 and the following NOP bundle to align LR per ISA 4.4.2.
    assert [image[i] for i in (20, 24, 28)] == [0x10001, 0x38003, 0]
    padding = Image()
    padding.packet(template="I80_LDA_ST_ALU")
    aligned = b"\x01\x00" + padding.image
    for offset in range(0, 12, 4):
        image[20 + offset] = int.from_bytes(aligned[offset:offset + 4], "little")
    initial_data = words(program["data_memory"])
    baseline = None
    for speed in range(3 if name in THREE_SPEEDS else 1):
        trace = Trace(ports, random.Random(41), speed, initial_data)
        if speed == 2:
            trace.memory.delay = compiled_delay()
        yield from trace.reset()
        if speed == 0:
            yield from trace.load(image)
        yield from trace.cfg(1, CONTROL, 1)
        yield from trace.finish(limit=180000)
        for index, expected in enumerate(program["expected_out"]):
            address = 0x70000 + index * 4
            word = trace.memory.word(address)
            assert word == expected, f"{name}/{speed} data[{address:#x}] expected {expected:#x}, got {word:#x}"
        result = signature(trace)
        if baseline is None:
            baseline = result
        else:
            assert result == baseline, f"{name}/{speed}: memory transactions change with response timing"


def peripheral(ports, image, rng, speeds, compare_timing=True):
    baseline = None
    for index, (speed, direction) in enumerate(speeds):
        trace = Trace(ports, rng, speed)
        trace.timer = 0x96537852_81BD040E
        yield from trace.reset()
        if not index:
            yield from trace.load(image)
        yield from trace.cfg(1, PBUS, 1)
        if direction == "w":
            yield from trace.cfg(2, CASC, 3)
        trace.peers(direction)
        yield from trace.cfg(1, CONTROL, 1)
        yield from trace.finish()
        result = (signature(trace), tuple(trace.lock.transactions), tuple(trace.bus.transactions),
                  tuple(trace.sinks["ms"].transfers), tuple(trace.sinks["e" if direction == "w" else "s"].transfers))
        if baseline is None:
            baseline = result
        elif compare_timing:
            assert result == baseline, "peripheral results change with response timing"


def reset_straps(ports):
    trace = Trace(ports, random.Random(9))
    for strap in range(8):
        yield from trace.reset(4 if strap % 2 == 0 else 7, strap)
        yield from trace.idle_for(36)
    yield from trace.reset(5, 0)
    yield from trace.reset(5, 7)
    # Restore the default coordinate straps during an asserted reset.
    yield from trace.tick(rst_n=0)
    trace.strap = dict(nbr_i=7, col_i=3, row_i=5)
    for _ in range(4):
        yield from trace.tick(rst_n=0)
    yield from trace.idle_for(36)


def isolated_case(ports, reason):
    program = isolated(reason)
    trace = Trace(ports, random.Random(741), 0 if reason == "none" else 2)
    yield from trace.reset()
    yield from trace.load(program)
    if reason == "bus":
        yield from trace.cfg(1, PBUS, 1)
    if reason in ("ss", "ms", "cget", "cput", "lock", "lockq", "bus", "late_idle"):
        trace.peers("n")
        if reason == "late_idle":
            trace.sources.clear()
        if reason == "cput":
            trace.sinks["s"].remaining = 100
        if reason == "ms":
            trace.sinks["ms"].remaining = 100
    yield from trace.cfg(1, CONTROL, 1)
    yield from trace.finish()


def reset_case(ports, rng, soft):
    trace = Trace(ports, rng, 1 if soft else 0)
    image = interfaces(rng) if soft else scalar_program(rng, 100, (0, 1, 2, 3))
    yield from trace.reset(rng.randint(4, 9))
    yield from trace.load(image)
    if soft:
        yield from trace.cfg(1, PBUS, 1)
        trace.peers("n")
    yield from trace.cfg(1, CONTROL, 1)
    # The pause is requested while the core is running, before the reset episode.
    for _ in range(256):
        out = yield from trace.tick()
        if out["cevt_o"]["active"]:
            break
    else:
        raise AssertionError("core failed to start before pause")
    yield from trace.idle_for(rng.randrange(2, 14))
    yield from trace.cfg(1, CONTROL, 0)
    yield from trace.idle_for(rng.randrange(4, 12))
    yield from trace.cfg(1, CONTROL, 1)
    yield from trace.idle_for(rng.randrange(5, 24))
    if soft:
        yield from trace.cfg(1, CONTROL, 2)
        yield from trace.idle_for(50)
        yield from trace.cfg(1, CONTROL, 1)
    else:
        yield from trace.reset(rng.randint(4, 8))
        yield from trace.cfg(1, CONTROL, 1)
    yield from trace.finish()
    yield from trace.reset(rng.randint(4, 9))
    yield from trace.idle_for(40)
    return trace.time


def lock_case(ports, kind, distance):
    for speed in (0, 2):
        trace = Trace(ports, random.Random(172), speed)
        if kind.startswith("acq"):
            trace.memory.delay = lambda: 0
        else:
            trace.lock.delay = lambda: 0
        yield from trace.reset()
        if speed == 0:
            yield from trace.load(lock_memory(kind, distance))
        trace.peers("n")
        yield from trace.cfg(1, CONTROL, 1)
        yield from trace.finish()


def stalled_operation(reason, i, o):
    if reason == "mem":
        return any(req["req"] for req in o["dm_req_o"])
    if reason in ("lock", "lockq"):
        return any(req["req"] for req in o["lk_req_o"]) and not i["lk_gnt_i"]
    if reason == "ss":
        return o["ss_ready_o"] and not i["ss_i"]["tvalid"]
    if reason == "ms":
        return o["ms_o"]["tvalid"] and not i["ms_ready_i"]
    if reason == "cget":
        return o["cevt_o"]["stall_casc"] and not i["casc_n_valid_i"]
    if reason == "cput":
        return o["casc_s_valid_o"] and not i["casc_s_ready_i"]
    return o["bus_req_o"] and not i["bus_ack_i"]


def soft_abort(ports, reason):
    rng = random.Random(512)
    trace = Trace(ports, rng, 2)
    yield from trace.reset()
    yield from trace.load(isolated(reason))
    if reason == "bus":
        yield from trace.cfg(1, PBUS, 1)
    trace.peers("n")
    for sink in trace.sinks.values():
        sink.remaining = 50
    for source in trace.sources.values():
        source.eligible = 50
    yield from trace.cfg(1, CONTROL, 1)
    for _ in range(100):
        out = yield from trace.tick()
        if stalled_operation(reason, trace.driven, out):
            break
    else:
        raise AssertionError(f"no outstanding {reason} to reset")
    yield from trace.cfg(1, CONTROL, 2)
    yield from trace.idle_for(90)
    yield from trace.cfg(1, CONTROL, 1)
    yield from trace.finish()


def streaming_modes(ports):
    image = nonblocking()
    for slow in (False, True):
        trace = Trace(ports, random.Random(482))
        yield from trace.reset()
        if not slow:
            yield from trace.load(image)
        trace.peers("n")
        if slow:
            trace.sources["ss"].eligible = 60
            trace.sinks["ms"].remaining = 60
        yield from trace.cfg(1, CONTROL, 1)
        yield from trace.finish()
        assert trace.sinks["ms"].transfers == ([] if slow else [(0xb005a521, 1)])
        expected = (0, 0, 0) if slow else (1, 0x4d8e1200, 2)
        assert tuple(trace.memory.word(0x70000 + 4 * i) for i in range(3)) == expected, (
            "nonblocking stream result or status differs")


def timer_sample(ports):
    trace = Trace(ports, random.Random(68))
    trace.timer = lambda t: (0xB206 + t) << 32 | (0x190012 * t ^ 0x882CA)
    yield from trace.reset()
    yield from trace.load(timer_program())
    yield from trace.cfg(1, CONTROL, 1)
    yield from trace.finish()


def absent_directions(ports):
    trace = Trace(ports, random.Random(63))
    yield from trace.reset(5, 0)
    yield from trace.load(unavailable())
    yield from trace.cfg(1, CONTROL, 1)
    yield from trace.finish()
    assert [trace.memory.word(0x70020 + 4 * i) for i in (0, 1, 2, 4)] == [0] * 4
    yield from trace.tick(rst_n=0)
    trace.strap = dict(nbr_i=7, col_i=3, row_i=5)
    for _ in range(4):
        yield from trace.tick(rst_n=0)
    yield from trace.idle_for(4)


def configuration(ports):
    trace = Trace(ports, random.Random(53))
    yield from trace.reset()
    yield from trace.tick(cfg_req_i=1, cfg_addr_i=PM_BASE, cfg_we_i=1, cfg_wdata_i=0xa521d02e)
    yield from trace.reset()
    assert (yield from trace.cfg(0, PM_BASE)) == 0xa521d02e
    yield from trace.cfg(0, PM_BASE + 0x3ffc, 0x5102fdd0)
    assert (yield from trace.cfg(0, PM_BASE + 0x3ffc)) == 0x5102fdd0
    yield from trace.cfg(0, PM_ZERO, 1)
    assert (yield from trace.cfg(0, PM_ZERO)) == 1
    assert (yield from trace.cfg(0, PM_BASE + 0x3ffc)) == 0
    assert (yield from trace.cfg(0, PM_BASE)) == 0
    assert (yield from trace.cfg(0, PM_ZERO)) == 0
    yield from trace.cfg(2, CASC, 0xffffffff)
    assert (yield from trace.cfg(2, CASC)) == 3
    yield from trace.cfg(1, PBUS, 0xffffffff)
    assert (yield from trace.cfg(1, PBUS)) == 1
    assert (yield from trace.cfg(1, 0x31170)) == 0x1800


def fetch_wrap_and_error(ports):
    trace = Trace(ports, random.Random(54))
    image = Image()
    image.op("J_jump_imm", cpmaddr=0x4010)
    image.nops(5)
    assert image.pc == 16
    image.op("EVENT", val=0)
    yield from trace.reset()
    yield from trace.load(image.finish())
    yield from trace.cfg(1, CONTROL, 1)
    yield from trace.finish()
    assert (yield from trace.cfg(1, 0x31100)) >= 0x4000
    yield from trace.reset()
    yield from trace.load({0: ERROR_WORD})
    yield from trace.cfg(1, CONTROL, 1)
    yield from trace.finish(error=True)
    assert (yield from trace.cfg(1, 0x32004)) == 1 << 19


def packet_writeback_case(ports, kind):
    image, _, expected = packet_writebacks(kind)
    trace = Trace(ports, random.Random(431))
    yield from trace.reset()
    yield from trace.load(image)
    yield from trace.cfg(1, CONTROL, 1)
    yield from trace.finish()
    actual = tuple(trace.memory.word(address) for address in (0x70000, 0x70004))
    assert actual == expected, f"Packet writeback {kind}: expected {expected}, got {actual}"


def log_profile(label, packets, data_bits, **counts):
    seed = int(os.environ.get("SEED", "1234"), 0)
    report = dict(seed=seed, packets=packets, **data_bits, **counts)
    print(label + " " + json.dumps(report, sort_keys=True), flush=True)


def vectors(ports, rng, directed):
    data = initial_data(random.Random(rng.getrandbits(64)))
    image = vector_program(random.Random(38) if directed else rng, directed)
    baseline = None
    for speed in ((0,) if directed else range(3)):
        trace = Trace(ports, rng, speed, data)
        if speed == 2:
            # Block the first access in each burst for longer than the pipeline.
            # Leave the following requests fast to exercise the restart.
            trace.memory.delay = compiled_delay()
        yield from trace.reset()
        if not speed:
            yield from trace.load(image.words())
        yield from trace.cfg(1, CONTROL, 1)
        start = 0
        if not speed and not directed:
            # Abort during the vector load train, then re-run the retained PM.
            target = rng.randrange(8, 27)
            for _ in range(500):
                yield from trace.tick()
                if len(trace.memory.transactions) >= target:
                    break
            else:
                raise AssertionError("no vector loads before random reset")
            yield from trace.cfg(1, CONTROL, 0)
            yield from trace.idle_for(rng.randrange(4, 17))
            yield from trace.cfg(1, CONTROL, 1)
            yield from trace.idle_for(rng.randrange(5, 17))
            yield from trace.cfg(1, CONTROL, 2)
            yield from trace.idle_for(40)
            assert not trace.memory.writes
            start = len(trace.memory.transactions)
            yield from trace.cfg(1, CONTROL, 1)
        yield from trace.finish(limit=45000)
        packets, rows, _, data_bits = ports.core_profile()
        from ct_core_generate import VECTOR_ROWS
        missing = sorted(VECTOR_ROWS.keys() - rows)
        assert not missing, f"Missing tier-two encodings: {missing}"
        assert data_bits["store_bits"] == 32 * len(trace.memory.writes)
        now = signature(trace, start), data_bits
        if baseline is not None:
            assert baseline == now, f"CCORE_TIMING_FREE: vector replay {speed} differs"
        baseline = now
    if not directed:
        log_profile("CT_CORE_VECTOR", packets, data_bits, tier2=len(VECTOR_ROWS))


def single_vector(ports, reason):
    data = initial_data(random.Random(298))
    data.update({STREAM_BASE: 0x11111111, STREAM_BASE + 4: 0x22222222})
    trace = Trace(ports, random.Random(621), image=data)
    yield from trace.reset()
    yield from trace.load(isolated_vector(reason))
    yield from trace.cfg(1, CONTROL, 1)
    yield from trace.finish(500)


def directed(ports):
    rng = random.Random(83)
    names = sorted(PROGRAMS, key=lambda name: sum(len(chunk.split())
                                                  for chunk in PROGRAMS[name]["program_memory"].values()))
    yield "configuration and PM clear", configuration(ports)
    yield "program address wrap and invalid instruction", fetch_wrap_and_error(ports)
    if TIER2:
        for reason in ("compr", "sparse", "4x", "4x_vst", "4x_reg"):
            yield "unit_" + reason, single_vector(ports, reason)
        yield "vectors catalog", vectors(ports, random.Random(436), True)
    yield "tier-one interconnected interfaces", peripheral(ports, interfaces(rng), rng,
                                                           [(0, "n"), (1, "w"), (2, "n")])
    yield "nonblocking stream success and failure", streaming_modes(ports)
    yield "timer sample", timer_sample(ports)
    for kind in ("adjacent", "staged"):
        yield f"packet writebacks {kind}", packet_writeback_case(ports, kind)
    yield "absent neighbor and low window", absent_directions(ports)
    yield "tier-one catalog", peripheral(ports, catalog(rng), rng, [(0, "n")], False)
    yield "aligned loops and calls", peripheral(ports, loop_and_call(), rng, [(0, "n")], False)
    yield "straps and idle reset", reset_straps(ports)
    for reason in ("none", "mem", "lock", "lockq", "ss", "ms", "cget", "cput", "bus", "late_idle"):
        yield f"isolated {reason}", isolated_case(ports, reason)
    for reason in ("mem", "lock", "ss", "ms", "cget", "cput", "bus"):
        yield f"soft reset {reason}", soft_abort(ports, reason)
    for kind, distances in LOCK_MEMORY_CASES.items():
        for distance in distances:
            yield f"lock ordering {kind} {distance}", lock_case(ports, kind, distance)
    for name in names:
        if name in MAIN:
            yield f"compiled_{name} speeds", compiled(ports, name)
    if not SHORT:
        for name, group in LONG.items():
            if name in PROGRAMS:
                yield f"{group} compiled_{name}", compiled(ports, name)


def random_peers(trace, direction, rng, speed, casc_words):
    def delay(limit):
        peer = random.Random(rng.getrandbits(64))
        if speed == 0:
            return lambda: 0
        if speed == 2:
            return lambda: peer.randrange(12, 22)
        return lambda: peer.randrange(limit)

    trace.memory.delay = delay(5)
    trace.lock.delay = delay(23)
    trace.bus.delay = delay(17)
    payload = random.Random(0xc79ec4)
    trace.sources["ss"] = Source([(payload.getrandbits(32), payload.randrange(2)) for _ in range(64)],
                                 delay(11))
    trace.sources[direction] = Source([payload.getrandbits(512) for _ in range(casc_words)], delay(17))
    trace.sinks = {name: Sink(delay(11 if name == "ms" else 21)) for name in ("ms", "s", "e")}
    trace.io = True


def random_run(ports, image, rng, speed, direction, load=True):
    trace = Trace(ports, rng)
    yield from trace.reset()
    if load:
        yield from trace.load(image.words())
    trace.timer = lambda t: (0xC861 + 3 * t) << 32 | (0x21C73 * t ^ 0x4153)
    yield from trace.cfg(1, PBUS, 1)
    if direction == "w":
        yield from trace.cfg(2, CASC, 3)
    random_peers(trace, direction, rng, speed, image.cascade_reads)
    yield from trace.cfg(1, CONTROL, 1)
    yield from trace.finish(limit=20000)
    return trace


def random_writes(trace):
    return (signature(trace), tuple(trace.lock.transactions), tuple(trace.bus.transactions),
            tuple(trace.sinks["ms"].transfers), tuple(trace.sinks["s"].transfers),
            tuple(trace.sinks["e"].transfers))


def transaction_counts(trace):
    return {
        "dm": [[sum(p // 3 == d and we == w for p, _, we, _, _, _ in trace.memory.transactions)
                for w in range(2)] for d in range(4)],
        "lock": [[sum(p == d and op == a for p, _, op, _, _ in trace.lock.transactions)
                  for a in range(2)] for d in range(4)],
        "bus": [sum(we == w for we, _, _ in trace.bus.transactions) for w in range(2)],
        "cfg": trace.configuration,
        "ss": trace.sources["ss"].index if "ss" in trace.sources else 0,
        "ms": len(trace.sinks["ms"].transfers) if "ms" in trace.sinks else 0,
        "cascade_rx": {d: trace.sources[d].index if d in trace.sources else 0 for d in ("n", "w")},
        "cascade_tx": {d: len(trace.sinks[d].transfers) if d in trace.sinks else 0 for d in ("s", "e")},
    }


def random_trace(ports, rng):
    image = mixed_program(rng)
    # Keep vector operands independent of how many delay draws the peers consume.
    vector_rng = random.Random(rng.getrandbits(64)) if TIER2 else None
    trace = yield from random_run(ports, image, rng, 1, "n")
    packets, encodings, templates, data_bits = ports.core_profile()
    missing = sorted(ENCODINGS.keys() - encodings)
    assert packets >= 2000 and not missing, f"Random image issued {packets} packets, missing {missing}"
    assert templates == TEMPLATES.keys(), "Random image did not use all templates"
    counts = transaction_counts(trace)
    assert data_bits["store_bits"] == 32 * len(trace.memory.writes)
    assert all(all(direction) for direction in counts["dm"]), "Random image missed a memory direction"
    assert counts["ss"] >= 9 and counts["ms"] >= 16, "Random image missed stream transfers"
    assert counts["cascade_rx"]["n"] == image.cascade_reads, "Missing random cascade input"
    assert counts["cascade_tx"]["s"] == image.cascade_writes, "Missing random cascade output"
    log_profile("CT_CORE_RANDOM", packets, data_bits, encodings=len(encodings), templates=len(templates), **counts)

    image = mixed_program(rng, timing_only=True)
    baseline = None
    for speed in range(3):
        replay = yield from random_run(ports, image, rng, speed, "w", load=speed == 0)
        writes = random_writes(replay)
        if baseline is None:
            baseline = writes
        else:
            assert writes == baseline, "CCORE_TIMING_FREE: random writes differ across response delays"
    yield from reset_case(ports, rng, False)
    yield from reset_case(ports, rng, True)
    if TIER2:
        yield from vectors(ports, vector_rng, False)


def sample(cycles, hit):
    sample_ports(cycles, hit, stalled_operation, THREE_SPEEDS)
