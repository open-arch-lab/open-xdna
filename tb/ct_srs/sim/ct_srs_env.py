"""Environment rules of ct_srs."""


class Environment:
    def __init__(self, ports):
        self.ports = ports

    def check(self, inputs, outputs):
        """Section 3 allows every input on every cycle, including changes during stalls.

        There is no reset, configuration, handshake or pipe_i interface. Reserved
        controls affect the definedness of one operation only (section 7).
        """
        return set()
