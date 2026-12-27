"""Directed and constrained-random stimulus for ct_mov."""

import copy
import random

from mov_model import ADD, CNTR, CR, IMM, NOP, R, REG, SPC, SR, M32, sreg


OPS = (NOP, REG, IMM, ADD, CNTR)
CR_NAMES = ("vadd_sign", "f2f_mask", "f2i_mask", "fp_mask", "mcd_en",
            "pack_sign", "rnd", "scd_en", "srs_sign", "sat", "ups_sign",
            "unpack_sign")
CR_WIDTHS = (1, 5, 5, 5, 1, 1, 4, 1, 1, 2, 1, 1)
SR_NAMES = ("carry", "compr_uf", "f2f", "f2i", "fp", "ms0", "srs_of",
            "ss0_ok", "ss0_last", "sparse_of", "ups_of")
SR_WIDTHS = (1, 1, 5, 5, 5, 1, 1, 1, 1, 1, 1)


def _cr(value=0):
    names = ("vadd_sign", "f2f_mask", "f2i_mask", "fp_mask", "mcd_en",
             "pack_sign", "rnd", "scd_en", "srs_sign", "sat", "ups_sign",
             "unpack_sign")
    return {name: (value + index) & (0x3 if name in ("rnd", "sat") else
                                     0x1f if "mask" in name else 1)
            for index, name in enumerate(names)}


def _sr(value=0):
    names = ("carry", "compr_uf", "f2f", "f2i", "fp", "ms0", "srs_of",
             "ss0_last", "ss0_ok", "sparse_of", "ups_of")
    result = {name: 1 for name in names}
    result["f2f"] = (value | 1) & 0x1f
    result["f2i"] = ((value << 1) | 1) & 0x1f
    result["fp"] = ((value << 2) | 1) & 0x1f
    result["ss0_last"] = value & 1
    result["ss0_ok"] = (value >> 1) & 1
    return result


def _field_pattern(names, widths, index, only):
    result = {}
    for item, width in zip(names, widths):
        result[item] = 0
    if only:
        result[names[index]] = (1 << widths[index]) - 1
    else:
        for item, width in zip(names, widths):
            result[item] = (1 << width) - 1
        result[names[index]] = 0
    return result


def _random_cr(rng):
    return {name: rng.getrandbits(width)
            for name, width in zip(CR_NAMES, CR_WIDTHS)}


def _random_sr(rng):
    return {name: rng.getrandbits(width)
            for name, width in zip(SR_NAMES, SR_WIDTHS)}


def _random_sreg(rng, valid_only=False):
    """Return a source or destination register, including invalid values."""
    if valid_only:
        cls = rng.randrange(10)
        if cls < 7:
            width = 32 if cls == R else 4 if cls == 6 else 8
            return sreg(cls, rng.randrange(width))
        if cls == CR:
            return sreg(cls, rng.randrange(12))
        if cls == SR:
            return sreg(cls, rng.randrange(10))
        if cls == SPC:
            return sreg(cls, rng.choice((0, 2, 4, 6, 8, 10, 12)))
        return sreg(R, rng.randrange(32))
    cls = rng.randrange(16)
    if cls == CR:
        return sreg(cls, rng.randrange(16))
    if cls == SR:
        return sreg(cls, rng.randrange(16))
    if cls == SPC:
        return sreg(cls, rng.randrange(16))
    return sreg(cls, rng.randrange(32))


def _valid_source(rng):
    return _random_sreg(rng, valid_only=True)


def _valid_destination(rng):
    return _random_sreg(rng, valid_only=True)


def _valid_mova_dst(rng):
    cls = rng.choice((R, 1, 2, 3, 4, 5, SPC))
    if cls == SPC:
        return sreg(cls, 10)
    return sreg(cls, rng.randrange(32 if cls == R else 8))


def _valid_cntr_dst(rng):
    return sreg(R, 2 * rng.randrange(16))


def _invalid_sreg(rng):
    cls = rng.choice((10, 11, 12, 13, 14, 15, SPC))
    if cls == SPC:
        return sreg(cls, rng.choice((1, 3, 5, 7, 9, 11, 13, 15)))
    return sreg(cls, rng.randrange(32))


def _pipe(step=1, iss=0, seq=0):
    return {"step": step, "iss": iss, "seq": seq & 15}


def _ctl(op=NOP, dst=None, src=None, dly=0, imm=0):
    return {"op": op, "dst": sreg(R, 0) if dst is None else dict(dst),
            "src": sreg(R, 0) if src is None else dict(src),
            "dly": dly, "imm": imm & M32}


