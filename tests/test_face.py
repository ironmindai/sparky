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
print(JSON.stringify(out));
'''


@unittest.skipUnless(shutil.which('gjs'), 'gjs is not installed')
class Shapes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'shapes.js')
            with open(path, 'w') as f:
                f.write(SCRIPT % FACE)
            done = subprocess.run(['gjs', '-m', path], capture_output=True, text=True, timeout=60, check=True)
        cls.out = json.loads(done.stdout)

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

    def test_thinking_spins_a_little_faster_than_before(self):
        self.assertAlmostEqual(self.out['thinking']['spin'], 1.35, delta=0.02)


if __name__ == '__main__':
    unittest.main()
