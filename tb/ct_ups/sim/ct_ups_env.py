"""Environment rules for ct_ups."""


class Environment:
    def __init__(self, ports):
        """No state, static inputs, pipeline or handshake ports."""

    def check(self, inputs, outputs):
        """Section 3 permits every combination of input bits on every cycle."""
        return set()
