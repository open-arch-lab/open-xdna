"""Cycle-by-cycle checks of assumptions at the core pins."""

from ct_core_devices import EMPTY_RESPONSES

CFG_CASC = 0x36060


def cfg_address(port, address):
    if address & 3:
        return False
    if port == 0:
        return 0x20000 <= address < 0x24000 or address == 0x36070
    if port == 1:
        return 0x30000 <= address < 0x33000 and not 0x31500 <= address < 0x31600
    return address == CFG_CASC


class Environment:
    def __init__(self, ports):
        self.previous = None
        self.outputs = None
        self.reset_cycles = 0
        self.seen_reset = False
        self.requests = [None] * 3
        self.cascade = 0
        self.reads = {}
        self.lock_answered = 0
        self.bus_seen = False
        self.bus_answered = False

    def config(self, i, o, broken):
        request = i["cfg_req_i"]
        if request.bit_count() > 1:
            broken.add("CCORE_ENV_CFG_ONE")
        if not i["rst_n"]:
            self.requests = [None] * 3
            self.cascade = 0
            return
        fields = i["cfg_addr_i"], i["cfg_we_i"], i["cfg_wdata_i"]
        for port in range(3):
            selected = bool(request & (1 << port))
            ack = bool(o["cfg_ack_o"] & (1 << port))
            if selected and not cfg_address(port, fields[0]):
                broken.add("CFG_ENV_ADDR")
            waiting = self.requests[port]
            if waiting is not None:
                if not selected or fields != waiting:
                    broken.add("CFG_ENV_HOLD")
                if ack:
                    if port == 2 and waiting[1]:
                        self.cascade = waiting[2] & 3
                    self.requests[port] = None
            elif selected and not ack:
                self.requests[port] = fields
                if port == 2 and fields[1] and (fields[2] & 3) != self.cascade:
                    old = "w" if self.cascade & 1 else "n"
                    input_changes = (self.cascade ^ fields[2]) & 1
                    if (input_changes and i[f"casc_{old}_valid_i"]
                            or o["casc_s_valid_o"] or o["casc_e_valid_o"]):
                        broken.add("CASC_ENV_DIR")

    def memory(self, i, o, broken):
        if i["dm_rsp_i"] is EMPTY_RESPONSES and not self.reads:
            return
        old = self.outputs
        due = {}
        for port, rsp in enumerate(i["dm_rsp_i"]):
            previous = old["dm_req_o"][port] if old is not None else None
            if rsp["gnt"]:
                legal = previous is not None and previous["req"] and previous["tag"] == rsp["gtag"]
                if not legal:
                    broken.add("LSU_ENV_GNT")
                elif o["dm_req_o"][port]["commit"] and not previous["we"]:
                    due[port] = previous["tag"], not i["rst_n"]
            expected = self.reads.get(port)
            if rsp["rvalid"]:
                if expected is None or expected[0] != rsp["rtag"]:
                    broken.add("LSU_ENV_RD")
            elif expected is not None and not expected[1]:
                broken.add("LSU_ENV_RD")
        self.reads = due

    def locks(self, i, broken):
        old = self.outputs
        for port in range(4):
            mask = 1 << port
            previous = old is not None and old["lk_req_o"][port]["req"]
            if not previous:
                self.lock_answered &= ~mask
            if i["lk_gnt_i"] & mask:
                if not previous or self.lock_answered & mask:
                    broken.add("LKQ_ENV_GNT")
                self.lock_answered |= mask

    def bus(self, i, o, broken):
        if i["bus_ack_i"]:
            if not o["bus_req_o"] or not self.bus_seen or self.bus_answered:
                broken.add("PBUS_ENV_ACK")
            self.bus_answered = True
        if not i["rst_n"] or not o["bus_req_o"]:
            self.bus_seen = self.bus_answered = False
        else:
            self.bus_seen = True

    def handshakes(self, i, broken):
        p, o = self.previous, self.outputs
        if p is None or not (p["rst_n"] and i["rst_n"]):
            return
        if p["ss_i"]["tvalid"] and not o["ss_ready_o"] and p["ss_i"] != i["ss_i"]:
            broken.add("HS_HOLD")
        for direction in ("n", "w"):
            valid, ready, data = (f"casc_{direction}_{name}_{suffix}"
                                  for name, suffix in (("valid", "i"), ("ready", "o"), ("data", "i")))
            if p[valid] and not o[ready] and (not i[valid] or p[data] != i[data]):
                broken.add("HS_HOLD")

    def check(self, inputs, outputs):
        i, o, p = inputs, outputs, self.previous
        broken = set()
        if self.seen_reset and p["rst_n"]:
            if any(i[name] != p[name] for name in ("nbr_i", "row_i", "col_i")):
                broken.add("CCORE_ENV_STRAP")
        for direction in range(3):
            if not i["nbr_i"] & (1 << direction):
                if (any(any(rsp.values()) for rsp in i["dm_rsp_i"][3 * direction:3 * direction + 3])
                        or i["lk_gnt_i"] & (1 << direction)
                        or i[("casc_s_ready_i", "casc_w_valid_i", "casc_n_valid_i")[direction]]):
                    broken.add("CCORE_ENV_STRAP")
        if not i["rst_n"]:
            self.seen_reset = True
            self.reset_cycles += 1
        elif self.reset_cycles:
            if self.reset_cycles < 4:
                broken.add("CCORE_ENV_RST")
            self.reset_cycles = 0
        self.config(i, o, broken)
        self.memory(i, o, broken)
        self.locks(i, broken)
        self.bus(i, o, broken)
        self.handshakes(i, broken)
        self.previous, self.outputs = i, o
        return broken


