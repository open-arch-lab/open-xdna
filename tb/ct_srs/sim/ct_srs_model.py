"""Cycle model for ct_srs. The ISA model performs the vector arithmetic."""

from typing import NamedTuple

import golden


ROUNDING = (0, 1, 2, 3, 8, 9, 10, 11, 12, 13)


def defined(inputs):
    """Section 7 leaves both outputs of this operation undefined for reserved controls."""
    return inputs["sat_i"] != 2 and inputs["rnd_i"] in ROUNDING


class Result(NamedTuple):
    data: int | None
    overflow: int | None


UNKNOWN = Result(None, None)


class Model:
    def __init__(self, ports):
        self.source_mask = (1 << ports.params["SRC_W"]) - 1
        # No reset. Each stage is unknown until an operation reaches it.
        self.e2 = self.e3 = self.e4 = UNKNOWN

    def comb(self, inputs):
        """SRS_OUT exposes two different operations, even on a stalled cycle."""
        return {"of_o": self.e3.overflow, "res_o": self.e4.data}

    def step(self, inputs):
        """SRS_STEP advances all stages together at the end of an enabled cycle."""
        if not inputs["en_i"]:
            return

        entering = UNKNOWN
        if defined(inputs):
            # SRS_LANE, SRS_SHIFT, SRS_RANGE, SRS_OF, SRS_SAT.
            # golden.srs takes 1024 bits. Unused high lanes are zero for SRC_W=512.
            entering = Result(*golden.srs(
                inputs["mode_i"], inputs["sign_i"], inputs["sat_i"], inputs["rnd_i"],
                inputs["sh_i"], inputs["src_i"] & self.source_mask,
            ))
        self.e2, self.e3, self.e4 = entering, self.e2, self.e3
