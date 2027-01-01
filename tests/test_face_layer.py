"""`sparky face top` and `under`: the daemon remembers the choice and tells the extension."""
import asyncio
import json
import unittest
from unittest import mock

from sparky import daemon


class Writer:
    def write(self, data):
        pass

    def close(self):
        pass


class OnTop(unittest.TestCase):
    def send(self, *modes):
        sent = []

        async def emit(event, **_):
            sent.append(event)

        async def run():
            reader = asyncio.StreamReader()
            for mode in modes:
                reader.feed_data((json.dumps({'cmd': 'face', 'mode': mode}) + '\n').encode())
            reader.feed_eof()
            await daemon.Sparky.client(me, reader, Writer())

        me = mock.Mock(cfg=dict(daemon.DEFAULTS), history=[], clients=set(), level_clients=set(), mail_writer=None,
                       emit=emit)
        me.status.return_value = {}
        with mock.patch.object(daemon, 'save_setting') as save:
            asyncio.run(run())
        return me.cfg, save.call_args_list, sent

    def test_off_by_default(self):
        self.assertIs(daemon.DEFAULTS['face_on_top'], False)

    def test_top_and_under_are_saved_and_announced(self):
        cfg, saved, sent = self.send('top')
        self.assertIs(cfg['face_on_top'], True)
        self.assertEqual(saved, [mock.call('face_on_top', True)])
        self.assertIs(sent[0]['on_top'], True)
        cfg, saved, sent = self.send('top', 'under')
        self.assertIs(cfg['face_on_top'], False)
        self.assertEqual(saved[-1], mock.call('face_on_top', False))
        self.assertIs(sent[-1]['on_top'], False)

    def test_the_look_is_left_alone(self):
        cfg, _, sent = self.send('top')
        self.assertEqual(cfg['face'], daemon.DEFAULTS['face'])
        self.assertNotIn('mode', sent[0])


if __name__ == '__main__':
    unittest.main()
