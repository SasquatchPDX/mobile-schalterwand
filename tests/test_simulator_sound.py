"""Volume and mute belong to the simulator operator, independent of the board port."""
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch
import struct

from simulator.server import Console
from simulator.jack import samples


@contextmanager
def serving(path, **options):
    with Console(preferences=path, **options) as server:
        thread = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        try:
            yield server.origin + "/preferences"
        finally:
            server.shutdown()
            thread.join()


def preferences(url, data=None, **headers):
    body = json.dumps(data).encode() if data is not None else None
    request = Request(url, body, {"Content-Type": "application/json", **headers})
    with urlopen(request, timeout=5) as response:
        return json.load(response)


class SimulatorSoundTests(unittest.TestCase):
    def test_hourly_clip_is_separate_and_only_announced_in_active_sound_board(self):
        with TemporaryDirectory() as root:
            path = Path(root)
            midnight = path / "midnight.wav"
            midnight.write_bytes(b"midnight")
            special = path / "2342.wav"
            special.write_bytes(b"2342")

            def clips(*, hours, ids):
                hours[0] = midnight
                hours[2342] = special
                ids.extend([7, 42])
                return [path / "left.wav", path / "right.wav"]

            with patch("simulator.server.library", side_effect=clips), \
                    patch("simulator.server.HourlyClock") as clock, \
                    patch("simulator.server.Usage") as usage, serving(path / "prefs") as url:
                board = url.removesuffix("preferences") + "board"
                clock.return_value.due.side_effect = [0, None, 0, 2342, None, 2342, None, 0]
                self.assertNotIn("hour", preferences(board, dict(action="poll")))
                state = preferences(board, dict(action="soundboard", value=True))
                self.assertEqual(state["samples"], 2)
                self.assertNotIn("hour", state)
                hit = preferences(board, dict(action="switch", value=1))
                self.assertEqual(hit["hour"], 0)
                self.assertEqual(usage.return_value.record.call_args.args[1]["clip"],
                                 [7, 42][hit["trigger"]["clip"]])
                self.assertEqual(preferences(board, dict(action="poll"))["hour"], 2342)
                usage.return_value.record.assert_called_once()
                for action in ("poll", "pause", "pause", "link"):
                    self.assertNotIn("hour", preferences(board, dict(action=action)))
                with urlopen(url.removesuffix("preferences") + "hour/0.wav", timeout=5) as reply:
                    self.assertEqual(reply.read(), b"midnight")
                with urlopen(url.removesuffix("preferences") + "hour/2342.wav", timeout=5) as reply:
                    self.assertEqual(reply.read(), b"2342")
                with self.assertRaises(HTTPError) as error:
                    urlopen(url.removesuffix("preferences") + "sample/2.wav", timeout=5)
                self.assertEqual(error.exception.code, 404)
                error.exception.close()

    def test_jack_tone_is_faded_isolated_and_limited(self):
        for selected, channel in enumerate(("SPK_L", "SPK_R")):
            raw = samples(channel, 100)
            self.assertEqual(len(raw), 36000 * 4)
            left, right = zip(*struct.iter_unpack("<hh", raw))
            active = (left, right)[selected]
            self.assertEqual(set((right, left)[selected]), {0})
            self.assertEqual((active[0], active[-1]), (0, 0))
            self.assertTrue(3000 < max(map(abs, active)) <= 3277)
            self.assertEqual(samples(channel, 0), bytes(len(raw)))

    def test_jack_requires_pi_mode_origin_watch_and_volume(self):
        with TemporaryDirectory() as root, patch("simulator.jack.play") as play:
            for enabled in (False, True):
                with serving(Path(root)/"prefs", pi_jack=enabled) as url:
                    origin = url.removesuffix("/preferences")
                    data = dict(channel="SPK_L", volume=10, muted=False)
                    for payload, src, code in (
                        (data, "https://invalid.example", 403),
                        (data, origin, 400),
                        (dict(data, muted=True), origin, 400),
                        (dict(data, volume=0), origin, 400),
                        (dict(data, channel="bad"), origin, 400),
                    ):
                        with self.assertRaises(HTTPError) as error:
                            preferences(origin+"/jack", payload, Origin=src)
                        self.assertEqual(error.exception.code, code if enabled else 403)
                        error.exception.close()
            play.assert_not_called()

    def test_persistent_mute_preserves_volume_across_restarts(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "settings" / "sound.json"
            saved = dict(volume=39, muted=True)
            with serving(path) as url:
                self.assertEqual(preferences(url), dict(volume=65, muted=False))
                self.assertFalse(path.exists())
                self.assertEqual(preferences(url, saved), saved)
            with serving(path) as url:
                self.assertEqual(preferences(url), saved)
                for level in (0, 100):
                    changed = dict(volume=level, muted=False)
                    self.assertEqual(preferences(url, changed), changed)
                    self.assertEqual(json.loads(path.read_text()), changed)
                self.assertEqual(list(path.parent.iterdir()), [path])

    def test_invalid_or_cross_origin_writes_leave_settings_alone(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "sound.json"
            path.write_text("{", encoding="utf-8")
            with serving(path) as url:
                self.assertEqual(preferences(url), dict(volume=65, muted=False))
                saved = dict(volume=30, muted=True)
                preferences(url, saved)
                for bad in ([], {}, dict(volume=20), dict(saved, volume=True),
                            dict(saved, muted=0), dict(saved, volume=-1),
                            dict(saved, volume=101), dict(saved, extra="field")):
                    with self.assertRaises(HTTPError) as error:
                        preferences(url, bad)
                    self.assertEqual(error.exception.code, 400)
                    error.exception.close()
                for payload in (None, dict(volume=90, muted=False)):
                    with self.assertRaises(HTTPError) as error:
                        preferences(url, payload, Origin="https://invalid.example")
                    self.assertEqual(error.exception.code, 403)
                    error.exception.close()
                self.assertEqual(preferences(url), saved)
