"""Counterexamples for observability, edge selection and legal input history."""

import random

from rfv_coverage import directed_points, record_statistics
from rfv_model import (MASK256, RfVecModel, is_legal_selector, pack_sel,
                       unpack_pipe, unpack_sel, unpack_wr)
from rfv_stimulus import (CM, Q, X, Traffic, VIOLATIONS, cm_mask_writes, directed,
                          drain_writes, move_ctl,
                          random_trace, read_for, sel, violation_trace, wr)


def replay(trace):
    # Synthetic records test the counter, never used in reported simulation.
    model = RfVecModel()
    records = []
    for v in trace:
        expected = model.comb(v)
        actual = {k: (x[0] if isinstance(x, tuple) else x or 0) for k, x in expected.items()}
        records.append(dict(inputs=v, expected=expected, actual=actual,
                            compared_names=[k for k, x in expected.items() if x is not None]))
        model.step(v)
    return records


def initialized():
    t = Traffic(random.Random(17))
    t.add(issue=False, reset=True)
    t.fill(rd=read_for(sel(X, 4, 1)))
    return t


def check_pack():
    t = initialized()
    target = sel(CM, 4, 5)
    t.add(writes={1: wr(True, False, 7, target, (22 << 256) | 11)}, issue=False)
    t.add(issue=False)
    bin_name = "RFV_RD_PACK.ac2.cm4.5"
    assert not directed_points(replay(t.trace))[bin_name]
    t.add(read_for(target))
    t.fill(2, issue=False)
    assert not directed_points(replay(t.trace))[bin_name]
    t.add(issue=False)
    records = replay(t.trace)
    name = "op_ac2_o"
    assert records[-1]["actual"][name] == (22 << 256) | 11
    assert directed_points(records)[bin_name] == 1
    records[-1]["actual"][name] |= 1 << 800
    assert not directed_points(records)[bin_name]
    records[-1]["actual"][name] ^= 1 << 800
    records[-1]["compared_names"].remove(name)
    assert not directed_points(records)[bin_name]


def check_group_and_cross():
    assert not is_legal_selector(Q, 0, 0)
    assert not is_legal_selector(Q, 0, 3)
    assert RfVecModel()._sel_slices(pack_sel(Q, 0, 3)) == []
    t = initialized()
    low, pair = sel(X, 0, 1), sel(X, 0, 3)
    t.write(pair, (8 << 256) | 9)
    t.add(read_for(low), writes={0: wr(True, False, 7, low, 99),
                                 2: wr(True, False, 2, sel(X, 2, 0), 3)})
    t.add(read_for(pair), writes={0: wr(True, False, 7, sel(X, 0, 0), 4),
                                  2: wr(True, False, 2, sel(X, 2, 1), 5)})
    t.add(read_for(pair), writes={3: wr(True, False, 7, pair, (0xB << 256) | 0xA),
                                  2: wr(True, False, 2, low, 0xC)})
    t.add()
    records = replay(t.trace)
    assert [r["expected"]["wb_conflict_o"] for r in records[-4:]] == [1, 0, 1, 0]
    assert records[-3]["actual"]["op_rs_o"] == 9
    assert records[-1]["actual"]["op_rs_o"] == (0xB << 256) | 0xC
    assert directed_points(records)["RFV_CROSS.partial"] == 1


def check_hold_empty_reset():
    t = initialized()
    x = sel(X, 0, 1)
    t.write(x, 11)
    t.hold(11)
    t.add(read_for(x), label="RFV_RST")
    counts = directed_points(replay(t.trace))
    assert counts["PIPE_EMPTY.eleven"] == counts["RFV_RST.preserved"] == 0
    t.fill(11, issue=False, move=move_ctl(x, sel(X, 1, 1)))
    t.add(read_for(x))
    t.add(issue=False, reset=True)
    t.add(read_for(x))
    assert not directed_points(replay(t.trace))["RFV_RST.preserved"]
    t.add()
    records = replay(t.trace)
    counts = directed_points(records)
    assert counts["PIPE_EMPTY.eleven"] == counts["RFV_RST.preserved"] == 1
    records[-2]["compared_names"].remove("rd_conflict_o")
    assert not directed_points(records)["RFV_RST.preserved"]


def check_bypass_and_rbw():
    t = initialized()
    x = sel(X, 0, 1)
    other = sel(X, 1, 1)
    t.write(x, 10)
    t.add(read_for(other, mva_byp=1))
    t.add(read_for(x, mva_byp=1), writes={0: wr(True, True, 7, x, 20)})
    t.add(read_for(x))
    counts = directed_points(replay(t.trace))
    assert not counts["RFV_BYP.mva"] and not counts["PIPE_RBW.same_packet"]
    t.add(read_for(x, mva_byp=1))
    t.add(read_for(x), writes={0: wr(True, True, 7, x, 30)})
    t.add()
    assert directed_points(replay(t.trace))["RFV_BYP.mva"] == 1
    rd = read_for(x, rs_en=0)
    t.fill(9, rd=rd)
    t.add(rd, writes={0: wr(True, False, 7, x, 40)})
    t.add(rd)
    counts = directed_points(replay(t.trace))
    assert counts["PIPE_RBW.same_packet"] and counts["PIPE_RBW.adjacent"]


