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
    processing: {spin: 0.30, swell: 0.00, glow: 0.11, pull: 1.00, twist: 0.0, dim: 1.00},
    thinking:  {spin: 2.70, swell: 0.06, glow: 0.16, pull: 0.92, twist: 1.5, dim: 1.00},
    speaking:  {spin: 0.30, swell: 0.46, glow: 0.12, pull: 1.00, twist: 0.0, dim: 1.00},
    quiet:     {spin: 0.05, swell: 0.00, glow: 0.03, pull: 1.00, twist: 0.0, dim: 0.22},
    offline:   {spin: 0.05, swell: 0.00, glow: 0.03, pull: 1.00, twist: 0.0, dim: 0.22},
};
const KEYS = Object.keys(LOOK.idle);
export const BINS = 6;
const HALO = [[2.6, 0.085]];      // [radius multiple, opacity] of the soft rings around near points

// -- which look the face has -----------------------------------------------------------------------------
// The full-screen look is only ever used when asked for. It covers everything, and the radio is worked by hand:
// with the radio up it is not used even then.
export function faceMode({pref, state, away, engaged, dancing, radio}) {
    if (state === 'quiet' || pref === 'hidden')     // dark and still: a screen lighting up is the last thing wanted
        return 'hidden';
    if (pref === 'companion')
        return 'companion';
    if (pref === 'ambient')
        return away || radio ? 'companion' : 'ambient';
    return engaged || dancing ? 'companion' : 'hidden';
}

// -- the party, while the radio plays --------------------------------------------------------------------
const PARTY_STATES = new Set(['idle', 'offline']);  // listening, thinking and speaking keep their own looks
const BEAT = 0.5;                                   // seconds between beats when the music shows none (120 bpm)

// A colour on the party's wheel (0..1 goes once round), as 0..255. Matches wheel() in the shader.
export function wheel(h) {
    return [0, 2 / 3, 1 / 3].map(o => 255 * (0.35 + 0.65 * Math.min(1, Math.max(0, Math.abs(((h + o) % 1) * 6 - 3) - 1))));
}

// -- shapes the sparks can gather into, in a unit box (0..1 across the drawing) --------------------------
// The ear, a right ear from the side: each stroke is [depth class, radius, cubic Bézier segments].
const EAR = [
    // the outer rim: from the front, over the top, down the back and round the lobe
    [5, 1.45, [[[.51, .37], [.47, .12], [.83, .09], [.84, .37]],
        [[.84, .37], [.85, .54], [.71, .57], [.70, .69]],
        [[.70, .69], [.69, .86], [.52, .87], [.51, .70]]]],
    // the front edge with the tragus bulging into the bowl
    [4, 1.20, [[[.51, .37], [.53, .43], [.52, .47], [.50, .50]],
        [[.50, .50], [.62, .50], [.61, .64], [.51, .70]]]],
    // the inner ridge, round the bowl of the ear
    [3, 1.10, [[[.57, .36], [.60, .21], [.77, .23], [.75, .39]],
        [[.75, .39], [.74, .51], [.62, .50], [.63, .61]],
        [[.63, .61], [.64, .67], [.60, .71], [.56, .68]]]],
];
const WAVE_SHARE = 0.22;                    // of the sparks are sound arriving at the ear
const CANAL = [0.53, 0.54];                 // where the arcs are centred
// Processing: three lines of writing, [y, [word start, word end], ...].
const LINES = [
    [0.37, [.22, .36], [.41, .61], [.66, .78]],
    [0.50, [.22, .47], [.52, .62], [.67, .78]],
    [0.63, [.22, .31], [.36, .54], [.59, .66]],
];
const smooth = x => x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x);

