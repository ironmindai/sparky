"""The brain: one long-lived headless Claude Code process, fed over stream-json.

Uses whatever the installed `claude` is logged in with (the subscription), so
there is no API key anywhere in Sparky. A reset is simply a new process.
"""
import asyncio
import json
import os
import shlex
import signal


class Brain:
    def __init__(self, emit, persona, model=None, workdir=None, command='claude', chrome=False,
                 effort=None, autocompact=None, compact_file=None):
        self.emit = emit            # async callable(event dict)
        self.persona = persona
        self.persona_file = None
        self.persona_local = None       # optional extra instructions, appended (the user's own setup)
        self.model = model
        self.workdir = workdir
        self.command = command
        self.chrome = chrome        # give it the Claude in Chrome browser tools
        self.effort = effort        # reasoning effort; None = Claude Code's setting
        self.autocompact = autocompact      # compact the session by itself above this many tokens (>= 100000)
        self.compact_file = compact_file    # what a compaction summary must keep (read by a hook on this process only)
        self.context = 0                    # tokens in the context as of the last reply
        self.compacting = False
        self.proc = None
        self.busy = False
        self.session = None
        self._reader = None
        self._text = []             # text of the turn so far

    async def start(self):
        if self.persona_file:      # re-read at every new session: instruction changes apply on "new session"
            try:
                with open(self.persona_file) as f:
                    self.persona = f.read()
                if self.persona_local and os.path.isfile(self.persona_local):
                    with open(self.persona_local) as f:
                        self.persona += '\n\n' + f.read()
            except OSError:
                pass
        args = [self.command, '-p', '--input-format', 'stream-json',
                '--output-format', 'stream-json', '--verbose', '--include-partial-messages',
                '--dangerously-skip-permissions', '--append-system-prompt', self.persona]
        if self.model:
            args += ['--model', self.model]
        if self.effort:
            args += ['--effort', self.effort]
        if self.chrome:
            args.append('--chrome')
        if self.autocompact:
            args += ['--autocompact', str(int(self.autocompact))]
        if self.compact_file and os.path.isfile(self.compact_file):
            # Passed to this process alone: the user's own Claude Code settings are never touched.
            hook = {'hooks': {'PreCompact': [{'matcher': '', 'hooks': [
                {'type': 'command', 'command': 'cat ' + shlex.quote(self.compact_file)}]}]}}
            args += ['--settings', json.dumps(hook)]
        env = {k: v for k, v in os.environ.items() if k != 'ANTHROPIC_API_KEY'}
        self.proc = await asyncio.create_subprocess_exec(
            *args, cwd=self.workdir, env=env, limit=16 * 1024 * 1024,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
        self.busy = False
        self.session = None     # known once the new process reports in
        self._text = []
        self._reader = asyncio.create_task(self._read(self.proc))

    async def stop(self):
        proc, self.proc = self.proc, None
        if self._reader:
            self._reader.cancel()
        if proc and proc.returncode is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except asyncio.TimeoutError:
                os.killpg(proc.pid, signal.SIGKILL)

    async def reset(self):
        await self.stop()
        await self.start()

    async def ask(self, text):
        if self.proc is None or self.proc.returncode is not None:
            await self.start()
        msg = {'type': 'user', 'message': {'role': 'user', 'content': text},
               'parent_tool_use_id': None}
        self.busy = True
        self.proc.stdin.write((json.dumps(msg) + '\n').encode())
        await self.proc.stdin.drain()

    async def compact(self, instructions=''):
        """Compact the session now, in place. `instructions` adds to what the PreCompact hook asks to keep."""
        if self.proc is None or self.proc.returncode is not None or self.busy:
            return False
        self.compacting = True
        await self.ask('/compact ' + instructions.strip())
        return True

    async def interrupt(self):
        """Abandon the turn in progress but keep the conversation."""
        if self.proc and self.busy:
            req = {'type': 'control_request', 'request_id': f'int-{os.urandom(4).hex()}',
                   'request': {'subtype': 'interrupt'}}
            self.proc.stdin.write((json.dumps(req) + '\n').encode())
            await self.proc.stdin.drain()

    async def _read(self, proc):
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                await self._handle(event)
        except asyncio.CancelledError:
            return
        if proc is self.proc:  # died on its own
            self.busy = False
            await self.emit({'type': 'error', 'text': 'Claude Code exited; it restarts on the next request.'})
            await self.emit({'type': 'done', 'text': '', 'error': True})

    async def _handle(self, e):
        kind = e.get('type')
        if kind == 'system' and e.get('subtype') == 'init':
            self.session = e.get('session_id')
            await self.emit({'type': 'ready', 'session': self.session, 'model': e.get('model'),
                             'auth': e.get('apiKeySource')})
        elif kind == 'stream_event' and not e.get('parent_tool_use_id'):
            ev = e.get('event', {})
            delta = ev.get('delta', {})
            if ev.get('type') == 'message_start' and not self.busy:
                # A turn nobody asked for (its own background command ended). Keyed on the start of a
                # message, so the tail of an interrupted turn cannot set it.
                self.busy = True
                self._text = []
                await self.emit({'type': 'turn'})
            elif ev.get('type') == 'content_block_delta' and delta.get('type') == 'text_delta':
                self._text.append(delta['text'])
                await self.emit({'type': 'delta', 'text': delta['text']})
            elif ev.get('type') == 'content_block_stop':
                await self.emit({'type': 'delta', 'text': '\n'})
        elif kind == 'system' and e.get('subtype') == 'compact_boundary':
            m = e.get('compact_metadata') or {}
            self.context = m.get('post_tokens') or self.context
            print(f"compacted ({m.get('trigger')}): {m.get('pre_tokens')} -> {m.get('post_tokens')} tokens "
                  f"in {(m.get('duration_ms') or 0) / 1000:.1f}s", flush=True)
            await self.emit({'type': 'compact', 'before': m.get('pre_tokens'), 'after': m.get('post_tokens'),
                             'trigger': m.get('trigger')})
        elif kind == 'assistant' and not e.get('parent_tool_use_id'):
            u = (e.get('message') or {}).get('usage') or {}
            if u:
                self.context = (u.get('input_tokens') or 0) + (u.get('cache_read_input_tokens') or 0) \
                    + (u.get('cache_creation_input_tokens') or 0)
            for block in e.get('message', {}).get('content', []):
                if block.get('type') == 'tool_use':
                    inp = block.get('input', {})
                    what = inp.get('description') or inp.get('command') or inp.get('file_path') \
                        or inp.get('skill') or inp.get('query') or ''
                    await self.emit({'type': 'tool', 'name': block.get('name'), 'text': str(what)[:160]})
        elif kind == 'result':
            self.busy = False
            text = e.get('result') or ''.join(self._text).strip()
            self._text = []
            if self.compacting:
                self.compacting = False
                return await self.emit({'type': 'compacted'})
            await self.emit({'type': 'done', 'text': text, 'error': bool(e.get('is_error')),
                             'ms': e.get('duration_ms'), 'turns': e.get('num_turns')})
