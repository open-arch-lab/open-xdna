"""Checks on inputs visible at the ct_csr boundary."""


class Environment:
    def __init__(self, ports):
        self.sr = ports.names["CT_RC_SR"]
        self.next_seq = 0
        # Bit k denotes Ek. Before reset there is no known empty stage.
        self.occupied = (1 << 12) - 2

    def check(self, inputs, outputs):
        broken = set()
        pipe = inputs["pipe_i"]

        # PIPE_ENV_STEP, PIPE_ISS, PIPE_SEQ. No stall output or quiesce input.
        if pipe["iss"] and (not pipe["step"] or pipe["seq"] != self.next_seq):
            broken.add("PIPE_ENV_STEP")

        # CSR_ENV_STG, PIPE_EMPTY. Check against the stages before this edge.
        alu, move = inputs["wr_i"]
        if alu["we"] and (alu["stg"] != 1 or alu["dst"]["cls"] == self.sr):
            broken.add("CSR_ENV_STG")
        if move["we"] and not 1 <= move["stg"] <= 7:
            broken.add("CSR_ENV_STG")
        for port, stage in ((alu, alu["stg"]), (move, move["stg"]),
                            (inputs["carry_i"], 1), (inputs["ms0_i"], 3), (inputs["ss0_i"], 8)):
            if port["we"] and not self.occupied & (1 << stage):
                broken.add("CSR_ENV_STG")

        # PIPE_STEP, PIPE_RST. Reset cancels the issue at this edge.
        if not inputs["rst_n"]:
            self.occupied = self.next_seq = 0
        elif pipe["step"]:
            self.occupied = (self.occupied << 1 | pipe["iss"] << 1) & 0xffe
            self.next_seq = (self.next_seq + pipe["iss"]) & 15

        # PIPE_ENV_CTL, PIPE_ENV_OPND and PIPE_ENV_QUIESCE have no inputs
        # here. The writeback ports carry results, not register read operands.
        return broken
