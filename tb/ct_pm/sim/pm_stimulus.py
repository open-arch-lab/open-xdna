"""Directed and constrained-random traces for ct_pm.

The directed trace is partitioned into named rule scenarios.  Names identify a
trace segment only.  Coverage derives every hit from pins and the independent
reference model, never from an excitation-side flag.
"""

import random

from pm_model import (MEMORY_CONTROL, PM_DEPTH, PROGRAM_BASE, PmModel)


class TraceBuilder:
    def __init__(self, seed=1, label="directed"):
        self.rng = random.Random(seed)
        self.model = PmModel()
        self.trace = []
        self.label = label

    def _random_values(self):
        return (self.rng.randrange(PM_DEPTH), self.rng.getrandbits(20),
                self.rng.getrandbits(32))

    def add(self, rst_n=1, pm_req=None, pm_addr=None, cfg_req=None,
            cfg_we=None, cfg_addr=None, cfg_wdata=None, label=None):
        random_pm_addr, random_cfg_addr, random_cfg_data = self._random_values()
        if pm_req is None:
            pm_req = bool(self.rng.randrange(2))
        if pm_addr is None:
            pm_addr = random_pm_addr
        if cfg_req is None:
            cfg_req = 0

        # CFG_ENV_HOLD is satisfied for every legal directed/random request.
        # A reset cycle is exempt and is allowed to vary all fields.
        if self.model.cfg is not None and rst_n:
            cfg_req = 1
            cfg_we = self.model.cfg["we"]
            cfg_addr = self.model.cfg["addr"]
            cfg_wdata = self.model.cfg["wdata"]
        else:
            if cfg_we is None:
                cfg_we = self.rng.randrange(2)
            if cfg_addr is None:
                cfg_addr = random_cfg_addr
            if cfg_wdata is None:
                cfg_wdata = random_cfg_data

        values = {
            "rst_n": int(bool(rst_n)),
            "pm_req_i": int(bool(pm_req)),
            "pm_addr_i": int(pm_addr) & (PM_DEPTH - 1),
            "cfg_req_i": int(bool(cfg_req)),
            "cfg_we_i": int(bool(cfg_we)),
            "cfg_addr_i": int(cfg_addr) & ((1 << 20) - 1),
            "cfg_wdata_i": int(cfg_wdata) & ((1 << 32) - 1),
        }
        if self.model.cfg is not None and rst_n:
            values.update({
                "cfg_req_i": 1,
                "cfg_we_i": self.model.cfg["we"],
                "cfg_addr_i": self.model.cfg["addr"],
                "cfg_wdata_i": self.model.cfg["wdata"],
            })
        values["label"] = self.label if label is None else label
        self.trace.append(values)
        self.model.step(values)
        return values

    def reset(self, label=None, held=False):
        if held:
            return self.add(rst_n=0, pm_req=1, pm_addr=self.rng.randrange(PM_DEPTH),
                            cfg_req=1, cfg_we=self.rng.randrange(2),
                            cfg_addr=PROGRAM_BASE, cfg_wdata=self.rng.getrandbits(32),
                            label=label)
        return self.add(rst_n=0, pm_req=self.rng.randrange(2),
                        pm_addr=self.rng.randrange(PM_DEPTH),
                        cfg_req=self.rng.randrange(2),
                        cfg_we=self.rng.randrange(2),
                        cfg_addr=self.rng.getrandbits(20),
                        cfg_wdata=self.rng.getrandbits(32), label=label)

    def cfg_access(self, address, write=False, data=0, pm_req=0, label=None,
                   max_beats=10000):
        """Issue one request and retain it until its observed response."""
        self.add(pm_req=pm_req, cfg_req=1, cfg_we=int(write),
                 cfg_addr=address, cfg_wdata=data, label=label)
        for _ in range(max_beats):
            if self.model.cfg is None and not self.model.ack_q:
                return
            self.add(pm_req=pm_req, label=label)
        raise RuntimeError(f"configuration access did not complete: {address:#x}")

    def drain(self, label=None, count=4):
        for _ in range(count):
            self.add(pm_req=0, label=label)

    def finish(self):
        return self.trace


