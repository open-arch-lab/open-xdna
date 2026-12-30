"""Pre-edge port model of ct_casc_if.

D: pipe.step advances at the edge. pipe.iss captures scd_i/mcd_i at that
edge, and pipe.seq is issue bookkeeping with no cascade datapath effect.
E1: mcd_en_i and data_i describe the current write. The selected ready
participates in this cycle's stall calculation and end-of-cycle handshake.
E5: scd_en_i is sampled on the first cycle of the stage, even on a hold.
E5-E7: the oldest eligible read can take a word present at cycle start.
E7: writeback and stall use the result status from before the current edge.
Tile: selected input valid/data are sampled on its handshake. cfg_req_i
and the other cfg inputs are sampled on acceptance. quiesce_i is sampled
each core edge. Both resets take effect after the current cycle.
"""

from collections import deque
from dataclasses import dataclass


@dataclass
class Read:
    ctl: dict
    needs_data: bool | None = None
    data: int | None = None


class Model:
    def __init__(self, ports):
        self.depth = ports.params["CASC_FIFO_DEPTH"]
        self.cfg_offset = ports.data["registers"][0]["offset"]
        self.fifo = deque()
        self.direction = 0
        self.rx_started = False
        self.cfg_ack = 0
        self.cfg_rdata = 0
        self.reads = [None] * 7
        self.write_pending = False
        self.quiesced = False
        self.defined = False
        self.undefined_scope = None

    def comb(self, inputs):
        """Return the expected outputs of this cycle. Leave out undefined fields."""
        if not self.defined or self.undefined_scope == "all":
            return {}

        cfg = {"cfg_ack_o": self.cfg_ack, "cfg_rdata_o": self.cfg_rdata}
        if self.undefined_scope == "cascade":
            return cfg

        rx_space = self.rx_started and len(self.fifo) < self.depth
        west = bool(self.direction & 1)
        east = bool(self.direction & 2)
        tx = self.write_pending and inputs["mcd_en_i"]
        tx_ready = inputs["casc_e_ready_i" if east else "casc_s_ready_i"]

        e7 = self.reads[6]
        stall = e7 is not None and e7.data is None
        vwr = {"we": int(e7 is not None)}
        if e7 is not None:
            data = None if stall else e7.data << (512 if e7.ctl["zlo"] else 0)
            vwr.update(sel=e7.ctl["dst"], byp=0, stg=7, data=data)

        expected = {
            "casc_n_ready_o": int(rx_space and not west),
            "casc_w_ready_o": int(rx_space and west),
            "casc_s_valid_o": int(tx and not east),
            "casc_e_valid_o": int(tx and east),
            "casc_s_data_o": inputs["data_i"] if tx and not east else None,
            "casc_e_data_o": inputs["data_i"] if tx and east else None,
            "stall_scd_o": int(stall),
            "stall_mcd_o": int(tx and not tx_ready),
            "vwr_o": vwr,
            "idle_o": int(not self.write_pending and (
                self.quiesced or all(read is None or read.data is not None for read in self.reads)
            )),
        } | cfg
        for name in inputs.get("undefined_now", ()):
            expected.pop(name)
        return expected

    def step(self, inputs):
        """Take the clock edge at the end of the current cycle."""
        if not inputs["tile_rst_n"] and not inputs["rst_n"]:
            self.undefined_scope = None
        if "violation" in inputs:
            self.undefined_scope = "cascade" if inputs["violation"] == "CASC_ENV_DIR" else "all"

        rx = "w" if self.direction & 1 else "n"
        push = (self.rx_started and len(self.fifo) < self.depth
                and inputs[f"casc_{rx}_valid_i"])
        pipe = inputs["pipe_i"]
        if not inputs["rst_n"]:
            self.reads = [None] * 7
            self.write_pending = False
            self.quiesced = False
        elif self.defined:
            e5 = self.reads[4]
            if e5 is not None and e5.needs_data is None:
                e5.needs_data = bool(inputs["scd_en_i"])
                if not e5.needs_data:
                    e5.data = 0

            if self.fifo and not self.quiesced:
                for read in reversed(self.reads[4:]):
                    if read is not None and read.needs_data and read.data is None:
                        read.data = self.fifo.popleft()
                        break

            self.quiesced = bool(inputs["quiesce_i"])
            if pipe["step"]:
                scd = inputs["scd_i"]
                self.reads = [Read(scd) if pipe["iss"] and scd["valid"] else None] + self.reads[:6]
                self.write_pending = bool(pipe["iss"] and inputs["mcd_i"])
            else:
                ready = inputs["casc_e_ready_i" if self.direction & 2 else "casc_s_ready_i"]
                if not inputs["mcd_en_i"] or ready:
                    self.write_pending = False

        if not inputs["tile_rst_n"]:
            self.defined = True
            self.fifo.clear()
            self.direction = 0
            self.rx_started = False
            self.cfg_ack = 0
            self.cfg_rdata = 0
        elif self.defined:
            if push:
                self.fifo.append(inputs[f"casc_{rx}_data_i"])
            self.rx_started = True

            self.cfg_ack = int(not self.cfg_ack and inputs["cfg_req_i"])
            self.cfg_rdata = 0
            if self.cfg_ack and inputs["cfg_addr_i"] == self.cfg_offset:
                if inputs["cfg_we_i"]:
                    self.direction = inputs["cfg_wdata_i"] & 3
                else:
                    self.cfg_rdata = self.direction
