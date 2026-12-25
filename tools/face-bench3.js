import Cairo from 'cairo';
import GLib from 'gi://GLib';
import {Orb} from '../extension/sparky@iron-mind.ai/face.js';
const orb = new Orb({points: 460}); orb.setState('speaking'); orb.presence = 1;
for (const scale of [1, 1.667]) {
    const logical = 260, dev = Math.round(logical * scale);
    const surf = new Cairo.ImageSurface(Cairo.Format.ARGB32, dev, dev);
    let ok = true;
    try { surf.setDeviceScale(scale, scale); } catch (e) { ok = false; }
    const cr = new Cairo.Context(surf);
    if (!ok) cr.scale(scale, scale);       // same effect on the drawing, if the surface cannot carry the scale itself
    const t0 = GLib.get_monotonic_time(); const N = 60;
    for (let i = 0; i < N; i++) { orb.setLevels(0.4 + 0.3 * Math.sin(i / 5), 0); orb.update(1 / 60); cr.save(); cr.setOperator(Cairo.Operator.CLEAR); cr.paint(); cr.restore(); orb.draw(cr, logical, logical, scale); }
    print(`scale ${scale}: ${((GLib.get_monotonic_time() - t0) / N / 1000).toFixed(2)} ms per frame (device ${dev}px, setDeviceScale ${ok ? 'ok' : 'unavailable'})`);
}
