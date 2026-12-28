"""Independent cycle checks for E3 accumulator reads and pipeline holds."""

from rfv_model import RfVecModel, pack_pipe, pack_rd, pack_sel, pack_wr, unpack_rd
from rfv_stimulus import rd_all


def _rd(ac1, ac2):
    fields = unpack_rd(rd_all(0))
    fields.update({"rs_en": 0, "ru_en": 0, "ac1": ac1, "ac2": ac2})
    return pack_rd(fields)


def _beat(rd, step=1, issue=0, rst_n=1, writes=None, seq=0):
    return {
        "rst_n": rst_n,
        "pipe_i": pack_pipe(step, issue, seq),
        "rd_i": rd,
        "vmov_i": 0,
        "wr_i": list(writes or [0] * 9),
    }


def _cycle(model, values):
    output = model.comb(values)
    model.step(values)
    return output


def _known_cm(model):
    for index in range(9):
        for slc in range(4):
            model.cm[index][slc] = (index << 12) | slc
            model.cm_known[index][slc] = True


def test_e3_history_and_stall():
    model = RfVecModel()
    _known_cm(model)
    rd_one = _rd(pack_sel(2, 0, 1), pack_sel(2, 0, 1))
    rd_two = _rd(pack_sel(2, 1, 3), pack_sel(2, 1, 3))
    rd_four = _rd(pack_sel(2, 1, 15), pack_sel(2, 0, 3))
    reset = _beat(rd_one, rst_n=0)
    assert _cycle(model, reset)["op_ac2_o"] is None

    # Consecutive issue followed by an empty advancing package.
    _cycle(model, _beat(rd_one, issue=1, seq=0))
    _cycle(model, _beat(rd_two, issue=1, seq=1))
    empty_out = _cycle(model, _beat(rd_four, seq=2))
    assert empty_out["op_ac1_o"] is None and empty_out["op_ac2_o"] is None

    # E3 now holds the first package.  A one-cycle and a two-cycle stall keep
    # the same E3 address, data and defined mask while a write is held.
    held_write = [0] * 9
    held_write[7] = pack_wr({"we": 1, "byp": 0, "stg": 3,
                             "sel": pack_sel(2, 0, 1), "data": 0xDEAD})
    before = model.cm[0][0]
    stall_one = _cycle(model, _beat(rd_four, step=0, writes=held_write))
    stall_two = _cycle(model, _beat(rd_four, step=0, writes=held_write))
    assert stall_one["op_ac2_o"] == stall_two["op_ac2_o"]
    assert model.cm[0][0] == before

    # Release the stall and issue a package that reads one and four slices.
    release = _cycle(model, _beat(rd_four, issue=1, writes=held_write, seq=2))
    assert release["op_ac2_o"] == stall_two["op_ac2_o"]
    _cycle(model, _beat(rd_four, seq=4))
    empty_e2 = _cycle(model, _beat(rd_four, seq=5))
    assert empty_e2["op_ac2_o"] is None
    e3 = _beat(rd_four, issue=1, seq=3)
    e3_out = _cycle(model, e3)
    expected_ac1 = sum(((1 << 12) | slc) << (256 * slc)
                       for slc in range(4))
    expected_ac2 = (1 << 256) | 0xDEAD
    assert e3_out["op_ac1_o"][0] == expected_ac1
    assert e3_out["op_ac2_o"][0] == expected_ac2
    assert e3_out["op_ac1_o"][1] == (1 << 1024) - 1
    assert e3_out["op_ac2_o"][1] == (1 << 1024) - 1

    # Reset while the just-issued package is in flight.  The pipeline clears,
    # while the accumulator state itself remains intact.
    _cycle(model, _beat(rd_one, rst_n=0, seq=7))
    clean = _cycle(model, _beat(rd_one, seq=8))
    assert clean["op_ac1_o"] is None and clean["op_ac2_o"] is None
    assert model.cm[0][0] == 0xDEAD


def run():
    test_e3_history_and_stall()
    print("rfv_timing_unit: E3 continuous/empty/stall/reset checks passed")


if __name__ == "__main__":
    run()
