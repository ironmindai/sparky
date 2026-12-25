"""Background jobs: long work handed to separate headless Claude Code processes.

The daemon owns them, not the brain: a subagent of the brain dies whenever the user cuts in, a process of
its own does not. The brain reaches them only through `sparky job ...`.
"""
import asyncio
import json
import os
import signal
import time

ACTIVE = ('running', 'waiting')
KEEP = 20       # finished jobs still listed
DOING_CHARS = 120
# used only if sparky/worker.md cannot be read: the daemon depends on the last two lines of this protocol
FALLBACK_PERSONA = (
    'You are a background worker for a voice assistant; nobody can see or click anything for you. '
    'End with a plain-English report of at most four sentences, without markdown. If you cannot continue '
    'without a decision from the user, end with exactly one line: QUESTION: <one short question>')


class JobError(Exception):
    """A request that cannot be met; the message is what the command line prints."""


class Job:
    def __init__(self, job_id, task, title):
        self.id, self.task, self.title = job_id, task, title
        self.state = 'running'      # running | waiting | done | failed | cancelled
        self.started = time.time()
        self.ended = None
        self.doing = ''             # the worker's latest tool call
        self.report = ''            # its final message, or why there is none
        self.question = ''
        self.session = None         # the worker's Claude session, to resume after a question
        self.proc = None


def default_title(task):
    """The first few words of the task."""
    return ' '.join(task.split()[:6])[:60].rstrip(' .,;:!?') or 'untitled'


def find_question(text):
    """The question of a final message whose first or last line starts with QUESTION:, else None."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for i in (0, -1):
        if lines and lines[i].startswith('QUESTION:'):
            return ' '.join(' '.join(lines[i:])[len('QUESTION:'):].split())
    return None


def duration(seconds):
    s = int(max(0, seconds))
    return f'{s // 3600}h{s % 3600 // 60:02d}m' if s >= 3600 else f'{s // 60}m{s % 60:02d}s'


def report_text(job):
    """What the brain is told. The persona is written against these exact words."""
    head = f'[job report] Job {job.id} "{job.title}"'
    if job.state == 'waiting':
        return f'{head} needs an answer before it can continue.\nQuestion: {job.question}'
    took = duration((job.ended or time.time()) - job.started)
    return f'{head} finished: {job.state} (took {took}).\nReport: {job.report}'


def listing_line(job, now):
    """One line of `sparky job list`, from a dict made by Jobs.listing()."""
    took = duration((job['ended'] or now) - job['started'])
    line = f"{job['id']}  {job['state']:<9}  {took}  {job['title']}"
    if job['state'] == 'running' and job['doing']:
        line += f"  (doing: {job['doing']})"
    return line


def show_text(job):
    """Everything about one job, for `sparky job show`."""
    def stamp(t):
        return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(t))
    lines = [f'job {job.id}: {job.title}', f'state: {job.state}', f'started: {stamp(job.started)}']
    if job.ended:
        lines.append(f'ended: {stamp(job.ended)} (took {duration(job.ended - job.started)})')
    if job.state == 'running' and job.doing:
        lines.append(f'doing: {job.doing}')
    lines.append(f'task: {job.task}')
    if job.report:
        lines.append(f'report: {job.report}')
    return '\n'.join(lines)


def signal_group(pid, sig):
    """Signal a worker's whole process group; False if there is none left."""
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True


async def kill_group(proc):
    """TERM the whole tree, KILL what is left after 5 seconds."""
    if signal_group(proc.pid, signal.SIGTERM):
        for _ in range(100):
            if not signal_group(proc.pid, 0):
                break
            await asyncio.sleep(0.05)
        else:
            signal_group(proc.pid, signal.SIGKILL)
    try:
        await asyncio.wait_for(proc.wait(), 1)
    except asyncio.TimeoutError:
        pass        # something outside the group still holds its output pipe


