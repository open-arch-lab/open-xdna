"""Cycle model with the following input sampling points.

Input                             Cycle that supplies the value
rst_n                             Current cycle: stop grants and macro accesses.
                                  End of this cycle: reset the transaction state.
core_req_i.req/addr/wide/we/tag    Grant cycle t.
core_req_i.wmask/wdata             Grant cycle t, for writes.
core_req_i.commit/ctag             Access cycle t+1, for the grant from t.
dma_req_i                         Grant cycle t; response gnt also in t.
cfg_req_i/we_i/addr_i/wdata_i      Acceptance cycle; saved through contention.
sram_rdata_i                      During the read return, t+2 for a grant at t.
                                  For a configuration read it is then latched
                                  into the acknowledgment at t+3.
clk                               Ends the current cycle.
"""

from dataclasses import dataclass
from typing import NamedTuple

from ct_dm_arb_env import CONTROL, WORD_MASK

HALF_MASK = (1 << 128) - 1
CFG = 16


class Bits(NamedTuple):
    value: int
    mask: int


@dataclass(frozen=True)
class Access:
    owner: int
    addr: int
    we: int
    mask: int
    data: int
    wide: bool = False
    tag: int = 0

    @property
    def banks(self):
        even_bank = (self.addr >> 10) * 2
        return (even_bank, even_bank + 1) if self.wide else (even_bank + (self.addr & 1),)

    @property
    def row(self):
        return (self.addr >> 1) & 511

    def payload(self, bank):
        half = (bank & 1) if self.owner < 12 else 0
        return (self.mask >> (4 * half)) & 15, (self.data >> (128 * half)) & HALF_MASK


@dataclass(frozen=True)
class Config:
    we: int
    addr: int
    data: int

    def access(self):
        word = (self.addr >> 2) & 3
        return Access(CFG, self.addr >> 4, self.we, 1 << word, self.data << (32 * word))


