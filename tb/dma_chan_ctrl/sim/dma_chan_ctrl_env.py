"""Pin-level environment checks for dma_chan_ctrl."""

from collections import Counter


def segment_at(bd, rec, sent):
    """AGEN_ADDR, AGEN_LEN and AGEN_SEG for the next word offset."""
    wrap0, wrap1 = bd["w0"], bd["w1"]
    inner, middle, outer = sent, 0, 0
    if wrap0:
        middle, inner = divmod(sent, wrap0)
        if wrap1:
            outer, middle = divmod(middle, wrap1)
    address = (bd["addr"] + inner * (bd["s0"] + 1) + middle * (bd["s1"] + 1)
               + outer * (bd["s2"] + 1)) & 0x3fff
    lane = address % 4
    length = 1 if bd["s0"] else min(4 - lane, bd["len"] - sent)
    if wrap0:
        length = min(length, wrap0 - inner)
    return dict(valid=1, rec=rec, row=address // 4, lane=lane, len=length,
                first=int(sent == 0), last=int(sent + length == bd["len"]))


class Environment:
    def __init__(self, ports):
        self.previous = None
        self.reset_seen = False
        self.clear_transactions()

    def clear_transactions(self):
        self.bd_return = False
        self.lock_pending = False
        self.lock_answered = False
        self.token_pending = False
        self.agen_bd = None
        self.agen_rec = 0
        self.sent = 0
        self.held = False
        self.pending = Counter()
        self.last_received = set()

    def check(self, inputs, outputs):
        """Check obligations from previous beats before adding this beat's work."""
        i, o = inputs, outputs
        broken = set()
        previous = self.previous
        self.previous = i
        if (not i["mm2s_i"] and i["strm_done_i"]) or (
            self.reset_seen and previous["rst_n"] and i["mm2s_i"] != previous["mm2s_i"]
        ):
            broken.add("CHCT_ENV_STATIC")
        if previous and previous["rst_req_i"] and i["rst_req_i"]:
            broken.add("CHCT_ENV_RST")

        if not self.reset_seen:
            self.reset_seen = not i["rst_n"]
            return broken

        if i["bd_valid_i"] != self.bd_return or (i["bd_gnt_i"] and not o["bd_req_o"]):
            broken.add("CHCT_ENV_BD")
        if (i["lk_pend_i"] != self.lock_pending
                or (i["lk_gnt_i"] and (not self.lock_pending or self.lock_answered))):
            broken.add("CHCT_ENV_LOCK")
        if i["tok_pend_i"] != self.token_pending or (i["tok_done_i"] and not self.token_pending):
            broken.add("CHCT_ENV_TOK")

        seg = i["seg_i"]
        receive = seg["valid"] and i["seg_ready_i"]
        expected_valid = self.agen_bd is not None and bool(o["run_o"])
        if seg["valid"] != expected_valid or (
            expected_valid and seg != segment_at(self.agen_bd, self.agen_rec, self.sent)
        ):
            broken.add("CHCT_ENV_SEG")

        # The address generator's two input assumptions apply at this connection.
        if o["load_o"] and (self.agen_bd is not None or i["bd_i"]["bad"] or not i["bd_i"]["len"]):
            broken.add("CHCT_ENV_SEG")
        if self.held and i["rst_n"] and not o["flush_o"] and not o["run_o"]:
            broken.add("CHCT_ENV_SEG")

        if i["strm_done_i"] and i["mm2s_i"]:
            rec = i["strm_rec_i"]
            if rec not in self.last_received or self.pending[rec]:
                broken.add("CHCT_ENV_STRM")
            else:
                self.last_received.remove(rec)
        if i["seg_done_i"]:
            rec = i["seg_rec_i"]
            if self.pending[rec] <= 0:
                broken.add("CHCT_ENV_DONE")
            else:
                self.pending[rec] -= 1

        # No finite timeout is specified. An idle datapath does provide an
        # observable end to outstanding work, except for work discarded by flush.
        if i["dp_idle_i"] and not o["flush_o"]:
            if any(self.pending.values()):
                broken.add("CHCT_ENV_DONE")
            if self.last_received:
                broken.add("CHCT_ENV_STRM")

        if not i["rst_n"]:
            self.clear_transactions()
            return broken

        if receive:
            self.pending[seg["rec"]] += 1
            if seg["last"] and i["mm2s_i"]:
                self.last_received.add(seg["rec"])

        # dp_idle ends the lifetime of any work left after a flush. Before
        # that point the datapath may still report a completion.
        if o["flush_o"] and i["dp_idle_i"]:
            self.pending.clear()
            self.last_received.clear()

        self.bd_return = bool(i["bd_gnt_i"])
        self.lock_answered = bool(o["lk_req_o"]["req"] and (self.lock_answered or i["lk_gnt_i"]))
        self.lock_pending = bool(o["lk_req_o"]["req"])
        self.token_pending = bool(o["tok_set_o"] or (self.token_pending and not i["tok_done_i"]))
        self.held = bool(seg["valid"] and not i["seg_ready_i"])
        if o["flush_o"]:
            self.agen_bd = None
        elif o["load_o"]:
            self.agen_bd, self.agen_rec, self.sent = i["bd_i"], o["load_rec_o"], 0
        elif receive:
            self.sent += seg["len"]
            if seg["last"]:
                self.agen_bd = None
        return broken
