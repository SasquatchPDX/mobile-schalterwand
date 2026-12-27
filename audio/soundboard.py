"""Private Sound Board library. Only preparation needs ffmpeg and NumPy."""
import hashlib
import json
import math
from pathlib import Path
import subprocess
import wave

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "sounds"
CACHE = ROOT / "audio/.cache/soundboard"
RATE = 48000
TARGET_LUFS = -16
RENDER_VERSION = "mono48-lufs16-v1"
CLOCK_FOLDER = "uhrzeitATthe right timr"


def _process(data, filters, *output):
    return subprocess.run([
        "ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-f", "f32le",
        "-ar", str(RATE), "-ac", "1", "-i", "-", "-af", filters, *output,
    ], input=data.astype("<f4", copy=False).tobytes(), capture_output=True, check=True)


def measure(data):
    """Integrated loudness and true peak. Repeat only for sub-400 ms metering."""
    import numpy as np

    if len(data) < RATE * .4:
        data = np.tile(data, math.ceil(RATE * .4 / len(data)))
    result = _process(data, "loudnorm=I=-16:TP=-2:LRA=11:print_format=json", "-f", "null", "-")
    values = json.loads(result.stderr[result.stderr.rindex(b"{"):])
    return float(values["input_i"]), float(values["input_tp"])


def normalize(data):
    """Measure first, then apply constant gain and limit only peaks that need it."""
    import numpy as np

    loudness, peak = measure(data)
    if not math.isfinite(loudness):
        raise ValueError("No measurable loudness")
    gain = TARGET_LUFS - loudness
    result = data
    # Leave headroom for resampling and quantization. High crest-factor clips
    # may need a second adjustment after the look-ahead limiter has acted.
    for _ in range(3):
        if peak + gain <= -2:
            break
        filtered = _process(
            result * 10 ** (gain / 20),
            "aresample=192000,alimiter=limit=0.75:attack=3:release=45:level=0:latency=1,aresample=48000",
            "-f", "f32le", "-",
        )
        result = np.frombuffer(filtered.stdout, dtype="<f4").copy()
        result[0] = result[-1] = 0
        loudness, peak = measure(result)
        gain = TARGET_LUFS - loudness
    return result * 10 ** (min(gain, -2 - peak) / 20)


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
    data = data[max(0, start - RATE // 100):].copy()
    fade = np.linspace(0, 1, min(RATE // 200, len(data) // 2))
    if len(fade):
        data[:len(fade)] *= fade
        data[-len(fade):] *= fade[::-1]
    data = normalize(data)
    temp = dest.with_suffix(".tmp")
    with wave.open(str(temp), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        out.writeframes((data * 32767).astype("<i2").tobytes())
    temp.replace(dest)


def prepare(sources=SOURCES, cache=CACHE):
    cache.mkdir(parents=True, exist_ok=True)
    version = cache / "render-version.txt"
    rebuild = not version.is_file() or version.read_text() != RENDER_VERSION
    index = {}
    for path in sorted(sources.rglob("*")):
        if (path.suffix.lower() not in {".mp3", ".wav"} or not path.is_file()
                or not path.resolve().is_relative_to(sources.resolve())):
            continue
        filename = hashlib.sha256(path.read_bytes()).hexdigest() + ".wav"
        if rebuild or not (cache / filename).is_file():
            render(path, cache / filename)
        index[path.relative_to(sources).as_posix()] = filename
    if len(set(index.values())) < 2:
        raise ValueError("Sound Board needs at least two distinct MP3 or WAV files under sounds/")
    temp = cache / "index.tmp"
    temp.write_text(json.dumps(index, indent=2), encoding="utf-8")
    temp.replace(cache / "index.json")
    version.write_text(RENDER_VERSION)
    return library(cache)


def library(cache=CACHE, *, hours=None, ids=None):
    """Return only dial samples. Keep original one-based CSV numbering via ids."""
    index = cache / "index.json"
    if not index.is_file():
        return []
    files = []
    entries = json.loads(index.read_text(encoding="utf-8"))
    reserved = {}
    for source, name in entries.items():
        folder, _, filename = source.partition("/")
        if folder.casefold() == CLOCK_FOLDER.casefold():
            reserved[filename.lower()] = name
    clock_files = set(reserved.values())
    valid = {}
    for name in dict.fromkeys(entries.values()):
        path = cache / name
        if (path.parent == cache and path.suffix == ".wav" and path.is_file()
                and path.resolve().parent == cache.resolve()):
            valid[name] = path
            if name in clock_files:
                continue
            if ids is not None:
                ids.append(len(valid) - 1)
            files.append(path)
    if hours is not None:
        for hour in (*range(24), 2342):
            name = reserved.get(f"{hour:02}.mp3")
            if name in valid:
                hours[hour] = valid[name]
    return files


def load(path):
    import numpy as np

    with wave.open(str(path)) as clip:
        if (clip.getnchannels(), clip.getsampwidth(), clip.getframerate()) != (1, 2, RATE):
            raise ValueError(f"Rebuild Sound Board cache for {path.name}")
        return np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2").astype("f") / 32768


if __name__ == "__main__":
    prepare()
    hours = {}
    print(f"Prepared {len(library(hours=hours))} dial sounds and {len(hours)} scheduled announcements.")
