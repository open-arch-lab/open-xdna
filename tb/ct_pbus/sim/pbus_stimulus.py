"""Directed and constrained-random traces for ct_pbus."""

import copy
import random

from pbus_model import M20, M32, PbusModel, ctl, pipe


class TraceBuilder:
    def __init__(self, seed=1, label="directed"):
        self.rng = random.Random(seed)
        self.model = PbusModel()
        self.trace = []
        self.label = label
        self.seq = 0
        self.previous = None

    def _random_operands(self):
        return (self.rng.getrandbits(20), self.rng.getrandbits(20),
                self.rng.getrandbits(32))

    def add(self, rst_n=1, step=None, iss=0, tm_ctl=None, en=None,
            quiesce=0, addr_a=None, addr_s=None, data=None, ack=0,
            rdata=None, label=None):
        if step is None:
            current = self.model.comb({})
            stalled = current.get("stall_o") or 0
            step = 0 if quiesce or stalled else 1
        if en is None:
            en = self.rng.randrange(2)
        if addr_a is None or addr_s is None or data is None:
            random_a, random_s, random_data = self._random_operands()
            addr_a = random_a if addr_a is None else addr_a
            addr_s = random_s if addr_s is None else addr_s
            data = random_data if data is None else data
        if tm_ctl is None:
            tm_ctl = ctl(self.rng.randrange(2), self.rng.randrange(2),
                         self.rng.randrange(32))
            if tm_ctl["ld"] and tm_ctl["st"]:
                tm_ctl["st"] = 0
        if iss and not step:
            raise ValueError("iss requires step")
        if iss:
            tm_ctl = dict(tm_ctl)
            self.seq = (self.seq + 1) & 0xf
        if not rst_n:
            self.seq = 0
        values = {
            "rst_n": int(rst_n),
            "pipe_i": pipe(step, iss, self.seq),
            "ctl_i": dict(tm_ctl),
            "addr_a_i": int(addr_a) & M20,
            "addr_s_i": int(addr_s) & M20,
            "data_i": int(data) & M32,
            "en_i": int(en),
            "quiesce_i": int(quiesce),
            "bus_ack_i": int(ack),
            "bus_rdata_i": (self.rng.getrandbits(32) if rdata is None else
                             int(rdata) & M32),
        }
        if (self.previous is not None and self.previous["rst_n"] and
                values["rst_n"] and not self.previous["pipe_i"]["step"]):
            for name in ("addr_a_i", "addr_s_i", "data_i"):
                values[name] = self.previous[name]
        values["label"] = self.label if label is None else label
        self.trace.append(values)
        self.model.step(values)
        self.previous = values
        return values

    def reset(self, label=None, quiesce=None):
        if quiesce is None:
            quiesce = 0
        step = self.rng.randrange(2)
        iss = self.rng.randrange(2) if step else 0
        return self.add(rst_n=0, step=step, iss=iss, en=self.rng.randrange(2),
                        quiesce=quiesce, label=label)

    def issue(self, load, address, data=0, dst=0, wait_en=0,
              ack_delay=1, quiesce_start=0, label=None, read_data=None,
              hold_done=0):
        command = ctl(ld=int(load), st=int(not load), dst=dst)
        self.add(step=1, iss=1, tm_ctl=command, en=1,
                 addr_a=address, addr_s=address ^ 0x15555, data=data,
                 label=label)
        for _ in range(4):
            self.add(step=1, iss=0, en=1, addr_a=address,
                     addr_s=address ^ 0x15555, data=data, label=label)
        for _ in range(wait_en):
            self.add(step=None, iss=0, en=0, quiesce=0, label=label)
        self.add(step=None, iss=0, en=1, quiesce=quiesce_start,
                 label=label)
        for _ in range(200):
            transaction = self.model.transaction
            request = transaction is not None and not transaction["done"]
            acknowledge = int(request and transaction["age"] >= ack_delay)
            self.add(step=None, iss=0, en=self.rng.randrange(2),
                     quiesce=0, ack=acknowledge,
                     rdata=(0x55000000 ^ len(self.trace)
                            if read_data is None else read_data), label=label)
            if acknowledge:
                break
        else:
            raise RuntimeError(("access did not receive an acknowledgement "
                                f"poison={self.model.env_poison} "
                                f"tx={self.model.transaction} "
                                f"stages={self.model.stages}"))
        for _ in range(hold_done):
            self.add(step=0, iss=0, en=1, label=label)
        for _ in range(3):
            self.add(step=1, iss=0, en=self.rng.randrange(2), label=label)

    def finish(self):
        return self.trace


