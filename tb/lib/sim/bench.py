"""Pin-level clocked benchmark driver shared by simulation environments."""
import os
from cocotb.handle import Immediate
from cocotb.triggers import Timer


class Bench:
    """Drive inputs and compare each defined output before every clock edge."""
    def __init__(self, dut, model, drive, output_rules, clock="clk"):
        self.dut = dut
        self.model = model
        self.drive = drive
        self.output_rules = output_rules
        self.clock = clock
        self.started = False
        self.records = []
        self.failed_record = None   # the cycle of a mismatch, which is not in records
        self.compared = 0
        self.skipped = 0
        self.output_compared = {name: 0 for name in output_rules}
        self.scoreboard = os.environ.get("SCOREBOARD", "1") != "0"

    async def clock_to(self, level, values=None):
        """Set the clock, apply the inputs and let the design settle."""
        if not self.started:
            getattr(self.dut, self.clock).value = Immediate(0)
            self.started = True
        getattr(self.dut, self.clock).value = level
        if values is not None:
            self.drive(self.dut, values)
        await Timer(1, unit="ns")

    def read(self):
        """The bits of all outputs now."""
        return {name: int(getattr(self.dut, name).value) for name in self.output_rules}

    async def run(self, inputs, label="run", after_edge=None):
        for index, values in enumerate(inputs):
            await self.clock_to(0, values)
            expected = self.model.comb(values)
            actual = self.read()
            compared_names = []
            failure = None
            for name, rules in self.output_rules.items():
                value = expected.get(name)
                if value is None:
                    self.skipped += 1
                    continue
                mask = None
                if isinstance(value, (tuple, list)) and len(value) == 2:
                    value, mask = value
                compared_names.append(name)
                mismatch = actual[name] != value
                if mask is not None:
                    mismatch = ((actual[name] ^ value) & mask) != 0
                if self.scoreboard and mismatch and not failure:
                    failure = (f"scoreboard {rules} at {label} t={index}: "
                               f"expected {name}={value}, got {actual[name]}")
                if self.scoreboard:
                    self.compared += 1
                    self.output_compared[name] += 1
            record = {"inputs": dict(values), "expected": dict(expected),
                      "actual": actual, "compared": bool(compared_names),
                      "compared_names": compared_names,
                      "label": label, "index": index}
            if failure:
                self.failed_record = record
                raise AssertionError(failure)
            self.records.append(record)
            await self.clock_to(1)
            if after_edge is not None:
                await after_edge(values, record)
            self.model.step(values)

    def assert_all_outputs_compared(self, free=()):
        missing = [name for name, count in self.output_compared.items() if not count and name not in free]
        if missing:
            raise AssertionError(f"no defined samples for outputs {missing}")
