import unittest
from datetime import datetime

from sparky.quiet import parse_days, parse_duration, parse_hours, window_end


def at(day, hhmm):
    """2026-12-21 is a Monday."""
    h, m = hhmm.split(':')
    return datetime(2026, 12, 21 + day, int(h), int(m))


class QuietTests(unittest.TestCase):
    def test_overnight_window(self):
        spans = parse_hours('22:00-07:00')
        self.assertEqual(window_end(at(0, '23:30'), spans), at(1, '07:00'))
        self.assertEqual(window_end(at(1, '06:59'), spans), at(1, '07:00'))
        self.assertIsNone(window_end(at(1, '07:00'), spans))
        self.assertIsNone(window_end(at(0, '21:59'), spans))

    def test_several_windows_and_same_day(self):
        spans = parse_hours('13:00-14:30, 22:00-07:00')
        self.assertEqual(window_end(at(2, '14:00'), spans), at(2, '14:30'))
        self.assertIsNone(window_end(at(2, '15:00'), spans))

    def test_days_belong_to_the_day_the_window_starts(self):
        spans, days = parse_hours('22:00-07:00'), parse_days('fri,sat')
        friday = 4
        self.assertEqual(window_end(at(friday, '23:00'), spans, days), at(friday + 1, '07:00'))
        self.assertEqual(window_end(at(friday + 1, '03:00'), spans, days), at(friday + 1, '07:00'))   # Saturday small hours
        self.assertIsNone(window_end(at(0, '23:00'), spans, days))      # Monday night
        self.assertEqual(window_end(at(friday + 2, '03:00'), spans, days), at(friday + 2, '07:00'))   # Saturday night runs into Sunday
        self.assertIsNone(window_end(at(friday + 2, '23:00'), spans, days))     # Sunday night is not in the list

    def test_days_ranges(self):
        self.assertEqual(parse_days('mon-fri'), {0, 1, 2, 3, 4})
        self.assertEqual(parse_days('sat, sun'), {5, 6})
        self.assertEqual(parse_days('fri-mon'), {4, 5, 6, 0})
        self.assertIsNone(parse_days(''))

    def test_bad_input(self):
        for bad in ('22-', 'late', '25:00-07:00', '08:00-08:00'):
            with self.assertRaises(ValueError):
                parse_hours(bad)
        with self.assertRaises(ValueError):
            parse_days('someday')
        self.assertEqual(parse_hours(''), [])

    def test_durations(self):
        self.assertEqual(parse_duration('90'), 5400)
        self.assertEqual(parse_duration('2h'), 7200)
        self.assertEqual(parse_duration('1h30m'), 5400)
        self.assertEqual(parse_duration('1.5h'), 5400)
        for bad in ('', 'soon', '2x', 'h'):
            with self.assertRaises(ValueError):
                parse_duration(bad)


if __name__ == '__main__':
    unittest.main()
