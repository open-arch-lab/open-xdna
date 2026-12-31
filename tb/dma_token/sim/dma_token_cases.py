"""Cycle traces and port-level functional coverage for dma_token."""

from itertools import groupby

from dma_token_env import STATIC_INPUTS


RANDOM_BEATS = 10_000
LONG_STALL = 16

# What has to happen, named after the test points of the spec, with a suffix of your own where
# one of them stands for several situations: {"NAME_1_HELD": "what the ports show"}
POINTS = {
    "DTOK_ENV_SET_1": "Issue on the cycle after a transfer and observe the new token",
    "DTOK_ENV_SET_1_MAX_RATE": "Transfer three tokens at two-cycle intervals",
    "DTOK_ENV_STATIC_1_COLUMN": "Observe different columns in valid tokens",
    "DTOK_ENV_STATIC_1_ROW": "Observe different rows in valid tokens",
    "DTOK_ENV_STATIC_1_DIRECTION": "Observe both directions in valid tokens",
    "DTOK_ENV_STATIC_1_CHANNEL": "Observe both channels in valid tokens",
    "DTOK_PEND_1_IMMEDIATE": "Transfer on the first valid cycle and clear the slot",
    "DTOK_PEND_1_LONG_STALL": f"Hold a token for at least {LONG_STALL} cycles before transfer",
    "DTOK_PEND_1_RESET_PENDING": "Reset with a blocked token and observe an empty slot",
    "DTOK_PEND_1_RESET_AND_SET": "Reset and set an empty slot together and observe it stays empty",
    "DTOK_PEND_1_RESET_AND_TAKE": "Handshake during reset and observe an empty slot next",
    "DTOK_PEND_1_RESET_REISSUE": "Discard a blocked token and issue a different CID on reset release",
    "DTOK_PEND_1_READY_WITH_SET": "Ready is high while an empty slot is set; token appears next",
    **{
        f"DTOK_WORD_1_BIT_{bit}": f"Observe both values of CID bit {bit} in valid tokens"
        for bit in range(8)
    },
    "DTOK_WORD_1_CID_ONES_TO_ZERO": "Transfer CID ff then 00 at the minimum separation",
    "DTOK_WORD_1_CID_NOISE_WHILE_HELD": "CID input changes across a stall and the packet is stable",
    "DTOK_WORD_2_PARITY_0": "Observe a valid odd-parity word with parity bit 0",
    "DTOK_WORD_2_PARITY_1": "Observe a valid odd-parity word with parity bit 1",
    "DTOK_DONE_1": "Done is high on the transfer and low once the slot is empty",
    "HS_HOLD_1_SINGLE": "Hold the word across one cycle of low ready before transfer",
    "HS_HOLD_1_MULTIPLE": "Hold the word across multiple blocked cycles before transfer",
    "HS_NO_WAIT_1": f"Valid rises after ready has been low for at least {LONG_STALL} cycles",
    "HS_ORDER_2_VALID_GAP": "Ordered transfers with an extra ready-high idle cycle between them",
    "HS_ORDER_2_READY_GAP": "Ordered transfers with ready withdrawn on the next valid token",
}

EXCLUDED = {
    "HS_HOLD_2": "DTOK_ENV_SET forbids another set while the backpressured token is pending.",
    "HS_ORDER_1": "DTOK_PEND clears the single slot after transfer, so the next cycle has no valid token.",
}


def shuffled_values(rng, width):
    """Draw every value once in a random order before starting another pass."""
    values = list(range(1 << width))
    while True:
        rng.shuffle(values)
        yield from values


def segmented_probability(rng, choices):
    """Keep a probability for a random span, then choose a new one."""
    while True:
        probability = rng.choice(choices)
        for _ in range(rng.randint(12, 64)):
            yield probability


class CompletionSource:
    """Task completion and token wait from CHCT_TOKSET and CHCT_TW."""

    def __init__(self, rng, cid_width):
        self.rng = rng
        self.cid_width = cid_width
        self.cids = shuffled_values(rng, cid_width)
        self.queued_cid = None
        self.waiting_for_done = False

    def drive(self, pending, arrival_probability):
        if self.queued_cid is None and self.rng.random() < arrival_probability:
            self.queued_cid = next(self.cids)
        completing = self.queued_cid is not None and not pending and not self.waiting_for_done
        if completing:
            return {"set_i": 1, "cid_i": self.queued_cid}
        return {"set_i": 0, "cid_i": self.rng.getrandbits(self.cid_width)}

    def advance(self, inputs, outputs):
        if not inputs["rst_n"]:
            self.waiting_for_done = False
            self.queued_cid = None
            return

        if outputs["done_o"]:
            self.waiting_for_done = False
        if inputs["set_i"]:
            self.waiting_for_done = True
            self.queued_cid = None
        elif self.rng.random() < 0.04:
            # CHCT_RST can cancel unfinished work. An issued token is still pending.
            self.queued_cid = None