def _address(index, low, bit19):
    return ((int(bit19) << 19) | ((index & 0x3ffff) << 2) |
            (low & 0x3)) & M20


def _issue_pair(builder, first_load, second_load, ack_delay=1):
    """Place two packets back-to-back so E5 and E4 overlap."""
    first_addr = _address(30, 1, 0)
    second_addr = _address(31, 2, 1)
    first_ctl = ctl(int(first_load), int(not first_load), 3)
    second_ctl = ctl(int(second_load), int(not second_load), 4)
    builder.add(step=1, iss=1, tm_ctl=first_ctl, en=1,
                addr_a=first_addr, addr_s=first_addr ^ 0x15555,
                data=0x11112222)
    builder.add(step=1, iss=1, tm_ctl=second_ctl, en=1,
                addr_a=second_addr, addr_s=second_addr ^ 0x15555,
                data=0x33334444)
    for _ in range(3):
        builder.add(step=1, iss=0, en=1,
                    addr_a=second_addr, addr_s=second_addr ^ 0x15555,
                    data=0x33334444)
    for _ in range(100):
        transaction = builder.model.transaction
        request = transaction is not None and not transaction["done"]
        acknowledge = int(request and transaction["age"] >= ack_delay)
        builder.add(step=None, iss=0, en=1, ack=acknowledge,
                    rdata=0xa5a50000 | len(builder.trace))
        if acknowledge:
            break
    builder.add(step=1, iss=0, en=1)
    for _ in range(100):
        transaction = builder.model.transaction
        request = transaction is not None and not transaction["done"]
        acknowledge = int(request and transaction["age"] >= 1)
        builder.add(step=None, iss=0, en=1, ack=acknowledge,
                    rdata=0x5a5a0000 | len(builder.trace))
        if acknowledge:
            break
    builder.issue(second_load, second_addr, 0x77778888, dst=4,
                  ack_delay=1)


def _quiesce_phase(builder, phase, ack_delay=1):
    """Raise quiesce in each access phase and hold it through reset beats."""
    builder.reset()
    address = _address(40 + phase, phase & 3, phase & 1)
    command = ctl(1, 0, phase & 31)
    builder.add(step=1, iss=1, tm_ctl=command, en=0,
                addr_a=address, addr_s=address ^ 0x15555,
                data=0x01020304)
    if phase == 5:
        for _ in range(2):
            builder.add(step=1, iss=0, en=0,
                        addr_a=address, addr_s=address ^ 0x15555,
                        data=0x01020304)
        builder.add(step=0, iss=0, en=0, quiesce=1)
    else:
        for _ in range(4):
            builder.add(step=1, iss=0, en=0,
                        addr_a=address, addr_s=address ^ 0x15555,
                        data=0x01020304)
        if phase == 0:
            builder.add(step=0, iss=0, en=0, quiesce=0)
            builder.add(step=0, iss=0, en=1, quiesce=1)
            builder.add(step=0, iss=0, en=1, quiesce=1)
        else:
            builder.add(step=0, iss=0, en=1, quiesce=0)
            if phase == 1:
                builder.add(step=0, iss=0, en=1, quiesce=1)
                builder.add(step=0, iss=0, en=1, quiesce=1, ack=1,
                            rdata=0xabcddcba)
            elif phase == 2:
                builder.add(step=0, iss=0, en=1, quiesce=0)
                builder.add(step=0, iss=0, en=1, quiesce=1)
                builder.add(step=0, iss=0, en=1, quiesce=1, ack=1,
                            rdata=0xabcddcba)
            elif phase == 3:
                builder.add(step=0, iss=0, en=1, quiesce=1, ack=0)
                builder.add(step=0, iss=0, en=1, quiesce=1, ack=1,
                            rdata=0xabcddcba)
            elif phase == 4:
                builder.add(step=0, iss=0, en=1, quiesce=0, ack=0)
                builder.add(step=0, iss=0, en=1, quiesce=0, ack=1,
                            rdata=0xabcddcba)
                builder.add(step=0, iss=0, en=1, quiesce=1)
    for _ in range(4):
        builder.reset(quiesce=1)
    builder.add(step=1, iss=0, en=0, quiesce=0)
    builder.issue(1, address, 0x22220000 | phase, dst=phase,
                  ack_delay=1)


