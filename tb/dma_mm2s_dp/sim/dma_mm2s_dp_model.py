"""Cycle reference for the MM2S datapath."""

from collections import deque
from dataclasses import dataclass


WORD_MASK = (1 << 32) - 1


def _axis(data=0, last=False, valid=True):
    return {"tvalid": int(valid), "tlast": int(last), "tdata": data}


def _header(inputs, bd):
    # M2DP_HDR: reserved bits are zero and the whole word has odd parity.
    word = (
        ((inputs.get("col_i", 0) & 0x7f) << 21)
        | ((inputs.get("row_i", 0) & 0x1f) << 16)
        | ((bd.get("pkt_type", 0) & 7) << 12)
        | ((bd.get("ooo_id", 0) & 0x3f) << 5)
        | (bd.get("pkt_id", 0) & 0x1f)
    )
    return word | ((1 ^ (word.bit_count() & 1)) << 31)


@dataclass
class Slot:
    row: int
    lane: int
    length: int
    rec: int
    first: bool
    last: bool
    requested: bool = False
    words: tuple | None = None
    used: int = 0


@dataclass(frozen=True)
class Info:
    pkt: bool = False
    no_tlast: bool = False
    header: int = 0


class Model:
    def __init__(self, ports):
        self.rows = ports.params["DMA_ROWS"]
        self.defined = False
        self._reset()

    def _reset(self):
        self.info = [Info() for _ in range(4)]
        self.slots = deque()
        self.lost = 0
        self.header_sent = False
        self.open = False
        self._set_output()

    def _set_output(self, kind=None, data=0, last=False, rec=0, bd_last=False):
        self.output = _axis(data, last, valid=kind is not None)
        self.output_kind = kind
        self.output_rec = rec
        self.output_bd_last = bd_last

    def _request_slot(self):
        # M2DP_REQ: issue the oldest request that has not been accepted.
        return next((slot for slot in self.slots if not slot.requested), None)

    def _response_slot(self):
        return next((slot for slot in self.slots
                     if slot.requested and slot.words is None), None)

    def comb(self, inputs):
        if not self.defined:
            return {}
        rsp = inputs.get("mem_rsp_i") or {}
        request = self._request_slot()
        # M2DP_DATA: a discarded read gives no segment completion.
        seg_done = bool(rsp.get("rvalid")) and self.lost == 0
        response = self._response_slot() if seg_done else None
        valid = self.output["tvalid"]
        ready = bool(inputs.get("out_ready_i"))
        # M2DP_DONE: completion belongs to the current output handshake.
        strm_done = valid and ready and self.output_kind == "data" and self.output_bd_last
        return {
            "seg_ready_o": int(len(self.slots) < self.rows),  # M2DP_ALLOC
            "mem_req_o": {  # M2DP_VALID, M2DP_REQ
                "req": int(request is not None),
                "addr": request.row & 0xfff if request is not None else None,
                "we": 0, "wmask": 0, "wdata": 0,
            },
            "seg_done_o": int(seg_done),
            "seg_rec_o": response.rec if response is not None else None,
            "out_o": dict(self.output),
            "strm_done_o": int(strm_done),
            "strm_rec_o": self.output_rec if strm_done else None,
            # M2DP_IDLE
            "idle_o": int(not self.slots and not self.lost and not valid and not self.open),
            # M2DP_STALL
            "blocked_o": int(valid and not ready),
            "starve_o": int((not valid or ready) and bool(self.slots)
                            and self.slots[0].words is None),
        }

    def _load_output(self, readable, flush, close, ready):
        # M2DP_OUT and HS_HOLD: retain a word until its handshake.
        if self.output["tvalid"] and not ready:
            return
        if readable and not flush and not close:
            head = self.slots[0]
            info = self.info[head.rec]
            if head.first and info.pkt and not self.header_sent:
                self._set_output("header", info.header, rec=head.rec)
                self.header_sent = True
                return
            # M2DP_WORD and M2DP_ORDER: consume this slot in ascending word order.
            last_word = head.used + 1 >= head.length
            bd_last = head.last and last_word
            self._set_output("data", head.words[head.used], bd_last and not info.no_tlast,
                             head.rec, bd_last)
            head.used += 1
            if last_word:
                self.slots.popleft()
                self.header_sent = False
        elif (flush or close) and not self.output["tvalid"] and self.open:
            self._set_output("dummy", last=True)
        else:
            self._set_output()  # M2DP_ZERO

    def step(self, inputs):
        if not inputs.get("rst_n", 1):
            self._reset()
            self.defined = True
            return

        flush = bool(inputs.get("flush_i"))
        close = bool(inputs.get("close_i"))
        ready = bool(inputs.get("out_ready_i"))
        rsp = inputs.get("mem_rsp_i") or {}
        seg = inputs.get("seg_i") or {}
        readable = bool(self.slots) and self.slots[0].words is not None
        request = self._request_slot()
        grant = request is not None and bool(rsp.get("gnt"))
        returned = bool(rsp.get("rvalid"))
        pending = self.lost + sum(slot.requested and slot.words is None for slot in self.slots)

        # M2DP_ALLOC, M2DP_REQ: new slots cannot be requested on their allocation beat.
        if seg.get("valid") and len(self.slots) < self.rows:
            self.slots.append(Slot(seg.get("row", 0), seg.get("lane", 0), seg.get("len", 0),
                                   seg.get("rec", 0) & 3, bool(seg.get("first")),
                                   bool(seg.get("last"))))
        if grant:
            request.requested = True

        # M2DP_DATA: returned words become available to M2DP_OUT on the next beat.
        if returned:
            if self.lost:
                self.lost -= 1
            elif (slot := self._response_slot()) is not None:
                data = rsp.get("rdata", 0)
                slot.words = tuple((data >> (32 * (slot.lane + i))) & WORD_MASK
                                   for i in range(slot.length))

        # M2DP_OPEN uses the current handshake. Output selection sees the old open bit.
        next_open = self.open
        if self.output["tvalid"] and ready:
            if self.output_kind == "header":
                next_open = True
            elif self.output["tlast"]:
                next_open = False
        self._load_output(readable, flush, close, ready)
        self.open = next_open

        # M2DP_INFO: a load is visible after this edge.
        if inputs.get("load_i"):
            bd = inputs.get("bd_i") or {}
            self.info[inputs.get("load_rec_i", 0) & 3] = Info(
                bool(bd.get("pkt")), bool(bd.get("no_tlast")), _header(inputs, bd)
            )

        # M2DP_FLUSH: preserve all accepted but unanswered reads across repeated flushes.
        if flush:
            self.lost = max(0, pending + int(grant) - int(returned))
            self.slots.clear()
            self.header_sent = False
