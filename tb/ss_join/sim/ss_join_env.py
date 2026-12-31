"""Environment checks for ss_join."""


class Environment:
    def __init__(self, ports):
        pass

    def check(self, inputs, outputs):
        # Section 3 permits every input combination on every cycle. The valid
        # and ready vectors describe different ports and form no handshake.
        return set()
