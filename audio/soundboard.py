"""Private Sound Board library. Only preparation needs ffmpeg and NumPy."""
import hashlib
import json
from pathlib import Path
import subprocess
import wave

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "sounds"
CACHE = ROOT / "audio/.cache/soundboard"
RATE = 48000


def render(source, dest):
    import numpy as np

    raw = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(source), "-map", "0:a:0",
        "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-",
    ])
    data = np.frombuffer(raw, dtype="<f4")
    peak = np.max(np.abs(data), initial=0)
    if not np.isfinite(peak) or peak < 1e-6:
        raise ValueError(f"No usable signal in {source}")
    # Trim leading silence so a dial feels immediate. Retain the attack.
    start = int(np.argmax(np.abs(data) > peak * .015))
    data = data[max(0, start - RATE // 100):]
    rms = np.sqrt(np.mean(data ** 2))
    data = data * min(.8 / peak, .12 / rms)
    fade = np.linspace(0, 1, min(RATE // 200, len(data) // 2))
    if len(fade):
        data[:len(fade)] *= fade
        data[-len(fade):] *= fade[::-1]
    temp = dest.with_suffix(".tmp")
    with wave.open(str(temp), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        out.writeframes((data * 32767).astype("<i2").tobytes())
    temp.replace(dest)


def prepare(sources=SOURCES, cache=CACHE):
    cache.mkdir(parents=True, exist_ok=True)
    index = {}
    for path in sorted(sources.rglob("*")):
        if (path.suffix.lower() not in {".mp3", ".wav"} or not path.is_file()
                or not path.resolve().is_relative_to(sources.resolve())):
            continue
        filename = hashlib.sha256(path.read_bytes()).hexdigest() + ".wav"
        if not (cache / filename).is_file():
            render(path, cache / filename)
        index[path.relative_to(sources).as_posix()] = filename
    if len(set(index.values())) < 2:
        raise ValueError("Sound Board needs at least two distinct MP3 or WAV files under sounds/")
    temp = cache / "index.tmp"
    temp.write_text(json.dumps(index, indent=2), encoding="utf-8")
    temp.replace(cache / "index.json")
    return library(cache)


def library(cache=CACHE):
    index = cache / "index.json"
    if not index.is_file():
        return []
    files = []
    for name in dict.fromkeys(json.loads(index.read_text(encoding="utf-8")).values()):
        path = cache / name
        if (path.parent == cache and path.suffix == ".wav" and path.is_file()
                and path.resolve().parent == cache.resolve()):
            files.append(path)
    return files


def load(path):
    import numpy as np

    with wave.open(str(path)) as clip:
        if (clip.getnchannels(), clip.getsampwidth(), clip.getframerate()) != (1, 2, RATE):
            raise ValueError(f"Rebuild Sound Board cache for {path.name}")
        return np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2").astype("f") / 32768


if __name__ == "__main__":
    print(f"Prepared {len(prepare())} distinct clips without playback.")
