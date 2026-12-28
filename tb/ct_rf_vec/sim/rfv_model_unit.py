"""Focused unit checks for ct_rf_vec cycle-model packing and arbitration."""

from rfv_model import (RfVecModel, pack_pipe, pack_rd, pack_sel, pack_vmov,
                       pack_wr, unpack_rd)
from rfv_stimulus import rd_all, sel


def _beat(writes=None, step=1):
    return {
        "rst_n": 1,
        "pipe_i": pack_pipe(step, 0, 0),
        "rd_i": rd_all(0),
        "vmov_i": pack_vmov({}),
        "wr_i": list(writes or [0] * 9),
    }


def _rd(selector, **overrides):
    fields = {
        "rs": selector, "rs_en": 1,
        "ru": sel(2, 0, 1), "ru_en": 0,
        "rq": 0, "mva": selector, "mvb": selector,
        "mva_byp": 0, "mvb_byp": 0,
        "vca": sel(2, 0, 1), "vcb": sel(2, 0, 1), "vcq": 0,
        "ac1": sel(2, 0, 1), "ac2": sel(2, 0, 1),
    }
    fields.update(overrides)
    return pack_rd(fields)


def test_read_packing():
    model = RfVecModel()
    model.defined = True
    model.x[0][0] = 0x11
    model.x[0][1] = 0x22
    model.x_known[0] = [True, True]
    value, known = model._read(sel(0, 0, 3), 512)
    assert value == (0x22 << 256) | 0x11
    assert known == (1 << 512) - 1
    value, known = model._read(sel(0, 0, 1), 1024)
    assert value == 0x11 and known & ((1 << 256) - 1) == (1 << 256) - 1
    model.x[1] = [0x13, 0x14]
    model.x_known[1] = [True, True]
    value, known = model._read(sel(0, 0, 15), 1024)
    assert value == (0x14 << 768) | (0x13 << 512) | (0x22 << 256) | 0x11
    assert known & ((1 << 1024) - 1) == (1 << 1024) - 1

    model.cm[1][0] = 0x31
    model.cm[1][2] = 0x33
    model.cm_known[1][0] = True
    model.cm_known[1][2] = True
    value, known = model._read(sel(2, 1, 5), 1024)
    assert value == (0x33 << 256) | 0x31
    assert known & ((1 << 512) - 1) == (1 << 512) - 1
    model.cm[1][1] = 0x32
    model.cm[1][3] = 0x34
    model.cm_known[1][1] = True
    model.cm_known[1][3] = True
    value, known = model._read(sel(2, 1, 15), 1024)
    assert value == (0x34 << 768) | (0x33 << 512) | (0x32 << 256) | 0x31
    assert known == (1 << 1024) - 1

    model.q[2] = 0x44
    model.q_known[2] = True
    value, known = model._read(sel(1, 2, 1), 128)
    assert value == 0x44 and known == (1 << 128) - 1


def test_group_is_whole_write():
    model = RfVecModel()
    old = pack_wr({"we": 1, "stg": 7, "sel": sel(0, 2, 1), "data": 0x77})
    new = pack_wr({"we": 1, "stg": 2, "sel": sel(0, 2, 2), "data": 0x22})
    values = _beat([old, 0, new] + [0] * 6)
    accepted, dropped, undefined, _ = model._resolve(values)
    assert dropped
    assert not undefined
    assert {item["port"] for item in accepted} == {2}


def test_cross_keeps_nonoverlap_and_bypass_is_slice_local():
    model = RfVecModel()
    model.defined = True
    model.x[0] = [0xA0, 0xB0]
    model.x_known[0] = [True, True]
    older = pack_wr({"we": 1, "byp": 1, "stg": 7,
                     "sel": sel(0, 0, 3), "data": (0xB1 << 256) | 0xA1})
    younger = pack_wr({"we": 1, "byp": 0, "stg": 2,
                       "sel": sel(0, 0, 1), "data": 0xA2})
    writes = [0] * 9
    writes[3], writes[2] = older, younger
    values = _beat(writes, step=0)
    accepted, dropped, undefined, _ = model._resolve(values)
    assert dropped
    assert not undefined
    kept = {(item["port"], target[:3]) for item in accepted for target in item["items"]}
    assert (2, ("x", 0, 0)) in kept
    assert (3, ("x", 0, 1)) in kept

    model.stages[0] = {"rd": {
        "rs": sel(0, 0, 3), "rs_en": 1,
        "mva": sel(0, 0, 3), "mvb": sel(0, 0, 3),
        "mva_byp": 1, "mvb_byp": 0,
        "vca": sel(2, 0, 1), "vcb": sel(2, 0, 1), "vcq": 0,
        "ac1": sel(2, 0, 1), "ac2": sel(2, 0, 1),
        "ru": sel(2, 0, 1), "ru_en": 0, "rq": 0},
        "vmov": {"valid": 0}, "vmov_read": None}
    expected, _ = model._read(sel(0, 0, 3), 1024,
                              {("x", 0, 1): 0xB1})
    got, _ = model.comb(values)["op_mva_o"]
    assert got == expected
    ordinary, _ = model._read(sel(0, 0, 3), 1024)
    assert model.comb(values)["op_rs_o"][0] == ordinary
    held, _ = model.comb(values)["op_mva_o"]
    assert held == got

    model.step(_beat(writes, step=1))
    model.stages[0] = {"rd": model.stages[1]["rd"],
                       "vmov": {"valid": 0}, "vmov_read": None}
    post = model.comb(_beat(step=0))["op_mva_o"][0]
    assert post == ((0xB1 << 256) | 0xA2)


