"""The sessions viewer without a window or a camera: dates, titles, filters, numbers, scrolling, read-only loading."""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sparky import history, sessions      # noqa: E402

TODAY = datetime.date(2027, 1, 1)         # a Friday


def session(n, day, *said, reply='Done.'):
    return {'id': f'{n:08d}-aaaa' if n else 'abc12345-aaaa', 'started': f'{day}T10:0{n % 10}:00+01:00',
            'ended': f'{day}T10:1{n % 10}:00+01:00',
            'turns': [{'at': None, 'you': s, 'sparky': reply, 'did': []} for s in said]}


def many():
    rows = [session(i, '2026-12-25', f'question number {i} about the garden') for i in range(1, 9)]
    rows.append(session(9, '2026-12-31', 'put the radio on'))
    rows.append(session(0, '2027-01-01', 'print a bracket for the drum'))
    return sorted(rows, key=lambda s: s['started'], reverse=True)


class Days(unittest.TestCase):
    def test_the_ways_of_naming_a_day(self):
        for text, day in (('today', TODAY), ('Yesterday', datetime.date(2026, 12, 31)),
                          ('monday', datetime.date(2026, 12, 28)), ('friday', TODAY),
                          ('last friday', datetime.date(2026, 12, 25)), ('2026-12-26', datetime.date(2026, 12, 26)),
                          ('December 25th', datetime.date(2026, 12, 25)), ('the 25th of December', datetime.date(2026, 12, 25)),
                          ('1 January', TODAY), ('3 dec 2025', datetime.date(2025, 12, 3))):
            self.assertEqual(sessions.parse_date(text, TODAY), day, text)

    def test_nonsense_is_refused(self):
        for text in ('blurday', 'december', 'radio'):
            with self.assertRaises(ValueError):
                sessions.parse_date(text, TODAY)


class Words(unittest.TestCase):
    def test_title_skips_filler_and_service_messages(self):
        s = session(1, '2026-12-25', '[job report] Job 1 finished', "That's it.", 'um, can you print the bracket')
        self.assertEqual(sessions.title(s), 'Can you print the bracket')

    def test_an_email_shows_what_was_written_not_the_preamble(self):
        turn = {'you': '[email request] The owner emailed you. Subject: x Their message: raise the volume'}
        self.assertEqual(sessions.asked(turn), 'Email: raise the volume')

    def test_positions_and_ids(self):
        for text, n in (('3', 3), ('number three', 3), ('the third one', 3), ('one', 1), ('42', 42)):
            self.assertEqual(sessions.position(text), n, text)
        for text in ('abc12345', '12345678', '8aa7906c'):
            self.assertIsNone(sessions.position(text), text)


class Viewing(unittest.TestCase):
    def setUp(self):
        self.v = sessions.Viewer(many, TODAY)

    def test_numbers_follow_the_filtered_list(self):
        self.assertTrue(self.v.command('date', 'yesterday')[0])
        self.assertTrue(self.v.command('open', '1')[0])
        self.assertEqual(self.v.current['turns'][0]['you'], 'put the radio on')
        self.assertIn('session number 1', self.v.status())

    def test_search_and_date_combine_and_clear(self):
        self.v.command('search', 'the radio')
        self.assertEqual(len(self.v.rows), 1)
        self.v.command('date', 'today')
        self.assertEqual(self.v.rows, [])
        self.assertIn('0 sessions', self.v.status())
        self.v.command('clear')
        self.assertEqual(len(self.v.rows), 10)

    def test_any_word_when_no_session_has_them_all(self):
        self.v.command('search', 'radio drum')
        self.assertTrue(self.v.loose)
        self.assertEqual(len(self.v.rows), 2)

    def test_scrolling_the_list_stops_at_its_ends(self):
        self.assertFalse(self.v.command('scroll', 'up')[0])
        self.v.command('scroll', 'down')
        self.assertEqual(self.v.top, 4)
        self.v.command('scroll', 'bottom')
        self.assertEqual(self.v.top, 5)
        self.assertIn('showing 6 to 10', self.v.status())
        self.assertFalse(self.v.command('scroll', 'down')[0])

    def test_back_leaves_the_session_then_the_filter(self):
        self.v.command('search', 'garden')
        self.v.command('show', '2')
        self.assertEqual(self.v.view, 'detail')
        self.v.command('back')
        self.assertEqual((self.v.view, self.v.words), ('list', ['garden']))
        self.v.command('back')
        self.assertEqual(self.v.words, [])
        self.assertFalse(self.v.command('back')[0])

    def test_open_by_id_and_refusals(self):
        self.assertTrue(self.v.command('show', 'abc123')[0])
        self.assertFalse(self.v.command('show', '11')[0])
        self.assertFalse(self.v.command('show', 'zzz')[0])
        self.assertFalse(self.v.command('date', 'blurday')[0])

    def test_closing(self):
        self.v.command('close')
        self.assertTrue(self.v.closed)


