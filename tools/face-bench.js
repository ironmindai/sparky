// Real per-frame cost of the orb: draws onto an in-memory Cairo surface, so every pixel is actually painted.
import Cairo from 'cairo';
import GLib from 'gi://GLib';
import {Orb} from '../extension/sparky@iron-mind.ai/face.js';
const orb = new Orb({points: Number(ARGV[0] ?? 640)});
orb.setState('speaking'); orb.setLevels(0.6, 0); orb.presence = 1;
for (const size of [150, 250, 420, 700]) {
    const surf = new Cairo.ImageSurface(Cairo.Format.ARGB32, size, size), cr = new Cairo.Context(surf);
    const t0 = GLib.get_monotonic_time(); const N = 90;
    for (let i = 0; i < N; i++) { orb.setLevels(0.3 + 0.3 * Math.sin(i / 5), 0); orb.update(1 / 60); cr.setOperator(Cairo.Operator.CLEAR); cr.paint(); cr.setOperator(Cairo.Operator.OVER); orb.draw(cr, size, size); }
    print(`${size}x${size}: ${((GLib.get_monotonic_time() - t0) / N / 1000).toFixed(2)} ms per frame`);
}
