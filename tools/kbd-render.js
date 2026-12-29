// Renders the virtual keyboard offscreen from a recorded session, for looking at the drawing without a camera.
//   python3 tools/kbd-scenario.py > /tmp/kbd.jsonl && gjs -m tools/kbd-render.js /tmp/kbd.jsonl /tmp/out
// The recording is the socket protocol of sparky/kbd.py, one JSON object per line, plus {"snap": "name"} lines
// that write a PNG of the picture at that moment.
import Cairo from 'cairo';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {KeyboardView, keysBox} from '../extension/sparky@iron-mind.ai/keyboard.js';

const [path, out = '.'] = ARGV;
const W = 1500, DS = 1;
const view = new KeyboardView();
const [, bytes] = Gio.File.new_for_path(path).load_contents(null);
const lines = new TextDecoder().decode(bytes).split('\n').filter(Boolean).map(l => JSON.parse(l));
let H = 0;
for (const m of lines) {
    if (m.type === 'layout') { view.setLayout(m); view.presence = 1; H = Math.round(keysBox(W, m.aspect).height); }
    else if (m.type === 'frame') { view.setFrame(m); view.update(1 / 30); }
    else if (m.snap) {
        const surf = new Cairo.ImageSurface(Cairo.Format.ARGB32, W * DS, H * DS);
        surf.setDeviceScale(DS, DS);
        const cr = new Cairo.Context(surf);
        cr.setSourceRGBA(0.035, 0.043, 0.063, 1); cr.paint();
        const t0 = GLib.get_monotonic_time();
        view.draw(cr, W, H, DS);
        print(`draw ${((GLib.get_monotonic_time() - t0) / 1000).toFixed(1)} ms`);
        surf.writeToPNG(`${out}/kbd-${m.snap}.png`);
        print('wrote', m.snap);
    }
}
