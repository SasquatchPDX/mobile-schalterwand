"""Optional UD1 pulse feedback, sharing the scanner's one serial reader."""
import random
import time

from core.soundboard import lamp_for
from hardware.lamps import front_order
from hardware.uno import STATE


class ClickLamps:
    """Only for an explicitly approved, serial-matched UD1 panel.

    The firmware ends pulses after 250 ms, including when the host disconnects.
    Never queue delayed flashes or retransmit an unacknowledged pulse.
    """
    def __init__(self, link, clock=time.monotonic, *, random_lamps=False, lamp_pairs=False):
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
        if self.phase != "idle" or self.clock() < self.next_start:
            return
        channel = self.channels[int(lamp_for(dial)[1:]) - 1]
        if self.idle[channel - 1] == "0":
            self._pulse(channel)

    def tick(self):
        """Called after dial changes on fresh scanner frames only."""
        self.check()
        if not self.random_lamps or self.phase != "idle" or self.clock() < self.next_start:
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
        self.channel = channel
        if channel in self.remaining:
            self.remaining.remove(channel)
        self.pulsing = [channel]
        if self.lamp_pairs and self.idle.count("0") >= 2:
            self.pulsing.append(partner if partner is not None else self._pick(exclude=channel))
        self.targets = " ".join(map(str, self.pulsing))
        verb = "PAIR" if len(self.pulsing) == 2 else "PULSE"
        command = f"UD1 {verb} {self.targets}\n".encode("ascii")
        self.phase = "ack"
        if self.link.write(command) != len(command):
            raise ConnectionError("Incomplete UD1 pulse command. Check lamp state.")
        self.deadline = self.clock() + 1
        # Leave USB scheduling margin above the pair firmware's 1600 ms limit.
        self.next_start = self.clock() + (1.62 if self.lamp_pairs else 1.6)
