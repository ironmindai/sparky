// Sparky's face: a cloud of light that idles, listens, thinks and speaks.
//
// Pure drawing, no Shell or window code: it takes states and loudness in and paints
// onto a Cairo context, so the same file runs inside the shell extension and in the
// standalone test window (tools/face-lab.js). Built for machines with no GPU:
//   - every change of look is eased, never switched, so motion is continuous;
//   - per frame work is a few hundred points, binned by depth, one fill per bin;
//   - glows are small cached sprites scaled up, not full-size gradients;
//   - no allocation in the frame loop (typed arrays), so no garbage-collector hitches.

import Cairo from 'cairo';

const TAU = Math.PI * 2;
export const COLORS = {
    amber: [255, 178, 84],
    cyan: [95, 212, 255],
    violet: [172, 140, 255],
    green: [104, 232, 166],
};

// Targets for each state; the current values glide toward them (see update()).
const LOOK = {
    idle:      {spin: 0.13, swell: 0.05, glow: 0.10, pull: 1.00, twist: 0.0, dim: 1.00},
    hearing:   {spin: 0.30, swell: -0.12, glow: 0.15, pull: 0.95, twist: 0.0, dim: 1.00},
    attentive: {spin: 0.20, swell: 0.00, glow: 0.13, pull: 1.03, twist: 0.0, dim: 1.00},
    thinking:  {spin: 1.05, swell: 0.06, glow: 0.16, pull: 0.92, twist: 1.5, dim: 1.00},
    speaking:  {spin: 0.30, swell: 0.46, glow: 0.12, pull: 1.00, twist: 0.0, dim: 1.00},
    quiet:     {spin: 0.05, swell: 0.00, glow: 0.03, pull: 1.00, twist: 0.0, dim: 0.22},
    offline:   {spin: 0.05, swell: 0.00, glow: 0.03, pull: 1.00, twist: 0.0, dim: 0.22},
};
const KEYS = Object.keys(LOOK.idle);
export const BINS = 6;
const HALO = [[2.6, 0.085]];      // [radius multiple, opacity] of the soft rings around near points

export function sprite(color, size = 128) {
    // A soft round light, drawn once at the given size.
    const s = new Cairo.ImageSurface(Cairo.Format.ARGB32, size, size);
    const g = new Cairo.Context(s);
    const ramp = new Cairo.RadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    const [r, gr, b] = color.map(v => v / 255);
    ramp.addColorStopRGBA(0, r, gr, b, 1.0);
    ramp.addColorStopRGBA(0.35, r, gr, b, 0.42);
    ramp.addColorStopRGBA(1, r, gr, b, 0.0);
    g.setSource(ramp);
    g.paint();
    g.$dispose();
    return s;
}

export class Orb {
    constructor({color = COLORS.amber, points = 700} = {}) {
        this.color = color;
        this.n = points;
        const N = points;
        this.bx = new Float32Array(N); this.by = new Float32Array(N); this.bz = new Float32Array(N);
        this.phase = new Float32Array(N); this.grain = new Float32Array(N); this.scatter = new Float32Array(N);
        for (let i = 0; i < N; i++) {
            const y = 1 - (i + 0.5) / N * 2, r = Math.sqrt(1 - y * y), th = i * 2.399963;
            const shell = 0.78 + 0.22 * Math.pow(Math.random(), 0.6);
            this.bx[i] = Math.cos(th) * r * shell; this.by[i] = y * shell; this.bz[i] = Math.sin(th) * r * shell;
            this.phase[i] = Math.random() * TAU;
            this.grain[i] = 0.55 + 0.9 * Math.random();
            this.scatter[i] = 0.4 + Math.random();
        }
        // Screen positions of the current frame, binned by depth.
        this.sx = new Float32Array(N); this.sy = new Float32Array(N); this.sr = new Float32Array(N);
        this.bin = new Uint8Array(N);
        this.counts = new Int32Array(BINS);
        this.cur = {...LOOK.idle};
        this.state = 'offline';
        this.outLevel = 0; this.inLevel = 0; this.level = 0;
        this.ry = 0; this.t = 0;
        this.presence = 0; this.presenceTarget = 1;     // fades and condenses in and out
        this.pulseT = 1;                                // wake ripple, 0..1 while running
        this.detail = 1;                                // 1 = every point, 2 = every second, ...
        this.glows = new Map();         // soft lights cached at the sizes in use: painting them 1:1 is far cheaper than scaling
    }

