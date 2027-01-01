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
        self.ports = ports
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
                    base = ((4 + port // 3) << 16) | ((previous["addr"] & ~1) << 4)
                    line = sum(self.ports.dm_word(base + 4 * k) << (32 * k) for k in range(8))
                    valid = (1 << 256) - 1 if previous["wide"] else (
                        ((1 << 128) - 1) << (128 * (previous["addr"] & 1)))
                    due[port] = previous["tag"], not i["rst_n"], line, valid
            expected = self.reads.get(port)
            if rsp["rvalid"]:
                if expected is None or expected[0] != rsp["rtag"] or (rsp["rdata"] ^ expected[2]) & expected[3]:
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
        self.subwords = []
        self.recent_stores = []
        self.previous_srs = None

    def packet(self, seq, pc, branches, loop_end, count, unscheduled):
        assert not (self.slots and unscheduled), "CCORE_ENV_PROG: undefined delay-slot operation"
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
            first = owners.get((stage, register))
            owners[stage, register] = slot
            assert first is None, (
                f"CCORE_ENV_PROG: packet at {pc:#x} writes {register} in E{stage} "
                f"from both {first} and {slot}")

    def write(self, seq, delay, group):
        current = self.writes.setdefault(seq + delay, set())
        assert group not in current, f"CCORE_ENV_PROG: simultaneous writes in {group}"
        current.add(group)

    def resources(self, seq, d, targets):
        """ISA 3.4.2. Count uses, including those in different packets."""
        rd, vr, t2 = d["rd_o"], d["vrd_o"], d["t2_o"]
        lda, ldb, st = d["ls_o"]
        tm = d["tm_o"]

        def use(name, stage=1):
            self.write(seq, stage - 1, name)

        used = set()
        for slot, stage, reg in targets:
            group = None
            if reg.startswith(("x", "cm")) and slot != "ldb":
                if slot == "vec":
                    group = "acc V"
                elif reg.startswith("cm"):
                    group = "acc M"
                else:
                    group = {"lda": "vec A", "st": "vec A", "mv": "vec M", "ldb": "vec B"}[slot]
            elif slot in ("mv", "lng", "lda") and reg.startswith(("p", "m", "dn", "dj", "dc")):
                if stage > 1 or slot != "lda" or d["mova_o"]["valid"]:
                    group = reg.rstrip("0123456789")
            if group and (slot, group) not in used:
                use(group, stage)
                used.add((slot, group))
        if t2["mv_v"] and any(slot == "mv" and not reg.startswith(("x", "cm"))
                              for slot, stage, reg in targets):
            use("M", 2)
        if t2["lda_v"] and any(slot == "lda" and stage == 9 for slot, stage, reg in targets):
            use("UPS", 7)
        if t2["mv_v"] and any(slot == "mv" and stage == 3 for slot, stage, reg in targets):
            use("UPS")
        if t2["mv_v"] and any(slot == "mv" and stage == 4 for slot, stage, reg in targets):
            use("SRS")
        if st["op"] == 10 or any(slot == "st" and stage == 4 for slot, stage, reg in targets):
            use("SRS")
        assert not (ldb["op"] == 12 and (lda["op"] or tm["ld"])), "CCORE_ENV_PROG: 4x and A memory"
        assert not (tm["ld"] and tm["st"]), "CCORE_ENV_PROG: simultaneous TM"
        if st["op"] == 10:
            self.previous_srs = seq
        elif st["op"] or tm["st"]:
            assert self.previous_srs != seq - 2, "CCORE_ENV_PROG: E7 and E5 store collision"
        if rd["vc"] is not None:
            use("R_RV")
        if rd["sb"] is not None:
            use("R_RV", 7)
        if rd["st"] and rd["st"]["cls"] == 0:
            use("R_RV")
        for source in (rd["st"], rd["mv"]):
            if source and 1 <= source["cls"] <= 5:
                use("P_RM")
        if rd["bp"] is not None or rd["cm"] is not None:
            use("P_RM")
        if vr["r4_en"]:
            use("W_RS")
        if vr["ru_en"]:
            use("W_RS", 7)
        if vr["rs_en"]:
            use("W_RS" if vr["rs"]["file"] == 0 else "CM_RM")
        if (vr["mva"] and vr["mva"]["file"] == 2
                or d["vmov_o"]["valid"] and d["vmov_o"]["src"]["file"] == 2):
            use("CM_RM")
        if vr["ac2"] is not None:
            use("CM_RM", 3)

    def transactions(self, seq, locks, streams, accesses, conversion):
        self.subwords = [(n, addr) for n, addr in self.subwords if seq - n <= 6]
        self.recent_stores = [(n, addr, end) for n, addr, end in self.recent_stores if seq - n <= 2]
        for address, width, write, stage in accesses:
            if write and width < 32:
                word = (address | 0x40000) // 4
                assert not any(start <= word < stop for _, start, stop in self.recent_stores), (
                    "CCORE_ENV_PROG: subword overlaps conversion store")
                self.subwords.append((seq, word))
        for address, width, write, stage in accesses:
            start = ((address | 0x40000) & -(width // 8)) // 4
            stop = start + max(1, width // 32)
            if write and conversion and stage != 11:
                self.recent_stores.append((seq, start, stop))
            for n, word in self.subwords:
                distance = seq - n
                if distance == 0 and write and width < 32:
                    continue
                assert conversion and stage == 7 and distance > 4 or not start <= word < stop, "CCORE_ENV_PROG: subword read/modify/write overlap"
                if write:
                    assert (distance + stage != 11 and (stage != 11 or distance > 3)), (
                        "CCORE_ENV_PROG: colliding stores")
        if locks:
            assert not any(start <= seq + 4 and stop >= seq + 1 for start, stop in self.streams), (
                "CCORE_ENV_PROG: lock overlaps a stream or cascade")
            self.locks.append(seq)
        for first, last in streams:
            start, stop = seq + first - 1, seq + last - 1
            assert not any(n + 1 <= stop and n + 4 >= start for n in self.locks), (
                "CCORE_ENV_PROG: stream or cascade overlaps a lock")
            self.streams.append((start, stop))
