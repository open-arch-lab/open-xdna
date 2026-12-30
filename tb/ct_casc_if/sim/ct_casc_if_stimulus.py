"""Pin-level scenarios and constrained random traffic for ct_casc_if."""

import random

from ct_casc_if_model import Model


def read_controls(ports):
    """All SCD controls with a destination, as specified by DEC_SCD and DEC_VSEL."""
    x = ports.names["CT_VF_X"]
    cm = ports.names["CT_VF_CM"]
    encodings = [(x, 12, 3, 0, 0), (cm, 9, 3, 0, 0), (cm, 9, 12, 0, 0),
                 (cm, 9, 15, 0, 1), (cm, 9, 15, 1, 0)]
    return [{"valid": 1, "dst": {"file": file, "idx": idx, "mask": mask}, "zlo": zlo, "zhi": zhi}
            for file, count, mask, zlo, zhi in encodings for idx in range(count)]


class Trace:
    """Keep source words and configuration requests live until their handshakes.

    Use predicted stalls to qualify random advances. Directed advances must be
    legal on the exact requested beat so a scenario cannot silently slide.
    """

    def __init__(self, ports, rng, absent=()):
        self.ports = ports
        self.rng = rng
        self.absent = absent
        self.model = Model(ports)
        self.controls = read_controls(ports)
        self.cycles = []
        self.outputs = {}
        self.held_rx = {}
        self.held_cfg = None
        self.e1_write = False
        self.seq = 0
        self.reset(tile=True)

    def random_packet(self, read_probability=0.5, write_probability=0.5):
        read = self.rng.choice(self.controls) if self.rng.random() < read_probability else None
        return read, self.rng.random() < write_probability

    def cycle(self, *, advance=False, packet=None, rx=(0, 0), ready=(1, 1),
              scd_en=1, mcd_en=1, rst_n=1, tile_rst_n=1, quiesce=0,
              cfg=None, drop_cfg=False, d_control=None, rx_data=None, tx_data=None):
        rng = self.rng
        values = self.ports.noise(rng, rst_n=rst_n, tile_rst_n=tile_rst_n, quiesce_i=quiesce)
        values["scd_i"]["dst"]["file"] = rng.getrandbits(2)
        for side, offer in zip("nw", rx):
            valid, data = f"casc_{side}_valid_i", f"casc_{side}_data_i"
            if side in self.absent:
                values[valid] = 0
            elif tile_rst_n:
                values[valid] = int(side in self.held_rx or offer)
                if side in self.held_rx:
                    values[data] = self.held_rx[side]
                elif offer and rx_data is not None:
                    values[data] = rx_data
        for side, accept in zip("se", ready):
            if side in self.absent:
                values[f"casc_{side}_ready_i"] = 0
            elif accept is not None:
                values[f"casc_{side}_ready_i"] = int(accept)

        if rst_n:
            previous = self.cycles[-1]
            hold = previous["rst_n"] and not previous["pipe_i"]["step"]
            values["scd_en_i"] = previous["scd_en_i"] if hold else scd_en
            if self.e1_write:
                values["mcd_en_i"] = previous["mcd_en_i"] if hold else mcd_en
                if hold:
                    values["data_i"] = previous["data_i"]
                elif tx_data is not None:
                    values["data_i"] = tx_data

        request = cfg
        if tile_rst_n and self.held_cfg is not None:
            assert cfg is None, "the previous configuration request is still live"
            request = self.held_cfg
        if request is not None:
            values["cfg_req_i"] = 1
            values["cfg_we_i"], values["cfg_addr_i"], values["cfg_wdata_i"] = request
        elif tile_rst_n or drop_cfg:
            values["cfg_req_i"] = 0

        outputs = self.model.comb(values)
        allowed = not (quiesce or outputs.get("stall_scd_o") or outputs.get("stall_mcd_o"))
        assert not advance or allowed, f"advance blocked at cycle {len(self.cycles)}"
        step = allowed if advance is None else advance
        issue = step and packet is not None
        values["pipe_i"].update(step=int(step), iss=int(issue))
        if issue:
            read, write = packet
            values["pipe_i"]["seq"] = self.seq
            if read is None:
                values["scd_i"]["valid"] = 0
            else:
                values["scd_i"] = read
            values["mcd_i"] = int(write)
            self.seq = (self.seq + 1) % 16
        elif d_control is not None:
            values["scd_i"], values["mcd_i"] = d_control

        if tile_rst_n and request is not None and self.held_cfg is None:
            write, _, data = request
            if write and (data & 3) != self.model.direction:
                old_side = "w" if self.model.direction & 1 else "n"
                assert not self.model.write_pending
                assert not ((data ^ self.model.direction) & 1 and values[f"casc_{old_side}_valid_i"])
            self.held_cfg = request
        else:
            self.held_cfg = None

        self.held_rx = {
            side: values[f"casc_{side}_data_i"] for side in "nw"
            if tile_rst_n and values[f"casc_{side}_valid_i"] and not outputs[f"casc_{side}_ready_o"]
        }
        if not rst_n:
            self.seq = 0
            self.e1_write = False
        elif step:
            self.e1_write = bool(issue and packet[1])
        self.model.step(values)
        self.cycles.append(values)
        self.outputs = outputs
        return outputs

    def advance(self, count=1, **signals):
        for _ in range(count):
            self.cycle(advance=True, **signals)

    def reset(self, tile=False, quiesce=0, **signals):
        self.cycle(advance=None if self.cycles and self.rng.randrange(2) else False,
                   packet=self.random_packet(),
                   ready=(None, None), rst_n=0, tile_rst_n=int(not tile), quiesce=quiesce, **signals)

    def access(self, write=0, data=None, **signals):
        request = (write, self.model.cfg_offset, self.rng.getrandbits(32) if data is None else data)
        self.cycle(cfg=request, **signals)
        return self.cycle(**signals)

    def soft_reset(self, count):
        """Reset after idle and leave quiesce high through the reset's last beat."""
        assert self.cycle(quiesce=1)["idle_o"]
        for _ in range(count):
            self.reset(quiesce=1)
        self.cycle()


