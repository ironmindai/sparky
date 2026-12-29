// The virtual keyboard drawn by the graphics chip, the way face-gpu.js draws the orb: one actor, one
// fragment shader, one draw call. The CPU only eases the state (keyboard.js, a few numbers per key) and
// uploads it; the GPU paints every pixel: the outline of the key in focus, the countdown, the detected hands, the
// fingertips and ripples. Text is the one thing a shader cannot do, so the labels sit on a second, still
// layer that is repainted only when a label changes (shift, caps, the key in focus), not every frame.

import Cogl from 'gi://Cogl';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Shell from 'gi://Shell';

import {keysBox, PANEL, TILE} from './keyboard.js';

const glsl = c => `vec3(${c.map(v => (v / 255).toFixed(4)).join(', ')})`;

export const MAX_KEYS = 64;

const DECL = `
uniform vec4 G;     // widget width, height (px), time (s), presence
uniform vec4 H;     // top of the keys (px), one key height (px), characters typed, hand opacity
uniform vec3 COL;
uniform vec4 K[${MAX_KEYS}];    // each key: x, y, w, h in px (w = 0 ends the list)
uniform vec4 S[${MAX_KEYS}];    // each key: focus, dwell progress, latched, press pop
uniform vec4 T[2];              // fingertips: x, y, progress, opacity
uniform vec4 X;                 // x: 1 while the last character is shown in place of the last dot
uniform vec4 R[4];              // ripples: x, y, progress (negative = unused), 0
uniform vec2 L[42];             // the two detected hands: 21 landmarks each, in px
uniform vec4 HB[2];             // and each hand's box (minx, miny, maxx, maxy); an empty box = no hand
float seg(vec2 p, vec2 a, vec2 b) { vec2 pa = p - a, ba = b - a; return length(pa - ba * clamp(dot(pa, ba) / max(dot(ba, ba), 1e-4), 0.0, 1.0)); }
float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
`;

