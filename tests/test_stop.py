"""What a "stop" detector hit does: no audio, no daemon."""
import asyncio
import os
import sys
import time
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sparky import daemon      # noqa: E402


class StopDetector(unittest.IsolatedAsyncioTestCase):
    async def hit(self, busy, speaking, audible, barge_in=True):
        """-> (what the detector did, whether it halted at once, whether it paused the voice)."""
        halts = []

        async def halt(dormant):
            halts.append(dormant)

        s = daemon.Sparky.__new__(daemon.Sparky)
        s.quiet = s.deaf = s.halting = False
        s.trainer = s.kw = None
        s.hearing, s.heard_end = True, time.monotonic()
        s.brain = types.SimpleNamespace(busy=busy)
        s.hold_epoch = 0
        s.cfg = {'barge_in': barge_in}
        s.loop = types.SimpleNamespace(call_later=lambda *a: None)
        s.paused = []
        s.voice = types.SimpleNamespace(speaking=speaking, audible=audible, pause=lambda: s.paused.append(1))
        s._kw_halt = halt
        s.keyword('stop', 0.9)
        await asyncio.sleep(0)
        return s.kw and s.kw[0], bool(halts), bool(s.paused)

    async def test_pauses_over_audible_speech_and_never_halts_unconfirmed(self):
        # Audible: go quiet at once, but only the words may halt (the detector fires on ordinary speech).
        self.assertEqual(await self.hit(busy=True, speaking=True, audible=True), ('stop?', False, True))
        self.assertEqual(await self.hit(busy=True, speaking=True, audible=False), ('stop?', False, False))
        self.assertEqual(await self.hit(busy=False, speaking=True, audible=False), ('stop?', False, False))
        self.assertEqual(await self.hit(busy=True, speaking=False, audible=False), ('stop?', False, False))
        self.assertEqual(await self.hit(busy=False, speaking=False, audible=False), (None, False, False))
        # barge_in off: it talks on until the words confirm it.
        self.assertEqual(await self.hit(busy=True, speaking=True, audible=True, barge_in=False), ('stop?', False, False))


if __name__ == '__main__':
    unittest.main()