def fifo_boundaries(ports, rng):
    t = Trace(ports, rng)
    rx = (1, 1)
    t.cycle(rx=rx)                                      # Both sources offer before either ready.
    t.cycle(rx=rx)                                      # Empty -> half full.
    t.advance(packet=(t.controls[0], False), rx=rx)      # Half full -> full.
    t.advance(packet=(t.controls[12], False))
    t.advance(packet=(t.controls[-1], False))
    t.advance()
    t.advance(rx=(1, 0))                               # Full, no pop yet.
    t.advance(rx=(1, 0))                               # Full, pop without accepting.
    t.advance(rx=(1, 0))                               # Pop and push with one word resident.
    t.advance(2)                                       # Third read gets the third word.
    t.advance(12)                                      # Expose any extra pop, or nonselected push.
    t.advance(packet=(t.controls[1], False))
    t.advance(6)
    t.cycle()                                          # No fourth word may have survived.
    t.cycle(rx=(1, 0))
    t.cycle()
    t.advance(12)
    return t.cycles


def rx_backpressure(ports, rng, west):
    t = Trace(ports, rng)
    t.access(1, west)
    t.cycle(rx=(1, 1))
    t.cycle(rx=(1, 1))
    for _ in range(8):
        t.cycle(rx=(west, not west))                    # Selected source has no word yet.
    for _ in range(10):
        t.cycle(rx=(1, 1))
    for control in t.controls[:4]:
        t.advance(packet=(control, False), rx=(1, 1))
    t.advance(4, rx=(1, 1))
    t.advance(12)
    return t.cycles


