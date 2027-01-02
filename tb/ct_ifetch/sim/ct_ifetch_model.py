"""Cycle-by-cycle reference model for externally observable fetch behavior."""

from dataclasses import dataclass

PC_MASK = (1 << 20) - 1
COUNT_MASK = (1 << 32) - 1
ROW_MASK = (1 << 10) - 1
EMPTY_PACKET = dict(valid=0, pc=None, len=None, bits=None)
UNKNOWN_PACKET = dict(valid=None, pc=None, len=None, bits=None)


def command_addresses(command):
    """IF_ALIGN_ANY: command PCs and targets ignore bit zero."""
    return dict(command, pc=command["pc"] & ~1, target=command["target"] & ~1)


def packet_length(bits):
    """Decode the little-endian packet length prefix (ISA §3.2.1)."""
    lengths = (16, 2, 16, 8, 16, 6, 16, 12, 16, 4, 16, 10, 16, 6, 16, 14)
    return lengths[bits & 15]


@dataclass
class Link:
    start: int
    slots: int
    remaining: int
    tight: bool
    since_penultimate: int | None = None
    waits: int = 0
    age: int = 0


class Model:
    FOLLOWS = True

    def __init__(self, ports):
        self.stall_allowance = {2: 2, 3: 1}[ports.params["FQ_DEPTH"]]  # IF_LAT_STALL
        self.defined = False
        self.reset()

    def reset(self):
        self.started = False
        self.rows = {}
        self.pending_row = None
        self.memory_changed = False
        self.held_packet = None
        self.link = None
        self.idle_age = 0
        self.previous_zol = None
        self.after_flush = self.after_command = False
        self.held_link_pc = None

    def packet(self, pc):
        """Return the length and bytes when all needed rows have returned."""
        row, offset = (pc >> 4) & ROW_MASK, pc & 15  # IF_PM_WRAP
        if row not in self.rows:
            return None
        data = self.rows[row]
        length = packet_length(data >> (8 * offset))
        if offset + length > 16:
            next_row = (row + 1) & ROW_MASK
            if next_row not in self.rows:
                return None
            data |= self.rows[next_row] << 128
        return length, (data >> (8 * offset)) & ((1 << (8 * length)) - 1)

    def gap_limit(self):
        """Gap allowance for this packet, before memory waits and D stalls."""
        if self.interior_le:  # IF_LAT_LE
            return 5
        row = (self.next_pc >> 4) & ROW_MASK
        offset = self.next_pc & 15
        crosses = (self.path == "flush" and row in self.rows
                   and offset + packet_length(self.rows[row] >> (8 * offset)) > 16)
        return self.base_gap + self.carry + int(crosses)

    def packet_due(self, ready):
        waits = self.waits + (not ready)
        gap = self.bubbles + 1
        limit = self.gap_limit()
        if not waits and not self.stays:
            return gap > limit
        # IF_LAT_WAIT counts each segment's nominal allowance only once.
        limit -= 0 if self.interior_le else self.carry
        return (self.total_bubbles + gap
                > self.total_limits + limit + waits + self.stall_allowance * self.stays)

    def contains_loop_end(self, length):
        # IF_LAT_LE: the D output cannot depend on this cycle's le_i.
        return 0 < ((self.previous_zol[1] - self.next_pc) & PC_MASK) < length

    def new_packet(self, outputs):
        return (self.started and not self.after_flush and self.held_packet is None
                and outputs["d_pkt_o"]["valid"])

    def expected_packet(self, inputs, outputs):
        if not self.started or self.after_flush:  # IF_RST, IF_FLUSH
            return EMPTY_PACKET
        if self.held_packet is not None:  # IF_D_HOLD
            return dict(self.held_packet)
        if self.memory_changed:  # §7: program memory changed during this fetch epoch.
            return UNKNOWN_PACKET
        packet = self.packet(self.next_pc)
        valid = outputs["d_pkt_o"]["valid"]
        due = self.packet_due(inputs["pm_rdy_i"])  # IF_D_NEXT, IF_LAT_FLUSH through IF_LAT_WAIT
        return dict(valid=1 if due else 0 if packet is None else None,
                    pc=self.next_pc if valid else None,
                    len=packet[0] if valid and packet else None,
                    bits=packet[1] if valid and packet else None)

    def link_end(self):
        pc = self.link.start
        for _ in range(self.link.slots):
            packet = self.packet(pc)
            if packet is None:
                return None
            pc = (pc + packet[0]) & PC_MASK
        return pc

    def expected_link(self, outputs):
        if not self.started or self.after_command or self.link is None:  # IF_LINK
            return 0, None
        if self.held_link_pc is not None:
            return 1, self.held_link_pc
        if self.memory_changed:
            return None, None
        link = self.link
        new = self.new_packet(outputs)
        interior = self.interior_le or (new and self.contains_loop_end(outputs["d_pkt_o"]["len"]))
        left = max(0, link.remaining - bool(new))
        since_penultimate = 0 if new and left == 1 else link.since_penultimate
        end = self.link_end()
        # IF_LINK_FREE permits an early link once all slot bytes are available.
        # IF_LAT_LINK also sets deadlines measured from the two final slots.
        due = left == 0 and link.age >= 1
        if since_penultimate is not None:
            tight = (since_penultimate == 0 and bool(new) and link.tight
                     and not self.waits and not self.stays and not interior)
            due |= tight or since_penultimate >= 4 + link.waits
        return 1 if due else 0 if end is None else None, end if outputs["link_valid_o"] else None

    def comb(self, inputs, outputs):
        if not self.defined:
            return {}
        link_valid, link_pc = self.expected_link(outputs)
        # IF_REQ_IDLE limits prolonged blockage. IF_REQ_SPEC leaves addresses free.
        idle = not self.started or (self.idle_age >= 8 and not self.after_flush)
        return dict(d_pkt_o=self.expected_packet(inputs, outputs),
                    link_valid_o=link_valid, link_pc_o=link_pc,
                    pm_req_o=0 if idle else None, pm_addr_o=None)

    def deliver(self, inputs, packet):
        """Record the gap and advance the IF_SEQ packet sequence."""
        length = packet["len"]
        limit = self.gap_limit()
        self.total_bubbles += self.bubbles
        self.total_limits += limit - (0 if self.interior_le else self.carry)
        # IF_LAT_CARRY transfers unused bubbles to exactly one successor.
        self.carry = max(0, limit - self.bubbles) if self.base_gap == 5 and not self.interior_le else 0
        self.interior_le |= self.contains_loop_end(length)
        self.bubbles = 0
        sequential = (self.next_pc + length) & PC_MASK
        if self.remaining_slots:
            self.remaining_slots -= 1
            if self.remaining_slots:
                self.next_pc, self.path, self.base_gap = sequential, "seq", 0
            else:  # IF_LAT_JUMP
                self.next_pc = self.target
                self.path = "jump"
                self.base_gap = 0 if self.four_slots and self.target % 16 == 0 else 5
        elif self.next_pc == inputs["le_i"] and self.loop_count != 1:
            self.next_pc = inputs["ls_i"] & ~1  # IF_ALIGN_ANY
            self.loop_count = (self.loop_count - 1) & COUNT_MASK
            self.path = "loop"  # IF_LAT_ZOL
            self.base_gap = 0 if (self.next_pc | inputs["le_i"]) % 16 == 0 else 5
        else:  # IF_LAT_SEQ
            self.next_pc, self.path, self.base_gap = sequential, "seq", 0

    def flush(self, command):
        self.started = True
        self.rows = {}
        self.pending_row = None
        self.memory_changed = False
        self.held_packet = None
        self.next_pc, self.loop_count = command["pc"], command["lc"]
        self.remaining_slots = command["slots"] if command["jump"] else 0
        self.target = command["target"] if command["jump"] else None
        self.four_slots = command["slots"] == 4
        self.path, self.base_gap = "flush", 2  # IF_LAT_FLUSH
        self.bubbles = -1
        self.carry = self.total_bubbles = self.total_limits = self.waits = self.stays = 0
        self.interior_le = self.staying = False
        self.held_link_pc = None
        slots = self.remaining_slots
        self.link = Link(self.next_pc, slots, slots, tight=slots > 1) if slots else None

    def jump(self, command, packet, ready):
        slots = command["slots"]
        valid = bool(packet["valid"])
        self.remaining_slots = slots - valid
        self.target, self.loop_count = command["target"], command["lc"]
        self.four_slots = slots == 4
        self.held_link_pc = None
        self.link = Link(packet["pc"] if valid else self.next_pc, slots,
                         self.remaining_slots, tight=self.four_slots)
        if slots == 2 and valid:
            self.link.since_penultimate = 1
            self.link.waits = int(not ready)
        if not self.remaining_slots:
            self.next_pc, self.path, self.base_gap = self.target, "jump", 5

    def step(self, inputs, outputs):
        if not inputs["rst_n"]:  # IF_RST
            self.reset()
            self.defined = True
            return
        command = command_addresses(inputs["fcmd_i"])
        ready = inputs["pm_rdy_i"]
        packet = outputs["d_pkt_o"]
        valid = bool(packet["valid"])
        returned_row = self.pending_row
        self.pending_row = outputs["pm_addr_o"] if outputs["pm_req_o"] and ready else None
        if self.started:
            new = self.new_packet(outputs)
            if new:
                self.held_packet = dict(packet)
                self.deliver(inputs, packet)
            elif not valid:
                self.bubbles += 1
            if self.link:
                self.link.age += 1
                self.link.remaining -= bool(new and self.link.remaining)
                if new and self.link.remaining == 1:
                    self.link.since_penultimate = self.link.waits = 0
                if outputs["link_valid_o"] and not self.after_command:
                    self.held_link_pc = outputs["link_pc_o"]
                if self.link.since_penultimate is not None:
                    self.link.since_penultimate += 1
                    self.link.waits += not ready

        zol = (inputs["ls_i"] & ~1, inputs["le_i"])
        quiet = (valid and not inputs["iss_i"] and not command["jump"]
                 and not command["flush"] and not command["set_lc"] and self.previous_zol in (None, zol))
        self.idle_age = self.idle_age + ready if quiet else 0  # IF_REQ_IDLE
        self.previous_zol = zol
        self.after_flush = bool(command["flush"])
        # IF_LINK, IF_SET_LC: only a redirect invalidates the current link.
        self.after_command = bool(command["flush"] or command["jump"])
        if command["flush"]:  # IF_FLUSH takes priority over IF_JUMP.
            self.flush(command)
            return
        if not self.started:
            return
        if inputs["pm_rvalid_i"] and returned_row is not None:
            data = inputs["pm_rdata_i"]
            self.memory_changed |= self.rows.get(returned_row, data) != data
            self.rows[returned_row] = data
        self.waits += not ready
        stay = valid and not inputs["iss_i"]
        self.stays += stay and not self.staying  # IF_LAT_STALL
        self.staying = stay
        if command["jump"]:  # IF_JUMP
            self.jump(command, packet, ready)
        elif command["set_lc"]:  # IF_ZOL_NEW, IF_SET_LC
            self.loop_count = command["lc"]
        if inputs["iss_i"]:
            self.held_packet = None
