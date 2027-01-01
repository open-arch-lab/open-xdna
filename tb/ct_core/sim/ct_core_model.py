"""Pin-level scoreboard and configuration model of the integrated core."""

from ct_core_ports import cache_ports
from ct_core_program import LC, LE, LR, LS, SP, Program, bits
from ct_mov_model import CR_FIELDS, SR_FIELDS
from ct_core_isa import pack
from ct_core_vector import Partial, cut, mask, output, unknown

CONTROL = 0x32000
STATUS = 0x32004
PBUS = 0x32038
PM_BASE = 0x20000
PM_ZERO = 0x36070
CASC = 0x36060
EVENT = ("instr", "iev", "pm_oor")
IEV = ("rel", "acq", "cput", "cget", "sput", "sget", "store", "load", "vec", "ret", "call")


def instruction_event(value):
    return value["instr"] or value["pm_oor"] or any(value["iev"].values())
STALL_EVENT = ("stall_mem", "stall_lock", "stall_strm", "stall_casc")
DM_IDLE = dict(req=0, we=None, wide=None, addr=None, wmask=None, tag=None,
               wdata=None, commit=0, ctag=None)


class Model:
    FOLLOWS = True

    def __init__(self, ports):
        self.ports = ports
        cache_ports(ports)
        self.defaults = {name: ports.zero(item) for name, item in ports.outputs.items()}
        self.defaults.update(dm_req_o=[DM_IDLE] * 12,
                             lk_req_o=[dict(req=0, id=None, op=None, val=None, tag=None)] * 4,
                             ms_o=dict(tvalid=0, tlast=None, tdata=None),
                             casc_s_data_o=None, casc_e_data_o=None,
                             bus_we_o=None, bus_addr_o=None, bus_wdata_o=None)
        self.defined = False
        self.pm = {}
        self.program = Program(self.pm)
        ports.core_profile = self.program.profile
        self.t = 0
        self.width = ports.width(ports.element(ports.outputs["dm_req_o"]))
        self.pack_expected = ports.expected
        self.idle_packed = {name: ports.expected(ports.outputs[name], self.defaults[name])
                            for name in ("lk_req_o", "ms_o", "cfg_rdata_o")}
        self.idle_dm = None
        ports.expected = self.expected

    def expected(self, item, value):
        """Mask the unselected words of each write beat."""
        name = item["name"]
        if name in self.idle_packed and value == self.defaults[name]:
            return self.idle_packed[name]
        if item is not self.ports.outputs["dm_req_o"] or value is None:
            return self.pack_expected(item, value)
        if value is self.defaults["dm_req_o"] and self.idle_dm is not None:
            return self.idle_dm
        element = self.ports.element(item)
        word = mask = 0
        for port, request in enumerate(value):
            data, known = self.ports.pack(element, request)
            if request.get("wdata") is not None:
                for lane in range(8):
                    if not request.get("wmask", 0) & (1 << lane):
                        known &= ~(0xffffffff << (7 + 32 * lane))
            word |= data << (port * self.width)
            mask |= known << (port * self.width)
        if value is self.defaults["dm_req_o"]:
            self.idle_dm = word, mask
        return word, mask

    def tile_reset(self):
        self.defined = True
        self.enable = 0
        self.reset = 1
        self.pbus = 0
        self.cascade = 0
        self.post_reset = True
        self.phase = "reset"
        self.reset_age = 0
        self.started = False
        self.active = False
        self.halt = None
        self.pending_cfg = None
        self.pm_write_applied = False
        self.zero_cursor = None
        self.last_dm = {}
        self.retries = set()
        self.reads = {}
        self.program.reset()
        self.start_time = 0
        self.stalls = 0
        self.pause = 0
        self.held_bus = False
        self.held_lock = False
        self.lock_gap = False
        self.lock_halt_at = 0
        self.ss_history = (0, 0)
        self.cascade_read = False
        self.program.cascade_words.clear()
        self.stall_known = {}
        self.quiesce_age = 0
        self.last_cntr = 0
        self.last_marker = None

    def config(self, inputs, actual):
        if self.pending_cfg is None:
            return 0, [0, 0, 0]
        port, addr, write, data, due, limit = self.pending_cfg
        seen = bool(actual["cfg_ack_o"] & (1 << port))
        ack = 0 if self.t < due else 1 if self.t >= limit else int(seen) if seen else None
        readback = [0, 0, 0]
        if not write and seen and self.t >= due:
            readback[port] = output(data, 32)
        if ack is None:
            # The other two targets cannot acknowledge a transaction.
            ack = 0 if actual["cfg_ack_o"] & ~(1 << port) else None
        elif ack:
            ack = 1 << port
        return ack, readback

    def accept_cfg(self, inputs, clearing):
        port = inputs["cfg_req_i"].bit_length() - 1
        addr, data = inputs["cfg_addr_i"], inputs["cfg_wdata_i"]
        write = inputs["cfg_we_i"]
        if port == 0 and write and self.started and self.halt is None:
            if addr == PM_ZERO:
                assert not data & 1, "CCORE_ENV_PROG: PM clear while active"
            else:
                self.program.modified.add(addr - PM_BASE)
                assert addr - PM_BASE not in self.program.code, "CCORE_ENV_PROG: active code modified"
        due = limit = self.t
        if port == 0 and addr != PM_ZERO:
            due = self.t + 1
            if clearing is not None:
                due += 1024 - clearing
            limit = due + (16 if self.started and self.halt is None else 0)
        if not write:
            if port == 0:
                if addr == PM_ZERO:
                    data = int(clearing is not None)
                else:
                    data = 0 if clearing is not None else self.pm.get(addr - PM_BASE)
            elif port == 1:
                data = self.control_read(addr)
            else:
                data = self.cascade
        self.pending_cfg = port, addr, write, data, due, limit
        self.pm_write_applied = port == 0 and addr != PM_ZERO and clearing is None and not self.started
        if self.pm_write_applied or port != 0 or addr == PM_ZERO and clearing is None:
            self.write_cfg()

    def control_read(self, address):
        if address == CONTROL:
            return self.enable | self.reset << 1
        if address == PBUS:
            return self.pbus
        if address == STATUS:
            if self.phase == "reset":
                return 2
            if self.halt:
                return int(self.halt == "done") << 20 | int(self.halt == "error") << 19
            return None
        regs = self.program
        if self.started and not self.halt:
            return None
        if address == 0x31180:
            def status(read):
                return pack("ct_sr_t", {name: read(regs.reg(288 + i))
                                        for i, name in enumerate(SR_FIELDS) if i != 7}
                            | {"ss0_ok": read(regs.reg(295)) >> 1, "ss0_last": read(regs.reg(295)) & 1})
            return Partial(status(int), status(unknown))
        if address == 0x31170:
            def controls(read):
                return pack("ct_cr_t", {name: read(regs.reg(256 + i)) for i, name in enumerate(CR_FIELDS)})
            return Partial(controls(int), controls(unknown))
        return {0x31100: regs.last_pc, 0x31120: regs.reg(SP), 0x31130: regs.reg(LR),
                0x31140: regs.reg(LS), 0x31150: regs.reg(LE), 0x31160: regs.reg(LC)}.get(address, 0)

    def write_cfg(self):
        port, addr, write, data, _, _ = self.pending_cfg
        if not write:
            return
        if port == 0:
            if addr == PM_ZERO:
                if data & 1 and self.zero_cursor is None:
                    self.zero_cursor = 0
            else:
                self.pm[addr - PM_BASE] = data
        elif port == 1:
            if addr == CONTROL:
                self.enable, self.reset = data & 1, bits(data, 1, 1)
            elif addr == PBUS:
                self.pbus = data & 1
        else:
            self.cascade = data & 3

    def dm_heads(self, inputs, actual):
        """Find request candidates using the spec's batch and physical bank order."""
        completed = {op.port: op for port, op in self.last_dm.items()
                     if inputs["dm_rsp_i"][port]["gnt"] and actual["dm_req_o"][port]["commit"]}
        batches = [[op for op in batch if not op.complete and completed.get(op.port) is not op]
                   for batch in self.program.batches]
        heads = [batch for batch in batches if batch]
        if not heads:
            return {}
        batch = heads[0]
        result = {}
        for i, op in enumerate(batch):
            if op.port not in result and not any(
                    op.overlaps(older) or op.channel == older.channel for older in batch[:i]):
                result[op.port] = op
        return result

    def match_outputs(self, inputs, actual, out):
        p = self.program
        effects = p.effects
        may_start = self.phase == "run" or self.phase == "quiesce" and not self.quiesce_age
        lock, ss, ms, cput, bus = (effects[name][0] if effects[name] else None
                                   for name in ("lock", "ss", "ms", "cput", "bus"))
        if lock is not None and not self.lock_gap:
            fields = lock.fields
            direction = fields["direction"]
            pending_store = fields["op"] == 0 and any(not st.complete and st.seq <= lock.seq for st in p.stores)
            request = int((may_start and not pending_store or self.held_lock and may_start)
                          and bool(actual["lk_req_o"][direction]["req"]))
            if self.held_lock and may_start:
                request = 1
            if request:
                out["lk_req_o"] = list(out["lk_req_o"])
                out["lk_req_o"][direction] = {k: v for k, v in fields.items() if k != "direction"} | {"req": 1}
        if ss is not None and may_start:
            out["ss_ready_o"] = 1 if ss.offered and not ss.fields["nb"] else (
                None if not actual["ss_ready_o"] else 1)
        if ms is not None and ms.fields["nb"] and instruction_event(actual["cevt_o"]) and p.events:
            seq, event = p.events[0]
            if seq == ms.seq and event["iev"] & 16:
                ms = effects["ms"][1] if len(effects["ms"]) > 1 else None
        if ms is not None:
            nb = ms.fields["nb"]
            if (may_start or ms.offered) and (not nb or inputs["ms_ready_i"]):
                valid = 1 if ms.offered else 1 if actual["ms_o"]["tvalid"] else None
                out["ms_o"] = dict(tvalid=valid, tdata=ms.fields["tdata"] if actual["ms_o"]["tvalid"] else None,
                                   tlast=ms.fields["tlast"] if actual["ms_o"]["tvalid"] else None)
        selected = "w" if self.cascade & 1 else "n"
        if self.cascade_read or p.has_cascade_read:
            out[f"casc_{selected}_ready_o"] = None
        else:
            out[f"casc_{selected}_ready_o"] = int(len(p.cascade_words) < 2)
        if cput is not None and (may_start or cput.offered):
            direction = "e" if self.cascade & 2 else "s"
            valid = int(cput.offered or actual[f"casc_{direction}_valid_o"])
            out[f"casc_{direction}_valid_o"] = valid if valid else None
            out[f"casc_{direction}_data_o"] = cput.fields["data"] if valid else None
        if bus is not None and (self.held_bus or may_start and self.pbus):
            if self.held_bus or actual["bus_req_o"]:
                out.update({f"bus_{name}_o": value for name, value in bus.fields.items()})
                out["bus_req_o"] = 1
            else:
                out["bus_req_o"] = None

    def comb(self, inputs, actual):
        if not self.defined:
            return {}
        if self.post_reset:
            return self.defaults
        ack, readback = self.config(inputs, actual)
        result = self.defaults | {
            "cfg_ack_o": ack, "cfg_rdata_o": readback,
            "core_enable_o": self.enable,
            "casc_n_ready_o": int(not self.cascade & 1),
            "casc_w_ready_o": int(bool(self.cascade & 1)),
            "casc_s_data_o": None, "casc_e_data_o": None,
            "bus_we_o": None, "bus_addr_o": None, "bus_wdata_o": None,
            "ms_o": dict(tvalid=0, tlast=None, tdata=None),
        }
        is_running = self.started and self.halt is None and self.phase == "run"
        ready_to_halt = self.t >= self.lock_halt_at and self.program.finished and not (
            self.program.batches or self.reads or self.program.events or self.program.dm_events
            or self.program.lock_events or any(self.program.effects.values()))
        age = self.t - self.start_time
        finish = self.program.seq + 11
        earliest = finish + 1
        latest = (finish + 7 + self.program.branch_gaps + self.program.zol_gaps
                  + self.stalls * (3 if self.ports.params["FQ_DEPTH"] == 2 else 2) + self.pause)
        if self.last_marker and not self.pause and not self.stalls and not self.program.zol_gaps:
            when, seq, _ = self.last_marker
            # E1 retirement is visible one clock after the successor issues.
            # The final packet therefore leaves 11 clocks from its event to halt.
            remaining = self.program.seq - seq + 10
            if self.program.error and remaining > 11:
                remaining += 1
            exact = when + remaining - self.start_time
            earliest = max(earliest, exact)
            if not self.program.branch_gaps:
                latest = max(exact, self.lock_halt_at - self.start_time)
        for signal, cause in (("core_done_o", "done"), ("core_error_halt_o", "error")):
            if self.halt:
                result[signal] = int(self.halt == cause)
            elif not is_running or not ready_to_halt or age < earliest:
                result[signal] = 0
            elif self.program.error == (cause == "error"):
                result[signal] = 1 if age >= latest and self.enable else None
        event = {key: 0 for key in EVENT}
        event_seq = None
        if self.program.events and instruction_event(actual["cevt_o"]) and not actual["core_stall_o"]:
            if self.last_marker is not None:
                when, number, stalls = self.last_marker
                assert self.t - when >= self.program.events[0][0] - number + self.stalls - stalls, (
                    "CCORE_CYCLES: E1 events closer than their packet distance")
            event_seq, event = self.program.events[0]
        event = event | {"iev": {name: bits(event["iev"], i, 1) for i, name in enumerate(IEV)}}
        result["cevt_o"] = (event | {key: self.stall_known.get(key) if self.active else 0 for key in STALL_EVENT}
                            | {"active": int(self.active), "disabled": int(not self.active)})
        result["core_stall_o"] = (1 if self.active and (any(self.stall_known.values())
                                                        or any(actual["cevt_o"][key] for key in STALL_EVENT))
                                  else None if self.active else 0)
        if self.program.dm_events and self.program.dm_events[0][0] == event_seq:
            _, result["evt_oor_o"], result["evt_unavail_o"] = self.program.dm_events[0]
        if self.program.lock_events and self.program.lock_events[0] == event_seq:
            result["evt_lock_unavail_o"] = 1
        if not self.last_dm and not any(req["req"] for req in actual["dm_req_o"]):
            self.match_outputs(inputs, actual, result)
            return result
        heads = self.dm_heads(inputs, actual)
        requests = []
        for port, observed in enumerate(actual["dm_req_o"]):
            op = heads.get(port)
            previous = self.last_dm.get(port)
            req = DM_IDLE | {"commit": None if previous is not None else 0}
            if previous is not None:
                req["ctag"] = previous.tag
                if port in self.retries or previous.lane >= 2:
                    req["commit"] = 1
                if (not inputs["dm_rsp_i"][port]["gnt"] and observed["commit"]
                        and (self.phase == "run" or self.phase == "quiesce" and not self.quiesce_age)):
                    req["req"] = 1
            if observed["req"] and (self.phase == "run" or
                                      self.phase == "quiesce" and self.quiesce_age == 0):
                assert op is not None, (f"LSU_ORDER unexpected port {port}, tag {observed['tag']}, "
                                        f"addr {observed['addr']:#x}, position {self.program.position}, "
                                        f"heads {[(h.port, h.tag) for h in heads.values()]}")
                req.update(op.request())
            requests.append(req)
        result["dm_req_o"] = requests
        self.match_outputs(inputs, actual, result)
        return result

    def step_effects(self, inputs, outputs, event_seq, event):
        p = self.program
        q = p.effects
        selected = "w" if self.cascade & 1 else "n"
        if inputs[f"casc_{selected}_valid_i"] and outputs[f"casc_{selected}_ready_o"]:
            assert len(p.cascade_words) < 2, "CASC_RX_PUSH overflow"
            p.cascade_words.append(inputs[f"casc_{selected}_data_i"])
        self.cascade_read |= p.has_cascade_read
        if p.lock_events and p.lock_events[0] == event_seq:
            p.lock_events.popleft()
        self.lock_gap = False
        if q["lock"]:
            lock = q["lock"][0]
            d = lock.fields["direction"]
            if inputs["lk_gnt_i"] & (1 << d):
                q["lock"].popleft()
                self.lock_gap = True
                # The grant cycle still has a request. LKQ_IDLE is earliest
                # two cycles after the grant, and CTRL_HALT registers it.
                self.lock_halt_at = self.t + 2
            self.held_lock = bool(outputs["lk_req_o"][d]["req"] and not self.lock_gap)
        if q["ss"] and outputs["ss_ready_o"]:
            op = q["ss"][0]
            ss = inputs["ss_i"]
            if ss["tvalid"]:
                self.ss_history = ss["tdata"], ss["tlast"]
            if ss["tvalid"] or op.fields["nb"]:
                op.result, op.fields["last"] = self.ss_history
                op.fields["ok"] = ss["tvalid"]
                q["ss"].popleft()
            else:
                op.offered = True
        if q["ms"] and event["iev"] & 16 and q["ms"][0].seq == event_seq and q["ms"][0].fields["nb"]:
            q["ms"].popleft().result = 0
        if q["ms"] and outputs["ms_o"]["tvalid"]:
            if inputs["ms_ready_i"]:
                q["ms"].popleft().result = 1
            else:
                q["ms"][0].offered = True
        if q["cput"]:
            d = "e" if self.cascade & 2 else "s"
            if outputs[f"casc_{d}_valid_o"]:
                if inputs[f"casc_{d}_ready_i"]:
                    q["cput"].popleft()
                else:
                    q["cput"][0].offered = True
        if q["bus"] and outputs["bus_req_o"]:
            self.held_bus = not inputs["bus_ack_i"]
            if not self.held_bus:
                q["bus"].popleft().result = inputs["bus_rdata_i"]
        while p.stores and p.stores[0].complete:
            p.stores.popleft()

    def step(self, inputs, actual):
        self.t += 1
        if not inputs["rst_n"]:
            self.tile_reset()
            return
        if not self.defined:
            return
        self.post_reset = False
        if actual["core_done_o"] or actual["core_error_halt_o"]:
            self.halt = "error" if self.program.error else "done"
        self.active = self.started and self.enable and self.phase == "run" and self.halt is None
        self.stall_known = {}
        if actual["ms_o"]["tvalid"] and not inputs["ms_ready_i"]:
            self.stall_known["stall_strm"] = 1
        if any(actual[f"casc_{d}_valid_o"] and not inputs[f"casc_{d}_ready_i"] for d in ("s", "e")):
            self.stall_known["stall_casc"] = 1
        if actual["core_stall_o"]:
            self.stalls += 1
        if self.started and not self.enable:
            self.pause += 1
        if self.phase == "reset":
            self.reset_age += 1
            if not self.reset and self.reset_age >= 4:
                self.phase = "run"
        elif self.phase == "run":
            if self.reset:
                self.phase = "quiesce"
                self.quiesce_age = 0
            elif self.enable and not self.started:
                self.started = True
                self.start_time = self.t
        else:
            self.quiesce_age += 1
            if self.quiesce_age >= 2 and not (self.last_dm or self.reads or self.held_bus
                                               or any(queue and queue[0].offered
                                                      for name in ("ms", "cput")
                                                      if (queue := self.program.effects[name]) is not None)):
                self.phase = "reset"
                self.reset_age = 0
                self.started = False
                self.halt = None
                self.held_lock = self.lock_gap = False
                self.stalls = self.pause = 0
                self.last_marker = None
                self.program.reset()
        clearing = self.zero_cursor
        if clearing is not None:
            for word in range(4):
                self.pm[16 * self.zero_cursor + 4 * word] = 0
            self.zero_cursor += 1
            if self.zero_cursor == 1024:
                self.zero_cursor = None
        if self.pending_cfg is not None:
            if actual["cfg_ack_o"]:
                if self.pending_cfg[0] == 0 and self.pending_cfg[1] != PM_ZERO and not self.pm_write_applied:
                    self.write_cfg()
                self.pending_cfg = None
        elif inputs["cfg_req_i"]:
            self.accept_cfg(inputs, clearing)
        heads = self.dm_heads(inputs, actual)
        next_dm = {port: heads[port] for port, req in enumerate(actual["dm_req_o"])
                   if req["req"] and port in heads}
        for port, rsp in enumerate(inputs["dm_rsp_i"]):
            if rsp["rvalid"] and port in self.reads:
                read = self.reads.pop(port)
                read.result = Partial(rsp["rdata"], read.undefined)
            op = self.last_dm.get(port)
            if op is not None and rsp["gnt"] and actual["dm_req_o"][port]["commit"]:
                pending = next((lock for lock in self.program.effects["lock"]
                                if lock.fields["op"] and op.seq - lock.seq >= 4), None)
                assert pending is None, (
                    f"CCORE_LOCK_MEM: packet {op.seq} commits on DM port {port} at cycle "
                    f"{self.t} before acquire in packet {pending.seq} completes")
                op.complete = True
                # Keep the defined bits independent of the concrete input data.
                row = (op.address | 0x40000) & ~31
                shadow = self.ports.memory_unknown
                if not op.write:
                    op.undefined = shadow.get(row, 0)
                    self.reads[port] = op
                else:
                    req = op.request()
                    enable = sum(0xffffffff << (32 * lane) for lane in range(8) if req["wmask"] >> lane & 1)
                    data = req["wdata"]
                    known = data[1] if isinstance(data, tuple) else mask(256) if data is not None else 0
                    self.program.data_bits.store(enable, known)
                    shadow[row] = (shadow.get(row, 0) & ~enable) | (enable & ~known)
        self.retries = {port for port, op in next_dm.items()
                        if self.last_dm.get(port) is op and actual["dm_req_o"][port]["commit"]}
        self.last_dm = next_dm
        p = self.program
        while p.batches and all(op.complete for op in p.batches[0]):
            p.batches.popleft()
        event_seq, event = None, {"iev": 0}
        if p.events and instruction_event(actual["cevt_o"]):
            event_seq, event = p.events.popleft()
            self.last_marker = self.t - 1, event_seq, self.stalls
            p.timestamp(event_seq, self.last_cntr)
        self.step_effects(inputs, actual, event_seq, event)
        if p.dm_events and p.dm_events[0][0] == event_seq:
            p.dm_events.popleft()
        self.last_cntr = inputs["cntr_i"]
        if self.started and self.phase == "run" and self.enable:
            oldest = min((op.seq for batch in p.batches for op in batch if not op.complete),
                         default=p.position)
            p.advance(inputs, lambda tick: tick >= oldest + 15)