def _packet_stream(builder, packets, extra_stalls=None):
    """Issue packets whenever the pipeline can advance and service E5."""
    extra_stalls = dict(extra_stalls or {})
    packet_index = 0
    stall_left = 0
    pending_stalls = dict(extra_stalls)
    loops = 0
    idle_beats = 0
    while (packet_index < len(packets) or
           builder.model.transaction is not None or
           any(item is not None for item in builder.model.stages)):
        stages = builder.model.stages
        e5 = stages[4] if len(stages) > 4 else None
        pending = bool(e5 and (e5.get("ld") or e5.get("st")) and
                       not e5.get("done"))
        transaction = builder.model.transaction
        request = bool(transaction and not transaction.get("done"))
        if not pending and not request:
            for stage in (5, 6):
                item = stages[stage]
                if item is not None and item.get("ld") and stage in pending_stalls:
                    stall_left = max(stall_left, pending_stalls.pop(stage))
                    break
        if pending:
            step = 0
            iss = 0
            ack = int(request and transaction["age"] >= 1)
            ctl_value = ctl()
            idle_beats = 0
        elif stall_left:
            step = 0
            iss = 0
            ack = 0
            ctl_value = ctl()
            stall_left -= 1
            idle_beats += 1
        else:
            step = 1
            ack = 0
            if packet_index < len(packets):
                ctl_value = packets[packet_index]
                packet_index += 1
                iss = 1
            else:
                ctl_value = ctl()
                iss = 0
            idle_beats = 0
        builder.add(step=step, iss=iss, tm_ctl=ctl_value, en=1,
                    ack=ack, rdata=0x42420000 | len(builder.trace))
        loops += 1
        if len(builder.trace) > 2000:
            raise RuntimeError(("packet stream did not drain "
                                f"tx={builder.model.transaction} "
                                f"stages={builder.model.stages} "
                                f"poison={builder.model.env_poison} "
                                f"last={builder.trace[-1]['pipe_i']}"))


def _all_access_stages(builder):
    """Prefill empty stages, then leave seven access packets in flight."""
    builder.reset()
    packets = [ctl(1, 0, index) for index in range(7)]
    _packet_stream(builder, packets, {})


def _empty_live_controls(builder, kind):
    """Put three same-kind packets behind a live idle control word."""
    builder.reset()
    command = ctl(1, 0, 6) if kind == "ld" else ctl(0, 1, 6)
    if kind == "none":
        command = ctl(0, 0, 6)
    live_command = ctl(1, 0, 6) if kind == "none" else command
    for _ in range(3):
        builder.add(step=1, iss=1, tm_ctl=command, en=1)
    builder.add(step=1, iss=0, tm_ctl=live_command, en=1)
    builder.add(step=1, iss=0, tm_ctl=live_command, en=1)
    _packet_stream(builder, [], {})


