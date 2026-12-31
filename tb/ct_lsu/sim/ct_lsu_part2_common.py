"""Pin checks and directed cycle helpers for the second batch."""

from ct_lsu_part1_common import (
    LINE, MASK128, NO_EVENT, NO_RAW, NO_WB, Trial, commit, commits, load_packet,
    load_writebacks, matches, quiet, reqs, request, scalar, store_packet,
)

OLD = 0x12345678
NEW = 0x87654321
ROW = sum((0x12345670 + i) << (32 * i) for i in range(8))
OTHER = sum((0x87654320 + i) << (32 * i) for i in range(8))
U32 = 0xffffffff


def set_word(line, index, value):
    shift = 32 * index
    return (line & ~(U32 << shift)) | (value << shift)


def data_words(port, mask, data):
    return tuple((port, i, (data >> (32 * i)) & U32) for i in range(8) if mask & (1 << i))


class Trace(Trial):
    """Record input and observation predicates at each directed cycle."""

    def tick(self, packet=None, *, want=None, step=None, issue=None, grants=None, returns=None,
             words=(), inputs=None, **drive):
        # A directed refusal is completely specified by the expected grant ports.
        if grants is not None and "grant" not in drive:
            drive["grant"] = lambda port, req: port in grants
        if step == 0 and drive.get("rst_n", 1):
            drive.setdefault("advance", False)
        if step == 1:
            issue = packet is not None if issue is None else issue
        if drive.get("rst_n", 1):
            inputs = dict(inputs or {})
            for stage, signal, slot, kinds in (
                (1, "st_i", 2, ("W",)), (1, "vs_i", 2, ("V128", "V256")),
                (2, "vq_i", 2, ("Q",)), (4, "cv4_i", 2, ("CV4",)),
                (6, "cv6_i", 2, ("CV6",)), (7, "sb_i", 0, ("S8", "S16")),
            ):
                resident = self.driver.stages[stage]
                if resident is not None and resident.ctl[slot]["st"] and any(
                    resident.ctl[slot]["op"] == self.driver.names["CT_LS_" + kind] for kind in kinds
                ):
                    inputs.setdefault((signal,), resident.data[signal])
        return (yield from super().tick(packet, want=want, step=step, issue=issue, grants=grants,
                                       returns=returns, words=words, inputs=inputs, **drive))

    def finish(self):
        yield from self.drain()

    def put(self, address, data=ROW):
        self.driver.memory.set_line(address, data)

    def load(self, address, op="W", lane=0, reg=3):
        return load_packet(self.driver, op, lane, address, reg)

    def store(self, address, data=NEW, op="W"):
        return store_packet(self.driver, op, address, data)

    def wb(self, packet, *values, step=1, **opts):
        yield from self.reach(packet, 7)
        yield from self.tick(step=step, want=load_writebacks(packet, *values), **opts)

    def readback(self, address, value, op="W"):
        # Drain before issuing the observer so an old write cannot be masked by it.
        yield from self.finish()
        packet = self.load(address, op)
        yield from self.issue(packet)
        yield from self.wb(packet, (op, 0, value))
        yield from self.finish()

    def gap(self, count):
        """Advance issued packets with no LSU operation."""
        for _ in range(count):
            yield from self.issue(self.driver.packet())

    def reset_at(self, *, nbr=None, **opts):
        outputs = yield from self.tick(rst_n=0, **opts)
        if nbr is not None:
            self.driver.nbr = nbr
        return outputs

    def write(self, port, tag, addr, mask, source, *, step=1, pending=None, want=None, **opts):
        """Check a request and exactly the enabled words at their bus positions."""
        expected = request(port, tag, addr, wide=int(mask == 255), mask=mask)
        if pending is not None:
            expected["st_pend_o"] = pending
        yield from self.tick(step=step, words=data_words(port, mask, source),
                             want=expected | (want or {}), **opts)


class Register:
    """The receiving scalar register for the PIPE_WB/RBW tests."""

    def __init__(self, value=OLD):
        self.value = value
        self.updates = 0

    def sample(self, inputs, outputs, other=()):
        writers = list(other)
        write = outputs["swr_o"]
        if write["we"] and write["dst"] == {"cls": 0, "idx": 3}:
            writers.append((write["stg"], write["data"]))
        if inputs["rst_n"] and inputs["pipe_i"]["step"] and writers:
            self.value = min(writers)[1]
            self.updates += 1
        return self.value
