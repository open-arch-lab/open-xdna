"""Cycle model of the control packet receiver, register interface and packet mux."""

WRITE, READ, WRITE_RESPONSE = range(3)
ROUTE_PARITY, CONTROL_PARITY, SLVERR, LENGTH = 1, 2, 4, 8


class Model:
    def __init__(self, ports):
        self.sources = ports.params["NUM_TOK"] + 1
        self.defined = False

    def _reset(self):
        # CPKT_RST, CPKT_READY. The receiver has one extra cycle of inhibit.
        self.defined = True
        self.enabled = False
        self.stage = "HDR"
        self.op = self.nw = self.addr = self.rid = self.n = 0
        self.data = [0] * 4
        self.fail = False
        self.owner = None  # Idle. Source 0 is the response, 1..NUM_TOK are tokens.
        self.priority = self.response_index = 0
        self.err = self.par_event = self.err_event = 0
        self.cfg_ack = self.cfg_rdata = 0

    def _response(self, inputs):
        # CPKT_RESP, CPKT_HDR. Only a successful read has a payload.
        last_index = self.nw + 1 if self.op == READ and not self.fail else 0
        if self.response_index:
            word = self.data[self.response_index - 1]
        else:
            word = (inputs["col_i"] << 21 | inputs["row_i"] << 16
                    | (7 if self.fail else 0) << 12 | int(self.op == WRITE_RESPONSE) << 5 | self.rid)
            word |= (1 - word.bit_count() % 2) << 31
        return dict(tvalid=1, tlast=int(self.response_index == last_index), tdata=word)

    def comb(self, inputs):
        if not self.defined:
            return {}

        # CPKT_OUT, HS_HOLD, HS_NO_WAIT. Token ready is independent of token valid.
        token_ready = 0
        output = dict(tvalid=0, tlast=None, tdata=None)
        if self.owner == 0:
            output = self._response(inputs)
        elif self.owner is not None:
            channel = self.owner - 1
            token_ready = inputs["out_ready_i"] << channel
            token = inputs["tok_i"][channel]
            if token["tvalid"]:
                output = dict(token)

        # CPKT_ACC, CPKT_NO_PARTIAL, CPKT_FREE. Even a read exposes the current data slot.
        access = self.stage == "ACC"
        return {
            "in_ready_o": int(self.enabled and self.stage in ("HDR", "CTL", "DATA", "DROP")),
            "tok_ready_o": token_ready,
            "out_o": output,
            "acc_req_o": int(access),
            "acc_we_o": int(self.op != READ) if access else None,
            "acc_addr_o": self.addr + 4 * self.n if access else None,
            "acc_wdata_o": self.data[self.n] if access else None,
            "cfg_ack_o": self.cfg_ack,
            "cfg_rdata_o": self.cfg_rdata,
            "par_evt_o": self.par_event,
            "err_evt_o": self.err_event,
            "err_o": int(bool(self.err)),
        }

    def _discard(self, last, error):
        # CPKT_END. Only a trusted control header can request a failure response.
        if not last:
            return "DROP", error
        return ("RESP" if self.fail else "HDR"), error

    def _receive(self, word):
        """CPKT_RECV. Return the next stage and the bits set by this transfer."""
        value, last = word["tdata"], word["tlast"]
        if self.stage == "DROP":
            return self._discard(last, 0)
        if self.stage == "HDR":
            if value.bit_count() % 2 == 0:
                return self._discard(last, ROUTE_PARITY)
            return ("HDR", LENGTH) if last else ("CTL", 0)
        if self.stage == "CTL":
            if value.bit_count() % 2 == 0:
                return self._discard(last, CONTROL_PARITY)
            self.op = (value >> 22) & 3
            self.nw = (value >> 20) & 3
            self.addr = value & 0xfffff
            self.rid = (value >> 24) & 31
            # CPKT_ILLEGAL takes precedence over all length checks.
            if self.op == 3 or self.addr & 3 or ((self.addr >> 2) & 3) + self.nw > 3:
                self.fail = self.op in (READ, WRITE_RESPONSE)
                return self._discard(last, SLVERR)
            if self.op == READ and last:
                return "ACC", 0
            if self.op != READ and not last:
                return "DATA", 0
            self.fail = self.op != WRITE
            return self._discard(last, LENGTH)

        # DATA. The word revealing a length error does not modify the slot.
        if last != (self.n == self.nw):
            self.fail = self.op == WRITE_RESPONSE
            return self._discard(last, LENGTH)
        self.data[self.n] = value
        if last:
            return "ACC", 0
        self.n += 1
        return "DATA", 0

    def _complete_access(self, inputs):
        # CPKT_ACC_NEXT. Stop on the first error, including on the last word.
        finished = "HDR" if self.op == WRITE else "RESP"
        if inputs["acc_err_i"]:
            self.fail = self.op != WRITE
            return finished, SLVERR
        if self.op == READ:
            self.data[self.n] = inputs["acc_rdata_i"]
        if self.n == self.nw:
            return finished, 0
        self.n += 1
        return "ACC", 0

    def _advance_mux(self, inputs, output):
        """Return whether a response finished. Arbitration uses the pre-edge stage."""
        if self.owner is None:
            # CPKT_ARB. Skip absent sources and rotate past every winner.
            requests = [self.stage == "RESP"] + [w["tvalid"] for w in inputs["tok_i"]]
            for offset in range(self.sources):
                source = (self.priority + offset) % self.sources
                if requests[source]:
                    self.owner = source
                    self.priority = (source + 1) % self.sources
                    break
        elif output["tvalid"] and inputs["out_ready_i"]:
            # CPKT_LOCK, HS_ORDER. Even after TLAST the next grant needs its own cycle.
            if output["tlast"]:
                response_done = self.owner == 0
                self.owner = None
                self.response_index = 0
                return response_done
            if self.owner == 0:
                self.response_index += 1
        return False

    def _status(self, inputs, events):
        # CPKT_REG, CFG_ACK, CFG_ONCE, CFG_RDATA, CFG_RAZ_WI. Read the old value.
        accept = inputs["cfg_req_i"] and not self.cfg_ack
        clear = inputs["cfg_wdata_i"] if accept and inputs["cfg_we_i"] else 0
        self.cfg_ack = int(accept)
        self.cfg_rdata = self.err if accept and not inputs["cfg_we_i"] else 0

        # CPKT_ERR, CPKT_EVT. Set dominates clear, pulses also report repeated errors.
        self.err = events | (self.err & ~clear)
        self.par_event = int(bool(events & (ROUTE_PARITY | CONTROL_PARITY)))
        self.err_event = int(bool(events & (SLVERR | LENGTH)))

    def step(self, inputs):
        if not inputs["rst_n"]:
            self._reset()
            return
        if not self.defined:
            return

        outputs = self.comb(inputs)
        stage, events = self.stage, 0
        if outputs["in_ready_o"] and inputs["in_i"]["tvalid"]:
            stage, events = self._receive(inputs["in_i"])
        elif self.stage == "ACC" and inputs["acc_ack_i"]:
            stage, events = self._complete_access(inputs)
        if self._advance_mux(inputs, outputs["out_o"]):
            stage = "HDR"  # CPKT_RESP_DONE

        # CPKT_CLEAR. Consecutive accesses stay in ACC and keep their increment.
        if stage in ("HDR", "ACC") and stage != self.stage:
            self.n = 0
        if stage == "HDR":
            self.fail = False
        self._status(inputs, events)
        self.stage = stage
        self.enabled = True
