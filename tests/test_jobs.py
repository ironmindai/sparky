"""Background jobs against a fake worker: no Claude, no audio, no daemon."""
import asyncio
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sparky import daemon, jobs      # noqa: E402
from sparky.brain import Brain       # noqa: E402

# The first word of the prompt says how to behave; the claude flags are only recorded.
FAKE = '''#!{python}
import json, os, subprocess, sys, time

def out(**e):
    print(json.dumps(e), flush=True)

with open({log!r}, 'a') as f:
    f.write(json.dumps({{'argv': sys.argv[1:], 'cwd': os.getcwd(), 'job': os.environ.get('SPARKY_JOB'),
                        'key': os.environ.get('ANTHROPIC_API_KEY')}}) + '\\n')
prompt = sys.argv[-1]
mode = 'resumed' if '--resume' in sys.argv else prompt.split()[0]
out(type='system', subtype='init', session_id='sess-1')
out(type='assistant', message={{'content': [{{'type': 'tool_use', 'name': 'Bash',
                                            'input': {{'description': 'Look around'}}}}]}})
if mode == 'silent':
    sys.exit(1)
if mode == 'sleep':
    subprocess.Popen(['sleep', '30'])
    time.sleep(30)
if mode == 'linger':
    subprocess.Popen(['sleep', '30'])       # keeps our stdout open after we are gone
text = {{'ask': 'QUESTION: Which one?', 'asklast': 'I found two.\\n\\nQUESTION: Which one?\\n',
        'giveup': 'FAILED: No such package.', 'error': 'It broke.', 'resumed': 'Resumed: ' + prompt}}.get(mode, 'All done.')
out(type='result', result=text, is_error=mode == 'error', session_id='sess-1')
'''


async def until(condition, timeout=5):
    end = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > end:
            raise AssertionError('timed out waiting')
        await asyncio.sleep(0.02)


def group_exists(pid):
    return jobs.signal_group(pid, 0)


class Helpers(unittest.TestCase):
    def test_default_title_is_the_first_words(self):
        self.assertEqual(jobs.default_title('Install Bambu Studio.'), 'Install Bambu Studio')
        self.assertEqual(jobs.default_title('one two three\nfour five six, seven eight'),
                         'one two three four five six')

    def test_duration(self):
        for seconds, text in ((12, '0m12s'), (160.9, '2m40s'), (3900, '1h05m'), (-1, '0m00s')):
            self.assertEqual(jobs.duration(seconds), text)

    def test_report_text_is_verbatim(self):
        job = jobs.Job(3, 'task', 'Install Bambu Studio')
        job.state, job.ended, job.report = 'done', job.started + 160, 'It is installed.'
        self.assertEqual(jobs.report_text(job), '[job report] Job 3 "Install Bambu Studio" finished: done '
                                                '(took 2m40s).\nReport: It is installed.')
        job.state, job.ended, job.report = 'failed', job.started + 12, 'the worker exited without a result'
        self.assertEqual(jobs.report_text(job), '[job report] Job 3 "Install Bambu Studio" finished: failed '
                                                '(took 0m12s).\nReport: the worker exited without a result')
        job.state, job.question = 'waiting', 'Which version?'
        self.assertEqual(jobs.report_text(job), '[job report] Job 3 "Install Bambu Studio" needs an answer '
                                                'before it can continue.\nQuestion: Which version?')

    def test_question_on_the_first_or_last_line_only(self):
        self.assertEqual(jobs.find_question('QUESTION: Which one?'), 'Which one?')
        self.assertEqual(jobs.find_question('\nQUESTION: Which one?\nBoth are free.'), 'Which one? Both are free.')
        self.assertEqual(jobs.find_question('I found two.\n\nQUESTION: Which one?\n\n'), 'Which one?')
        self.assertIsNone(jobs.find_question('I found two.\nQUESTION: Which one?\nI took the first.'))
        self.assertIsNone(jobs.find_question(''))

    def test_listing_line(self):
        job = {'id': 3, 'title': 'Install Bambu Studio', 'state': 'running', 'started': 100.0,
               'ended': None, 'doing': 'Download the AppImage'}
        self.assertEqual(jobs.listing_line(job, 230.0),
                         '3  running    2m10s  Install Bambu Studio  (doing: Download the AppImage)')
        job.update(id=2, state='done', ended=148.0, title='Find the printer manual')
        self.assertEqual(jobs.listing_line(job, 999.0), '2  done       0m48s  Find the printer manual')


