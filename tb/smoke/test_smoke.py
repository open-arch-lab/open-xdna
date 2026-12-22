"""Black-box scoreboard and requester-count by winning-lane coverage."""

import json
import os
import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge


@cocotb.test()
async def arbitration(dut):
    seed = int(os.environ["COCOTB_RANDOM_SEED"])
    rng = random.Random(seed)
    n = len(dut.valid_i)
    all_lanes = (1 << n) - 1
    hits = {f"{count} requests, lane {lane}": 0
            for count in range(1, n + 1) for lane in range(n)}
    hits.update(idle=0, reset_with_requests=0)
    first = 0
    dut.clk.value = 0
    dut.rst_n.value = 0
    dut.valid_i.value = 0
    dut.tag_i.value = 0
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start(start_high=False))

    async def cycle(mask, reset=False):
        nonlocal first
        await FallingEdge(dut.clk)
        tags = rng.getrandbits(4 * n)
        dut.rst_n.value = int(not reset)
        dut.valid_i.value = mask
        dut.tag_i.value = tags
        await RisingEdge(dut.clk)
        await ReadOnly()
        grant = tag = 0
        if reset:
            first = 0
            if mask:
                hits["reset_with_requests"] += 1
        elif mask:
            # Order the active lanes by their distance from the priority pointer.
            active = [i for i in range(n) if mask & (1 << i)]
            winner = min(active, key=lambda i: (i - first) % n)
            grant = 1 << winner
            tag = (tags >> (4 * winner)) & 15
            first = (winner + 1) % n
            hits[f"{len(active)} requests, lane {winner}"] += 1
        else:
            hits["idle"] += 1
        actual = int(dut.gnt_o.value), int(dut.tag_o.value)
        assert actual == (grant, tag), (
            f"scoreboard mismatch mask={mask:#x} expected={(grant, tag)} got={actual}"
        )

    dut._log.info("Directed round robin, reset and idle checks, seed=%d", seed)
    await cycle(0, reset=True)
    # Let the bound protocol checker observe two idle edges independently.
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    for _ in range(n + 1):
        await cycle(all_lanes)
    await cycle(all_lanes, reset=True)
    await cycle(all_lanes)
    await cycle(0)
    for lane in range(n):
        await cycle(1 << lane)

    dut._log.info("Constrained random, 512 cycles, seed=%d", seed)
    for _ in range(512):
        # Choose occupancy first so both sparse and saturated cycles are common.
        lanes = rng.sample(range(n), rng.randint(0, n))
        await cycle(sum(1 << lane for lane in lanes), reset=rng.randrange(32) == 0)

    covered = sum(value > 0 for value in hits.values())
    Path("functional.json").write_text(json.dumps({"seed": seed, "hits": hits}, indent=2) + "\n")
    dut._log.info("Functional coverage %d/%d (%.1f%%)", covered, len(hits), 100 * covered / len(hits))
    assert covered == len(hits), [key for key, value in hits.items() if not value]
