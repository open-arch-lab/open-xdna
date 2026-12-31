"""Environment of the passive stream monitor ss_evt."""


class Environment:
    def __init__(self, ports):
        self.ports = ports

    def check(self, inputs, outputs):
        """Section 3 allows every input, including changes to a stalled word.

        Both directions of each handshake are inputs to this monitor. It has
        no stream endpoint, configuration handshake or static input to check.
        """
        return set()
