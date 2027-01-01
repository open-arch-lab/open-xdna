"""Vector pipeline callbacks. Position zero of each instruction is E1."""

import golden
import ct_dcmp_model as dcmp
import ct_vmac_model as mac
import ct_vcvt_model as cvt
import ct_core_isa as dec
from ct_mov_model import CR_FIELDS, SR_FIELDS


def mask(width):
    return (1 << width) - 1


class Partial(int):
    """Unspecified bits are zero placeholders and never used for control."""

    def __new__(cls, value, unknown):
        if not unknown:
            return int(value)
        result = super().__new__(cls, int(value) & ~unknown)
        result.unknown = unknown
        return result


def unknown(value):
    return getattr(value, "unknown", 0)


def cut(value, low, width):
    if value is None:
        return Partial(0, mask(width))
    return Partial((value >> low) & mask(width), (unknown(value) >> low) & mask(width))


def require(value, what, used=-1):
    assert value is not None and not unknown(value) & used, f"CCORE_ENV_PROG: undefined {what}"
    return value


def output(value, width):
    if unknown(value):
        return int(value), mask(width) & ~unknown(value)
    return value


def concat(values, width):
    return Partial(sum(int(x) << (width * i) for i, x in enumerate(values)),
                   sum(unknown(x) << (width * i) for i, x in enumerate(values)))


def expand_bf16(data):
    return concat([Partial((data >> (16 * k) & 65535) << 16,
                           (unknown(data) >> (16 * k) & 65535) << 16) for k in range(16)], 32)


def affected(data, width, *sources):
    return Partial(0, mask(width)) if data is None or any(map(unknown, sources)) else data


