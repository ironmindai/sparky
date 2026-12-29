// The virtual keyboard, drawn the way the orb is: every key is a ring of sparks that shimmer, lean
// toward your fingertip and light up around the edge while the dwell timer runs.
//
// Pure drawing, like face.js: it takes the layout and frames from sparky/kbd.py (see the protocol in
// that file) and paints onto a Cairo context, so the shell extension and tools/kbd-lab.js share it.
// All geometry comes from the layout message; nothing here knows what a key types.

import Cairo from 'cairo';

import {COLORS, sprite} from './face.js';

const TAU = Math.PI * 2;
const GREEN = [104, 232, 166];
const WHITE = [255, 250, 240];
// The 21 landmarks of a hand are joined as the fingers and the palm: [from, to] pairs.
export const BONES = [];
for (let f = 0; f < 5; f++) for (let j = 0; j < 3; j++) BONES.push([1 + 4 * f + j, 2 + 4 * f + j]);
BONES.push([0, 1], [0, 5], [5, 9], [9, 13], [13, 17], [0, 17]);
export const BAND = 0.17;           // height of the readout strip above the keys, as a fraction of the keys' height
export const PAD = 0.012;           // panel margin round the keys, as a fraction of the widget's width
export const PANEL = [14, 16, 23];  // the solid board behind the keys
export const TILE = [30, 33, 44];   // ... and each key on it

// Where the keys sit inside a widget `w` wide, and how tall the widget is (sparky/kbdplace.py computes the same).
export function keysBox(w, aspect) {
    const x = PAD * w, kw = w - 2 * x, kh = kw / aspect, y = x + BAND * kh;
    return {x, y, w: kw, h: kh, height: y + kh + x};
}

function roundedRect(cr, x, y, w, h, r) {
    cr.newSubPath();
    cr.arc(x + w - r, y + r, r, -Math.PI / 2, 0);
    cr.arc(x + w - r, y + h - r, r, 0, Math.PI / 2);
    cr.arc(x + r, y + h - r, r, Math.PI / 2, Math.PI);
    cr.arc(x + r, y + r, r, Math.PI, Math.PI * 1.5);
    cr.closePath();
}

const mix = (a, b, f) => a.map((v, i) => v + (b[i] - v) * f);
const smooth = x => { x = Math.min(1, Math.max(0, x)); return x * x * (3 - 2 * x); };

// A point a fraction u (0..1) of the way round a rounded rectangle of w x h with corner radius r,
// starting at the middle of the top edge and running clockwise. Also gives the outward normal.
function perimeter(u, w, h, r, out) {
    const sx = w - 2 * r, sy = h - 2 * r, arc = Math.PI / 2 * r;
    const L = 2 * sx + 2 * sy + 4 * arc;
    let d = (u * L + sx / 2) % L;
    const seg = [sx, arc, sy, arc, sx, arc, sy, arc];
    let i = 0;
    while (d > seg[i]) { d -= seg[i]; i++; }
    let x, y, nx, ny, a;
    switch (i) {
    case 0: x = r + d; y = 0; nx = 0; ny = -1; break;
    case 1: a = d / r; x = w - r + Math.sin(a) * r; y = r - Math.cos(a) * r; nx = Math.sin(a); ny = -Math.cos(a); break;
    case 2: x = w; y = r + d; nx = 1; ny = 0; break;
    case 3: a = d / r; x = w - r + Math.cos(a) * r; y = h - r + Math.sin(a) * r; nx = Math.cos(a); ny = Math.sin(a); break;
    case 4: x = w - r - d; y = h; nx = 0; ny = 1; break;
    case 5: a = d / r; x = r - Math.sin(a) * r; y = h - r + Math.cos(a) * r; nx = -Math.sin(a); ny = Math.cos(a); break;
    case 6: x = 0; y = h - r - d; nx = -1; ny = 0; break;
    default: a = d / r; x = r - Math.cos(a) * r; y = r - Math.sin(a) * r; nx = -Math.cos(a); ny = -Math.sin(a);
    }
    out.x = x; out.y = y; out.nx = nx; out.ny = ny;
}

export class KeyboardView {
    constructor({color = COLORS.amber} = {}) {
        this.color = color;
        this.keys = [];
        this.aspect = 3;
        this.dwell = 0.7;
        this.tips = [];
        this.shift = false; this.caps = false; this.typed = 0; this.hands = 0; this.error = null; this.fps = 0;
        this.ripples = [];
        this.t = 0;
        this.presence = 0; this.presenceTarget = 1;
        this.glows = new Map();
        this.shown = [];
        this.peek = null; this.peekA = 0;
        this.skel = []; this.skelTarget = []; this.skelAlpha = 0;      // detected hands: 21 (x, y) landmarks each
        this.live = false;              // frames are arriving
    }

