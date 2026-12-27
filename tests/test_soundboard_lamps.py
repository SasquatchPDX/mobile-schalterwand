import unittest

from simulator.board import Board


class SoundBoardLampTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.board = Board(lambda: self.now, samples=60)
        self.board.control("speed", 12)
        self.board.control("soundboard", True)

    def lit(self, *command):
        if command:
            self.board.control(*command)
        self.state = self.board.state()
        return [lamp["id"] for lamp in self.state["lamps"] if lamp["lit"]]

    def test_all_dials_single_pulse_and_wall_clock_expiry(self):
        self.assertEqual(self.lit(), [])
        for dial, lamp in enumerate((1, 4, 5, 8, 2, 4, 5, 7, 2, 3, 6, 7), 1):
            expected = [f"L{lamp:02}"]
            self.assertEqual(self.lit("switch", dial), expected)
            self.now += .125
            self.assertEqual(self.lit("poll"), expected)
            self.now += .125
            self.assertEqual(self.lit("poll"), [])
            self.now += 1.75

    def test_cooldown_drops_extra_pulses_but_keeps_audio(self):
        self.assertEqual(self.lit("switch", 1), ["L01"])
        self.now = .1
        self.assertEqual(self.lit("switch", 4), ["L01"])
        self.assertEqual(self.state["trigger"]["dial"], "R04")
        self.now = 1.59
        self.assertEqual(self.lit("switch", 4), [])
        self.now = 1.6
        self.assertEqual(self.lit("poll"), [])
        self.assertEqual(self.lit("switch", 4, "back"), ["L08"])

    def test_pause_reset_disconnect_and_mission_switch(self):
        for action in ("pause", "link", "reset"):
            self.now += 2
            self.assertEqual(self.lit("switch", 2), ["L04"])
            self.assertEqual(self.lit(action), [])
            if action != "reset":
                self.assertEqual(self.lit(action), [])
        self.assertEqual(self.lit("soundboard", False), ["L01", "L08"])

    def test_manual_overrides_take_priority(self):
        self.lit("lamp", "L01", {"mode": "off"})
        self.lit("lamp", "L08", {"mode": "on"})
        self.assertEqual(self.lit("switch", 1), ["L08"])
        self.now += 2
        self.assertEqual(self.lit("switch", 2), ["L04", "L08"])
