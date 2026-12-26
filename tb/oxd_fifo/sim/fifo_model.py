"""Cycle model for the registered-ready FIFO."""


class FifoModel:
    def __init__(self, width=33, depth=2, lat=1):
        self.width = width
        self.depth = depth
        self.lat = lat
        self.queue = []
        self.rdy = 0
        self.valid = 0
        self.initialized = False

    def comb(self, inputs):
        if not self.initialized:
            return {"in_ready_o": None, "out_valid_o": None,
                    "out_data_o": None, "count_o": None}
        out_data = self.queue[0][0] if self.valid else None
        return {"in_ready_o": self.rdy, "out_valid_o": self.valid,
                "out_data_o": out_data, "count_o": len(self.queue)}

    def step(self, inputs):
        rst_n = int(inputs["rst_n"])
        if not rst_n:
            self.queue = []
            self.rdy = 0
            self.valid = 0
            self.initialized = True
            return
        if not self.initialized:
            return

        push = bool(inputs["in_valid_i"] and self.rdy)
        pop = bool(inputs["out_ready_i"] and self.valid)
        if inputs["clr_i"]:
            next_queue = []
        else:
            next_queue = self.queue[:]
            if pop:
                next_queue.pop(0)
            next_queue = [(data, age + 1) for data, age in next_queue]
            if push:
                mask = (1 << self.width) - 1
                # A newly written item has age one in the following beat.
                next_queue.append((int(inputs["in_data_i"]) & mask, 1))
        self.queue = next_queue
        self.rdy = int(len(next_queue) < self.depth)
        self.valid = int(bool(next_queue) and next_queue[0][1] >= self.lat)