def _mova(valid=0, dst=None, imm=0):
    return {"valid": valid, "dst": sreg(R, 0) if dst is None else dict(dst),
            "imm": imm}


def _swr(we=0, dst=None, data=0, stg=0):
    return {"we": we, "dst": sreg(R, 0) if dst is None else dict(dst),
            "data": data & M32, "stg": stg}


def _beat(rst_n=1, step=1, iss=0, ctl=None, mova=None, src=0,
          cr=None, sr=None, ls=0, le=0, lc=0, core=0, cntr=0, vx=None,
          seq=0, label="directed"):
    return {"rst_n": rst_n, "pipe_i": _pipe(step, iss, seq),
            "ctl_i": _ctl() if ctl is None else ctl,
            "mova_i": _mova() if mova is None else mova,
            "src_i": src & M32,
            "cr_i": _cr(0) if cr is None else cr,
            "sr_i": _sr(0) if sr is None else sr,
            "zol_i": {"ls": ls & M32, "le": le & M32, "lc": lc & M32},
            "core_id_i": core & M32, "cntr_i": cntr & ((1 << 64) - 1),
            "vx_i": [_swr() for _ in range(2)] if vx is None else vx,
            "label": label}


def _reset(trace, counter, label="directed"):
    trace.append(_beat(rst_n=0, step=1, cntr=counter[0], label=label))
    counter[0] = (counter[0] + 1) & ((1 << 64) - 1)


def _append(trace, counter, **kwargs):
    if "cntr" not in kwargs:
        kwargs["cntr"] = counter[0]
    trace.append(_beat(**kwargs))
    counter[0] = (counter[0] + 1) & ((1 << 64) - 1)


def _issue(trace, counter, ctl, src=0, mova=None, **kwargs):
    _append(trace, counter, step=1, iss=1, ctl=ctl, src=src, mova=mova, **kwargs)


def _drain(trace, counter, beats=1, **kwargs):
    for _ in range(beats):
        _append(trace, counter, step=1, **kwargs)


def _source_directed(trace, counter):
    for cls, indices in ((R, range(7)), (1, range(1)), (2, range(1)),
                         (3, range(1)), (4, range(1)), (5, range(1)),
                         (6, range(1)), (CR, range(12)), (SR, range(10)),
                         (SPC, range(0, 13, 2))):
        for index in indices:
            src = sreg(cls, index)
            value = 0xA5000000 | ((index + 1) * 0x10203)
            _issue(trace, counter, _ctl(REG, sreg(R, index), src),
                   src=value, cr=_cr(index + 1), sr=_sr(index + 1),
                   ls=0x11110000 + index, le=0x22220000 + index,
                   lc=0x33330000 + index, core=0x44440000 + index)
            _append(trace, counter, src=value + 1, cr=_cr(index + 1),
                    sr=_sr(index + 1), ls=0x11110000 + index,
                    le=0x22220000 + index, lc=0x33330000 + index,
                    core=0x44440000 + index)
            _issue(trace, counter, _ctl(ADD, sreg(R, index), src,
                                        imm=0x01010001), src=value)
            _append(trace, counter, src=value + 1, cr=_cr(index + 1),
                    sr=_sr(index + 1), ls=0x11110000 + index,
                    le=0x22220000 + index, lc=0x33330000 + index,
                    core=0x44440000 + index)

    for index, name in enumerate(CR_NAMES):
        for only in (True, False):
            cr = _field_pattern(CR_NAMES, CR_WIDTHS, index, only)
            _issue(trace, counter, _ctl(REG, sreg(R, 20), sreg(CR, index)),
                   cr=cr)
            _append(trace, counter, cr=cr)
    sr_sources = ((0, "carry"), (1, "compr_uf"), (2, "f2f"),
                  (3, "f2i"), (4, "fp"), (5, "ms0"), (6, "srs_of"),
                  (8, "sparse_of"), (9, "ups_of"))
    for source_index, name in sr_sources:
        pattern_index = SR_NAMES.index(name)
        sr = _field_pattern(SR_NAMES, SR_WIDTHS, pattern_index, True)
        _issue(trace, counter, _ctl(REG, sreg(R, 21), sreg(SR, source_index)),
               sr=sr)
        _append(trace, counter, sr=sr)
        sr = _field_pattern(SR_NAMES, SR_WIDTHS, pattern_index, False)
        _issue(trace, counter, _ctl(REG, sreg(R, 21), sreg(SR, source_index)),
               sr=sr)
        _append(trace, counter, sr=sr)

    for last, success in ((0, 1), (1, 0), (1, 1)):
        sr = _sr(1)
        sr["ss0_last"] = last
        sr["ss0_ok"] = success
        _issue(trace, counter, _ctl(REG, sreg(R, 22), sreg(SR, 7)),
               src=0x55, sr=sr)
        _append(trace, counter, sr=sr)

    for cls, index in ((R, 3), (CR, 1), (SR, 2)):
        _issue(trace, counter, _ctl(REG, sreg(R, 20), sreg(cls, index)), src=1)
        _append(trace, counter, src=0xabcdef01)