const FRAGMENT = `
    vec2 p = cogl_tex_coord_in[0].xy * G.xy;
    float t = G.z, pres = G.w, U = H.y;
    vec3 green = vec3(0.408, 0.910, 0.651);
    vec3 white = vec3(1.0, 0.98, 0.94);
    vec3 light = vec3(0.0);

    // The solid board: an opaque panel with a thin edge, then a tile for each key. Light is added on top.
    vec2 pq = abs(p - G.xy * 0.5) - (G.xy * 0.5 - 0.3 * U);
    float psd = length(max(pq, 0.0)) + min(max(pq.x, pq.y), 0.0) - 0.3 * U;
    float board = 1.0 - smoothstep(-1.0, 0.0, psd);
    vec3 solid = mix(${glsl(PANEL)}, COL, 0.55 * smoothstep(-2.5, -1.5, psd));

    for (int i = 0; i < ${MAX_KEYS}; i++) {
        vec4 k = K[i];
        if (k.z <= 0.0) break;
        vec2 hs = k.zw * 0.5;
        vec2 d0 = p - (k.xy + hs);
        if (abs(d0.x) > hs.x + 0.3 * U || abs(d0.y) > hs.y + 0.3 * U) continue;
        vec4 s = S[i];
        float r = 0.2 * U;
        vec2 q = abs(d0) - (hs - 0.07 * U - r);
        float sd = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;     // 0 on the outline, negative inside
        vec3 base = mix(COL, green, s.z * 0.85);
        vec3 tile = mix(${glsl(TILE)}, COL, 0.22 * smoothstep(-2.0, -1.0, sd));
        solid = mix(solid, tile, 1.0 - smoothstep(-0.5, 0.5, sd));
        float focus = smoothstep(0.55, 1.0, s.x);       // only the key under the fingertip, not its neighbours
        float cap = 1.0 - smoothstep(-1.5, 1.5, sd);
        light += vec3(1.0, 0.97, 0.92) * cap * 0.07 * focus * pres + mix(COL, green, 0.6) * cap * (0.07 * s.z + 0.14 * s.w) * pres;
        if (abs(sd) < 0.12 * U && (focus > 0.01 || s.y > 0.0 || s.z > 0.05 || s.w > 0.01)) {
            float prog = s.y;
            float fr = fract(atan(d0.x / hs.x, -d0.y / hs.y) / 6.2831853);      // 0 at the top, clockwise
            float lit = (1.0 - smoothstep(prog - 0.02, prog, fr)) * step(0.002, prog);
            vec3 col = mix(base, mix(COL, green, 0.3 + 0.7 * prog), lit);
            float cs = 0.065 * U, sparks = 0.0;
            vec2 gi = floor(p / cs);
            for (int j = 0; j < 9; j++) {
                vec2 cell = gi + vec2(mod(float(j), 3.0) - 1.0, floor(float(j) / 3.0) - 1.0);
                float h1 = hash(cell);
                if (h1 < 0.38) continue;
                vec2 c = (cell + 0.15 + 0.7 * vec2(hash(cell + 17.3), hash(cell + 41.7))) * cs;
                vec2 dd = p - c;
                float s2 = pow((0.011 + 0.011 * h1) * U, 2.0);
                float kk = s2 / (dot(dd, dd) + s2);
                sparks += kk * kk * (0.82 + 0.18 * sin(t * (1.3 + h1) + h1 * 40.0));
            }
            float ring = exp(-pow(sd / (0.03 * U), 2.0));
            // The countdown is a clean line that draws itself round the key, with a bright head and a little dust.
            float line = exp(-pow(sd / (0.016 * U), 2.0));
            float head = exp(-pow((fr - prog) / 0.02, 2.0)) * step(0.002, prog) * exp(-pow(sd / (0.05 * U), 2.0));
            float track = 0.10 * focus + 0.35 * s.z + 0.30 * s.w;
            light += col * line * (track + 1.0 * lit) * pres;
            light += mix(col, white, 0.5) * head * 0.9 * pres;
            light += col * sparks * ring * (0.18 * focus + 0.10 * s.z + 0.15 * s.w + 0.35 * lit) * pres;
        }
    }

    // Fingertips: a small point, a faint ring that fills with the dwell.
    for (int i = 0; i < 2; i++) {
        vec4 tp = T[i];
        if (tp.w <= 0.0) continue;
        vec2 d = p - tp.xy;
        float rr = length(d), ringd = abs(rr - 0.30 * U);
        vec3 col = mix(mix(COL, green, tp.z), white, 0.5);
        float fr = fract(atan(d.x, -d.y) / 6.2831853);
        float arc = (1.0 - smoothstep(tp.z - 0.012, tp.z, fr)) * step(0.01, tp.z);
        float v = 0.30 * exp(-pow(rr / (0.22 * U), 2.0))
                + 0.95 * (1.0 - smoothstep(0.03 * U, 0.045 * U, rr))
                + 0.18 * exp(-pow(ringd / (0.012 * U), 2.0))
                + 0.95 * arc * exp(-pow(ringd / (0.018 * U), 2.0));
        light += col * v * tp.w * pres;
    }

    // The detected hands: thin lines and small joints, only inside each hand's box.
    for (int h = 0; h < 2; h++) {
        vec4 bb = HB[h];
        if (p.x < bb.x || p.y < bb.y || p.x > bb.z || p.y > bb.w) continue;
        float dl = 1e4, dj = 1e4;
        for (int f = 0; f < 5; f++) {
            for (int j = 0; j < 3; j++) {
                int a = h * 21 + 1 + 4 * f + j;
                dl = min(dl, seg(p, L[a], L[a + 1]));
            }
        }
        dl = min(dl, seg(p, L[h * 21], L[h * 21 + 1]));
        dl = min(dl, seg(p, L[h * 21], L[h * 21 + 5]));
        dl = min(dl, seg(p, L[h * 21 + 5], L[h * 21 + 9]));
        dl = min(dl, seg(p, L[h * 21 + 9], L[h * 21 + 13]));
        dl = min(dl, seg(p, L[h * 21 + 13], L[h * 21 + 17]));
        dl = min(dl, seg(p, L[h * 21], L[h * 21 + 17]));
        for (int i = 0; i < 21; i++)
            dj = min(dj, length(p - L[h * 21 + i]));
        float v = 0.38 * exp(-pow(dl / (0.011 * U), 2.0)) + 0.55 * (1.0 - smoothstep(0.022 * U, 0.034 * U, dj));
        light += mix(COL, white, 0.6) * v * 0.75 * H.w * pres;
    }

    // Ripples from keys just pressed.
    for (int i = 0; i < 4; i++) {
        vec4 rp = R[i];
        if (rp.z < 0.0) continue;
        float e = 1.0 - pow(1.0 - rp.z, 3.0);
        float rad = U * (0.35 + 0.55 * e);
        light += green * 0.4 * pow(1.0 - rp.z, 2.0) * exp(-pow((length(p - rp.xy) - rad) / (0.015 * U), 2.0)) * pres;
    }

    // One spark above the keys for each character typed (never which).
    if (p.y < H.x && H.z > 0.0) {
        float cnt = min(H.z, 30.0), step_ = 0.34 * U;
        for (int i = 0; i < 30; i++) {
            float fi = float(i);
            if (fi >= cnt) break;
            if (X.x > 0.5 && fi >= cnt - 1.0) break;
            vec2 d = p - vec2(G.x * 0.5 + (fi - (cnt - 1.0) * 0.5) * step_, H.x * 0.5);
            float rr = length(d);
            light += mix(COL, white, 0.3) * (0.5 * exp(-pow(rr / (0.16 * U), 2.0)) + 0.9 * (1.0 - smoothstep(0.04 * U, 0.06 * U, rr))) * pres;
        }
    }

    float a = clamp(max(light.r, max(light.g, light.b)), 0.0, 1.0);
    vec3 lrgb = min(light, vec3(1.0));
    float n = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5;
    float cover = board * smoothstep(0.0, 0.95, pres);       // fully opaque once it has faded in
    vec3 rgb = min(solid * cover + lrgb, vec3(1.0));
    float alpha = max(cover, a);
    cogl_color_out = vec4(rgb + n * alpha / 255.0, alpha);
`;

