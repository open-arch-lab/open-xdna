"""Generate finite port histories for SBY. Expectations are explicit checkpoints.

No DUT hierarchy, reference-model prediction, or simulator is used here.
A beat describes inputs at t and, optionally, required grants at t+1. An
answer describes ack/data *at t*. Config transactions include the ack beat.
"""

from dataclasses import dataclass, replace

HI, LO = 0x1F120, 0x1F128


def value(n=0):
    return 0x1F000 + 16 * n


def window(n=0, d=0, acq=False):
    return 0x40000 + (n << 10) + (acq << 9) + ((d & 127) << 2)


def request(p, n=0, d=0, acq=False, tag=0):
    fields = (1 << 17) | n << 13 | acq << 11 | (d & 127) << 4 | tag
    return fields << (18 * p)


def group(*ports, n=0, d=0, acq=False):
    return sum(request(p, n, d, acq) for p in ports)


@dataclass(frozen=True)
class Beat:
    req: int = 0
    cfg: tuple = ()  # (address,) for reads, (address, data) for writes
    grant: int | None = None
    answer: int | None = None
    err: int | None = None
    reset: bool = False


def txn(addr, data=None, *, result=0, req=0, grant=None, after=0, err=None):
    cfg = (addr,) if data is None else (addr, data)
    return [Beat(req, cfg, grant), Beat(after, cfg, answer=result, err=err)]


