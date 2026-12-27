"""Play prepared mono samples at constant power between the two grilles."""
from collections import deque
import math
import subprocess
import threading
import time

import numpy as np

from audio.soundboard import RATE, load


class Stereo:
    def __init__(self, clips, gain, swap=False, *, pi_output=False):
        maximum = 1.0 if pi_output else .20
        if not 0 < gain <= maximum:
            raise ValueError(f"Choose a gain above zero and at most {maximum:.2f}")
        self.clips = clips
        self.gain = gain
        self.ramp = np.linspace(.16, gain, RATE // 4, dtype="f") if gain > .20 else None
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
        output *= self.gain
        if self.gain > .20:
            if self.ramp is not None and np.any(output):
                n = min(len(self.ramp), frames)
                output[:n] *= self.ramp[:n, None] / self.gain
                self.ramp = self.ramp[n:] if n < len(self.ramp) else None
            # Linked soft limiting keeps stereo balance and the 0.20 peak ceiling.
            peaks = np.max(np.abs(output), axis=1, keepdims=True)
            excess = np.maximum(peaks - .15, 0)
            output *= (.15 + .05 * np.tanh(excess / .05)) / np.maximum(peaks, .15)
        else:
            np.clip(output, -self.gain, self.gain, out=output)


def stream(files, device, gain, swap):
    import sounddevice as sd

    if device < 0 or sd.query_devices(device, "output")["max_output_channels"] < 2:
        raise ValueError("Sound Board requires a stereo output")
    mixer = Stereo([load(path) for path in files], gain, swap)
    return mixer, sd.OutputStream(device=device, samplerate=RATE, channels=2, dtype="float32",
                                  blocksize=512, latency="low", callback=mixer.fill)


class PiJack:
    """Keep the serial loop independent of ALSA and any blocked pipe writes."""
    def __init__(self, mixer):
        self.mixer = mixer
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self._write, name="aplay", daemon=True)

    def __enter__(self):
        self.process = subprocess.Popen(
            ["aplay", "-q", "-D", "hw:Headphones,0", "-t", "raw", "-r", str(RATE),
             "-c", "2", "-f", "S16_LE", "--period-time=10000", "--buffer-time=40000"],
            stdin=subprocess.PIPE, bufsize=0,
        )
        self.progress = time.monotonic()
        self.worker.start()
        return self

    @property
    def active(self):
        return (self.worker.is_alive() and self.process.poll() is None
                and time.monotonic() - self.progress < 1)

    def _write(self):
        frames = RATE // 100
        block = np.empty((frames, 2), dtype="f")
        # Prime three periods, then pace at 10 ms. Never fill a large OS
        # pipe with stale audio or try to catch up after a long suspension.
        due = time.monotonic() - .02
        reported_signal = False
        try:
            while not self.stop.is_set():
                self.mixer.fill(block, frames, None, None)
                data = (block * 32767).astype("<i2").tobytes()
                if self.process.stdin.write(data) != len(data):
                    return
                if not reported_signal and np.max(np.abs(block)) > .005:
                    reported_signal = True
                    print("Sound Board sent non-silent stereo samples to the Pi jack.", flush=True)
                self.progress = time.monotonic()
                due = max(due + frames / RATE, self.progress - .02)
                self.stop.wait(max(0, due - self.progress))
        except OSError:
            return  # The host notices the ended worker and closes the panel.

    def __exit__(self, *exc):
        self.stop.set()
        # Stop the reader first so even a stalled write wakes up.
        if self.process.poll() is None:
            self.process.terminate()
        try:
            self.process.wait(timeout=.3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=1)
        finally:
            self.worker.join(timeout=.3)
            self.process.stdin.close()


def pi_jack(files, gain, swap):
    mixer = Stereo([load(path) for path in files], gain, swap, pi_output=True)
    return mixer, PiJack(mixer)
