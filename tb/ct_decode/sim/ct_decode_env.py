"""Per-cycle input contract for ct_decode."""


# ISA 3.2.1. Both 0101 and 1101 end in the three-bit prefix 101.
LENGTH_BYTES = (16, 2, 16, 8, 16, 6, 16, 12, 16, 4, 16, 10, 16, 6, 16, 14)


def packet_bytes(packet):
    return LENGTH_BYTES[packet & 15]


class Environment:
    def __init__(self, ports):
        self.ports = ports

    def check(self, inputs, outputs):
        # DEC_ENV_LEN. There is no valid signal. Every sample driven for
        # comparison represents a packet in D, including undecodable ones.
        packet = inputs["pkt_i"]
        if packet >> (8 * packet_bytes(packet)):
            return {"DEC_ENV_LEN"}
        return set()