// The ear's strokes as one long polyline, so sparks can be spaced evenly along it.
function earPath() {
    const path = [];
    let length = 0;
    for (const [bin, size, segments] of EAR) {
        let prev = null;
        for (const [a, b, c, d] of segments) {
            for (let s = 0; s <= 24; s++) {
                const t = s / 24, u = 1 - t;
                const p = [0, 1].map(k => u * u * u * a[k] + 3 * u * u * t * b[k] + 3 * u * t * t * c[k] + t * t * t * d[k]);
                if (prev) {
                    const l = Math.hypot(p[0] - prev[0], p[1] - prev[1]);
                    if (l > 0)
                        path.push({from: prev, to: p, at: length, len: l, bin, size});
                    length += l;
                }
                prev = p;
            }
        }
    }
    return {path, length};
}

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
        this.makeShapes();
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
        this.ear = 0; this.writing = 0;                 // how far the cloud has turned into each shape, 0..1
        this.writeT = 0;                                // since processing began
        this.partyOn = false;                           // the radio is playing
        this.party = 0;                                 // how far into the party look, 0..1
        this.kick = 0; this.hop = 0;                    // the last beat, fading: brightness, and the bounce
        this.hue = 0; this.beams = 0;                   // turning of the colours and of the light beams
        this.music = 0; this.musicAvg = 0;              // the radio's loudness (dB above silence) and its running mean
        this.sinceBeat = 0; this.sinceHeard = BEAT * 4;
        this.detail = 1;                                // 1 = every point, 2 = every second, ...
        this.glows = new Map();         // soft lights cached at the sizes in use: painting them 1:1 is far cheaper than scaling
    }

    // Where each spark sits in the ear and in the lines of writing. The order is by index, so that drawing
    // every second or third spark still covers each shape evenly.
    makeShapes() {
        const N = this.n, {path, length} = earPath();
        this.earX = new Float32Array(N); this.earY = new Float32Array(N); this.earSize = new Float32Array(N);
        this.earBin = new Uint8Array(N); this.wave = new Int8Array(N).fill(-1); this.across = new Float32Array(N);
        this.penX = new Float32Array(N); this.penY = new Float32Array(N); this.penAt = new Float32Array(N);
        const words = LINES.flatMap(([y, ...spans]) => spans.map(([a, b]) => [y, a, b]));
        const ink = words.reduce((sum, [, a, b]) => sum + b - a, 0);
        let seg = 0;
        for (let i = 0; i < N; i++) {
            const u = (i + 0.5) / N;
            if (u < WAVE_SHARE) {
                // Three arcs, longer ones further out: 1/4, 1/3 and 5/12 of the sparks.
                const v = u / WAVE_SHARE, arc = v < 0.25 ? 0 : v < 0.583 ? 1 : 2;
                const [from, to] = [[0, 0.25], [0.25, 0.583], [0.583, 1]][arc];
                this.wave[i] = arc;
                this.across[i] = (v - from) / (to - from) * 2 - 1;      // -1..1 along the arc
            } else {
                const d = (u - WAVE_SHARE) / (1 - WAVE_SHARE) * length;
                while (seg < path.length - 1 && path[seg].at + path[seg].len < d)
                    seg++;
                const s = path[seg], t = Math.min(1, Math.max(0, (d - s.at) / s.len));
                this.earX[i] = s.from[0] + (s.to[0] - s.from[0]) * t;
                this.earY[i] = s.from[1] + (s.to[1] - s.from[1]) * t;
                this.earBin[i] = s.bin; this.earSize[i] = s.size;
            }
            // Writing: along the words, alternating between two rows to give the strokes some weight.
            let d = u * ink, w = 0;
            while (w < words.length - 1 && d > words[w][2] - words[w][1]) {
                d -= words[w][2] - words[w][1];
                w++;
            }
            const [y, a] = words[w], line = LINES.findIndex(l => l[0] === y);
            this.penX[i] = a + d;
            this.penY[i] = y + ((i >> 1) % 2 ? 0.011 : -0.011);
            this.penAt[i] = (line + (a + d - 0.22) / 0.56) / LINES.length;      // reading order, 0..1
        }
    }

    // How much of the cloud's shape is left: the glow in its middle fades as the sparks form something else.
    get formed() { return Math.max(smooth(this.ear), smooth(this.writing)); }

    setState(state) {
        const next = LOOK[state] ? state : 'idle';
        if (next === 'processing' && this.state !== next)
            this.writeT = 0;
        this.state = next;
    }
    setColor(rgb) { this.color = rgb; this.glows.clear(); }
    setLevels(out, inn) { if (out !== null) this.outLevel = out; if (inn !== null) this.inLevel = inn; }
    setPresence(p) { this.presenceTarget = p; }
    pulse() { this.pulseT = 0; }
    setParty(on) { this.partyOn = !!on; }

    // The radio's loudness, about 20 a second, in dB below full scale. A jump above the recent mean is a beat.
    setMusic(db) {
        const v = Math.max(0, db + 50);
        if (v > this.musicAvg + 1.6 && v > this.music && this.sinceBeat > 0.27) {
            this.sinceHeard = 0;
            this._beat(1);
        }
        this.music = v;
        this.musicAvg += (v - this.musicAvg) * 0.08;
    }

    _beat(strength) {
        this.kick = strength;
        this.sinceBeat = 0;
    }

    _dance(dt) {
        const on = this.partyOn && PARTY_STATES.has(this.state);
        this.party += ((on ? 1 : 0) - this.party) * (1 - Math.exp(-dt / (on ? 0.45 : 0.15)));
        if (!on && this.party < 0.002) {
            this.party = this.kick = this.hop = 0;
            return;
        }
        this.sinceBeat += dt;
        this.sinceHeard += dt;
        if (this.sinceHeard > 1.6 && this.sinceBeat >= BEAT)    // smooth music, or no loudness: keep the time
            this._beat(0.7);
        this.kick *= Math.exp(-dt / 0.16);
        this.hop = Math.sin(Math.min(1, this.sinceBeat / 0.32) * Math.PI) * 0.035 * this.party;
        this.hue = (this.hue + dt * (0.09 + 0.25 * this.kick)) % 1;
        this.beams = (this.beams + dt * (0.7 + 2.2 * this.kick)) % (TAU * 8);
    }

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
        case 'processing': target = 0.12; break;
        case 'thinking': target = 0.1 + 0.04 * Math.sin(this.t * 2); break;
        default: target = 0.03 + 0.02 * Math.sin(this.t * 0.9);
        }
        this._dance(dt);
        target += (0.12 + 0.55 * this.kick - target) * this.party;
        this.level += (target - this.level) * (1 - Math.exp(-dt / (target > this.level ? 0.035 : 0.17)));
        this.ry += dt * (this.cur.spin + this.party * (0.55 + 1.6 * this.kick));
        const morph = 1 - Math.exp(-dt / 0.2);
        this.ear += ((this.state === 'hearing' ? 1 : 0) - this.ear) * morph;
        this.writing += ((this.state === 'processing' ? 1 : 0) - this.writing) * morph;
        this.writeT += dt;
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
        const m = Math.min(w, h), cx = w / 2, cy = h / 2 - this.hop * m;
        const base = m * 0.215 * look.pull * (0.8 + 0.2 * p) * (1 + 0.025 * Math.sin(t * 0.9)) * this.swelling;
        const dim = this.dimmed;
        cr.setOperator(Cairo.Operator.ADD);

        // Bloom behind the cloud and a hot core in its middle.
        const [bloom, core] = this.glowLevels(dim);
        this.paintGlow(cr, cx, cy, base * 2.3, bloom);
        this.paintGlow(cr, cx, cy, base * 1.0, core);

        const step = this.detail | 0 || 1;
        this.project(cx, cy, base, m, 0.9, step);
        for (let b = 0; b < BINS; b++) {
            if (!this.counts[b]) continue;
            const far = b < 2;
            // At a party every depth of the cloud has its own colour.
            const tint = this.party > 0 ? wheel(this.hue + b / BINS).map((v, k) => c[k] + (v - c[k]) * this.party) : c;
            cr.setSourceRGBA(tint[0] / 255, tint[1] / 255, tint[2] / 255, (0.14 + 0.62 * (b + 0.5) / BINS) * dim * (far ? 0.7 : 1));
            for (let i = 0; i < this.n; i += step) {
                if (this.bin[i] !== b) continue;
                cr.newSubPath();
                cr.arc(this.sx[i], this.sy[i], this.sr[i], 0, TAU);
            }
            cr.fill();
            if (b >= 3) {       // a soft halo around the nearer points: two wide, faint rings per point,
                // drawn as one batch each (painting a glow image per point costs ten times as much)
                for (const [grow, alpha] of HALO) {
                    cr.setSourceRGBA(tint[0] / 255, tint[1] / 255, tint[2] / 255, alpha * dim);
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

    // A dark, silent room (no voice service) does not dim the party.
    get dimmed() { return (this.cur.dim + (1 - this.cur.dim) * this.party) * this.presence; }
    get swelling() { return 1 + this.party * (0.14 * this.kick - 0.04); }

    glowLevels(dim) {
        const L = this.level, form = this.formed;
        return [Math.min(1, (this.cur.glow * 2.0 + 0.45 * L) * dim * (1 - 0.6 * form)),
            Math.min(1, (0.16 + 0.50 * L) * dim * (1 - 0.9 * form))];
    }

    // This frame for the shader (face-gpu.js): fills `buf` with x, y, radius, brightness per spark in a unit
    // box, and returns the glows and the wake ripple. Kept here so it can be rendered and tested without a Shell.
    sparks(buf, maxPoints) {
        const p = this.presence;
        const base = 0.215 * this.cur.pull * (0.8 + 0.2 * p) * (1 + 0.025 * Math.sin(this.t * 0.9)) * this.swelling;
        const dim = this.dimmed;
        const step = Math.max(this.detail | 0 || 1, Math.ceil(this.n / maxPoints));
        this.project(0.5, 0.5 - this.hop, base, 1, 0.0016, step);
        let o = 0;
        for (let i = 0; i < this.n; i += step) {
            const b = this.bin[i];
            buf[o++] = this.sx[i]; buf[o++] = this.sy[i];
            buf[o++] = this.sr[i] * 1.5;
            buf[o++] = (0.14 + 0.62 * (b + 0.5) / BINS) * (b < 2 ? 0.7 : 1) * 1.15;
        }
        for (; o < buf.length; o += 4)      // mark the unused tail so the shader stops early
            buf[o + 3] = 0;
        let ringR = 0, ringA = 0;
        if (this.pulseT < 1) {
            const q = this.pulseT;
            ringR = base * (1.05 + 1.7 * (1 - Math.pow(1 - q, 3)));
            ringA = 0.7 * (1 - q) * (1 - q);
        }
        // Each beat sends a ring out, unless the wake ripple is using it.
        if (this.party > 0 && this.pulseT >= 1 && this.sinceBeat < 0.45) {
            const q = this.sinceBeat / 0.45;
            ringR = 0.2 + 0.24 * q;
            ringA = 0.45 * (1 - q) * (1 - q) * this.party;
        }
        const [bloom, core] = this.glowLevels(dim);
        return {bloom, core, dim, ringR, ringA, party: this.party, hue: this.hue, beams: this.beams,
            kick: this.kick, hop: this.hop};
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
            this.bin[i] = bin;
            if (this.ear > 0.001 || this.writing > 0.001)
                this.morph(i, cx, cy, m, spread);
            if (this.party > 0.001 && i % 9 < 2)
                this.confetti(i, cx, cy, m);
            counts[this.bin[i]]++;
        }
        return counts;
    }

    // At a party some sparks leave the cloud and dance in a ring round it, jumping outward on the beat.
    confetti(i, cx, cy, m) {
        const ph = this.phase[i], way = i % 9 ? -1 : 1, t = this.t;
        const a = ph + way * (this.beams * 0.45 + t * 0.25 * this.grain[i]);
        const reach = m * (0.27 + 0.07 * (this.scatter[i] - 0.4) + 0.07 * this.kick + 0.015 * Math.sin(t * 5 + ph * 7));
        const twinkle = 0.5 + 0.5 * Math.sin(t * 7 + ph * 11);
        this.sx[i] += (cx + Math.cos(a) * reach - this.sx[i]) * this.party;
        this.sy[i] += (cy + Math.sin(a) * reach - this.sy[i]) * this.party;
        this.sr[i] += (m * 0.0052 * (0.5 + 0.9 * twinkle) - this.sr[i]) * this.party;
        this.bin[i] = BINS - 1 - (twinkle < 0.5 ? 1 : 0);
    }

    // Move spark `i` from its place in the cloud toward its place in a shape. Each sets off at its own moment,
    // so the change swirls instead of sliding.
    morph(i, cx, cy, m, spread) {
        const t = this.t, L = this.level, late = 0.4 * (this.scatter[i] - 0.4);
        const out = 1 + spread * this.scatter[i] * 1.4, dot = m * 0.0052 * (0.8 + 0.2 * this.grain[i]) / 2;
        const ear = smooth(this.ear * 1.4 - late);
        if (ear > 0) {
            let x, y, r, bin;
            const arc = this.wave[i];
            if (arc >= 0) {
                // Sound coming in: a brightness that travels from the outer arc to the inner one; a louder
                // voice lights the outer arcs and opens them wider.
                const beat = 0.5 + 0.5 * Math.cos(TAU * (t * 1.4 + arc / 3));
                const loud = Math.min(1, Math.max(0, 0.45 + 1.8 * L - 0.3 * arc));
                const a = Math.PI + this.across[i] * (0.48 + 0.22 * L);
                const reach = 0.13 + 0.095 * arc - 0.02 * L * beat;
                x = CANAL[0] + Math.cos(a) * reach; y = CANAL[1] + Math.sin(a) * reach;
                const bright = loud * (0.45 + 0.55 * beat);
                bin = Math.min(BINS - 1, (bright * BINS) | 0);
                r = dot * (0.5 + 1.0 * bright) * (1 - 0.35 * this.across[i] * this.across[i]);
            } else {
                // The ear itself: it swells with the voice and shimmers a little.
                const k = 1 + 0.07 * L + 0.008 * Math.sin(t * 1.7), jitter = 0.0015 + 0.007 * L;
                x = CANAL[0] + (this.earX[i] - CANAL[0]) * k + jitter * Math.sin(t * 9 + this.phase[i] * 3);
                y = CANAL[1] + (this.earY[i] - CANAL[1]) * k + jitter * Math.cos(t * 8 + this.phase[i] * 5);
                bin = this.earBin[i];
                r = dot * this.earSize[i];
            }
            this.sx[i] += (cx + (x - 0.5) * m * out - this.sx[i]) * ear;
            this.sy[i] += (cy + (y - 0.5) * m * out - this.sy[i]) * ear;
            this.sr[i] += (r - this.sr[i]) * ear;
            this.bin[i] = Math.round(this.bin[i] + (bin - this.bin[i]) * ear);
        }
        const pen = smooth(this.writing * 1.4 - late);
        if (pen > 0) {
            // A pen runs along the lines, one after the other: what it has just written is bright and lifts.
            const head = (this.writeT * 1.1) % 1.25, behind = head - this.penAt[i];
            const fresh = behind >= 0 ? Math.exp(-behind / 0.14) : 0;
            const bin = behind < 0 ? 0 : Math.min(BINS - 1, 2 + Math.round(3 * fresh));
            const x = this.penX[i], y = this.penY[i] - 0.028 * fresh;
            this.sx[i] += (cx + (x - 0.5) * m * out - this.sx[i]) * pen;
            this.sy[i] += (cy + (y - 0.5) * m * out - this.sy[i]) * pen;
            this.sr[i] += (dot * (behind < 0 ? 0.8 : 1 + 0.7 * fresh) - this.sr[i]) * pen;
            this.bin[i] = Math.round(this.bin[i] + (bin - this.bin[i]) * pen);
        }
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
