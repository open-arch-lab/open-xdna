"""Reference model for the combinational instruction aligner."""

PREFIX_LENGTH = (16, 2, 16, 8, 16, 6, 16, 12,
                 16, 4, 16, 10, 16, 6, 16, 14)


class AlignModel:
    """Evaluate one input vector at a time."""

    def comb(self, inputs):
        win = int(inputs["win_i"])
        valid = int(inputs["vld_i"])
        offset = int(inputs["ofs_i"])
        shift = 16 * offset
        prefix = (win >> shift) & 0xf
        length = PREFIX_LENGTH[prefix]
        end = 2 * offset + length
        complete = bool(valid & 1) and (end <= 16 or bool(valid & 2))
        if not complete:
            return {"ok_o": 0, "len_o": None, "pkt_o": None}
        payload = (win >> shift) & ((1 << (8 * length)) - 1)
        return {"ok_o": 1, "len_o": length, "pkt_o": payload}

    def step(self, inputs):
        del inputs