class PacketSink:
    """Exercise unconstrained ready and the single-source CPKT outlet."""

    def __init__(self, rng):
        self.rng = rng
        self.arbitrated = False
        self.owns_token = False

    def ready(self, downstream_ready):
        # CPKT_OUT gates ready with the registered selection.
        return int(downstream_ready and (not self.arbitrated or self.owns_token))

    def advance(self, inputs, outputs):
        if not inputs["rst_n"]:
            self.arbitrated = self.rng.choice((False, True))
            self.owns_token = False
        elif self.arbitrated:
            token = outputs["tok_o"]
            if not self.owns_token:
                # CPKT_ARB selects the only requesting source for the next cycle.
                self.owns_token = bool(token["tvalid"])
            elif token["tvalid"] and token["tlast"] and inputs["tok_ready_i"]:
                # CPKT_LOCK releases the source after its last word transfers.
                self.owns_token = False


def random_trace(ports, rng):
    """Mix resets, task completions, cancellations and sink backpressure."""
    source = CompletionSource(rng, ports.width(ports.inputs["cid_i"]))
    sink = PacketSink(rng)
    arrivals = segmented_probability(rng, (0.05, 0.25, 0.7, 1.0))
    drainage = segmented_probability(rng, (0.0, 0.07, 0.35, 0.8, 1.0))
    static_values = {
        name: shuffled_values(rng, ports.width(ports.inputs[name])) for name in STATIC_INPUTS
    }
    configuration = None
    configuration_used = False
    previous_was_reset = False
    reset_left = 1

    for beat in range(RANDOM_BEATS):
        if configuration is None or (previous_was_reset and configuration_used):
            configuration = {name: next(values) for name, values in static_values.items()}
            configuration_used = False
        if not reset_left and rng.random() < 0.028:
            reset_left = rng.choice((1, 1, 1, 2, 3))
        rst_n = int(reset_left == 0)

        # pend_o already shows the new cycle before its inputs are driven.
        pending = ports.now()["pend_o"] if beat else 1
        completion = source.drive(pending, next(arrivals))
        inputs = {
            "rst_n": rst_n,
            **configuration,
            **completion,
            "tok_ready_i": sink.ready(rng.random() < next(drainage)),
        }
        outputs = yield inputs
        source.advance(inputs, outputs)
        sink.advance(inputs, outputs)
        configuration_used |= bool(rst_n and outputs["done_o"])
        previous_was_reset = not rst_n
        reset_left = max(0, reset_left - 1)


def directed(ports):
    """Return [(label, trace), ...] for points that random_trace does not reach reliably."""
    return [("overwrite CID at minimum separation", [
        ports.idle(rst_n=0, tok_ready_i=1),
        ports.idle(set_i=1, cid_i=0xff, tok_ready_i=1),
        ports.idle(cid_i=0x00, tok_ready_i=1),
        ports.idle(set_i=1, cid_i=0x00, tok_ready_i=1),
        ports.idle(cid_i=0xff, tok_ready_i=1),
        # End in reset so the random trace can legally start with a different configuration.
        ports.idle(rst_n=0, tok_ready_i=1),
    ])]


class TokenCycle:
    """Pin observations, with the visible word associated with its earlier set."""

    def __init__(self, cycle):
        self.inputs = inputs = cycle["in"]
        outputs = cycle["out"]
        packet = outputs["tok_o"]
        self.reset = not inputs["rst_n"]
        self.ready = bool(inputs["tok_ready_i"])
        self.cid_in = inputs["cid_i"]
        self.pending = bool(outputs["pend_o"])
        self.done = bool(outputs["done_o"])
        self.valid = bool(packet["tvalid"])
        self.last = bool(packet["tlast"])
        self.word = packet["tdata"]
        self.cid_out = self.word & 0xff
        self.empty = not (self.pending or self.done or self.valid or self.last or self.word)
        self.request = bool(inputs["set_i"] and self.empty)
        self.token_visible = False

    def shows_token(self, cid):
        return self.pending and self.valid and self.last and self.cid_out == cid

    @property
    def transfer(self):
        return self.token_visible and self.ready and self.done

    @property
    def blocked(self):
        return self.token_visible and not self.ready and not self.done


