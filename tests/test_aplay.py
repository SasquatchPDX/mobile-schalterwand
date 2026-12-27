"""Use a fake aplay process, never an actual speaker."""
from contextlib import nullcontext
import subprocess
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, Mock, patch

import app
try:
    import numpy as np
    from audio.stereo import LiveSettings, PiJack, Stereo
except ImportError:
    np = None


@unittest.skipIf(np is None, "Install NumPy to test Pi stereo output")
class PiJackTests(unittest.TestCase):
    def test_live_gain_and_swap_during_a_clip(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "settings.json"
            settings = LiveSettings(path, .10, False)
            mixer = Stereo([np.ones(1440, dtype="f")], .10, pi_output=True)
            block = np.empty((480, 2), dtype="f")
            mixer.events.append(dict(dial="R01", pan=-1, clip=0))
            mixer.fill(block, 480, None, None)
            np.testing.assert_allclose(block[0], [.10, 0])
            path.write_text('{"gain":0.18,"swap":true}')
            settings.poll(mixer)
            mixer.fill(block, 480, None, None)
            np.testing.assert_allclose(block[0], [0, .18])
            path.unlink()
            settings.due = 0
            settings.poll(mixer)
            mixer.fill(block, 480, None, None)
            np.testing.assert_allclose(block[0], [.1, 0])

    def test_pi_higher_gain_ramps_and_limits_peaks(self):
        mixer = Stereo([np.full(48000, .1, dtype="f"), np.ones(480, dtype="f")],
                       1.0, pi_output=True)
        out = np.empty((480, 2), dtype="f")
        mixer.events.append(dict(dial="R01", pan=-1, clip=0))
        mixer.fill(out, 480, None, None)
        self.assertAlmostEqual(out[0, 0], .016)
        for _ in range(99):
            mixer.fill(out, 480, None, None)
        self.assertAlmostEqual(out[-1, 0], .1 * 10 ** (4 / 20))
        mixer.events.append(dict(dial="R01", pan=-1, clip=1))
        mixer.fill(out, 480, None, None)
        self.assertGreater(np.max(abs(out)), .59)
        self.assertLessEqual(np.max(abs(out)), .600001)
        self.assertLess(np.max(abs(out)) * 10 ** (4 / 20), 1)
        with self.assertRaises(ValueError):
            Stereo([], 1.01, pi_output=True)

    def setUp(self):
        self.proc = Mock()
        self.proc.poll.return_value = None
        self.mixer = Stereo([np.ones(480, dtype="f")], .06)
        fake = patch("audio.stereo.subprocess.Popen", return_value=self.proc)
        self.spawn = fake.start()
        self.addCleanup(fake.stop)

    def test_persistent_pcm_and_broken_pipe(self):
        self.mixer.events.append(dict(dial="R01", pan=-1, clip=0))
        self.proc.stdin.write.side_effect = [1920, BrokenPipeError()]
        with PiJack(self.mixer) as output:
            output.worker.join(timeout=1)
            self.assertFalse(output.active)
        self.spawn.assert_called_once()
        cmd = self.spawn.call_args.args[0]
        for flag, value in (("-D", "hw:Headphones,0"), ("-r", "48000"), ("-f", "S16_LE"), ("-c", "2")):
            self.assertEqual(cmd[cmd.index(flag) + 1], value)
        data = np.frombuffer(self.proc.stdin.write.call_args_list[0].args[0], dtype="<i2")
        self.assertTrue((data[::2] == int(.06 * 32767)).all())
        self.assertFalse(data[1::2].any())
        self.proc.stdin.close.assert_called_once()

    def test_stalled_reader_terminates_without_blocking_keyboard(self):
        blocked = threading.Event()
        release = threading.Event()
        def write(data):
            blocked.set()
            release.wait(2)
            return len(data)
        self.proc.stdin.write.side_effect = write
        self.proc.wait.side_effect = [subprocess.TimeoutExpired("aplay", .3), 0]
        self.proc.kill.side_effect = release.set
        with PiJack(self.mixer) as output:
            self.assertTrue(blocked.wait(1))
            self.assertTrue(output.active)
            output.progress -= 2
            self.assertFalse(output.active)
        self.proc.kill.assert_called_once()
        self.assertFalse(output.worker.is_alive())

    def test_explicit_route_bypasses_portaudio(self):
        with patch("sys.argv", ["app.py", "soundboard", "--mock", "--pi-jack", "--swap"]), \
                patch("app.sys.stdin.isatty", return_value=True), \
                patch("app.keyboard", return_value=nullcontext(lambda: "q")), \
                patch("core.usage.Usage"), patch("audio.soundboard.library", return_value=["a", "b"]), \
                patch("audio.stereo.pi_jack", return_value=(self.mixer, MagicMock(active=True))) as jack, \
                patch("audio.stereo.stream") as stream, patch("app.route.resolve") as resolve:
            app.main()
        jack.assert_called_once_with(["a", "b"], .06, True)
        stream.assert_not_called()
        resolve.assert_not_called()
