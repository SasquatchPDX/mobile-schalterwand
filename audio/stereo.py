"""Play prepared mono samples at constant power between the two grilles."""
from collections import deque
import json
import math
from pathlib import Path
import subprocess
import threading
import time

import numpy as np

from audio.soundboard import RATE, load


class LiveSettings:
    """Optional Pi overrides. Read only on change, outside the audio thread."""
    def __init__(self, path, gain, swap):
        self.path = Path(path).expanduser()
        self.defaults = gain, swap
        self.last = None
        self.due = 0

    def poll(self, mixer):
        now = time.monotonic()
        if now < self.due:
            return
        self.due = now + .5
        try:
            try:
                stamp = self.path.stat().st_mtime_ns
            except FileNotFoundError:
                stamp = None
            if stamp == self.last:
                return
            self.last = stamp
            data = {} if stamp is None else json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
            gain = data.get("gain", self.defaults[0])
            swap = data.get("swap", self.defaults[1])
            if type(gain) not in (int, float) or not 0 < gain <= 1 or type(swap) is not bool:
                raise ValueError("Expected gain in (0, 1] and boolean swap")
            mixer.pending = gain, swap
            print(f"Live Pi audio gain={gain} swap={swap}", flush=True)
        except (OSError, ValueError) as error:
            print(f"Keeping last audio settings: {error}", flush=True)


class Stereo:
    def __init__(self, clips, gain, swap=False, *, pi_output=False):
        maximum = 1.0 if pi_output else .20
        if not 0 < gain <= maximum:
            raise ValueError(f"Choose a gain above zero and at most {maximum:.2f}")
        self.clips = clips
        self.pending = None
        self.gain = .16
        self._level(gain)
        self.swap = swap
        self.events = deque(maxlen=12)
        self.announcements = deque(maxlen=1)
        self.voice = None
        self.dial_level = 1.
        self.active = {}
        self.muted = False
        self.fade = np.linspace(1, 0, RATE // 200, dtype="f")[:, None]

    def _level(self, gain):
        # On the Pi, add up to 4 dB of make-up gain across the upper fader range.
        # At 100% the hardware mixer adds another 4 dB. A 0.60 digital peak
        # then reaches 0.95 of full scale, including that hardware gain.
        makeup_db = 4 * max(0., gain - .20) / .80
        previous = self.gain
        self.gain = gain * 10 ** (makeup_db / 20)
        self.ramp = np.linspace(previous, self.gain, RATE, dtype="f") if self.gain > previous and gain > .20 else None

    def fill(self, output, frames, time_info, status):
        if self.pending is not None:
            gain, self.swap = self.pending
            self.pending = None
            self._level(gain)
        output.fill(0)
        if self.muted:
            self.events.clear()
            self.active.clear()
            self.announcements.clear()
            self.voice = None
            self.dial_level = 1.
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
            self.active[dial] = self.clips[event["clip"]], gains
        for dial, (clip, gains) in list(self.active.items()):
            n = min(frames, len(clip))
            output[:n] += clip[:n, None] * gains
            if n == len(clip):
                del self.active[dial]
            else:
                self.active[dial] = clip[n:], gains
        # A separate centered voice cannot be evicted by rapid dial changes.
        if self.announcements:
            self.voice = self.announcements.popleft()
        if self.voice is not None or self.dial_level < 1:
            target = .20 if self.voice is not None else 1.
            speed = .025 if self.voice is not None else .20
            step = frames / (RATE * speed)
            level = self.dial_level + max(-step, min(step, target - self.dial_level))
            output *= np.linspace(self.dial_level, level, frames, dtype="f")[:, None]
            self.dial_level = level
            if self.voice is not None:
                n = min(frames, len(self.voice))
                output[:n] += self.voice[:n, None] * .70710678
                self.voice = self.voice[n:] if n < len(self.voice) else None
        if self.swap:
            output[:] = output[:, ::-1].copy()
        output *= self.gain
        if self.gain > .20:
            if self.ramp is not None and np.any(output):
                n = min(len(self.ramp), frames)
                output[:n] *= self.ramp[:n, None] / self.gain
                self.ramp = self.ramp[n:] if n < len(self.ramp) else None
            # Link the two channels so an overlapping hit cannot move the stereo image.
            peaks = np.max(np.abs(output), axis=1, keepdims=True)
            excess = np.maximum(peaks - .40, 0)
            output *= (.40 + .20 * np.tanh(excess / .20)) / np.maximum(peaks, .40)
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