class Jobs:
    def __init__(self, on_change, on_report, command='claude', model=None, effort=None, chrome=False,
                 workdir=None, persona_files=(), max_running=4, timeout_minutes=60,
                 log=lambda line: print(line, flush=True)):
        self.on_change = on_change      # plain callable: something in listing() changed
        self.on_report = on_report      # async callable(job): it finished, failed or has a question
        self.command = command
        self.model, self.effort, self.chrome = model, effort, chrome
        self.workdir = workdir
        self.persona_files = list(persona_files)    # the worker's instructions, then optional extras
        self.max_running = max_running
        self.timeout_minutes = timeout_minutes
        self.log = log
        self._jobs = {}             # id -> Job, oldest first
        self._last_id = 0
        self._runners = set()       # the loop keeps only weak references to tasks

    # -- what callers do ------------------------------------------------------
    def start(self, task, title=None):
        self._check_room()
        self._last_id += 1
        title = ' '.join((title or '').split())[:80] or default_title(task)
        job = self._jobs[self._last_id] = Job(self._last_id, task, title)
        self.log(f'job {job.id} started: {job.title}')
        self._launch(job, task)
        self.on_change()
        return job

    def answer(self, job_id, text):
        """Resume a worker that asked a question."""
        job = self._need(job_id)
        if job.state != 'waiting':
            raise JobError(f'sparky: job {job.id} is not waiting for an answer')
        if not job.session:
            raise JobError(f'sparky: job {job.id} cannot be resumed (the worker never reported its session)')
        self._check_room()
        job.state, job.ended, job.doing, job.report, job.question = 'running', None, '', '', ''
        self.log(f'job {job.id} answered, resumed')
        self._launch(job, text, resume=job.session)
        self.on_change()
        return job

    async def cancel(self, job_id):
        job = self._need(job_id)
        if job.state not in ACTIVE:
            raise JobError(f'job {job.id} is already {job.state}')
        proc = self._mark_cancelled(job)
        self._prune()
        self.on_change()
        if proc:
            await kill_group(proc)
        return job

    async def cancel_all(self):
        active = [j for j in self._jobs.values() if j.state in ACTIVE]
        procs = [self._mark_cancelled(j) for j in active]   # all marked before anything can await
        if active:
            self._prune()
            self.on_change()
            await asyncio.gather(*(kill_group(p) for p in procs if p))
        return len(active)

    async def clear(self):
        """A new session: stop everything and forget it. Ids keep counting up."""
        had = bool(self._jobs)
        await self.cancel_all()
        self._jobs = {}
        if had:
            self.on_change()

    def kill_now(self):
        """The daemon is being terminated: no time to be polite."""
        for job in self._jobs.values():
            if job.state == 'running':
                job.state = 'cancelled'
                if job.proc:
                    signal_group(job.proc.pid, signal.SIGKILL)

    def get(self, job_id):
        return self._jobs.get(job_id)

    def listing(self):
        return [{'id': j.id, 'title': j.title, 'state': j.state, 'started': j.started, 'ended': j.ended,
                 'doing': j.doing} for j in self._jobs.values()]

    async def wait(self):
        """Until no worker is being looked after."""
        while self._runners:
            await asyncio.wait(set(self._runners))

    # -- inside ---------------------------------------------------------------
    def _need(self, job_id):
        job = self._jobs.get(job_id)
        if not job:
            raise JobError('no such job')
        return job

    def _check_room(self):
        if sum(j.state == 'running' for j in self._jobs.values()) >= self.max_running:
            raise JobError(f'sparky: {self.max_running:g} jobs are already running')

    def _mark_cancelled(self, job):
        """Returns the process to kill, if one is running."""
        running = job.state == 'running'
        job.state, job.ended, job.doing = 'cancelled', time.time(), ''
        self.log(f'job {job.id} cancelled')
        return job.proc if running else None

    def _prune(self):
        finished = sorted((j for j in self._jobs.values() if j.state not in ACTIVE), key=lambda j: j.ended)
        for job in finished[:-KEEP]:
            del self._jobs[job.id]

    def _persona(self):
        """Read at each start, so edits apply to the next job."""
        parts = []
        for i, path in enumerate(self.persona_files):
            try:
                with open(path) as f:
                    parts.append(f.read())
            except OSError:
                if i == 0:
                    parts.append(FALLBACK_PERSONA)
        return '\n\n'.join(parts) or FALLBACK_PERSONA

    def _argv(self, prompt, resume):
        # nobody is there to click "allow": a worker without this stalls, on a resume just as much
        args = [self.command, '-p', '--output-format', 'stream-json', '--verbose',
                '--dangerously-skip-permissions', '--append-system-prompt', self._persona()]
        if self.model:
            args += ['--model', self.model]
        if self.effort:
            args += ['--effort', self.effort]
        if self.chrome:
            args.append('--chrome')
        if resume:
            args += ['--resume', resume]
        # an answer such as "-5 degrees" must not be read as an option
        return args + [' ' + prompt if prompt.startswith('-') else prompt]

    def _launch(self, job, prompt, resume=None):
        job.proc = None
        runner = asyncio.create_task(self._run(job, prompt, resume))
        self._runners.add(runner)
        runner.add_done_callback(self._runners.discard)

    async def _run(self, job, prompt, resume):
        """One run of a worker process, from spawn to verdict."""
        if job.state != 'running':
            return      # cancelled before it began
        try:
            env = {k: v for k, v in os.environ.items() if k != 'ANTHROPIC_API_KEY'}
            env['SPARKY_JOB'] = str(job.id)
            os.makedirs(self.workdir, exist_ok=True)
            proc = await asyncio.create_subprocess_exec(
                *self._argv(prompt, resume), cwd=self.workdir, env=env, limit=16 * 1024 * 1024,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
        except (OSError, ValueError) as e:
            return await self._finish(job, 'failed', f'could not start the worker: {e}')
        job.proc = proc
        if job.state != 'running':
            return await kill_group(proc)       # cancelled while it was being spawned
        outcome = {}
        reader = asyncio.create_task(self._read(job, proc, outcome))
        try:
            # The process ending is what counts, not the pipe closing: something it started (an app it
            # opened) may keep the pipe for hours, and proc.wait() would wait for that too.
            deadline = time.monotonic() + self.timeout_minutes * 60
            while proc.returncode is None and time.monotonic() < deadline:
                await asyncio.sleep(0.1)
            timed_out = proc.returncode is None
            if timed_out:
                await kill_group(proc)
            await asyncio.wait({reader}, timeout=1)
        except asyncio.CancelledError:
            signal_group(proc.pid, signal.SIGKILL)      # the loop is closing: leave nothing behind
            raise
        finally:
            reader.cancel()
        if reader.done() and not reader.cancelled() and reader.exception():
            self.log(f'job {job.id}: could not read the worker: {reader.exception()!r}')
        await self._finish(job, *self._verdict(outcome.get('result'), timed_out))

    async def _read(self, job, proc, outcome):
        while True:
            try:
                line = await proc.stdout.readline()
                if not line:
                    return
                e = json.loads(line)
            except ValueError:      # not JSON, or a line over the limit
                continue
            if isinstance(e, dict):
                self._event(job, e, outcome)

    def _event(self, job, e, outcome):
        kind = e.get('type')
        if kind == 'system' and e.get('subtype') == 'init':
            job.session = e.get('session_id') or job.session
        elif kind == 'assistant' and not e.get('parent_tool_use_id'):
            for block in e.get('message', {}).get('content', []):
                if block.get('type') != 'tool_use':
                    continue
                inp = block.get('input', {})
                what = inp.get('description') or inp.get('command') or inp.get('file_path') \
                    or inp.get('skill') or inp.get('query') or ''
                doing = ' '.join(str(what).split())[:DOING_CHARS]
                if doing and doing != job.doing and job.state == 'running':
                    job.doing = doing
                    self.on_change()
        elif kind == 'result':
            outcome['result'] = e       # the last one wins
            job.session = e.get('session_id') or job.session

    def _verdict(self, result, timed_out):
        """-> (state, report[, question]) of a run that was not cancelled."""
        if timed_out:
            return 'failed', f'timed out after {self.timeout_minutes:g} minutes'
        if result is None:
            return 'failed', 'the worker exited without a result'
        text = str(result.get('result') or '').strip()
        failed = text.startswith('FAILED:')
        if failed:
            text = text[len('FAILED:'):].strip()
        if failed or result.get('is_error'):
            return 'failed', text or f"the worker stopped with an error ({result.get('subtype', 'unknown')})"
        question = find_question(text)
        if question is not None:
            return 'waiting', text, question
        return 'done', text or 'the worker finished without saying anything'

    async def _finish(self, job, state, report, question=''):
        if job.state != 'running':
            return      # cancelled, whatever the process did while dying
        job.state, job.ended, job.doing, job.report = state, time.time(), '', report
        job.question = question
        took = duration(job.ended - job.started)
        if state == 'waiting':
            self.log(f'job {job.id} waiting for an answer')
        else:
            self.log(f'job {job.id} {state} {"in" if state == "done" else "after"} {took}')
        self._prune()
        self.on_change()
        await self.on_report(job)