class Lifecycle(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = os.path.join(tmp.name, 'calls.jsonl')
        fake = os.path.join(tmp.name, 'fake-claude')
        with open(fake, 'w') as f:
            f.write(FAKE.format(python=sys.executable, log=self.log))
        os.chmod(fake, 0o755)
        self.reports, self.changes = [], 0
        self.workdir = os.path.join(tmp.name, 'jobs-workspace')

        async def on_report(job):
            self.reports.append(jobs.report_text(job))

        def on_change():
            self.changes += 1

        self.jobs = jobs.Jobs(on_change, on_report, command=fake, workdir=self.workdir, log=lambda line: None)

    async def asyncTearDown(self):
        await self.jobs.clear()
        await asyncio.wait_for(self.jobs.wait(), 10)

    def calls(self):
        with open(self.log) as f:
            return [json.loads(line) for line in f]

    async def run_job(self, task):
        job = self.jobs.start(task)
        await asyncio.wait_for(self.jobs.wait(), 8)
        return job

    async def test_done_with_the_right_process_setup(self):
        os.environ['ANTHROPIC_API_KEY'] = 'not-a-key'
        self.addCleanup(os.environ.pop, 'ANTHROPIC_API_KEY', None)
        job = await self.run_job('ok do the thing')
        self.assertEqual((job.state, job.report, job.session), ('done', 'All done.', 'sess-1'))
        self.assertEqual(len(self.reports), 1)
        self.assertGreaterEqual(self.changes, 3)        # started, doing, finished
        call = self.calls()[0]
        self.assertIn('--dangerously-skip-permissions', call['argv'])
        self.assertEqual(call['argv'][-1], 'ok do the thing')
        self.assertEqual((call['job'], call['key']), (str(job.id), None))
        self.assertEqual(os.path.realpath(call['cwd']), os.path.realpath(self.workdir))

    async def test_failed_on_error_and_on_no_result(self):
        job = await self.run_job('error please')
        self.assertEqual((job.state, job.report), ('failed', 'It broke.'))
        job = await self.run_job('silent please')
        self.assertEqual((job.state, job.report), ('failed', 'the worker exited without a result'))
        self.assertEqual(len(self.reports), 2)

    async def test_the_worker_says_it_failed(self):
        job = await self.run_job('giveup please')
        self.assertEqual((job.state, job.report), ('failed', 'No such package.'))
        self.assertIn('finished: failed', self.reports[0])
        self.assertTrue(self.reports[0].endswith('\nReport: No such package.'))

    async def test_question_on_the_last_line(self):
        job = await self.run_job('asklast please')
        self.assertEqual((job.state, job.question), ('waiting', 'Which one?'))
        self.assertTrue(self.reports[0].endswith('\nQuestion: Which one?'))

    async def test_waiting_jobs_leave_room_but_an_answer_needs_it(self):
        self.jobs.max_running = 1
        asking = await self.run_job('ask me')
        self.jobs.start('sleep a while')        # the waiting one does not count
        with self.assertRaisesRegex(jobs.JobError, '^sparky: 1 jobs are already running$'):
            self.jobs.answer(asking.id, 'the first')
        self.assertEqual(asking.state, 'waiting')

    async def test_question_then_answer_resumes_the_session(self):
        job = await self.run_job('ask me')
        self.assertEqual((job.state, job.question), ('waiting', 'Which one?'))
        self.jobs.answer(job.id, '-the second one')
        await asyncio.wait_for(self.jobs.wait(), 8)
        self.assertEqual((job.state, job.report), ('done', 'Resumed:  -the second one'))
        argv = self.calls()[1]['argv']
        self.assertIn('--dangerously-skip-permissions', argv)
        self.assertEqual(argv[argv.index('--resume') + 1], 'sess-1')
        with self.assertRaises(jobs.JobError):
            self.jobs.answer(job.id, 'again')

    async def test_cancel_kills_the_whole_group_and_reports_nothing(self):
        job = self.jobs.start('sleep a while')
        await until(lambda: job.doing == 'Look around')
        await asyncio.sleep(0.2)        # let it start its own child
        pid = job.proc.pid
        await self.jobs.cancel(job.id)
        await asyncio.wait_for(self.jobs.wait(), 8)
        await until(lambda: not group_exists(pid))
        self.assertEqual(job.state, 'cancelled')
        self.assertEqual(self.reports, [])
        with self.assertRaises(jobs.JobError):
            await self.jobs.cancel(job.id)
        with self.assertRaises(jobs.JobError):
            await self.jobs.cancel(99)

    async def test_cancel_before_the_process_exists(self):
        job = self.jobs.start('sleep a while')
        self.assertEqual(await self.jobs.cancel_all(), 1)
        await asyncio.wait_for(self.jobs.wait(), 8)
        self.assertEqual(job.state, 'cancelled')
        self.assertIsNone(job.proc)

    async def test_too_many_at_once_and_clear(self):
        self.jobs.max_running = 1
        self.jobs.start('sleep a while')
        with self.assertRaisesRegex(jobs.JobError, '^sparky: 1 jobs are already running$'):
            self.jobs.start('ok another')
        await self.jobs.clear()
        self.assertEqual(self.jobs.listing(), [])
        self.assertEqual(self.jobs.start('ok again').id, 2)     # ids keep counting

    async def test_timeout(self):
        self.jobs.timeout_minutes = 0.01
        job = await self.run_job('sleep a while')
        self.assertEqual((job.state, job.report), ('failed', 'timed out after 0.01 minutes'))
        await until(lambda: not group_exists(job.proc.pid))

    async def test_a_child_holding_the_pipe_does_not_hold_the_job(self):
        job = self.jobs.start('linger please')
        try:
            await asyncio.wait_for(self.jobs.wait(), 8)
            self.assertEqual(job.state, 'done')
        finally:
            if job.proc:
                jobs.signal_group(job.proc.pid, signal.SIGKILL)
                await asyncio.wait_for(job.proc.wait(), 5)


class Delivery(unittest.IsolatedAsyncioTestCase):
    """The daemon's side, without a daemon: only what the gap check and one delivery touch."""

    def sparky(self):
        sent = self.sent = []
        events = self.events = []

        class FakeBrain:
            busy = False

            async def ask(self, text):
                self.busy = True
                sent.append(text)

        async def emit(event):
            events.append(event['type'])

        s = daemon.Sparky.__new__(daemon.Sparky)
        s.brain, s.voice, s.state = FakeBrain(), None, 'idle'
        s.quiet = s.deaf = s.resetting = s.hearing = False
        s.attentive_until = 0.0
        s.reports = [(1, 'first'), (2, 'second')]
        s.mail_queue, s.mail_turn, s.mail_jobs, s.mail_out, s.mail_writer = [], None, {}, [], None
        s.emit = emit
        s.working_sound = lambda *a, **k: None
        return s

    async def test_waits_for_a_gap_then_sends_one_message(self):
        s = self.sparky()
        for name, value in (('quiet', True), ('hearing', True), ('attentive_until', time.monotonic() + 60)):
            old = getattr(s, name)
            setattr(s, name, value)
            self.assertFalse(await s.deliver_reports(), name)
            setattr(s, name, old)
        self.assertTrue(await s.deliver_reports())
        self.assertEqual(self.sent, ['first\n\nsecond'])
        self.assertIn('job_report', self.events)
        self.assertNotIn('heard', self.events)
        self.assertEqual(s.reports, [])


class SelfStartedTurn(unittest.IsolatedAsyncioTestCase):
    async def test_message_start_marks_the_brain_busy(self):
        events = []

        async def emit(event):
            events.append(event['type'])

        brain = Brain(emit, 'persona')
        start = {'type': 'stream_event', 'event': {'type': 'message_start'}}
        await brain._handle({**start, 'parent_tool_use_id': 'sub'})
        self.assertFalse(brain.busy)
        await brain._handle(start)
        await brain._handle(start)
        self.assertTrue(brain.busy)
        self.assertEqual(events, ['turn'])


class WorkerGuard(unittest.TestCase):
    def test_a_worker_cannot_speak_or_command_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:     # no daemon there: nothing real can be reached
            env = {**os.environ, 'SPARKY_JOB': '1', 'XDG_RUNTIME_DIR': tmp}
            for command in (['say', 'hi'], ['reset'], ['quiet'], ['train'], ['job', 'start', 'x'],
                            ['job', 'cancel', 'all']):
                r = subprocess.run([sys.executable, os.path.join(ROOT, 'bin', 'sparky'), *command],
                                   env=env, capture_output=True, text=True, timeout=10)
                self.assertEqual((r.returncode, r.stderr.strip()),
                                 (2, 'sparky: not available to a background worker'), command)


if __name__ == '__main__':
    unittest.main()
