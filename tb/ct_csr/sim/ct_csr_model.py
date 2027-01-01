"""Cycle model of ct_csr. Register indices are the HWEnc values in ISA 2.5.1."""

CR, SR = 8, 9
CONTROL = (
    ("vadd_sign", 1), ("f2f_mask", 5), ("f2i_mask", 5), ("fp_mask", 5),
    ("mcd_en", 1), ("pack_sign", 1), ("rnd", 4), ("scd_en", 1),
    ("srs_sign", 1), ("sat", 2), ("ups_sign", 1), ("unpack_sign", 1),
)
STATUS = (
    ("carry", 1), ("compr_uf", 1), ("f2f", 5), ("f2i", 5), ("fp", 5),
    ("ms0", 1), ("srs_of", 1), ("ss0", 2), ("sparse_of", 1), ("ups_of", 1),
)
CARRY, MS0, SS0 = 0, 5, 7
STICKY = {name: width for name, width in STATUS if name not in ("carry", "ms0", "ss0")}


class Model:
    def __init__(self, ports):
        self.ports = ports
        self.defined = False

    def comb(self, inputs):
        """CSR_OUT. Neither this cycle's reset nor its writes change the readout."""
        if not self.defined:
            return {}
        return {"cr_o": self.control.copy(), "sr_o": self.status.copy()}

    def step(self, inputs):
        if not inputs["rst_n"]:
            # CSR_RST, PIPE_RST
            self.control = self.ports.zero(self.ports.outputs["cr_o"])
            self.control.update(mcd_en=1, scd_en=1)
            self.status = self.ports.zero(self.ports.outputs["sr_o"])
            self.defined = True
            return
        if not self.defined or not inputs["pipe_i"]["step"]:
            return  # CSR_STEP, PIPE_WB

        winners = {}

        def offer(bank, index, stage, value):
            # CSR_CONFLICT, CSR_UPD_CONFLICT, PIPE_YOUNGEST. Keep the first
            # offer on ties. The stimulus avoids the undefined ties of section 7.
            key = bank, index
            if key not in winners or stage < winners[key][0]:
                winners[key] = stage, value

        for write in inputs["wr_i"]:
            dst = write["dst"]
            if write["we"] and dst["cls"] in (CR, SR):
                offer(dst["cls"], dst["idx"], write["stg"], write["data"])

        # CSR_UPD
        carry, ms0, ss0 = inputs["carry_i"], inputs["ms0_i"], inputs["ss0_i"]
        if carry["we"]:
            offer(SR, CARRY, 1, carry["val"])
        if ms0["we"]:
            offer(SR, MS0, 3, ms0["val"])
        if ss0["we"]:
            offer(SR, SS0, 8, ss0["ok"] << 1 | ss0["last"])

        # CSR_STICKY. A software write below replaces the entire field,
        # including any bits set by these sources on the same edge.
        for flags in inputs["flag_i"]:
            for name in STICKY:
                self.status[name] |= flags[name]

        # CSR_WR. Truncate only after arbitration, preserving reserved encodings.
        for (bank, index), (_, value) in winners.items():
            if bank == CR:
                name, width = CONTROL[index]
                self.control[name] = value & ((1 << width) - 1)
            elif index == SS0:
                self.status["ss0_ok"] = value >> 1 & 1
                self.status["ss0_last"] = value & 1
            else:
                name, width = STATUS[index]
                self.status[name] = value & ((1 << width) - 1)