def steady_rate(ports, rng, direction):
    t = Trace(ports, rng)
    t.access(1, direction)
    rx = (0, 1) if direction & 1 else (1, 0)
    patterns = {4: 0, 5: (1 << 512) - 1, 6: 1, 7: 1 << 511}
    for index, control in enumerate(t.controls):
        # Prefill just before the first E5, then replenish each pop.
        t.advance(packet=(control, True), rx=rx if index >= 4 else (0, 0),
                  rx_data=patterns.get(index), tx_data=patterns.get(index))
    for index in range(7):
        t.advance(rx=rx if index < 4 else (0, 0))
    t.advance(12)
    return t.cycles


def interrupted_transfers(ports, rng, direction):
    t = Trace(ports, rng)
    t.access(1, direction)
    pushed = issued = 0
    side = direction & 1
    for _ in range(250):
        offer = pushed < 24 and rng.random() < 0.53
        rx = (0, offer) if side else (offer, 0)
        ready = tuple(rng.random() < 0.69 for _ in range(2))
        packet = (t.controls[issued], True) if issued < 24 else None
        out = t.cycle(advance=None, packet=packet, rx=rx, ready=ready)
        last = t.cycles[-1]
        port = "nw"[side]
        pushed += last[f"casc_{port}_valid_i"] and out[f"casc_{port}_ready_o"]
        issued += last["pipe_i"]["iss"]
        if pushed == issued == 24:
            break
    assert pushed == issued == 24
    for _ in range(16):
        t.cycle(advance=None)
    assert not t.model.fifo and t.model.comb(t.cycles[-1])["idle_o"]
    return t.cycles


def read_arrival(ports, rng, arrival):
    t = Trace(ports, rng)
    t.advance(packet=(t.controls[-1], False))
    for cycle in range(1, max(7, arrival + 2) + 1):
        t.cycle(advance=None, rx=(int(cycle == arrival), 0))
    t.advance(12)
    return t.cycles


def read_backlog(ports, rng, youngest_enabled):
    t = Trace(ports, rng)
    for index in (4, 14, 32):
        t.advance(packet=(t.controls[index], False))
    t.advance(4)
    # Older reads wait in E7/E6 while the newest one first reaches E5.
    t.cycle(scd_en=youngest_enabled)
    t.cycle(rx=(1, 0))
    t.cycle(rx=(1, 0))
    t.cycle()
    t.cycle(rx=(youngest_enabled, 0))
    t.cycle()
    t.advance(12)
    t.advance(packet=(t.controls[0], False))
    t.advance(6)
    t.cycle()                                          # No data left by any of the three reads.
    t.cycle(rx=(1, 0))
    t.cycle()
    t.advance(12)
    return t.cycles


def read_enable_boundary(ports, rng, distance, old):
    t = Trace(ports, rng)
    t.advance(scd_en=old)
    t.advance(packet=(t.controls[-1], False), scd_en=old, rx=(1, 0))
    for beat in range(1, 8):
        # A scalar control write issued at distance D updates crSCDEn after its E1 edge.
        enable = old if beat < distance + 2 else 1 - old
        t.advance(packet=(None, False) if beat <= 4 else None, scd_en=enable)
    sampled_enable = 1 - old if distance == 3 else old
    if sampled_enable:
        t.cycle(rx=(1, 0))
    t.advance(packet=(t.controls[0], False))
    t.advance(12)
    return t.cycles


def read_enable_alternating(ports, rng, first_enable):
    t = Trace(ports, rng)
    for beat in range(12):
        packet = (t.controls[beat * 15], False) if beat < 4 else None
        enable = (first_enable ^ ((beat - 5) & 1)) if 5 <= beat <= 8 else 1
        t.advance(packet=packet, rx=(int(beat in (1, 2)), 0), scd_en=enable)
    t.advance(12)
    return t.cycles