def _destination_directed(trace, counter):
    classes = ((R, 0), (1, 0), (2, 0), (3, 0), (4, 0),
               (5, 0), (6, 0), (SPC, 10), (CR, 0), (SR, 0))
    for cls, index in classes:
        dst = sreg(cls, index)
        _reset(trace, counter)
        _issue(trace, counter, _ctl(REG, dst, sreg(R, 3), 0),
               src=0xA5A50001)
        _drain(trace, counter, 8, label="directed")
        _reset(trace, counter)
        _issue(trace, counter, _ctl(REG, dst, sreg(R, 3), 6),
               src=0x5A5A0001)
        _drain(trace, counter, 8, label="directed")
        _reset(trace, counter)
        _issue(trace, counter, _ctl(IMM, dst, imm=0xC3C30003),
               src=0x3C3C0003)
        _drain(trace, counter, 8, label="directed")
        _reset(trace, counter)
        _issue(trace, counter, _ctl(ADD, dst, sreg(R, 4), imm=0x01010001),
               src=0xA0A00001)
        _drain(trace, counter, 8, label="directed")

    for index in range(16):
        _reset(trace, counter)
        _issue(trace, counter, _ctl(CNTR, sreg(R, 2 * index)),
               cntr=0xA500000000000001 + index)
        _drain(trace, counter, 8, label="directed")

    for dst in (sreg(cls, 0) for cls in range(6)):
        _reset(trace, counter)
        _issue(trace, counter, _ctl(NOP),
               mova=_mova(1, dst, -513))
        _drain(trace, counter, 8, label="directed")
    _reset(trace, counter)
    _issue(trace, counter, _ctl(NOP), mova=_mova(1, sreg(SPC, 10), 513))
    _drain(trace, counter, 8, label="directed")


def _value_directed(trace, counter):
    for value in (0, M32, 1 << 31, (1 << 31) - 1):
        _issue(trace, counter, _ctl(IMM, sreg(R, 1), imm=value),
               src=0xA5A5A5A5)
        _append(trace, counter, src=value ^ 0x55)
    _issue(trace, counter, _ctl(IMM, sreg(R, 5), dly=3, imm=0x1234), src=0x2345)
    _append(trace, counter, src=0x2345)
    for bits in (8, 16, 24, 32):
        source = (1 << bits) - 1
        _issue(trace, counter, _ctl(ADD, sreg(R, 2), imm=1), src=source)
        _append(trace, counter, src=source)
    for dst, value in ((16, (1 << 32) - 2), (30, (1 << 64) - 2)):
        _issue(trace, counter, _ctl(CNTR, sreg(R, dst)), cntr=value)
        _append(trace, counter, cntr=value + 1)
    for delay in range(7):
        _reset(trace, counter)
        _issue(trace, counter, _ctl(REG, sreg(R, 6), sreg(R, 2), delay,
                                    0x12345678), src=0x11111111)
        _append(trace, counter, src=0x22222222,
                cntr=0x0000000200000001)
        _drain(trace, counter, delay + 2, label="directed")
    for dst in (16, 30):
        _reset(trace, counter)
        _issue(trace, counter, _ctl(CNTR, sreg(R, dst)),
               cntr=0x0000000100000002)
        _append(trace, counter, cntr=0x0000000200000001)
        _drain(trace, counter, 2, label="directed")
    _reset(trace, counter)
    _issue(trace, counter, _ctl(REG, sreg(R, 7), sreg(R, 3), 6),
           src=0x13579bdf)
    _append(trace, counter, src=0x2468ace0)
    _drain(trace, counter, 7, label="directed")


