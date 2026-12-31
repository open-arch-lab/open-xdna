"""Cycle model of the master port and its output FIFO."""

from collections import deque


class Model:
    def __init__(self, ports):
        self.num_slaves = ports.params["NUM_S"]
        self.depth = ports.params["DEPTH"]
        self.latency = ports.params["LAT"]
        self.defined = False
        self.cycle = 0
        self.ready = 0
        self.header = True
        self.buffer = deque()

    def received(self, inputs):
        """SMP_TAKE. Only an advance of the selected source can deliver a word."""
        cfg = inputs["cfg_i"]
        if not cfg["en"]:
            return None

        if not cfg["pkt"]:
            slave = cfg["sel"] & 31
            if slave < self.num_slaves and inputs["circ_adv_i"] & (1 << slave):
                return inputs["head_i"][slave]
        else:
            arb = cfg["sel"] & 7
            enables = cfg["sel"] >> 3
            if arb < 6 and inputs["arb_adv_i"] & (1 << arb):
                if enables & (1 << inputs["arb_msel_i"][arb]):
                    return inputs["arb_word_i"][arb]
        return None

    def valid(self):
        # SMP_BUF / FIFO_VALID. Each entry carries its earliest output cycle.
        return bool(self.buffer) and self.buffer[0][0] <= self.cycle

    def comb(self, inputs):
        """Only registered state is visible, even during a synchronous reset."""
        if not self.defined:
            return {}
        word = dict(tvalid=0, tlast=None, tdata=None)
        if self.valid():
            _, last, data = self.buffer[0]
            word = dict(tvalid=1, tlast=last, tdata=data)
        return dict(buf_ready_o=self.ready, out_o=word)

    def step(self, inputs):
        if not inputs["rst_n"]:
            self.defined = True
            self.header = True
            self.buffer.clear()
            self.ready = 0
            self.cycle = 0
            return

        cfg = inputs["cfg_i"]
        word = self.received(inputs)
        # SMP_DROP uses the old header state, including for a one-word packet.
        drop = cfg["pkt"] and cfg["drop"] and self.header

        # SMP_DRAIN, SMP_BUF / FIFO_UPDATE. A pop cannot make room until next cycle.
        if self.valid() and inputs["out_ready_i"]:
            self.buffer.popleft()
        if word is not None and not drop and self.ready:
            self.buffer.append((self.cycle + self.latency, word["tlast"], word["tdata"]))
        self.ready = int(len(self.buffer) < self.depth)
        self.cycle += 1

        # SMP_HDR also sees dropped words. No advance in packet mode holds state.
        if not cfg["en"] or not cfg["pkt"]:
            self.header = True
        elif word is not None:
            self.header = bool(word["tlast"])
