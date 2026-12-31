"""Cycle model of the BD store and its shared read port."""


def bits(word, high, low):
    return (word >> low) & ((1 << (high - low + 1)) - 1)


def decode_address(address):
    """The word and BD number occupy the low nine address bits."""
    return bits(address, 8, 5), bits(address, 4, 2)


class Model:
    # CFG_RAZ_WI: word 5 reserves bits 17 and 4. Word 4 stores cur separately.
    WORD_MASKS = (0x0FFFFFFF, 0xFFFF0000, 0x03FFFFFF, 0x1FFFFFFF,
                  0x0007FFFF, 0xFFFDFFEF)

    def __init__(self, ports):
        self.channels = ports.params["NUM_CH"]
        self.descriptors = ports.params["N_BD"]
        self.defined = False

    def reset(self):
        # BDST_RST: the changes take effect after the synchronous reset edge.
        self.words = [[0] * len(self.WORD_MASKS) for _ in range(self.descriptors)]
        self.current = [0] * self.descriptors
        self.pointer = 0
        self.pending_read = None  # CFG_ACK: abort a read still waiting for the read port.
        self.load_valid = 0
        self.loaded_bd = None
        self.cfg_ack = 0
        self.cfg_data = 0
        self.defined = True

    def select(self, inputs):
        """Return the read-port winner, an accepted write, and a competing read."""
        if not inputs["rst_n"]:
            return None, None, None  # BDST_RST

        # CFG_ONCE: the pins on an ack cycle still belong to the old access.
        accept_cfg = inputs["cfg_req_i"] and not self.cfg_ack and self.pending_read is None
        write = None
        read = self.pending_read
        if accept_cfg:
            address = inputs["cfg_addr_i"]
            if inputs["cfg_we_i"]:
                write = (address, inputs["cfg_wdata_i"])
            else:
                read = address

        # BDST_ARB / BDST_WAIT: a new read is present on its acceptance cycle.
        requests = inputs["req_i"]
        if read is not None:
            requests |= 1 << self.channels
        size = self.channels + 1
        for offset in range(size):
            requester = (self.pointer + offset) % size
            if requests & (1 << requester):
                return requester, write, read
        return None, write, read

    def comb(self, inputs):
        if not self.defined:
            return {}
        winner, _, _ = self.select(inputs)
        channel_won = winner is not None and winner < self.channels
        return {
            "gnt_o": (1 << winner) if channel_won else 0,
            "valid_o": self.load_valid,
            "bd_o": self.loaded_bd,  # BDST_LOAD: defined only with valid_o.
            "cfg_ack_o": self.cfg_ack,
            "cfg_rdata_o": self.cfg_data,
        }

    def read_word(self, address):
        # BDST_READ: unimplemented words compete for the port and return zero.
        descriptor, word = decode_address(address)
        if word >= len(self.WORD_MASKS):
            return 0
        data = self.words[descriptor][word]
        if word == 4:
            data |= self.current[descriptor] << 19
        return data

    def load(self, descriptor):
        word0, word1, word2, word3, iteration, word5 = self.words[descriptor]
        current = self.current[descriptor]
        wrap = bits(iteration, 18, 13)

        # BDST_ADDR: the step encoding is one less than the actual word stride.
        length = bits(word0, 13, 0)
        address = bits(word0, 27, 14)
        if wrap:
            address += current * (bits(iteration, 12, 0) + 1)

        # BDST_LOAD: copy the pre-edge descriptor, including fields of bad BDs.
        self.loaded_bd = {
            "bad": int(not bits(word5, 25, 25) or length == 0),
            "addr": address & 0x3FFF,
            "len": length,
            "s0": bits(word2, 12, 0),
            "s1": bits(word2, 25, 13),
            "s2": bits(word3, 12, 0),
            "w0": bits(word3, 20, 13),
            "w1": bits(word3, 28, 21),
            "pkt": bits(word1, 30, 30),
            "ooo_id": bits(word1, 29, 24),
            "pkt_id": bits(word1, 23, 19),
            "pkt_type": bits(word1, 18, 16),
            "no_tlast": bits(word5, 31, 31),
            "chain": bits(word5, 26, 26),
            "next": bits(word5, 30, 27),
            "rel_val": bits(word5, 24, 18),
            "rel_id": bits(word5, 16, 13),
            "acq": bits(word5, 12, 12),
            "acq_val": bits(word5, 11, 5),
            "acq_id": bits(word5, 3, 0),
        }

        # BDST_ITER / BDST_ONCE: exactly one update for this grant.
        self.current[descriptor] = 0 if wrap == 0 or current == wrap else (current + 1) & 63

    def step(self, inputs):
        if not inputs["rst_n"]:
            self.reset()
            return
        if not self.defined:
            return

        winner, write, read = self.select(inputs)
        self.load_valid = 0
        self.loaded_bd = None
        self.cfg_ack = self.cfg_data = 0  # CFG_ACK / CFG_RDATA
        self.pending_read = read

        if winner is not None:
            self.pointer = (winner + 1) % (self.channels + 1)  # BDST_ARB
            if winner == self.channels:
                self.cfg_data = self.read_word(read)
                self.cfg_ack = 1
                self.pending_read = None
            else:
                self.load_valid = 1 << winner  # BDST_LOAD
                self.load(inputs["id_i"][winner])

        # BDST_WRITE / BDST_ITER: apply the write after the snapshot and load update.
        if write is not None:
            address, data = write
            descriptor, word = decode_address(address)
            self.cfg_ack = 1
            if word < len(self.WORD_MASKS):
                self.words[descriptor][word] = data & self.WORD_MASKS[word]
                if word == 4:
                    self.current[descriptor] = bits(data, 24, 19)