def _fetch_run(builder, count, start=0, label=None, pm_req=1):
    for index in range(count):
        builder.add(pm_req=pm_req, pm_addr=(start + index) % PM_DEPTH,
                    label=label)


def _fresh(builder, label):
    builder.reset(label)
    # This first post-reset cycle is intentionally explicit for PM_RDY.
    builder.add(pm_req=0, label=label)


def _start_zero(builder, label):
    builder.cfg_access(MEMORY_CONTROL, True, 1, pm_req=0, label=label)


def _zero_until(builder, label, fetch=True, stop_before_last=False):
    while builder.model.zeroizing:
        last = builder.model.zero_row == PM_DEPTH - 1
        if stop_before_last and last:
            break
        builder.add(pm_req=int(fetch), pm_addr=builder.model.zero_row,
                    label=label)


def _zero_to_last(builder, label, fetch=True):
    """Complete rows 0..1022 and leave row 1023 for a control window."""
    while builder.model.zeroizing and builder.model.zero_row < PM_DEPTH - 1:
        builder.add(pm_req=int(fetch), pm_addr=builder.model.zero_row,
                    label=label)
    if not builder.model.zeroizing or builder.model.zero_row != PM_DEPTH - 1:
        raise RuntimeError("zeroisation did not reach the final row")


def _finish_pending(builder, label):
    while builder.model.cfg is not None or builder.model.ack_q:
        builder.add(pm_req=0, label=label)


def _continuous_cfg(builder, address, write=False, data=0, label=None,
                    max_beats=10000):
    """Hold a legal configuration request while fetch traffic stays asserted."""
    builder.add(pm_req=1, cfg_req=1, cfg_we=int(write), cfg_addr=address,
                cfg_wdata=data, label=label)
    for _ in range(max_beats):
        if builder.model.cfg is None and not builder.model.ack_q:
            return
        builder.add(pm_req=1, pm_addr=builder.rng.randrange(PM_DEPTH),
                    label=label)
    raise RuntimeError(f"continuous configuration access did not complete: {address:#x}")


def _starve(builder, label, wait=16, row=7, final_idle=True, word=0):
    address = PROGRAM_BASE + row * 16 + word * 4
    builder.add(pm_req=1, pm_addr=row, cfg_req=1, cfg_we=0,
                cfg_addr=address, cfg_wdata=0, label=label)
    for index in range(wait - 1):
        builder.add(pm_req=1, pm_addr=(row + index + 1) % PM_DEPTH,
                    label=label)
    if final_idle:
        builder.add(pm_req=0, label=label)
    _finish_pending(builder, label)


def _reset_many(builder, label):
    # Three consecutive reset cycles with both requests active, then a normal
    # cycle.  The second and later reset cycles are independently checked.
    for _ in range(3):
        builder.reset(label, held=True)
    builder.add(pm_req=0, label=label)