def write_timing(ports, rng, side, wait):
    t = Trace(ports, rng)
    t.access(1, side << 1)
    blocked = (1, 0) if side else (0, 1)
    if wait > 1:
        for _ in range(8):
            t.cycle(ready=blocked)
    t.advance(packet=(None, True), ready=blocked if wait else (1, 1))
    for _ in range(wait):
        t.cycle(ready=blocked)
    t.cycle()                                          # Complete while E1 is held.
    for ready in (blocked, (1, 1), blocked):
        t.cycle(ready=ready)                            # No replay when ready returns.
    t.advance(packet=(None, True))
    t.advance()                                        # Complete and advance in the same beat.
    t.advance(packet=(None, True))
    t.cycle(ready=blocked, mcd_en=0)                   # Discard even though ready is low.
    t.cycle(ready=blocked)
    t.advance(packet=(None, True))
    t.advance()
    t.advance(12)
    return t.cycles


def two_stalls(ports, rng, release):
    t = Trace(ports, rng)
    t.advance(packet=(t.controls[16], False))
    t.advance(5)
    t.advance(packet=(None, True))
    t.cycle(ready=(0, 1))
    t.cycle(ready=(release == "write first", 1), rx=(1, 0))
    t.cycle(ready=(0, 1))
    if release == "read first":
        t.cycle(ready=(0, 1))
    t.advance(packet=(None, True))
    t.advance(12)
    return t.cycles


def config_boundaries(ports, rng):
    t = Trace(ports, rng)
    t.access(0)
    for direction in (1, 3, 2, 0, 3):
        t.access(1, 0xfffffffc | direction)
        t.access(0)
        t.advance(packet=(None, True), rx=(0, 1) if direction & 1 else (1, 0))
        t.advance(packet=(t.controls[direction], False))
        t.advance(12)

    addr = t.model.cfg_offset
    read = (0, addr, rng.getrandbits(32))
    t.cycle(cfg=read)
    t.cycle()
    t.cycle(cfg=read)
    t.reset(tile=True, drop_cfg=True)                  # Read ACK coincides with first reset.
    t.access(0)
    t.access(1, 3)
    t.reset(tile=True, cfg=(1, addr, 3))                # Held request at reset immediately after ACK.
    t.access(0)
    t.cycle()
    t.cycle(cfg=(1, addr, 3))
    t.reset(tile=True, drop_cfg=True)                  # Write ACK coincides with first reset.
    t.access(0)

    t.cycle(rst_n=0, rx=(1, 0))                        # Receive on the old direction.
    t.cycle(cfg=(1, addr, 3), rst_n=0, rx=(0, 1))       # The new source starts waiting.
    t.cycle(rst_n=0, rx=(0, 1))                        # New direction and ACK.
    t.access(0, rst_n=0)
    for control in t.controls[:2]:
        t.advance(packet=(control, True))
    t.advance(12)

    # Cross a direction write with occupied RX storage and a live soft reset.
    t.cycle(rx=(0, 1))
    t.cycle(rx=(0, 1))
    t.cycle(quiesce=1)
    t.cycle(quiesce=1, rst_n=0, cfg=(1, addr, 0))
    # Core control is ignored here while the tile configuration write is accepted.
    t.cycles[-1].update(pipe_i={"step": 1, "iss": 1, "seq": 15},
                        scd_i=t.controls[0] | {"dst": t.controls[0]["dst"] | {"mask": 0}})
    t.cycle(quiesce=1, rst_n=0)
    t.cycle(quiesce=1, rst_n=0, cfg=read)
    t.cycle(quiesce=1, rst_n=0)
    t.cycle()
    for index, control in enumerate(t.controls[-3:]):
        t.advance(packet=(control, True), rx=(int(index == 2), 0))
    t.advance(12)

    t.advance(cfg=(1, addr, 2), packet=(None, True))   # Issue alongside the accepted write.
    t.advance(ready=(0, 1))                            # E1 uses the new direction in the ACK beat.
    t.advance(packet=(t.controls[0], False))
    t.advance(6)
    t.cycle(cfg=(1, addr, 3), rx=(0, 1))                # E7 waits while the input changes.
    t.cycle()                                          # The waiting west source can now transfer.
    t.cycle()                                          # SCD still stalls in the beat it pops.
    t.advance(12)
    return t.cycles