def cases():
    tests = {}

    def add(label, beats):
        assert label not in tests and 0 < len(beats) <= 21, label
        tests[label] = [Beat(reset=True), *beats, Beat()]

    # Single-port grants, no hidden assumptions about tag or lane ordering.
    for p in range(8):
        for acq in (False, True):
            add(f"LOCK_GNT_{'acq' if acq else 'rel'}_{p}",
                [Beat(request(p, 15, 0, acq, 13), grant=1 << p)])
    for n in range(16):
        add(f"LOCK_REG_WR_{n}", txn(value(n), 0xABCD003E) + txn(value(n), result=62))
    for acq in (False, True):
        for n in (0, 15):
            add(f"LOCK_ENV_OP_{acq}_{n}", [Beat(request(3, n, 0, acq), grant=8)])
    add("LOCK_ENV_HOLD_change", [
        Beat(request(2, d=1)), Beat(), Beat(request(2, d=2)), Beat(request(2, d=2)),
        Beat(request(2, d=3), reset=True), Beat(request(2, d=4), grant=4)])
    a = request(2, d=1, tag=12)
    for hold in (1, 2, 9):
        add(f"LOCK_ONCE_hold_{hold}", [Beat(a, grant=4)] + [Beat(a, grant=0)] * (hold + 1)
            + txn(value(), result=1))
    add("LOCK_TAG_same_reissue", [Beat(a, grant=4), Beat(), Beat(a, grant=4)]
        + txn(value(), result=2))

    # Boundary sums, modulo result, sticky state and negative acquires.
    for via in ("port", "window"):
        for n, before, delta in [(0, 0, -64), (15, 62, -63), (0, 1, -1),
                                 (15, 63, 0), (15, 63, 1), (0, 63, 63)]:
            total = before + delta
            op = ([Beat(request(1, n, delta), grant=2)] if via == "port"
                  else txn(window(n, delta), result=1))
            add(f"LOCK_OP_RESULT_{via}_{total}".replace("-", "neg"),
                txn(value(n), before) + op + txn(value(n), result=total % 64)
                + txn(HI, result=(total > 63) << n) + txn(LO, result=(total < 0) << n))
        for d in (-63, -1, 63):
            op = ([Beat(request(4, 15, d, True), grant=16)] if via == "port"
                  else txn(window(15, d, True), result=1))
            add(f"LOCK_OP_RESULT_{via}_acq_{d}".replace("-", "neg"),
                txn(value(15), 63) + op + txn(value(15), result=63 + min(d, 0))
                + txn(HI) + txn(LO))
    for v in (0, 63):
        add(f"LOCK_ACQ_NEG64_{v}", txn(value(), v)
            + [Beat(request(1, d=-64, acq=True), grant=0)] * 17
            + txn(window(d=-64, acq=True)))
    add("LOCK_ERR_underflow_15", [Beat(request(1, 15, -1)), Beat(err=1)])
    add("LOCK_REG_WR_sticky", [Beat(request(0, d=-1)), Beat(request(1, d=1))]
        + txn(value(), 0xFFFFFFFE) + txn(HI, result=1) + txn(LO, result=1)
        + txn(value(), result=62))
    add("LOCK_REG_RD_races", txn(value(), req=request(2, d=-1))
        + txn(HI, req=request(2, d=1)) + txn(LO, result=1, req=request(2, d=-1))
        + txn(value(), result=63) + txn(HI, result=1))
    add("LOCK_REG_RD_new_low", txn(LO, req=request(1, d=-1)) + txn(LO, result=1))

    # Two observable contenders distinguish a retained pointer from zero and
    # from the successor of the new winner. Start at first=3 on lock 15.
    before = [Beat(request(2, 15), grant=4), Beat()]
    after = Beat(group(0, 3, 6, n=15), grant=8)
    for acq in (False, True):
        add(f"LOCK_UPDATE_keep_value_{acq}", before +
            [Beat(request(4, 15, acq=acq), grant=16), Beat(),
             Beat(group(0, 3, 6, n=15), grant=64)])
    add("LOCK_UPDATE_win_ok", before + txn(window(15), result=1)
        + [replace(after, grant=1)])
    add("LOCK_UPDATE_win_fail", before + txn(window(15, 1, True)) + [after])
    add("LOCK_UPDATE_win_write", before + txn(window(15), 1) + [after])
    add("LOCK_UPDATE_direct", before + txn(value(15), 2) + [after])
    contenders = group(*range(8), n=15)
    win = (window(15),)
    add("LOCK_ONE_OP_two", [Beat(request(1, 15), win, 2), Beat(cfg=win),
                            Beat(cfg=win, answer=1)])
    add("LOCK_ONE_OP_three", [Beat(group(0, 1, 2), grant=1)])
    for start in range(9):
        setup = [Beat(request(start - 1, 15)), Beat()] if start else []
        add(f"LOCK_RR_first_{start}", setup +
            [Beat(contenders, win, 1 << i) for i in range(start, 8)]
            + [Beat(contenders, win, 0), Beat(contenders, win, answer=1)])
    add("LOCK_RR_wrap", before + [Beat(group(0, 1, n=15), grant=1)])
    separate = sum(request(p, p) for p in range(8))
    add("LOCK_GNT_EXCL_withdraw", [Beat(separate, grant=255), Beat()])
    add("LOCK_PARALLEL_store", txn(value(15), 1, req=separate, grant=255))
    add("LOCK_WR_PRIO_one", txn(value(), 5, req=request(0, d=1), grant=0)
        + txn(value(), result=5))
    wait = request(0, d=-1, acq=True)
    add("LOCK_WR_PRIO_enable", [Beat(wait)] +
        txn(value(), 1, req=wait, after=wait, grant=0) + txn(value()))
    add("LOCK_WR_PRIO_disable", txn(value(), 0, req=group(0, 1, acq=True) | request(2),
                                     after=group(0, 1, acq=True), grant=0)
        + [Beat(group(0, 1, acq=True), grant=2)])
    add("LOCK_WR_PRIO_false", txn(value(), 1, req=group(0, 1, acq=True) | request(2),
                                   after=group(0, 1, acq=True), grant=0)
        + [Beat(group(0, 1, acq=True), grant=0)])
    add("LOCK_CANCEL_wait", [Beat(wait, grant=0), Beat(grant=0)]
        + txn(value(), 1) + txn(value(), result=1))
    add("LOCK_CANCEL_after", [Beat(request(4), grant=16), Beat()])
    add("LOCK_PEND_phases", [Beat(wait), Beat(wait | request(1, d=1)),
        Beat(wait, grant=1), Beat(wait), Beat(wait), Beat(), Beat()])
    waiting = group(*range(7), d=-1, acq=True)
    add("LOCK_ACQ_NO_BLOCK_release", [Beat(waiting | request(7, d=1), grant=128),
        Beat(waiting | request(7, d=1), grant=1), Beat()])
    add("LOCK_ACQ_NO_BLOCK_window", [
        Beat(request(1, d=1), (window(0, -1, True),), 2),
        Beat(cfg=(window(0, -1, True),), answer=0)]
        + txn(value(), result=1))
    add("LOCK_ACQ_NO_BLOCK_held", txn(value(), 1) + [
        Beat(wait, grant=1), Beat(wait | request(1, d=1), grant=2), Beat(wait, grant=0)]
        + txn(value(), req=wait, after=wait, result=1))
    add("LOCK_WIN_RD_retry", txn(window(0, -1, True), req=request(1, d=1))
        + txn(window(0, -1, True), result=1) + txn(value()))
    held = (window(0, 0, True),)
    add("LOCK_WIN_RD_recheck", [Beat(request(0, d=1), held, 1),
        Beat(cfg=held), Beat(cfg=held, answer=0)] + txn(value(), result=1))
    add("LOCK_WIN_WR_idle", txn(window(0, 1), 1) + txn(value()))
    add("LOCK_WIN_WR_busy", txn(window(0, 1), 1, req=request(1, d=2), grant=2)
        + txn(value(), result=2))

    # Read both status registers after each W1C variant. Locks 0 and 1
    # simultaneously start with both bits set, and value zero.
    both = [Beat(group(0, d=-1) | request(1, 1, -1)),
            Beat(request(2, d=1) | request(3, 1, 1))]
    for addr, name in [(HI, "hi"), (LO, "lo")]:
        for mask in (0, 1, 3):
            add(f"LOCK_W1C_{name}_mask_{mask}", both + txn(addr, mask)
                + txn(HI, result=3 ^ (mask if addr == HI else 0))
                + txn(LO, result=3 ^ (mask if addr == LO else 0)))
        # Generate events on the cleared bit, a different unmasked bit, and
        # the opposite register. No stale set bit can hide any event.
        prep = [Beat(request(0, d=-1) | request(1, 1, -1) | request(2, 2, -1))]
        for other in (False, True):
            burst = request(3, d=1) | request(4, 1, 1) | request(5, 3, -1)
            if addr == LO:
                burst = request(3, d=-1) | request(4, 1, -1) | request(5, 2, 1)
            if not other:
                burst &= (1 << (5 * 18)) - 1
            init = prep + txn(LO, 7) + txn(LO)
            if addr == LO:
                init += txn(value(), 0) + txn(value(1), 0)
            add(f"LOCK_W1C_{name}_race_{other}", init + txn(addr, 1, req=burst)
                + txn(HI, result=3 if addr == HI else (4 if other else 0))
                + txn(LO, result=3 if addr == LO else (8 if other else 0)))
    add("LOCK_ERR_clear", both + txn(LO, 3, err=1) + txn(LO) + txn(HI, result=3)
        + txn(HI, 3, err=0) + txn(LO) + txn(HI))
    add("LOCK_W1C_old_and_new", both + txn(value(), 63) +
        txn(HI, 1, req=request(5, d=1)) + txn(HI, result=3) + txn(LO, result=3))

    holes = [value(n) + i for n in range(16) for i in (4, 8, 12)]
    holes += list(range(0x1F100, 0x1F120, 4)) + [0x1F124, 0x1F12C]
    for addr in holes:
        add(f"LOCK_RAZ_WI_{addr:x}", txn(value(), 5) + txn(addr, 0xFFFFFFFF)
            + txn(addr) + txn(value(), result=5))
    add("CFG_ENV_ADDR_endpoints", txn(0x1F000) + txn(0x1F12C)
        + txn(0x40000, result=1) + txn(0x43FFC))
    add("CFG_ONCE_same", txn(window(d=1), result=1) * 2
        + [Beat()] * 3 + txn(value(), result=2))
    add("CFG_ONCE_reset", txn(window(d=1), result=1)
        + [Beat(cfg=(window(d=1),), reset=True)] + txn(window(d=1), result=1))
    add("CFG_RDATA_write", txn(value(), 3) + txn(value(), result=3))

    # Tight bounds. Move first past 0. Contestants 1..7, window, 0 win
    # successively. Write at most every other cycle, never on an ack.
    seed = [Beat(request(0, 15)), Beat()]
    for writes in (0, 1, 8):
        seq = []
        for i in range(1, 9):
            if writes >= i:
                wr = (value(15), i)
                seq += [Beat(contenders, wr, 0),
                        Beat(contenders, wr, 1 << (i % 8), answer=0)]
            elif i < 8:
                seq += [Beat(contenders, win, 1 << i)]
            else:
                seq += [Beat(contenders, win, 0), Beat(contenders, win, 1, answer=1)]
        for reset in (False, True):
            add(f"LOCK_REL_BOUND_{len(seq) - 1}_reset_{reset}", seed + seq + [Beat(reset=reset)])
    # Reach the tight no-write deadline on each of the other port projections.
    for p in range(1, 8):
        seq = [Beat(request(p, 15), grant=1 << p), Beat()]
        seq += [Beat(contenders, win, 1 << i) for i in range(p + 1, 8)]
        seq += [Beat(contenders, win, 0), Beat(contenders, win, 1, answer=1)]
        seq += [Beat(contenders, grant=1 << i) for i in range(1, p + 1)]
        add(f"LOCK_REL_BOUND_due_{p}", seq)
    add("LOCK_WIN_BOUND_max", [Beat(contenders, win, 1 << i) for i in range(8)]
        + [Beat(contenders, win, 0), Beat(cfg=win, answer=1)])
    add("LOCK_RST_busy", [Beat(request(5), (HI,), reset=True), Beat()])
    add("LOCK_RST_FIRST_held", [Beat(request(0, d=1), grant=1),
        Beat(request(0, d=1), (value(),), reset=True)]
        + txn(value(), req=request(0, d=1), grant=1) + txn(value(), result=1))
    add("LOCK_RST_MID_ack_reset", [Beat(cfg=(HI,)), Beat(answer=0, reset=True)])
    add("LOCK_RST_MID_drop", [Beat(request(3), grant=8), Beat(reset=True)])
    add("LOCK_RST_MID_reg", txn(value(), 42)
        + [Beat(cfg=(value(),)), Beat(answer=42, reset=True)])
    add("LOCK_RST_MID_failed", [Beat(cfg=(window(0, -1, True),)), Beat(answer=0, reset=True)])
    add("LOCK_RST_MID_simultaneous", [
        Beat(request(2, 1, -1), (window(),), 4), Beat(answer=1, err=1, reset=True)])
    add("LOCK_RST_MID_abort", [Beat(), Beat(request(1), (window(),), 2),
        Beat(reset=True), Beat(), Beat()])
    add("LOCK_RST_MID_restart", [Beat(request(1), (window(),), 2),
        Beat(cfg=(window(),), reset=True)] + txn(window(), result=1))
    add("LOCK_RST_MID_illegal_in_reset", [Beat(request(3), (1, 2), reset=True),
                                           Beat(request(3, d=1), grant=8)])
    return tests


