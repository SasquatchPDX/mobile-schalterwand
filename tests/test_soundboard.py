import unittest
import tempfile
from pathlib import Path
from core.usage import Usage
from contextlib import nullcontext
from unittest.mock import MagicMock, Mock, patch

from app import sound_board
from audio.soundboard import library, load
from core.soundboard import Clicks, SoundBoard
from simulator.board import Board
from tests.test_panel import report, wire

try:
    import numpy as np
    from audio.stereo import Stereo
except ImportError:
    np = None


class SoundBoardTests(unittest.TestCase):
    def test_usage(self):
        with tempfile.TemporaryDirectory() as folder:
            usage = Usage("panel", Path(folder))
            usage.record("R01", dict(clip=0, pan=-1))
            usage.record("R12", None)
            header, first, second = usage.path.read_text().splitlines()
            self.assertEqual(header, "utc,elapsed_ms,mode,dial,clip,pan")
            self.assertTrue(first.endswith(",panel,R01,1,-1.000"))
            self.assertTrue(second.endswith(",panel,R12,,"))

    def test_shuffle_including_boundaries(self):
        board = SoundBoard(60)
        clips = [board.click("R01")["clip"] for _ in range(600)]
        for i in range(0, len(clips), 60):
            self.assertEqual(set(clips[i:i+60]), set(range(60)))
        self.assertTrue(all(a != b for a, b in zip(clips, clips[1:])))

    def test_reports_only_trigger_fresh_stable_changes(self):
        clicks = Clicks()
        frame = dict.fromkeys(range(1, 13), "Down")
        for _ in range(3):
            self.assertEqual(clicks.feed(frame), [])
        for pos in ("Up", "Invalid", "Invalid", "Down", "Up"):
            frame[4] = pos
            self.assertEqual(clicks.feed(frame), [])
        self.assertEqual(clicks.feed(frame), ["R01"])
        frame[9] = frame[7] = "Left or Right"
        self.assertEqual(clicks.feed(frame), [])
        self.assertEqual(set(clicks.feed(frame)), {"R12", "R06"})
        self.assertEqual(clicks.feed(frame), [])

    def test_four_virtual_stops_no_blackout_or_replayed_events(self):
        board = Board(samples=60)
        board.control("soundboard", True)
        for n in range(1, 13):
            for _ in range(4):
                board.control("switch", n)
                state = board.state()
                self.assertEqual(state["trigger"]["dial"], f"R{n:02}")
                self.assertEqual(state["events"], [])
                self.assertIsNone(board.state()["trigger"])
            self.assertEqual(board.panel.rotaries[n-1].value, 0)
        board.control("pause")
        board.control("switch", 1)
        self.assertIsNone(board.state()["trigger"])
        board.control("soundboard", False)
        self.assertEqual(board.state()["active"], 1)
        board.control("switch", 1)
        self.assertEqual(board.state()["phase"], "ORIENTATION")


@unittest.skipIf(np is None, "Install NumPy for stereo playback")
class StereoTests(unittest.TestCase):
    def test_native_session_with_fake_uno_and_stereo_device(self):
        mixer = Stereo([np.ones(512, dtype="f")] * 2, .06)
        link = Mock()
        link.read.side_effect = [wire(report(on)) for on in ([], [], [4], [4], [4], [4, 9], [4, 9])]
        args = Mock(mock=False, device=5, gain=None, swap=False, port=None, lamp_serial=None)
        # Stop on the eighth poll, after two distinct switch changes.
        commands = iter([""] * 7 + ["q"])
        with patch("app.keyboard", return_value=nullcontext(commands.__next__)), \
                patch("core.usage.Usage"), \
                patch("app.find_uno", return_value=Mock(device="virtual")), \
                patch("app.open_port", return_value=nullcontext(link)), \
                patch("audio.soundboard.library", return_value=["a", "b"]), \
                patch("audio.stereo.stream", return_value=(mixer, MagicMock(active=True))), \
                patch("builtins.print"):
            sound_board(args)
        link.write.assert_not_called()
        self.assertEqual([(e["dial"], e["pan"]) for e in mixer.events], [("R01", -1), ("R12", 1)])

    def test_front_layout_and_constant_power(self):
        board = SoundBoard(2)
        samples = [np.ones(512, dtype="f")] * 2
        out = np.empty((512, 2), dtype="f")
        for swap in (False, True):
            mixer = Stereo(samples, .06, swap)
            right = []
            for n in range(1, 13):
                mixer.events.append(board.click(f"R{n:02}"))
                mixer.fill(out, 512, None, None)
                np.testing.assert_allclose(np.linalg.norm(out, axis=1), .06, atol=1e-7)
                right.append(out[0, 0 if swap else 1])
            self.assertEqual(right[:4], right[4:8])
            for row in (right[:4], right[8:]):
                self.assertAlmostEqual(row[0], 0)
                self.assertTrue(row[0] < row[1] < row[2] < row[3])
                self.assertAlmostEqual(row[3], .06)
            self.assertLess(right[9], right[1])
            self.assertGreater(right[10], right[2])

    def test_retrigger_polyphony_limit_and_mute(self):
        mixer = Stereo([np.ones(48000, dtype="f")] * 2, .12)
        board = SoundBoard(2)
        out = np.empty((512, 2), dtype="f")
        for n in range(300):
            mixer.events.append(board.click(f"R{1+n%12:02}"))
        mixer.fill(out, 512, None, None)
        self.assertEqual(len(mixer.active), 4)
        self.assertLessEqual(abs(out).max(), .120001)
        mixer.muted = True
        mixer.fill(out, 512, None, None)
        mixer.muted = False
        mixer.fill(out, 512, None, None)
        self.assertFalse(out.any())

    def test_private_library_when_installed(self):
        files = library()
        if not files:
            self.skipTest("No local Sound Board cache")
        self.assertGreater(len(files), 1)
        for path in files:
            data = load(path)
            self.assertGreater(abs(data).max(), 0)
            self.assertLessEqual(abs(data).max(), .80001)
            self.assertEqual((data[0], data[-1]), (0, 0))