def full_pipeline(ports, rng, hold, reset_tile):
    t = Trace(ports, rng)
    for index in range(11):
        t.advance(packet=(t.controls[index], bool(index & 1)), scd_en=0)
    for _ in range(hold):
        t.cycle(scd_en=0)
    if reset_tile is not None:
        t.reset(tile=reset_tile)
        t.advance(12)
        t.access()
        t.advance(packet=(t.controls[-1], True), rx=(1, 0))
        t.advance(12)
    else:
        t.advance(12, scd_en=0)
    for control in t.controls[10:14]:
        t.advance(packet=(control, True), scd_en=0)
        t.advance(scd_en=0)
    t.advance(12, scd_en=0)
    return t.cycles


def reset_at_stage(ports, rng, stage, tile):
    t = Trace(ports, rng)
    t.access(1, 3)
    t.advance(packet=(t.controls[stage], True), rx=(0, 1))
    if stage != 1:
        t.advance(rx=(0, 1))
        t.advance(stage - 2)
    # A held stage on each side of the reset edge. At E1 the write is still live.
    if stage == 1:
        t.cycle(ready=(1, 0), rx=(0, 1))
    t.reset(tile=tile)
    t.advance(12)
    t.access()
    fresh_side = (1, 0) if tile else (0, int(stage >= 6 or stage == 1))
    t.advance(packet=(t.controls[-stage], True), rx=fresh_side)
    t.advance(12)
    if not tile and stage < 6:
        t.advance(packet=(t.controls[-1], False))       # Read the second retained word.
        t.advance(12)
    return t.cycles


def quiesce_read(ports, rng, stage, arrival):
    t = Trace(ports, rng)
    t.advance(packet=(t.controls[stage], False))
    for _ in range(stage - 1):
        t.advance()
    if arrival == "buffered":
        t.cycle(rx=(1, 0))                              # Keep the read in its current stage.
    t.cycle(quiesce=1, rx=(int(arrival == "new"), 0))
    t.cycle(quiesce=1, rx=(int(arrival == "buffered"), 0))
    t.access(quiesce=1)                                 # Tile port remains live while quiesced.
    if arrival == "late":
        for _ in range(18):
            t.cycle(quiesce=1)
        t.cycle(quiesce=1, rx=(1, 0))
    t.soft_reset(4 if stage & 1 else 6)
    kept = 1 if stage >= 5 or arrival != "buffered" else 2
    for index in range(kept):
        t.advance(packet=(t.controls[-1 - index], True))
    t.advance(12)
    return t.cycles


def quiesce_after_pop(ports, rng):
    t = Trace(ports, rng)
    t.cycle()
    t.advance(packet=(t.controls[-1], False), rx=(1, 0))
    t.advance(5)
    t.cycle(quiesce=1, rx=(1, 0))
    t.soft_reset(4)
    t.advance(packet=(t.controls[0], False))
    t.advance(12)
    return t.cycles


def quiesce_write(ports, rng, phase):
    t = Trace(ports, rng)
    t.advance(packet=(None, True))
    if phase in ("waiting", "sent", "handshake"):
        t.cycle(ready=(phase == "sent", 0))
    t.cycle(quiesce=1, mcd_en=int(phase != "discard"), ready=(phase == "handshake", 1))
    for index in range(20):
        t.cycle(quiesce=1, ready=(int(index == 19), 0))
    t.soft_reset(6)
    t.advance(packet=(None, True))
    t.advance(12)
    return t.cycles


def tile_reset_while_quiescing(ports, rng, read_phase):
    t = Trace(ports, rng)
    t.access(1, 3)
    if read_phase != "no_read":
        t.advance(packet=(t.controls[-1], False), rx=(0, read_phase == "read_before_writeback"))
        t.advance(5)
    # Keep the write unaccepted so idle stays low even after quiesce is sampled.
    t.advance(packet=(None, True), ready=(1, 0))
    for _ in range(3):
        t.cycle(quiesce=1, rx=(0, 1), ready=(1, 0))
    for _ in range(4):
        t.cycle(rst_n=0, tile_rst_n=0, quiesce=1, ready=(1, 0))

    # Issue a fresh read/write and request a direction readback on the release beat.
    t.advance(packet=(t.controls[0], True), rx=(1, 0), cfg=(0, t.model.cfg_offset, 0))
    t.advance(12)
    return t.cycles


