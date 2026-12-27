"""Cycle model for the program-memory arbiter and configuration port."""

PM_DEPTH = 1024
STARVE_LIMIT = 16
PROGRAM_BASE = 0x20000
PROGRAM_LAST = 0x23FFF
MEMORY_CONTROL = 0x36070
MASK32 = (1 << 32) - 1
MASK128 = (1 << 128) - 1


def initial_row(row):
    """Deterministic non-zero contents shared with the SRAM test model."""
    words = []
    for word in range(4):
        value = (0x13579BDF ^ (row * 0x1020304) ^
                 (word * 0x2468ACE) ^ ((row + 1) * (word + 3))) & MASK32
        words.append(value)
    return sum(value << (32 * index) for index, value in enumerate(words))


def valid_program_address(address):
    return PROGRAM_BASE <= address <= PROGRAM_LAST and address % 4 == 0


def program_row(address):
    return (address - PROGRAM_BASE) >> 4


def program_word(address):
    return (address >> 2) & 3


class PmModel:
    """Reference state.  Memory is updated only by the modelled SRAM grant."""

    def __init__(self, depth=PM_DEPTH, starve_limit=STARVE_LIMIT):
        self.depth = int(depth)
        self.starve_limit = int(starve_limit)
        self.memory = [initial_row(row) for row in range(self.depth)]
        self.known = False
        self.after_reset = False
        self.zeroizing = False
        self.zero_row = 0
        self.cfg = None
        self.ack_q = 0
        self.cfg_rdata_q = 0
        self.ack_due = 0
        self.ack_data = 0
        self.fetch_valid_q = 0
        self.fetch_data_q = 0

    @staticmethod
    def _new_cfg(values):
        address = int(values["cfg_addr_i"])
        pm = valid_program_address(address)
        return {
            "pm": pm,
            "we": int(values["cfg_we_i"]),
            "addr": address,
            "wdata": int(values["cfg_wdata_i"]) & MASK32,
            "used": False,
            "wait": 0,
            "inzero": False,
        }

    def _candidate(self, values):
        if self.cfg is not None:
            return self.cfg
        if (self.known and values["rst_n"] and values["cfg_req_i"] and
                not self.ack_q):
            return self._new_cfg(values)
        return None

    def _decision(self, values):
        rst_n = bool(values["rst_n"])
        candidate = self._candidate(values)
        forced = bool(candidate and candidate["pm"] and not candidate["used"] and
                      not self.zeroizing and
                      candidate["wait"] >= self.starve_limit)
        pm_rdy = bool(self.known and not self.after_reset and
                      not self.zeroizing and not forced)
        fetch = bool(rst_n and not self.zeroizing and values["pm_req_i"] and
                     pm_rdy)
        cfg_grant = bool(rst_n and not self.zeroizing and candidate and
                         candidate["pm"] and not candidate["used"] and not fetch)
        return candidate, forced, pm_rdy, fetch, cfg_grant

    def comb(self, values):
        if not self.known:
            return {name: None for name in (
                "pm_rdy_o", "pm_rvalid_o", "pm_rdata_o", "cfg_ack_o",
                "cfg_rdata_o", "sram_ce_o", "sram_we_o", "sram_addr_o",
                "sram_wmask_o", "sram_wdata_o")}

        _, forced, pm_rdy, fetch, cfg_grant = self._decision(values)
        result = {
            "pm_rdy_o": int(pm_rdy),
            "pm_rvalid_o": int(self.fetch_valid_q),
            "pm_rdata_o": self.fetch_data_q if self.fetch_valid_q else None,
            "cfg_ack_o": int(self.ack_q),
            "cfg_rdata_o": int(self.cfg_rdata_q),
            "sram_ce_o": 0,
            "sram_we_o": None,
            "sram_addr_o": None,
            "sram_wmask_o": None,
            "sram_wdata_o": None,
        }
        if values["rst_n"] and self.zeroizing:
            result.update(sram_ce_o=1, sram_we_o=1,
                          sram_addr_o=self.zero_row, sram_wmask_o=0xf,
                          sram_wdata_o=0)
        elif values["rst_n"] and fetch:
            result.update(sram_ce_o=1, sram_we_o=0,
                          sram_addr_o=int(values["pm_addr_i"]) & (self.depth - 1))
        elif values["rst_n"] and cfg_grant:
            cfg = self._candidate(values)
            word = program_word(cfg["addr"])
            result["sram_ce_o"] = 1
            result["sram_we_o"] = cfg["we"]
            result["sram_addr_o"] = program_row(cfg["addr"])
            if cfg["we"]:
                result["sram_wmask_o"] = 1 << word
                expected_value = (cfg["wdata"] & MASK32) << (32 * word)
                expected_mask = MASK32 << (32 * word)
                result["sram_wdata_o"] = (expected_value, expected_mask)
        return result

    def step(self, values):
        rst_n = bool(values["rst_n"])
        if not rst_n:
            self.known = True
            self.after_reset = True
            self.zeroizing = False
            self.zero_row = 0
            self.cfg = None
            self.ack_q = 0
            self.cfg_rdata_q = 0
            self.ack_due = 0
            self.ack_data = 0
            self.fetch_valid_q = 0
            self.fetch_data_q = 0
            return

        candidate, _, _, fetch, cfg_grant = self._decision(values)
        zeroizing_before = self.zeroizing
        cfg_new = self.cfg is None and values["cfg_req_i"] and not self.ack_q
        new_cfg = self._new_cfg(values) if cfg_new else None
        if cfg_new:
            self.cfg = new_cfg
            candidate = new_cfg
            if not new_cfg["pm"]:
                if values["cfg_we_i"] and (values["cfg_wdata_i"] & 1) and not self.zeroizing:
                    self.zeroizing = True
                    self.zero_row = 0
                self.ack_due = 1
                self.ack_data = (1 if self.zeroizing else 0) if not values["cfg_we_i"] else 0

        # Current outputs are from the state before this edge.  A new read
        # result and a new acknowledge become visible on a later beat.
        next_fetch_valid = int(fetch)
        next_fetch_data = 0
        next_ack = 0
        next_cfg_rdata = 0
        if fetch:
            row = int(values["pm_addr_i"]) & (self.depth - 1)
            next_fetch_data = self.memory[row]

        if cfg_grant and candidate is not None:
            row = program_row(candidate["addr"])
            word = program_word(candidate["addr"])
            if candidate["we"]:
                mask = MASK32 << (32 * word)
                self.memory[row] = ((self.memory[row] & ~mask) |
                                    ((candidate["wdata"] & MASK32) << (32 * word)))
            else:
                next_ack_data = (self.memory[row] >> (32 * word)) & MASK32
                self.ack_data = next_ack_data
            candidate["used"] = True
            # A program access uses SRAM on its acceptance beat, receives
            # the registered data on the next beat, and acknowledges on the
            # following beat.
            self.ack_due = 2

        if zeroizing_before:
            self.memory[self.zero_row] = 0
            if self.zero_row == self.depth - 1:
                self.zeroizing = False
                self.zero_row = 0
            else:
                self.zero_row += 1

        if candidate is not None and candidate["pm"] and not candidate["used"]:
            if zeroizing_before:
                candidate["wait"] = 0
            elif fetch:
                candidate["wait"] += 1

        if self.ack_q:
            self.cfg = None
            self.cfg_rdata_q = 0
        elif self.ack_due:
            if self.ack_due == 1:
                next_ack = 1
                next_cfg_rdata = self.ack_data if self.cfg and not self.cfg["we"] else 0
                self.ack_due = 0
            else:
                self.ack_due -= 1

        self.fetch_valid_q = next_fetch_valid
        self.fetch_data_q = next_fetch_data
        self.ack_q = next_ack
        if next_ack:
            self.cfg_rdata_q = next_cfg_rdata
        self.after_reset = False
