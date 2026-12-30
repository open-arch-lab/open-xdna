"""Observe combinational paths at several stable pin values before one edge."""

import cocotb
from cocotb.handle import Immediate
from cocotb.triggers import Timer

from ct_dm_arb_env import CONTROL, Environment
from ct_dm_arb_part1_cases import accesses, cfg_addr, rd
from ct_dm_arb_stimulus import cfg_read


class PinHistory(list):
    """Carry additional pin samples alongside the ordinary closing-edge inputs."""

    def __init__(self, requests):
        super().__init__(requests)
        self.samples = []


def subcycle(d, changes, check, **cycle):
    """Drive and restore temporary inputs within Bench's low-phase settle time."""
    if not 1 <= len(changes) <= 3:
        raise ValueError("the settle interval fits one to three pin samples")
    pending = []

    def attach(values):
        request_history = PinHistory(values["core_req_i"])
        values["core_req_i"] = request_history

        async def observe():
            dut = cocotb.top
            original = {}
            for change in changes:
                await Timer(100, unit="ps")
                for port, value in change(values).items():
                    original.setdefault(port, values[port])
                    packed, _ = d.ports.pack(d.ports.inputs[port], value)
                    getattr(dut, port).value = Immediate(packed)
                await Timer(100, unit="ps")
                request_history.samples.append({
                    "in": {port: d.ports.unpack(item, int(getattr(dut, port).value))
                           for port, item in d.ports.inputs.items()},
                    "out": {port: d.ports.unpack(item, int(getattr(dut, port).value))
                            for port, item in d.ports.outputs.items()},
                    "cfg_addr_violation": int(dut.dut.sva.addr_bad.value),
                })
            for port, value in original.items():
                packed, _ = d.ports.pack(d.ports.inputs[port], value)
                getattr(dut, port).value = Immediate(packed)

        task = cocotb.start_soon(observe())
        pending.append((task, request_history))

    yield from d.cycle(alter=attach, **cycle)
    task, history = pending[0]
    task.result()
    check(history.samples)


def live_dma_priority(d):
    yield from d.cycle(reset=True)

    def core_enable(valid):
        def change(values):
            requests = [req.copy() for req in values["core_req_i"]]
            requests[0].update(req=valid, addr=0, we=0, wide=0, tag=4)
            return {"core_req_i": requests}
        return change

    def check(samples):
        assert [c["out"]["dma_rsp_o"][0]["gnt"] for c in samples] == [1, 0, 1]
        assert all(not any(rsp["gnt"] for rsp in c["out"]["core_rsp_o"]) for c in samples)

    yield from subcycle(d, tuple(core_enable(valid) for valid in (0, 1, 0)), check,
                        requests={12: rd(0, 0)}, expect={("dma_rsp_o", 0, "gnt"): 1})
    yield from d.cycle(expect=accesses((0, 0)) | {("core_rsp_o", 0, "gnt"): 0})


def live_reset_ce(d):
    yield from d.cycle(reset=True)
    yield from d.cycle({0: rd(0, 4), 12: rd(3, 5)})

    def enable(values):
        requests = [req.copy() for req in values["core_req_i"]]
        requests[0].update(req=0, commit=1, ctag=4)
        return {"rst_n": 1, "core_req_i": requests}

    def disable(values):
        changes = enable(values)
        changes["rst_n"] = 0
        changes["core_req_i"][1].update(req=0, addr=2047, wide=1)
        return changes

    def check(samples):
        assert [c["out"]["sram_ce_o"] for c in samples] == [9, 0]
        for c in samples:
            rsp = c["out"]["core_rsp_o"][0]
            assert rsp["gnt"] == 1 and rsp["gtag"] == 4

    yield from subcycle(d, (enable, disable), check, reset=True,
                        expect={"sram_ce_o": 0, ("core_rsp_o", 0, "gnt"): 1,
                                ("core_rsp_o", 0, "gtag"): 4})
    yield from d.cycle(expect={"sram_ce_o": 0, ("core_rsp_o", 0, "rvalid"): 0,
                               ("dma_rsp_o", 0, "rvalid"): 0})


def live_config_ack(d):
    addr = cfg_addr(7, 5, 3)
    expected = d.sram.rows[7][5] >> 96
    yield from d.cycle(reset=True)
    yield from d.cycle(cfg=cfg_read(addr, 0), expect={"cfg_ack_o": 0})
    yield from d.cycle(expect=accesses((7, 5)) | {"cfg_ack_o": 0})
    yield from d.cycle(expect={"cfg_ack_o": 0})

    def low(_):
        return {"cfg_req_i": 0, "cfg_we_i": 0, "cfg_addr_i": 0, "cfg_wdata_i": 0}

    def high(_):
        return {"cfg_req_i": 0, "cfg_we_i": 1, "cfg_addr_i": CONTROL, "cfg_wdata_i": 0xFEDCAB98}

    def check(samples):
        assert all(c["out"]["cfg_ack_o"] == 1 and c["out"]["cfg_rdata_o"] == expected
                   for c in samples)

    yield from subcycle(d, (low, high), check, reset=True,
                        reset_cfg=high(None),
                        expect={"cfg_ack_o": 1, "cfg_rdata_o": expected, "sram_ce_o": 0})
    yield from d.cycle(expect={"cfg_ack_o": 0, "cfg_rdata_o": 0})


