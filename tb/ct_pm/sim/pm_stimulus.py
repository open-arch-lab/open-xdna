"""Directed and constrained-random traces for ct_pm."""

import random

from pm_model import (MEMORY_CONTROL, PM_DEPTH, PROGRAM_BASE, PROGRAM_LAST,
                      PmModel, initial_row)


class TraceBuilder:
    def __init__(self, seed=1, label="directed"):
        self.rng = random.Random(seed)
        self.model = PmModel()
        self.trace = []
        self.label = label
        self.previous = None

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
            for name in ("cfg_we_i", "cfg_addr_i", "cfg_wdata_i"):
                values[name] = {
                    "cfg_we_i": self.model.cfg["we"],
                    "cfg_addr_i": self.model.cfg["addr"],
                    "cfg_wdata_i": self.model.cfg["wdata"],
                }[name]
        values["label"] = self.label if label is None else label
        self.trace.append(values)
        self.model.step(values)
        self.previous = values
        return values

    def reset(self, label=None):
        return self.add(rst_n=0, pm_req=self.rng.randrange(2),
                        pm_addr=self.rng.randrange(PM_DEPTH),
                        cfg_req=self.rng.randrange(2),
                        cfg_we=self.rng.randrange(2),
                        cfg_addr=self.rng.getrandbits(20),
                        cfg_wdata=self.rng.getrandbits(32), label=label)

    def cfg_access(self, address, write=False, data=0, pm_req=0, label=None,
                   max_beats=5000):
        self.add(pm_req=pm_req, cfg_req=1, cfg_we=int(write),
                 cfg_addr=address, cfg_wdata=data, label=label)
        for _ in range(max_beats):
            if self.model.cfg is None and not self.model.ack_q:
                return
            self.add(pm_req=pm_req, label=label)
        raise RuntimeError("configuration access did not complete")

    def finish(self):
        return self.trace


def _fetch_run(builder, count, address=0, label=None):
    for index in range(count):
        builder.add(pm_req=1, pm_addr=(address + index) % PM_DEPTH,
                    label=label)


def _drain(builder, count=4, label=None):
    for _ in range(count):
        builder.add(pm_req=0, label=label)


def _full_zero(builder, label):
    builder.cfg_access(MEMORY_CONTROL, True, 1, pm_req=1, label=label)
    while builder.model.zeroizing:
        if builder.model.zero_row == PM_DEPTH - 1:
            builder.add(pm_req=1, pm_addr=builder.model.zero_row,
                        cfg_req=1, cfg_we=1, cfg_addr=MEMORY_CONTROL,
                        cfg_wdata=1, label=label)
        else:
            builder.add(pm_req=1, pm_addr=builder.model.zero_row,
                        label=label)
    while builder.model.cfg is not None or builder.model.ack_q:
        builder.add(pm_req=1, label=label)


def _read_all_rows(builder, label):
    for row in range(PM_DEPTH):
        builder.cfg_access(PROGRAM_BASE + row * 16, False, 0, pm_req=0,
                           label=label)


def _write_words(builder, row, label):
    for word in range(4):
        address = PROGRAM_BASE + row * 16 + word * 4
        data = (0xA5000000 | (row << 2) | word) & 0xffffffff
        builder.cfg_access(address, True, data, pm_req=0, label=label)
    builder.cfg_access(PROGRAM_BASE + row * 16, False, 0, pm_req=1,
                       label=label)
    _fetch_run(builder, 1, row, label)


def _starve_access(builder, wait_beats, row, label):
    address = PROGRAM_BASE + row * 16
    builder.add(pm_req=1 if wait_beats else 0, cfg_req=1, cfg_we=0,
                cfg_addr=address, cfg_wdata=0, label=label)
    for _ in range(wait_beats - 1):
        builder.add(pm_req=1, pm_addr=(_ + 200) % PM_DEPTH, label=label)
    if wait_beats:
        builder.add(pm_req=0, label=label)
    while builder.model.cfg is not None or builder.model.ack_q:
        builder.add(pm_req=0, label=label)


def _same_again(builder, address, label):
    builder.cfg_access(address, False, 0, pm_req=0, label=label)
    # Keep the request asserted on the beat following the acknowledge.
    builder.add(cfg_req=1, cfg_we=0, cfg_addr=address, cfg_wdata=0,
                pm_req=0, label=label)
    while builder.model.cfg is not None or builder.model.ack_q:
        builder.add(pm_req=0, label=label)


