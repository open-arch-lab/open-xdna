#!/usr/bin/env python3
"""Generate independent Tier1 membership predicates from the ISA manual."""
from itertools import combinations
from math import prod
from pathlib import Path

# Sections 2.2.1, 2.3, 2.4, 2.5.1 and 6.1.2. Map names to raw bit domains.
MS = set(range(0, 128, 2)) | {k * 16 + 13 for k in range(8)}
BMX = {k * 2 + 1 for k in range(18)} | {k * 4 for k in range(12)}
DOMAINS = {
    'MEM': (7, MS | {5}), 'MS': (7, MS), 'MOVA': (7, MS | {21}),
    'W': (5, range(24)), 'AM': (6, range(36)), 'CM': (4, range(9)),
    'BMX': (6, BMX),
}

# Each row is the full MSB-first raw pattern and zero or more (LSB, class)
# predicates. A dash is free unless it belongs to a checked operand.
AG_ALL = dict(idx_dj='------1000010', idx_imm='---------1010',
              post_m='------0100010', post_imm='----------110',
              step2='------1100010', step3='---0--0000010', sp='------------1')
AG_SHORT = dict(idx_dj='------100', idx_imm='------011', post_m='------010',
                post_imm='-------01', step2='------110', step3='---0--000')


def memory(store):
    # Sections 5.1.1, 5.2, 5.3.1, 5.4.1.
    yield 'nop', '0' * 21
    for name, ag in AG_ALL.items():
        yield 'scalar_' + name, ag + '-------' + ('0' if store else '1'), (1, 'MEM')
        yield 'q_' + name, ag + ('--101010' if store else '--000011')
        yield 'w_' + name, ag + '-----111', (3, 'W')
        yield 'am_' + name, ag + '------' + ('01' if store else '10'), (2, 'AM')
        if store:
            yield 'vst128_' + name, ag + '-----011', (3, 'W')
    tail = '01' if store else '10'
    for name, bits in [('m', '------010'), ('2d', '------110'), ('3d', '---0--000')]:
        yield 'padd_' + name, bits + '----11--01' + tail
    yield 'padd_imm', '-------------11--11' + tail


def st():
    yield from memory(True)
    yield 'st_tm', '---1001111000-------0', (1, 'MEM')
    # Sections 8.2.1 and 8.3.1. Both 1x TLAST values are legal.
    yield 'mcd', '0000111110000------10', (2, 'BMX')
    yield 'ms', '---0001111000-------0', (1, 'MS')
    yield 'ms_ph', '---000---0100-----100'
    yield 'ms_cph', '----------100-----000'


def lda():
    yield from memory(False)
    yield 'padda_sp', '-------------11--1010'
    yield 'mova', '-----------00-------1', (1, 'MOVA')
    yield 'lda_tm', '---0000001110-----000'
    yield 'vlda128', '---1000000000-----111', (3, 'W')
    for name, ag in AG_SHORT.items():
        for i, op in enumerate(('s8', 'u8', 's16', 'u16')):
            yield 'lda_' + op + '_' + name, ag + f'{i:02b}00-----111'
        for i, op in enumerate(('s8', 's16')):
            yield 'st_' + op + '_' + name, ag + f'{i}100-----000'
    yield 'ss', '-000000000110-----000'
    yield 'scd', '0000000000000------10', (2, 'BMX')
    yield 'scd_lo', '0000001110000----0100', (4, 'CM')
    yield 'scd_hi', '0000001110000----1100', (4, 'CM')


DOMAINS.update({'CG': (6, set(range(0, 64, 2)) | {1}), 'CR': (4, range(12))})