def check_violations():
    for case, rule in VIOLATIONS.items():
        m = RfVecModel()
        bad = []
        for v in violation_trace(case):
            expected = m.comb(v)
            if m.poisoned:
                assert all(value is None for value in expected.values())
            elif v["rst_n"] and m.defined:
                errors = m.violations(v)
                if errors:
                    bad.extend(errors)
                    assert expected["rd_conflict_o"] == int(case != "empty_stage")
            m.step(v)
        assert bad == [rule] and not m.poisoned and expected["op_rs_o"][0] == 0x123


def check_write_crosses():
    """Every crossed bin needs a readback and rejects a broken witness."""
    t = Traffic(random.Random(42))
    t.add(issue=False, reset=True)
    drain_writes(t)
    cm_mask_writes(t)
    records = replay(t.trace)
    points = directed_points(records)
    tested = set()

    def reject(name, last, signal):
        assert points[name] == 1, name
        assert not directed_points(records[:last])[name], name
        assert directed_points(records[:last + 1])[name] == 1, name
        # Preserve the raw inputs and expected values but remove this actual
        # comparison. A different reader must not substitute for this one.
        compared = records[last]["compared_names"]
        compared.remove(signal)
        assert not directed_points(records)[name], name
        compared.append(signal)
        tested.add(name)

    for i, v in enumerate(t.trace):
        pipe = unpack_pipe(v["pipe_i"])
        if not pipe["step"]:
            continue
        for port, raw in enumerate(v["wr_i"]):
            w = unpack_wr(raw)
            if not w["we"]:
                continue
            s = unpack_sel(w["sel"])
            if not pipe["iss"]:
                bank = ("x", "q", "cm")[s["file"]]
                wb = "PIPE_WB.drain_" + bank
                ctl = "PIPE_CTL.drain_" + bank
                reject(wb, i + 2, "op_rs_o")
                reject(ctl, i + 3, "op_rs_o")
                assert records[i + 2]["actual"]["op_rs_o"] != records[i]["actual"]["op_rs_o"]
                control = v["vmov_i"]
                v["vmov_i"] = 0
                assert not directed_points(records)[ctl]
                assert directed_points(records)[wb] == 1
                v["vmov_i"] = control
                if bank == "q":
                    name = "PIPE_WB.q_stall_release"
                    reject(name, i + 2, "op_vcq_o")
                    pending = t.trace[i - 2]["wr_i"]
                    pending[0] ^= 1
                    assert not directed_points(records)[name]
                    pending[0] ^= 1
                    records[i - 1]["actual"]["op_rq_o"] ^= 1
                    assert not directed_points(records)[name]
                    records[i - 1]["actual"]["op_rq_o"] ^= 1
                continue
            if s["file"] != CM or s["mask"] not in (4, 5):
                continue
            case = "sparse" if s["mask"] == 5 else "single"
            suffix = f".cm_{case}.p{port}.E{w['stg']}"
            reject("RFV_WR" + suffix, i + 1, "op_rs_o")
            reject("RFV_RD_PACK" + suffix, i + 1, "op_mva_o")
            # Corrupt an untouched physical lane or a high padding bit.
            actual = records[i + 1]["actual"]
            actual["op_rs_o"] ^= 1 << 256
            assert not directed_points(records)["RFV_WR" + suffix]
            actual["op_rs_o"] ^= 1 << 256
            actual["op_mva_o"] ^= 1 << 768
            assert not directed_points(records)["RFV_RD_PACK" + suffix]
            actual["op_mva_o"] ^= 1 << 768
            expected = records[i]["actual"]["op_rs_o"]
            lane = w["data"] >> (256 if s["mask"] == 5 else 0) & MASK256
            expected = (expected & ~(MASK256 << 512)) | (lane << 512)
            if s["mask"] == 5:
                expected = (expected & ~MASK256) | (w["data"] & MASK256)
            assert actual["op_rs_o"] == expected
    assert len(tested) == 39
    print(f"Write crosses: {len(tested)} positive, truncated and missing-read checks passed")


def check_scope():
    a = random_trace(1)
    assert len(a) == 5000 and a == random_trace(1) and a != random_trace(2)
    for trace in (a, directed()):
        stats = record_statistics(replay(trace))
        assert not stats["writes_without_package"]
        assert all(not w["invalid"] for w in stats["write_legality"].values())
        assert all(not r["over_width"] for r in stats["read_width"].values())
    records = replay(directed())
    full = directed_points(records)
    assert full["RFV_WR.cascade_cm4_s2"] == 1
    assert all(full.values())
    for r in records:
        r["inputs"]["label"] = "ignored"
    assert full == directed_points(records)
    print("Counter prefixes:", {n: sum(x > 0 for x in directed_points(records[:n]).values())
                                for n in (10, 100, 500, len(records))})


if __name__ == "__main__":
    check_pack()
    check_group_and_cross()
    check_hold_empty_reset()
    check_bypass_and_rbw()
    check_violations()
    check_write_crosses()
    check_scope()
    print("rfv_coverage_unit: 7 suites passed")