    get visible() { return this.presence > 0.03 || this.presenceTarget > 0; }
    setPresence(p) { this.presenceTarget = p; }
    setColor(rgb) { this.color = rgb; this.glows.clear(); }

    setLayout(msg) {
        this.aspect = msg.aspect;
        this.dwell = msg.dwell ?? 0.7;
        const tmp = {};
        this.keys = msg.keys.map(k => {
            const wU = k.w * this.aspect / k.h, hU = 1;         // the key's size in key-heights
            const r = 0.2, inset = 0.07;
            const iw = wU - 2 * inset, ih = hU - 2 * inset;
            const n = Math.max(30, Math.min(150, Math.round(2 * (iw + ih) * 13)));
            const px = new Float32Array(n), py = new Float32Array(n), nx = new Float32Array(n), ny = new Float32Array(n);
            const u = new Float32Array(n), phase = new Float32Array(n), grain = new Float32Array(n);
            const bin = new Uint8Array(n);
            for (let i = 0; i < n; i++) {
                u[i] = (i + (Math.random() - 0.5) * 0.7) / n;
                perimeter((u[i] + 1) % 1, iw, ih, r, tmp);
                px[i] = tmp.x + inset; py[i] = tmp.y + inset; nx[i] = tmp.nx; ny[i] = tmp.ny;
                phase[i] = Math.random() * TAU; grain[i] = 0.6 + 0.8 * Math.random(); bin[i] = i % 3;
            }
            const m = 2 + Math.round(wU * 1.4);
            const ix = new Float32Array(m), iy = new Float32Array(m), ip = new Float32Array(m);
            for (let i = 0; i < m; i++) {
                ix[i] = inset + 0.15 + Math.random() * (iw - 0.3); iy[i] = inset + 0.15 + Math.random() * (ih - 0.3);
                ip[i] = Math.random() * TAU;
            }
            return {...k, wU, hU, n, px, py, nx, ny, u, phase, grain, bin, ix, iy, ip, m,
                hot: 0, prog: 0, latched: 0, pop: 0, seed: Math.random() * TAU};
        });
        this.byId = new Map(this.keys.map(k => [k.id, k]));
    }

    setFrame(f) {
        this.live = true;
        this.tips = f.tips ?? [];
        this.shift = !!f.shift; this.caps = !!f.caps; this.typed = f.typed ?? 0;
        this.peek = f.peek ?? null;         // only present when the session was started with --peek
        this.skelTarget = f.skel ?? [];
        this.hands = f.hands ?? this.tips.length; this.error = f.error ?? null; this.fps = f.fps ?? 0;
        for (const p of f.press ?? []) {
            this.ripples.push({id: p.id, x: p.x, y: p.y, q: 0});
            const k = this.byId.get(p.id);
            if (k) k.pop = 1;
        }
    }

    end() { this.presenceTarget = 0; }