def alu():
    # Sections 4.1, 4.3.1, 4.4.1, 8.1.1 and 8.4.1.
    yield 'nop', '0' * 20
    binary = 'add sub adc sbc and or xor eq ne ge lt geu ltu lshl ashl mul'
    for op, name in enumerate(binary.split()):
        yield name, '-' * 15 + f'{op:04b}1'
    yield 'addi', '-' * 17 + '110'
    for op, name in enumerate('clb clz s8 s16 u8 u16 eqz nez abs'.split()):
        yield name, '-' * 10 + f'{op:04b}111000'
    yield 'divs', '-' * 15 + '10100'
    yield 'sel_eqz', '-' * 15 + '01100'
    yield 'sel_nez', '-' * 15 + '11100'
    yield 'movx_imm', '-' * 17 + '010', (9, 'CG')
    yield 'movx_cr', '-' * 9 + '00001000000', (11, 'CR')
    yield 'j', '0000000000---0001000'
    yield 'jl', '0000000000---0101000'
    yield 'jnzd', '-------------0011000'
    yield 'ret', '00000000000000110000'
    for op, name in enumerate(('rel', 'acq', 'rel_cond', 'acq_cond')):
        # Register lock ID leaves bit 14 free. The immediate uses all six bits.
        for kind, sel in [('imm', '0'), ('reg', '1')]:
            yield name + '_' + kind, '------' + sel + f'0{op:02b}-----00100'
    yield 'event', '--000000000000100000'
    yield 'done', '00000000000000010000'


# The move slot uses different pointer and half-register encodings from memory.
DST = (set(range(0, 128, 2)) | {16*k+3 for k in range(8)} |
       {32*k+11 for k in range(4)} | {8*k+1 for k in range(12)} |
       {8*k+5 for k in range(10)} | {7, 23, 39, 71, 87, 103})
