"""Cycle model of the DMA channel controller."""

from dataclasses import dataclass, replace
from enum import Enum, auto


class Front(Enum):
    IDLE = auto()
    LOAD = auto()
    CALC = auto()
    ACQ = auto()
    RUN = auto()
    STOP = auto()


@dataclass
class Record:
    valid: bool = False
    all_segments_received: bool = False
    pending: int = 0
    released: bool = False
    stream_done: bool = False
    release_id: int = 0
    release_value: int = 0
    last: bool = False
    token: bool = False

    @property
    def ready_to_release(self):
        return (self.valid and self.all_segments_received
                and self.pending == 0 and not self.released)


@dataclass
class State:
    front: Front = Front.IDLE
    task_bd: int = 0
    task_token: bool = False
    repetitions: int = 0
    next_bd: int = 0
    cid: int = 0
    token_wait: bool = False
    current: int = 0
    allocate_at: int = 0
    release_at: int = 0
    complete_at: int = 0
    lock_gap: bool = False
    resetting: bool = False
    invalid: bool = False
    current_bd: int = 0
    acquire_id: int = 0
    acquire_value: int = 0
    chained: bool = False
    chain_next: int = 0
    event_start: bool = False
    event_bd: bool = False
    event_task: bool = False


@dataclass(frozen=True)
class Events:
    pop: bool
    invalid_mode: bool
    requested_bd: int | None
    load: bool
    receive: bool
    last_segment: bool
    lock: dict
    bd_done: bool
    task_done: bool


