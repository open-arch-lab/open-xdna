"""Negative semantic checks for the three RFV corner cases.

These checks construct only legal pin-level records and assert the behaviour
that a model which accepts an invalid shortcut would get wrong.
"""

from rfv_model import (RfVecModel, pack_pipe, pack_rd, pack_sel, pack_vmov,
                       pack_wr, unpack_rd)
from rfv_stimulus import rd_all, sel


def beat(writes=None, rd=None):
    return {
        "rst_n": 1,
        "pipe_i": pack_pipe(1, 0, 0),
        "rd_i": rd if rd is not None else rd_all(0),
        "vmov_i": pack_vmov({}),
        "wr_i": list(writes or [0] * 9),
    }


def test_same_stage_unknown():
    model = RfVecModel()
    model.defined = True
    selector = sel(0, 0, 1)
    writes = [
        pack_wr({"we": 1, "byp": 1, "stg": 7, "sel": selector,
                 "data": 0x11}),
        pack_wr({"we": 1, "byp": 1, "stg": 7, "sel": selector,
                 "data": 0x22}),
    ] + [0] * 7
    rd_fields = unpack_rd(rd_all(0))
    rd_fields.update({"mva": selector, "mvb": selector,
                      "mva_byp": 1, "mvb_byp": 1})
    rd = pack_rd(rd_fields)
    model.stages[0] = {"rd": unpack_rd(rd), "vmov": {"valid": 0},
                       "vmov_read": None}
    output = model.comb(beat(writes, rd))
    assert output["wb_conflict_o"] is None
    assert output["op_mva_o"][1] & ((1 << 256) - 1) == 0


def test_cm_q_bypass_blocked():
    model = RfVecModel()
    model.defined = True
    model.cm[0][0] = 0xC0
    model.cm_known[0][0] = True
    model.q[0] = 0xD0
    model.q_known[0] = True
    for file_id, old, new in ((2, 0xC0, 0xC1), (1, 0xD0, 0xD1)):
        selector = sel(file_id, 0, 1)
        write = pack_wr({"we": 1, "byp": 1, "stg": 7, "sel": selector,
                         "data": new})
        rd_fields = unpack_rd(rd_all(0))
        rd_fields.update({"mva": selector, "mvb": selector,
                          "mva_byp": 1, "mvb_byp": 1})
        model.stages[0] = {"rd": rd_fields, "vmov": {"valid": 0},
                           "vmov_read": None}
        assert model.comb(beat([write] + [0] * 8))["op_mva_o"][0] == old


def test_odd_x_physical_alias():
    model = RfVecModel()
    odd = pack_wr({"we": 1, "stg": 7, "sel": sel(0, 1, 1),
                   "data": 0x31})
    pair_high = pack_wr({"we": 1, "stg": 7, "sel": sel(0, 0, 4),
                         "data": 0x42})
    accepted, dropped, undefined, unknown = model._resolve(
        beat([odd, 0, 0, pair_high] + [0] * 5))
    assert not accepted and not dropped and undefined
    assert ("x", 1, 0) in unknown


def run():
    test_same_stage_unknown()
    test_cm_q_bypass_blocked()
    test_odd_x_physical_alias()
    print("rfv_negative_unit: 3 corner cases passed")


if __name__ == "__main__":
    run()
