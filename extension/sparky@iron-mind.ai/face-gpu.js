// The orb drawn by the graphics chip: one actor, one shader, one draw call.
//
// Every frame the CPU only works out where the sparks are (face.js, a few hundred points) and hands
// them to a fragment shader as a uniform array; the GPU paints each screen pixel from them. That is
// why it is sharp at any size and costs the processor almost nothing. It needs nothing but the
// OpenGL the desktop already runs on, so any integrated graphics will do. If the shader cannot be
// built, the overlay falls back to the Cairo drawing in face.js.

import Cogl from 'gi://Cogl';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Shell from 'gi://Shell';

import {BINS} from './face.js';

export const MAX_POINTS = 240;      // size of the shader's array of sparks

const FRAGMENT = `
    vec2 uv = cogl_tex_coord_in[0].xy;
    vec2 c = uv - vec2(0.5);
    float light = 0.0;
    for (int i = 0; i < ${MAX_POINTS}; i++) {
        vec4 q = P[i];
        if (q.w <= 0.0) break;                     // the rest of the array is unused
        vec2 d = uv - q.xy;
        float r2 = dot(d, d);
        float s2 = q.z * q.z;
        if (r2 > s2 * 70.0) continue;              // too far to matter
        float k = s2 / (r2 + s2);                  // a bright pinpoint with soft tails
        float h = s2 * 8.0;
        light += q.w * (k * k + 0.10 * h / (r2 + h));
    }
    float rr = dot(c, c);
    light += U0.x * exp(-rr / 0.060) + U0.y * exp(-rr / 0.0085);
    light += U1.y * exp(-pow((sqrt(rr) - U1.x) * 55.0, 2.0));
    vec3 rgb = COL * light;
    rgb = mix(rgb, vec3(1.0), clamp(light - 1.0, 0.0, 1.0) * 0.55);     // the hottest spots go white
    float a = clamp(max(rgb.r, max(rgb.g, rgb.b)), 0.0, 1.0);
    rgb = min(rgb, vec3(1.0));
    float n = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5;
    cogl_color_out = vec4(rgb * U0.z + n * a * U0.z / 255.0, a * U0.z);
`;

let EffectClass = null;

function effectClass() {
    // Registered once per load of the extension; the name must be new each time it is reloaded in a session.
    EffectClass ??= GObject.registerClass({GTypeName: `SparkyOrbEffect${GLib.get_monotonic_time()}`},
        class SparkyOrbEffect extends Shell.GLSLEffect {
            vfunc_build_pipeline() {
                const decl = `uniform vec3 COL; uniform vec4 U0; uniform vec4 U1; uniform vec4 P[${MAX_POINTS}];`;
                this.add_glsl_snippet(Cogl.SnippetHook.FRAGMENT, decl, FRAGMENT, false);
            }
        });
    return EffectClass;
}

export class GpuOrb {
    constructor(orb) {
        this.orb = orb;
        this.fx = new (effectClass())();
        this._loc = null;
        this._buf = new Array(MAX_POINTS * 4).fill(0);
        this.maxPoints = MAX_POINTS;
    }

    attach(actor) {
        this._actor = actor;
        actor.add_effect(this.fx);
    }

    detach() {
        this._actor?.remove_effect(this.fx);
        this._actor = null;
    }

    // Work out this frame and hand it to the shader. The actor is a square of any size.
    update() {
        const orb = this.orb, p = orb.presence;
        const base = 0.215 * orb.cur.pull * (0.8 + 0.2 * p) * (1 + 0.025 * Math.sin(orb.t * 0.9));
        const dim = orb.cur.dim * p, L = orb.level;
        const step = Math.max(orb.detail | 0 || 1, Math.ceil(orb.n / this.maxPoints));
        orb.project(0.5, 0.5, base, 1, 0.0016, step);

        const buf = this._buf;
        let o = 0;
        for (let i = 0; i < orb.n; i += step) {
            const b = orb.bin[i];
            buf[o++] = orb.sx[i]; buf[o++] = orb.sy[i];
            buf[o++] = orb.sr[i] * 1.5;
            buf[o++] = (0.14 + 0.62 * (b + 0.5) / BINS) * (b < 2 ? 0.7 : 1) * 1.15;
        }
        for (; o < buf.length; o += 4)      // mark the unused tail so the shader stops early
            buf[o + 3] = 0;

        let ringR = 0, ringA = 0;
        if (orb.pulseT < 1) {
            const q = orb.pulseT;
            ringR = base * (1.05 + 1.7 * (1 - Math.pow(1 - q, 3)));
            ringA = 0.7 * (1 - q) * (1 - q);
        }
        if (this._loc === null || this._loc.some(l => l < 0)) {
            const loc = ['U0', 'U1', 'P', 'COL'].map(n => this.fx.get_uniform_location(n));
            if (loc.some(l => l < 0))
                return;             // the pipeline is built on the first paint
            this._loc = loc;
        }
        this.fx.set_uniform_float(this._loc[0], 4, [Math.min(1, (orb.cur.glow * 2.0 + 0.45 * L) * dim),
            Math.min(1, (0.16 + 0.50 * L) * dim), dim, 0]);
        this.fx.set_uniform_float(this._loc[1], 4, [ringR, ringA, 0, 0]);
        this.fx.set_uniform_float(this._loc[2], 4, buf);
        this.fx.set_uniform_float(this._loc[3], 3, orb.color.map(v => v / 255));
    }
}