def test_vmov_candidate_is_independent_of_regular_reads():
    model = RfVecModel()
    model.defined = True
    model.stages[1] = {
        "vmov": {"valid": 1, "byp_src": 0, "byp_dst": 1,
                 "src": sel(0, 0, 1), "dst": sel(0, 4, 1)},
        "vmov_read": (0x55, (1 << 256) - 1),
    }
    candidates = model._candidates(_beat())
    assert len(candidates) == 1
    assert candidates[0]["kind"] == "vmov"
    assert candidates[0]["wr"]["data"] == 0x55
    model.stages[1]["vmov"]["valid"] = 0
    assert not model._candidates(_beat())


def test_same_stage_overlap_is_unknown_and_has_no_bypass():
    model = RfVecModel()
    model.defined = True
    model.x[0][0] = 0xA0
    model.x_known[0][0] = True
    left = pack_wr({"we": 1, "byp": 1, "stg": 7,
                    "sel": sel(0, 0, 1), "data": 0x11})
    right = pack_wr({"we": 1, "byp": 1, "stg": 7,
                     "sel": sel(0, 0, 1), "data": 0x22})
    writes = [left, right] + [0] * 7
    values = _beat(writes)
    model.stages[0] = {"rd": unpack_rd(_rd(sel(0, 0, 1), mva_byp=1)),
                       "vmov": {"valid": 0}, "vmov_read": None}
    output = model.comb(values)
    assert output["wb_conflict_o"] is None
    assert output["op_mva_o"][1] & ((1 << 256) - 1) == 0
    model.step(values)
    assert not model.x_known[0][0]
    # A later ordinary write restores the definition of the conflicted slice.
    repair = pack_wr({"we": 1, "byp": 0, "stg": 7,
                      "sel": sel(0, 0, 1), "data": 0x33})
    model.step(_beat([repair] + [0] * 8))
    assert model.x_known[0][0]


def test_cm_and_q_writes_do_not_bypass():
    model = RfVecModel()
    model.defined = True
    model.cm[0][0] = 0xC0
    model.cm_known[0][0] = True
    model.q[0] = 0xD0
    model.q_known[0] = True
    cm_write = pack_wr({"we": 1, "byp": 1, "stg": 7,
                        "sel": sel(2, 0, 1), "data": 0xC1})
    q_write = pack_wr({"we": 1, "byp": 1, "stg": 7,
                       "sel": sel(1, 0, 1), "data": 0xD1})
    for write, selector, old in ((cm_write, sel(2, 0, 1), 0xC0),
                                 (q_write, sel(1, 0, 1), 0xD0)):
        model.stages[0] = {"rd": unpack_rd(_rd(selector, mva_byp=1)),
                           "vmov": {"valid": 0}, "vmov_read": None}
        output = model.comb(_beat([write] + [0] * 8))
        assert output["op_mva_o"][0] == old


def test_odd_x_alias_is_a_physical_overlap():
    model = RfVecModel()
    odd = pack_wr({"we": 1, "stg": 7, "sel": sel(0, 1, 1), "data": 0x31})
    wide_high = pack_wr({"we": 1, "stg": 7,
                         "sel": sel(0, 0, 4), "data": 0x42})
    writes = [odd, 0, 0, wide_high] + [0] * 5
    accepted, dropped, undefined, unknown = model._resolve(_beat(writes))
    assert not accepted
    assert not dropped
    assert undefined
    assert ("x", 1, 0) in unknown


def run():
    test_read_packing()
    test_group_is_whole_write()
    test_cross_keeps_nonoverlap_and_bypass_is_slice_local()
    test_vmov_candidate_is_independent_of_regular_reads()
    test_same_stage_overlap_is_unknown_and_has_no_bypass()
    test_cm_and_q_writes_do_not_bypass()
    test_odd_x_alias_is_a_physical_overlap()
    print("rfv_model_unit: 7 tests passed")


if __name__ == "__main__":
    run()
