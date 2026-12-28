"""cocotb scoreboard for the standalone ct_decode model."""
from collections import Counter
import json
import os
from pathlib import Path

import cocotb
from bench import Bench
from dec_model import DecodeModel, TEMPLATES, _catalog_row, length
from dec_stimulus import directed, illegal, random_trace
from dec_coverage import IDLE, WIDTHS, write_results

OUTPUTS = {
    "rd_o": "DEC_RD",
    "agrd_o": "DEC_AGU",
    "agu_o": "DEC_AGU",
    "alu_o": "DEC_ALU",
    "mov_o": "DEC_MOV",
    "mova_o": "DEC_MOVA",
    "br_o": "DEC_BR",
    "sys_o": "DEC_SYS",
    "iev_o": "DEC_IEV",
    "lk_o": "DEC_LOCK",
    "ss_o": "DEC_STREAM",
    "ms_o": "DEC_STREAM",
    "tm_o": "DEC_STREAM",
    "ls_o": "DEC_LS",
    "scd_o": "DEC_SCD",
    "mcd_o": "DEC_SCD",
    "vmov_o": "DEC_VMOV",
    "vrd_o": "DEC_VRD",
    "t2_o": "DEC_TIER2",
}

_RD_A = 0x1F << 48
_RD_B = 0x1F << 43
_RD_MV = 0x1FF << 34
_RD_ST = 0x1FF << 25
_RD_BP = 0x7 << 22
_RD_CM = 0x7 << 19
_RD_SB = 0x1F << 14


def _set_mask(expected, name, mask):
    if name in expected:
        expected[name] = (int(expected[name]), int(mask))


def _agu_masks(expected):
    if "agu_o" not in expected:
        return
    agu_value = int(expected["agu_o"])
    agu_mask = 0
    agrd_mask = 0
    for i in range(3):
        ctl = (agu_value >> (30 * i)) & ((1 << 30) - 1)
        mode = (ctl >> 26) & 0xF
        agu_mask |= 0xF << (26 + 30 * i)
        if mode in (1, 3, 5, 6):
            agu_mask |= (0x7 << (23 + 30 * i)) | (0x7 << (20 + 30 * i))
            agrd_mask |= 0x3F << (6 * i)
        elif mode in (2, 4):
            agu_mask |= (0x7 << (23 + 30 * i)) | (0xFFFFF << (30 * i))
            agrd_mask |= 0x38 << (6 * i)
        elif mode in (7, 8):
            agu_mask |= 0xFFFFF << (30 * i)
    _set_mask(expected, "agu_o", agu_mask)
    if "agrd_o" in expected:
        _set_mask(expected, "agrd_o", agrd_mask)


