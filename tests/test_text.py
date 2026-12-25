"""Pure-logic tests: no audio hardware, no desktop, no models."""
import datetime
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from desk import keys                      # noqa: E402
from sparky import daemon, ears, history   # noqa: E402


class SpeechText(unittest.TestCase):
    def test_plain_collapses_case_punctuation_and_space(self):
        self.assertEqual(ears.plain("  Hey,   SPARKY!  "), ears.plain("hey sparky"))

    def test_stop_is_confirmed_only_as_a_whole_word(self):
        for said in ('Stop.', 'No, stop.', 'Sparky stop', 'stop stop', 'Stop the print!'):
            self.assertTrue(daemon.says_stop(ears.plain(said)), said)
        for said in ('', 'It stopped.', 'unstoppable', 'It runs non-stop.', 'nonstop', 'the next step'):
            self.assertFalse(daemon.says_stop(ears.plain(said)), said)

    def test_impossible_transcripts_are_rejected(self):
        # a half-second clip cannot contain a dozen words: Whisper made it up
        self.assertFalse(ears.plausible("Thanks for watching. " * 3, 0.6))
        self.assertTrue(ears.plausible("Stop.", 0.6))
        self.assertTrue(ears.plausible("Sparky, what time is it?", 1.6))
        self.assertTrue(ears.plausible("", 0.6))


class Keys(unittest.TestCase):
    def test_combo_parses_modifiers_in_order(self):
        mods, key = keys.parse_combo('ctrl+shift+v')
        self.assertEqual(len(mods), 2)      # ctrl and shift, pressed before the key
        self.assertIsInstance(key, int)

    def test_ascii_is_typable_and_hebrew_is_not(self):
        self.assertTrue(keys.typable('hello, world 123'))
        self.assertFalse(keys.typable('שלום'))


class History(unittest.TestCase):
    def test_day_words(self):
        today = datetime.date(2026, 12, 25)           # a Friday
        self.assertEqual(history.parse_day('today', today), today)
        self.assertEqual(history.parse_day('yesterday', today), datetime.date(2026, 12, 24))
        self.assertEqual(history.parse_day('3 days ago', today), datetime.date(2026, 12, 22))
        self.assertEqual(history.parse_day('monday', today), datetime.date(2026, 12, 21))
        self.assertEqual(history.parse_day('2026-12-01', today), datetime.date(2026, 12, 1))

    def test_distilling_and_searching_a_transcript(self):
        lines = [
            {'type': 'user', 'sessionId': 's1', 'timestamp': '2026-12-25T07:00:00Z',
             'message': {'role': 'user', 'content': 'what is the capital of Sweden'}},
            {'type': 'assistant', 'sessionId': 's1', 'timestamp': '2026-12-25T07:00:02Z',
             'message': {'role': 'assistant', 'content': [
                 {'type': 'tool_use', 'name': 'Bash', 'input': {'command': 'echo hi'}},
                 {'type': 'text', 'text': 'Stockholm.'}]}},
        ]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 's1.jsonl')
            with open(path, 'w') as f:
                f.write('\n'.join(json.dumps(x) for x in lines) + '\n')
            session = history.distil(path)
            self.assertEqual(len(session['turns']), 1)
            self.assertEqual(session['turns'][0]['sparky'], 'Stockholm.')
            self.assertEqual(session['turns'][0]['did'], ['ran: echo hi'])
            archive = os.path.join(d, 'archive')
            os.makedirs(archive)
            with open(os.path.join(archive, 'x.json'), 'w') as f:
                json.dump(dict(session, started='2026-12-25T08:00:00+01:00', ended='2026-12-25T08:00:02+01:00',
                               topics=[]), f)
            hits = history.search(['sweden'], archive=archive)
            self.assertEqual(len(hits), 1)
            self.assertIn('Stockholm', hits[0])


if __name__ == '__main__':
    unittest.main()
