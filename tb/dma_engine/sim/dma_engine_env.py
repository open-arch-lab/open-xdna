"""Pin-level checks for the external DMA environment.

DMAE §3/§7 and the referenced rules forbid:
* changing an active configuration access through ack, except on reset;
* addressing the wrong configuration block or using an unaligned address;
* retracting or changing a stalled source word, or waiting for ready to offer it;
* granting an absent memory request, unsolicited/early/late/duplicate completion,
  or reordering completions within a requester;
* granting without an execution on the previous request cycle, executing a held
  request twice, or reporting lock pending inconsistently;
* changing tile coordinates without a preceding reset;
* writing any word of a BD referenced by a queued or executing task.
The stream source chooses offers independently of ready. Memory completion order
and HS_NO_WAIT additionally require knowledge of the source's intent.
"""

from collections import deque

from dma_engine_model import BD_BASE, CTRL_BASE, bit, ctrl, decode_address


class Environment:
    def __init__(self, ports):
        self.ports = ports
        self.prev = None
        self.reset()

    def reset(self):
        self.cfg = [None, None]
        self.mem = [deque() for _ in range(4)]
        self.lock_executed = 0
        self.flags = [0] * 16
        self.length = [0] * 16
        self.ctl = [0] * 4
        self.queued = [deque() for _ in range(4)]
        self.active = [deque() for _ in range(4)]
        self.tick = 0
        self.prev = None

    def references(self, start):
        used = set()
        while start not in used:
            used.add(start)
            flags = self.flags[start]
            if not bit(flags, 26) or not bit(flags, 25) or not self.length[start]:
                break
            start = (flags >> 27) & 15
        return used

    def descriptors(self, inputs, outputs, old_cfg):
        """Dedupe configuration writes, and follow actual task lifetime at the pins."""
        for c, event in enumerate(outputs["evt_o"]):
            queued, active = self.queued[c], self.active[c]
            if event["start_task"] and queued:
                active.append(queued.popleft())
            if event["task_done"] and active:
                active.popleft()

        write, address, data = old_cfg[1] or (0, 0, 0)
        if write and bit(outputs["cfg_ack_o"], 1) and CTRL_BASE <= address < CTRL_BASE + 32:
            c = (address - CTRL_BASE) // 8
            if address == ctrl(c):
                if data & 2 and not self.ctl[c] & 2:
                    self.queued[c].clear()
                    self.active[c].clear()
                self.ctl[c] = data
            elif not self.ctl[c] & 2 and len(self.queued[c]) < 4:
                self.queued[c].append(self.references(data & 15))

        word = inputs["cfg_wdata_i"]
        if bit(inputs["cfg_req_i"], 0) and not old_cfg[0] and inputs["cfg_we_i"]:
            bd, index = decode_address(inputs["cfg_addr_i"])
            if index < 6 and any(bd in refs for queue in self.queued + self.active for refs in queue):
                return True
            if index == 5:
                self.flags[bd] = word
            elif index == 0:
                self.length[bd] = word & 0x3FFF
        return False

    def check(self, inputs, outputs):
        broken = set()
        reset = not inputs["rst_n"]
        if reset and self.prev is None:
            self.reset()
            return broken
        if not reset:
            old_cfg = self.cfg.copy()
            pins = tuple(inputs[n] for n in ("cfg_we_i", "cfg_addr_i", "cfg_wdata_i"))
            _, address, _ = pins
            for p, (low, high) in enumerate(((BD_BASE, 0x1D1FF), (0x1D200, 0x1DFFF))):
                req = bit(inputs["cfg_req_i"], p)
                ack = bit(outputs["cfg_ack_o"], p)
                if req and (not low <= address <= high or address & 3):
                    broken.add("CFG_ENV_ADDR")
                if self.cfg[p] is not None and (not req or pins != self.cfg[p]):
                    broken.add("CFG_ENV_HOLD")
                if ack:
                    self.cfg[p] = None
                elif req and self.cfg[p] is None:
                    self.cfg[p] = pins
            if self.descriptors(inputs, outputs, old_cfg):
                broken.add("DMAE_ENV_BD")
            offers = getattr(self.ports, "dma_offers", None)
            if offers is not None:
                for c, offered in enumerate(offers):
                    if offered is not None and not inputs["s2mm_i"][c]["tvalid"]:
                        broken.add("HS_NO_WAIT")
        if self.prev is not None:
            old_i, old_o = self.prev
            if (old_i["col_i"], old_i["row_i"]) != (inputs["col_i"], inputs["row_i"]):
                broken.add("DMAE_ENV_STATIC")
            for c, word in enumerate(old_i["s2mm_i"]):
                if not reset and word["tvalid"] and not bit(old_o["s2mm_ready_o"], c):
                    if inputs["s2mm_i"][c] != word:
                        broken.add("HS_HOLD")
        pending = sum(item["req"] << c for c, item in enumerate(self.prev[1]["lk_req_o"])) if self.prev else 0
        tickets = getattr(self.ports, "dma_mem_tickets", None)
        for c in range(4):
            enqueued, completed = tickets[c] if tickets is not None else (None, None)
            req, rsp = outputs["mem_req_o"][c], inputs["mem_rsp_i"][c]
            accepted = self.mem[c]
            if rsp["wdone" if c < 2 else "rvalid"]:
                if not accepted or not 1 <= self.tick - accepted[0][0] <= 8:
                    broken.add("DMAE_ENV_MEM")
                else:
                    _, expected = accepted.popleft()
                    if tickets is not None and completed != expected:
                        broken.add("DMAE_ENV_MEM")
            if accepted and self.tick - accepted[0][0] >= 8:
                broken.add("DMAE_ENV_MEM")
            if rsp["gnt"]:
                if not req["req"]:
                    broken.add("DMAE_ENV_MEM")
                accepted.append((self.tick, enqueued))
        granted_ids = [self.prev[1]["lk_req_o"][c]["id"] for c in range(4)
                       if self.prev and bit(inputs["lk_gnt_i"], c)]
        if (inputs["lk_pend_i"] != pending or inputs["lk_gnt_i"] & (~pending | self.lock_executed)
                or len(granted_ids) != len(set(granted_ids))):
            broken.add("DMAE_ENV_LOCK")
        self.lock_executed = (self.lock_executed | inputs["lk_gnt_i"]) & pending
        if reset:
            self.reset()
        else:
            self.prev = inputs, outputs
            self.tick += 1
        return broken
