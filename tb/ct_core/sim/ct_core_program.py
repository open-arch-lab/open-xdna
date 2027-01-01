"""Packet interpreter for the integrated core."""

import sys
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

TB = Path(__file__).resolve().parents[2]
for module in ("ct_decode", "ct_alu", "ct_agu", "ct_mov", "ct_vmv", "ct_vmac", "ct_vcvt", "ct_dcmp"):
    sys.path.insert(0, str(TB / module / "sim"))

import ct_agu_model as agu
import golden
import ct_vmv_model as vmv
from ct_mov_model import CR_FIELDS, SR_FIELDS
import alu_model as alu
import ct_core_isa as dec
from ct_core_isa import decode
from ct_core_env import ProgramRules
import ct_dcmp_model as dcmp
import ct_vcvt_model as cvt
import ct_vmac_model as mac
from ct_core_vector import Vector, Partial, affected, concat, cut, mask, output, require, unknown

WORD = (1 << 32) - 1
ADDRESS = (1 << 20) - 1
SP, LR, LC, LS, LE = (dec.sreg(dec.SPC, n) for n in (12, 4, 10, 0, 8))
CARRY = dec.sreg(dec.SR, 0)
WIDTH = (0, 32, 8, 8, 16, 16, 128, 128, 256, 256, 256, 256, 128)


def bits(value, low, width):
    return (value >> low) & ((1 << width) - 1)


def signed(value, width):
    sign = 1 << (width - 1)
    return (value & (sign - 1)) - (value & sign)


