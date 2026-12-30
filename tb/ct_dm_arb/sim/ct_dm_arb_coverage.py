"""Functional coverage reconstructed from pin traffic at the grant and access beats."""

from collections import defaultdict
from dataclasses import dataclass

from ct_dm_arb_env import CONTROL, cfg_pins


@dataclass(frozen=True)
class Request:
    owner: int
    addr: int
    we: int
    wide: int = 0
    tag: int = 0

    @property
    def home(self):
        return 2 * (self.addr >> 10) + (self.addr & 1)

    @property
    def banks(self):
        return (self.home, self.home ^ 1) if self.wide else (self.home,)

    @property
    def row(self):
        return (self.addr >> 1) & 511

    def committed(self, values):
        if self.owner >= 12:
            return True
        pin = values["core_req_i"][self.owner]
        return pin["commit"] and pin["ctag"] == self.tag


def requests(values):
    return [Request(i, req["addr"], req["we"], req.get("wide", 0), req.get("tag", 0))
            for i, req in enumerate(values["core_req_i"] + values["dma_req_i"]) if req["req"]]


def granted(req, out, following):
    if req.owner < 12:
        response = following["core_rsp_o"][req.owner]
        return response["gnt"] and response["gtag"] == req.tag
    return out["dma_rsp_o"][req.owner - 12]["gnt"]


def accessed(req, out):
    return all(out["sram_ce_o"] & (1 << k) and out["sram_addr_o"][k] == req.row and
               bool(out["sram_we_o"] & (1 << k)) == req.we for k in req.banks)


def returned(req, out, values):
    if req.owner < 12:
        response = out["core_rsp_o"][req.owner]
        if not response["rvalid"] or response["rtag"] != req.tag:
            return False
        return all((response["rdata"] >> (128 * (k & 1))) & ((1 << 128) - 1) ==
                   values["sram_rdata_i"][k] for k in req.banks)
    response = out["dma_rsp_o"][req.owner - 12]
    return response["rvalid"] and response["rdata"] == values["sram_rdata_i"][req.home]


def config_access(cycles, pos, cfg):
    if pos + 1 >= len(cycles):
        return False
    out = cycles[pos + 1]["out"]
    current_out = cycles[pos]["out"]
    if not cycles[pos + 1]["in"]["rst_n"] or any(
        granted(req, current_out, out) and cfg.banks[0] in req.banks
        for req in requests(cycles[pos]["in"])
    ):
        return False
    return accessed(cfg, out) and (not cfg.we or
                                  out["sram_wmask_o"][cfg.home] ==
                                  1 << ((cycles[pos]["in"]["cfg_addr_i"] >> 2) & 3))


