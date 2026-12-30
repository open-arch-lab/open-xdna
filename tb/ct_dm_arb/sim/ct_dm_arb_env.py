"""Check the pin-level environment before comparing this cycle's outputs."""

CONTROL = 0x16010
CFG_PINS = ("cfg_req_i", "cfg_we_i", "cfg_addr_i", "cfg_wdata_i")
WORD_MASK = (1 << 32) - 1


def cfg_pins(values):
    return tuple(values[name] for name in CFG_PINS)


def check_address(address):
    return address % 4 == 0 and (address < 0x10000 or address == CONTROL)


class Environment:
    def __init__(self):
        self.previous_requests = None
        self.held_cfg = None
        # Only written words are required to return a specific value by SRAM_RD.
        self.written = [{} for _ in range(8)]
        self.returning = [{} for _ in range(8)]

    def violations(self, values):
        names = set()
        core = values["core_req_i"]
        if any(req["req"] and req["wide"] and req["addr"] & 1 for req in core):
            names.add("DMARB_ENV_CORE")
        if self.previous_requests is not None and any(
            req["commit"] and not previous
            for req, previous in zip(core, self.previous_requests)
        ):
            names.add("DMARB_ENV_CORE")
        if values["rst_n"]:
            if self.held_cfg is not None and cfg_pins(values) != self.held_cfg:
                names.add("CFG_ENV_HOLD")
            if values["cfg_req_i"] and not check_address(values["cfg_addr_i"]):
                names.add("CFG_ENV_ADDR")
        for data, words in zip(values["sram_rdata_i"], self.returning):
            if any((data >> (32 * word)) & WORD_MASK != expected
                   for word, expected in words.items()):
                names.add("DMARB_ENV_SRAM")
        return names

    def observe(self, values, outputs):
        if values["rst_n"]:
            self.previous_requests = [req["req"] for req in values["core_req_i"]]
            if outputs["cfg_ack_o"]:
                self.held_cfg = None
            elif self.held_cfg is None and values["cfg_req_i"]:
                self.held_cfg = cfg_pins(values)
        else:
            self.previous_requests = None
            self.held_cfg = None

        self.returning = [{} for _ in range(8)]
        for bank, memory in enumerate(self.written):
            if not (outputs["sram_ce_o"] >> bank) & 1:
                continue
            row = outputs["sram_addr_o"][bank]
            if (outputs["sram_we_o"] >> bank) & 1:
                words = memory.setdefault(row, {})
                data = outputs["sram_wdata_o"][bank]
                for word in range(4):
                    if (outputs["sram_wmask_o"][bank] >> word) & 1:
                        words[word] = (data >> (32 * word)) & WORD_MASK
            else:
                self.returning[bank] = memory.get(row, {}).copy()