def sample_words(beats, hit):
    static_fields = (
        ("COLUMN", "col_i", 21, 7),
        ("ROW", "row_i", 16, 5),
        ("DIRECTION", "mm2s_i", 8, 1),
        ("CHANNEL", "ch_i", 9, 1),
    )
    static_seen = {name: set() for name, *_ in static_fields}
    cid_ones = cid_zeroes = 0
    for beat in beats:
        if not beat.token_visible:
            continue
        for name, port, low, width in static_fields:
            value = (beat.word >> low) & ((1 << width) - 1)
            if value == beat.inputs[port]:
                static_seen[name].add(value)
        cid_ones |= beat.cid_out
        cid_zeroes |= beat.cid_out ^ 0xff
        if beat.word.bit_count() % 2 == 1:
            hit(f"DTOK_WORD_2_PARITY_{beat.word >> 31}")

    for name, values in static_seen.items():
        if len(values) >= 2:
            hit(f"DTOK_ENV_STATIC_1_{name}")
    for bit in range(8):
        if (cid_ones & cid_zeroes) & (1 << bit):
            hit(f"DTOK_WORD_1_BIT_{bit}")


def sample_transitions(beats, hit):
    for previous, beat, following in zip(beats, beats[1:], beats[2:]):
        if beat.transfer and following.empty:
            hit("DTOK_DONE_1")
            if not previous.reset and previous.request:
                hit("DTOK_PEND_1_IMMEDIATE")
            if beat.reset:
                hit("DTOK_PEND_1_RESET_AND_TAKE")

        if beat.reset and following.empty:
            if beat.blocked:
                hit("DTOK_PEND_1_RESET_PENDING")
            if beat.request:
                hit("DTOK_PEND_1_RESET_AND_SET")

        if not beat.reset and beat.request and following.shows_token(beat.cid_in):
            if previous.transfer and not previous.reset:
                hit("DTOK_ENV_SET_1")
            if beat.ready:
                hit("DTOK_PEND_1_READY_WITH_SET")
            if previous.reset and previous.blocked and beat.cid_in != previous.cid_out:
                hit("DTOK_PEND_1_RESET_REISSUE")

        if (beat.blocked and not beat.reset and not following.reset
                and following.token_visible and following.word == beat.word
                and following.cid_in != beat.cid_in):
            hit("DTOK_WORD_1_CID_NOISE_WHILE_HELD")


def sample_stream(beats, hit):
    """Cover lengths and ordering within a span of normal cycles."""
    previous = None
    ready_low_cycles = 0
    stall_cycles = 0
    stalled_word = None
    last_transfer = None
    max_rate_count = 0
    valid_gap = ready_gap = False

    for index, beat in enumerate(beats):
        if beat.blocked:
            if (previous is not None and previous.request
                    and ready_low_cycles >= LONG_STALL):
                hit("HS_NO_WAIT_1")
            if previous is not None and previous.ready:
                ready_gap = True
            stall_cycles = stall_cycles + 1 if stalled_word == beat.word else 1
            stalled_word = beat.word
        elif beat.transfer:
            if stall_cycles and stalled_word == beat.word:
                if stall_cycles == ready_low_cycles == 1:
                    hit("HS_HOLD_1_SINGLE")
                if stall_cycles >= 2:
                    hit("HS_HOLD_1_MULTIPLE")
                if stall_cycles >= LONG_STALL:
                    hit("DTOK_PEND_1_LONG_STALL")

            if last_transfer is not None:
                last_index, last_cid = last_transfer
                if valid_gap:
                    hit("HS_ORDER_2_VALID_GAP")
                if ready_gap:
                    hit("HS_ORDER_2_READY_GAP")
                if index == last_index + 2 and previous.request:
                    max_rate_count += 1
                    if max_rate_count >= 3:
                        hit("DTOK_ENV_SET_1_MAX_RATE")
                    if last_cid == 0xff and beat.cid_out == 0x00:
                        hit("DTOK_WORD_1_CID_ONES_TO_ZERO")
                else:
                    max_rate_count = 1
            else:
                max_rate_count = 1
            last_transfer = index, beat.cid_out
            valid_gap = ready_gap = False
        elif beat.empty and beat.ready and not beat.request:
            valid_gap = True

        if not beat.blocked:
            stall_cycles = 0
            stalled_word = None
        ready_low_cycles = 0 if beat.ready else ready_low_cycles + 1
        previous = beat


def sample(cycles, hit):
    """Call hit(name) for every point that the cycles of one trace meet.

    A cycle is {"label": str, "index": int, "in": inputs, "out": actual outputs}.
    """
    beats = [TokenCycle(cycle) for cycle in cycles]
    # Both traces start with reset. Its power-on outputs can be undefined.
    issued_cid = None
    for beat in beats[1:]:
        beat.token_visible = beat.shows_token(issued_cid)
        if beat.reset or beat.transfer:
            issued_cid = None
        elif beat.request:
            issued_cid = beat.cid_in

    sample_words(beats[1:], hit)
    sample_transitions(beats, hit)
    for reset, span in groupby(beats[1:], key=lambda beat: beat.reset):
        if not reset:
            sample_stream(span, hit)