def _unused_fields_directed(trace, counter):
    """Exercise every ignored control field with arbitrary values."""
    bad_src = sreg(12, 31)
    bad_dst = sreg(13, 29)
    for op in (NOP, IMM, ADD, CNTR):
        for delay in range(8):
            _reset(trace, counter)
            dst = sreg(R, 16 if op == CNTR else 6)
            src = (_valid_source(random.Random(0x100 + op))
                   if op == ADD else bad_src)
            ctl = _ctl(op, dst, src, delay, 0xA5A5_5A5A)
            _issue(trace, counter, ctl, src=0x12345678,
                   mova=_mova(0, bad_dst, 0x5AA))
            _drain(trace, counter, 8, label="directed")

    for op in (NOP, REG, CNTR):
        for bit in range(32):
            _reset(trace, counter)
            if op == REG:
                ctl = _ctl(op, sreg(R, 6), sreg(R, 4), 0, 1 << bit)
            elif op == CNTR:
                ctl = _ctl(op, sreg(R, 16), bad_src, 0, 1 << bit)
            else:
                ctl = _ctl(op, bad_dst, bad_src, 0, 1 << bit)
            _issue(trace, counter, ctl, src=0x13579BDF)
            _drain(trace, counter, 8, label="directed")

    for source in (sreg(R, 31), sreg(CR, 15), sreg(12, 3)):
        _reset(trace, counter)
        _issue(trace, counter, _ctl(NOP, bad_dst, source, 0, 0xA5A5))
        _drain(trace, counter, 8, label="directed")
        _reset(trace, counter)
        _issue(trace, counter, _ctl(IMM, sreg(R, 6), source, 0, 0xA5A5))
        _drain(trace, counter, 8, label="directed")
        _reset(trace, counter)
        _issue(trace, counter, _ctl(CNTR, sreg(R, 16), source, 0, 0xA5A5))
        _drain(trace, counter, 8, label="directed")
    for dst in (sreg(12, 3), sreg(CR, 15), sreg(SR, 15)):
        _reset(trace, counter)
        _issue(trace, counter, _ctl(NOP, dst, bad_src, 0, 0x5A5A))
        _drain(trace, counter, 8, label="directed")
    for dst in (sreg(R, 31), sreg(CR, 15), sreg(12, 3)):
        _reset(trace, counter)
        _append(trace, counter, step=1, iss=0,
                mova=_mova(0, dst, 0x111), label="directed")
        _drain(trace, counter, 2, label="directed")
    for stg in range(16):
        _reset(trace, counter)
        _append(trace, counter, step=1, iss=0,
                vx=[_swr(0, bad_dst, 0x1111, stg),
                    _swr(0, bad_src, 0x2222, stg)], label="directed")
        _drain(trace, counter, 2, label="directed")
    for dst in (sreg(R, 31), sreg(CR, 15)):
        _reset(trace, counter)
        _append(trace, counter, step=1, iss=0,
                vx=[_swr(0, dst, 0x3333, 0),
                    _swr(0, dst, 0x4444, 0)], label="directed")
        _drain(trace, counter, 2, label="directed")
    for op in range(8):
        _reset(trace, counter)
        _append(trace, counter, step=1, iss=0,
                ctl=_ctl(op, bad_dst, bad_src, op, 1 << (op + 3)),
                label="directed")
        _drain(trace, counter, 2, label="directed")

    _reset(trace, counter)
    _issue(trace, counter, _ctl(REG, sreg(R, 6), sreg(R, 4), 0,
                                0xDEAD_BEEF), src=0x89ABCDEF)
    _drain(trace, counter, 8, label="directed")

    _reset(trace, counter)
    for _ in range(8):
        _append(trace, counter, step=1, iss=0,
                ctl=_ctl(7, bad_dst, bad_src, 7, 0xFACE_CAFE),
                mova=_mova(0, bad_dst, 0x321),
                vx=[_swr(0, bad_dst, 0xDEAD_BEEF, 13),
                    _swr(0, bad_src, 0xCAFE_BABE, 11)],
                label="directed")


def _pair_schedule(trace, counter, stages, stall=False, same_dst=False):
    target = max(stages) + 1
    for time in range(target + 1):
        ctl = None
        iss = 0
        for stage in stages:
            if time == target - stage:
                dst = 8 if same_dst else 8 + stage
                ctl = _ctl(REG, sreg(R, dst), sreg(R, stage), stage - 1)
                iss = 1
                break
        _append(trace, counter, step=0 if time == target and stall else 1,
                iss=iss, ctl=ctl, src=0x1000 + time, label="directed")