def neighbor_absent(ports, rng, west_east):
    t = Trace(ports, rng, absent="we" if west_east else "ns")
    t.access(1, 3 if west_east else 0)
    t.advance(packet=(None, True))
    for _ in range(20):
        t.cycle()
    t.reset()
    t.advance(packet=(t.controls[-1], False))
    t.advance(6)
    for _ in range(20):
        t.cycle()
    t.reset()
    t.advance(packet=(t.controls[0], True))
    t.advance(12, scd_en=0, mcd_en=0)
    return t.cycles


def all_controls(ports, rng):
    t = Trace(ports, rng)
    for write in (False, True):
        for control in [None, *t.controls]:
            t.advance(packet=(control, write), scd_en=0, mcd_en=int(write))
    t.advance(12, scd_en=0)

    # Present active D controls for a long time without issuing, including during drain.
    for beat in range(24):
        t.cycle(advance=bool(beat & 1), d_control=(t.controls[beat], 1))
    t.advance(packet=(t.controls[0], True), rx=(1, 0))
    t.advance(12)
    return t.cycles


def external_holds(ports, rng):
    t = Trace(ports, rng)
    for index in range(30):
        t.advance(packet=(t.controls[index], True), scd_en=0)
        for _ in range(rng.randrange(4)):
            t.cycle(scd_en=0)
    t.advance(12, scd_en=0)
    return t.cycles


def enable_after_hold(ports, rng):
    t = Trace(ports, rng)
    t.cycle()
    t.advance(packet=(t.controls[0], False), rx=(1, 0), scd_en=0)
    t.advance(packet=(t.controls[-1], False), scd_en=0)
    t.advance(3, scd_en=0)
    t.cycle(scd_en=0)
    t.cycle(scd_en=0)
    t.advance(scd_en=0)
    t.advance(12)
    return t.cycles


def directed(ports):
    """Return labeled traces, each beginning with a tile reset."""
    rng = random.Random(1)
    traces = [
        ("FIFO boundaries", fifo_boundaries(ports, rng)),
        ("configuration and reset boundaries", config_boundaries(ports, rng)),
        ("every decoded control", all_controls(ports, rng)),
        ("quiesce after a pop before writeback", quiesce_after_pop(ports, rng)),
        ("quiesce before a delayed E7 response", quiesce_read(ports, rng, 7, "late")),
        ("independent pipeline holds", external_holds(ports, rng)),
        ("read enable changes after a held E5", enable_after_hold(ports, rng)),
    ]
    for direction in (0, 3):
        traces.append((f"continuous transfers direction {direction}", steady_rate(ports, rng, direction)))
        traces.append((f"interrupted transfers direction {direction}", interrupted_transfers(ports, rng, direction)))
    for arrival in (4, 5, 6, 7, 8, 10):
        traces.append((f"input handshake {arrival} cycles after issue", read_arrival(ports, rng, arrival)))
    for distance in (3, 4):
        for old in (0, 1):
            traces.append((f"enable write at distance {distance} from {old}",
                           read_enable_boundary(ports, rng, distance, old)))
    for first in (0, 1):
        traces.append((f"alternating read enables from {first}", read_enable_alternating(ports, rng, first)))
        traces.append((f"queued reads, youngest enable {first}", read_backlog(ports, rng, first)))
    for side in (0, 1):
        traces.append((f"both sources offer through full FIFO, direction {side}",
                       rx_backpressure(ports, rng, side)))
        for wait in (0, 1, 5):
            traces.append((f"write direction {side}, wait {wait}", write_timing(ports, rng, side, wait)))
        traces.append((f"missing neighbors {side}", neighbor_absent(ports, rng, side)))
    for release in ("write first", "read first", "same cycle"):
        traces.append((f"both stalls, release {release}", two_stalls(ports, rng, release)))
    for hold in (1, 4):
        for tile in (None, False, True):
            traces.append((f"full pipeline hold {hold}, reset tile {tile}", full_pipeline(ports, rng, hold, tile)))
    for stage in range(1, 12):
        for tile in (False, True):
            traces.append((f"reset at E{stage}, tile {tile}", reset_at_stage(ports, rng, stage, tile)))
    for stage in range(1, 8):
        for arrival in ("new", "buffered"):
            traces.append((f"quiesce read at E{stage}, data {arrival}", quiesce_read(ports, rng, stage, arrival)))
    for phase in ("waiting", "new", "sent", "discard", "handshake"):
        traces.append((f"quiesce write {phase}", quiesce_write(ports, rng, phase)))
    for phase in ("waiting_read", "read_before_writeback", "no_read"):
        traces.append((f"tile reset while quiescing: {phase}", tile_reset_while_quiescing(ports, rng, phase)))
    return traces