    update(dt) {
        dt = Math.min(dt, 0.1);
        this.t += dt;
        // In over about a fifth of a second, out faster: closing it should feel instant.
        this.presence += (this.presenceTarget - this.presence) * (1 - Math.exp(-dt / (this.presenceTarget > this.presence ? 0.09 : 0.06)));
        const ease = (v, target, tau) => v + (target - v) * (1 - Math.exp(-dt / tau));
        const near = new Map(), focus = new Map(), latched = new Set();
        for (const tip of this.tips) {
            if (tip.key) {
                if (tip.armed) focus.set(tip.key, Math.max(focus.get(tip.key) ?? 0, tip.live ? tip.p : 0));
                else latched.add(tip.key);
            }
        }
        for (const k of this.keys) {
            let h = 0;
            for (const tip of this.tips) {          // the keys lean toward a nearby fingertip
                const dx = (tip.x - (k.x + k.w / 2)) * this.aspect / k.h, dy = (tip.y - (k.y + k.h / 2)) / k.h;
                h = Math.max(h, Math.exp(-(dx * dx / (k.wU * k.wU * 0.5 + 0.5) + dy * dy) / 1.4) * 0.55);
            }
            const f = focus.has(k.id);
            k.hot = ease(k.hot, f ? 1 : h, f ? 0.06 : 0.14);
            const goal = focus.get(k.id) ?? 0;
            k.prog = goal < k.prog ? goal : ease(k.prog, goal, 0.05);
            if (goal === 0 && k.prog < 0.01) k.prog = 0;
            k.latched = ease(k.latched, latched.has(k.id) ||
                (k.id.startsWith('shift') && this.shift) || (k.id === 'caps' && this.caps) ? 1 : 0, 0.12);
            k.pop = Math.max(0, k.pop - dt / 0.35);
        }
        for (const r of this.ripples) r.q += dt / 0.8;
        this.ripples = this.ripples.filter(r => r.q < 1);
        // What is drawn glides toward where the tracker says the fingertip is (it reports 15 to 30 times a second;
        // the screen redraws far faster), so the point moves smoothly instead of in steps.
        const a = 1 - Math.exp(-dt / 0.03);
        this.tips.forEach((tip, i) => {
            const prev = this.shown[i];
            const jump = !prev || Math.hypot(prev.x - tip.x, prev.y - tip.y) > 0.3;
            const sh = this.shown[i] = jump ? {x: tip.x, y: tip.y} : {x: prev.x + (tip.x - prev.x) * a, y: prev.y + (tip.y - prev.y) * a};
            tip.sx = sh.x; tip.sy = sh.y;
        });
        this.shown.length = this.tips.length;
        // The skeletons glide the same way, and fade out a moment after the hand leaves.
        const tgt = this.skelTarget, b = 1 - Math.exp(-dt / 0.025);
        tgt.forEach((arr, h) => {
            const cur = this.skel[h];
            if (!cur || cur.length !== arr.length) this.skel[h] = Float32Array.from(arr);
            else for (let i = 0; i < arr.length; i++) cur[i] += (arr[i] - cur[i]) * b;
        });
        if (tgt.length) this.skel.length = tgt.length;
        this.skelAlpha += ((tgt.length ? 1 : 0) - this.skelAlpha) * (1 - Math.exp(-dt / 0.15));
        this.peekA += ((this.peek ? 1 : 0) - this.peekA) * (1 - Math.exp(-dt / 0.06));
        if (!tgt.length && this.skelAlpha < 0.02) this.skel = [];
    }

    labelOf(k) {
        const letter = k.label.length === 1 && k.label >= 'a' && k.label <= 'z';
        const up = letter ? this.shift !== this.caps : this.shift;
        return up ? k.alt : k.label;
    }

    // The opaque board and the key tiles, under everything that glows.
    drawBoard(cr, w, box, p) {
        const c = this.color, U = box.h * this.keys[0].h, a = Math.min(1, p / 0.95);
        const rgb = (v, alpha) => cr.setSourceRGBA(v[0] / 255, v[1] / 255, v[2] / 255, alpha);
        cr.setOperator(Cairo.Operator.OVER);
        roundedRect(cr, 0.75, 0.75, w - 1.5, box.height - 1.5, 0.3 * U);
        rgb(PANEL, a);
        cr.fillPreserve();
        cr.setLineWidth(1.5);
        rgb(c, 0.55 * a);
        cr.stroke();
        for (const k of this.keys) {
            roundedRect(cr, box.x + k.x * box.w + 0.07 * U, box.y + k.y * box.h + 0.07 * U,
                k.w * box.w - 0.14 * U, k.h * box.h - 0.14 * U, 0.2 * U);
            rgb(TILE, a);
            cr.fillPreserve();
            cr.setLineWidth(1);
            rgb(c, 0.22 * a);
            cr.stroke();
        }
    }

