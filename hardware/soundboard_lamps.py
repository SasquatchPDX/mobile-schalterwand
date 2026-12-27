"""Optional UD1 pulse feedback, sharing the scanner's one serial reader."""
import time

from core.soundboard import lamp_for
from hardware.lamps import front_order
from hardware.uno import STATE


class ClickLamps:
    """Only for an explicitly approved, serial-matched UD1 panel.

    The firmware ends pulses after 250 ms, including when the host disconnects.
    Never queue delayed flashes or retransmit an unacknowledged pulse.
    """
    def __init__(self, link, clock=time.monotonic):
        self.link = link
        self.link.write_timeout = .1
        self.channels = front_order()
        self.clock = clock
        self.idle = None
        self.phase = "waiting"
        self.deadline = clock() + 9
        self.next_start = 0

    def check(self):
        if self.clock() >= self.deadline:
            raise ConnectionError(f"UD1 lamp status timed out ({self.phase}). Check panel and restart.")

    def receive(self, line):
        self.check()
        match = STATE.fullmatch(line)
        if self.phase == "ack":
            # An unchanged heartbeat may already have been in flight when
            # the pulse was sent. It cannot acknowledge or extend the request.
            if match and match[2] == b"1" and match[1].decode("ascii") == self.idle:
                return
            if line != f"UD1 OK {self.channel} P".encode():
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
            i = self.channel - 1
            if modes != self.idle[:i] + "P" + self.idle[i+1:]:
                raise ConnectionError("UD1 did not confirm the requested lamp pulse.")
            self.phase = "return to idle"
            return
        if modes != self.idle:
            raise ConnectionError("UD1 lamp state changed or did not return to idle.")
        self.phase = "idle"
        self.deadline = self.clock() + 1.5

    def click(self, dial):
        self.check()
        if self.phase != "idle" or self.clock() < self.next_start:
            return
        self.channel = self.channels[int(lamp_for(dial)[1:]) - 1]
        if self.idle[self.channel - 1] != "0":
            return
        command = f"UD1 PULSE {self.channel}\n".encode("ascii")
        self.phase = "ack"
        if self.link.write(command) != len(command):
            raise ConnectionError("Incomplete UD1 pulse command. Check lamp state.")
        self.deadline = self.clock() + 1
        self.next_start = self.clock() + 1.6
