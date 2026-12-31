"""Cycle model of the stream switch configuration registers."""

# SCFG_WRITE, SCFG_READ, CFG_RAZ_WI. Keep only the implemented bits of each
# word. The address decoder uses the word offset within the 4 KiB page.
MASTER = 0x000
SLAVE = 0x100
SLOT = 0x200
EVENT = 0xF00


class Model:
    def __init__(self, ports):
        self.masters = range(ports.params["NUM_M"])
        self.slaves = range(ports.params["NUM_S"])
        self.slots = range(ports.params["NUM_SLOT"])
        self.masks = {
            **{MASTER + 4 * m: 0xC00000FF for m in self.masters},
            **{SLAVE + 4 * s: 0xC0000000 for s in self.slaves},
            **{SLOT + 4 * n: 0x1F1F0137 for n in self.slots},
            EVENT: 0x3F3F3F3F,
            EVENT + 4: 0x3F3F3F3F,
        }
        self.words = None
        self.ack = 0
        self.rdata = 0

    def comb(self, inputs):
        """SCFG_OUT. All outputs reflect state at the start of the cycle."""
        if self.words is None:
            return {}  # Undefined through the first reset cycle.

        masters = []
        for m in self.masters:
            word = self.words[MASTER + 4 * m]
            masters.append({
                "en": word >> 31,
                "pkt": (word >> 30) & 1,
                "drop": (word >> 7) & 1,
                "sel": word & 0x7F,
            })

        slaves = []
        for s in self.slaves:
            word = self.words[SLAVE + 4 * s]
            slaves.append({"en": word >> 31, "pkt": (word >> 30) & 1})

        slots = []
        for n in self.slots:
            word = self.words[SLOT + 4 * n]
            slots.append({
                "en": (word >> 8) & 1,
                "id": (word >> 24) & 0x1F,
                "mask": (word >> 16) & 0x1F,
                "msel": (word >> 4) & 3,
                "arb": word & 7,
            })

        selectors = []
        for offset in (EVENT, EVENT + 4):
            for shift in (0, 8, 16, 24):
                lane = (self.words[offset] >> shift) & 0x3F
                selectors.append({"mst": lane >> 5, "idx": lane & 0x1F})

        return {
            "cfg_ack_o": self.ack,
            "cfg_rdata_o": self.rdata,
            "mcfg_o": masters,
            "scfg_o": slaves,
            "slot_o": slots,
            "esel_o": selectors,
        }

    def step(self, inputs):
        """Sample the request and update the state for the following cycle."""
        if not inputs["rst_n"]:
            self.words = dict.fromkeys(self.masks, 0)
            self.ack = 0
            self.rdata = 0
            return

        # SCFG_ACK, CFG_ACK, CFG_ONCE. A held request on the response
        # cycle completes the current access and cannot start another one.
        accepted = inputs["cfg_req_i"] and not self.ack
        self.ack = int(accepted)
        self.rdata = 0  # CFG_RDATA outside read responses
        if not accepted or self.words is None:
            return

        offset = inputs["cfg_addr_i"] & 0xFFC
        if inputs["cfg_we_i"]:
            # SCFG_WRITE, CFG_RAZ_WI
            if offset in self.words:
                self.words[offset] = inputs["cfg_wdata_i"] & self.masks[offset]
        else:
            # SCFG_READ, CFG_RDATA, CFG_RAZ_WI
            self.rdata = self.words.get(offset, 0)