ADDRESS_PROBES = (
    ("CFG_ENV_ADDR_1_DATA_FIRST", 0x00000, (0x10000, 0x00001)),
    ("CFG_ENV_ADDR_1_DATA_LAST", 0x0FFFC, (0x0FFFF, 0x16014)),
    ("CFG_ENV_ADDR_1_CONTROL", CONTROL, (0x1600C,)),
)


def config_address_monitor(d):
    for _, legal, illegal in ADDRESS_PROBES:
        for addr in illegal:
            yield from d.cycle(reset=True)

            def probe(request, rst_n, addr=addr):
                return lambda _: {"cfg_req_i": request, "cfg_we_i": 0, "cfg_addr_i": addr,
                                  "cfg_wdata_i": 0, "rst_n": rst_n}

            def check(samples):
                assert [Environment().violations(c["in"]) for c in samples] == [
                    {"CFG_ENV_ADDR"}, set(), set(),
                ]
                assert [c["cfg_addr_violation"] for c in samples] == [1, 0, 0]

            yield from subcycle(d, (probe(1, 1), probe(0, 1), probe(1, 0)), check,
                                expect={"cfg_ack_o": 0, "cfg_rdata_o": 0, "sram_ce_o": 0})
        data = d.sram.rows[7][511] >> 96 if legal == 0x0FFFC else (
            d.sram.rows[0][0] & 0xFFFFFFFF if legal == 0 else 0
        )
        yield from d.cfg_access(cfg_read(legal, 0), 1 if legal == CONTROL else 3, data)
        yield from d.cycle(expect={"cfg_ack_o": 0, "cfg_rdata_o": 0})


def sample_subcycles(cycles, hit):
    addresses = set()
    for index, record in enumerate(cycles[:-1]):
        states = getattr(record["in"]["core_req_i"], "samples", ())
        next_output = cycles[index + 1]["out"]
        if len(states) == 3 and all(c["in"]["rst_n"] and
                c["in"]["dma_req_i"][0]["req"] and c["in"]["dma_req_i"][0]["addr"] == 0
                for c in states):
            if ([c["in"]["core_req_i"][0]["req"] for c in states] == [0, 1, 0] and
                    states[1]["in"]["core_req_i"][0]["addr"] == 0 and
                    record["in"]["dma_req_i"][0]["req"] and
                    not record["in"]["core_req_i"][0]["req"] and
                    [c["out"]["dma_rsp_o"][0]["gnt"] for c in states] == [1, 0, 1] and
                    all(not c["out"]["core_rsp_o"][0]["gnt"] for c in states) and
                    not next_output["core_rsp_o"][0]["gnt"] and next_output["sram_ce_o"] == 1):
                hit("DMARB_DMA_GNT_1_LIVE_PRIORITY")
        if (len(states) == 3 and [c["in"]["cfg_req_i"] for c in states] == [1, 0, 1] and
                [c["in"]["rst_n"] for c in states] == [1, 1, 0] and
                [c["cfg_addr_violation"] for c in states] == [1, 0, 0]):
            address = states[0]["in"]["cfg_addr_i"]
            if all(c["in"]["cfg_addr_i"] == address for c in states):
                addresses.add(address)
        if len(states) != 2:
            continue
        first, last = states
        if (first["in"]["rst_n"] == 1 and last["in"]["rst_n"] == 0 and
                first["in"]["core_req_i"][0]["commit"] and last["in"]["core_req_i"][0]["commit"] and
                first["in"]["core_req_i"][1] != last["in"]["core_req_i"][1] and
                first["out"]["sram_ce_o"] == 9 and last["out"]["sram_ce_o"] == 0 and
                all(c["out"]["core_rsp_o"][0]["gnt"] and c["out"]["core_rsp_o"][0]["gtag"] == 4
                    for c in states) and not record["in"]["rst_n"] and
                not next_output["core_rsp_o"][0]["rvalid"] and not next_output["dma_rsp_o"][0]["rvalid"]):
            hit("DMARB_RST_1_COMB_CE")
        if (index >= 3 and all(not c["in"]["rst_n"] and not c["in"]["cfg_req_i"] for c in states) and
                all(first["in"][key] != last["in"][key]
                    for key in ("cfg_we_i", "cfg_addr_i", "cfg_wdata_i"))):
            accepted, executed, capture = cycles[index - 3:index]
            if (accepted["in"]["cfg_req_i"] and not accepted["in"]["cfg_we_i"] and
                    accepted["in"]["cfg_addr_i"] == cfg_addr(7, 5, 3) and
                    executed["out"]["sram_ce_o"] == 128 and executed["out"]["sram_addr_o"][7] == 5 and
                    all(c["out"]["cfg_ack_o"] and
                        c["out"]["cfg_rdata_o"] == capture["in"]["sram_rdata_i"][7] >> 96 for c in states) and
                    not next_output["cfg_ack_o"]):
                hit("DMARB_CFG_1_ACK_LIVE_INPUTS")
    for name, legal, illegal in ADDRESS_PROBES:
        latency = 1 if legal == CONTROL else 3
        if not all(addr in addresses for addr in illegal):
            continue
        for index in range(len(cycles) - latency):
            accepted = cycles[index]
            response = cycles[index + latency]["out"]
            if (accepted["in"]["rst_n"] and accepted["in"]["cfg_req_i"] and
                    not accepted["in"]["cfg_we_i"] and accepted["in"]["cfg_addr_i"] == legal and
                    not accepted["out"]["cfg_ack_o"] and response["cfg_ack_o"]):
                hit(name)
                break
