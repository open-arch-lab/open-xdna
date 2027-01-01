"""Combinational reference model for ct_ups."""

import golden


class Model:
    def __init__(self, ports):
        self.source_mask = (1 << ports.params["SRC_W"]) - 1

    def comb(self, inputs):
        # UPS_LANE: the ISA interface always accepts 512 bits. Zero padding
        # the narrower port makes the absent lanes produce zero and no overflow.
        source = inputs["src_i"] & self.source_mask
        # golden.ups selects the lanes (UPS_LANE), extends and shifts each
        # element (UPS_SHIFT), reduces overflow (UPS_OF) and applies UPS_SAT.
        result, overflow = golden.ups(
            inputs["mode_i"], inputs["sign_i"], inputs["sat_i"], inputs["sh_i"], source
        )
        return {"res_o": result, "of_o": overflow}

    def step(self, inputs):
        """There is no state to advance between samples."""
