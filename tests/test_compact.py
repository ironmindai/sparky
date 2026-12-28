"""The spoken "compact" command and the brain's compact plumbing: no audio, no Claude process."""
import asyncio
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sparky import daemon      # noqa: E402
from sparky.brain import Brain  # noqa: E402


class Compact(unittest.IsolatedAsyncioTestCase):
    def test_phrases(self):
        for ok in ('compact', 'compact the session', 'please compact your context', 'summarize the conversation',
                   'compress the session please'):
            self.assertTrue(daemon.COMPACT_RE.match(ok), ok)
        for no in ('compact disc player', 'can you compact the code in main', 'new session', 'summarize this file'):
            self.assertFalse(daemon.COMPACT_RE.match(no), no)

    async def test_boundary_and_usage(self):
        events = []

        async def emit(e):
            events.append(e)
        b = Brain(emit, 'p')
        await b._handle({'type': 'assistant', 'message': {'content': [], 'usage': {
            'input_tokens': 2, 'cache_read_input_tokens': 1000, 'cache_creation_input_tokens': 50}}})
        self.assertEqual(b.context, 1052)
        await b._handle({'type': 'system', 'subtype': 'compact_boundary',
                         'compact_metadata': {'trigger': 'auto', 'pre_tokens': 200000, 'post_tokens': 12000}})
        self.assertEqual((b.context, events[-1]['type'], events[-1]['trigger']), (12000, 'compact', 'auto'))
        b.compacting, b.busy = True, True
        await b._handle({'type': 'result', 'result': ''})
        self.assertEqual((events[-1]['type'], b.compacting), ('compacted', False))   # not a spoken reply

    async def test_flags_stay_on_this_process(self):
        b = Brain(None, 'p', autocompact=200000, compact_file=os.path.join(daemon.HERE, 'compact.md'))
        seen = {}

        async def fake(*args, **kw):
            seen['args'] = args
            raise RuntimeError('stop here')
        orig, asyncio.create_subprocess_exec = asyncio.create_subprocess_exec, fake
        try:
            with self.assertRaises(RuntimeError):
                await b.start()
        finally:
            asyncio.create_subprocess_exec = orig
        a = list(seen['args'])
        self.assertEqual(a[a.index('--autocompact') + 1], '200000')
        hook = json.loads(a[a.index('--settings') + 1])['hooks']['PreCompact'][0]['hooks'][0]['command']
        self.assertTrue(hook.startswith('cat ') and hook.endswith('compact.md'))


if __name__ == '__main__':
    unittest.main()
