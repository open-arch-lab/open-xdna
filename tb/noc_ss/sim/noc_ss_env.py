"""External contracts of the stream switch."""

from collections import defaultdict, deque

from noc_ss_model import Config, DROP, EN, IN, MASTERS, PKT, SINKS, SLAVES, SLOTS, SOURCES, signals


class Transfer:
    """Track a circuit beat or a whole packet through all observable copies."""

    def __init__(self, cfg, s, word):
        self.s = s
        direct = cfg.circuit(s) if cfg.reg[SLAVES[s]] == EN else ()
        self.via = 4 in direct
        self.source = 4 if self.via else s
        self.packet = bool(cfg.reg[SLAVES[self.source]] & PKT)
        self.route = cfg.packet(self.source, word["tdata"]) if self.packet else None
        self.second = cfg.circuit(4) if self.via and not self.packet else ()
        self.sinks = set(direct + self.second) - {4}
        self.drop = set()
        if self.packet:
            self.sinks.update(self.route.sinks)
            self.drop = {m for m in self.route.sinks if cfg.reg[MASTERS[m]] & DROP}
        self.accepted = []
        self.sent = {m: [] for m in self.sinks}
        self.closed = False

    def touches(self, addr, data):
        """Check both the old route and a master newly subscribing to this traffic."""
        for s in {self.s, self.source}:
            if addr == SLAVES[s] or addr in SLOTS[4*s:4*s+4]:
                return True
        if addr not in MASTERS:
            return False
        m = MASTERS.index(addr)
        if m in self.sinks or m == 4 and self.via:
            return True
        if not data & EN:
            return False
        if data & PKT:
            return (self.packet and 0 <= self.route.arb < 6 and data & 7 == self.route.arb
                    and data & (8 << self.route.msel))
        return data & 31 in ({self.s} if self.via else set()) | (
            set() if self.packet else {self.source})

    def accept(self, t, word):
        self.accepted.append((t, word["tdata"], word["tlast"]))
        self.closed = not self.packet or bool(word["tlast"])

    def complete(self, t):
        if not self.closed:
            return False
        if not self.sinks and not self.packet:
            return False
        if not all(len(self.sent[m]) + (m in self.drop) == len(self.accepted) for m in self.sinks):
            return False
        # No external handshake marks a discarded word. Keep it live through
        # its earliest discard, including a grant cycle for header stripping.
        delay = 2 + 4 * self.via + int(bool(self.drop))
        return t >= self.accepted[-1][0] + delay


class Activity:
    """Monitor affected paths independently of the timing and credit checks."""

    def __init__(self):
        self.cfg = Config()
        self.live = set()
        self.partial = {}
        self.copies = defaultdict(deque)

    def observe(self, t, pins, bus):
        sw, sr, mw, mr = bus
        started, delivered = [], {}
        for s in SOURCES:
            if not (sw[s]["tvalid"] and sr[s]):
                continue
            tx = self.partial.get(s)
            if tx is None:
                tx = Transfer(self.cfg, s, sw[s])
                self.live.add(tx)
                started.append(tx)
            tx.accept(t, sw[s])
            if tx.closed:
                self.partial.pop(s, None)
            else:
                self.partial[s] = tx
            for m in tx.sinks:
                if len(tx.accepted) > int(m in tx.drop):
                    self.copies[m, sw[s]["tdata"], sw[s]["tlast"]].append(tx)
        for m in SINKS:
            if mw[m]["tvalid"] and mr[m]:
                key = m, mw[m]["tdata"], mw[m]["tlast"]
                if key in self.copies:
                    tx = self.copies[key].popleft()
                    if not self.copies[key]:
                        del self.copies[key]
                    tx.sent[m].append((t, *key[1:]))
                    delivered[m] = tx
        address, data = pins["cfg_addr_i"], pins["cfg_wdata_i"]
        self.cfg.advance(pins)
        conflict = (self.cfg.ack and pins["cfg_we_i"]
                    and any(tx.touches(address, data) for tx in self.live))
        self.live = {tx for tx in self.live if not tx.complete(t)}
        return started, delivered, conflict


class Environment:
    def __init__(self, ports):
        self.ports = ports
        self.reset()

    def reset(self):
        self.activity = Activity()
        self.t = 0
        self.pending = None
        self.held = {}

    def check(self, inputs, outputs):
        broken = set()
        sw, sr, mw, mr = signals(inputs, outputs)
        if not inputs["rst_n"]:
            self.reset()
            return broken
        for edge in getattr(self.ports, "absent", ()):
            base, count = IN[edge]
            if any(w["tvalid"] for w in sw[base:base + count]) or inputs[edge + "_ready_i"]:
                broken.add("NSS_ENV_EDGE")

        req, addr = inputs["cfg_req_i"], inputs["cfg_addr_i"]
        payload = (inputs["cfg_we_i"], addr, inputs["cfg_wdata_i"])
        if req and (not 0x3F000 <= addr <= 0x3FFFF or addr == 0x3FF30 or addr & 3):
            broken.add("CFG_ENV_ADDR")
        if self.pending is not None:
            if not req or payload != self.pending:
                broken.add("CFG_ENV_HOLD")
            if outputs["cfg_ack_o"]:
                self.pending = None
        elif req and not outputs["cfg_ack_o"]:
            self.pending = payload

        if any(sw[s] != word for s, word in self.held.items()):
            broken.add("HS_HOLD")
        self.held = {s: sw[s] for s in SOURCES if sw[s]["tvalid"] and not sr[s]}
        if any(not sw[s]["tvalid"] for s in getattr(self.ports, "offered", ())):
            broken.add("HS_NO_WAIT")
        _, _, conflict = self.activity.observe(self.t, inputs, (sw, sr, mw, mr))
        self.t += 1
        if conflict:
            broken.add("NSS_ENV_CONFIG")
        cfg = self.activity.cfg
        fifo = cfg.reg[MASTERS[4]]
        # A=6 or 7 selects no arbiter, so even an all-ones register
        # readback test cannot put packet traffic into the FIFO.
        if fifo & EN and ((fifo & PKT and (fifo & 7) < 6) or not cfg.circuit(4)):
            broken.add("NSS_ENV_FIFO")
        return broken