def packet_at(memory, pc):
    pc &= 0x3fff
    start = pc & ~3
    data = sum(memory.get((start + i * 4) & 0x3fff, 0) << (i * 32)
               for i in range(5)) >> ((pc & 3) * 8)
    width = 8 * dec.isa.packet_bytes(data)
    for offset in range(0, width // 8, 2):
        assert ((pc + offset) & 0x3ffc) in memory, f"CCORE_ENV_PROG: uninitialized PM at {pc + offset:#x}"
    return data & mask(width), width // 8


@lru_cache(maxsize=8192)
def packet_layout(packet):
    template = dec.isa.template_for(packet)
    return template.name, template.split(packet)


def encoding_profile(packet):
    template, fields = packet_layout(packet)
    rows = [dec.isa.identify(slot, raw)[0] for slot, raw in fields.items()]
    return template, tuple(row.name for row in rows if row is not None)


def vector_slices(select):
    file, index = bits(select, 8, 2), bits(select, 4, 4)
    for part in range(4):
        if select & (1 << part):
            if file == dec.VF_X:
                yield file, index + part // 2, part % 2
            else:
                yield file, index, part


def scalar_name(register):
    files = ("r", "p", "m", "dn", "dj", "dc", "s", "spc", "cr", "sr")
    return f"{files[register >> 5]}{register & 31}"


def register_width(reg):
    cls, idx = reg >> 5, reg & 31
    if cls in (dec.P, dec.M, dec.DN, dec.DJ, dec.DC) or cls == dec.SPC and reg != LC:
        return 20
    if cls == dec.S:
        return 6
    if cls == dec.CR:
        return (1, 5, 5, 5, 1, 1, 4, 1, 1, 2, 1, 1)[idx]
    if cls == dec.SR:
        return (1, 1, 5, 5, 5, 1, 1, 2, 1, 1)[idx]
    return 32


@dataclass
class DataBits:
    """Count effective architectural writes and committed DM payloads once."""

    writeback_bits: int = 0
    writeback_masked_bits: int = 0
    store_bits: int = 0
    store_masked_bits: int = 0
    masked_by_source: Counter = field(default_factory=Counter)

    def writeback(self, source, width, value):
        self.writeback_bits += width
        masked = (unknown(value) & mask(width)).bit_count()
        if masked:
            self.writeback_masked_bits += masked
            self.masked_by_source[source] += masked

    def store(self, enable, known):
        self.store_bits += enable.bit_count()
        masked = (enable & ~known).bit_count()
        if masked:
            self.store_masked_bits += masked
            self.masked_by_source["dm"] += masked

    def report(self):
        return dict(writeback_bits=self.writeback_bits, writeback_masked_bits=self.writeback_masked_bits,
                    store_bits=self.store_bits, store_masked_bits=self.store_masked_bits,
                    total_bits=self.writeback_bits + self.store_bits,
                    masked_bits=self.writeback_masked_bits + self.store_masked_bits,
                    masked_by_source=dict(self.masked_by_source))


@lru_cache(maxsize=8192)
def slot_write_targets(slot, raw):
    """Decode one slot and expand its writes to scalar words or vector slices."""
    d = dec.slot_control(slot, raw)
    targets = []
    upper_counter = None

    def scalar(stage, register):
        targets.append((stage, scalar_name(register)))

    def vector(stage, select):
        for file, index, part in vector_slices(select):
            targets.append((stage, f"{('x', 'q', 'cm')[file]}{index}[{part}]"))

    ctl = alu.unpack_ctl(d["alu_o"])
    op = ctl["op"]
    if op:
        scalar(2 if op == dec.ALU_MUL else 1, dec.sreg(ctl["cls"], ctl["idx"]))
        if op == dec.ALU_DIVS:
            scalar(1, dec.sreg(dec.R, 31))
        if op in (dec.ALU_ADD, dec.ALU_SUB, dec.ALU_ADC, dec.ALU_SBC, dec.ALU_ABS, dec.ALU_JNZD):
            scalar(1, CARRY)
    if d["br_o"] & (1 << 22):
        scalar(4, LR)
    mov = d["mov_o"]
    if mov:
        stage, dst = bits(mov, 32, 3) + 1, bits(mov, 44, 9)
        scalar(stage, dst)
        if bits(mov, 53, 3) == dec.MOV_CNTR:
            scalar(stage, dst + 1)
    if d["mova_o"]:
        scalar(1, bits(d["mova_o"], 11, 9))
    if d["tm_o"] & 64:
        scalar(7, d["tm_o"] & 31)
    if d["ss_o"]:
        scalar(7, d["ss_o"] & 31)
        scalar(8, dec.sreg(dec.SR, 7))
    if d["ms_o"] & (1 << 9):
        scalar(3, dec.sreg(dec.SR, 5))
    if d["vmov_o"]:
        vector(2, d["vmov_o"] & 1023)
    if d["scd_o"]:
        vector(7, d["scd_o"] & 1023)

    for n, ctl in enumerate(d["agu_o"]):
        ls = bits(d["ls_o"], 24 * n, 24)
        mode, ptr, mod = ctl["mode"], ctl["p"], ctl["m"]
        if mode in (dec.AG_POST_M, dec.AG_POST_IMM, dec.AG_2D, dec.AG_3D):
            scalar(1, dec.sreg(dec.P, ptr))
        if mode == dec.AG_SP_INC:
            scalar(1, SP)
        if mode in (dec.AG_2D, dec.AG_3D):
            scalar(1, dec.sreg(dec.DC, mod))
        if mode == dec.AG_3D:
            upper_counter = mod
        if ls and ls >> 20 <= 8 and not ls & (1 << 19):
            if ls >> 20 < dec.LS_Q:
                scalar(7, bits(ls, 10, 9))
            else:
                vector(7, ls & 1023)
    t2 = d["typed"]["t2_o"]
    if d["typed"]["ls_o"][1]["op"] == 12:
        vector(7, dec.vsel(**d["typed"]["ls_o"][1]["vdst"]))
    if t2["vec_v"]:
        ins = mac.decode(raw)
        vector(ins.stage, dec.vsel(**ins.selection))
    if t2["st_v"]:
        ins = cvt.store_slot(raw)
        if ins.dst:
            vector(4 if ins.op == "vsrs" else 2, dec.vsel(**ins.select()))
    if t2["lda_v"]:
        ins = cvt.load_slot(raw)
        vector(7 if ins.op == "vlda.conv" else 9, dec.vsel(**ins.select()))
    if t2["ldb_v"] and (ins := dcmp.decode(raw)):
        if ins.op.endswith("unpack"):
            vector(7, dec.vsel(**dec.isa.x(ins.dst)))
        if ins.op in ("pop", "reset"):
            scalar(6, dec.sreg(dec.SPC, 2))
        if ins.reading:
            vector(7, dec.vsel(**dec.isa.w(ins.dst ^ int(bool(ins.mode)))))
            if ins.mode:
                vector(7, dec.vsel(dec.VF_Q, ins.dst >> 1, 1))
    if t2["mv_v"]:
        ins = vmv.decode(raw)
        result = vmv.execute(ins, dict(op_i=dict(mva=0, mvb=0), sop_i=dict(vp=0, s1=0, r29=0),
                                       cr_i=dict.fromkeys(CR_FIELDS, 0)))
        for wr in result.scalar:
            scalar(2, dec.sreg(**wr["dst"]))
        if result.vector:
            vector(result.stage, dec.vsel(**result.vector["sel"]))
    return tuple(targets), upper_counter


def packet_write_targets(fields, read_register=None):
    for slot, raw in fields.items():
        targets, mod = slot_write_targets(slot, raw)
        for stage, register in targets:
            yield slot, stage, register
        # The generator reserves a possible rollover. At issue, use the old DC and DN.
        if mod is not None and (read_register is None
                                or read_register(dec.sreg(dec.DC, mod)) >= read_register(dec.sreg(dec.DN, mod))):
            yield slot, 1, scalar_name(dec.sreg(dec.DC, (mod + 4) & 7))


@dataclass
class Access:
    seq: int
    channel: int
    direction: int
    address: int
    width: int
    write: bool
    value: int | None = 0
    previous: object = None
    result: int | None = None
    complete: bool = False
    lane: int = -1
    undefined: int = 0

    @property
    def port(self):
        return 3 * self.direction + self.channel

    @property
    def tag(self):
        return (self.seq & 15) * 4 + self.channel

    @property
    def bank(self):
        return self.address >> 14 & 3

    def overlaps(self, other):
        return (self.direction == other.direction and self.bank == other.bank
                and (self.width == 256 or other.width == 256
                     or (self.address ^ other.address) & 16 == 0))

    def request(self):
        width = max(self.width, 32)
        word = (self.address & 31) // 4
        shift = word * 32
        data = self.value
        if self.previous is not None:
            shift_in_word = (self.address & 3) * 8
            replace_bits = ((1 << self.width) - 1) << shift_in_word
            old = bits(self.previous.result, shift, 32)
            data = Partial((old & ~replace_bits) | ((data << shift_in_word) & replace_bits),
                           (bits(unknown(self.previous.result), shift, 32) & ~replace_bits)
                           | ((unknown(data) << shift_in_word) & replace_bits))
        return dict(req=1, we=int(self.write), wide=int(self.width == 256),
                    addr=bits(self.address, 4, 12), tag=self.tag,
                    wmask=((1 << (width // 32)) - 1) << word if self.write else None,
                    wdata=output(Partial((data & mask(width)) << shift, (unknown(data) & mask(width)) << shift),
                                 256) if self.write and data is not None else None)


@dataclass
class Effect:
    seq: int
    fields: dict
    result: int | None = None
    offered: bool = False


class Program(Vector):
    """Advance by packet distance, keeping reads before writes at each position."""

    def __init__(self, memory):
        self.memory = memory
        self.vectors = {}
        self.agu = agu.Model(None)
        self.agu.defined = True
        self.cascade_words = deque()
        self.reset()

    def reset(self):
        self.regs = {LC: 1, dec.sreg(dec.CR, 4): 1, dec.sreg(dec.CR, 7): 1}
        self.data_bits = DataBits()
        self.pc = 0
        self.last_pc = 0
        self.redirect = None
        self.seq = 0
        self.issued = set()
        self.code = set()
        self.modified = set()
        self.previous_pc = 0
        self.position = 0
        self.rules = ProgramRules()
        self.drain = 0
        self.done_slots = None
        self.finished = False
        self.error = False
        self.writes = defaultdict(list)
        self.applications = defaultdict(list)
        self.subwords = defaultdict(list)
        self.batches = deque()
        self.results = defaultdict(list)
        self.events = deque()
        self.dm_events = deque()
        self.lock_events = deque()
        self.effects = {name: deque() for name in ("lock", "ss", "ms", "cget", "cput", "bus")}
        self.vector_writes = defaultdict(list)
        self.flags = defaultdict(list)
        self.actions = defaultdict(list)
        self.stream_lines = {}
        self.consumed = self.filled = 0
        self.records = deque()
        self.q_reads = defaultdict(list)
        self.cascade_reads = defaultdict(list)
        self.has_cascade_read = False
        self.waiting_timer = None
        self.timer_value = None
        self.stores = deque()
        self.branch_gaps = 0
        self.zol_gaps = 0

    def profile(self):
        encodings, templates = set(), set()
        for raw in self.issued:
            template, names = encoding_profile(raw)
            templates.add(template)
            encodings.update(names)
        return self.seq, encodings, templates, self.data_bits.report()

    def reg(self, reg):
        value = self.regs.get(reg, 0)
        if reg >> 5 in (dec.M, dec.DJ):
            sign_mask = 0xfff00000 if unknown(value) & 0x80000 else 0
            return Partial(signed(value, 20) & WORD, unknown(value) | sign_mask)
        return value

    def store_reg(self, reg, value, source):
        width = register_width(reg)
        value = cut(value, 0, width)
        if reg in (LC, LS, LE):
            require(value, "loop register")
        self.data_bits.writeback(source, width, value)
        self.regs[reg] = value

    def schedule(self, stage, group, register, value, delay=0):
        self.writes[self.position + delay].append((stage, group, register, value))

    def apply_writes(self):
        chosen = {}
        groups = set()
        for stage, group, register, value in sorted(self.writes.pop(self.position, []),
                                                    key=lambda entry: entry[0]):
            if group == "move" or group in ("alu", "lda") and register >> 5 == dec.R:
                if group in groups:
                    continue
                groups.add(group)
            chosen.setdefault(register, (group, value))
        for register, (group, value) in chosen.items():
            self.store_reg(register, value() if callable(value) else value, group)
        sticky = {}
        for register, flag in self.flags.pop(self.position, []):
            if register not in chosen:
                old = sticky.get(register, self.reg(register))
                sticky[register] = Partial(old | flag, (unknown(old) | unknown(flag)) & ~(old | flag))
        for register, value in sticky.items():
            self.store_reg(register, value, SR_FIELDS[register & 31])
        slices = {}
        for _, group, _, select, value in sorted(self.vector_writes.pop(self.position, []),
                                                  key=lambda entry: entry[0]):
            if group in groups:
                continue
            groups.add(group)
            data = value() if callable(value) else value
            for idx, key in enumerate(vector_slices(select)):
                if key in slices:
                    continue
                if group == "q_half":
                    # The other 64 bits of q retain their previous value.
                    header, shift = data
                    old = self.vector(select)
                    keep = mask(128) ^ (mask(64) << shift)
                    slices[key] = Partial((old & keep) | (header << shift),
                                          (unknown(old) & keep) | (unknown(header) << shift))
                    self.data_bits.writeback(group, 64, header)
                else:
                    width = 128 if key[0] == dec.VF_Q else 256
                    slices[key] = cut(data, 256 * idx, width)
                    self.data_bits.writeback(group, width, slices[key])
        self.vectors.update(slices)

    def vector(self, select, bypass=False):
        values = self.vectors
        if bypass:
            values = values.copy()
            for _, _, flagged, dst, data in self.vector_writes[self.position]:
                if flagged:
                    for idx, key in enumerate(vector_slices(dst)):
                        values[key] = cut(data, 256 * idx, 128 if key[0] == dec.VF_Q else 256)
        parts = [values.get(key, Partial(0, mask(128 if key[0] == dec.VF_Q else 256)))
                 for key in vector_slices(select)]
        return concat(parts, 256)

    def vmov(self, ctl):
        if not ctl & (1 << 22):
            return
        select, dst = bits(ctl, 10, 10), bits(ctl, 0, 10)
        data = self.vector(select, bool(ctl & (1 << 21)))
        group = ("vmov", "q_move", "acc_move")[dst >> 8]
        self.vector_writes[self.position + 1].append((2, group, bool(ctl & (1 << 20)), dst, data))

    def controls(self):
        return {name: self.reg(dec.sreg(dec.CR, i)) for i, name in enumerate(CR_FIELDS)}

    def move_vector(self, d):
        t2, rd, vr = d["t2_o"], d["rd_o"], d["vrd_o"]
        if not t2["mv_v"]:
            return
        ins = vmv.decode(t2["mv"])
        vp = rd["vp"] or 0
        sop = dict(vp=concat([self.reg(vp), self.reg(vp | 1)], 32),
                   r29=self.reg(29), s1=self.reg(dec.sreg(dec.S, rd["s1"] or 0)))
        operands = {k: self.vector(dec.vsel(**vr[k]), vr[k + "_byp"]) if vr[k] else 0
                    for k in ("mva", "mvb")}
        if ins.op in ("vshuffle", "vshift", "vshift.align", "vextract", "vsel", "vaddsub") or "r" in ins.fields and ins.op == "vextbcst":
            require(sop["vp"], "vector index or selection", mask(64 if ins.op in ("vsel", "vaddsub") else 32))
        if ins.op in ("vbcstshfl", "vinsert"):
            require(sop["r29"], "lane index")
        if rd["s1"] is not None:
            require(sop["s1"], "shift")
        if ins.op in ("vups", "vsrsm"):
            self.control("sat")
            if ins.op == "vsrsm":
                self.control("rnd")
            if ins.form.sign == "d":
                self.control("ups_sign" if ins.op == "vups" else "srs_sign")
        elif ins.form.sign == "d":
            self.control("vadd_sign")
        result = vmv.execute(ins, dict(op_i=operands, sop_i=sop, cr_i=self.controls()))
        sources = list(operands.values())
        if ins.op in ("vbcst", "vbcstshfl", "vpush.hi", "vpush.lo", "vinsert"):
            sources.append(cut(sop["vp"], 0, 8 << ins.form.size))
        if ins.op == "vextract":
            width = 8 << ins.form.size
            sources = [cut(operands["mva"], sop["vp"] * width % 512, width)]
        if ins.op == "vups":
            self.flag("ups_of", affected(result.overflow, 1, *sources))
        if ins.op == "vsrsm":
            self.flag("srs_of", affected(result.overflow, 1, *sources), 2)
        for n, wr in enumerate(result.scalar):
            self.schedule(2, "move high" if n else "move", dec.sreg(**wr["dst"]), affected(wr["data"], 32, *sources), 1)
        if result.vector:
            w = result.vector
            group = "acc_move" if w["sel"]["file"] == dec.VF_CM else "vmov"
            self.vector_writes[self.position + result.stage - 1].append(
                (result.stage, group, w["byp"], dec.vsel(**w["sel"]), affected(w["data"], 1024, *sources)))

    def addresses(self, decoded):
        addresses = []
        for ch in range(3):
            ctl = decoded["agu_o"][ch]
            if not ctl["mode"]:
                addresses.append(None)
                continue
            p, m = ctl["p"] or 0, ctl["m"] or 0
            registers = (dec.sreg(dec.P, p), SP, dec.sreg(dec.M, m), dec.sreg(dec.DJ, m),
                         dec.sreg(dec.DN, m), dec.sreg(dec.DC, m),
                         dec.sreg(dec.DJ, (m + 4) & 7), dec.sreg(dec.DN, (m + 4) & 7),
                         dec.sreg(dec.DC, (m + 4) & 7))
            needed = {1: (0, 3), 2: (0,), 3: (0, 2), 4: (0,), 5: (0, 4, 5),
                      6: (0, 4, 5), 7: (1,), 8: (1,)}[ctl["mode"]]
            if ctl["mode"] in (5, 6):
                if self.reg(registers[5]) < self.reg(registers[4]):
                    needed += (3,)
                elif ctl["mode"] == 5:
                    needed += (2,)
                else:
                    needed += (7, 8, 6 if self.reg(registers[8]) < self.reg(registers[7]) else 2)
            for idx in needed:
                require(self.reg(registers[idx]), "address operand", ADDRESS)
            operands = dict(zip("p sp m dj dn dc djh dnh dch".split(),
                                (self.reg(r) & ADDRESS for r in registers)))
            self.agu.e1 = ctl
            result = self.agu.comb({"op_i": operands, "skip_i": ch == 1 and self.skip_b})
            addresses.append(result["addr_o"])
            write = result["wr_o"]
            for flag, register, field in (("p", registers[0], "ptr"), ("sp", SP, "ptr"),
                                          ("dc", registers[5], "dc"), ("dch", registers[8], "dch")):
                if write[flag + "_we"]:
                    self.schedule(1, "agu", register, write[field])
        return addresses

    def scalar(self, d, inputs):
        rd = d["rd_o"]
        ctl = alu.unpack_ctl(d["alu_o"])
        op = ctl["op"]
        if op:
            a, b = self.reg(bits(rd, 48, 5)), self.reg(bits(rd, 43, 5))
            dst = dec.sreg(ctl["cls"], ctl["idx"])
            uses = []
            for k, arg in (("a", a), ("b", b)):
                if d["typed"]["rd_o"][k] is not None:
                    uses.append(arg)
            if op in (14, 15):
                require(b, "shift amount", 0x8000001f)
            if op in (27, 28):
                require(self.reg(27), "selection")
            if op in (dec.ALU_ADC, dec.ALU_SBC):
                uses.append(self.reg(CARRY))
            if op == dec.ALU_DIVS:
                uses.append(self.reg(31))
            if op == dec.ALU_MUL:
                self.schedule(2, "alu", dst, affected(a * b & WORD, 32, a, b), 1)
            else:
                data, flag = alu.alu_result(ctl, (a, b, self.reg(27), self.reg(31), self.reg(CARRY)))
                if op == dec.ALU_DIVS:
                    assert dst != 31, "CCORE_ENV_PROG: DIVS overlaps r31"
                    self.schedule(1, "div", 31, affected(flag, 32, *uses))
                elif flag is not None:
                    self.schedule(1, "carry", CARRY, affected(flag, 1, *uses))
                self.schedule(1, "alu", dst, affected(data, 32, *uses))
        value = d["mova_o"]
        if value >> 20:
            self.schedule(1, "lda", bits(value, 11, 9), signed(value, 11))
        value = d["mov_o"]
        op, dst, src, delay = bits(value, 53, 3), bits(value, 44, 9), bits(value, 35, 9), bits(value, 32, 3)
        if op == dec.MOV_CNTR:
            counter = inputs["cntr_i"]
            self.schedule(1, "move high", dst + 1, counter >> 32)
        elif src == dec.sreg(dec.SPC, 6):
            counter = (inputs["col_i"] << 16) | inputs["row_i"]
        else:
            counter = self.reg(src)
        if op:
            data = {dec.MOV_REG: counter, dec.MOV_IMM: value & WORD,
                    dec.MOV_ADD: affected((counter + (value & WORD)) & WORD, 32, counter),
                    dec.MOV_CNTR: counter & WORD}[op]
            self.schedule(delay + 1, "move", dst, data, delay)

    def gather(self, d, inputs):
        ls = d["ls_o"][1]
        size, high = ls["g4"]["sz"], ls["g4"]["hi"]
        source = self.vector(dec.vsel(**d["vrd_o"]["r4"]))
        require(source, "gather address", sum(ADDRESS << (32 * (4 * high + i)) for i in range(4)))
        accesses = []
        remapped = 0
        oor = unavailable = False
        for k in range(4):
            shift = 32 * (4 * high + k)
            v = bits(source, shift, 20)
            a = (v & ~31) | ((v & 31 & -(4 << size)) >> 1) | ((k & 1) << 4)
            direction = (a | 0x40000) // 0x10000 - 4
            op = Access(self.seq, k & 1, direction, a, 128, False, lane=k)
            oor |= a < 0x40000
            if direction > 3 or direction < 3 and not inputs["nbr_i"] & (1 << direction):
                unavailable = True
                op.result = 0
            else:
                self.applications[self.position + 3].append(op)
            accesses.append(op)
            self.gather_addresses.append(a)
            remapped |= (0x70000 + 32 * k + (v & 31)) << shift
        self.results[self.position + 6].extend(accesses)

        def result():
            # Separate rows keep different directions and repeated offsets independent.
            memory = bytearray(65536)
            for k, op in enumerate(accesses):
                memory[32 * k:32 * k + 32] = op.result.to_bytes(32, "little")
            data = golden.gather(size, high, remapped, memory)
            if not any(unknown(op.result) for op in accesses):
                return data
            for k, op in enumerate(accesses):
                memory[32 * k:32 * k + 32] = unknown(op.result).to_bytes(32, "little")
            return Partial(data, golden.gather(size, high, remapped, memory))

        self.vector_writes[self.position + 6].append(
            (7, "vector_b", False, dec.vsel(**ls["vdst"]), result))
        return oor, unavailable

    def memory_ops(self, d, addresses, inputs):
        self.gather_addresses = []
        converted = self.convert(d["typed"])
        self.matrix(d["typed"])
        oor = unavailable = False
        for channel, address in enumerate(addresses):
            ctl = bits(d["ls_o"], 24 * channel, 24)
            kind = ctl >> 20
            if not kind:
                continue
            if channel == 1 and self.skip_b:
                self.load_b(d["typed"], None, address)
                continue
            if kind == 12:
                oor, unavailable = self.gather(d["typed"], inputs)
                continue
            width = WIDTH[kind]
            address &= -(width // 8)
            region = address >> 16
            direction = (region | 4) - 4
            oor |= region < 4
            absent = direction > 3 or direction < 3 and not inputs["nbr_i"] & (1 << direction)
            unavailable |= absent
            write = bool(ctl & (1 << 19))
            data = self.reg(bits(d["rd_o"], 25, 9)) if write else 0
            op = Access(self.seq, channel, direction, address, width, write, data)
            if kind in (9, 10):
                op.value = converted
            elif write and kind == dec.LS_Q and not absent:
                self.q_reads[self.position + 1].append((op, dec.vsel(dec.VF_Q, d["typed"]["vrd_o"]["rq"], 1)))
            elif write and kind in (dec.LS_V128, dec.LS_V256):
                op.value = self.vector(dec.vsel(**d["typed"]["vrd_o"]["rs"]))
            if absent:
                op.result = 0
            elif write and width < 32:
                read = Access(self.seq, 0, direction, address, width, False)
                op.channel = 2
                op.previous = read
                self.applications[self.position + 3].append(read)
                self.subwords[self.position + 6].append((op, bits(d["rd_o"], 14, 5)))
                self.results[self.position + 6].append(read)
                self.applications[self.position + 9].insert(0, op)
            else:
                self.applications[self.position + (5 if kind == 10 else 3)].append(op)
            if write and not absent:
                self.stores.append(op)
            if not write:
                self.results[self.position + 6].append(op)
                load = lambda op=op, kind=kind: self.load_value(op, kind)
                if kind == 11:
                    if channel == 0:
                        self.load_convert(d["typed"], op)
                    else:
                        self.load_b(d["typed"], op, addresses[channel])
                elif kind in (dec.LS_Q, dec.LS_V128, dec.LS_V256):
                    group = "vector_b" if channel == 1 else "acc_move" if bits(ctl, 8, 2) == dec.VF_CM else "vector_a"
                    self.vector_writes[self.position + 6].append((7, group, False, ctl & 1023, load))
                else:
                    self.schedule(7, "lda", bits(ctl, 10, 9), load, 6)
        if oor or unavailable:
            self.dm_events.append((self.seq, int(oor), int(unavailable)))

    @staticmethod
    def load_value(op, kind):
        data = cut(op.result, (op.address & 31) * 8, op.width)
        if kind in (dec.LS_S8, dec.LS_S16):
            sign = unknown(data) & (1 << (op.width - 1))
            return Partial(signed(data, op.width) & WORD, unknown(data) | (WORD ^ mask(op.width) if sign else 0))
        return data

    def bus_ops(self, d, addresses):
        ctl = d["tm_o"]
        rd = d["rd_o"]
        for channel, flag in ((0, 64), (2, 32)):
            if not ctl & flag:
                continue
            write = channel == 2
            addr = addresses[channel] & 0x7fffc
            fields = dict(we=int(write), addr=addr, wdata=output(self.reg(bits(rd, 25, 9)), 32) if write else None)
            op = Effect(self.seq, fields)
            self.effects["bus"].append(op)
            if not write:
                self.results[self.position + 6].append(op)
                self.schedule(7, "lda", ctl & 31, lambda op=op: op.result, 6)

    def stream_ops(self, d, inputs):
        rd = d["rd_o"]
        ss = d["ss_o"]
        if ss & 64:
            op = Effect(self.seq, dict(nb=bits(ss, 5, 1), ok=0, last=0))
            self.effects["ss"].append(op)
            self.results[self.position + 6].append(op)
            self.schedule(7, "lda", ss & 31, lambda op=op: op.result, 6)
            self.schedule(8, "ss", dec.sreg(dec.SR, 7),
                          lambda op=op: op.fields["ok"] * 2 + op.fields["last"], 7)
        ms = d["ms_o"]
        if not ms & 4096:
            return
        kind = bits(ms, 10, 2)
        last = bits(ms, 7, 2)
        data = self.reg(bits(rd, 25, 9))
        if kind:
            require(data, "stream packet ID", 31)
        if kind == 1:
            data = (inputs["col_i"] << 21 | inputs["row_i"] << 16
                    | bits(ms, 4, 3) << 12 | (data & 31))
        elif kind == 2:
            data = ((data & 31) << 24 | bits(ms, 2, 2) << 22
                    | (ms & 3) << 20 | (require(self.reg(dec.sreg(dec.M, bits(rd, 19, 3))), "stream address", ADDRESS) & ADDRESS))
        if kind:
            data |= (1 ^ (data.bit_count() & 1)) << 31
        op = Effect(self.seq, dict(tdata=output(data, 32), tlast=last if last < 2 else require(self.reg(28), "tlast", 1) & 1,
                                   nb=bits(ms, 9, 1)))
        self.effects["ms"].append(op)
        if op.fields["nb"]:
            self.results[self.position + 2].append(op)
            self.schedule(3, "ms", dec.sreg(dec.SR, 5), lambda op=op: op.result, 2)

    def cascade_ops(self, d):
        ctl = d["scd_o"]
        if ctl & 4096:
            self.has_cascade_read = True
            op = Effect(self.seq, {})
            self.cascade_reads[self.position + 4].append(op)
            self.results[self.position + 6].append(op)
            select = ctl & 1023
            file = bits(select, 8, 2)
            shift = 512 if ctl & 2048 else 0
            self.vector_writes[self.position + 6].append(
                (7, "acc_move" if file == dec.VF_CM else "vector_a", False,
                 select, lambda op=op, shift=shift: op.result << shift))
        if d["mcd_o"] and self.control("mcd_en"):
            self.effects["cput"].append(Effect(self.seq, dict(data=output(self.vector(dec.vsel(**d["typed"]["vrd_o"]["rs"])), 512))))

    def lock_op(self, d, inputs):
        ctl = d["lk_o"]
        if not ctl & 512 or ctl & 128 and not require(self.reg(26), "conditional lock", 1) & 1:
            return
        lock_id = require(self.reg(bits(d["rd_o"], 48, 5)), "lock id", 63) & 63 if ctl & 64 else ctl & 63
        direction = lock_id >> 4
        if direction < 3 and not inputs["nbr_i"] & (1 << direction):
            self.lock_events.append(self.seq)
            return
        op = Effect(self.seq, dict(direction=direction, id=lock_id & 15, op=int(not ctl & 256),
                                  val=require(self.reg(bits(d["rd_o"], 43, 5)), "lock value", 127) & 127, tag=self.seq & 15))
        self.effects["lock"].append(op)

    def take_cascade(self):
        reads = self.effects["cget"]
        while reads and self.cascade_words:
            reads.popleft().result = self.cascade_words.popleft()

    def check_packet(self, d, addresses):
        pc, seq, rules = self.pc, self.seq, self.rules
        loop_end = pc == self.reg(LE) and LE in rules.loop_setup
        lock = d["lk_o"]
        unscheduled = d["sys_o"] & 31 or (lock and not lock & 256
                                           and (not lock & 128 or self.reg(26) & 1))
        rules.packet(seq, pc, bool(d["br_o"]), loop_end, self.reg(LC), unscheduled)
        streams = []
        if d["ss_o"]:
            streams.append((1, 7))
        if d["ms_o"]:
            streams.append((2, 6 if bits(d["ms_o"], 10, 2) else 3))
        if d["scd_o"] or d["mcd_o"]:
            streams.append((2, 7))
        accesses = [(a, 128, False, 5) for a in self.gather_addresses]
        for ch, address in enumerate(addresses):
            ctl = bits(d["ls_o"], ch * 24, 24)
            if ctl and ctl >> 20 != 12 and not (ch == 1 and self.skip_b):
                width = WIDTH[ctl >> 20]
                accesses.append((address, width, bool(ctl & (1 << 19)),
                                 11 if width < 32 else 7 if ctl >> 20 == 10 else 5))
        lock = 0 if not d["lk_o"] else 2 if d["lk_o"] & 256 else 1
        t2 = d["typed"]["t2_o"]
        conversion = t2["st_v"] and cvt.store_slot(t2["st"]).op in ("vst.conv", "vst.srs")
        rules.transactions(seq, lock, streams, accesses, conversion)
        for stage, group, r, _ in self.writes[self.position]:
            if r in (LS, LE, LC) and group != "loop":
                assert not loop_end, "CCORE_ENV_PROG: ZOL write at E1 loop end"
                rules.loop_setup[r] = pc if stage == 1 else self.previous_pc
        if loop_end:
            assert not (pc | self.reg(LS)) & 15, "CCORE_ENV_PROG: unaligned loop"
        alu_ctl = alu.unpack_ctl(d["alu_o"])
        if alu_ctl["op"] and alu_ctl["cls"] == dec.R:
            rules.write(seq, int(alu_ctl["op"] == dec.ALU_MUL), "X")
        mov_ctl = d["mov_o"]
        if mov_ctl:
            rules.write(seq, bits(mov_ctl, 32, 3), "M")
        mova = d["mova_o"]
        if mova >> 20 and bits(mova, 16, 4) == dec.R:
            rules.write(seq, 0, "A")
        load = bits(d["ls_o"], 0, 24)
        if (0 < load >> 20 < dec.LS_Q and not load & (1 << 19) and bits(load, 15, 4) == dec.R
                or d["ss_o"] or d["tm_o"] & 64):
            rules.write(seq, 6, "A")

    def branch(self, d, next_pc):
        ctl = d["br_o"]
        kind = ctl >> 23
        operand = self.reg(bits(d["rd_o"], 48, 5))
        if kind in (dec.BR_Z, dec.BR_NZ):
            require(operand, "branch condition")
        taken = kind == dec.BR_ALWAYS or kind == dec.BR_Z and operand == 0 or kind == dec.BR_NZ and operand != 0
        if ctl & (1 << 22):
            link = next_pc
            for _ in range(5):
                _, length = packet_at(self.memory, link)
                link = (link + length) & ADDRESS
            assert not link & 15, "CCORE_ENV_PROG: unaligned return"
            self.schedule(4, "link", LR, link, 3)
        if taken:
            source = bits(ctl, 20, 2)
            target = (ctl & ADDRESS, self.reg(dec.sreg(dec.P, bits(d["rd_o"], 22, 3))),
                      self.reg(LR))[source]
            require(target, "branch target", ADDRESS)
            assert not target & 15, f"CCORE_ENV_PROG: unaligned target {target:#x}"
            self.redirect = (5, target)
            self.branch_gaps += 5 * bool(target & 15)

    def timestamp(self, sequence, value):
        if self.waiting_timer == sequence:
            self.timer_value = value

    def advance(self, inputs, blocked):
        """Run ahead only to a pending result or the end of the bounded lookahead."""
        for _ in range(12):
            if self.finished or blocked(self.position):
                return
            for op in self.cascade_reads.pop(self.position, []):
                if self.control("scd_en"):
                    self.effects["cget"].append(op)
                else:
                    op.result = 0
            self.take_cascade()
            for op, select in self.q_reads.pop(self.position, []):
                op.value = self.vector(select)
            if self.applications.get(self.position):
                ops = self.applications.pop(self.position)
                self.batches.append(sorted(ops, key=lambda op: (op.seq, op.lane if op.lane >= 0 else 4 + op.channel)))
            if blocked(self.position) or any(op.result is None for op in self.results[self.position]):
                return
            if not self.stream_ready():
                return
            self.results.pop(self.position, None)
            for action in self.actions.pop(self.position, []):
                action()
            for op, register in self.subwords.pop(self.position, []):
                op.value = self.reg(register)
            if self.drain:
                self.apply_writes()
                self.drain -= 1
                self.position += 1
                self.finished = self.drain == 0
                continue
            pc = self.pc
            raw, length = packet_at(self.memory, pc)
            self.code.update((pc + n) & 0x3ffc for n in range(0, length, 2))
            assert not self.modified or self.code.isdisjoint(self.modified), "CCORE_ENV_PROG: program changed while active"
            d = decode(raw)
            if d["sys_o"] & 32:
                self.error = True
                self.drain = 11
                continue
            repeat_loop = pc == self.reg(LE) and self.reg(LC) != 1
            writes = list(packet_write_targets(packet_layout(raw)[1], self.reg))
            if repeat_loop:
                writes.append(("loop", 1, scalar_name(LC)))
            self.rules.check_packet_writes(pc, writes)
            event = dict(instr=d["sys_o"] & 15, iev=d["iev_o"], pm_oor=int(pc >= 0x4000))
            timed = bits(d["mov_o"], 53, 3) == dec.MOV_CNTR and bool(event["instr"])
            if timed and self.waiting_timer is None:
                self.waiting_timer = self.seq
                self.events.append((self.seq, event))
            if timed and self.timer_value is None:
                return
            self.rules.resources(self.seq, d["typed"], writes)
            self.previous_pc, self.last_pc = self.last_pc, pc
            next_pc = (pc + length) & ADDRESS
            if self.redirect is not None:
                slots, target = self.redirect
                self.redirect = (slots - 1, target) if slots > 1 else None
                if slots == 1:
                    next_pc = target
            if repeat_loop:
                next_pc = self.reg(LS) & ~1
                self.schedule(1, "loop", LC, (self.reg(LC) - 1) & WORD)
                self.branch_gaps += 5 * bool((next_pc | pc) & 15)
            self.branch(d, next_pc)
            self.scalar(d, inputs | {"cntr_i": self.timer_value} if timed else inputs)
            if timed:
                self.waiting_timer = self.timer_value = None
            self.prepare_b(d["typed"])
            addresses = self.addresses(d)
            self.memory_ops(d, addresses, inputs)
            self.vmov(d["vmov_o"])
            self.move_vector(d["typed"])
            self.bus_ops(d, addresses)
            self.stream_ops(d, inputs)
            self.cascade_ops(d)
            self.lock_op(d, inputs)
            self.check_packet(d, addresses)
            if not timed and any(event.values()):
                self.events.append((self.seq, event))
            if any(r in (LC, LS, LE) and group != "loop"
                   for _, group, r, _ in self.writes[self.position]):
                self.zol_gaps += 6
            self.apply_writes()
            self.issued.add(raw)
            self.pc = next_pc
            self.seq += 1
            self.position += 1
            if self.done_slots is not None:
                self.done_slots -= 1
                if self.done_slots == 0:
                    self.drain = 11
            elif d["sys_o"] & 16:
                self.done_slots = 4
