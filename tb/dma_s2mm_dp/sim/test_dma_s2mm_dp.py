"""Pin-level test of dma_s2mm_dp. tb/lib/sim/testflow.py describes the run."""

import cocotb

import dma_s2mm_dp_cases as CASES
import testflow
from dma_s2mm_dp_env import Environment
from dma_s2mm_dp_model import Model

RULES = {
    "seg_ready_o": "S2DP_ALLOC S2DP_FLUSH S2DP_FREE",
    "in_ready_o": "S2DP_READY S2DP_FLUSH S2DP_RATE",
    "mem_req_o": "S2DP_VALID S2DP_FILL S2DP_REQ S2DP_ORDER S2DP_NO_PARTIAL",
    "seg_done_o": "S2DP_DONE",
    "seg_rec_o": "S2DP_DONE",
    "idle_o": "S2DP_IDLE S2DP_FLUSH",
    "count_o": "S2DP_COUNT S2DP_FLUSH",
    "starve_o": "S2DP_STALL",
    "blocked_o": "S2DP_STALL",
}


def scoreboard(ports):
    """Apply this port's validity rules to the reviewed model's raw values."""
    expected = ports.expected
    memory_request = ports.outputs["mem_req_o"]
    fields = {field["name"]: (ports.width(field), low)
              for field, low in ports.fields(memory_request)}

    def field_mask(name):
        width, low = fields[name]
        return ((1 << width) - 1) << low

    def expected_output(item, value):
        bits, mask = expected(item, value)
        if item is memory_request and value is not None:
            # S2DP_VALID defines req and we even in cycles without a request.
            mask = field_mask("req") | field_mask("we")
            if value["req"]:
                mask |= field_mask("addr") | field_mask("wmask")
                data_low = fields["wdata"][1]
                for lane in range(4):
                    if value["wmask"] & (1 << lane):
                        mask |= 0xffffffff << (data_low + 32 * lane)
        return bits, mask

    ports.expected = expected_output
    return Model(ports)


@cocotb.test()
async def test_dma_s2mm_dp(dut):
    await testflow.run_model(dut, scoreboard, RULES, CASES, Environment)