def directed():
    builder = TraceBuilder(7)
    builder.reset()
    addresses = [_address(index, low, high)
                 for index, high in enumerate((0, 1, 0, 1))
                 for low in (0, 1, 2, 3)]
    for index, address in enumerate(addresses):
        builder.issue(index & 1, address, 0x10000000 + index,
                      dst=index, wait_en=1 if index == 1 else 0,
                      ack_delay=(20 if index == 2 else
                                 (3 if index == 1 else 1)))
    # Wait-for-enable and changing enable during an active request.
    builder.reset()
    builder.issue(1, _address(7, 3, 1), 0xdeadbeef, dst=7, wait_en=3,
                  ack_delay=2)
    builder.reset()
    builder.issue(0, _address(8, 0, 0), 0x01020304, dst=8, ack_delay=4)
    # Two adjacent accesses and both operation kinds in either order.
    for first_load in (0, 1):
        for second_load in (0, 1):
            builder.reset()
            _issue_pair(builder, first_load, second_load)
    # Soft-reset waits, an idle interval, and a reset in each pipeline stage.
    builder.reset()
    builder.add(step=0, iss=0, en=0, quiesce=1)
    for _ in range(4):
        builder.reset(quiesce=1)
    builder.add(step=1, iss=0, en=0, quiesce=0)
    for stage in range(1, 8):
        builder.add(rst_n=0, step=0, iss=0, en=0)
        builder.add(step=1, iss=1, tm_ctl=ctl(1, 0, stage), en=0)
        for _ in range(stage - 1):
            builder.add(step=None, iss=0, en=0)
        builder.add(rst_n=0, step=0, iss=0, en=0)
    # Quiesce in every phase of a transaction, including a completed E5.
    for phase in range(6):
        _quiesce_phase(builder, phase)
    # An access reset in every pipeline stage and at each request phase.
    for stage in (6, 7):
        builder.reset()
        address = _address(60 + stage, stage & 3, stage & 1)
        builder.add(step=1, iss=1, tm_ctl=ctl(1, 0, stage), en=1,
                    addr_a=address, addr_s=address ^ 0x15555,
                    data=0xabcdef01)
        for _ in range(4):
            builder.add(step=1, iss=0, en=1,
                        addr_a=address, addr_s=address ^ 0x15555,
                        data=0xabcdef01)
        builder.add(step=0, iss=0, en=1)
        builder.add(step=0, iss=0, en=1, ack=0)
        builder.add(step=0, iss=0, en=1, ack=1, rdata=0x10203040)
        for _ in range(stage - 5):
            builder.add(step=1, iss=0, en=1)
        builder.add(rst_n=0, step=0, iss=0, en=0)
    for reset_phase in ("waiting", "first", "request", "ack"):
        builder.reset()
        address = _address(70, 2, 1)
        builder.add(step=1, iss=1, tm_ctl=ctl(1, 0, 12), en=0,
                    addr_a=address, addr_s=address ^ 0x15555,
                    data=0x12345678)
        for _ in range(4):
            builder.add(step=1, iss=0, en=0,
                        addr_a=address, addr_s=address ^ 0x15555,
                        data=0x12345678)
        if reset_phase != "waiting":
            builder.add(step=0, iss=0, en=1)
        if reset_phase == "request":
            builder.add(step=0, iss=0, en=1, ack=0,
                        rdata=0x55667788)
        if reset_phase == "ack":
            builder.add(step=0, iss=0, en=1, ack=0)
            builder.add(rst_n=0, step=0, iss=0, en=1, ack=1,
                        rdata=0x55667788)
        else:
            builder.reset()
    # Quiesce may begin on the acknowledgement beat itself.
    builder.reset()
    address = _address(75, 1, 0)
    builder.add(step=1, iss=1, tm_ctl=ctl(1, 0, 13), en=0,
                addr_a=address, addr_s=address ^ 0x15555,
                data=0xabcdef01)
    for _ in range(4):
        builder.add(step=1, iss=0, en=0,
                    addr_a=address, addr_s=address ^ 0x15555,
                    data=0xabcdef01)
    builder.add(step=0, iss=0, en=1, quiesce=0)
    builder.add(step=0, iss=0, en=1, quiesce=0, ack=0)
    builder.add(step=0, iss=0, en=1, quiesce=1, ack=1,
                rdata=0xabcdef01)
    for _ in range(4):
        builder.reset(quiesce=1)
    builder.add(step=1, iss=0, en=0, quiesce=0)
    # Keep E5 done for one and several beats and then expose accesses behind it.
    builder.reset()
    builder.issue(1, _address(80, 0, 0), 0x11112222, dst=2, hold_done=1)
    builder.reset()
    builder.issue(1, _address(81, 1, 0), 0x33334444, dst=3, hold_done=3)
    # One completed E5 with four younger accesses behind it.
    builder.reset()
    packets = [_address(84 + i, i & 3, i & 1) for i in range(5)]
    for i, address in enumerate(packets):
        builder.add(step=1, iss=1, tm_ctl=ctl(1, 0, i), en=1,
                    addr_a=address, addr_s=address ^ 0x15555,
                    data=0x12120000 | i)
    builder.add(step=0, iss=0, en=1)
    builder.add(step=0, iss=0, en=1, ack=0)
    builder.add(step=0, iss=0, en=1, ack=1, rdata=0x42424242)
    builder.add(step=0, iss=0, en=1)
    builder.add(step=1, iss=0, en=1)
    # Quiesce can begin early and the request may remain pending for a long time.
    builder.reset()
    address = _address(90, 0, 1)
    builder.add(step=1, iss=1, tm_ctl=ctl(1, 0, 9), en=0,
                addr_a=address, addr_s=address ^ 0x15555,
                data=0x98989898)
    for _ in range(4):
        builder.add(step=1, iss=0, en=0,
                    addr_a=address, addr_s=address ^ 0x15555,
                    data=0x98989898)
    builder.add(step=0, iss=0, en=1, quiesce=0)
    for _ in range(20):
        builder.add(step=0, iss=0, en=1, quiesce=1, ack=0)
    builder.add(step=0, iss=0, en=1, quiesce=1, ack=1,
                rdata=0x69696969)
    for _ in range(4):
        builder.reset(quiesce=1)
    builder.add(step=1, iss=0, en=0, quiesce=0)
    # A live stream demonstrates all seven access stages and E6/E7 stalls.
    builder.reset()
    stream_packets = [ctl(1, 0, 1)] + [ctl(0, 0, i) for i in range(10)]
    _packet_stream(builder, stream_packets, {5: 1, 6: 1})
    builder.reset()
    _packet_stream(builder, stream_packets, {5: 3, 6: 3})
    # A full pipeline of non-access packets can pause for one or several beats.
    builder.reset()
    empty_packets = [ctl(0, 0, i) for i in range(8)]
    _packet_stream(builder, empty_packets, {})
    builder.add(step=0, iss=0, en=1)
    builder.add(step=1, iss=0, en=1)
    builder.reset()
    _packet_stream(builder, empty_packets, {})
    for _ in range(3):
        builder.add(step=0, iss=0, en=1)
    builder.add(step=1, iss=0, en=1)
    _all_access_stages(builder)
    builder.reset()
    empty = ctl(0, 0, 0)
    for _ in range(7):
        builder.add(step=1, iss=1, tm_ctl=empty, en=1)
    builder.add(rst_n=0, step=0, iss=0, en=0)
    # Unused destination bits are observable on stores and no-access packets.
    builder.reset()
    _packet_stream(builder, [ctl(0, 1, 16), ctl(0, 0, 16)], {})
    for kind in ("ld", "st", "none"):
        _empty_live_controls(builder, kind)
    # Explicitly exercise every operand bit for loads, stores and destinations.
    for bit in range(20):
        value = 1 << bit
        builder.issue(1, value, 0, dst=bit & 31, ack_delay=1,
                      read_data=1 << (bit & 31))
        builder.issue(0, value, value, dst=0, ack_delay=1)
    for bit in range(32):
        builder.issue(1, _address(100 + bit, bit & 3, bit & 1),
                      dst=1 << (bit % 5), ack_delay=1, read_data=1 << bit)
        builder.issue(0, _address(140 + bit, bit & 3, bit & 1),
                      data=1 << bit, ack_delay=1)
    # Read and write every destination bit, including both read-data polarities.
    for dst in range(32):
        builder.issue(1, _address(180 + dst, dst & 3, dst & 1), dst=dst,
                      ack_delay=1, read_data=(M32 if dst & 1 else 0))
    # Eleven empty packets make the subsequent access distinguishable.
    builder.reset()
    for _ in range(11):
        builder.add(step=1, iss=0, en=1)
    builder.issue(1, _address(220, 0, 1), dst=7, ack_delay=1,
                  read_data=0x01010101)
    # Exercise the packet E7 paths after a completed request.
    # A store reaches E7 and a load reaches E7 after a stalled interval.
    builder.reset()
    builder.issue(0, _address(260, 1, 1), 0xabcdef01, dst=1, ack_delay=2)
    builder.reset()
    builder.issue(1, _address(261, 2, 0), dst=2, ack_delay=3,
                  read_data=0x13579bdf)
    # Soft reset remains asserted for more than the minimum number of beats.
    builder.reset()
    builder.add(step=0, iss=0, en=0, quiesce=1)
    for _ in range(6):
        builder.reset(quiesce=1)
    builder.add(step=0, iss=0, en=0, quiesce=1)
    builder.add(step=0, iss=0, en=0, quiesce=1)
    builder.add(step=1, iss=0, en=0, quiesce=0)
    # A read after a long run of empty packets.
    builder.reset()
    for _ in range(12):
        builder.add(step=1, iss=0, en=1)
    builder.issue(1, _address(270, 3, 1), dst=3, ack_delay=1,
                  read_data=0xaaaaaaaa)
    # A no-op packet is distinguishable from an empty stage at E7.
    builder.reset()
    builder.add(step=1, iss=1, tm_ctl=ctl(0, 0, 0), en=1)
    for _ in range(8):
        builder.add(step=1, iss=0, en=1)
    # Alternate real and empty packets without a bus transaction.
    builder.reset()
    for index in range(8):
        builder.add(step=1, iss=index & 1, tm_ctl=ctl(0, 0, index), en=1)
    # A completed access, eleven empty packets, then another completed access.
    builder.reset()
    builder.issue(1, _address(280, 0, 0), dst=4, ack_delay=1,
                  read_data=0x11112222)
    for _ in range(11):
        builder.add(step=1, iss=0, en=1)
    builder.issue(1, _address(281, 1, 1), dst=5, ack_delay=1,
                  read_data=0x33334444)
    # Hold a completed E5 access while enable toggles several times.
    builder.reset()
    address = _address(282, 2, 0)
    builder.add(step=1, iss=1, tm_ctl=ctl(1, 0, 6), en=1,
                addr_a=address, addr_s=address ^ 0x15555,
                data=0x55556666)
    for _ in range(4):
        builder.add(step=1, iss=0, en=1,
                    addr_a=address, addr_s=address ^ 0x15555,
                    data=0x55556666)
    for _ in range(20):
        transaction = builder.model.transaction
        request = transaction is not None and not transaction["done"]
        acknowledge = int(request and transaction["age"] >= 1)
        builder.add(step=0, iss=0, en=1, ack=acknowledge,
                    addr_a=address, addr_s=address ^ 0x15555,
                    data=0x55556666, rdata=0x77778888)
        if acknowledge:
            break
    for enable in (0, 1, 0):
        builder.add(step=0, iss=0, en=enable)
    builder.add(step=1, iss=0, en=1)
    # A quiesce that starts on an acknowledgement, then a new access after reset.
    builder.reset()
    address = _address(283, 3, 1)
    builder.add(step=1, iss=1, tm_ctl=ctl(1, 0, 7), en=1,
                addr_a=address, addr_s=address ^ 0x15555,
                data=0x9999AAAA)
    for _ in range(4):
        builder.add(step=1, iss=0, en=1,
                    addr_a=address, addr_s=address ^ 0x15555,
                    data=0x9999AAAA)
    builder.add(step=0, iss=0, en=1)
    builder.add(step=0, iss=0, en=1, ack=0)
    builder.add(step=0, iss=0, en=1, quiesce=1, ack=1,
                rdata=0xABCDEF01)
    for _ in range(4):
        builder.reset(quiesce=1)
    builder.add(step=1, iss=0, en=0, quiesce=0)
    builder.issue(1, address, 0xCCCCDDDD, dst=7, ack_delay=1,
                  read_data=0xEEEEFFFF)
    # A long quiesce waits for an acknowledgement, then verifies a new access.
    builder.reset()
    address = _address(284, 0, 1)
    builder.add(step=1, iss=1, tm_ctl=ctl(1, 0, 8), en=0,
                addr_a=address, addr_s=address ^ 0x15555,
                data=0x12121212)
    for _ in range(4):
        builder.add(step=1, iss=0, en=0,
                    addr_a=address, addr_s=address ^ 0x15555,
                    data=0x12121212)
    builder.add(step=0, iss=0, en=1)
    for _ in range(20):
        builder.add(step=0, iss=0, en=1, quiesce=1, ack=0)
    builder.add(step=0, iss=0, en=1, quiesce=1, ack=1,
                rdata=0x34343434)
    for _ in range(4):
        builder.reset(quiesce=1)
    builder.add(step=1, iss=0, en=0, quiesce=0)
    builder.issue(1, address, 0x56565656, dst=8, ack_delay=1,
                  read_data=0x78787878)
    # Access with operand changes after E1 and reset while the package is live.
    builder.reset()
    builder.add(step=1, iss=1, tm_ctl=ctl(1, 0, 20), en=0,
                addr_a=0x01234, addr_s=0x2aaaa, data=0x01010101)
    builder.add(step=1, iss=0, en=0, addr_a=0x01234,
                addr_s=0x2aaaa, data=0x01010101)
    builder.add(step=1, iss=0, en=0, addr_a=0x1abcd,
                addr_s=0x15555, data=0xf0f0f0f0)
    builder.add(step=1, iss=0, en=0)
    builder.reset()
    return builder.finish()