class Vector:
    def later(self, stage, callback):
        self.actions[self.position + stage - 1].append(callback)

    def write_vector(self, stage, group, dest, value, current=1):
        self.vector_writes[self.position + stage - current].append(
            (stage, group, False, dec.vsel(**dest), value))

    def flag(self, name, value, delay=0):
        dst = dec.sreg(dec.SR, SR_FIELDS.index(name))
        self.flags[self.position + delay].append((dst, value))

    def control(self, name):
        return require(self.reg(dec.sreg(dec.CR, CR_FIELDS.index(name))), name)

    def matrix(self, d):
        t2, vr = d["t2_o"], d["vrd_o"]
        if not t2["vec_v"]:
            return
        ins = mac.decode(t2["vec"])
        if ins.name.startswith("vclr"):
            self.write_vector(ins.stage, "matrix", ins.selection, 0)
            return
        if ins.name == "vmov.d":
            self.later(3, lambda: self.write_vector(5, "matrix", ins.selection,
                                                   self.vector(dec.vsel(**vr["ac1"])), 3))
            return
        conf = require(self.reg(d["rd_o"]["vc"]), "matrix mode", 0xff3fff)
        x = self.vector(dec.vsel(**vr["vca"])) if ins.form else 0
        y = self.vector(dec.vsel(**vr["vcb"])) if ins.form else 0
        q = self.vector(dec.vsel(dec.VF_Q, vr["vcq"], 1)) if vr["vcq"] is not None else 0
        require(q, "sparse mask")

        def accumulator(key):
            sel = dec.vsel(**vr[key])
            if not ins.floating:
                for stage, group, _, target, value in self.vector_writes[self.position]:
                    if group == "matrix" and stage == 5 and target == sel:
                        return value
            return self.vector(sel)

        def execute():
            first = accumulator("ac1") if ins.acc1 is not None and not conf & 1 else 0
            second = accumulator("ac2") if ins.acc2 is not None else None
            args = (conf, x, y, q, first, second, bool(ins.form), mac.NEGATE[ins.name.removesuffix(".f")])
            shape = mac.mode(conf)
            valid = not ins.form or (mac.form_for(shape) == ins.form and (shape[0] == 2) == ins.floating)
            if ins.floating:
                data, flags = (golden.matrix_float(*args) if valid else None) or (None, None)
                flag = affected(flags, 5, first, second, x, y)

                def update():
                    enabled = self.control("fp_mask")
                    self.flag("fp", Partial(flag & enabled, unknown(flag) & enabled))

                self.later(5, update)  # E7, four advances from E3
            else:
                data = golden.matrix(*args) if valid and shape[0] < 2 else None
            result = affected(data, 512 if ins.floating else 1024, first, second, x, y)
            self.write_vector(ins.stage, "matrix", ins.selection, result, 3)

        self.later(3, execute)

    def convert(self, d):
        t2 = d["t2_o"]
        if not t2["st_v"]:
            return None
        ins = cvt.decode(t2, "st")
        src = self.vector(dec.vsel(**d["vrd_o"]["rs"]))
        shift = self.reg(dec.sreg(dec.S, d["rd_o"]["s1s"] or 0))
        cr = self.controls()
        if ins.op in cvt.SRS or ins.op == "vfloor":
            require(shift, "conversion shift")
        for control in (("sat", "srs_sign", "rnd") if ins.op in cvt.SRS else
                        ("sat", "pack_sign") if ins.op in cvt.PACK else
                        ("rnd", "f2f_mask") if ins.op in cvt.BF16 else ("f2i_mask",)):
            require(cr[control], control)
        value, flag = cvt.convert_st(ins, dict(op_i=dict(rs=src), s1_i=shift, cr_i=cr))
        if ins.op in cvt.SRS:
            self.flag("srs_of", affected(flag, 1, src), 2)
        elif ins.op in cvt.BF16:
            self.flag("f2f", affected(flag, 5, src))
        elif ins.op == "vfloor":
            self.flag("f2i", affected(flag, 5, src), 1)
        value = affected(value, cvt.WIDTH.get(ins.dst, 256), src)
        if ins.dst:
            self.write_vector(4 if ins.op == "vsrs" else 2, "vector_a", ins.select(), value)
        return value

    def load_convert(self, d, op):
        ins = cvt.decode(d["t2_o"], "lda")

        def capture():
            if ins.op == "vlda.conv":
                self.write_vector(7, "acc_move", ins.select(), expand_bf16(op.result), 7)
                return
            sign = ins.sgn or self.control("ups_sign")
            shift = require(self.reg(dec.sreg(dec.S, d["rd_o"]["s7"])), "ups shift")

            def expand():
                sat = self.control("sat")
                value, flag = (None, None) if sat == 2 else golden.ups(ins.mode, sign, sat, shift, op.result)
                self.flag("ups_of", affected(flag, 1, op.result))
                self.write_vector(9, "acc_move", ins.select(), affected(value, cvt.WIDTH[ins.dst], op.result), 8)

            self.later(2, expand)

        self.later(7, capture)

    def unpack(self, ins, source):
        def execute():
            src = source()
            sign = ins.signed or self.control("unpack_sign")
            value = golden.unpack(ins.wide, sign, src)
            self.write_vector(7, "vector_b", dec.isa.x(ins.dst), affected(value, 512, src), 7)

        self.later(7, execute)

    def record_ready(self, rec):
        """DCMP_ORDER. Only bytes from older refills can determine a record."""
        if rec.record is not None:
            return True
        start = self.consumed
        assert start is not None, "CCORE_ENV_PROG: unknown compressed read position"
        level = rec.before - start
        count = min(max(level, 0), 68)
        chunk = bytearray()
        for pos in range(start, start + count):
            line = self.stream_lines[pos & ~31].result
            if line is None:
                return False
            require(line, "compressed mask", 255 << (8 * (pos & 31)) if pos - start < rec.mask_bytes else 0)
            chunk.append(line >> (8 * (pos & 31)) & 255)
        length = header = None
        if level >= rec.mask_bytes:
            header = int.from_bytes(chunk[:rec.mask_bytes], "little")
            length = dcmp.size_bytes(rec.mode, header)
        rec.record = dcmp.Record(start, level, header, length)
        if rec.op == "pop":
            self.consumed = None if header is None else start + dcmp.align4(length)
        rec.payload = chunk
        return True

    def stream_ready(self):
        while self.records:
            rec = self.records[0]
            if not self.record_ready(rec):
                return self.position < rec.due and self.filled - self.consumed <= 288
            self.records.popleft()
        return True

    def stream_result(self, ins):
        rec = ins.record
        # Rebase just this record onto the library's local SRAM. Its own refill
        # never contributes to its result. Supply enough complete 32-byte rows.
        stream = golden.Stream(ins.payload.ljust(65536, b"\0"))
        for _ in range((len(ins.payload) + 31) // 32):
            stream.run(ins.mode, 0)
        pair = stream.run(ins.mode, 3) if rec.complete else None
        self.flag("compr_uf", int(rec.level <= 64 if ins.mode else not rec.complete))
        if ins.mode:
            self.flag("sparse_of", stream.overflow if rec.complete else Partial(0, 1), 1)
            sel = dec.isa.q(ins.dst >> 1)
            shift = (1 - (ins.dst & 1)) * 64
            self.write_vector(7, "q_half", sel, (cut(rec.mask, 0, 64), shift), 5)
        data = pair[0] if pair and (not ins.mode or rec.mask.bit_count() <= 60) else Partial(0, mask(256))
        self.write_vector(7, "vector_b", dec.isa.w(ins.dst ^ int(bool(ins.mode))), data, 5)
        if ins.op == "pop":
            dp = dec.sreg(dec.SPC, 2)
            self.schedule(6, "dp", dp, lambda: Partial(0, mask(20)) if rec.mask is None else
                          dcmp.align4(self.reg(dp) + rec.length), 1)

    def load_b(self, d, op, address):
        ins = self.ldb
        if ins.op == "vldb.unpack":
            self.unpack(ins, lambda: op.result)
            return
        ins.before = self.filled
        if op is not None:
            self.stream_lines[self.filled] = op
            self.filled += 32
        if ins.op == "reset":
            self.consumed = ins.before + (address & 28)
            self.schedule(6, "dp", dec.sreg(dec.SPC, 2), address, 5)
        elif ins.reading:
            ins.due = self.position + 4
            self.records.append(ins)
            self.later(5, lambda: self.stream_result(ins))

    def prepare_b(self, d):
        t2 = d["t2_o"]
        self.ldb = dcmp.decode(t2["ldb"]) if t2["ldb_v"] else None
        self.skip_b = False
        if not self.ldb:
            return
        if self.ldb.op == "vunpack":
            src = dec.vsel(**d["vrd_o"]["ru"])
            self.unpack(self.ldb, lambda: self.vector(src))
        elif self.ldb.op in ("peek", "pop", "fill"):
            assert self.consumed is not None, "CCORE_ENV_PROG: unknown refill decision"
            self.skip_b = self.filled - self.consumed > 288
