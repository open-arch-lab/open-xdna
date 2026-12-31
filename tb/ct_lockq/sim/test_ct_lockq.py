"""Pin-level test of ct_lockq. The shared runner handles simulation and coverage."""

import cocotb

import ct_lockq_part1
import ct_lockq_part2
import testflow
from ct_lockq_env import Environment
from ct_lockq_model import Model
from ct_lockq_stimulus import LockQPorts, random_trace, violations

RULES = {
    "lk_req_o": "LKQ_ID LKQ_VAL LKQ_COND LKQ_ENQ LKQ_UNAVAIL LKQ_READY LKQ_REQ LKQ_DONE "
                "LKQ_GAP LKQ_REQ_VALID LKQ_QUIESCE LKQ_RST PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_ONCE PIPE_NO_SPEC",
    "stall_o": "LKQ_COND LKQ_UNAVAIL LKQ_DONE LKQ_STALL LKQ_NO_STALL LKQ_QUIESCE LKQ_RST PIPE_STEP",
    "full_o": "LKQ_ENQ LKQ_FULL LKQ_DONE LKQ_RST PIPE_STEP PIPE_CTL",
    "evt_unavail_o": "LKQ_ID LKQ_COND LKQ_EVT LKQ_RST PIPE_STEP PIPE_ONCE PIPE_NO_SPEC",
    "idle_o": "LKQ_ENQ LKQ_DONE LKQ_IDLE LKQ_QUIESCE LKQ_RST PIPE_IDLE PIPE_QUIESCE",
}


class CheckedModel(Model):
    def __init__(self, ports, current):
        super().__init__(ports)
        self.env = Environment()
        self.current = current

    def comb(self, inputs):
        broken = self.env.check(inputs, self.current())
        rule = getattr(inputs, "rule", None)
        allowed = {rule} if rule else set()
        if broken != allowed:
            raise AssertionError(f"environment at cycle {self.env.index - 1}: "
                                 f"violated {sorted(broken)}, expected {sorted(allowed)}")
        return super().comb(inputs)

    def step(self, inputs):
        if getattr(inputs, "rule", None):
            self.defined = False
        else:
            super().step(inputs)


class Part:
    def __init__(self, source, ports):
        self.source, self.ports = source, ports
        self.sample = source.sample

    def directed(self, ports):
        return self.source.directed(self.ports)

    def random_trace(self, ports, rng):
        return self.source.random_trace(self.ports, rng)


@cocotb.test()
async def test_ct_lockq(dut):
    def current():
        return {name: ports.unpack(port, int(getattr(dut, name).value))
                for name, port in ports.outputs.items()}

    ports = LockQPorts(current)
    parts = [Part(part, ports) for part in (ct_lockq_part1, ct_lockq_part2)]
    await testflow.run_plan(
        dut, lambda shared_ports: CheckedModel(shared_ports, current), RULES, parts,
        lambda shared_ports, rng: random_trace(ports, rng), lambda shared_ports: violations(ports),
    )