def _apply_idle_masks(expected):
    """DEC_IDLE and §4.4. Masks depend only on the model's decoded controls."""
    if not expected:
        return {}  # DEC_ENV_LEN violation, §3.
    e = dict(expected)
    if e["sys_o"] & 32:
        return {"sys_o": (32, 32)}  # §7: only err is defined.

    # DEC_RD: implicit addresses and tier2-only vc/vp/s1/s7 are not read.
    rd = 0
    alu = e["alu_o"]
    op = alu >> 21
    uses_imm = (alu >> 11) & 1
    binary = 1 <= op <= 16 or op in (26, 27, 28)
    if op and op != 30:
        rd |= _RD_A
    if binary and not uses_imm:
        rd |= _RD_B
    # Unary operations have no second operand. Ignore imm on register forms.
    _set_mask(e, "alu_o", (31 << 21) | ((511 << 12) if op else 0) |
              (2048 if binary or op == 30 else 0) | (2047 if uses_imm else 0))

    # DEC_MOV: src is only used for reg/add, dly for reg, imm for imm/add.
    mov = e["mov_o"] >> 53
    mask = (7 << 53) | ((511 << 44) if mov else 0)
    if mov in (1, 3):
        rd |= _RD_MV
        mask |= 511 << 35
    if mov == 1:
        mask |= 7 << 32
    if mov in (2, 3):
        mask |= 0xffffffff
    _set_mask(e, "mov_o", mask)

    # DEC_BR: tsel is unused when idle, target is only used by direct branches.
    branch = e["br_o"]
    kind, tsel = branch >> 23, (branch >> 20) & 3
    if kind and tsel == 1:
        rd |= _RD_BP
    if kind in (2, 3) and tsel == 0:
        rd |= _RD_A
    _set_mask(e, "br_o", (15 << 22) | ((3 << 20) if kind else 0) |
              (0xfffff if kind and tsel == 0 else 0))

    # DEC_LS: op only while idle. Only loads have a destination, selected
    # by op. DEC_VRD: unused rs/rq, ru and tier2 vector payload are ignored.
    ls = e["ls_o"]
    ls_mask = 0
    for i in range(3):
        word = (ls >> (i * 24)) & 0xffffff
        op, store = word >> 20, word & (1 << 19)
        mask = 15 << 20
        if op:
            mask |= 1 << 19
            if not store:
                mask |= (511 << 10) if op <= 5 else 1023
            elif i == 0:
                rd |= _RD_SB
            elif op == 1:
                rd |= _RD_ST
        ls_mask |= mask << (24 * i)
    _set_mask(e, "ls_o", ls_mask)
    vrd = (1 << 77) | (1 << 66)
    if e["vrd_o"] & (1 << 77):
        vrd |= 1023 << 78
    if ls >> 68 == 6:
        vrd |= 3 << 64
    _set_mask(e, "vrd_o", vrd)
    # DEC_AGU: register modes ignore imm. Immediate modes ignore m, SP
    # modes also ignore p. Check even unused p/m for port equality below.
    _agu_masks(e)

    # DEC_LOCK: register locks have no immediate ID. DEC_STREAM: word has
    # no header, PH has no op/nw, CPH no ptype. TM dst is load-only.
    lock = e["lk_o"]
    if lock & 512:
        rd |= _RD_B
        if lock & 64:
            rd |= _RD_A
    _set_mask(e, "lk_o", (0x3c0 if lock & 64 else 0x3ff) if lock & 512 else 512)
    ms = e["ms_o"]
    kind = (ms >> 10) & 3
    if ms & 4096:
        rd |= _RD_ST
        if kind == 2:
            rd |= _RD_CM
    _set_mask(e, "ms_o", (0x1f80 | (0, 0x70, 15)[kind]) if ms & 4096 else 4096)
    if e["tm_o"] & 32:
        rd |= _RD_ST
    _set_mask(e, "tm_o", 127 if e["tm_o"] & 64 else 96)
    _set_mask(e, "rd_o", rd)
    # §4.2: only valid is defined for an idle valid-gated control word.
    for name, bit in (("mova_o", 20), ("ss_o", 6), ("scd_o", 12), ("vmov_o", 22)):
        _set_mask(e, name, (2 << bit) - 1 if e[name] & (1 << bit) else 1 << bit)
    for name, mask in (("sys_o", 63), ("iev_o", 2047), ("mcd_o", 1)):
        _set_mask(e, name, mask)
    # §4.2, §4.3. All five valid bits are zero. Payload is never used.
    _set_mask(e, "t2_o", 31 << 106)
    return e


async def check_agrd(values, record):
    if "agu_o" not in record["expected"]:
        return
    actual = record["actual"]
    for i in range(3):
        if ((actual["agu_o"] >> (30 * i + 20)) ^ (actual["agrd_o"] >> (6 * i))) & 63:
            raise AssertionError(f"scoreboard DEC_AGU p/m mismatch ch={i} pkt={values['pkt_i']:#x}")


class IdleMaskedDecodeModel:
    def __init__(self, tier2=0):
        self.inner = DecodeModel(tier2)

    def comb(self, values):
        return _apply_idle_masks(self.inner.comb(values))

    def step(self, values):
        return self.inner.step(values)


def drive(dut, values):
    dut.pkt_i.value = int(values["pkt_i"])


def difference_rule(pkt, port, expected, delta):
    """Identify the affected contract from the packet and defined differences."""
    if port == "sys_o" and delta & 32:
        for template in TEMPLATES:
            fields = template.match(pkt)
            if fields is not None:
                if len(fields) > 1:
                    return "DEC_ERR_ALL" if expected & 32 else "DEC_SLOT"
                if not expected & 32:
                    return "DEC_TIER1"
                slot, raw = next(iter(fields.items()))
                return "DEC_RESERVED" if _catalog_row(slot, raw) is None else "DEC_TIER2"
        return "DEC_NO_TEMPLATE"
    if port == "mov_o" and expected >> 53 and (expected ^ delta) >> 53 == 0:
        # A missing long-slot move on a multi-slot packet.
        if any("lng" in t.slots and len(t.slots) > 1 and t.match(pkt) for t in TEMPLATES):
            return "DEC_SLOT"
    for name, bits in IDLE.values():
        if name == port and not expected & bits and delta & bits:
            return "DEC_IDLE"
    if port == "rd_o" and delta & ((15 << 39) | (15 << 30)):
        return "DEC_SREG"  # Class of mv or st, distinct from read indices.
    if port == "ls_o" and any(delta & (1023 << (24*i)) for i in range(3)):
        return "DEC_VSEL"
    return OUTPUTS[port]