def random_trace(seed, cycles=5000):
    builder = TraceBuilder(seed, f"random_{seed}")
    builder.reset(label=f"random_{seed}")
    _empty_live_controls(builder, "none")
    rng = builder.rng
    q_active = False
    q_resetting = False
    q_beats = 0
    q_reset_target = 4
    q_linger = 0
    ack_target = None
    after_soft_reset = False
    seen_quiesce = set()
    reset_at_ack = False
    for index in range(cycles - 1):
        phase = index % 700
        segment = (index // 700) % 5
        current = builder.model.comb({})
        transaction = builder.model.transaction
        request = transaction is not None and not transaction["done"]
        pending = bool(current.get("stall_o"))
        if transaction is None:
            ack_target = None
        elif ack_target is None:
            ack_target = rng.choice((1, 2, 3, 4, 8, 20))
        q = int(q_active)
        e5_item = builder.model.stages[4]
        access_early = any(item is not None and
                           (item.get("ld") or item.get("st"))
                           for item in builder.model.stages[:4])
        quiesce_phase = None
        if request and transaction["age"] == 0:
            quiesce_phase = "first request beat"
        elif request and transaction["age"] >= 1 and not (
                ack_target is not None and transaction["age"] >= ack_target):
            quiesce_phase = "later request beat"
        elif request and ack_target is not None and transaction["age"] >= ack_target:
            quiesce_phase = "ack"
        elif pending:
            quiesce_phase = "waiting for the enable"
        elif e5_item is not None and e5_item.get("done"):
            quiesce_phase = "done in E5"
        elif access_early:
            quiesce_phase = "only in E1 to E4"
        start_quiesce = bool(not q_active and quiesce_phase and
                             (quiesce_phase not in seen_quiesce or
                              rng.random() < (1.0 / 280.0)))
        if start_quiesce:
            q_active = True
            q_beats = 0
            q = 1
            seen_quiesce.add(quiesce_phase)
        idle = bool(current.get("idle_o"))
        soft_reset = bool(q_active and not q_resetting and q_linger == 0 and idle and
                          rng.random() < 0.15)
        force_reset_ack = bool(not q_active and not reset_at_ack and request and
                               ack_target is not None and
                               transaction["age"] >= ack_target)
        direct_reset = bool(not q_active and not after_soft_reset and
                            (rng.random() < 0.005 or force_reset_ack))
        if after_soft_reset:
            direct_reset = False
        if q_resetting or soft_reset:
            rst_n = 0
            step = 0
            iss = 0
            ack = 0
            en = rng.randrange(2)
            q = 1
        elif direct_reset:
            rst_n = 0
            step = rng.randrange(2)
            iss = int(step and rng.random() < 0.5)
            ack = int(force_reset_ack)
            en = rng.randrange(2)
            q = 0
        else:
            rst_n = 1
            q = int(q_active)
            ack = int(request and ack_target is not None and
                      transaction["age"] >= ack_target)
            if pending or q:
                step = 0
            else:
                step_probability = (0.98 if segment == 0 else
                                    0.90 if segment == 1 else
                                    0.80 if segment == 2 else
                                    0.50 if segment == 3 else 0.85)
                step = int(rng.random() < step_probability)
            iss = int(step and (rng.random() < (0.9 if segment != 3 else 0.4)))
            if iss:
                kind = rng.random()
                if kind < 0.20:
                    tm_ctl = ctl(0, 0, rng.randrange(32))
                elif kind < 0.60:
                    tm_ctl = ctl(1, 0, rng.randrange(32))
                else:
                    tm_ctl = ctl(0, 1, rng.randrange(32))
            else:
                if rng.random() < 0.35:
                    tm_ctl = ctl(0, 0, rng.randrange(32))
                elif rng.random() < 0.5:
                    tm_ctl = ctl(1, 0, rng.randrange(32))
                else:
                    tm_ctl = ctl(0, 1, rng.randrange(32))
            en_probability = (0.60 if segment == 0 else
                              0.95 if segment == 1 else
                              0.80 if segment == 2 else
                              0.30 if segment == 3 else 0.95)
            en = int(rng.random() < en_probability)
        addr_a = rng.getrandbits(20)
        addr_s = rng.getrandbits(20)
        data = rng.getrandbits(32)
        if rst_n:
            if 'tm_ctl' not in locals():
                tm_ctl = ctl(0, 0, rng.randrange(32))
        else:
            tm_ctl = ctl(rng.randrange(2), rng.randrange(2), rng.randrange(32))
        builder.add(rst_n=rst_n, step=step, iss=iss, tm_ctl=tm_ctl,
                    en=en, quiesce=q, ack=ack, addr_a=addr_a,
                    addr_s=addr_s, data=data, label=f"random_{seed}")
        if q_resetting or soft_reset:
            q_beats += 1
            q_resetting = True
            if soft_reset:
                q_reset_target = rng.choice((4, 6))
                q_linger = rng.choice((0, 2, 3))
            if q_beats >= q_reset_target:
                q_resetting = False
                q_beats = 0
                if q_linger == 0:
                    q_active = False
        elif q_active and q_linger:
            q_linger -= 1
            if q_linger == 0:
                q_active = False
            after_soft_reset = True
        if direct_reset:
            after_soft_reset = False
            if force_reset_ack:
                reset_at_ack = True
        elif after_soft_reset and rst_n and not q_active and not q:
            after_soft_reset = False
    return builder.finish()
