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

    def test_scanner_start_and_reset(self):
        passive = b"UD1 STATE ???????? 0 0101"
        self.lamps.receive(passive)
        self.lamps.receive(passive)
        self.lamps.click("R01")
        self.lamps.receive(b"UD1 OK SCAN")
        self.lamps.click("R01")
        self.link.write.assert_called_once_with(b"UD1 SCAN\n")
        self.lamps.receive(IDLE)
        self.assertEqual(self.lamps.phase, "idle")
        with self.assertRaises(ConnectionError):
            self.lamps.receive(passive)
        self.link.write.assert_called_once()

    def test_negative_scanner_reply_stops(self):
        self.lamps.receive(b"UD1 STATE ???????? 0 0000")
        with self.assertRaises(ConnectionError):
            self.lamps.receive(b"UD1 ERR SYNTAX")
        self.link.write.assert_called_once_with(b"UD1 SCAN\n")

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

    def test_idle_animation_requires_opt_in_and_fresh_status(self):
        self.lamps.receive(IDLE)
        self.lamps.tick()
        lamps = ClickLamps(self.link, clock=lambda: self.now, random_lamps=True)
        lamps.tick()
        lamps.receive(IDLE)
        self.now = 2
        with self.assertRaises(ConnectionError):
            lamps.tick()
        self.link.write.assert_not_called()

    def test_click_priority_and_idle_pulses_do_not_queue(self):
        lamps = ClickLamps(self.link, clock=lambda: self.now, random_lamps=True)
        idle = b"UD1 STATE 0------0 1 0000"
        lamps.receive(idle)
        lamps.click("R01")
        lamps.tick()
        self.link.write.assert_called_once_with(b"UD1 PULSE 8\n")
        lamps.receive(ACK)
        lamps.receive(b"UD1 STATE 0------P 1 0100")
        self.now = .5
        lamps.receive(idle)
        self.now = 1.59
        lamps.tick()
        self.link.write.assert_called_once()
        self.now = 1.6
        lamps.tick()
        lamps.tick()
        self.assertEqual(self.link.write.call_args_list,
                         [call(b"UD1 PULSE 8\n"), call(b"UD1 PULSE 1\n")])
        self.assertEqual(lamps.completed, 1)

    def test_all_eight_lamps_per_idle_round(self):
        lamps = ClickLamps(self.link, clock=lambda: self.now, random_lamps=True)
        lamps.receive(IDLE)
        sequence = []
        for _ in range(16):
            lamps.tick()
            channel = lamps.channel
            sequence.append(channel)
            lamps.receive(f"UD1 OK {channel} P".encode())
            modes = "0" * (channel - 1) + "P" + "0" * (8 - channel)
            lamps.receive(f"UD1 STATE {modes} 1 0000".encode())
            self.now += .5
            lamps.receive(IDLE)
            self.now = lamps.next_start
        self.assertEqual(len(set(sequence[:8])), 8)
        self.assertEqual(len(set(sequence[8:])), 8)
        self.assertNotEqual(sequence[7], sequence[8])

    def test_single_enabled_channel_and_lost_ack(self):
        lamps = ClickLamps(self.link, clock=lambda: self.now, random_lamps=True)
        lamps.receive(b"UD1 STATE ---0---- 1 0000")
        lamps.tick()
        self.now = 1.1
        with self.assertRaises(ConnectionError):
            lamps.tick()
        self.link.write.assert_called_once_with(b"UD1 PULSE 4\n")

    def test_paired_round_and_dial_override(self):
        lamps = ClickLamps(self.link, clock=lambda: self.now, random_lamps=True, lamp_pairs=True)
        lamps.receive(IDLE)
        seen = []
        for _ in range(24):
            lamps.tick()
            a, b = lamps.pulsing
            self.assertNotEqual(a, b)
            seen.extend([a, b])
            self.link.write.assert_called_with(f"UD1 PAIR {a} {b}\n".encode())
            lamps.receive(f"UD1 OK {a} {b} P".encode())
            modes = "".join("P" if n in (a, b) else "0" for n in range(1, 9))
            lamps.receive(f"UD1 STATE {modes} 1 0000".encode())
            self.now += .5
            lamps.receive(IDLE)
            self.now = lamps.next_start
        self.assertEqual(sorted(seen.count(n) for n in range(1, 9)), [3, 3, 4, 4, 6, 8, 8, 12])
        lamps.click("R01")
        self.assertEqual(lamps.pulsing[0], 8)
        self.assertNotEqual(lamps.pulsing[1], 8)
        lamps.receive(f"UD1 OK {lamps.targets} P".encode())
        with self.assertRaises(ConnectionError):
            lamps.receive(LEFT)

    def test_chase_sweeps_and_cooldowns(self):
        lamps = ClickLamps(self.link, clock=lambda: self.now, random_lamps=True,
                           lamp_pairs=True, lamp_chase=True)
        lamps.receive(IDLE)
        starts = {}
        order = []
        for i in range(500):
            self.now = i * .05
            if i > 340 and i % 3 == 0:
                lamps.click("R01")
            if i % 10 == 0:
                lamps.receive(IDLE)
            lamps.tick()
            if lamps.phase != "ack":
                continue
            for n in lamps.pulsing:
                self.assertGreaterEqual(self.now - starts.get(n, -2), 1.6)
                starts[n] = self.now
            order.append(lamps.pulsing)
            lamps.receive(f"UD1 OK {lamps.targets} P".encode())
            modes = "".join("P" if n in lamps.pulsing else "0" for n in range(1, 9))
            lamps.receive(f"UD1 STATE {modes} 1 0000".encode())
            lamps.receive(IDLE)
        self.assertEqual(order[:8], [[i] for i in range(8, 0, -1)])
        self.assertEqual(order[8], [5, 4])
        self.assertEqual(order[9:17], [[i] for i in range(1, 9)])
        self.assertEqual(self.link.write.call_args_list[:2],
                         [call(b"UD1 STEP 8\n"), call(b"UD1 NEXT 7\n")])

    def test_missed_second_pulse_expires(self):
        lamps = ClickLamps(self.link, clock=lambda: self.now, random_lamps=True,
                           lamp_pairs=True, lamp_chase=True)
        lamps.receive(IDLE)
        lamps.tick()
        for line in (ACK, LEFT, IDLE):
            lamps.receive(line)
        self.now = 1.0
        lamps.tick()
        self.link.write.assert_called_once_with(b"UD1 STEP 8\n")

    def test_short_pulses_limit_each_channel_and_match_dial(self):
        lamps = ClickLamps(self.link, clock=lambda: self.now, random_lamps=True,
                           lamp_pairs=True, lamp_burst=True)
        lamps.receive(IDLE)
        starts = {}
        lamps.click("R01")
        pairs = set()
        for i in range(120):
            self.now = lamps.next_start
            lamps.tick()
            if not i:
                self.assertIn(8, lamps.pulsing)
            self.assertEqual(len(set(lamps.pulsing)), 2)
            self.assertTrue(self.link.write.call_args.args[0].startswith(b"UD1 DUO "))
            pairs.add(tuple(sorted(lamps.pulsing)))
            for n in lamps.pulsing:
                self.assertGreaterEqual(self.now - starts.get(n, -2), 1.6)
                starts[n] = self.now
            lamps.receive(f"UD1 OK {lamps.targets} P".encode())
            modes = "".join("P" if n in lamps.pulsing else "0" for n in range(1, 9))
            lamps.receive(f"UD1 STATE {modes} 1 0000".encode())
            lamps.receive(IDLE)
            self.now += .39
            lamps.tick()
            self.assertEqual(self.link.write.call_count, i + 1)
        self.assertEqual(len(starts), 8)
        self.assertGreater(len(pairs), 4)

    def test_four_lamp_accents_keep_per_channel_cooldown(self):
        lamps = ClickLamps(self.link, clock=lambda: self.now, random_lamps=True,
                           lamp_pairs=True, lamp_burst=True, lamp_quads=True)
        lamps.receive(IDLE)
        starts = {}
        for beat in range(70):
            self.now = lamps.next_start
            lamps.click("R01")
            lamps.tick()
            count = 4 if beat % 7 in (0, 3) else 2
            self.assertEqual(len(set(lamps.pulsing)), count)
            verb = "QUAD" if count == 4 else "DUO"
            self.link.write.assert_called_with(f"UD1 {verb} {lamps.targets}\n".encode())
            for n in lamps.pulsing:
                self.assertGreaterEqual(self.now - starts.get(n, -2), 1.6)
                starts[n] = self.now
            lamps.receive(f"UD1 OK {lamps.targets} P".encode())
            modes = "".join("P" if n in lamps.pulsing else "0" for n in range(1, 9))
            lamps.receive(f"UD1 STATE {modes} 1 0000".encode())
            lamps.receive(IDLE)
        self.assertEqual(len(starts), 8)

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