def _write_then_fetch(builder, row, label):
    address = PROGRAM_BASE + row * 16
    builder.add(pm_req=0, cfg_req=1, cfg_we=1, cfg_addr=address,
                cfg_wdata=0x11223344, label=label)
    while builder.model.cfg is not None and not builder.model.cfg["used"]:
        builder.add(pm_req=0, label=label)
    builder.add(pm_req=1, pm_addr=row, label=label)
    while builder.model.cfg is not None or builder.model.ack_q:
        builder.add(pm_req=0, label=label)


def _write_data_bits(builder, label):
    """Exercise every bit in a write payload while retaining a readback."""
    last_address = PROGRAM_BASE + 81 * 16
    for bit in range(32):
        address = PROGRAM_BASE + (50 + bit) * 16
        builder.cfg_access(address, True, 1 << bit, pm_req=0, label=label)
    builder.cfg_access(last_address, False, 0, pm_req=0, label=label)


def _reset_waiting(builder, wait_beats, label):
    address = PROGRAM_BASE + 41 * 16
    if builder.model.after_reset:
        builder.add(pm_req=0, label=label)
    builder.add(pm_req=1, cfg_req=1, cfg_we=0, cfg_addr=address,
                cfg_wdata=0, label=label)
    for _ in range(wait_beats - 1):
        builder.add(pm_req=1, pm_addr=300 + _, label=label)
    builder.reset(label)


def _reset_right_after_access(builder, write, label):
    address = PROGRAM_BASE + 43 * 16
    builder.add(pm_req=0, cfg_req=1, cfg_we=int(write), cfg_addr=address,
                cfg_wdata=0x33445566, label=label)
    builder.reset(label)


def _reset_waiting_while_zeroing(builder, label):
    builder.cfg_access(MEMORY_CONTROL, True, 1, pm_req=0, label=label)
    address = PROGRAM_BASE + 44 * 16
    builder.add(pm_req=1, cfg_req=1, cfg_we=0, cfg_addr=address,
                cfg_wdata=0, label=label)
    builder.reset(label)


def _reset_zero_boundary(builder, last, label):
    builder.add(pm_req=0, cfg_req=1, cfg_we=1, cfg_addr=MEMORY_CONTROL,
                cfg_wdata=1, label=label)
    if last:
        while builder.model.zeroizing and builder.model.zero_row < PM_DEPTH - 1:
            builder.add(pm_req=1, pm_addr=builder.model.zero_row, label=label)
    builder.reset(label)


def _reset_after_reset_request(builder, label):
    address = PROGRAM_BASE + 45 * 16
    values = dict(rst_n=0, pm_req=1, pm_addr=9, cfg_req=1, cfg_we=0,
                  cfg_addr=address, cfg_wdata=0, label=label)
    builder.add(**values)
    values["rst_n"] = 1
    builder.add(**values)
    while builder.model.cfg is not None or builder.model.ack_q:
        builder.add(pm_req=0, label=label)


def _reset_ack(builder, write, label):
    address = PROGRAM_BASE + 42 * 16
    builder.add(pm_req=0, cfg_req=1, cfg_we=int(write), cfg_addr=address,
                cfg_wdata=0x55667788, label=label)
    while builder.model.cfg is not None and not builder.model.cfg["used"]:
        builder.add(pm_req=0, label=label)
    # Program accesses acknowledge two beats after use, so reset in the
    # acknowledge beat and keep the request asserted in a paired case.
    builder.add(pm_req=0, label=label)
    builder.add(rst_n=0, pm_req=builder.rng.randrange(2), cfg_req=0,
                cfg_we=builder.rng.randrange(2),
                cfg_addr=builder.rng.getrandbits(20),
                cfg_wdata=builder.rng.getrandbits(32), label=label)


def _reset_ack_held(builder, write, label):
    address = PROGRAM_BASE + 46 * 16
    fields = dict(cfg_req=1, cfg_we=int(write), cfg_addr=address,
                  cfg_wdata=0x778899AA, pm_req=0, label=label)
    builder.add(**fields)
    builder.add(pm_req=0, label=label)
    fields["rst_n"] = 0
    builder.add(**fields)


def _reset_right_after_ack_held(builder, write, label):
    address = PROGRAM_BASE + 47 * 16
    builder.cfg_access(address, bool(write), 0x99AABBCC, pm_req=0,
                       label=label)
    builder.add(rst_n=0, pm_req=0, cfg_req=1, cfg_we=int(write),
                cfg_addr=address, cfg_wdata=0x99AABBCC, label=label)