def _vx_schedule(trace, counter, losing=False, against=None, pair=False,
                 same_dst=False, op=REG):
    against = [] if against is None else list(against)
    stages = [2] + against
    if losing:
        stages = [1] + stages
    target = max(stages) + 1
    for time in range(target + 1):
        ctl = None
        iss = 0
        for stage in stages:
            if time == target - stage:
                if stage == 2:
                    ctl = _ctl(NOP)
                else:
                    dst = 26 if same_dst else 8 + stage
                    ctl = _ctl(op, sreg(R, dst), sreg(R, stage),
                               stage - 1 if op == REG else 0,
                               0x1357)
                    if op == CNTR:
                        ctl = _ctl(op, sreg(R, 16), sreg(R, stage), 0, 0)
                iss = 1
                break
        vx = None
        if time == target:
            vx_dst = 26 if same_dst else 26
            vx = [_swr(1, sreg(R, vx_dst), 0xface0001, 2)]
            if pair:
                pair_dst = vx_dst if same_dst else 28
                vx.append(_swr(1, sreg(R, pair_dst), 0xface0002, 2))
            else:
                vx.append(_swr())
        _append(trace, counter, step=1, iss=iss, ctl=ctl, vx=vx,
                label="directed")


def _reset_dly6(trace, counter, stage, stall):
    for time in range(stage):
        ctl = _ctl(REG, sreg(R, 12 + stage), sreg(R, 1), 6) if time == 0 else None
        _append(trace, counter, step=1, iss=1 if ctl else 0, ctl=ctl,
                src=0x10101010)
    _append(trace, counter, rst_n=0, step=0 if stall else 1, label="directed")
    _drain(trace, counter, 7, label="directed")


def _reset_case(trace, counter, kind, stall):
    _reset(trace, counter)
    if kind == "mova":
        _issue(trace, counter, _ctl(NOP), mova=_mova(1, sreg(R, 6), -512))
    elif kind == "imm":
        _issue(trace, counter, _ctl(IMM, sreg(R, 6), imm=0x2468), src=0x1357)
    else:
        _issue(trace, counter, _ctl(REG, sreg(R, 6), sreg(R, 7),
                                    0 if kind == "dly0" else 3), src=0x1357)
    _append(trace, counter, rst_n=0, step=0 if stall else 1)
    _drain(trace, counter, 7, label="directed")


def _enforce_operand_hold(trace):
    for index in range(1, len(trace)):
        previous = trace[index - 1]
        current = trace[index]
        if (previous["rst_n"] and current["rst_n"] and
                not previous["pipe_i"]["step"]):
            for name in ("src_i", "cr_i", "sr_i", "zol_i"):
                current[name] = copy.deepcopy(previous[name])
    return trace


