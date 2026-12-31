"""Same-cycle input constraints of ss_master_port."""


class Environment:
    def __init__(self, ports):
        self.num_slaves = ports.params["NUM_S"]

    def check(self, inputs, outputs):
        """Check all advancing sources, including on reset cycles."""
        broken = set()
        for advance, words in (("circ_adv_i", "head_i"), ("arb_adv_i", "arb_word_i")):
            for index, word in enumerate(inputs[words]):
                if inputs[advance] & (1 << index) and not word["tvalid"]:
                    broken.add("SMP_ENV_WORD")

        # SMP_ENV_ROOM counts a received header even when it will be discarded.
        # Neither a downstream handshake nor a pending reset grants room.
        cfg = inputs["cfg_i"]
        if cfg["en"] and not outputs["buf_ready_o"]:
            if cfg["pkt"]:
                arb = cfg["sel"] & 7
                if arb < 6 and inputs["arb_adv_i"] & (1 << arb):
                    msel = inputs["arb_msel_i"][arb]
                    if cfg["sel"] & (8 << msel):
                        broken.add("SMP_ENV_ROOM")
            else:
                slave = cfg["sel"] & 31
                if slave < self.num_slaves and inputs["circ_adv_i"] & (1 << slave):
                    broken.add("SMP_ENV_ROOM")
        return broken
