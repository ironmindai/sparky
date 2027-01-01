"""The orb's shapes, run in gjs from the same module the shell extension draws with. Skipped without gjs."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FACE = os.path.join(ROOT, 'extension', 'sparky@iron-mind.ai', 'face.js')

SCRIPT = '''
import {Orb} from 'file://%s';
const orb = new Orb({points: 460}), out = {};
orb.setPresence(1); orb.presence = 1;
function run(name, state, mic, seconds) {
    orb.setState(state);
    orb.setLevels(0, mic);
    let jump = 0, before = null;
    for (let t = 0; t < seconds; t += 1 / 60) {
        orb.update(1 / 60);
        const buf = new Array(960).fill(0);
        orb.sparks(buf, 240);
        if (before)
            for (let i = 0; i < 920; i += 4)
                jump = Math.max(jump, Math.hypot(buf[i] - before[i], buf[i + 1] - before[i + 1]));
        before = buf;
    }
    out[name] = {buf: before, ear: orb.ear, writing: orb.writing, jump, spin: orb.cur.spin};
}
run('idle', 'idle', 0, 2);
run('ear', 'hearing', 1500, 2);
run('processing', 'processing', 0, 1);
run('thinking', 'thinking', 0, 3);
orb.setParty(true);
run('party', 'idle', 0, 3);
out.party.party = orb.party;
run('partyListening', 'hearing', 1500, 2);
out.partyListening.party = orb.party;
orb.setParty(false);
run('after', 'idle', 0, 3);
out.after.party = orb.party;
print(JSON.stringify(out));
'''


MODES = '''
import {faceMode} from 'file://%s';
const out = [];
for (const pref of ['auto', 'companion', 'ambient', 'hidden'])
    for (const state of ['idle', 'speaking', 'quiet'])
        for (let n = 0; n < 16; n++) {
            const [away, engaged, dancing, radio] = [0, 1, 2, 3].map(b => !!(n & 1 << b));
            const c = {pref, state, away, engaged, dancing, radio};
            out.push({...c, mode: faceMode(c)});
        }
print(JSON.stringify(out));
'''


def gjs(script):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, 'script.js')
        with open(path, 'w') as f:
            f.write(script % FACE)
        done = subprocess.run(['gjs', '-m', path], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(done.stdout)


@unittest.skipUnless(shutil.which('gjs'), 'gjs is not installed')
class Modes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = gjs(MODES)

    def mode(self, **want):
        base = dict(pref='auto', state='idle', away=False, engaged=False, dancing=False, radio=False)
        base.update(want)
        return next(c['mode'] for c in self.cases if all(c[k] == v for k, v in base.items()))

    def test_never_full_screen_with_the_radio_up(self):
        self.assertEqual([c for c in self.cases if c['radio'] and c['mode'] == 'ambient'], [])

    def test_auto_with_the_radio_up(self):
        self.assertEqual(self.mode(radio=True), 'hidden')                     # paused
        self.assertEqual(self.mode(radio=True, dancing=True), 'companion')    # playing
        self.assertEqual(self.mode(radio=True, engaged=True), 'companion')
        self.assertEqual(self.mode(pref='ambient', radio=True), 'companion')  # even when asked for

    def test_auto_is_never_full_screen(self):
        self.assertEqual([c for c in self.cases if c['pref'] == 'auto' and c['mode'] == 'ambient'], [])

    def test_without_the_radio(self):
        self.assertEqual(self.mode(), 'hidden')
        self.assertEqual(self.mode(engaged=True), 'companion')
        self.assertEqual(self.mode(dancing=True), 'companion')
        self.assertEqual(self.mode(pref='ambient'), 'ambient')                # `sparky face full`
        self.assertEqual(self.mode(pref='ambient', away=True), 'companion')
        self.assertEqual(self.mode(pref='ambient', state='quiet'), 'hidden')


@unittest.skipUnless(shutil.which('gjs'), 'gjs is not installed')
class Shapes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = gjs(SCRIPT)

    def points(self, name):
        buf = self.out[name]['buf']
        return [(buf[i], buf[i + 1]) for i in range(0, len(buf), 4) if buf[i + 3] > 0]

    def test_each_state_takes_its_shape_and_leaves_it(self):
        for name, ear, writing in (('idle', 0, 0), ('ear', 1, 0), ('processing', 0, 1), ('thinking', 0, 0)):
            with self.subTest(name):
                self.assertAlmostEqual(self.out[name]['ear'], ear, delta=0.02)
                self.assertAlmostEqual(self.out[name]['writing'], writing, delta=0.02)

    def test_shapes_stay_in_the_box(self):
        for name in ('ear', 'processing'):
            points = self.points(name)
            self.assertEqual(len(points), 230)
            self.assertTrue(all(0.05 < x < 0.95 and 0.05 < y < 0.95 for x, y in points), name)

    def test_processing_is_lines_of_writing(self):
        rows = [y for _, y in self.points('processing')]
        self.assertTrue(all(min(abs(y - line) for line in (0.37, 0.50, 0.63)) < 0.05 for y in rows))

    def test_changes_are_smooth(self):
        for name, result in self.out.items():
            self.assertLess(result['jump'], 0.1, f'{name}: a spark jumped in one frame')

    def test_the_party_is_only_for_an_idle_orb_and_ends_with_the_music(self):
        self.assertGreater(self.out['party']['party'], 0.95)
        self.assertEqual(self.out['partyListening']['party'], 0)
        self.assertAlmostEqual(self.out['partyListening']['ear'], 1, delta=0.02)
        self.assertEqual(self.out['after']['party'], 0)
        self.assertTrue(all(0.02 < x < 0.98 and 0.02 < y < 0.98 for x, y in self.points('party')))

    def test_thinking_spins_fast_enough_to_tell_apart(self):
        self.assertAlmostEqual(self.out['thinking']['spin'], 2.70, delta=0.02)


if __name__ == '__main__':
    unittest.main()
