"""Input checks for the scalar register file."""

from ct_rf_scalar_model import DP, LR, register


# RFS §2.2, indexed by scalar write port.
STAGES = ((1,), (1,), (2,), (1,), (7,), (7,), (7,), tuple(range(1, 8)), (1, 2), (4,), (6,))
AGU_ENABLES = ("p_we", "sp_we", "dc_we", "dch_we")


class Environment:
    def __init__(self, ports):
        self.ports = ports
        self.seq = 0
        self.stages = [None] * 11

    def check(self, inputs, outputs):
        broken = set()
        pipe = inputs["pipe_i"]
        if pipe["iss"]:
            # PIPE_ENV_STEP, PIPE_ISS, PIPE_SEQ. No stall or quiesce input to gate step.
            if not pipe["step"] or pipe["seq"] != self.seq:
                broken.add("PIPE_ENV_STEP")

            # PIPE_ENV_CTL. DEC_IDLE and DEC_RD allow arbitrary unused addresses,
            # including all fields in a NOP. No slot enables or operand sizes are
            # exposed here. Check representability without constraining unused bits.
            for name in ("rd_i", "agrd_i"):
                try:
                    self.ports.pack(self.ports.inputs[name], inputs[name])
                except (ValueError, TypeError, KeyError):
                    broken.add("PIPE_ENV_CTL")

        # RFS_ENV_WR. Each occupied stage belongs to exactly one issued packet.
        # No packet tag accompanies a write, so its stage identifies that packet.
        for j, write in enumerate(inputs["wr_i"]):
            if not write["we"]:
                continue
            stage = write["stg"]
            if stage not in STAGES[j] or self.stages[stage - 1] is None:
                broken.add("RFS_ENV_WR")
            if j == 9 and register(write["dst"]) != LR:
                broken.add("RFS_ENV_WR")
            if j == 10 and (register(write["dst"]) != DP or not self.ports.params.get("TIER2", 1)):
                broken.add("RFS_ENV_WR")

        # PIPE_EMPTY. An AGU write always belongs to E1.
        if self.stages[0] is None and any(a[key] for a in inputs["agwr_i"] for key in AGU_ENABLES):
            broken.add("PIPE_EMPTY")

        # PIPE_ENV_OPND has no register operand inputs here (writes are results).
        # PIPE_ENV_QUIESCE has no quiesce_i, tile_rst_n or idle_o to check.
        # A tile reset can interrupt any packet, even on a non-advancing cycle.
        if not inputs["rst_n"]:
            self.seq = 0
            self.stages = [None] * 11
        elif pipe["step"]:
            packet = self.seq if pipe["iss"] else None
            self.stages = [packet] + self.stages[:-1]
            if packet is not None:
                self.seq = (self.seq + 1) % 16
        return broken