class ReadOnly(unittest.TestCase):
    def test_a_newer_transcript_is_read_without_writing_anything(self):
        with tempfile.TemporaryDirectory() as home:
            old, env = os.environ.get('HOME'), os.environ
            env['HOME'] = home
            try:
                work, archive = os.path.join(home, 'w'), os.path.join(home, 'archive')
                os.makedirs(history.transcripts_dir(work))
                os.makedirs(archive)
                with open(os.path.join(history.transcripts_dir(work), 'new1.jsonl'), 'w') as f:
                    f.write(json.dumps({'type': 'user', 'sessionId': 'new1', 'timestamp': '2027-01-01T09:00:00Z',
                                        'message': {'content': 'hello there'}}) + '\n')
                got = sessions.load(work, archive)
                self.assertEqual([s['id'] for s in got], ['new1'])
                self.assertEqual(os.listdir(archive), [])
            finally:
                env['HOME'] = old


class Command(unittest.TestCase):
    def run_cli(self, *args, **env):
        with tempfile.TemporaryDirectory() as run:
            clean = {k: v for k, v in os.environ.items() if k != 'SPARKY_JOB'}
            return subprocess.run([f'{ROOT}/bin/sparky', 'sessions', *args], capture_output=True, text=True,
                                  timeout=20, env={**clean, 'XDG_RUNTIME_DIR': run, **env})

    def test_commands_that_show_nothing_do_not_start_it(self):
        for args in (['status'], ['close'], ['back'], ['scroll', 'down']):
            r = self.run_cli(*args)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, 'the sessions viewer is not open'), args)

    def test_a_background_worker_may_only_ask(self):
        self.assertEqual(self.run_cli('open', SPARKY_JOB='1').returncode, 2)
        self.assertEqual(self.run_cli('status', SPARKY_JOB='1').returncode, 0)


class Screen(unittest.TestCase):
    def setUp(self):
        try:
            from sparky import sessionsview
        except (ImportError, ValueError) as e:          # no cairo or Pango bindings in this Python
            self.skipTest(str(e))
        self.view = sessionsview

    def test_targets_follow_what_can_be_done(self):
        v = sessions.Viewer(many, TODAY)
        boxes = self.view.targets(v, 1700)
        self.assertEqual(len([k for k in boxes if k.startswith('row:')]), sessions.ROWS)
        self.assertIn('down', boxes)
        self.assertNotIn('up', boxes)
        self.assertNotIn('back', boxes)
        v.command('show', '1')
        self.view.View().layout(v, 1700)
        boxes = self.view.targets(v, 1700)
        self.assertIn('back', boxes)
        self.assertFalse([k for k in boxes if k.startswith('row:')])

    def test_every_target_is_on_the_picture_and_large(self):
        for x, y, w, h in self.view.targets(sessions.Viewer(many, TODAY), 1700).values():
            self.assertTrue(0 <= x and x + w <= 1700 and 0 <= y and y + h <= self.view.HEIGHT)
            self.assertTrue(w >= 100 and h >= 80)


if __name__ == '__main__':
    unittest.main()