let EffectClass = null;

function effectClass() {
    EffectClass ??= GObject.registerClass({GTypeName: `SparkyKeyboardEffect${GLib.get_monotonic_time()}`},
        class SparkyKeyboardEffect extends Shell.GLSLEffect {
            vfunc_build_pipeline() {
                this.add_glsl_snippet(Cogl.SnippetHook.FRAGMENT, DECL, FRAGMENT, false);
            }
        });
    return EffectClass;
}

export class GpuKeyboard {
    constructor(view) {
        this.view = view;
        this.fx = new (effectClass())();
        this._loc = null;
        this._K = new Array(MAX_KEYS * 4).fill(0);
        this._S = new Array(MAX_KEYS * 4).fill(0);
        this._T = new Array(8).fill(0);
        this._R = new Array(16).fill(0);
        this._L = new Array(84).fill(0);
        this._HB = new Array(8).fill(0);
        this._keysFor = null;
    }

    attach(actor) { this._actor = actor; actor.add_effect(this.fx); }
    detach() { this._actor?.remove_effect(this.fx); this._actor = null; }

    // w x h is the size of the widget in pixels; keysBox says where the keys are inside it.
    update(w, h) {
        const v = this.view;
        if (!v.keys.length)
            return;
        const {x: left, y: top, w: kw, h: kh} = keysBox(w, v.aspect), U = kh * v.keys[0].h;
        if (this._keysFor !== `${w}x${h}x${v.keys.length}`) {       // key boxes only change with the size
            const K = this._K;
            K.fill(0);
            v.keys.forEach((k, i) => {
                K[i * 4] = left + k.x * kw; K[i * 4 + 1] = top + k.y * kh; K[i * 4 + 2] = k.w * kw; K[i * 4 + 3] = k.h * kh;
            });
            this._keysFor = `${w}x${h}x${v.keys.length}`;
        }
        const S = this._S;
        v.keys.forEach((k, i) => { S[i * 4] = k.hot; S[i * 4 + 1] = k.prog; S[i * 4 + 2] = k.latched; S[i * 4 + 3] = k.pop; });
        const T = this._T;
        T.fill(0);
        v.tips.slice(0, 2).forEach((tip, i) => {
            T[i * 4] = left + (tip.sx ?? tip.x) * kw; T[i * 4 + 1] = top + (tip.sy ?? tip.y) * kh;
            T[i * 4 + 2] = tip.p; T[i * 4 + 3] = tip.live ? 1 : 0.35;
        });
        const R = this._R;
        for (let i = 0; i < 4; i++) {
            const r = v.ripples[v.ripples.length - 1 - i];
            R[i * 4] = r ? left + r.x * kw : 0; R[i * 4 + 1] = r ? top + r.y * kh : 0; R[i * 4 + 2] = r ? r.q : -1; R[i * 4 + 3] = 0;
        }
        const L = this._L, HB = this._HB;
        for (let h = 0; h < 2; h++) {
            const hand = v.skel[h];
            if (!hand) { HB[h * 4] = HB[h * 4 + 1] = 1e9; HB[h * 4 + 2] = HB[h * 4 + 3] = -1e9; continue; }
            let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
            for (let i = 0; i < 21; i++) {
                const x = left + hand[i * 2] * kw, y = top + hand[i * 2 + 1] * kh;
                L[(h * 21 + i) * 2] = x; L[(h * 21 + i) * 2 + 1] = y;
                x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
            }
            const m = U * 0.1;
            HB[h * 4] = x0 - m; HB[h * 4 + 1] = y0 - m; HB[h * 4 + 2] = x1 + m; HB[h * 4 + 3] = y1 + m;
        }
        if (this._loc === null || this._loc.some(l => l < 0)) {
            const loc = ['G', 'H', 'COL', 'K', 'S', 'T', 'R', 'L', 'HB', 'X'].map(n => this.fx.get_uniform_location(n));
            if (loc.some(l => l < 0))
                return;             // the pipeline is built on the first paint
            this._loc = loc;
        }
        const f = this.fx, l = this._loc;
        f.set_uniform_float(l[0], 4, [w, h, v.t, v.presence]);
        f.set_uniform_float(l[1], 4, [top, U, v.typed, v.skelAlpha]);
        f.set_uniform_float(l[2], 3, v.color.map(c => c / 255));
        f.set_uniform_float(l[3], 4, this._K);
        f.set_uniform_float(l[4], 4, S);
        f.set_uniform_float(l[5], 4, T);
        f.set_uniform_float(l[6], 4, R);
        f.set_uniform_float(l[7], 2, L);
        f.set_uniform_float(l[8], 4, HB);
        f.set_uniform_float(l[9], 4, [v.peek && v.typed > 0 && v.typed <= 30 ? 1 : 0, 0, 0, 0]);
    }
}
