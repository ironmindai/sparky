import Cairo from 'cairo';
import GLib from 'gi://GLib';
import {Orb} from '../extension/sparky@iron-mind.ai/face.js';
function run(label, patch) {
    const orb = new Orb({points: 640}); orb.setState('speaking'); orb.presence = 1;
    const orig = orb.paintGlow.bind(orb);
    orb.paintGlow = (cr, cx, cy, reach, alpha) => patch(orig, cr, cx, cy, reach, alpha);
    const out = [];
    for (const size of [250, 420]) {
        const surf = new Cairo.ImageSurface(Cairo.Format.ARGB32, size, size), cr = new Cairo.Context(surf);
        const t0 = GLib.get_monotonic_time(); const N = 60;
        for (let i = 0; i < N; i++) { orb.setLevels(0.4 + 0.3 * Math.sin(i / 5), 0); orb.update(1 / 60); cr.setOperator(Cairo.Operator.CLEAR); cr.paint(); cr.setOperator(Cairo.Operator.OVER); orb.draw(cr, size, size); }
        out.push(`${size}px ${((GLib.get_monotonic_time() - t0) / N / 1000).toFixed(1)} ms`);
    }
    print(label.padEnd(34), out.join('   '));
}
run('everything', (o, ...a) => o(...a));
run('no big glows (reach>60px)', (o, cr, cx, cy, r, a) => { if (r < 40) o(cr, cx, cy, r, a); });
run('no point halos (reach<40)', (o, cr, cx, cy, r, a) => { if (r > 40) o(cr, cx, cy, r, a); });
run('no glow paints at all', () => {});