    setState(state) { this.state = LOOK[state] ? state : 'idle'; }
    setColor(rgb) { this.color = rgb; this.glows.clear(); }
    setLevels(out, inn) { if (out !== null) this.outLevel = out; if (inn !== null) this.inLevel = inn; }
    setPresence(p) { this.presenceTarget = p; }
    pulse() { this.pulseT = 0; }

    get visible() { return this.presence > 0.004 || this.presenceTarget > 0; }

    update(dt) {
        dt = Math.min(dt, 0.1);
        this.t += dt;
        const look = LOOK[this.state];
        const a = 1 - Math.exp(-dt / 0.38);
        for (const k of KEYS) this.cur[k] += (look[k] - this.cur[k]) * a;
        let target;
        switch (this.state) {
        case 'speaking': target = this.outLevel; break;
        case 'hearing': target = Math.min(1, 0.1 + this.inLevel / 2600); break;
        case 'thinking': target = 0.1 + 0.04 * Math.sin(this.t * 2); break;
        default: target = 0.03 + 0.02 * Math.sin(this.t * 0.9);
        }
        this.level += (target - this.level) * (1 - Math.exp(-dt / (target > this.level ? 0.035 : 0.17)));
        this.ry += dt * this.cur.spin;
        this.presence += (this.presenceTarget - this.presence) * (1 - Math.exp(-dt / 0.5));
        if (this.pulseT < 1) this.pulseT += dt / 0.95;
    }

    // w, h are logical sizes; `ds` is the screen's scale factor (1.667 on a HiDPI panel), used so the cached
    // glows are painted pixel for pixel instead of being resampled.
    draw(cr, w, h, ds = 1) {
        this.ds = ds;
        const p = this.presence;
        if (p < 0.004) return;
        const L = this.level, t = this.t, c = this.color, look = this.cur;
        const cx = w / 2, cy = h / 2, m = Math.min(w, h);
        const base = m * 0.215 * look.pull * (0.8 + 0.2 * p) * (1 + 0.025 * Math.sin(t * 0.9));
        const dim = look.dim * p;
        cr.setOperator(Cairo.Operator.ADD);

        // Bloom behind the cloud and a hot core in its middle.
        this.paintGlow(cr, cx, cy, base * 2.3, Math.min(1, (look.glow * 2.0 + 0.45 * L) * dim));
        this.paintGlow(cr, cx, cy, base * 1.0, Math.min(1, (0.16 + 0.50 * L) * dim));

        const step = this.detail | 0 || 1;
        this.project(cx, cy, base, m, 0.9, step);
        for (let b = 0; b < BINS; b++) {
            if (!this.counts[b]) continue;
            const far = b < 2;
            cr.setSourceRGBA(c[0] / 255, c[1] / 255, c[2] / 255, (0.14 + 0.62 * (b + 0.5) / BINS) * dim * (far ? 0.7 : 1));
            for (let i = 0; i < this.n; i += step) {
                if (this.bin[i] !== b) continue;
                cr.newSubPath();
                cr.arc(this.sx[i], this.sy[i], this.sr[i], 0, TAU);
            }
            cr.fill();
            if (b >= 3) {       // a soft halo around the nearer points: two wide, faint rings per point,
                // drawn as one batch each (painting a glow image per point costs ten times as much)
                for (const [grow, alpha] of HALO) {
                    cr.setSourceRGBA(c[0] / 255, c[1] / 255, c[2] / 255, alpha * dim);
                    for (let i = 0; i < this.n; i += step) {
                        if (this.bin[i] !== b) continue;
                        cr.newSubPath();
                        cr.arc(this.sx[i], this.sy[i], this.sr[i] * grow, 0, TAU);
                    }
                    cr.fill();
                }
            }
        }

        // The ripple when it hears its name.
        if (this.pulseT < 1) {
            const q = this.pulseT, fade = (1 - q) * (1 - q);
            cr.setLineWidth(Math.max(1.5, m * 0.004 * (1 - q * 0.5)));
            cr.setSourceRGBA(c[0] / 255, c[1] / 255, c[2] / 255, 0.7 * fade * dim);
            cr.newSubPath();
            cr.arc(cx, cy, base * (1.05 + 1.7 * (1 - Math.pow(1 - q, 3))), 0, TAU);
            cr.stroke();
        }
        cr.setOperator(Cairo.Operator.OVER);
    }

