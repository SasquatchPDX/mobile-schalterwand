"""Optional UD1 pulse feedback, sharing the scanner's one serial reader."""
import random
import time

from core.soundboard import lamp_for
from hardware.lamps import front_order
from hardware.uno import STATE


class ClickLamps:
    """Only for an explicitly approved, serial-matched UD1 panel.

    The firmware ends pulses within 250 ms, including when the host disconnects.
    Never queue delayed flashes or retransmit an unacknowledged pulse.
    """
    def __init__(self, link, clock=time.monotonic, *, random_lamps=False, lamp_pairs=False,
                 lamp_chase=False, lamp_burst=False, lamp_quads=False):
        self.link = link
        self.link.write_timeout = .1
        self.channels = front_order()
        self.clock = clock
        self.idle = None
        self.phase = "waiting"
        self.deadline = clock() + 9
        self.next_start = 0
        self.random_lamps = random_lamps
        self.lamp_pairs = lamp_pairs
        self.lamp_chase = lamp_chase
        self.lamp_burst = lamp_burst
        self.lamp_quads = lamp_quads
        self.sweep = []
        self.follow = None
        self.recent = {}
        self.dial_hint = None
        self.rhythm = []
        self.beat = 0
        self.remaining = []
        self.channel = None
        self.completed = 0

    def check(self):
        if self.clock() >= self.deadline:
            raise ConnectionError(f"UD1 lamp status timed out ({self.phase}). Check panel and restart.")

    def receive(self, line):
        self.check()
        match = STATE.fullmatch(line)
        waiting = match and match[1] == b"????????" and match[2] == b"0"
        if self.phase == "waiting" and waiting:
            command = b"UD1 SCAN\n"
            self.phase = "scan ack"
            if self.link.write(command) != len(command):
                raise ConnectionError("Incomplete UD1 scanner command.")
            self.deadline = self.clock() + 1
            return
        if self.phase == "scan ack":
            if waiting:
                return
            if line != b"UD1 OK SCAN":
                raise ConnectionError(f"Unexpected UD1 scanner reply: {line!r}")
            self.phase = "scan status"
            return
        if self.phase == "ack":
            # An unchanged heartbeat may already have been in flight when
            # the pulse was sent. It cannot acknowledge or extend the request.
            if match and match[2] == b"1" and match[1].decode("ascii") == self.idle:
                return
            if line != f"UD1 OK {self.targets} P".encode():
                raise ConnectionError(f"Unexpected UD1 pulse reply: {line!r}")
            self.phase = "pulse"
            return
        if not match or match[2] != b"1":
            raise ConnectionError(f"Expected UD1 scanner status, got {line!r}")
        modes = match[1].decode("ascii")
        if self.idle is None:
            if "0" not in modes or set(modes) - {"0", "-"}:
                raise ConnectionError("Expected idle UD1 scanner with enabled lamp channels.")
            self.idle = modes
        if self.phase == "pulse":
            expected = list(self.idle)
            for n in self.pulsing:
                expected[n - 1] = "P"
            if modes != "".join(expected):
                raise ConnectionError("UD1 did not confirm the requested lamp pulse.")
            self.phase = "return to idle"
            return
        if modes != self.idle:
            raise ConnectionError("UD1 lamp state changed or did not return to idle.")
        if self.phase == "return to idle":
            self.completed += 1
            if self.completed <= 8:
                print(f"UD1 confirmed pulse and return to idle on {self.targets}", flush=True)
        self.phase = "idle"
        self.deadline = self.clock() + 1.5

    def click(self, dial):
        self.check()
        channel = self.channels[int(lamp_for(dial)[1:]) - 1]
        if self.lamp_burst or (self.lamp_chase and self.idle == "00000000"):
            # Bias the next beat only. Never replay a queue of old turns.
            self.dial_hint = (channel, self.clock() + .86)
            return
        if self.phase != "idle" or self.clock() < self.next_start:
            return
        if self.idle[channel - 1] == "0":
            self._pulse(channel)

    def tick(self):
        """Called after dial changes on fresh scanner frames only."""
        self.check()
        if not self.random_lamps or self.phase != "idle":
            return
        if self.lamp_burst:
            if self.idle != "00000000":
                raise ConnectionError("Short pulses require all eight commissioned lamps.")
            if self.clock() >= self.next_start:
                if self.lamp_quads:
                    self._quads()
                else:
                    self._burst()
            return
        if self.lamp_chase and self.idle == "00000000":
            self._chase()
            return
        if self.clock() < self.next_start:
            return
        if self.lamp_pairs and self.idle == "00000000":
            # Two independent patterns with periods of 2/4/8 and 3/6 beats.
            # Each beat uses one channel from each disjoint group.
            if not self.rhythm:
                a, b, c, d, e, f, g, h = random.sample(self.channels, 8)
                self.rhythm = [(a, b, a, c, a, b, a, d), (e, f, g, e, f, h)]
            first, second = self.rhythm
            self._pulse(first[self.beat % 8], second[self.beat % 6])
            self.beat = (self.beat + 1) % 24
        else:
            self._pulse(self._pick())

    def _quads(self):
        # Two four-lamp accents per phrase. The extra pair at the end
        # lets different lamps take the next accent without retriggering.
        now = self.clock()
        available = [n for n in self.channels if now >= self.recent.get(n, 0)]
        if len(available) < 2:
            return
        count = 4 if self.beat in (0, 3) and len(available) >= 4 else 2
        targets = random.sample(available, count)
        if self.dial_hint:
            target, until = self.dial_hint
            self.dial_hint = None
            if now <= until and target in available and target not in targets:
                targets[0] = target
        self._send("QUAD" if count == 4 else "DUO", targets)
        if self.beat in (2, 5, 6):
            self.next_start = self.clock() + .82
        self.beat = (self.beat + 1) % 7

    def _burst(self):
        # Front positions, independent of the reversed controller numbering.
        if not self.sweep:
            inward = [(0, 7), (1, 6), (2, 5), (3, 4)]
            crossing = [(0, 4), (1, 5), (2, 6), (3, 7)]
            zigzag = [(0, 5), (2, 7), (3, 6), (1, 4)]
            jumps = random.sample(range(8), 8)
            scatter = list(zip(jumps[::2], jumps[1::2]))
            groups = [inward, zigzag, crossing, scatter]
            random.shuffle(groups)
            for group in groups:
                self.sweep.extend(group if random.getrandbits(1) else group[::-1])
        a, b = self.sweep.pop(0)
        now = self.clock()
        first = self._choose(self.channels[a], now)
        second = self._choose(self.channels[b], now, first)
        self._send("DUO", [first, second])
        # A longer fourth beat frees extra channels for the next formation.
        # Otherwise the per-lamp cooldown forces the same four pairs forever.
        if len(self.sweep) % 4 == 0:
            self.next_start = self.clock() + .82

    def _chase(self):
        now = self.clock()
        if self.follow:
            due, channel = self.follow
            if now < due:
                return
            self.follow = None
            if now <= due + .09:
                self._send("NEXT", [self._choose(channel, now)])
            return
        if now < self.next_start:
            return
        if not self.sweep:
            # Sweep out and back, then break up the pattern with a shuffled pass.
            row = self.channels
            shuffled = random.sample(row, 8)
            for order, accent in ((row, row[3:5]), (row[::-1], row[2:6:3]),
                                  (shuffled, [row[0], row[-1]])):
                self.sweep.extend((order[i], order[i + 1], False) for i in range(0, 8, 2))
                self.sweep.append((*accent, True))
        first, second, together = self.sweep.pop(0)
        first = self._choose(first, now)
        if together:
            self._send("PAIR", [first, self._choose(second, now, first)])
        else:
            self._send("STEP", [first])
            self.follow = self.clock() + .80, second

    def _choose(self, preferred, now, exclude=None):
        available = [n for n in self.channels if n != exclude and now >= self.recent.get(n, 0)]
        if self.dial_hint:
            target, until = self.dial_hint
            self.dial_hint = None
            if now <= until and target in available:
                return target
        return preferred if preferred in available else random.choice(available)

    def _pick(self, exclude=None):
        if not self.remaining:
            self.remaining = [n for n in self.channels if self.idle[n - 1] == "0"]
            random.shuffle(self.remaining)
            if self.remaining[-1] == self.channel:
                self.remaining[0], self.remaining[-1] = self.remaining[-1], self.remaining[0]
        if exclude in self.remaining:
            self.remaining.remove(exclude)
        return self.remaining.pop()

    def _pulse(self, channel, partner=None):
        if channel in self.remaining:
            self.remaining.remove(channel)
        pulsing = [channel]
        if self.lamp_pairs and self.idle.count("0") >= 2:
            pulsing.append(partner if partner is not None else self._pick(exclude=channel))
        self._send("PAIR" if len(pulsing) == 2 else "PULSE", pulsing)

    def _send(self, verb, pulsing):
        self.pulsing = pulsing
        self.channel = pulsing[0]
        self.targets = " ".join(map(str, pulsing))
        command = f"UD1 {verb} {self.targets}\n".encode("ascii")
        self.phase = "ack"
        if self.link.write(command) != len(command):
            raise ConnectionError("Incomplete UD1 pulse command. Check lamp state.")
        self.deadline = self.clock() + 1
        # Leave USB scheduling margin above the pair firmware's 1600 ms limit.
        if verb in ("TAP", "DUO", "QUAD"):
            self.next_start = self.clock() + .42
        elif verb != "NEXT":
            self.next_start = self.clock() + (1.62 if self.lamp_pairs else 1.6)
        for n in pulsing:
            self.recent[n] = self.clock() + 1.62
