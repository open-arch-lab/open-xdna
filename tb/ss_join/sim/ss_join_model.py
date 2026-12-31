"""Combinational reference model for ss_join."""


class Model:
    def __init__(self, ports):
        self.num_slaves = ports.params["NUM_S"]

    def comb(self, inputs):
        """Collect the destinations of each circuit and each packet this cycle."""
        ready = inputs["m_ready_i"]
        msel = inputs["msel_i"]
        selected = [0] * self.num_slaves
        subscriptions = [0] * len(msel)
        arb_ready = (1 << len(msel)) - 1

        for master, config in enumerate(inputs["mcfg_i"]):
            if not config["en"]:
                continue
            sel = config["sel"]
            if not config["pkt"]:
                # SJN_CIRC uses only S, the low five bits of sel.
                source = sel & 0x1f
                if source < self.num_slaves:
                    selected[source] |= 1 << master
                continue

            arb = sel & 0x7
            if arb >= len(msel):
                continue

            # SJN_SUB includes every subscribed msel, even for a stalled master.
            enabled = sel >> 3
            subscriptions[arb] |= enabled

            # SJN_READY starts high, including for an empty set of receivers.
            # Only a stalled receiver of the current msel can clear it.
            if enabled & (1 << msel[arb]) and not ready & (1 << master):
                arb_ready &= ~(1 << arb)

        # SJN_CIRC needs both a word and a nonempty, entirely ready set.
        advance = 0
        for slave, config in enumerate(inputs["scfg_i"]):
            if not config["en"] or config["pkt"]:
                continue
            receivers = selected[slave]
            if inputs["head_valid_i"] & (1 << slave) and receivers and receivers & ready == receivers:
                advance |= 1 << slave

        return {"circ_adv_o": advance, "sub_o": subscriptions, "arb_ready_o": arb_ready}

    def step(self, inputs):
        """There is no state or reset. All outputs are defined from the first cycle."""