def violations():
    return {
        "LOCK_ENV_OP": [Beat(reset=True), Beat(request(1) | (2 << (18 + 11)))],
        "LOCK_ENV_HOLD": [Beat(reset=True), Beat(request(0)), Beat(request(0, tag=1))],
        "CFG_ENV_ADDR": [Beat(reset=True), Beat(cfg=(0x1F001,))],
        "CFG_ENV_HOLD": [Beat(reset=True), Beat(cfg=(HI,)), Beat(cfg=(HI, 1))],
    }


def encode(beat):
    # Pack ROM fields in the order used by the SV concatenation below.
    fields = [(not beat.reset, 1), (beat.req, 144), (bool(beat.cfg), 1),
              (len(beat.cfg) == 2, 1), (beat.cfg[0] if beat.cfg else 0, 20),
              (beat.cfg[1] if len(beat.cfg) == 2 else 0, 32),
              (beat.grant is not None, 1), (beat.grant or 0, 8),
              (beat.answer is not None, 1), (beat.answer or 0, 32),
              (beat.err is not None, 1), (beat.err or 0, 1)]
    word = 0
    for x, width in fields:
        assert 0 <= x < (1 << width)
        word = (word << width) | x
    return f"243'h{word:x}"


def generate(tests, *, cover=False, check=True):
    """Emit a symbolic choice of complete histories, with explicit temporal covers."""
    assert 0 < len(tests) <= 256
    width = max(1, (len(tests) - 1).bit_length())
    yield f"""module histories import oxd_pkg::*; (input logic clk, input logic [55:0] seed);
    logic [{width - 1}:0] choice;
    logic [31:0] tags;
    logic [15:0] upper;
    logic [4:0] tick = 0;
    logic [242:0] word;
    logic rst_n, cfg_req_i, cfg_we_i, cfg_ack_o, lk_err_o;
    logic [19:0] cfg_addr_i;
    logic [31:0] cfg_wdata_i, cfg_rdata_o;
    logic [7:0] lk_gnt_o, lk_pend_o;
    oxd_lock_req_t [7:0] lk_req_i;
    logic check_gnt, check_ack, check_err, err;
    logic [7:0] gnt;
    logic [31:0] data;
    logic [8:0] due = 0;
    logic good = 1;
    ct_lock dut (.*);
    always_comb begin
        case (tick)"""
    for t in range(max(map(len, tests.values()))):
        rows = {}
        for i, seq in enumerate(tests.values()):
            if t < len(seq) and seq[t] != Beat():
                rows.setdefault(seq[t], []).append(str(i))
        if not rows:
            continue
        yield f"            {t}: case (choice)"
        for beat, indices in rows.items():
            yield f"                {', '.join(indices)}: word = {encode(beat)};"
        yield f"                default: word = {encode(Beat())};"
        yield "            endcase"
    yield f"""            default: word = {encode(Beat())};
        endcase
        {{rst_n, lk_req_i, cfg_req_i, cfg_we_i, cfg_addr_i, cfg_wdata_i,
          check_gnt, gnt, check_ack, data, check_err, err}} = word;
        if (tick == 0) rst_n = 0;
        for (int p = 0; p < 8; p++) lk_req_i[p].tag ^= tags[4*p+:4];
        cfg_wdata_i[31:16] ^= upper;
    end
    wire checkpoint = (!due[8] || lk_gnt_o == due[7:0]) &&
        (!check_ack || (cfg_ack_o && cfg_rdata_o == data)) &&
        (!check_err || lk_err_o == err);
    always @(posedge clk) begin
        if (tick == 0) begin
            choice <= seed[{width - 1}:0] < {len(tests)} ? seed[{width - 1}:0] : 0;
            tags <= seed[39:8];
            upper <= seed[55:40];
        end
        tick <= tick + 1'b1;
        due <= {{check_gnt, gnt}};
        good <= good && checkpoint;"""
    if check:
        yield "        expected_ports: assert (checkpoint);"
    if cover:
        for i, (name, seq) in enumerate(tests.items()):
            yield f"        hit_{name}: cover (choice == {i} && tick == {len(seq)} && good && checkpoint);"
    yield "    end\nendmodule"

