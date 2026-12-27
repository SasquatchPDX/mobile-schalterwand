import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import wave

from audio import soundboard

try:
    import numpy as np
except ImportError:
    np = None


@unittest.skipUnless(np is not None and shutil.which("ffmpeg"), "Offline renderer requires NumPy and FFmpeg")
class NormalizationTests(unittest.TestCase):
    def test_short_and_high_crest_clips(self):
        rate = soundboard.RATE
        with TemporaryDirectory() as folder:
            path = Path(folder)
            for frames, level in ((rate // 10, .03), (rate, .05)):
                source, dest = path / "source.wav", path / "result.wav"
                signal = level * np.sin(2 * np.pi * 440 * np.arange(frames) / rate)
                if frames == rate:
                    signal[rate // 2] = .95
                with wave.open(str(source), "wb") as out:
                    out.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                    out.writeframes((signal * 32767).astype("<i2").tobytes())
                original = source.read_bytes()
                soundboard.render(source, dest)
                self.assertEqual(source.read_bytes(), original)
                clip = soundboard.load(dest)
                self.assertEqual(len(clip), frames)
                self.assertEqual((clip[0], clip[-1]), (0, 0))
                loudness, peak = soundboard.measure(clip)
                self.assertAlmostEqual(loudness, -16, delta=.15)
                self.assertLessEqual(peak, -1.5)

    def test_cache_version_rebuilds_once_without_changing_names(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            cache = root / "cache"
            source = root / "sounds"
            source.mkdir()
            for name in ("left.wav", "right.mp3"):
                (source / name).write_bytes(name.encode())
            with patch.object(soundboard, "render", side_effect=lambda src, dest: dest.touch()) as render:
                files = soundboard.prepare(source, cache)
                (cache / "render-version.txt").write_text("old")
                self.assertEqual(files, soundboard.prepare(source, cache))
                self.assertEqual(files, soundboard.prepare(source, cache))
                self.assertEqual(render.call_count, 4)
