"""Incognito timer with injectable clock."""

from __future__ import annotations

import unittest

from clipvault.incognito import IncognitoTimer


class FakeClock:
    def __init__(self, start: float = 1000.0):
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class TestIncognitoTimer(unittest.TestCase):
    def test_until_off_never_expires(self):
        clock = FakeClock()
        expired = []
        timer = IncognitoTimer(clock=clock, on_expire=lambda: expired.append(1))
        timer.enable(None)
        self.assertTrue(timer.enabled)
        self.assertIsNone(timer.remaining_seconds())
        self.assertEqual(timer.format_remaining(), "until off")
        clock.advance(3600 * 24)
        self.assertFalse(timer.tick())
        self.assertTrue(timer.enabled)
        self.assertEqual(expired, [])

    def test_five_minute_expiry(self):
        clock = FakeClock()
        expired = []
        timer = IncognitoTimer(clock=clock, on_expire=lambda: expired.append(1))
        timer.enable(5)
        self.assertEqual(timer.remaining_seconds(), 300)
        clock.advance(299)
        self.assertFalse(timer.tick())
        self.assertTrue(timer.enabled)
        clock.advance(2)
        self.assertTrue(timer.tick())
        self.assertFalse(timer.enabled)
        self.assertEqual(expired, [1])

    def test_disable_clears_deadline(self):
        clock = FakeClock()
        timer = IncognitoTimer(clock=clock)
        timer.enable(15)
        timer.disable()
        self.assertFalse(timer.enabled)
        self.assertIsNone(timer.remaining_seconds())
        clock.advance(10000)
        self.assertFalse(timer.tick())

    def test_invalid_duration(self):
        timer = IncognitoTimer(clock=FakeClock())
        with self.assertRaises(ValueError):
            timer.enable(7)

    def test_status_dict(self):
        clock = FakeClock()
        timer = IncognitoTimer(clock=clock)
        timer.enable(60)
        d = timer.status_dict()
        self.assertTrue(d["enabled"])
        self.assertEqual(d["duration_minutes"], 60)
        self.assertEqual(d["remaining_seconds"], 3600)
        self.assertIn("h", d["label"])

    def test_format_mmss(self):
        clock = FakeClock()
        timer = IncognitoTimer(clock=clock)
        timer.enable(5)
        clock.advance(60)
        # 4:00 left
        self.assertEqual(timer.format_remaining(), "4:00")


if __name__ == "__main__":
    unittest.main()