def directed():
    trace = []
    counter = [0]
    _reset(trace, counter)
    _append(trace, counter, step=0, iss=0, src=0x11111111,
            cr=_cr(3), sr=_sr(5), ls=0x1010, le=0x2020, lc=0x3030)
    _append(trace, counter, step=1, iss=0, src=0x11111111,
            cr=_cr(3), sr=_sr(5), ls=0x1010, le=0x2020, lc=0x3030)
    _append(trace, counter, step=1, iss=0, src=0x22222222,
            cr=_cr(4), sr=_sr(6), ls=0x4040, le=0x5050, lc=0x6060)
    _append(trace, counter, step=0, iss=0, src=0x33333333,
            cr=_cr(7), sr=_sr(8), ls=0x7070, le=0x8080, lc=0x9090)
    _append(trace, counter, step=0, iss=0, src=0x33333333,
            cr=_cr(7), sr=_sr(8), ls=0x7070, le=0x8080, lc=0x9090)
    _append(trace, counter, step=0, iss=0, src=0x33333333,
            cr=_cr(7), sr=_sr(8), ls=0x7070, le=0x8080, lc=0x9090)
    _append(trace, counter, step=1, iss=0, src=0x33333333,
            cr=_cr(7), sr=_sr(8), ls=0x7070, le=0x8080, lc=0x9090)
    _append(trace, counter, step=1, iss=0, src=0x44444444,
            cr=_cr(9), sr=_sr(10), ls=0xa0a0, le=0xb0b0, lc=0xc0c0)
    _append(trace, counter, step=0, iss=0, ctl=_ctl(IMM, imm=0x1234),
            mova=_mova(1, sreg(R, 2), -1024), src=0xfeed)
    _append(trace, counter, step=1, iss=0, ctl=_ctl(IMM, imm=0x4321),
            mova=_mova(1, sreg(R, 3), 1023), src=0xbeef)
    _source_directed(trace, counter)
    _destination_directed(trace, counter)
    _value_directed(trace, counter)
    _unused_fields_directed(trace, counter)
    for delay in range(7):
        _issue(trace, counter, _ctl(REG, sreg(R, 3 + delay), sreg(R, 4), delay),
               src=0x50000000 + delay)
        _drain(trace, counter, delay + 1, src=0x60000000 + delay)
    _issue(trace, counter, _ctl(IMM, sreg(R, 1), imm=1), src=1)
    _append(trace, counter, step=0, vx=[_swr(), _swr()])
    for stages in ((1, 2), (1, 3), (1, 4), (1, 5), (1, 6), (1, 7),
                   (2, 3), (2, 4), (2, 5), (2, 6), (2, 7), (3, 4),
                   (3, 5), (3, 6), (3, 7), (4, 5), (4, 6), (4, 7),
                   (5, 6), (5, 7), (6, 7)):
        _reset(trace, counter)
        _pair_schedule(trace, counter, stages)
        _drain(trace, counter, 7, label="directed")
    for stages in ((1, 2), (1, 3), (1, 4), (1, 5), (1, 6), (1, 7),
                   (2, 3), (2, 4), (2, 5), (2, 6), (2, 7), (3, 4),
                   (3, 5), (3, 6), (3, 7), (4, 5), (4, 6), (4, 7),
                   (5, 6), (5, 7), (6, 7)):
        _reset(trace, counter)
        _pair_schedule(trace, counter, stages, same_dst=True)
        _drain(trace, counter, 7, label="directed")
    _reset(trace, counter)
    _pair_schedule(trace, counter, (1, 2, 3), stall=False)
    _reset(trace, counter)
    _pair_schedule(trace, counter, (1, 2), stall=True)
    _reset(trace, counter)
    _pair_schedule(trace, counter, (1, 2, 3, 4, 5, 6, 7), stall=True)
    _drain(trace, counter, 7, label="directed")
    for _ in range(7):
        _reset(trace, counter)
        _pair_schedule(trace, counter, (1, 2, 3, 4, 5, 6, 7), stall=True)
        _drain(trace, counter, 7, label="directed")
    _reset(trace, counter)
    _vx_schedule(trace, counter, pair=False)
    _drain(trace, counter, 7, label="directed")
    _reset(trace, counter)
    _vx_schedule(trace, counter, pair=True)
    _drain(trace, counter, 7, label="directed")
    _reset(trace, counter)
    _vx_schedule(trace, counter, losing=True, pair=False)
    _drain(trace, counter, 7, label="directed")
    _reset(trace, counter)
    _vx_schedule(trace, counter, losing=True, pair=True)
    _drain(trace, counter, 7, label="directed")
    for op in (IMM, ADD, CNTR):
        _reset(trace, counter)
        _vx_schedule(trace, counter, losing=True, pair=True, op=op)
        _drain(trace, counter, 7, label="directed")
    for stage in range(3, 8):
        _reset(trace, counter)
        _vx_schedule(trace, counter, against=(stage,))
        _drain(trace, counter, 7, label="directed")
        _reset(trace, counter)
        _vx_schedule(trace, counter, against=(stage,), same_dst=True)
        _drain(trace, counter, 7, label="directed")
    for op in (REG, IMM, ADD, CNTR):
        _reset(trace, counter)
        ctl = _ctl(op, sreg(R, 26), sreg(R, 3), 0, 5)
        _issue(trace, counter, ctl, src=0x42424242)
        _append(trace, counter)
        _append(trace, counter, vx=[_swr(1, sreg(R, 26), 0xface0001, 2),
                                   _swr(1, sreg(R, 27), 0xface0002, 2)])
        _drain(trace, counter, 7, label="directed")
    for delay in range(7):
        _reset(trace, counter)
        _issue(trace, counter, _ctl(REG, sreg(R, 4), sreg(R, 5), delay),
               src=0x55555555, mova=_mova(1, sreg(R, 5), 1))
        _drain(trace, counter, 8, label="directed")
    _reset(trace, counter)
    for op in OPS:
        imm = -1024 if op == NOP else 1023
        dst = sreg(R, 2) if op == CNTR else sreg(R, 1)
        _issue(trace, counter, _ctl(op, dst, sreg(R, 2), 0, 1),
               src=0x12345678, mova=_mova(1, sreg(R, 2), imm))
        _append(trace, counter, src=0x23456789)
    for cls in range(6):
        _reset(trace, counter)
        _issue(trace, counter, _ctl(NOP), mova=_mova(1, sreg(cls, 0), 1023))
        _append(trace, counter)
    _reset(trace, counter)
    _issue(trace, counter, _ctl(NOP), mova=_mova(1, sreg(SPC, 10), 1023))
    _append(trace, counter)
    _reset(trace, counter)
    _issue(trace, counter, _ctl(NOP), mova=_mova(1, sreg(R, 2), -1024))
    _append(trace, counter, rst_n=0)
    for delay in range(7):
        _reset(trace, counter)
        _append(trace, counter, step=1, iss=0,
                ctl=_ctl(REG, sreg(R, 5), sreg(R, 4), delay, 0x2468),
                mova=_mova(1, sreg(R, 5), 1))
        _drain(trace, counter, 7, label="directed")
    for stage in range(1, 8):
        _reset_dly6(trace, counter, stage, False)
        _reset_dly6(trace, counter, stage, True)
    for kind in ("mova", "imm", "dly0", "dly3"):
        _reset_case(trace, counter, kind, False)
        _reset_case(trace, counter, kind, True)
    _reset(trace, counter)
    start = (1 << 32) - 2
    _issue(trace, counter, _ctl(CNTR, sreg(R, 16)), cntr=start)
    _append(trace, counter, step=0, cntr=(1 << 32) - 1)
    _append(trace, counter, step=0, cntr=(1 << 32) + 1)
    _append(trace, counter, step=1, cntr=(1 << 32) + 2)
    for no_e1 in (False, True):
        for stalls in (1, 2):
            _reset(trace, counter)
            delays = range(6, 0, -1) if no_e1 else range(6, -1, -1)
            for delay in delays:
                _issue(trace, counter,
                       _ctl(REG, sreg(R, 8 + delay), sreg(R, 2), delay),
                       src=0x10000000 + delay)
            if no_e1:
                _append(trace, counter, step=1, iss=0, ctl=_ctl(NOP))
            for _ in range(stalls):
                _append(trace, counter, step=0, iss=0)
            _append(trace, counter, step=1, iss=0)
            _drain(trace, counter, 8, label="directed")
    _reset(trace, counter)
    _append(trace, counter, rst_n=0, label="directed")
    _drain(trace, counter, 7, label="directed")
    _reset(trace, counter)
    return _enforce_operand_hold(trace)


