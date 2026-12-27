"""Synthetic UD1 traffic only. No USB device is opened."""
import unittest
from unittest.mock import Mock, call

from hardware.panel import Reports
from hardware.soundboard_lamps import ClickLamps
from tests.test_panel import report, wire


IDLE = b"UD1 STATE 00000000 1 0000"
LEFT = b"UD1 STATE 0000000P 1 0100"
ACK = b"UD1 OK 8 P"


class ClickLampTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.link = Mock()
        self.link.write.side_effect = len
        self.lamps = ClickLamps(self.link, clock=lambda: self.now)

    def test_fragmented_replies_preserve_switch_snapshot_and_cooldown(self):
        reader = Reports(self.lamps.receive)
        self.lamps.receive(IDLE)
        self.lamps.click("R01")
        self.lamps.click("R04")
        self.link.write.assert_called_once_with(b"UD1 PULSE 8\n")
        frame = report([1, 4, 12])
        payload = wire(frame).replace(b"SW5", ACK + b"\r\n" + LEFT + b"\r\nSW5")
        result = [f for byte in payload for f in reader.feed(bytes([byte]))]
        self.assertEqual(result, [frame])
        self.assertEqual(reader.decoder.bad_lines, 0)
        self.now = .25
        self.lamps.receive(IDLE)
        self.now = 1.59
        self.lamps.click("R04")
        self.assertEqual(self.link.write.call_count, 1)
        self.now = 1.61
        self.lamps.click("R04")
        self.assertEqual(self.link.write.call_args_list,
                         [call(b"UD1 PULSE 8\n"), call(b"UD1 PULSE 1\n")])

    def test_wait_for_identification_and_respect_disabled_channels(self):
        self.lamps.click("R01")
        self.lamps.receive(b"UD1 STATE 0------- 1 0000")
        self.lamps.click("R01")
        self.link.write.assert_not_called()
        self.lamps.click("R04")
        self.link.write.assert_called_once_with(b"UD1 PULSE 1\n")

    def test_refuse_non_scanning_uninitialized_active_or_locked_panel(self):
        for line in (b"UD1 STATE 00000000 0 0000", b"UD1 STATE ???????? 1 0000",
                     LEFT, b"UD1 STATE -------- 1 0000"):
            with self.subTest(line=line), self.assertRaises(ConnectionError):
                ClickLamps(self.link).receive(line)
        self.link.write.assert_not_called()

    def test_command_error_wrong_channel_and_failure_to_clear(self):
        for replies in ((b"UD1 ERR RATE",), (b"UD1 OK 1 P",),
                        (ACK, b"UD1 STATE P0000000 1 0000"), (ACK, LEFT, LEFT)):
            with self.subTest(replies=replies):
                lamps = ClickLamps(self.link)
                lamps.receive(IDLE)
                lamps.click("R01")
                with self.assertRaises(ConnectionError):
                    for line in replies:
                        lamps.receive(line)
                self.link.write.assert_called_once_with(b"UD1 PULSE 8\n")
                self.link.reset_mock()

    def test_stale_status_never_triggers_a_write(self):
        self.lamps.receive(IDLE)
        self.now = 2
        with self.assertRaises(ConnectionError):
            self.lamps.click("R01")
        self.link.write.assert_not_called()

    def test_lost_reply_and_short_write_are_not_retried(self):
        self.lamps.receive(IDLE)
        self.lamps.click("R01")
        self.now = .7
        self.lamps.receive(IDLE)
        self.now = 1.1
        with self.assertRaises(ConnectionError):
            self.lamps.check()
        self.link.write.assert_called_once()
        self.link.write.side_effect = lambda data: len(data) - 1
        lamps = ClickLamps(self.link)
        lamps.receive(IDLE)
        with self.assertRaises(ConnectionError):
            lamps.click("R04")
        self.assertEqual(self.link.write.call_count, 2)