    // w is the width of the whole widget; its height is keysBox(w, aspect).height.
    draw(cr, w, h, ds = 1) {
        this.ds = ds;
        const p = this.presence;
        if (p < 0.004 || !this.keys.length) return;
        const box = keysBox(w, this.aspect), kw = box.w, kh = box.h, top = box.y;
        const U = kh * this.keys[0].h;                          // one key-height in pixels
        const t = this.t, c = this.color;
        cr.save();
        this.drawBoard(cr, w, box, p);
        cr.translate(box.x, 0);             // from here on x is measured from the left edge of the keys
        cr.setOperator(Cairo.Operator.ADD);
        cr.selectFontFace('Sans', Cairo.FontSlant.NORMAL, Cairo.FontWeight.NORMAL);

        const sweep = ((t * 0.18) % 1.6) - 0.3;                // a slow shimmer that crosses the board
        for (const k of this.keys) {
            const kx = k.x * kw, ky = top + k.y * kh;
            const hot = k.hot, g = k.latched, prog = k.prog, pop = k.pop;
            const base = mix(c, GREEN, g * 0.85);
            const lit = mix(c, GREEN, 0.3 + 0.7 * prog);
            const shim = 0;
            const focus = smooth((hot - 0.55) / 0.45);
            const level = (0.40 * focus + 0.25 * g + 0.25 * pop) * p;

            if (hot > 0.55 || g > 0.04) {           // a soft light behind the focused key
                this.paintGlow(cr, kx + k.w * kw / 2, ky + k.h * kh / 2, Math.max(k.w * kw, k.h * kh) * 0.6,
                    Math.min(0.5, (0.05 + 0.14 * hot * hot + 0.08 * g) * p), prog > 0.5 ? lit : base);
            }

            // The ring of sparks: three flicker groups, each filled in one go.
            const scale = 1 + 0.02 * hot;
            const ox = kx + (k.w * kw) / 2, oy = ky + (k.h * kh) / 2;
            const cx0 = k.wU / 2, cy0 = 0.5;
            for (let b = 0; level > 0.02 && b < 3; b++) {
                const flick = 0.82 + 0.18 * Math.sin(t * (1.5 + b * 0.55) + k.seed + b * 2.1);
                cr.setSourceRGBA(base[0] / 255, base[1] / 255, base[2] / 255, Math.min(1, level * flick));
                for (let i = b; i < k.n; i += 3) {
                    if (prog > 0 && k.u[i] < prog) continue;     // those are lit below
                    const wob = 0.015 * Math.sin(t * 1.6 + k.phase[i]) * (1 + hot);
                    const sx = ox + (k.px[i] - cx0 + k.nx[i] * wob) * U * scale;
                    const sy = oy + (k.py[i] - cy0 + k.ny[i] * wob) * U * scale;
                    cr.newSubPath();
                    cr.arc(sx, sy, Math.max(0.6, U * 0.0165 * k.grain[i] * (1 + 0.3 * hot)), 0, TAU);
                }
                cr.fill();
            }
            if (prog > 0) {                                // the countdown: sparks light up clockwise from the top
                cr.setSourceRGBA(lit[0] / 255, lit[1] / 255, lit[2] / 255, Math.min(1, (0.55 + 0.45 * prog) * p));
                let head = -1;
                for (let i = 0; i < k.n; i++) {
                    if (k.u[i] >= prog) continue;
                    const wob = 0.01 * Math.sin(t * 3 + k.phase[i]);
                    const sx = ox + (k.px[i] - cx0 + k.nx[i] * wob) * U * scale;
                    const sy = oy + (k.py[i] - cy0 + k.ny[i] * wob) * U * scale;
                    cr.newSubPath();
                    cr.arc(sx, sy, Math.max(0.9, U * 0.026 * k.grain[i]), 0, TAU);
                    if (head < 0 || k.u[i] > k.u[head]) head = i;
                }
                cr.fill();
            }
            // The label.
            const text = this.labelOf(k);
            cr.setFontSize(U * (text.length > 2 ? 0.27 : 0.40) * (1 + 0.05 * hot));
            const ext = cr.textExtents(text);
            const lc = mix(mix(c, WHITE, 0.35 + 0.5 * hot), GREEN, g * 0.5);
            cr.setSourceRGBA(lc[0] / 255, lc[1] / 255, lc[2] / 255, Math.min(1, p));
            cr.moveTo(ox - ext.width / 2 - ext.xBearing, oy - ext.height / 2 - ext.yBearing);
            cr.showText(text);
        }

        // Ripples from the keys that were just pressed.
        for (const r of this.ripples) {
            const q = 1 - Math.pow(1 - r.q, 3), fade = (1 - r.q) * (1 - r.q);
            cr.setLineWidth(Math.max(1.5, U * 0.025 * (1 - r.q * 0.5)));
            cr.setSourceRGBA(GREEN[0] / 255, GREEN[1] / 255, GREEN[2] / 255, 0.4 * fade * p);
            cr.newSubPath();
            cr.arc(r.x * kw, top + r.y * kh, U * (0.35 + 0.55 * q), 0, TAU);
            cr.stroke();
        }

        // The detected hands, as thin lines and joints.
        if (this.skelAlpha > 0.02) {
            const a = 0.4 * this.skelAlpha * p, sc = mix(c, WHITE, 0.6);
            cr.setLineWidth(Math.max(1, U * 0.02));
            for (const hand of this.skel) {
                cr.setSourceRGBA(sc[0] / 255, sc[1] / 255, sc[2] / 255, a);
                for (const [i, j] of BONES) {
                    cr.moveTo(hand[i * 2] * kw, top + hand[i * 2 + 1] * kh);
                    cr.lineTo(hand[j * 2] * kw, top + hand[j * 2 + 1] * kh);
                }
                cr.stroke();
                for (let i = 0; i < 21; i++) {
                    cr.newSubPath();
                    cr.arc(hand[i * 2] * kw, top + hand[i * 2 + 1] * kh, Math.max(1.5, U * 0.03), 0, TAU);
                }
                cr.fill();
            }
        }

        // The fingertips: a small orb, a ring that fills with the dwell, and a short tail.
        this.tips.forEach((tip, i) => {
            const fx = (tip.sx ?? tip.x) * kw, fy = top + (tip.sy ?? tip.y) * kh, a = (tip.live ? 1 : 0.35) * p;
            const col = mix(mix(c, GREEN, tip.p), WHITE, 0.5);
            this.paintGlow(cr, fx, fy, U * 0.3, 0.3 * a, col);
            cr.setSourceRGBA(1, 0.97, 0.9, 0.95 * a);
            cr.newSubPath();
            cr.arc(fx, fy, Math.max(2, U * 0.04), 0, TAU);
            cr.fill();
            cr.setLineWidth(Math.max(1.5, U * 0.035));
            cr.setSourceRGBA(col[0] / 255, col[1] / 255, col[2] / 255, 0.18 * a);
            cr.newSubPath();
            cr.arc(fx, fy, U * 0.30, 0, TAU);
            cr.stroke();
            if (tip.p > 0.01) {
                cr.setSourceRGBA(col[0] / 255, col[1] / 255, col[2] / 255, 0.95 * a);
                cr.newSubPath();
                cr.arc(fx, fy, U * 0.30, -Math.PI / 2, -Math.PI / 2 + TAU * tip.p);
                cr.stroke();
            }
        });

        this.drawReadout(cr, kw, top, U, p);
        cr.setOperator(Cairo.Operator.OVER);
        cr.restore();
    }

