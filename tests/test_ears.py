"""The loudness measure that gates the trained detectors."""
import array
import unittest

from sparky.ears import FRAME_BYTES, loudness


def frame(level):
    """One 30 ms frame of a square wave, whose RMS is exactly `level`."""
    return array.array('h', [level, -level] * (FRAME_BYTES // 4)).tobytes()


class Loudness(unittest.TestCase):
    def test_steady_sound_reads_as_its_rms(self):
        self.assertAlmostEqual(loudness([frame(500)] * 40), 500)

    def test_a_short_word_is_not_diluted_by_the_pause_around_it(self):
        frames = [frame(20)] * 15 + [frame(900)] * 8 + [frame(20)] * 10
        self.assertAlmostEqual(loudness(frames), 900)

    def test_a_click_does_not_count_as_loud(self):
        frames = [frame(20)] * 30 + [frame(5000)] * 2 + [frame(20)]
        self.assertAlmostEqual(loudness(frames), 20)

    def test_only_the_last_second_counts(self):
        self.assertAlmostEqual(loudness([frame(3000)] * 40 + [frame(30)] * 33), 30)

    def test_nothing_heard(self):
        self.assertEqual(loudness([]), 0.0)


if __name__ == '__main__':
    unittest.main()