def _zero_partial_reset(builder, label):
    builder.cfg_access(MEMORY_CONTROL, True, 1, pm_req=0, label=label)
    for _ in range(8):
        builder.add(pm_req=1, pm_addr=(_ * 7) % PM_DEPTH, label=label)
    builder.reset(label)
    _fetch_run(builder, 16, 0, label)
    _fetch_run(builder, 16, 500, label)


def _control_cases(builder, label):
    for data in (0, 2):
        builder.cfg_access(MEMORY_CONTROL, True, data, pm_req=0,
                           label=label)
    builder.cfg_access(MEMORY_CONTROL, False, 0, pm_req=0, label=label)
    builder.cfg_access(MEMORY_CONTROL, True, 0x80000001, pm_req=0,
                       label=label)


def _zero_control_boundary(builder, write, data, first, label):
    """Place one control request on a selected zeroing boundary."""
    builder.cfg_access(MEMORY_CONTROL, True, 1, pm_req=0, label=label)
    if first:
        if write:
            builder.cfg_access(MEMORY_CONTROL, False, 0, pm_req=0,
                               label=label)
        else:
            builder.cfg_access(MEMORY_CONTROL, True, 0x80000000, pm_req=0,
                               label=label)
    if not first and write:
        builder.cfg_access(MEMORY_CONTROL, True, 0x80000001, pm_req=0,
                           label=label)
    if first:
        while builder.model.zeroizing:
            pm_req = 0 if (not write and
                           builder.model.zero_row == PM_DEPTH - 1) else 1
            builder.add(pm_req=pm_req, pm_addr=builder.model.zero_row,
                        label=label)
        builder.add(pm_req=1, pm_addr=0, cfg_req=1, cfg_we=int(write),
                    cfg_addr=MEMORY_CONTROL, cfg_wdata=data, label=label)
    else:
        while builder.model.zeroizing and builder.model.zero_row < PM_DEPTH - 1:
            builder.add(pm_req=1, pm_addr=builder.model.zero_row, label=label)
        builder.add(pm_req=1, pm_addr=PM_DEPTH - 1, cfg_req=1,
                    cfg_we=int(write), cfg_addr=MEMORY_CONTROL,
                    cfg_wdata=data, label=label)
    while builder.model.cfg is not None or builder.model.ack_q:
        builder.add(pm_req=0, label=label)


def _zero_first_write1_final_read(builder, label):
    """Cover a write-one on the first post-zero beat and a read on the
    final beat of the new zeroing operation it starts."""
    builder.cfg_access(MEMORY_CONTROL, True, 1, pm_req=0, label=label)
    while builder.model.zeroizing:
        builder.add(pm_req=1, pm_addr=builder.model.zero_row, label=label)
    builder.add(pm_req=1, pm_addr=0, cfg_req=1, cfg_we=1,
                cfg_addr=MEMORY_CONTROL, cfg_wdata=1, label=label)
    while builder.model.cfg is not None or builder.model.ack_q:
        builder.add(pm_req=1, label=label)
    while builder.model.zeroizing:
        if builder.model.zero_row == PM_DEPTH - 1:
            builder.add(pm_req=1, pm_addr=PM_DEPTH - 1, cfg_req=1,
                        cfg_we=0, cfg_addr=MEMORY_CONTROL, cfg_wdata=0,
                        label=label)
        else:
            builder.add(pm_req=1, pm_addr=builder.model.zero_row, label=label)
    while builder.model.cfg is not None or builder.model.ack_q:
        builder.add(pm_req=0, label=label)


def _zero_first_program_cfg(builder, label):
    builder.cfg_access(MEMORY_CONTROL, True, 1, pm_req=0, label=label)
    while builder.model.zeroizing:
        builder.add(pm_req=1, pm_addr=builder.model.zero_row, label=label)
    address = PROGRAM_BASE + 82 * 16
    builder.add(pm_req=0, cfg_req=1, cfg_we=0, cfg_addr=address,
                cfg_wdata=0, label=label)
    while builder.model.cfg is not None or builder.model.ack_q:
        builder.add(pm_req=0, label=label)


def _zero_program_read_on_last_row(builder, label):
    """Hold a program read while zeroisation reaches its final row."""
    builder.cfg_access(MEMORY_CONTROL, True, 1, pm_req=0, label=label)
    address = PROGRAM_BASE + 101 * 16
    while builder.model.zeroizing and builder.model.zero_row < PM_DEPTH - 1:
        builder.add(pm_req=1, pm_addr=builder.model.zero_row, label=label)
    builder.add(pm_req=0, cfg_req=1, cfg_we=0, cfg_addr=address,
                cfg_wdata=0, label=label)
    while builder.model.zeroizing:
        builder.add(pm_req=0, label=label)
    while builder.model.cfg is not None or builder.model.ack_q:
        builder.add(pm_req=0, label=label)