    statusText() {
        let msg = '';
        if (this.error) msg = 'no camera';
        else if (!this.live) msg = 'starting…';
        else if (this.tips.length === 0) msg = 'hold a finger up to the camera';
        else if (this.typed === 0) msg = 'hold a fingertip on a key';
        if (this.typed > 30) msg = `+${this.typed - 30}`;
        return msg;
    }

    // The strip above the keys: one spark for each character typed (never which), and what the tracker sees.
    drawReadout(cr, w, top, U, p) {
        const c = this.color, y = top * 0.5, step = U * 0.34, shown = Math.min(this.typed, 30);
        const x0 = w / 2 - (shown - 1) * step / 2;
        for (let i = 0; i < shown; i++) {
            const born = Math.min(1, this.t * 0 + 1);
            this.paintGlow(cr, x0 + i * step, y, U * 0.30, 0.55 * p * born, mix(c, WHITE, 0.3));
            cr.setSourceRGBA(1, 0.95, 0.85, 0.9 * p);
            cr.newSubPath();
            cr.arc(x0 + i * step, y, Math.max(2, U * 0.06), 0, TAU);
            cr.fill();
        }
        let msg = '';
        if (this.error) msg = 'no camera';
        else if (!this.live) msg = 'starting…';
        else if (this.tips.length === 0) msg = 'hold a finger up to the camera';
        else if (this.typed === 0) msg = 'hold a fingertip on a key';
        if (this.typed > 30) msg = `+${this.typed - 30}`;
        if (msg) {
            cr.setFontSize(U * 0.26);
            const ext = cr.textExtents(msg);
            cr.setSourceRGBA(c[0] / 255, c[1] / 255, c[2] / 255, (this.typed === 0 ? 0.65 : 0.5) * p);
            cr.moveTo(w / 2 - ext.width / 2 - ext.xBearing, (this.typed === 0 ? y : y + U * 0.55) - ext.height / 2 - ext.yBearing);
            cr.showText(msg);
        }
    }

    paintGlow(cr, cx, cy, reach, alpha, color) {
        if (alpha <= 0.004) return;
        const ds = this.ds || 1;
        const key = Math.max(8, Math.round(reach / 8) * 8);
        const q = color.map(v => Math.round(v / 24) * 24);     // colours in coarse steps, so the cache stays small
        const name = `${key}@${ds.toFixed(2)}:${q.join(',')}`;
        let img = this.glows.get(name);
        if (!img) {
            if (this.glows.size > 80) this.glows.clear();
            img = sprite(q.map(v => Math.min(255, v)), Math.round(key * 2 * ds));
            this.glows.set(name, img);
        }
        cr.save();
        cr.scale(1 / ds, 1 / ds);
        cr.setSourceSurface(img, Math.round((cx - key) * ds), Math.round((cy - key) * ds));
        cr.paintWithAlpha(Math.min(1, alpha));
        cr.restore();
    }
}