MOVE_W = {half*16 + (k % 2)*8 + k//2 for half in range(2) for k in range(12)}
DOMAINS.update({
    'DST': (7, DST), 'SRC': (7, DST | {55}),
    'AMWQ_DST': (7, {k*2+1 for k in range(36)} | {k*4 for k in MOVE_W} |
                 {k*32+2 for k in range(4)}),
    'AMWQ_SRC': (9, {k*8+1 for k in range(36)} | {384+k for k in MOVE_W} |
                 {448+k*16 for k in range(4)}),
    'BMX_SRC': (9, {k*16 for k in range(18)} | {384+k for k in range(12)}),
})


def mv():
    # Sections 4.3.1, 4.3.2, 4.5, 6.1.1 and 6.1.2.
    yield 'nopm', '0'*16 + '111000'
    yield 'movi', '-'*16 + '11-100', (15, 'DST')
    yield 'add_nc', '-'*16 + '11--11', (15, 'DST')
    yield 'mov_reg', '-'*14 + '10110010', (15, 'DST'), (8, 'SRC')
    for d in range(6):
        yield f'mov_d{d+1}', f'-----{d>>1:02b}-------{d&1}1110010', (8, 'SRC')
    yield 'mov_cntr', '0000---000000100110010'
    yield 'vmov_w', '-'*16 + '111010', (15, 'AMWQ_DST'), (6, 'AMWQ_SRC')
    yield 'vmov_x', '------0---------110110', (16, 'BMX'), (6, 'BMX_SRC')
    yield 'vmov_cm', '----001----00000110110', (18, 'CM'), (11, 'CM')


def lng():
    # Sections 4.3.1 and 4.4.1. The branch opcode is below a 13-bit pad.
    yield 'nop', '0' * 42
    yield 'movxm', '-' * 39 + '001', (15, 'DST')
    yield 'j', '00000' + '-' * 20 + '0' * 14 + '010'
    yield 'jl', '00000' + '-' * 20 + '0' * 14 + '100'
    yield 'jz', '-' * 25 + '0' * 14 + '110'
    yield 'jnz', '-' * 25 + '1' + '0' * 13 + '110'


SLOTS = {'st': (21, st), 'lda': (21, lda), 'alu': (20, alu),
         'mv': (22, mv), 'lng': (42, lng)}


def validate(slot, width, rows):
    # Enumerate the original satisfying sets independently. Occupancy detects
    # collisions; it never affects membership, masks or operand conditions.
    used = bytearray(1 << width) if width <= 22 else None
    total = 0
    tested = []
    for name, pattern, *operands in rows:
        assert len(pattern) == width and set(pattern) <= set('01-'), (name, pattern)
        mask = int(pattern.replace('0', '1').replace('-', '0'), 2)
        value = int(pattern.replace('-', '0'), 2)
        bound = mask
        fields = []
        for lo, key in operands:
            n, legal = DOMAINS[key]
            bits = (1 << n) - 1
            assert not bound & (bits << lo) and lo+n <= width
            assert all(0 <= k <= bits for k in legal)
            bound |= bits << lo
            fields.append((lo, bits, legal))
        count = (1 << (width-bound.bit_count())) * prod(len(f[2]) for f in fields)
        assert count
        if used is not None:
            free = (1 << width) - 1 - mask
            sub = free
            actual = 0
            while True:
                x = value | sub
                if all((x >> lo & bits) in legal for lo, bits, legal in fields):
                    if used[x]:
                        raise ValueError(f'{slot} {x:#x}: {rows[used[x]-1][0]} vs {name}')
                    used[x] = len(tested) + 1
                    actual += 1
                if not sub:
                    break
                sub = (sub-1) & free
            assert actual == count
        total += count
        tested.append((name, mask, value, operands))
    if used is None:
        # For LNG every pair already contradicts on a common fixed bit.
        # Hence their intersection is empty for ALL free bits and operands.
        for (a, ma, va, _), (b, mb, vb, _) in combinations(tested, 2):
            if not (va ^ vb) & ma & mb:
                raise ValueError(f'{slot} unresolved pair {a} vs {b}')
        print(f'{slot}: all {len(tested)*(len(tested)-1)//2} symbolic pairs disjoint')
    print(f'{slot}: {len(rows)} rows, raw={1<<width}, Tier1={total}, '
          f'rejected={(1<<width)-total}, no overlaps')
    if slot == 'st':
        assert not used[0x1815e9]  # VST, nonexistent AM group 14
    if slot == 'lda':
        assert not used[0x70ac]  # VMOV.HI, nonexistent CM10
    if slot == 'alu':
        assert not used[0x8122a]  # MOVX, not an R or LC
    if slot == 'mv':
        assert used[0x5afbb] and rows[used[0x5afbb]-1][0] == 'add_nc'
    if slot == 'lng':
        x = 0x419e031
        assert [name for name, mask, value, operands in tested
                if x & mask == value and all(
                    (x >> lo) & ((1 << DOMAINS[key][0]) - 1) in DOMAINS[key][1]
                    for lo, key in operands)] == ['movxm']
    return tested


def generate():
    valid = {s: validate(s, w, list(fn())) for s, (w, fn) in SLOTS.items()}
    keys = {k for table in valid.values() for _, _, _, ops in table for _, k in ops}
    lines = ['// Generated by gen_slot_tables.py. No ranking or first-match selection.']
    for key in sorted(keys):
        n, legal = DOMAINS[key]
        bits = sum(1 << v for v in legal)
        lines.append(f"localparam logic [{(1<<n)-1}:0] DEC_REG_{key} = {1<<n}'h{bits:x};")
    for s, table in valid.items():
        w = SLOTS[s][0]
        lines.extend(['', f'function automatic logic [{len(table)-1}:0] dec_{s}_hits(input logic [{w-1}:0] x);'])
        for i, (name, mask, value, ops) in enumerate(table):
            expr = f"((x & {w}'h{mask:x}) == {w}'h{value:x})"
            for lo, key in ops:
                expr += f' && DEC_REG_{key}[x[{lo+DOMAINS[key][0]-1}:{lo}]]'
            lines.append(f'    dec_{s}_hits[{i}] = {expr}; // {name}')
        lines.append('endfunction')
    Path(__file__).with_name('generated_slot_tables.svh').write_text(
        '`ifdef CT_DECODE_REFERENCE\n' + '\n'.join(lines) + '\n`endif\n')


if __name__ == '__main__':
    generate()