def random_trace(ports, rng):
    """Independent arrival, issue, enable and ready profiles with arbitrary reset edges."""
    t = Trace(ports, rng)
    quiescing = False
    reset_left = 0
    for index in range(8191):
        arrival = (0.93, 0.12, 0.6, 0.32)[index // 113 % 4]
        read_rate = (0.3, 0.92, 0.15, 0.76, 0.52)[index // 149 % 5]
        read_enable = (0.95, 0.2, 0.72)[index // 227 % 3]
        ready_prob = (0.17, 0.96, 0.55, 0.8)[index // 173 % 4]
        rx = tuple(rng.random() < arrival for _ in range(2))
        ready = tuple(rng.random() < ready_prob for _ in range(2))
        if reset_left:
            t.reset(tile=rng.random() < 0.2, quiesce=1, rx=rx)
            reset_left -= 1
            continue
        if quiescing and not t.cycles[-1]["rst_n"]:
            quiescing = False
        elif quiescing and t.outputs["idle_o"] and rng.random() < 0.25:
            reset_left = rng.randint(4, 8) - 1
            t.reset(tile=rng.random() < 0.2, quiesce=1, rx=rx)
            continue
        elif not quiescing:
            if rng.random() < 0.016:
                t.reset(tile=rng.random() < 0.55, rx=rx)
                continue
            quiescing = rng.random() < 0.009

        cfg = None
        if t.held_cfg is None and rng.random() < 0.23:
            data = rng.getrandbits(32)
            direction = t.model.direction
            selected = direction & 1
            old_valid = rx[selected] or "nw"[selected] in t.held_rx
            write = bool(rng.randrange(2))
            if write and data & 3 != direction and (
                t.model.write_pending or ((data ^ direction) & 1 and old_valid)
            ):
                write = False
            cfg = (int(write), t.model.cfg_offset, data)

        packet = t.random_packet(read_rate, 0.58) if rng.random() < 0.85 else None
        t.cycle(advance=None if rng.random() < 0.84 else False, packet=packet, rx=rx, ready=ready,
                scd_en=int(rng.random() < read_enable), mcd_en=int(rng.random() < 0.79),
                quiesce=int(quiescing), cfg=cfg)

    # Finish a soft reset if the final random beat fell in its waiting window.
    if reset_left:
        for _ in range(reset_left):
            t.reset(quiesce=1)
        t.cycle()
    elif quiescing:
        t.cycle(quiesce=1)
        t.cycle(quiesce=1)
        t.soft_reset(4)
    return t.cycles


def startup_violation(ports):
    """Attempt a core-only reset before the first valid tile reset."""
    rng = random.Random(3)
    before_reset = ports.noise(rng, rst_n=1, tile_rst_n=1, quiesce_i=0, cfg_req_i=0)
    before_reset["pipe_i"] = {"step": 0, "iss": 0, "seq": 0}
    first_reset = before_reset | {"rst_n": 0, "violation": "CASC_ENV_RST"}
    t = Trace(ports, rng)
    t.advance()
    t.access()
    return [before_reset, first_reset, before_reset, *t.cycles]


def violations(ports):
    """Break one assumption per trace, with a tile reset to recover defined outputs."""
    rng = random.Random(2)
    traces = []

    def finish(t, rule, reset_left=0, **changes):
        t.cycles[-1].update(violation=rule, **changes)
        for _ in range(reset_left):
            t.reset(quiesce=1)
        t.cycle()
        t.access()
        t.reset(tile=True)
        t.cycle()
        t.access()
        traces.append((rule, t.cycles))

    t = Trace(ports, rng)
    t.cycle(quiesce=1)
    t.cycle(quiesce=1, rst_n=0)
    finish(t, "CASC_ENV_READY", reset_left=3, ready_tracks_valid=True,
           undefined_now=("stall_mcd_o",))

    t = Trace(ports, rng)
    t.cycle()
    t.cycle()
    finish(t, "CASC_ENV_RST", tile_rst_n=0)

    t = Trace(ports, rng)
    t.cycle()
    t.cycle(cfg=(1, t.model.cfg_offset, 3))
    finish(t, "CASC_ENV_DIR", casc_n_valid_i=1)

    t = Trace(ports, rng)
    t.cycle()
    finish(t, "PIPE_ENV_STEP", pipe_i={"step": 0, "iss": 1, "seq": 0},
           scd_i=t.controls[0], mcd_i=0)

    t = Trace(ports, rng)
    t.advance(packet=(t.controls[0], False))
    control = t.controls[0] | {"dst": t.controls[0]["dst"] | {"mask": 0}}
    finish(t, "PIPE_ENV_CTL", scd_i=control)

    t = Trace(ports, rng)
    t.advance(packet=(None, True))
    t.cycle(ready=(0, 1))
    t.cycle(ready=(0, 1))
    finish(t, "PIPE_ENV_OPND", data_i=t.cycles[-1]["data_i"] ^ 1,
           undefined_now=("casc_s_data_o", "casc_e_data_o", "casc_s_valid_o",
                          "casc_e_valid_o", "stall_mcd_o"))

    t = Trace(ports, rng)
    t.cycle(quiesce=1)
    t.cycle()
    finish(t, "PIPE_ENV_QUIESCE")

    t = Trace(ports, rng)
    t.advance(packet=(None, True))
    t.cycle(quiesce=1, ready=(0, 1))
    t.cycle(quiesce=1, rst_n=0, ready=(0, 1))
    finish(t, "PIPE_ENV_QUIESCE", reset_left=3)

    t = Trace(ports, rng)
    t.cycle(quiesce=1)
    for _ in range(4):
        t.reset(quiesce=1)
    t.reset()                                          # Quiesce falls on the last reset beat.
    finish(t, "PIPE_ENV_QUIESCE")

    t = Trace(ports, rng)
    t.cycle(rx=(1, 0))
    t.cycle()
    finish(t, "HS_HOLD", casc_n_valid_i=0)

    t = Trace(ports, rng)
    t.cycle(rx=(1, 0))
    finish(t, "HS_NO_WAIT", valid_tracks_ready=True)

    t = Trace(ports, rng)
    t.cycle(cfg=(0, t.model.cfg_offset, rng.getrandbits(32)))
    t.cycle()
    finish(t, "CFG_ENV_HOLD", cfg_req_i=0)

    t = Trace(ports, rng)
    t.cycle(cfg=(0, t.model.cfg_offset, rng.getrandbits(32)))
    accepted = len(t.cycles) - 1
    finish(t, "CFG_ENV_ADDR", cfg_addr_i=t.model.cfg_offset + 1)
    t.cycles[accepted + 1]["cfg_addr_i"] = t.model.cfg_offset + 1
    return traces