def random_trace(seed, cycles=5000):
    rng = random.Random(seed)
    trace = []
    counter = [0]
    _reset(trace, counter, label=f"random_{seed}")
    stages = [None] * 8
    wide_left = 0
    for index in range(cycles - 1):
        phase = index % 600
        dense = phase < 200
        sparse = 200 <= phase < 400
        if wide_left:
            rst_n = 1
        else:
            rst_n = 0 if index % 700 == 0 or rng.randrange(500) == 0 else 1
        if not wide_left and index % 700 == 100:
            wide_left = 4
            rst_n = 1

        step = 1 if dense else 0 if sparse else rng.randrange(2)
        iss = bool(step and rng.random() < (0.95 if dense else 0.5))
        op = rng.randrange(5)
        if op == REG:
            dst = _valid_destination(rng)
            src_reg = _valid_source(rng)
            dly = rng.randrange(7)
        elif op == ADD:
            dst = _valid_destination(rng)
            src_reg = _valid_source(rng)
            dly = rng.randrange(8)
        elif op == CNTR:
            dst = _valid_cntr_dst(rng)
            src_reg = _random_sreg(rng)
            dly = rng.randrange(8)
        elif op == IMM:
            dst = _valid_destination(rng)
            src_reg = _random_sreg(rng)
            dly = rng.randrange(8)
        else:
            dst = _random_sreg(rng)
            src_reg = _random_sreg(rng)
            dly = rng.randrange(8)
        if dense and op in (REG, IMM, ADD):
            dst = sreg(R, rng.randrange(4, 8))
        ctl = _ctl(op, dst, src_reg, dly, rng.getrandbits(32))

        wait_phase = 900 <= (index % 1200) < 1200
        if wait_phase:
            step = 0 if rng.random() < 0.35 else 1
            iss = bool(step and rng.random() < 0.98)
            op = REG if rng.random() < 0.8 else rng.choice((IMM, ADD))
            dst = sreg(R, rng.randrange(4, 8))
            if op == REG:
                src_reg = _valid_source(rng)
                dly = rng.randrange(4, 7)
            elif op == ADD:
                src_reg = _valid_source(rng)
                dly = rng.randrange(4, 7)
            else:
                src_reg = _random_sreg(rng)
                dly = rng.randrange(4, 7)
            ctl = _ctl(op, dst, src_reg, dly, rng.getrandbits(32))

        if wide_left == 4:
            op = CNTR
            dst = sreg(R, 16)
            src_reg = _random_sreg(rng)
            ctl = _ctl(op, dst, src_reg, 0, rng.getrandbits(32))
            step = 1
            iss = 1
            cntr = (1 << 32) - 2
        elif wide_left == 3:
            step = 0
            iss = 0
            cntr = (1 << 32) - 1
        elif wide_left == 2:
            step = 0
            iss = 0
            cntr = (1 << 32) + 1
        elif wide_left == 1:
            step = 1
            iss = 0
            cntr = (1 << 32) + 2
        else:
            cntr = rng.getrandbits(64)

        if not iss:
            ctl = _ctl(rng.randrange(8), _random_sreg(rng),
                       _random_sreg(rng), rng.randrange(8),
                       rng.getrandbits(32))

        if rng.randrange(2):
            mova = _mova(0, _random_sreg(rng), rng.randrange(-1024, 1024))
        else:
            mova = _mova(1, _valid_mova_dst(rng),
                         rng.randrange(-1024, 1024))

        if not rst_n:
            vx = [_swr(rng.randrange(2), _random_sreg(rng),
                       rng.getrandbits(32), rng.randrange(16)),
                  _swr(rng.randrange(2), _random_sreg(rng),
                       rng.getrandbits(32), rng.randrange(16))]
        else:
            e2 = stages[2]
            can_vx = e2 is not None and not (
                e2["op"] == REG and e2["dly"] == 1)
            vx_we = int(can_vx and rng.random() < 0.5)
            vx_limit = (4, 8) if dense else (0, 32)
            vx0_dst = (sreg(R, rng.randrange(*vx_limit)) if vx_we else
                       _random_sreg(rng))
            vx1_dst = (sreg(R, rng.randrange(*vx_limit)) if vx_we else
                       _random_sreg(rng))
            vx0_stg = 2 if vx_we else rng.randrange(16)
            vx1_stg = 2 if vx_we else rng.randrange(16)
            vx1_we = rng.randrange(2) if vx_we else 0
            vx = [_swr(vx_we, vx0_dst, rng.getrandbits(32), vx0_stg),
                  _swr(vx1_we, vx1_dst, rng.getrandbits(32), vx1_stg)]

        cr = _random_cr(rng)
        sr = _random_sr(rng)
        _append(trace, counter, rst_n=rst_n, step=step, iss=iss, ctl=ctl,
                mova=mova, vx=vx, src=rng.getrandbits(32), cr=cr, sr=sr,
                ls=rng.getrandbits(32), le=rng.getrandbits(32),
                lc=rng.getrandbits(32), core=rng.getrandbits(32), cntr=cntr,
                label=f"random_{seed}")
        if not rst_n:
            stages = [None] * 8
        elif step:
            new = dict(ctl) if iss else None
            stages = [None, new] + stages[1:7]
        if wide_left:
            wide_left -= 1
    return _enforce_operand_hold(trace)

