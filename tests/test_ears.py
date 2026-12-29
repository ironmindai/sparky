"""The loudness measure that gates the trained detectors."""
import array
import io
import types
import unittest

from sparky.ears import FRAME_BYTES, PAUSE_FRAMES, STOP_AFTER_HIT, STOP_EVERY, Ears, gated, loudness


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


class Script:
    """A segmenter that follows a script: one (active, silent frames so far, finished audio) per frame."""
    def __init__(self, steps):
        self.steps = iter(steps)
        self.active, self.silence, self.voiced, self.levels, self.onset_limit, self.last_rms = False, 0, [], [], 0.0, 0.0

    def push(self, frame, speaking=False):
        self.active, self.silence, pcm = next(self.steps)
        return pcm


class Processing(unittest.TestCase):
    def run_script(self, steps, **options):
        events = []
        ears = Ears(lambda text, *a: events.append(text), lambda on: events.append(f'hearing {on}'),
                    on_processing=lambda on: events.append(f'processing {on}'), **options)
        ears.transcribe = lambda pcm, fast=False: events.append('transcribe') or 'words'
        ears._listen(types.SimpleNamespace(stdout=io.BytesIO(frame(0) * len(steps))), Script(steps))
        return events

    def test_a_pause_shows_processing_until_they_go_on(self):
        steps = [(True, 0, None), (True, PAUSE_FRAMES, None), (True, 0, None), (True, PAUSE_FRAMES, None),
                 (False, 0, b'\0\0' * 16000)]
        self.assertEqual(self.run_script(steps), [
            'hearing True', 'processing True', 'processing False', 'processing True',
            'transcribe', 'hearing False', 'words'])

    def test_processing_starts_before_transcribing_even_without_a_long_pause(self):
        self.assertEqual(self.run_script([(True, 0, None), (False, 0, b'\0\0' * 16000)]),
                         ['hearing True', 'processing True', 'transcribe', 'hearing False', 'words'])

    def test_too_short_to_transcribe(self):
        self.assertEqual(self.run_script([(True, 0, None), (True, PAUSE_FRAMES, None), (False, 0, None)]),
                         ['hearing True', 'processing True', 'processing False', 'hearing False', ''])


class StopWhileTalking(unittest.TestCase):
    def reads(self, frames, level=900, hit_at=None, talking=True, wanted=True):
        """-> [(frame number, asked for by the detector)] of the reads made while Sparky talks."""
        seen, now = [], [0]
        ears = Ears(lambda *a: None, stop_wanted=lambda: wanted, on_stop_words=lambda text, hit: seen.append((now[0], hit)),
                    on_wake=lambda *a: None)
        ears.transcribe = lambda pcm, fast=False: 'stop'
        for now[0] in range(frames):
            ears.ring.append(frame(level))
            if now[0] == hit_at:
                ears._detector_hit('stop', 0.99)
            ears._watch_for_stop(talking)
        return sorted(set(seen))

    def test_a_detector_hit_is_read_shortly_after_and_once_more(self):
        first, more = STOP_AFTER_HIT
        self.assertEqual(self.reads(60, hit_at=5, talking=False),
                         [(5 + first - 1, True), (5 + first + more - 1, True)])

    def test_talk_is_read_regularly_without_a_hit(self):
        self.assertEqual(self.reads(STOP_EVERY * 2), [(STOP_EVERY - 1, False), (STOP_EVERY * 2 - 1, False)])

    def test_nothing_is_read_in_quiet_or_when_not_wanted(self):
        self.assertEqual(self.reads(100, talking=False), [])
        self.assertEqual(self.reads(100, level=50), [])
        self.assertEqual(self.reads(100, hit_at=5, wanted=False), [])

    def test_gating_drops_what_is_far_quieter_than_the_voice(self):
        frames = [frame(30)] * 20 + [frame(2000)] + [frame(30)] * 20
        out = gated(frames)
        self.assertEqual(len(out), len(b''.join(frames)))
        self.assertEqual(out[:FRAME_BYTES], bytes(FRAME_BYTES))
        self.assertEqual(out[20 * FRAME_BYTES:21 * FRAME_BYTES], frame(2000))


if __name__ == '__main__':
    unittest.main()
