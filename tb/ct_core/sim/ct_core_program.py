"""Packet interpreter for the tier-one core."""

import sys
from collections import defaultdict, deque
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

TB = Path(__file__).resolve().parents[2]
for module in ("ct_decode", "ct_alu", "ct_agu", "ct_mov"):
    sys.path.insert(0, str(TB / module / "sim"))

import agu_model as agu
import alu_model as alu
import dec_model as dec
from ct_core_env import ProgramRules

WORD = (1 << 32) - 1
ADDRESS = (1 << 20) - 1
SP, LR, LC, LS, LE = (dec.sreg(dec.SPC, n) for n in (12, 4, 10, 0, 8))
CARRY = dec.sreg(dec.SR, 0)
WIDTH = (0, 32, 8, 8, 16, 16, 128, 128, 256)


def bits(value, low, width):
    return (value >> low) & ((1 << width) - 1)


def signed(value, width):
    sign = 1 << (width - 1)
    return (value & (sign - 1)) - (value & sign)


@lru_cache(maxsize=8192)
def decode(packet):
    return dec.DecodeModel().comb({"pkt_i": packet})


def packet_at(memory, pc):
    pc &= 0x3fff
    start = pc & ~3
    data = sum(memory.get((start + i * 4) & 0x3fff, 0) << (i * 32)
               for i in range(5)) >> ((pc & 3) * 8)
    width = dec.length(data)
    return data & ((1 << width) - 1), width // 8


@lru_cache(maxsize=8192)
def packet_layout(packet):
    width = dec.length(packet)
    for template in dec.TEMPLATES:
        if template.width == width and (fields := template.match(packet)) is not None:
            return template.name, fields
    raise AssertionError(f"packet {packet:#x} has no tier-one template")


def encoding_profile(packet):
    template, fields = packet_layout(packet)
    rows = [dec._catalog_row(slot, raw) for slot, raw in fields.items()]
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