class Model:
    def __init__(self, ports):
        self.limit = ports.params["STARVE_LIMIT"]
        self.rows = ports.params["DM_ROWS"]
        self.defined = False

    def reset(self):
        self.defined = True
        self.pointers = [0] * 4
        self.first = {}
        self.grants = []
        self.reads = []
        self.conflicts = 0
        self.zero_age = 0
        self.config = None
        self.waited = 0
        self.cfg_ack = 0
        self.cfg_rdata = 0

    def executed(self, inputs):
        result = []
        if inputs["rst_n"]:
            for access in self.grants:
                if access.owner < 12:
                    following = inputs["core_req_i"][access.owner]
                    if not following["commit"] or following["ctag"] != access.tag:
                        continue
                result.append(access)
        return result

    def arbitration(self, inputs, start, executed):
        pointers = self.pointers.copy()
        for bank, owner in self.first.items():
            if any(access.owner == owner for access in executed):
                pointers[bank] = (owner + 1) % 16

        if not inputs["rst_n"] or 1 <= self.zero_age <= self.rows:
            return pointers, [], {}, 0
        requests = [[] for _ in range(4)]
        for owner, req in enumerate(inputs["core_req_i"] + inputs["dma_req_i"]):
            if req["req"]:
                access = Access(owner, req["addr"], req["we"], req["wmask"], req["wdata"],
                                bool(req.get("wide", 0)), req.get("tag", 0))
                requests[req["addr"] >> 10].append(access)

        config = start or self.config
        cfg_access = config.access() if config and config.addr != CONTROL and self.waited is not None else None
        granted, first = [], {}
        conflicts = 0
        for bank, candidates in enumerate(requests):
            cfg = cfg_access if cfg_access and cfg_access.addr >> 10 == bank else None
            for k in (2 * bank, 2 * bank + 1):
                if sum(k in access.banks for access in candidates) + (cfg is not None and k in cfg.banks) >= 2:
                    conflicts |= 1 << k
            candidates.sort(key=lambda access: (access.owner - pointers[bank]) % 16)
            occupied = set()
            if cfg and self.waited == self.limit:
                granted.append(cfg)
                occupied.update(cfg.banks)
                cfg = None
            elif candidates:
                leader = candidates.pop(0)
                first[bank] = leader.owner
                granted.append(leader)
                occupied.update(leader.banks)
            for access in candidates:
                if not access.wide and occupied.isdisjoint(access.banks):
                    granted.append(access)
                    occupied.update(access.banks)
                    if len(occupied) == 2:
                        break
            if cfg and occupied.isdisjoint(cfg.banks):
                granted.append(cfg)
        return pointers, granted, first, conflicts

    def config_start(self, inputs):
        if inputs["rst_n"] and inputs["cfg_req_i"] and self.config is None and not self.cfg_ack:
            return Config(inputs["cfg_we_i"], inputs["cfg_addr_i"], inputs["cfg_wdata_i"])
        return None

    def comb(self, inputs):
        if not self.defined:
            return {}
        executed = self.executed(inputs)
        start = self.config_start(inputs)
        self.current = executed, start, self.arbitration(inputs, start, executed)

        core = [dict(gnt=0, gtag=None, rvalid=0, rtag=None, rdata=None) for _ in range(12)]
        dma = [dict(gnt=0, wdone=0, rvalid=0, rdata=None) for _ in range(4)]
        for access in self.grants:
            if access.owner < 12:
                core[access.owner].update(gnt=1, gtag=access.tag)
            elif access.owner < CFG:
                dma[access.owner - 12]["wdone"] = access.we
        for access in self.current[2][1]:
            if 12 <= access.owner < CFG:
                dma[access.owner - 12]["gnt"] = 1
        for access in self.reads:
            data = inputs["sram_rdata_i"]
            if access.owner < 12:
                bits = 0
                mask = 0
                for bank in access.banks:
                    bits |= data[bank] << (128 * (bank & 1))
                    mask |= HALF_MASK << (128 * (bank & 1))
                core[access.owner].update(rvalid=1, rtag=access.tag, rdata=Bits(bits, mask))
            elif access.owner < CFG:
                dma[access.owner - 12].update(rvalid=1, rdata=data[access.banks[0]])

        ce, we = 0, 0
        addr, wmask, wdata = [None] * 8, [None] * 8, [None] * 8
        for access in executed:
            for bank in access.banks:
                ce |= 1 << bank
                addr[bank] = access.row
                if access.we:
                    we |= 1 << bank
                    enable, data = access.payload(bank)
                    wmask[bank] = enable
                    mask = sum(WORD_MASK << (32 * w) for w in range(4) if enable & (1 << w))
                    wdata[bank] = Bits(data, mask) if mask else None
        if inputs["rst_n"] and 2 <= self.zero_age <= self.rows + 1:
            ce = we = 255
            addr = [self.zero_age - 2] * 8
            wmask = [15] * 8
            wdata = [0] * 8
        return dict(core_rsp_o=core, dma_rsp_o=dma, sram_ce_o=ce, sram_we_o=Bits(we, ce),
                    sram_addr_o=addr, sram_wmask_o=wmask, sram_wdata_o=wdata,
                    cfg_ack_o=self.cfg_ack, cfg_rdata_o=self.cfg_rdata, conf_o=self.conflicts)

    def step(self, inputs):
        if not inputs["rst_n"]:
            self.reset()
            return
        if not self.defined:
            return
        executed, start, arbitration = self.current
        self.pointers, self.grants, self.first, self.conflicts = arbitration

        config = self.config or start
        data_due = next((access for access in self.reads if access.owner == CFG), None)
        # A write also takes the return slot before its configuration acknowledgment.
        self.reads = [access for access in executed if not access.we or access.owner == CFG]
        self.cfg_ack = 0
        self.cfg_rdata = 0
        begin_clear = False
        if start and start.addr == CONTROL:
            self.cfg_ack = 1
            if start.we:
                begin_clear = bool(start.data & 1) and not self.zero_age
            else:
                self.cfg_rdata = int(bool(self.zero_age))
            config = None
        elif data_due is not None:
            self.cfg_ack = 1
            if not data_due.we:
                word = (config.addr >> 2) & 3
                self.cfg_rdata = (inputs["sram_rdata_i"][data_due.banks[0]] >> (32 * word)) & WORD_MASK
            config = None

        if config is None:
            self.waited = 0
        elif any(access.owner == CFG for access in self.grants):
            self.waited = None
        elif self.waited is not None and not 1 <= self.zero_age <= self.rows:
            self.waited = min(self.waited + 1, self.limit)
        self.config = config
        if begin_clear:
            self.zero_age = 1
        elif self.zero_age:
            self.zero_age = (self.zero_age + 1) % (self.rows + 2)