def _zero_wait_and_compete(builder, label):
    builder.cfg_access(MEMORY_CONTROL, True, 1, pm_req=0, label=label)
    for _ in range(12):
        builder.add(pm_req=1, pm_addr=(_ + 7) % PM_DEPTH, label=label)
    address = PROGRAM_BASE + 33 * 16
    builder.add(pm_req=1, cfg_req=1, cfg_we=1, cfg_addr=address,
                cfg_wdata=0xFFFFFFFF, label=label)
    while builder.model.zeroizing:
        builder.add(pm_req=1, pm_addr=builder.model.zero_row, label=label)
    # The waiting access is intentionally allowed to compete with the first
    # fetch after zeroing, then is serviced once fetch stops.
    for _ in range(16):
        builder.add(pm_req=1, pm_addr=100 + _, label=label)
    builder.add(pm_req=0, label=label)
    while builder.model.cfg is not None or builder.model.ack_q:
        builder.add(pm_req=0, label=label)


def directed():
    builder = TraceBuilder(17)
    builder.reset("initial reset")
    _fetch_run(builder, 24, 0, "continuous fetch")
    _write_words(builder, 0, "four words and immediate fetch")
    builder.cfg_access(PROGRAM_BASE + (PM_DEPTH - 1) * 16 + 12, True,
                       0xA5000FFF, pm_req=0, label="last row words")
    for word in range(4):
        builder.cfg_access(PROGRAM_BASE + word * 4, False, 0, pm_req=0,
                           label="first row words read")
        builder.cfg_access(PROGRAM_BASE + (PM_DEPTH - 1) * 16 + word * 4,
                           False, 0, pm_req=0, label="last row words read")
    for wait in range(17):
        _starve_access(builder, wait, 4 + wait, "all wait lengths")
    for _ in range(3):
        _starve_access(builder, 16, 40 + _, "three forced accesses")
    _same_again(builder, PROGRAM_BASE + 5 * 16, "same request after ack")
    _write_then_fetch(builder, 6, "fetch row written previous beat")
    _write_data_bits(builder, "write data bits")
    _control_cases(builder, "control writes and reads")
    _full_zero(builder, "zero all rows with fetch")
    _read_all_rows(builder, "read every zeroed row")
    _fetch_run(builder, PM_DEPTH, 0, "fetch every row after zero")
    _zero_control_boundary(builder, True, 0x80000000, False,
                           "control write0 on final zero beat")
    _zero_control_boundary(builder, False, 0, True,
                           "control read on first post-zero beat")
    _zero_control_boundary(builder, True, 0, True,
                           "control write0 on first post-zero beat")
    _zero_control_boundary(builder, False, 0, False,
                           "control write0 on final zero beat")
    _zero_first_write1_final_read(builder,
                                  "control write1 first and read final")
    _zero_first_program_cfg(builder, "program access first after zero")
    _zero_wait_and_compete(builder, "program access waits through zero")
    _zero_program_read_on_last_row(builder,
                                   "program read held on final zero row")

    builder.add(pm_req=1, pm_addr=3, label="fetch before reset")
    builder.add(pm_req=1, pm_addr=4, label="fetch before reset visible")
    _reset_after_reset_request(builder, "request held through reset")
    builder.cfg_access(PROGRAM_BASE + 2 * 16, True, 0xCAFEBABE, pm_req=0,
                       label="configuration write before reset")
    _reset_right_after_access(builder, True, "reset right after write access")
    _reset_right_after_access(builder, False, "reset right after read access")
    builder.reset("reset after configuration use")
    builder.cfg_access(PROGRAM_BASE + 2 * 16, False, 0, pm_req=0,
                       label="read write after reset")
    _reset_waiting(builder, 1, "reset while access waits one beat")
    _reset_waiting(builder, 4, "reset while access waits several beats")
    _reset_waiting_while_zeroing(builder, "reset while access waits while zeroing")
    _reset_ack(builder, False, "reset in read ack")
    _reset_ack(builder, True, "reset in write ack")
    _reset_ack_held(builder, False, "ack reset request held")
    _reset_right_after_ack_held(builder, False,
                                "reset right after ack request held")

    builder.cfg_access(MEMORY_CONTROL, True, 1, pm_req=0, label="third zero")
    while builder.model.zeroizing and builder.model.zero_row < PM_DEPTH - 1:
        builder.add(pm_req=1, pm_addr=builder.model.zero_row,
                    label="reset during zero")
    builder.reset("reset last zero beat")
    _fetch_run(builder, 24, 0, "read low half after reset")
    _fetch_run(builder, 24, PM_DEPTH - 24, "read high half after reset")
    _drain(builder, 8, "directed drain")
    _reset_zero_boundary(builder, False, "reset first zero beat")
    _zero_partial_reset(builder, "second reset mid zero")
    return builder.finish()