class ProgramRules:
    """Check issue restrictions in packet order, independent of elapsed cycles."""

    def __init__(self):
        self.writes = {}
        self.slots = 0
        self.loop_setup = {}
        self.locks = []
        self.streams = []
        self.last_subword = None
        self.subword_range = None

    def packet(self, seq, pc, branches, loop_end, count):
        assert not (self.slots and branches), "CCORE_ENV_PROG: transfer in delay slot"
        assert not (loop_end and (branches or self.slots)), (
            "CCORE_ENV_PROG: transfer or delay slot is a loop end")
        if loop_end:
            assert count != 0, "CCORE_ENV_PROG: zero loop count"
            for setup in self.loop_setup.values():
                assert (pc - setup) & 0xfffff >= 112, "CCORE_ENV_PROG: loop setup distance"
        self.slots = 5 if branches else max(0, self.slots - 1)
        self.writes.pop(seq - 1, None)
        self.locks = [n for n in self.locks if seq - n <= 7]
        self.streams = [(start, stop) for start, stop in self.streams if stop >= seq + 1]

    @staticmethod
    def check_packet_writes(pc, writes):
        owners = {}
        for slot, stage, register in writes:
            first = owners.setdefault((stage, register), slot)
            assert first == slot, (
                f"CCORE_ENV_PROG: packet at {pc:#x} writes {register} in E{stage} "
                f"from both {first} and {slot}")

    def write(self, seq, delay, group):
        current = self.writes.setdefault(seq + delay, set())
        assert group not in current, f"CCORE_ENV_PROG: simultaneous writes in {group}"
        current.add(group)

    def transactions(self, seq, locks, streams, accesses):
        if self.last_subword is not None:
            distance = seq - self.last_subword
            for address, width, write in accesses:
                if distance <= 6:
                    assert (address | 0x40000) // 4 != self.subword_range, (
                        "CCORE_ENV_PROG: access to a subword store's read/modify/write word")
                if write:
                    assert distance != 6 and (width >= 32 or distance > 3), (
                        "CCORE_ENV_PROG: colliding stores")
        for address, width, write in accesses:
            if write and width < 32:
                self.last_subword = seq
                self.subword_range = (address | 0x40000) // 4
        if locks:
            assert not any(start <= seq + 4 and stop >= seq + 1 for start, stop in self.streams), (
                "CCORE_ENV_PROG: lock overlaps a stream or cascade")
            self.locks.append(seq)
        for first, last in streams:
            start, stop = seq + first - 1, seq + last - 1
            assert not any(n + 1 <= stop and n + 4 >= start for n in self.locks), (
                "CCORE_ENV_PROG: stream or cascade overlaps a lock")
            self.streams.append((start, stop))