def diagnose(dut, model):
    # The common driver stops before the rising edge on a mismatch. Report
    # one precise rule and the full observable words while the pins are stable.
    pkt = int(dut.pkt_i.value)
    expected = model.comb({"pkt_i": pkt})
    for port in OUTPUTS:
        if port in expected:
            value, mask = expected[port]
            actual = int(getattr(dut, port).value)
            delta = (value ^ actual) & mask
            if delta:
                rule = difference_rule(pkt, port, value, delta)
                raise AssertionError(f"scoreboard {rule} pkt_i={pkt:#x} port={port} "
                                     f"model={value:#x} actual={actual:#x} mask={mask:#x}") from None


class LengthChecks:
    """Count the independent SV monitor outcomes even without a scoreboard."""
    def __init__(self):
        self.clean = Counter()
        self.excess = Counter()
        self.violations = []

    def sample(self, dut, record):
        pkt = record["pkt_i"]
        width = int(dut.env_width_o.value)
        above = int(dut.env_excess_o.value)
        if width != length(pkt) or above != bool(pkt >> width):
            raise AssertionError(f"DEC_ENV_LEN monitor disagreement pkt_i={pkt:#x}")
        if above != (record["label"] == "violation"):
            raise AssertionError(f"DEC_ENV_LEN unexpected input domain pkt_i={pkt:#x}")
        if above:
            if record["compared_names"]:
                raise AssertionError("DEC_ENV_LEN compared undefined outputs")
            self.excess[width] += 1
            self.violations.append((width, f"{pkt:032x}"))
        else:
            self.clean[width] += 1
        if int(dut.env_errors_o.value) != len(self.violations):
            raise AssertionError(f"DEC_ENV_LEN assertion count mismatch at pkt_i={pkt:#x}")

    def finish(self):
        if set(self.clean) != set(WIDTHS) or set(self.excess) != set(WIDTHS[:-1]):
            raise AssertionError("DEC_ENV_LEN unexercised lengths")
        result = {"clean": self.clean, "above": self.excess, "violations": self.violations}
        Path("ct_decode_env.json").write_text(json.dumps(result, indent=4) + "\n")
        print(f"DEC_ENV_LEN in-domain {sum(self.clean.values())}, violations {sum(self.excess.values())}")


@cocotb.test()
async def test_ct_decode(dut):
    seed = int(os.environ.get("SEED", "1234"), 0)
    tier2 = 0
    for parameter in os.environ.get("PARAMS", "").split():
        if parameter.startswith("TIER2="):
            tier2 = int(parameter.split("=", 1)[1], 0)
    model = IdleMaskedDecodeModel(tier2)
    bench = Bench(dut, model, drive, OUTPUTS, clock="clk")
    monitor = LengthChecks()

    async def sample(values, record):
        record["pkt_i"] = int(dut.pkt_i.value)
        if record["pkt_i"] != values["pkt_i"]:
            raise AssertionError("scoreboard DEC_SLOT driven packet changed before sampling")
        monitor.sample(dut, record)
        if bench.scoreboard:
            await check_agrd(values, record)

    phases = {}
    random_count = max(5000, int(os.environ.get("RANDOM_COUNT", "5000"), 0))
    for phase, trace in (("directed", directed(seed, tier2)), ("violation", illegal()),
                         ("random", random_trace(seed, random_count))):
        start = len(bench.records)
        try:
            await bench.run(({"pkt_i": item["pkt_i"]} for item in trace), label=phase, after_edge=sample)
        except AssertionError as error:
            if str(error).startswith("scoreboard "):
                diagnose(dut, model)
            raise
        phases[phase] = bench.records[start:]
    monitor.finish()
    if bench.scoreboard:
        bench.assert_all_outputs_compared()
        write_results(seed, phases)
    print(f"Compared {bench.compared} output samples, undefined {bench.skipped}")
