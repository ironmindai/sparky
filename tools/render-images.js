// Renders the orb's states to PNG files, offscreen, from the same drawing module the extension uses.
// Used for the README images:  gjs -m tools/render-images.js docs/images
import Cairo from 'cairo';
import {Orb} from '../extension/sparky@iron-mind.ai/face.js';

const out = ARGV[0] ?? 'docs/images';
const SIZE = 420, TAU = Math.PI * 2;
const STATES = [['idle', 0.03, 0], ['hearing', 0.35, 1100], ['thinking', 0.1, 0], ['speaking', 0.85, 0]];

function frame(state, level, mic, seconds) {
    const orb = new Orb({points: 700});
    orb.setState(state);
    orb.setLevels(level, mic);
    orb.setPresence(1); orb.presence = 1;
    for (let t = 0; t < seconds; t += 1 / 30) orb.update(1 / 30);
    const surf = new Cairo.ImageSurface(Cairo.Format.ARGB32, SIZE * 2, SIZE * 2);
    surf.setDeviceScale(2, 2);
    const cr = new Cairo.Context(surf);
    const bg = new Cairo.RadialGradient(SIZE / 2, SIZE * 0.46, 0, SIZE / 2, SIZE * 0.46, SIZE * 0.75);
    bg.addColorStopRGBA(0, 0.075, 0.09, 0.14, 1); bg.addColorStopRGBA(1, 0.035, 0.043, 0.063, 1);
    cr.setSource(bg); cr.paint();
    orb.draw(cr, SIZE, SIZE, 2);
    surf.writeToPNG(`${out}/orb-${state}.png`);
}
for (const [state, level, mic] of STATES) frame(state, level, mic, state === 'speaking' ? 3.1 : 2.2);
print('rendered', STATES.length, 'states to', out);