def _random_prelude(builder):
    """Seed each random run with compact edge cases before free running."""
    for wait in range(17):
        _starve_access(builder, wait, 70 + wait, "random prelude")
    _starve_access(builder, 16, 88, "random prelude")
    _starve_access(builder, 9, 90, "random prelude")
    _starve_access(builder, 12, 91, "random prelude")
    _same_again(builder, PROGRAM_BASE + 92 * 16, "random prelude")
    _write_then_fetch(builder, 93, "random prelude")
    address = PROGRAM_BASE + 94 * 16
    builder.cfg_access(address, True, 0x01020304, pm_req=0,
                       label="random prelude")
    builder.cfg_access(address, False, 0, pm_req=0, label="random prelude")
    _reset_after_reset_request(builder, "random prelude")
    _reset_right_after_access(builder, True, "random prelude")
    _reset_right_after_access(builder, False, "random prelude")
    _reset_ack(builder, False, "random prelude")
    _reset_ack(builder, True, "random prelude")
    _reset_ack_held(builder, False, "random prelude")
    _reset_right_after_ack_held(builder, False, "random prelude")
    _reset_waiting(builder, 4, "random prelude")
    _control_cases(builder, "random prelude")
    builder.cfg_access(MEMORY_CONTROL, False, 0, pm_req=0,
                       label="random prelude")
    builder.cfg_access(MEMORY_CONTROL, True, 0, pm_req=0,
                       label="random prelude")
    builder.cfg_access(MEMORY_CONTROL, True, 1, pm_req=0,
                       label="random prelude")
    address = PROGRAM_BASE + 95 * 16
    builder.add(pm_req=1, cfg_req=1, cfg_we=1, cfg_addr=address,
                cfg_wdata=0xDEADBEEF, label="random prelude")
    builder.add(pm_req=0, cfg_req=1, cfg_we=1, cfg_addr=MEMORY_CONTROL,
                cfg_wdata=0, label="random prelude")
    while builder.model.cfg is not None or builder.model.ack_q:
        builder.add(pm_req=0, label="random prelude")
    builder.reset("random prelude")


def random_trace(seed, cycles=5000):
    builder = TraceBuilder(seed, f"random_{seed}")
    builder.reset(f"random_{seed} reset")
    _random_prelude(builder)
    rng = builder.rng
    for index in range(max(0, cycles - len(builder.trace))):
        segment = (index // 500) % 5
        current = builder.model
        if current.cfg is not None:
            pm_probability = (0.95 if segment in (0, 3) else
                              0.50 if segment == 1 else 0.10)
            builder.add(pm_req=rng.random() < pm_probability,
                        pm_addr=rng.randrange(PM_DEPTH),
                        label=f"random_{seed}")
            continue
        if rng.random() < (0.02 if segment == 0 else 0.004):
            builder.reset(f"random_{seed} reset")
            continue
        pm_probability = (0.97 if segment == 0 else
                          0.50 if segment in (1, 4) else 0.08)
        pm_req = int(rng.random() < pm_probability)
        cfg_probability = (0.012 if segment in (0, 3) else
                           0.003 if segment == 1 else 0.018)
        cfg_req = int(rng.random() < cfg_probability)
        if cfg_req:
            if rng.random() < 0.25:
                cfg_addr = MEMORY_CONTROL
                cfg_we = int(rng.random() < 0.65)
                cfg_wdata = (rng.getrandbits(32) | 1) if cfg_we else rng.getrandbits(32)
            else:
                cfg_addr = PROGRAM_BASE + rng.randrange(PM_DEPTH * 4) * 4
                cfg_we = int(rng.random() < 0.55)
                cfg_wdata = rng.getrandbits(32)
        else:
            cfg_addr = rng.getrandbits(20)
            cfg_we = rng.randrange(2)
            cfg_wdata = rng.getrandbits(32)
        builder.add(pm_req=pm_req, pm_addr=rng.randrange(PM_DEPTH),
                    cfg_req=cfg_req, cfg_we=cfg_we, cfg_addr=cfg_addr,
                    cfg_wdata=cfg_wdata, label=f"random_{seed}")
    return builder.finish()