class Sampler:
    def __init__(self, cycles, hit, rows, limit):
        self.x = [c["in"] for c in cycles]
        self.y = [c["out"] for c in cycles]
        self.n = len(cycles)
        self.cycles = cycles
        self.hit = hit
        self.rows = rows
        self.limit = limit
        self.start = None
        self.clear_start = None
        self.cleared = False
        self.zero_writes = set()
        self.zero_reads = set()
        self.zero_busy = True
        self.writes = defaultdict(set)
        self.powerup_words = set()
        self.reads_last = {}
        self.access_last = {}
        self.dma_last = [[], [], [], []]
        self.last_ack = None
        self.previous = []
        self.replaced_last = set()
        self.previous_granted = []
        self.previous_first = [None] * 4
        self.positions = [0] * 4
        self.pos_reason = [None] * 4
        self.run = [0] * 16
        self.stable = [0] * 4
        self.continuous = [None] * 4
        self.wide_pairs = {}
        self.cfg_wait = 0
        self.cfg_grant = None
        self.last_forced = None
        self.wrote_reserved = False
        self.aborted = None
        self.read_erased = False
        self.interrupted = None

    def check_cfg(self, t, x, y, zero_age):
        pins = cfg_pins(x)
        active, we, addr, data = pins
        if self.interrupted is not None and t == self.interrupted + 1 and not y["cfg_ack_o"]:
            self.hit("CFG_ACK_3")
        if x["rst_n"] and active:
            for boundary, suffix in ((0, "DATA_FIRST"), (0xFFFC, "DATA_LAST")):
                if addr == boundary:
                    self.hit(f"CFG_ENV_ADDR_1_{suffix}")
        if x["rst_n"] and active and self.start is None and not y["cfg_ack_o"]:
            if self.last_ack and self.last_ack[0] == t - 1:
                self.hit("CFG_ONCE_1_NEXT")
                if self.last_ack[1] == pins:
                    self.hit("CFG_ONCE_1_IDENTICAL")
            self.start = t, pins
            self.cfg_wait = 0
            self.cfg_grant = None
            if addr == CONTROL and we and data & 1:
                if zero_age:
                    self.hit("DMARB_ZERO_4")
                else:
                    self.clear_start = t
                    self.zero_writes.clear()
                    self.zero_reads.clear()
                    self.zero_busy = True
        if self.start is None:
            if self.last_ack and self.last_ack[0] == t - 3 and all(
                not self.x[s]["cfg_req_i"] and self.x[s]["rst_n"] for s in range(t - 2, t + 1)
            ):
                self.hit("CFG_ONCE_3")
            return None

        start, saved = self.start
        _, write, addr, data = saved
        if t > start and x["rst_n"] and pins == saved:
            self.hit("CFG_ENV_HOLD_1_ACK" if y["cfg_ack_o"] else "CFG_ENV_HOLD_1_WAIT")
        if not x["rst_n"]:
            if y["cfg_ack_o"] and not active:
                self.hit("CFG_ENV_HOLD_2")
            if not y["cfg_ack_o"]:
                self.interrupted = t
                offered_idle_slot = addr != CONTROL and start == t - 1 and not zero_age and \
                    not requests(self.x[t - 1]) and y["sram_ce_o"] == 0
                if offered_idle_slot or self.cfg_grant == t - 1:
                    self.hit("DMARB_RST_1_CFG_GRANT")
                elif self.cfg_grant == t - 2:
                    self.hit("DMARB_RST_1_CFG_ACCESS")
                elif self.cfg_grant is None and zero_age:
                    self.hit("DMARB_RST_2_WAIT")
        if y["cfg_ack_o"]:
            if write and y["cfg_rdata_o"] == 0:
                self.hit("CFG_RDATA_2")
            if not write and y["cfg_rdata_o"]:
                self.hit("CFG_RDATA_1")
            if not x["rst_n"] and not write:
                self.hit("CFG_RDATA_3")
            if addr == CONTROL:
                if t == start + 1:
                    self.hit("CFG_ACK_1")
                    self.check_last_clear_ack(t, start, saved)
                    if (not write and not zero_age and not requests(self.x[start])
                            and not self.y[start]["sram_ce_o"] and not y["sram_ce_o"]
                            and x["rst_n"] and pins == saved and y["cfg_rdata_o"] == 0):
                        self.hit("CFG_ENV_ADDR_1_CONTROL_FIRST")
                        self.hit("CFG_ENV_ADDR_1_CONTROL_LAST")
                if not write:
                    during = self.clear_start is not None and 1 <= start - self.clear_start <= self.rows + 1
                    if y["cfg_rdata_o"] == int(during):
                        suffix = "DURING" if during else "AFTER" if self.cleared else "BEFORE"
                        self.hit(f"DMARB_CFG_REG_1_{suffix}")
                    if self.wrote_reserved and y["cfg_rdata_o"] & ~1 == 0:
                        self.hit("CFG_RAZ_WI_2")
                elif not data & 1:
                    self.hit("DMARB_CFG_REG_2")
                if write and data == 0xFFFFFFFF:
                    self.wrote_reserved = True
            else:
                if self.cfg_grant is not None and t == self.cfg_grant + 3:
                    self.hit("CFG_ACK_2")
                    bank, word = (addr >> 13 & 6) | (addr >> 4 & 1), (addr >> 2) & 3
                    if (not write and self.cfg_grant > start and self.cfg_wait
                            and all(not self.y[s]["cfg_ack_o"] for s in range(start, t))
                            and any(req.owner >= 12 and bank in req.banks
                                    and granted(req, self.y[s], self.y[s + 1])
                                    for s in range(start, self.cfg_grant) for req in requests(self.x[s]))
                            and y["cfg_rdata_o"] == (self.x[t - 1]["sram_rdata_i"][bank] >> (32 * word)) & 0xFFFFFFFF):
                        self.hit("CFG_ACK_2_CONTENTION")
                    op = "WRITE" if write else "READ"
                    self.hit(f"DMARB_CFG_1_{(addr >> 2) & 3}_{op}")
                    self.hit(f"DMARB_CFG_3_{op}")
                    if addr in (0, 0xFFFC):
                        self.hit(f"DMARB_CFG_2_{'FIRST' if addr == 0 else 'LAST'}")
                    if not x["rst_n"]:
                        self.hit("DMARB_RST_1_CFG_RETURN")
                    if t == start + self.limit + 3 and all(
                        len(requests(self.x[s])) == 16 for s in range(start, t + 1)
                    ):
                        self.hit("DMARB_CFG_BOUND_1")
            self.last_ack = t, saved
        if y["cfg_ack_o"] or not x["rst_n"]:
            self.start = None
            return None
        if addr == CONTROL or self.cfg_grant is not None:
            return None
        return Request(16, addr >> 4, write)

    def check_last_clear_ack(self, t, start, saved):
        if self.clear_start is None or start != self.clear_start + self.rows + 1:
            return
        if len(self.zero_writes) != self.rows or not self.x[t]["rst_n"] or cfg_pins(self.x[t]) != saved:
            return
        out = self.y[t]
        if out["sram_ce_o"]:
            return
        _, write, _, data = saved
        if not write:
            if out["cfg_rdata_o"] == 1:
                self.hit("DMARB_CFG_REG_1_LAST_ROW_READ")
            return

        if not data & 1 or out["cfg_rdata_o"] != 0 or t + 3 >= self.n:
            return
        probe = Request(12, 0, 0)
        grant_in, grant_out = self.x[t + 1], self.y[t + 1]
        if all(self.x[beat]["rst_n"] and not self.x[beat]["cfg_req_i"] for beat in range(t + 1, t + 4)) and (
            requests(grant_in) == [probe] and grant_out["dma_rsp_o"][0]["gnt"] and
            not grant_out["cfg_ack_o"] and not grant_out["sram_ce_o"] and
            accessed(probe, self.y[t + 2]) and returned(probe, self.y[t + 3], self.x[t + 3]) and
            self.y[t + 3]["dma_rsp_o"][0]["rdata"] == 0
        ):
            self.hit("DMARB_ZERO_4_LAST_ROW_WRITE_DMA")

    def check_zero(self, t, age, x, y, reqs, accepted):
        if not age:
            return
        if not x["rst_n"]:
            if len(self.zero_writes) == self.rows // 2 and y["sram_ce_o"] == 0:
                self.aborted = t
            self.clear_start = None
            return
        if age <= self.rows:
            no_grants = not accepted
            self.zero_busy &= bool(reqs) and no_grants
            if age == 1 and self.previous_granted and any(
                req.we and req.committed(x) and accessed(req, y) for req in self.previous_granted
            ):
                self.hit("DMARB_ZERO_2")
                if reqs and no_grants:
                    self.hit("DMARB_ZERO_3_FIRST")
            if age == self.rows and reqs and no_grants:
                self.hit("DMARB_ZERO_3_LAST_STOP")
        if 2 <= age <= self.rows + 1 and y["sram_ce_o"] == y["sram_we_o"] == 255 and all(
            y["sram_addr_o"][k] == age - 2 and y["sram_wmask_o"][k] == 15 and
            y["sram_wdata_o"][k] == 0 for k in range(8)
        ):
            self.zero_writes.add(age - 2)
            if age == self.rows + 1 and len(self.zero_writes) == self.rows:
                self.cleared = True
                if self.zero_busy:
                    self.hit("DMARB_ZERO_3")
                if reqs and accepted:
                    self.hit("DMARB_ZERO_3_RESUME")

    def arbitration(self, t, x, y, following, reqs, accepted, cfg, stopped):
        if not x["rst_n"]:
            return
        if cfg and not stopped and config_access(self.cycles, t, cfg):
            self.cfg_grant = t
            if self.cfg_wait == self.limit:
                self.hit("DMARB_FORCE_1")
                self.last_forced = t, cfg.home // 2
                if self.clear_start is not None and self.start[0] < self.clear_start + self.rows + 1:
                    if t == self.clear_start + self.rows + 1 + self.limit:
                        self.hit("DMARB_FORCE_1_CLEAR_WAIT")
                local = [req for req in reqs if req.home // 2 == cfg.home // 2]
                other_narrow = [req for req in local if not req.wide and req.home != cfg.home]
                if any(req in accepted for req in other_narrow):
                    self.hit("DMARB_FORCE_2_NARROW")
                if local and all(req.wide for req in local) and not any(req in accepted for req in local):
                    self.hit("DMARB_FORCE_2_ONLY_WIDE")
                if len({req.home // 2 for req in accepted}) > 1:
                    self.hit("DMARB_FORCE_3")
            elif any(req.home // 2 == cfg.home // 2 and cfg.home not in req.banks for req in accepted):
                self.hit("DMARB_PICK_5")
            if cfg.we and self.cfg_grant == t:
                self.hit("DMARB_ACC_1_PARTIAL_CFG")
        if self.last_forced is not None and self.last_forced[0] == t - 1 and any(
            req.home // 2 == self.last_forced[1] for req in accepted
        ):
            self.hit("DMARB_FORCE_1_AFTER")
        if cfg and not stopped and self.cfg_grant is None:
            if self.cfg_wait == self.limit - 1 and any(cfg.home in req.banks for req in accepted):
                self.hit("DMARB_FORCE_1_BEFORE")
            self.cfg_wait += 1
        if stopped:
            return
        for bank in range(8):
            local = [req for req in reqs if bank in req.banks]
            waiting = cfg is not None and cfg.home == bank
            if len(local) + waiting >= 2 and following["conf_o"] & (1 << bank):
                if len(reqs) == len(local) == 2 and not waiting and all(not req.wide for req in local):
                    if following["conf_o"] == 1 << bank:
                        self.hit(f"DMARB_CONF_1_{bank}")
                if sum(not req.wide for req in local) >= 2:
                    self.hit("DMARB_CONF_2")
                if any(req.wide for req in local) and any(not req.wide for req in local):
                    self.hit("DMARB_CONF_3")
                if waiting and len(local) == 1 and len(reqs) == 1:
                    self.hit("DMARB_CONF_4")
        if len(reqs) == 16 and cfg is not None:
            owners = accepted + ([cfg] if self.cfg_grant == t else [])
            if all(sum(k in req.banks for req in owners) <= 1 for k in range(8)):
                self.hit("DMARB_ONE_1")

    def pointers(self, t, x, y, reqs, accepted, cfg, stopped, age):
        current_first = [None] * 4
        for b, prev in enumerate(self.previous_first):
            if prev is not None:
                if prev.committed(x) and accessed(prev, y):
                    self.positions[b] = (prev.owner + 1) % 16
                    self.pos_reason[b] = "EXECUTE"
                    if prev.owner == 15:
                        self.pos_reason[b] = "WRAP"
                    if age == 1:
                        self.pos_reason[b] = "CLEAR_START"
                else:
                    same_bank_fill = any(req != prev and req.home // 2 == b and req.committed(x) and
                                         accessed(req, y) for req in self.previous_granted)
                    event = "OTHER_TAG" if x["core_req_i"][prev.owner]["commit"] else "NO_COMMIT"
                    self.pos_reason[b] = ("FILL", event) if same_bank_fill else event
            for_bank = [req for req in reqs if req.home // 2 == b]
            picked = [req for req in accepted if req.home // 2 == b]
            forced = self.last_forced == (t, b)
            if not stopped and for_bank and not forced:
                first = min(for_bank, key=lambda req: (req.owner - self.positions[b]) % 16)
                if first in picked:
                    current_first[b] = first
                    if (len(for_bank) == 16 and all(not req.wide and req.home == 2 * b for req in for_bank)
                            and prev is not None and prev.owner == (first.owner - 1) % 16
                            and prev.committed(x) and accessed(prev, y)
                            and self.n > t + 1 and first.committed(self.x[t + 1])
                            and accessed(first, self.y[t + 1])):
                        self.hit(f"DMARB_PICK_1_{first.owner}")
                    self.hit(f"DMARB_PICK_2_{'WIDE' if first.wide else 'NARROW'}")
                    if not first.wide:
                        self.hit(f"DMARB_PICK_3_{'FILL' if len(picked) > 1 else 'NO_FILL'}")
                    if not first.wide and any(req.wide and req not in picked for req in for_bank):
                        self.hit("DMARB_PICK_4")
                    event = self.pos_reason[b]
                    if len(for_bank) >= 2 and event:
                        if isinstance(event, tuple):
                            self.hit("DMARB_PTR_2")
                            event = event[1]
                        if event == "WRAP" and first.owner == 0:
                            self.hit("DMARB_PTR_3")
                        elif event == "CLEAR_START":
                            self.hit("DMARB_PTR_1_CLEAR_START")
                        elif event != "WRAP":
                            self.hit(f"DMARB_PTR_1_{event}")
                        self.pos_reason[b] = None
            elif not for_bank and not stopped and prev is None and self.positions[b]:
                self.pos_reason[b] = "IDLE"
        self.previous_first = current_first

    def transactions(self, t, x, y, reqs, accepted):
        seen_reads = defaultdict(set)
        accesses = {}
        for req in self.previous_granted:
            if not req.committed(x):
                if all(not y["sram_ce_o"] & (1 << k) for k in req.banks):
                    self.hit("DMARB_ACC_3" if not x["core_req_i"][req.owner]["commit"] else "DMARB_ACC_4")
            elif accessed(req, y):
                if self.run[req.owner] >= 3:
                    self.hit(f"DMARB_FULL_RATE_1_{req.owner}")
                op = "WRITE" if req.we else "READ"
                self.hit(f"DMARB_ACC_1_{'WIDE' if req.wide else 'NARROW'}_{op}")
                if not req.wide:
                    self.hit(f"DMARB_ACC_2_{'ODD' if req.home & 1 else 'EVEN'}")
                for k in req.banks:
                    accesses[k] = req
                    if req.we and 0 < y["sram_wmask_o"][k] < 15:
                        kind = "WIDE" if req.wide else "CORE" if req.owner < 12 else "DMA"
                        self.hit(f"DMARB_ACC_1_PARTIAL_{kind}")
        if t + 1 < self.n:
            for k, req in accesses.items():
                if req.we or not returned(req, self.y[t + 1], self.x[t + 1]):
                    continue
                seen_reads[req.owner].add(k)
                if (self.cleared and self.clear_start is not None and
                        t > self.clear_start + self.rows + 1 and req.row in self.zero_writes):
                    if self.x[t + 1]["sram_rdata_i"][k] == 0:
                        self.zero_reads.add((k, req.row))
                prior = self.access_last.get(k)
                if prior and prior.we and prior.row == req.row:
                    self.hit("DMARB_RD_2")
                    if prior.owner != req.owner:
                        self.hit("DMARB_ORDER_1")
            if any(owner in self.reads_last and banks != self.reads_last[owner]
                   for owner, banks in seen_reads.items()):
                self.hit("DMARB_RD_1")
            if self.cleared and len(self.zero_reads) == 8 * self.rows:
                self.hit("DMARB_ZERO_1")

        for req in reqs:
            if (req.owner < 12 and req in accepted and len(reqs) == 1 and t + 1 < self.n
                    and sum(rsp["gnt"] for rsp in self.y[t + 1]["core_rsp_o"]) == 1):
                self.hit(f"DMARB_GNT_1_{req.owner}")
            if req in accepted and len(reqs) == 1 and not x["cfg_req_i"]:
                self.run[req.owner] += 1
            else:
                self.run[req.owner] = 0
        for i in set(range(16)) - {req.owner for req in reqs}:
            self.run[i] = 0

        for i in range(4):
            grant = bool(y["dma_rsp_o"][i]["gnt"])
            history = self.dma_last[i]
            if any(req.owner == 12 + i for req in accesses.values()):
                if any(req.owner == 12 + i for req in self.access_last.values()):
                    self.hit(f"DMARB_DMA_GNT_1_{i}_CONTINUOUS")
                if (history[-3:] == [True, False, True]
                        and not self.x[t - 2]["dma_req_i"][i]["req"]
                        and any(req.owner == 12 + i and accessed(req, self.y[t - 2])
                                for req in requests(self.x[t - 3]))):
                    self.hit(f"DMARB_DMA_GNT_1_{i}_GAP")
            history.append(grant)
            if t and y["dma_rsp_o"][i]["wdone"] and self.y[t - 1]["dma_rsp_o"][i]["wdone"]:
                self.hit("DMARB_WDONE_1")

        self.reads_last = seen_reads
        self.access_last = accesses

    def sram(self, t, x, y):
        for k in range(8):
            if not y["sram_ce_o"] & (1 << k):
                continue
            row = y["sram_addr_o"][k]
            if y["sram_we_o"] & (1 << k):
                self.writes[k].add(row)
            elif row not in self.writes[k] and t + 1 < self.n:
                self.powerup_words.add(self.x[t + 1]["sram_rdata_i"][k])
                if len(self.powerup_words) >= 2:
                    self.hit("DMARB_ENV_SRAM_1")

    def fairness(self, reqs, accepted):
        for b in range(4):
            local = tuple(req for req in reqs if req.home // 2 == b)
            if len(local) == 16:
                if not self.continuous[b] or self.continuous[b][0] != local:
                    self.continuous[b] = (local, set())
                    self.stable[b] = 0
                self.stable[b] += 1
                self.continuous[b][1].update(req.owner for req in accepted if req in local)
                if self.stable[b] >= 16 and len(self.continuous[b][1]) == 16:
                    self.hit("DMARB_FAIR_1")
            else:
                self.continuous[b] = None
                self.stable[b] = 0
            for req in local:
                if not req.wide:
                    continue
                halves = tuple(other for other in local if not other.wide)
                full = len({other.home for other in halves}) == 2
                previous = self.wide_pairs.pop(req.owner, None)
                if full and req in accepted and previous == (req, halves):
                    self.hit("DMARB_FAIR_2")
                elif full and req not in accepted:
                    self.wide_pairs[req.owner] = req, halves
            for i in list(self.wide_pairs):
                if not any(req.owner == i and req.wide for req in reqs):
                    del self.wide_pairs[i]

    def sample(self):
        for t, (x, y) in enumerate(zip(self.x, self.y)):
            following = self.y[t + 1] if t + 1 < self.n else y
            reqs = requests(x) if x["rst_n"] else []
            accepted = [req for req in reqs if granted(req, y, following)]
            age = t - self.clear_start if self.clear_start is not None else 0
            active_age = age if 1 <= age <= self.rows + 1 else 0
            stopped = 1 <= active_age <= self.rows
            cfg = self.check_cfg(t, x, y, active_age)
            self.check_zero(t, active_age, x, y, reqs, accepted)
            if x["rst_n"]:
                old = {req.owner: req for req in self.previous if req.owner < 12}
                new = {req.owner: req for req in reqs if req.owner < 12}
                replaced = set()
                for i, req in old.items():
                    pin = x["core_req_i"][i]
                    mode = "NO_COMMIT" if not pin["commit"] else "OTHER_TAG" if pin["ctag"] != req.tag else "COMMIT"
                    if (req in self.previous_granted and
                            (accessed(req, y) if mode == "COMMIT" else
                             not any(y["sram_ce_o"] & (1 << k) for k in req.banks))):
                        self.hit(f"DMARB_ENV_CORE_1_{mode}")
                    if i not in new and req not in self.previous_granted:
                        self.hit("DMARB_ENV_CORE_1_WITHDRAW")
                    elif i in new and new[i] != req:
                        replaced.add(i)
                if replaced & self.replaced_last:
                    self.hit("DMARB_ENV_CORE_1_REPLACE")
                self.replaced_last = replaced
                self.arbitration(t, x, y, following, reqs, accepted, cfg, stopped)
                granted_banks = {req.home // 2 for req in accepted}
                if cfg is not None and self.cfg_grant == t:
                    granted_banks.add(cfg.home // 2)
                if any(not req["req"] and req["wide"] and req["addr"] & 1 and
                       req["addr"] >> 10 in granted_banks for req in x["core_req_i"]):
                    self.hit("DMARB_ENV_CORE_1_IDLE_WIDE_ODD")
                self.pointers(t, x, y, reqs, accepted, cfg, stopped, active_age)
                self.transactions(t, x, y, reqs, accepted)
                self.sram(t, x, y)
                self.fairness(reqs, accepted)
            else:
                if t and self.last_ack and self.last_ack[0] == t - 1 and x["cfg_req_i"] and \
                        cfg_pins(x) == self.last_ack[1]:
                    self.hit("CFG_ONCE_2")
                for req in self.previous_granted:
                    if req.owner < 12 and y["core_rsp_o"][req.owner]["gnt"]:
                        self.hit("DMARB_RST_1_CORE_GRANT")
                    if req.owner >= 12:
                        response = y["dma_rsp_o"][req.owner - 12]
                        if req.we and response["wdone"]:
                            self.hit("DMARB_RST_1_DMA_WRITE")
                        elif not req.we and not following["dma_rsp_o"][req.owner - 12]["rvalid"]:
                            self.hit("DMARB_RST_1_DMA_READ_GRANT")
                for req in self.access_last.values():
                    if not req.we and returned(req, y, x):
                        self.hit(f"DMARB_RST_1_{'CORE' if req.owner < 12 else 'DMA'}_RETURN")
                self.positions = [0] * 4
                self.pos_reason = [None] * 4
                self.previous_first = [None] * 4
                self.access_last = {}
                self.reads_last = {}
                self.replaced_last = set()
                self.dma_last = [[], [], [], []]
                self.run = [0] * 16
                self.wide_pairs.clear()
                self.fairness([], [])
            if self.aborted is not None and t > self.aborted and y["cfg_ack_o"] and self.last_ack:
                _, (_, wr, addr, _) = self.last_ack
                if not wr and addr < 0x10000:
                    row = (addr >> 5) & 511
                    if row == self.rows // 2 - 1 and y["cfg_rdata_o"] == 0:
                        self.read_erased = True
                    if row == self.rows // 2 and y["cfg_rdata_o"] and self.read_erased:
                        self.hit("DMARB_RST_2")
            self.previous = reqs
            self.previous_granted = accepted


def sample(cycles, hit, params):
    Sampler(cycles, hit, params["DM_ROWS"], params["STARVE_LIMIT"]).sample()
