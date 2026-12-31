"""Cycle model of ss_slave_port. Only the edge updates the FIFO and packet state."""

from collections import deque


def route(data, slots, subscribers):
    """SSP_MATCH, SSP_ROUTE. The first match wins even if it has no destination."""
    for slot in slots:
        if not slot["en"] or (data ^ slot["id"]) & slot["mask"]:
            continue
        arb, msel = slot["arb"], slot["msel"]
        if arb < 6 and subscribers[arb] & (1 << msel):
            return arb, msel
        break
    return None


class Model:
    def __init__(self, ports):
        self.depth = ports.params["DEPTH"]
        self.latency = ports.params["LAT"]
        self.defined = False
        self.buffer = deque()    # (first eligible cycle, tlast, tdata)
        self.cycle = 0
        self.ready = False
        self.start = True
        self.drop = False

    def visible(self):
        """SSP_BUF / FIFO_VALID. Even a lone word must reach LAT."""
        return bool(self.buffer) and self.buffer[0][0] <= self.cycle

    def look(self, inputs):
        cfg = inputs["cfg_i"]
        # SSP_HEAD
        head = dict(tvalid=0, tlast=None, tdata=None)
        if cfg["en"] and self.visible():
            _, last, data = self.buffer[0]
            head = dict(tvalid=1, tlast=last, tdata=data)

        # SSP_REQ. Re-evaluate the same header every cycle until granted.
        new = head["tvalid"] and cfg["pkt"] and self.start and not inputs["gnt_i"]
        dest = route(head["tdata"], inputs["slot_i"], inputs["sub_i"]) if new else None
        return head, new, dest

    def comb(self, inputs):
        if not self.defined:
            return {}
        head, _, dest = self.look(inputs)
        return {
            "in_ready_o": int(self.ready and inputs["cfg_i"]["en"]),  # SSP_READY
            "head_o": head,
            "req_o": 1 << dest[0] if dest else 0,
            "msel_o": dest[1] if dest else None,
        }

    def step(self, inputs):
        if not inputs["rst_n"]:
            self.defined = True
            self.buffer.clear()
            self.ready = False
            self.start, self.drop = True, False
            return

        cfg = inputs["cfg_i"]
        head, new, dest = self.look(inputs)
        # SSP_POP. Multiple reasons for taking the same word cost just one pop.
        discard = new and dest is None
        pop = (inputs["circ_adv_i"] or inputs["gnt_i"] & inputs["arb_adv_i"]
               or discard or (head["tvalid"] and cfg["pkt"] and self.drop))

        # SSP_STATE, SSP_ONE_PKT, SSP_DROP_RATE
        if not cfg["en"] or not cfg["pkt"] or (pop and head["tlast"]):
            self.start, self.drop = True, False
        elif discard:
            self.start, self.drop = False, True
        elif pop:
            self.start = False

        # SSP_BUF / FIFO_UPDATE, FIFO_READY. Push uses the old registered ready.
        if pop and self.visible():
            self.buffer.popleft()
        word = inputs["in_i"]
        if self.ready and cfg["en"] and word["tvalid"]:
            self.buffer.append((self.cycle + self.latency, word["tlast"], word["tdata"]))
        self.ready = len(self.buffer) < self.depth
        self.cycle += 1
