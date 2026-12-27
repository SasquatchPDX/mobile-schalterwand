import json
from pathlib import Path
import tempfile
import time
import unittest

from audio.soundboard import CLOCK_FOLDER, library
from core.soundboard import HourlyClock


class HourTests(unittest.TestCase):
    def test_reserved_folder_is_not_interactive(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            entries = {"a.wav": "a.wav"}
            for name in [f"{h:02}" for h in range(24)] + ["2342", "bvg"]:
                entries[f"{CLOCK_FOLDER}/{name}.mp3"] = f"{name}.wav"
            entries["copy.mp3"] = "04.wav"
            entries["b.wav"] = "b.wav"
            for name in entries.values():
                (cache / name).touch()
            (cache / "index.json").write_text(json.dumps(entries))
            hours, ids = {}, []
            self.assertEqual(library(cache, hours=hours, ids=ids), [cache / "a.wav", cache / "b.wav"])
            self.assertEqual(ids, [0, 27])
            self.assertEqual(hours, {h: cache / f"{h:02}.wav" for h in range(24)})

    def test_only_on_the_hour_including_midnight(self):
        clock = HourlyClock()
        for hour in range(24):
            stamp = time.mktime((2026, 12, 27, hour, 0, 0, 0, 0, -1))
            self.assertIsNone(clock.due(stamp - 1))
            self.assertEqual(clock.due(stamp), hour)
            self.assertIsNone(clock.due(stamp + .2))
            self.assertIsNone(clock.due(stamp + 4))
            self.assertIsNone(HourlyClock().due(stamp + 5))
            self.assertIsNone(clock.due(stamp + 1800))

    def test_hour_voice_survives_dial_activity_and_respects_mute(self):
        try:
            import numpy as np
            from audio.stereo import Stereo
        except ImportError:
            self.skipTest("NumPy required")
        mixer = Stereo([np.ones(4800, dtype="f")], .1, swap=True)
        out = np.empty((480, 2), dtype="f")
        mixer.announcements.append(np.ones(4800, dtype="f") * .25)
        mixer.fill(out, 480, None, None)
        np.testing.assert_allclose(out[:, 0], out[:, 1])
        self.assertGreater(out[0, 0], 0)
        for i in range(8):
            mixer.events.append(dict(dial=str(i), pan=-1, clip=0))
        for _ in range(3):
            mixer.fill(out, 480, None, None)
        self.assertIsNotNone(mixer.voice)
        self.assertAlmostEqual(mixer.dial_level, .2)
        mixer.muted = True
        mixer.fill(out, 480, None, None)
        self.assertIsNone(mixer.voice)
        self.assertFalse(out.any())