class Model:
    def __init__(self, ports):
        self.capacity = ports.params["DMA_INFLIGHT"]
        self.defined = False
        self.reset()

    def reset(self):
        self.state = State()
        self.records = [Record() for _ in range(self.capacity)]

    def advance(self, index):
        return (index + 1) % self.capacity

    def lock_request(self):
        s = self.state
        releasing = self.records[s.release_at]
        # CHCT_REL, CHCT_ACQ, CHCT_LKREQ
        if not s.lock_gap:
            if releasing.ready_to_release and releasing.release_value:
                return dict(req=1, op=0, id=releasing.release_id,
                            val=releasing.release_value, tag=s.release_at)
            if s.front == Front.ACQ and s.release_at == s.current:
                return dict(req=1, op=1, id=s.acquire_id,
                            val=s.acquire_value, tag=s.current)
        return dict(req=0, op=None, id=None, val=None, tag=None)

    def events(self, inputs):
        s = self.state
        ctl, task, bd, seg = (inputs[name] for name in ("ctl_i", "tq_task_i", "bd_i", "seg_i"))
        # CHCT_TAKE, CHCT_MODE, CHCT_BDREQ
        pop = s.front == Front.IDLE and inputs["tq_valid_i"] and not s.token_wait and not s.resetting
        invalid_mode = bool(ctl.get("comp") or ctl.get("ooo") or ctl.get("fot"))
        requested_bd = None
        if not self.records[s.allocate_at].valid:
            if s.front == Front.LOAD:
                requested_bd = s.next_bd
            elif pop and not invalid_mode:
                requested_bd = task.get("bd", 0) & 15

        # CHCT_LOAD, CHCT_PEND, CHCT_DONE
        load = s.front == Front.CALC and not bd.get("bad")
        receive = bool(seg.get("valid") and inputs["seg_ready_i"])
        completing = self.records[s.complete_at]
        bd_done = (completing.valid and completing.released
                   and (not inputs["mm2s_i"] or completing.stream_done))
        return Events(bool(pop), invalid_mode, requested_bd, load, receive,
                      bool(receive and seg.get("last")), self.lock_request(),
                      bd_done, bd_done and completing.last)

    def status(self, inputs, lock):
        # CHCT_ST
        s = self.state
        moving = any(
            record.valid and (
                (index == s.current and s.front == Front.RUN)
                or (record.all_segments_received and record.pending != 0)
                or (record.all_segments_received and inputs["mm2s_i"] and not record.stream_done)
            ) for index, record in enumerate(self.records)
        )
        busy = (s.resetting or s.token_wait or inputs["tok_pend_i"]
                or any(record.valid for record in self.records)
                or s.front in (Front.LOAD, Front.CALC, Front.ACQ, Front.RUN)
                or (s.front == Front.STOP and not inputs["dp_idle_i"]))
        if s.front == Front.STOP:
            status = 3
        elif moving:
            status = 2
        else:
            status = int(bool(busy))
        return dict(status=status, lk_acq=int(lock["req"] and lock["op"] == 1),
                    lk_rel=int(lock["req"] and lock["op"] == 0),
                    tok=int(bool(inputs["tok_pend_i"] and inputs["tq_valid_i"])),
                    bd_inv=int(s.invalid), busy=int(bool(busy)), cur_bd=s.current_bd)

    def comb(self, inputs):
        if not self.defined:
            return {}
        s, e = self.state, self.events(inputs)
        return dict(
            tq_pop_o=int(e.pop),
            bd_req_o=int(e.requested_bd is not None),
            bd_id_o=e.requested_bd,
            load_o=int(e.load),
            load_rec_o=s.current if e.load else None,
            run_o=int(s.front == Front.RUN),  # CHCT_RUN
            lk_req_o=e.lock,
            tok_set_o=int(e.task_done and self.records[s.complete_at].token),  # CHCT_TOKSET
            tok_cid_o=s.cid,
            flush_o=int(bool(inputs["rst_req_i"] or s.resetting)),  # CHCT_FLUSH
            close_o=int(s.front == Front.STOP
                        and not any(record.valid for record in self.records)),  # CHCT_STOP
            st_o=self.status(inputs, e.lock),
            evt_start_o=int(s.event_start),
            evt_bd_o=int(s.event_bd),
            evt_task_o=int(s.event_task),
        )

    def update_segments(self, inputs, e, records):
        # CHCT_PEND and CHCT_STRM apply to live records only.
        receive_rec = inputs["seg_i"].get("rec", 0) & 3
        done_rec = inputs["seg_rec_i"] & 3
        simultaneous = e.receive and inputs["seg_done_i"] and receive_rec == done_rec
        if e.receive and records[receive_rec].valid:
            record = records[receive_rec]
            record.all_segments_received |= e.last_segment
            record.pending += int(not simultaneous)
        if inputs["seg_done_i"] and records[done_rec].valid and not simultaneous:
            record = records[done_rec]
            record.pending = max(0, record.pending - 1)
        if inputs["strm_done_i"]:
            record = records[inputs["strm_rec_i"] & 3]
            if record.valid:
                record.stream_done = True

    def update_front(self, inputs, e, s, next_state, records, ack):
        # CHCT_FRONT, CHCT_TAKE, CHCT_MODE
        if e.pop:
            task = inputs["tq_task_i"]
            next_state.task_bd = task.get("bd", 0) & 15
            next_state.task_token = bool(task.get("token"))
            next_state.repetitions = task.get("rep", 0) & 255
            next_state.cid = inputs["ctl_i"].get("cid", 0) & 255
            if e.invalid_mode:
                next_state.front = Front.STOP
                next_state.invalid = True
            elif inputs["bd_gnt_i"]:
                next_state.front = Front.CALC
            else:
                next_state.front = Front.LOAD
                next_state.next_bd = next_state.task_bd
        elif s.front == Front.LOAD and inputs["bd_gnt_i"]:
            next_state.front = Front.CALC
        elif s.front == Front.CALC:
            bd = inputs["bd_i"]
            if bd.get("bad"):
                next_state.front = Front.STOP
                next_state.invalid = True
                records[s.current].valid = False
            else:
                next_state.front = Front.ACQ if bd.get("acq") else Front.RUN
        elif s.front == Front.ACQ and ack and e.lock["op"] == 1:
            next_state.front = Front.RUN
        elif s.front == Front.RUN and e.last_segment:
            # CHCT_NEXT
            if s.chained:
                next_state.front = Front.LOAD
                next_state.next_bd = s.chain_next
            elif s.repetitions:
                next_state.front = Front.LOAD
                next_state.next_bd = s.task_bd
                next_state.repetitions -= 1
            else:
                next_state.front = Front.IDLE
                next_state.token_wait |= s.task_token

    def step(self, inputs):
        """Advance at the sampling edge using decisions made from the old state."""
        if not inputs["rst_n"]:
            self.reset()
            self.defined = True
            return

        s, e = self.state, self.events(inputs)
        next_state = replace(s)
        records = [replace(record) for record in self.records]
        ack = bool(e.lock["req"] and inputs["lk_gnt_i"])  # CHCT_LKACK
        next_state.lock_gap = ack
        self.update_segments(inputs, e, records)

        # CHCT_ALLOC
        if inputs["bd_gnt_i"]:
            records[s.allocate_at] = Record(valid=True)
            next_state.current = s.allocate_at
            next_state.allocate_at = self.advance(s.allocate_at)
            next_state.current_bd = e.requested_bd or 0

        # CHCT_FILL
        if e.load:
            bd = inputs["bd_i"]
            record = records[s.current]
            record.release_id = bd.get("rel_id", 0) & 15
            record.release_value = bd.get("rel_val", 0)
            record.last = not bd.get("chain") and s.repetitions == 0
            record.token = s.task_token
            next_state.acquire_id = bd.get("acq_id", 0) & 15
            next_state.acquire_value = bd.get("acq_val", 0)
            next_state.chained = bool(bd.get("chain"))
            next_state.chain_next = bd.get("next", 0) & 15

        # CHCT_REL uses storage completion from before this edge.
        releasing = self.records[s.release_at]
        if releasing.ready_to_release and (not releasing.release_value or (ack and e.lock["op"] == 0)):
            records[s.release_at].released = True
            next_state.release_at = self.advance(s.release_at)

        self.update_front(inputs, e, s, next_state, records, ack)
        if e.bd_done:  # CHCT_DONE
            records[s.complete_at].valid = False
            next_state.complete_at = self.advance(s.complete_at)
        if inputs["tok_done_i"]:  # CHCT_TW
            next_state.token_wait = False

        # CHCT_RST, CHCT_RST_END, CHCT_ERR. Current-cycle events survive soft reset.
        if inputs["rst_req_i"]:
            records = [Record() for _ in range(self.capacity)]
            next_state.front = Front.IDLE
            # CHCT_FRONT takes the reset row before either error row.
            next_state.invalid = s.invalid
            next_state.allocate_at = next_state.release_at = next_state.complete_at = 0
            next_state.token_wait = next_state.lock_gap = False
            next_state.resetting = True
        elif s.resetting and not inputs["lk_pend_i"] and inputs["dp_idle_i"] and not inputs["tok_pend_i"]:
            next_state.resetting = next_state.invalid = False

        # CHCT_EVT
        next_state.event_start = e.pop
        next_state.event_bd = e.bd_done
        next_state.event_task = e.task_done
        self.state, self.records = next_state, records