def illegal_trace():
    trace = []
    counter = [0]
    cases = ("empty", "stage", "dst", "pair", "slot", "opnd")
    for case in cases:
        _reset(trace, counter, label="violation")
        if case == "empty":
            bad_vx = [_swr(1, sreg(R, 2), 1, 2), _swr()]
        else:
            _issue(trace, counter, _ctl(NOP), label="violation")
            _append(trace, counter, label="violation")
            if case == "stage":
                bad_vx = [_swr(1, sreg(R, 2), 1, 3), _swr()]
            elif case == "dst":
                bad_vx = [_swr(1, sreg(CR, 2), 1, 2), _swr()]
            elif case == "pair":
                bad_vx = [_swr(), _swr(1, sreg(R, 2), 1, 2)]
            elif case == "opnd":
                _append(trace, counter, step=0, src=0x11111111,
                        cr=_cr(1), sr=_sr(2), ls=1, le=2, lc=3,
                        label="violation")
                _append(trace, counter, step=1, src=0x22222222,
                        cr=_cr(4), sr=_sr(5), ls=4, le=5, lc=6,
                        label="violation")
                _drain(trace, counter, 5, label="violation")
                continue
            else:
                _reset(trace, counter, label="violation")
                _issue(trace, counter, _ctl(REG, sreg(R, 4), sreg(R, 5), 1),
                       label="violation")
                _append(trace, counter, label="violation")
                bad_vx = [_swr(1, sreg(R, 2), 1, 2), _swr()]
        _append(trace, counter, vx=bad_vx, label="violation")
        _drain(trace, counter, 5, label="violation")
    _reset(trace, counter, label="violation")
    return trace
