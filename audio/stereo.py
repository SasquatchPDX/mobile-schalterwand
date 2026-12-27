"""Play prepared mono samples at constant power between the two grilles."""
from collections import deque
import math

import numpy as np

from audio.soundboard import RATE, load


class Stereo:
    def __init__(self, clips, gain, swap=False):
        if not 0 < gain <= .20:
            raise ValueError("Choose a gain above zero and at most 0.20")
        self.clips = clips
        self.gain = gain
        self.swap = swap
        self.events = deque(maxlen=12)
        self.active = {}
        self.muted = False
        self.fade = np.linspace(1, 0, RATE // 200, dtype="f")[:, None]

    def fill(self, output, frames, time_info, status):
        output.fill(0)
        if self.muted:
            self.events.clear()
            self.active.clear()
            return
        for _ in range(len(self.events)):
            event = self.events.popleft()
            dial = event["dial"]
            if dial in self.active or len(self.active) >= 4:
                old, gains = self.active.pop(dial if dial in self.active else next(iter(self.active)))
                n = min(len(old), frames, len(self.fade))
                output[:n] += old[:n, None] * gains * self.fade[:n]
            angle = (event["pan"] + 1) * math.pi / 4
            gains = np.array([math.cos(angle), math.sin(angle)], dtype="f")
            self.active[dial] = self.clips[event["clip"]], gains[::-1] if self.swap else gains
        for dial, (clip, gains) in list(self.active.items()):
            n = min(frames, len(clip))
            output[:n] += clip[:n, None] * gains
            if n == len(clip):
                del self.active[dial]
            else:
                self.active[dial] = clip[n:], gains
        np.clip(output, -1, 1, out=output)
        output *= self.gain


def stream(files, device, gain, swap):
    import sounddevice as sd

    if device < 0 or sd.query_devices(device, "output")["max_output_channels"] < 2:
        raise ValueError("Sound Board requires a stereo output")
    mixer = Stereo([load(path) for path in files], gain, swap)
    return mixer, sd.OutputStream(device=device, samplerate=RATE, channels=2, dtype="float32",
                                  blocksize=512, latency="low", callback=mixer.fill)