def directed():
    """Build all 38 named, non-random coverage scenarios."""
    b = TraceBuilder(17)
    b.reset("bootstrap reset")

    # 1. PM_GRANT, all five rows in the table.
    _fresh(b, "01_PM_GRANT_RESET")
    b.add(pm_req=0, label="01_PM_GRANT_NONE")
    b.add(pm_req=1, pm_addr=0, label="01_PM_GRANT_FETCH")
    b.cfg_access(PROGRAM_BASE, False, pm_req=0, label="01_PM_GRANT_CFG")
    _start_zero(b, "01_PM_GRANT_ZERO")
    b.add(pm_req=0, label="01_PM_GRANT_ZERO")
    _zero_until(b, "01_PM_GRANT_ZERO")
    _finish_pending(b, "01_PM_GRANT_ZERO")

    # 2. Fetch and configuration compete in the same cycle.
    _fresh(b, "02_PM_GRANT_COMPETE")
    b.add(pm_req=1, pm_addr=3, cfg_req=1, cfg_we=0,
          cfg_addr=PROGRAM_BASE + 16, cfg_wdata=0,
          label="02_PM_GRANT_COMPETE")
    _finish_pending(b, "02_PM_GRANT_COMPETE")

    # 3. Both requests wait during zeroisation.
    _fresh(b, "03_PM_GRANT_ZERO_WAIT")
    _start_zero(b, "03_PM_GRANT_ZERO_WAIT")
    b.add(pm_req=1, pm_addr=4, cfg_req=1, cfg_we=0,
          cfg_addr=PROGRAM_BASE + 32, cfg_wdata=0,
          label="03_PM_GRANT_ZERO_WAIT")
    _zero_until(b, "03_PM_GRANT_ZERO_WAIT")
    _finish_pending(b, "03_PM_GRANT_ZERO_WAIT")

    # 4, 5, 6, 7. PM_RDY reset, zero boundaries, and forced configuration.
    _fresh(b, "04_PM_RDY_RESET_FIRST")
    _start_zero(b, "05_PM_RDY_ZERO_START")
    b.add(pm_req=1, pm_addr=0, label="05_PM_RDY_ZERO_START")
    _zero_until(b, "06_PM_RDY_ZERO_END", stop_before_last=True)
    b.add(pm_req=1, pm_addr=PM_DEPTH - 1, label="06_PM_RDY_ZERO_END")
    b.add(pm_req=1, pm_addr=0, label="06_PM_RDY_ZERO_END")
    _finish_pending(b, "06_PM_RDY_ZERO_END")
    _starve(b, "07_PM_RDY_FORCE", wait=16, row=11)

    # 8, 9, 10. Starvation exact limit, pre-limit hole, and repeated cfg.
    _starve(b, "08_PM_STARVE_EXACT", wait=16, row=12)
    _starve(b, "09_PM_STARVE_PRELIMIT", wait=15, row=13, final_idle=True)
    for row in range(3):
        b.cfg_access(PROGRAM_BASE + (20 + row) * 16, False, pm_req=0,
                     label="10_PM_STARVE_CONSECUTIVE")
    # Three adjacent forced uses with fetch held continuously.
    for row in range(3):
        _starve(b, "10_PM_STARVE_CONSECUTIVE", wait=16, row=40 + row)
    # Exercise every short wait from two through fourteen fetch cycles.
    for wait, row in enumerate(range(2, 15), start=2):
        _starve(b, "10_PM_STARVE_WAIT_RANGE", wait=wait, row=100 + row)

    # 11, 12, 13. Fetch patterns.
    _fetch_run(b, 24, 0, "11_PM_FETCH_CONTINUOUS")
    b.add(pm_req=1, pm_addr=0, label="12_PM_FETCH_FIRST_LAST")
    b.add(pm_req=1, pm_addr=PM_DEPTH - 1, label="12_PM_FETCH_FIRST_LAST")
    for row in range(4):
        b.add(pm_req=1, pm_addr=row, label="13_PM_FETCH_ALTERNATE")
        b.cfg_access(PROGRAM_BASE + row * 16, False, pm_req=0,
                     label="13_PM_FETCH_ALTERNATE")

    # 14, 15, 16, 17. Program configuration addressing and timing.
    row = 24
    for word in range(4):
        b.cfg_access(PROGRAM_BASE + row * 16 + word * 4, True,
                     0xA5000000 | word, pm_req=0,
                     label="14_PM_CFG_WR_FOUR_WORDS")
    b.cfg_access(PROGRAM_BASE + row * 16, False, pm_req=0,
                 label="14_PM_CFG_WR_FOUR_WORDS")
    # A fetch appears in the cycle directly after the write grant.
    address = PROGRAM_BASE + 25 * 16
    b.add(pm_req=0, cfg_req=1, cfg_we=1, cfg_addr=address,
          cfg_wdata=0x11223344, label="15_PM_CFG_WR_IMMEDIATE_FETCH")
    while b.model.cfg is not None and not b.model.cfg["used"]:
        b.add(pm_req=0, label="15_PM_CFG_WR_IMMEDIATE_FETCH")
    b.add(pm_req=1, pm_addr=25, label="15_PM_CFG_WR_IMMEDIATE_FETCH")
    _finish_pending(b, "15_PM_CFG_WR_IMMEDIATE_FETCH")
    for word in range(4):
        b.cfg_access(PROGRAM_BASE + row * 16 + word * 4, False,
                     pm_req=0, label="16_PM_CFG_RD_FOUR_WORDS")
    b.cfg_access(PROGRAM_BASE, False, pm_req=0, label="17_PM_CFG_RD_FIRST_LAST")
    # Re-issue an identical access on the following request opportunity.
    b.cfg_access(PROGRAM_BASE, False, pm_req=0, label="17_PM_CFG_RD_FIRST_LAST")
    b.cfg_access(PROGRAM_BASE + (PM_DEPTH - 1) * 16 + 12, False,
                 pm_req=0, label="17_PM_CFG_RD_FIRST_LAST")

    # 18, 19. Full zero followed by per-row reads, with fetch held during it.
    _fresh(b, "18_PM_ZERO_READBACK")
    _start_zero(b, "18_PM_ZERO_READBACK")
    _zero_until(b, "19_PM_ZERO_FETCH", fetch=True)
    _finish_pending(b, "19_PM_ZERO_FETCH")
    for row in range(PM_DEPTH):
        b.cfg_access(PROGRAM_BASE + row * 16, False, pm_req=0,
                     label="18_PM_ZERO_READBACK")

    # 20, 21, 22, 23, 24. MEMORY_CONTROL reads and writes on both sides.
    _fresh(b, "20_PM_ZERO_REG_BEFORE")
    b.cfg_access(MEMORY_CONTROL, False, pm_req=0, label="20_PM_ZERO_REG_BEFORE")
    _start_zero(b, "21_PM_ZERO_REG_DURING")
    b.add(pm_req=1, cfg_req=1, cfg_we=0, cfg_addr=MEMORY_CONTROL,
          cfg_wdata=0, label="21_PM_ZERO_REG_DURING")
    _zero_until(b, "21_PM_ZERO_REG_DURING", fetch=True)
    _finish_pending(b, "21_PM_ZERO_REG_DURING")
    b.cfg_access(MEMORY_CONTROL, False, pm_req=0, label="22_PM_ZERO_REG_AFTER")
    _start_zero(b, "23_PM_ZERO_REG_WRITE_ONE")
    b.add(pm_req=0, cfg_req=1, cfg_we=1, cfg_addr=MEMORY_CONTROL,
          cfg_wdata=1, label="23_PM_ZERO_REG_WRITE_ONE")
    _finish_pending(b, "23_PM_ZERO_REG_WRITE_ONE")
    b.cfg_access(MEMORY_CONTROL, True, 0xFFFFFFFE, pm_req=0,
                 label="24_PM_ZERO_REG_WRITE_ZERO")

    # 37. A bit-one control write shares the final row-1023 zero grant.  It
    # must acknowledge without starting a second 1024-row pass, then a normal
    # control read is accepted.
    _fresh(b, "37_PM_ZERO_LAST_WRITE")
    _start_zero(b, "37_PM_ZERO_LAST_WRITE")
    _zero_to_last(b, "37_PM_ZERO_LAST_WRITE", fetch=True)
    b.add(pm_req=0, cfg_req=1, cfg_we=1, cfg_addr=MEMORY_CONTROL,
          cfg_wdata=1, label="37_PM_ZERO_LAST_WRITE")
    _finish_pending(b, "37_PM_ZERO_LAST_WRITE")
    b.cfg_access(MEMORY_CONTROL, False, pm_req=0,
                 label="37_PM_ZERO_LAST_WRITE")

    # 38. A status read is accepted on row 1023.  Its response observes the
    # zeroising state sampled on that request, then a later read observes 0.
    _fresh(b, "38_PM_ZERO_LAST_READ")
    _start_zero(b, "38_PM_ZERO_LAST_READ")
    _zero_to_last(b, "38_PM_ZERO_LAST_READ", fetch=True)
    b.add(pm_req=0, cfg_req=1, cfg_we=0, cfg_addr=MEMORY_CONTROL,
          cfg_wdata=0, label="38_PM_ZERO_LAST_READ")
    _finish_pending(b, "38_PM_ZERO_LAST_READ")
    b.cfg_access(MEMORY_CONTROL, False, pm_req=0,
                 label="38_PM_ZERO_LAST_READ")

    # 25, 26, 27. Program reads/writes wait through zero and race its end.
    _fresh(b, "25_PM_ZERO_WAIT_READ")
    _start_zero(b, "25_PM_ZERO_WAIT_READ")
    b.add(pm_req=0, cfg_req=1, cfg_we=0, cfg_addr=PROGRAM_BASE + 64 * 16,
          cfg_wdata=0, label="25_PM_ZERO_WAIT_READ")
    _zero_until(b, "25_PM_ZERO_WAIT_READ")
    _finish_pending(b, "25_PM_ZERO_WAIT_READ")
    _fresh(b, "26_PM_ZERO_WAIT_WRITE")
    _start_zero(b, "26_PM_ZERO_WAIT_WRITE")
    b.add(pm_req=1, cfg_req=1, cfg_we=1, cfg_addr=PROGRAM_BASE + 65 * 16,
          cfg_wdata=0xDEADBEEF, label="26_PM_ZERO_WAIT_WRITE")
    _zero_until(b, "26_PM_ZERO_WAIT_WRITE")
    _finish_pending(b, "26_PM_ZERO_WAIT_WRITE")
    _fresh(b, "27_PM_ZERO_END_FETCH")
    _start_zero(b, "27_PM_ZERO_END_FETCH")
    b.add(pm_req=1, pm_addr=PM_DEPTH - 1, cfg_req=1, cfg_we=0,
          cfg_addr=PROGRAM_BASE + 72 * 16, cfg_wdata=0,
          label="27_PM_ZERO_END_FETCH")
    _zero_until(b, "27_PM_ZERO_END_FETCH", stop_before_last=True)
    b.add(pm_req=1, pm_addr=PM_DEPTH - 1, label="27_PM_ZERO_END_FETCH")
    b.add(pm_req=1, pm_addr=0, label="27_PM_ZERO_END_FETCH")
    _finish_pending(b, "27_PM_ZERO_END_FETCH")

    # 28, 29, 30. Bound and loss properties under sustained traffic.
    _fresh(b, "28_PM_CFG_BOUND_FETCH")
    b.add(pm_req=1, cfg_req=1, cfg_we=0, cfg_addr=PROGRAM_BASE + 70 * 16,
          cfg_wdata=0, label="28_PM_CFG_BOUND_FETCH")
    for row in range(40):
        b.add(pm_req=1, pm_addr=row, label="28_PM_CFG_BOUND_FETCH")
    _finish_pending(b, "28_PM_CFG_BOUND_FETCH")
    _fresh(b, "29_PM_CFG_BOUND_INTERRUPTED")
    b.add(pm_req=1, cfg_req=1, cfg_we=0, cfg_addr=PROGRAM_BASE + 71 * 16,
          cfg_wdata=0, label="29_PM_CFG_BOUND_INTERRUPTED")
    for index in range(20):
        b.add(pm_req=(index % 3 != 0), pm_addr=100 + index,
              label="29_PM_CFG_BOUND_INTERRUPTED")
    _finish_pending(b, "29_PM_CFG_BOUND_INTERRUPTED")
    _fresh(b, "30_PM_FETCH_LOSS")
    # Keep fetch and configuration requests continuously asserted through the
    # starvation interval.  Both directions are required for the loss rule.
    _continuous_cfg(b, PROGRAM_BASE + 80 * 16, write=False, data=0,
                    label="30_PM_FETCH_LOSS")
    _continuous_cfg(b, PROGRAM_BASE + 81 * 16, write=True, data=0xCAFEBABE,
                    label="30_PM_FETCH_LOSS")

    # 31, 32, 33, 34. Reset boundaries, including a mid-zero reset.
    _fresh(b, "31_PM_RST_PARTIAL_ZERO")
    # A pending response is visible on the reset sampling edge.
    b.add(pm_req=0, cfg_req=1, cfg_we=0, cfg_addr=PROGRAM_BASE + 96 * 16,
          cfg_wdata=0, label="31_PM_RST_PARTIAL_ZERO")
    b.add(pm_req=0, label="31_PM_RST_PARTIAL_ZERO")
    b.reset("31_PM_RST_PARTIAL_ZERO")
    # Reset on the first zero row and again at the last row boundary.
    _fresh(b, "31_PM_RST_PARTIAL_ZERO")
    b.add(pm_req=0, cfg_req=1, cfg_we=1, cfg_addr=MEMORY_CONTROL,
          cfg_wdata=1, label="31_PM_RST_PARTIAL_ZERO")
    b.reset("31_PM_RST_PARTIAL_ZERO")
    _fresh(b, "31_PM_RST_PARTIAL_ZERO")
    _start_zero(b, "31_PM_RST_PARTIAL_ZERO")
    _zero_until(b, "31_PM_RST_PARTIAL_ZERO", fetch=True, stop_before_last=False)
    # The loop has finished zeroing. Start another zero operation and interrupt
    # it halfway so the low and high halves can be read back afterwards.
    _start_zero(b, "31_PM_RST_PARTIAL_ZERO")
    for row in range(PM_DEPTH // 2):
        b.add(pm_req=1, pm_addr=row, label="31_PM_RST_PARTIAL_ZERO")
    b.reset("31_PM_RST_PARTIAL_ZERO")
    _fetch_run(b, 8, 0, "31_PM_RST_PARTIAL_ZERO")
    _fetch_run(b, 8, PM_DEPTH - 8, "31_PM_RST_PARTIAL_ZERO")
    _reset_many(b, "32_PM_RST_CONSECUTIVE")
    # Keep one legal request asserted before, during and after reset.
    _fresh(b, "32_PM_RST_HOLD_REQUEST")
    held_addr = PROGRAM_BASE + 97 * 16
    b.add(pm_req=1, cfg_req=1, cfg_we=0, cfg_addr=held_addr,
          cfg_wdata=0, label="32_PM_RST_HOLD_REQUEST")
    b.reset("32_PM_RST_HOLD_REQUEST", held=True)
    b.add(pm_req=0, cfg_req=1, cfg_we=0, cfg_addr=held_addr,
          cfg_wdata=0, label="32_PM_RST_HOLD_REQUEST")
    _finish_pending(b, "32_PM_RST_HOLD_REQUEST")
    b.add(pm_req=1, pm_addr=9, label="33_PM_RST_MID_FETCH")
    b.reset("33_PM_RST_MID_FETCH", held=True)
    _fresh(b, "34_PM_RST_MID_CFG_WRITE")
    address = PROGRAM_BASE + 90 * 16
    b.add(pm_req=0, cfg_req=1, cfg_we=1, cfg_addr=address,
          cfg_wdata=0x55667788, label="34_PM_RST_MID_CFG_WRITE")
    while b.model.cfg is not None and not b.model.cfg["used"]:
        b.add(pm_req=0, label="34_PM_RST_MID_CFG_WRITE")
    b.reset("34_PM_RST_MID_CFG_WRITE", held=True)

    # 35, 36. Environment monitoring and legal aligned endpoints.
    _fresh(b, "35_CFG_ENV_HOLD")
    b.add(pm_req=1, cfg_req=1, cfg_we=0, cfg_addr=PROGRAM_BASE + 91 * 16,
          cfg_wdata=0, label="35_CFG_ENV_HOLD")
    for index in range(5):
        b.add(pm_req=1, pm_addr=200 + index, label="35_CFG_ENV_HOLD")
    _finish_pending(b, "35_CFG_ENV_HOLD")
    b.cfg_access(PROGRAM_BASE, False, pm_req=0, label="36_CFG_ENV_ADDR")
    b.cfg_access(PROGRAM_BASE + 0x3FFC, False, pm_req=0,
                 label="36_CFG_ENV_ADDR")

    # 39. Boundary fetches keep an already accepted program configuration
    # request waiting.  Run both the first and last row under the same label.
    for row, cfg_addr in ((0, PROGRAM_BASE),
                          (PM_DEPTH - 1, PROGRAM_BASE + 0x3FFC)):
        _fresh(b, "39_PM_GRANT_BOUNDARY_CFG_WAIT")
        b.add(pm_req=1, pm_addr=row, cfg_req=1, cfg_we=0,
              cfg_addr=cfg_addr, cfg_wdata=0,
              label="39_PM_GRANT_BOUNDARY_CFG_WAIT")
        for _ in range(18):
            b.add(pm_req=1, pm_addr=row,
                  label="39_PM_GRANT_BOUNDARY_CFG_WAIT")
        _finish_pending(b, "39_PM_GRANT_BOUNDARY_CFG_WAIT")

    # 40. The exact STARVE_LIMIT force is exercised at the first and last
    # program words, followed by their registered acknowledgement.
    _starve(b, "40_PM_STARVE_BOUNDARY_WORD", wait=16, row=0)
    b.cfg_access(PROGRAM_BASE + 0x3FFC, False, pm_req=0,
                 label="40_PM_STARVE_BOUNDARY_WORD")
    _starve(b, "40_PM_STARVE_BOUNDARY_WORD", wait=16, row=PM_DEPTH - 1,
            word=3)
    b.cfg_access(PROGRAM_BASE, False, pm_req=0,
                 label="40_PM_STARVE_BOUNDARY_WORD")

    # 41. Preserve a non-zero row-0 word0 while writing a different non-zero
    # word1.  Read word0 before and after the masked write, then read word1.
    _fresh(b, "41_PM_CFG_WR_ROW0_WORD1")
    b.cfg_access(PROGRAM_BASE, True, 0x55667788, pm_req=0,
                 label="41_PM_CFG_WR_ROW0_WORD1")
    b.cfg_access(PROGRAM_BASE, False, pm_req=0,
                 label="41_PM_CFG_WR_ROW0_WORD1")
    b.cfg_access(PROGRAM_BASE + 4, True, 0x11223344, pm_req=0,
                 label="41_PM_CFG_WR_ROW0_WORD1")
    b.cfg_access(PROGRAM_BASE, False, pm_req=0,
                 label="41_PM_CFG_WR_ROW0_WORD1")
    b.cfg_access(PROGRAM_BASE + 4, False, pm_req=0,
                 label="41_PM_CFG_WR_ROW0_WORD1")

    # 42. Distinct last-row word0 and word2 values make an address mix-up
    # observable on the read response.
    _fresh(b, "42_PM_CFG_RD_LAST_WORD2")
    last_row = PROGRAM_BASE + 0x3FF0
    b.cfg_access(last_row, True, 0x0A0A0A0A, pm_req=0,
                 label="42_PM_CFG_RD_LAST_WORD2")
    b.cfg_access(last_row + 8, True, 0xB0B0B0B0, pm_req=0,
                 label="42_PM_CFG_RD_LAST_WORD2")
    b.cfg_access(last_row + 8, False, pm_req=0,
                 label="42_PM_CFG_RD_LAST_WORD2")

    # 43 and 44. A program read or write is accepted during the 1024-row
    # clear and remains pending through row 1023.  The first post-clear beat
    # is a competing fetch, then the configuration request is serviced.
    for write, label, address, data in (
            (False, "43_PM_ZERO_END_FETCH_READ", PROGRAM_BASE + 0x100, 0),
            (True, "44_PM_ZERO_END_FETCH_WRITE", PROGRAM_BASE + 0x104,
             0xCC33AA55)):
        _fresh(b, label)
        _start_zero(b, label)
        b.add(pm_req=1, pm_addr=PM_DEPTH - 1, cfg_req=1,
              cfg_we=int(write), cfg_addr=address, cfg_wdata=data,
              label=label)
        _zero_to_last(b, label, fetch=True)
        b.add(pm_req=1, pm_addr=PM_DEPTH - 1, label=label)
        b.add(pm_req=1, pm_addr=0, label=label)
        _finish_pending(b, label)
    return b.finish()



def invalid_env_trace(kind="addr"):
    """Deliberately violate one environment assumption for negative checks."""
    b = TraceBuilder(0xEE)
    b.reset(f"invalid_{kind} reset")
    if kind == "addr":
        b.add(pm_req=0, cfg_req=1, cfg_we=0, cfg_addr=0x1,
              cfg_wdata=0, label="invalid_CFG_ENV_ADDR")
    elif kind == "hold":
        b.add(pm_req=1, cfg_req=1, cfg_we=0,
              cfg_addr=PROGRAM_BASE + 3 * 16, cfg_wdata=0x11111111,
              label="invalid_CFG_ENV_HOLD")
        # Bypass TraceBuilder's legal-field retention for this intentional
        # violation, while still advancing the independent reference model.
        values = {"rst_n": 1, "pm_req_i": 0, "pm_addr_i": 0,
                  "cfg_req_i": 1, "cfg_we_i": 1,
                  "cfg_addr_i": PROGRAM_BASE + 4 * 16,
                  "cfg_wdata_i": 0x22222222,
                  "label": "invalid_CFG_ENV_HOLD"}
        b.trace.append(values)
        b.model.step(values)
        b.add(pm_req=0, label="invalid_CFG_ENV_HOLD")
    else:
        raise ValueError(f"unknown environment violation {kind}")
    return b.finish()

def random_trace(seed, cycles=5000, allow_zero=True):
    """Constrained random supplement. Invalid addresses are only used idle."""
    b = TraceBuilder(seed, f"random_{seed}")
    b.reset(f"random_{seed} reset")
    rng = b.rng
    zero_seen = False
    for index in range(max(0, cycles - len(b.trace))):
        current = b.model
        zero_seen = zero_seen or current.zeroizing
        if current.cfg is not None:
            b.add(pm_req=int(rng.random() < 0.75), pm_addr=rng.randrange(PM_DEPTH),
                  label=f"random_{seed}")
            continue
        # Deterministic bursts supplement random traffic with back-to-back
        # configuration requests.  Each burst has eight held accesses and
        # therefore remains visible through both normal and forced service.
        if index % 1000 == 100:
            boundary_addresses = (PROGRAM_BASE, PROGRAM_BASE + 4,
                                  PROGRAM_BASE + 0x3FFC)
            for burst in range(8):
                address = boundary_addresses[(seed + burst) %
                                             len(boundary_addresses)]
                b.cfg_access(address, write=bool(burst & 1),
                             data=rng.getrandbits(32), pm_req=1,
                             label=f"random_{seed} cfg_burst")
            continue
        # Keep independent fetch-only windows so configuration bursts are not
        # the only source of long request intervals.
        if 500 <= index % 1000 < 532:
            row = 0 if (index // 1000) % 2 == 0 else PM_DEPTH - 1
            b.add(pm_req=1, pm_addr=row, cfg_req=0,
                  label=f"random_{seed} fetch_window")
            continue
        if rng.random() < 0.012:
            b.reset(f"random_{seed} reset")
            continue
        pm_req = int(rng.random() < (0.85 if (index // 400) % 2 == 0 else 0.25))
        cfg_req = int(rng.random() < 0.12)
        if cfg_req:
            if allow_zero and rng.random() < 0.22:
                cfg_addr = MEMORY_CONTROL
                cfg_we = int(rng.random() < 0.65)
                cfg_wdata = rng.getrandbits(32)
                if cfg_we and allow_zero and not zero_seen and rng.random() < 0.35:
                    cfg_wdata |= 1
                elif cfg_we:
                    cfg_wdata &= ~1
            else:
                if index % 251 == 0:
                    cfg_addr = rng.choice((PROGRAM_BASE, PROGRAM_BASE + 4,
                                           PROGRAM_BASE + 0x3FFC))
                else:
                    cfg_addr = PROGRAM_BASE + rng.randrange(PM_DEPTH * 4) * 4
                cfg_we = int(rng.random() < 0.55)
                cfg_wdata = rng.getrandbits(32)
        else:
            # Invalid/irrelevant fields change every idle cycle by construction.
            cfg_addr = rng.getrandbits(20)
            cfg_we = rng.randrange(2)
            cfg_wdata = rng.getrandbits(32)
        if index % 307 == 0:
            pm_addr = rng.choice((0, PM_DEPTH - 1))
        else:
            pm_addr = rng.randrange(PM_DEPTH)
        b.add(pm_req=pm_req, pm_addr=pm_addr, cfg_req=cfg_req,
              cfg_we=cfg_we, cfg_addr=cfg_addr, cfg_wdata=cfg_wdata,
              label=f"random_{seed}")
        zero_seen = zero_seen or b.model.zeroizing
    return b.finish()