@lru_cache(maxsize=8192)
def slot_write_targets(slot, raw):
    """Decode one tier-one slot and expand its writes to scalar words or vector slices."""
    d = dec.idle_outputs()
    assert dec.decode_slot(slot, raw, d), f"invalid {slot} encoding {raw:#x}"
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

    for agu_control, ls in zip(d["agu_o"], d["ls_o"]):
        ctl = agu.unpack_ctl(agu_control)
        mode, ptr, mod = ctl["mode"], ctl["p"], ctl["m"]
        if mode in (dec.AG_POST_M, dec.AG_POST_IMM, dec.AG_2D, dec.AG_3D):
            scalar(1, dec.sreg(dec.P, ptr))
        if mode == dec.AG_SP_INC:
            scalar(1, SP)
        if mode in (dec.AG_2D, dec.AG_3D):
            scalar(1, dec.sreg(dec.DC, mod))
        if mode == dec.AG_3D:
            upper_counter = mod
        if ls and not ls & (1 << 19):
            if ls >> 20 < dec.LS_Q:
                scalar(7, bits(ls, 10, 9))
            else:
                vector(7, ls & 1023)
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
            mask = ((1 << self.width) - 1) << shift_in_word
            old = bits(self.previous.result, shift, 32)
            data = (old & ~mask) | ((data << shift_in_word) & mask)
        return dict(req=1, we=int(self.write), wide=int(self.width == 256),
                    addr=bits(self.address, 4, 12), tag=self.tag,
                    wmask=((1 << (width // 32)) - 1) << word if self.write else None,
                    wdata=(data & ((1 << width) - 1)) << shift if self.write and data is not None else None)


@dataclass
class Effect:
    seq: int
    fields: dict
    result: int | None = None
    offered: bool = False


class Program:
    """Advance by packet distance, keeping reads before writes at each position."""

    def __init__(self, memory):
        self.memory = memory
        self.vectors = {}
        self.agu = agu.AguModel()
        self.agu.defined = True
        self.cascade_words = deque()
        self.reset()

    def reset(self):
        self.regs = {LC: 1, dec.sreg(dec.CR, 4): 1, dec.sreg(dec.CR, 7): 1}
        self.pc = 0
        self.last_pc = 0
        self.redirect = None
        self.seq = 0
        self.issued = set()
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
        return self.seq, encodings, templates

    def reg(self, reg):
        value = self.regs.get(reg, 0)
        if reg >> 5 in (dec.M, dec.DJ):
            return signed(value, 20) & WORD
        return value

    def store_reg(self, reg, value):
        cls, idx = reg >> 5, reg & 31
        if cls in (dec.P, dec.M, dec.DN, dec.DJ, dec.DC) or cls == dec.SPC and reg != LC:
            value &= ADDRESS
        elif cls == dec.S:
            value &= 63
        elif cls == dec.CR:
            value &= (1, 31, 31, 31, 1, 1, 15, 1, 1, 3, 1, 1)[idx]
        elif cls == dec.SR:
            value &= (1, 1, 31, 31, 31, 1, 1, 3, 1, 1)[idx]
        self.regs[reg] = value & WORD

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
            chosen.setdefault(register, value)
        for register, value in chosen.items():
            self.store_reg(register, value() if callable(value) else value)
        slices = {}
        for _, group, _, select, value in sorted(self.vector_writes.pop(self.position, []),
                                                  key=lambda entry: entry[0]):
            if group in groups:
                continue
            groups.add(group)
            data = value() if callable(value) else value
            for idx, key in enumerate(vector_slices(select)):
                slices.setdefault(key, None if data is None else bits(data, 256 * idx, 256))
        self.vectors.update(slices)

    def vector(self, select, bypass=False):
        values = self.vectors
        if bypass:
            values = values.copy()
            for _, _, flagged, dst, data in self.vector_writes[self.position]:
                if flagged:
                    for idx, key in enumerate(vector_slices(dst)):
                        values[key] = None if data is None else bits(data, 256 * idx, 256)
        parts = [values.get(key) for key in vector_slices(select)]
        return None if None in parts else sum(value << (256 * idx) for idx, value in enumerate(parts))

    def vmov(self, ctl):
        if not ctl & (1 << 22):
            return
        select, dst = bits(ctl, 10, 10), bits(ctl, 0, 10)
        data = self.vector(select, bool(ctl & (1 << 21)))
        self.vector_writes[self.position + 1].append((2, "vmov", bool(ctl & (1 << 20)), dst, data))

    def addresses(self, decoded):
        addresses = []
        for ch in range(3):
            control = bits(decoded["agu_o"], ch * 30, 30)
            if not control:
                addresses.append(None)
                continue
            ctl = agu.unpack_ctl(control)
            p, m = ctl["p"], ctl["m"]
            registers = (dec.sreg(dec.P, p), SP, dec.sreg(dec.M, m), dec.sreg(dec.DJ, m),
                         dec.sreg(dec.DN, m), dec.sreg(dec.DC, m),
                         dec.sreg(dec.DJ, (m + 4) & 7), dec.sreg(dec.DN, (m + 4) & 7),
                         dec.sreg(dec.DC, (m + 4) & 7))
            packed = sum((self.reg(r) & ADDRESS) << (20 * (8 - i))
                         for i, r in enumerate(registers))
            self.agu.e1 = ctl
            result = self.agu.comb({"op_i": packed})
            addresses.append(result["addr_o"])
            write, _ = result["wr_o"]
            for flag, register, low in ((69, registers[0], 40), (68, SP, 40),
                                        (67, registers[5], 20), (66, registers[8], 0)):
                if write & (1 << flag):
                    self.schedule(1, "agu", register, bits(write, low, 20))
        return addresses

    def scalar(self, d, inputs):
        rd = d["rd_o"]
        ctl = alu.unpack_ctl(d["alu_o"])
        op = ctl["op"]
        if op:
            a, b = self.reg(bits(rd, 48, 5)), self.reg(bits(rd, 43, 5))
            dst = dec.sreg(ctl["cls"], ctl["idx"])
            if op == dec.ALU_MUL:
                self.schedule(2, "alu", dst, a * b & WORD, 1)
            else:
                data, flag = alu.alu_result(ctl, (a, b, self.reg(27), self.reg(31), self.reg(CARRY)))
                if op == dec.ALU_DIVS:
                    if dst == 31:
                        data |= flag
                    else:
                        self.schedule(1, "div", 31, flag)
                elif flag is not None:
                    self.schedule(1, "carry", CARRY, flag)
                self.schedule(1, "alu", dst, data)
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
                    dec.MOV_ADD: (counter + (value & WORD)) & WORD,
                    dec.MOV_CNTR: counter & WORD}[op]
            self.schedule(delay + 1, "move", dst, data, delay)

    def memory_ops(self, d, addresses, inputs):
        oor = unavailable = False
        for channel, address in enumerate(addresses):
            ctl = bits(d["ls_o"], 24 * channel, 24)
            kind = ctl >> 20
            if not kind:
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
            if write and kind == dec.LS_Q and not absent:
                self.q_reads[self.position + 1].append((op, dec.vsel(dec.VF_Q, bits(d["vrd_o"], 64, 2), 1)))
            elif write and kind in (dec.LS_V128, dec.LS_V256):
                op.value = self.vector(bits(d["vrd_o"], 78, 10))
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
                self.applications[self.position + 3].append(op)
            if write and not absent:
                self.stores.append(op)
            if not write:
                self.results[self.position + 6].append(op)
                load = lambda op=op, kind=kind: self.load_value(op, kind)
                if kind in (dec.LS_Q, dec.LS_V128, dec.LS_V256):
                    group = "vector_b" if channel == 1 else "acc_move" if bits(ctl, 8, 2) == dec.VF_CM else "vector_a"
                    self.vector_writes[self.position + 6].append((7, group, False, ctl & 1023, load))
                else:
                    self.schedule(7, "lda", bits(ctl, 10, 9), load, 6)
        if oor or unavailable:
            self.dm_events.append((self.seq, int(oor), int(unavailable)))

    @staticmethod
    def load_value(op, kind):
        data = bits(op.result, (op.address & 31) * 8, op.width)
        return signed(data, op.width) if kind in (dec.LS_S8, dec.LS_S16) else data

    def bus_ops(self, d, addresses):
        ctl = d["tm_o"]
        rd = d["rd_o"]
        for channel, flag in ((0, 64), (2, 32)):
            if not ctl & flag:
                continue
            write = channel == 2
            addr = addresses[channel] & 0x7fffc
            fields = dict(we=int(write), addr=addr, wdata=self.reg(bits(rd, 25, 9)) if write else None)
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
        if kind == 1:
            data = (inputs["col_i"] << 21 | inputs["row_i"] << 16
                    | bits(ms, 4, 3) << 12 | (data & 31))
        elif kind == 2:
            data = ((data & 31) << 24 | bits(ms, 2, 2) << 22
                    | (ms & 3) << 20 | (self.reg(dec.sreg(dec.M, bits(rd, 19, 3))) & ADDRESS))
        if kind:
            data |= (1 ^ (data.bit_count() & 1)) << 31
        op = Effect(self.seq, dict(tdata=data, tlast=last if last < 2 else self.reg(28) & 1,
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
        if d["mcd_o"] and self.reg(dec.sreg(dec.CR, 4)):
            self.effects["cput"].append(Effect(self.seq, dict(data=self.vector(bits(d["vrd_o"], 78, 10)))))

    def lock_op(self, d, inputs):
        ctl = d["lk_o"]
        if not ctl & 512 or ctl & 128 and not self.reg(26) & 1:
            return
        lock_id = self.reg(bits(d["rd_o"], 48, 5)) & 63 if ctl & 64 else ctl & 63
        direction = lock_id >> 4
        if direction < 3 and not inputs["nbr_i"] & (1 << direction):
            self.lock_events.append(self.seq)
            return
        op = Effect(self.seq, dict(direction=direction, id=lock_id & 15, op=int(not ctl & 256),
                                  val=self.reg(bits(d["rd_o"], 43, 5)) & 127, tag=self.seq & 15))
        self.effects["lock"].append(op)

    def take_cascade(self):
        reads = self.effects["cget"]
        while reads and self.cascade_words:
            reads.popleft().result = self.cascade_words.popleft()

    def check_packet(self, d, addresses):
        pc, seq, rules = self.pc, self.seq, self.rules
        loop_end = pc == self.reg(LE) and LE in rules.loop_setup
        rules.packet(seq, pc, bool(d["br_o"]), loop_end, self.reg(LC))
        streams = []
        if d["ss_o"]:
            streams.append((1, 7))
        if d["ms_o"]:
            streams.append((2, 6 if bits(d["ms_o"], 10, 2) else 3))
        if d["scd_o"] or d["mcd_o"]:
            streams.append((2, 7))
        accesses = []
        for ch, address in enumerate(addresses):
            ctl = bits(d["ls_o"], ch * 24, 24)
            if ctl:
                accesses.append((address, WIDTH[ctl >> 20], bool(ctl & (1 << 19))))
        lock = 0 if not d["lk_o"] else 2 if d["lk_o"] & 256 else 1
        rules.transactions(seq, lock, streams, accesses)
        for _, group, r, _ in self.writes[self.position]:
            if r in (LS, LE, LC) and group != "loop":
                rules.loop_setup[r] = pc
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
        taken = kind == dec.BR_ALWAYS or kind == dec.BR_Z and operand == 0 or kind == dec.BR_NZ and operand != 0
        if ctl & (1 << 22):
            link = next_pc
            for _ in range(5):
                _, length = packet_at(self.memory, link)
                link = (link + length) & ADDRESS
            self.schedule(4, "link", LR, link, 3)
        if taken:
            source = bits(ctl, 20, 2)
            target = (ctl & ADDRESS, self.reg(dec.sreg(dec.P, bits(d["rd_o"], 22, 3))),
                      self.reg(LR))[source] & ~1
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
                if self.reg(dec.sreg(dec.CR, 7)):
                    self.effects["cget"].append(op)
                else:
                    op.result = 0
            self.take_cascade()
            for op, select in self.q_reads.pop(self.position, []):
                op.value = self.vector(select)
            if self.applications.get(self.position):
                ops = self.applications.pop(self.position)
                self.batches.append(sorted(ops, key=lambda op: (op.seq, op.channel)))
            if blocked(self.position) or any(op.result is None for op in self.results[self.position]):
                return
            self.results.pop(self.position, None)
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
            self.last_pc = pc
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
            addresses = self.addresses(d)
            self.memory_ops(d, addresses, inputs)
            self.vmov(d["vmov_o"])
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