    // Where every point is this frame, in the units of the box it is drawn in (`m` is that box's size).
    // Fills sx, sy (position), sr (radius), bin (depth class) and counts. Shared by both renderers.
    project(cx, cy, base, m, minDiameter, step) {
        const t = this.t, look = this.cur, L = this.level;
        const rx = 0.35 + 0.12 * Math.sin(t * 0.3), cxw = Math.cos(rx), sxw = Math.sin(rx);
        const cyw = Math.cos(this.ry), syw = Math.sin(this.ry);
        const twist = look.twist, swell = look.swell, spread = 1 - this.presence;
        const counts = this.counts;
        counts.fill(0);
        for (let i = 0; i < this.n; i += step) {
            const ph = this.phase[i];
            let x = this.bx[i], y = this.by[i], z = this.bz[i];
            if (twist > 0.001) {
                const a = twist * y * 1.5, ca = Math.cos(a), sa = Math.sin(a);
                const nx = x * ca + z * sa; z = -x * sa + z * ca; x = nx;
            }
            const k = 1 + swell * L * (0.4 + Math.sin(t * 9 + ph * 3)) + 0.02 * Math.sin(t * 1.4 + ph)
                + 0.10 * swell * L * Math.sin(y * 7 - t * 9) + spread * this.scatter[i] * 1.4;
            x *= k; y *= k; z *= k;
            const x1 = x * cyw + z * syw, z1 = -x * syw + z * cyw;
            const y2 = y * cxw - z1 * sxw, z2 = y * sxw + z1 * cxw;
            const persp = 1 / (1 - z2 * 0.35), depth = (z2 + 1) / 2;
            const bin = depth < 0 ? 0 : depth >= 1 ? BINS - 1 : (depth * BINS) | 0;
            this.sx[i] = cx + x1 * base * persp; this.sy[i] = cy + y2 * base * persp;
            // Far points are larger and softer, like a lens out of focus.
            const soft = bin < 2 ? 1.5 : 1;
            this.sr[i] = Math.max(minDiameter, m * 0.0052 * persp * (0.55 + depth) * this.grain[i] * soft) / 2;
            this.bin[i] = bin; counts[bin]++;
        }
        return counts;
    }

    paintGlow(cr, cx, cy, reach, alpha) {
        if (alpha <= 0.002) return;
        const ds = this.ds || 1;
        const key = Math.max(8, Math.round(reach / 8) * 8);     // sizes in steps of 8 px so the cache stays small
        const name = `${key}@${ds.toFixed(2)}`;
        let img = this.glows.get(name);
        if (!img) {
            if (this.glows.size > 24) this.glows.clear();
            img = sprite(this.color, Math.round(key * 2 * ds));
            this.glows.set(name, img);
        }
        cr.save();
        cr.scale(1 / ds, 1 / ds);       // undo the screen scale: the sprite is already in device pixels
        cr.setSourceSurface(img, Math.round((cx - key) * ds), Math.round((cy - key) * ds));
        cr.paintWithAlpha(alpha);
        cr.restore();
    }
}
