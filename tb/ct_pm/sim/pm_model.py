"""Independent cycle model for the ct_pm pin contract.

The model deliberately has no implementation-state hooks. A cycle is evaluated
in two phases. :meth:`comb` describes pins during the cycle and :meth:`step`
advances the reference state at its rising edge.
"""

PM_DEPTH = 1024
STARVE_LIMIT = 16
PROGRAM_BASE = 0x20000
PROGRAM_LAST = 0x23FFF
MEMORY_CONTROL = 0x36070
MASK32 = (1 << 32) - 1
MASK128 = (1 << 128) - 1


def initial_row(row):
    """Deterministic stand-in contents used by the pin-level SRAM model."""
    words = [
        (0x13579BDF ^ (row * 0x1020304) ^
         (word * 0x2468ACE) ^ ((row + 1) * (word + 3))) & MASK32
        for word in range(4)
    ]
    return sum(value << (32 * word) for word, value in enumerate(words))


def valid_program_address(address):
    return PROGRAM_BASE <= address <= PROGRAM_LAST and address % 4 == 0


def program_row(address):
    return (int(address) - PROGRAM_BASE) >> 4


def program_word(address):
    return (int(address) >> 2) & 3


class PmModel:
    """Port-only reference state for one ct_pm instance."""

    def __init__(self, depth=PM_DEPTH, starve_limit=STARVE_LIMIT):
        self.depth = int(depth)
        self.starve_limit = int(starve_limit)
        self.memory = [initial_row(row) for row in range(self.depth)]

        # Power-up is undefined. The first reset edge establishes the model.
        self.known = False
        self.after_reset = False
        self.zeroizing = False
        self.zero_row = 0

        # One held configuration request and its registered response.
        self.cfg = None
        self.ack_q = 0
        self.cfg_rdata_q = 0
        self.ack_due = 0
        self.ack_data = 0

        # One-cycle fetch response.
        self.fetch_valid_q = 0
        self.fetch_data_q = 0

    @staticmethod
    def _new_cfg(values):
        address = int(values["cfg_addr_i"])
        return {
            "pm": valid_program_address(address),
            "we": int(values["cfg_we_i"]),
            "addr": address,
            "wdata": int(values["cfg_wdata_i"]) & MASK32,
            "used": False,
            "wait": 0,
        }

    def _candidate(self, values):
        if self.cfg is not None:
            return self.cfg
        if (self.known and values["rst_n"] and values["cfg_req_i"] and
                not self.ack_q):
            return self._new_cfg(values)
        return None

    def decision(self, values):
        """Return the PM_GRANT table decision for this cycle."""
        rst_n = bool(values["rst_n"])
        candidate = self._candidate(values)
        forced = bool(candidate and candidate["pm"] and
                      not candidate["used"] and not self.zeroizing and
                      candidate["wait"] >= self.starve_limit)
        pm_rdy = bool(self.known and not self.after_reset and
                      not self.zeroizing and not forced)
        fetch = bool(rst_n and not self.zeroizing and
                     values["pm_req_i"] and pm_rdy)
        cfg_grant = bool(rst_n and not self.zeroizing and candidate and
                         candidate["pm"] and not candidate["used"] and
                         not fetch)
        zero_grant = bool(rst_n and self.zeroizing)
        return {
            "candidate": candidate,
            "forced": forced,
            "pm_rdy": pm_rdy,
            "fetch": fetch,
            "cfg_grant": cfg_grant,
            "zero_grant": zero_grant,
        }

    def comb(self, values):
        """Return outputs defined by the specification during this cycle."""
        if not self.known:
            return {name: None for name in (
                "pm_rdy_o", "pm_rvalid_o", "pm_rdata_o", "cfg_ack_o",
                "cfg_rdata_o", "sram_ce_o", "sram_we_o", "sram_addr_o",
                "sram_wmask_o", "sram_wdata_o")}

        choice = self.decision(values)
        result = {
            # These are registered outputs, except pm_rdy which is a
            # registered-state combination. A reset cycle still exposes the
            # values from the preceding state until its rising edge.
            "pm_rdy_o": int(choice["pm_rdy"]),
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

        if not values["rst_n"]:
            # PM_RST defines only CE on the reset cycle. Registered response
            # pins deliberately retain the previous cycle's values.
            return result

        if choice["zero_grant"]:
            result.update(sram_ce_o=1, sram_we_o=1,
                          sram_addr_o=self.zero_row, sram_wmask_o=0xF,
                          sram_wdata_o=0)
        elif choice["fetch"]:
            result.update(sram_ce_o=1, sram_we_o=0,
                          sram_addr_o=int(values["pm_addr_i"]) &
                                      (self.depth - 1))
        elif choice["cfg_grant"]:
            cfg = choice["candidate"]
            word = program_word(cfg["addr"])
            result.update(sram_ce_o=1, sram_we_o=cfg["we"],
                          sram_addr_o=program_row(cfg["addr"]))
            if cfg["we"]:
                mask = MASK32 << (32 * word)
                value = (cfg["wdata"] & MASK32) << (32 * word)
                result["sram_wmask_o"] = 1 << word
                # Only the selected word is defined by PM_CFG_WR.
                result["sram_wdata_o"] = (value, mask)
            else:
                # PM_CFG_RD leaves write mask and write data undefined.
                # The scoreboard must skip both fields on a read grant.
                result["sram_wmask_o"] = None
                result["sram_wdata_o"] = None
        return result

    def step(self, values):
        """Advance state at the end of the cycle described by ``values``."""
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

        choice = self.decision(values)
        candidate = choice["candidate"]
        zeroizing_before = self.zeroizing
        cfg_new = (self.cfg is None and values["cfg_req_i"] and
                   not self.ack_q)
        new_cfg = self._new_cfg(values) if cfg_new else None

        next_fetch_valid = int(choice["fetch"])
        next_fetch_data = 0
        next_ack = 0
        next_cfg_rdata = 0

        if choice["fetch"]:
            row = int(values["pm_addr_i"]) & (self.depth - 1)
            next_fetch_data = self.memory[row]

        if cfg_new:
            self.cfg = new_cfg
            candidate = new_cfg
            if not new_cfg["pm"]:
                # MEMORY_CONTROL is the only implemented non-program
                # register. Bit zero alone starts zeroisation.
                if (values["cfg_addr_i"] == MEMORY_CONTROL and
                        values["cfg_we_i"] and
                        (int(values["cfg_wdata_i"]) & 1) and
                        not self.zeroizing):
                    self.zeroizing = True
                    self.zero_row = 0
                self.ack_due = 1
                if not values["cfg_we_i"]:
                    self.ack_data = 1 if self.zeroizing else 0
                else:
                    self.ack_data = 0

        if choice["cfg_grant"] and candidate is not None:
            row = program_row(candidate["addr"])
            word = program_word(candidate["addr"])
            if candidate["we"]:
                mask = MASK32 << (32 * word)
                self.memory[row] = ((self.memory[row] & ~mask) |
                                    ((candidate["wdata"] & MASK32) <<
                                     (32 * word))) & MASK128
            else:
                self.ack_data = (self.memory[row] >> (32 * word)) & MASK32
            candidate["used"] = True
            self.ack_due = 2

        # Pending response scheduling is performed after current acceptance.
        # This gives a control register its one-cycle response and a program
        # SRAM access its two-cycle response.
        if self.ack_q:
            # CFG_ONCE: a request visible in an ack cycle cannot be accepted
            # again until the following cycle.
            self.cfg = None
            self.cfg_rdata_q = 0
        elif self.ack_due:
            if self.ack_due == 1:
                next_ack = 1
                next_cfg_rdata = (self.ack_data if self.cfg and
                                  not self.cfg["we"] else 0)
                self.ack_due = 0
            else:
                self.ack_due -= 1

        # A zeroisation write starts one cycle after its control write is
        # accepted, and writes one row at each subsequent cycle.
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
            elif choice["fetch"]:
                candidate["wait"] += 1

        self.fetch_valid_q = next_fetch_valid
        self.fetch_data_q = next_fetch_data
        self.ack_q = next_ack
        if next_ack:
            self.cfg_rdata_q = next_cfg_rdata
        self.after_reset = False
