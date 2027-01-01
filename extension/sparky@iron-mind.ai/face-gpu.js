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
    vec3 tint = COL;
    float party = U1.z;
    if (party > 0.001) {
        float rad = sqrt(rr);
        float ang = atan(c.y + U2.z, c.x) / 6.2831853;
        // Coloured light beams turning behind the cloud, brighter on the beat, gone before the edge of the box.
        float ray = pow(0.5 + 0.5 * cos(6.2831853 * ang * 7.0 + U2.x * 2.0), 6.0)
            + 0.6 * pow(0.5 + 0.5 * cos(6.2831853 * ang * 5.0 - U2.x * 3.0), 10.0);
        float reach = smoothstep(0.07, 0.17, rad) * (1.0 - smoothstep(0.26, 0.49, rad));
        light += party * U0.z * ray * reach * (0.20 + 0.34 * U2.y);
        // The colour goes round the wheel with the angle and the distance, and turns with the music.
        float h = ang + rad * 0.9 + U1.w;
        vec3 wheel = 0.35 + 0.65 * clamp(abs(fract(h + vec3(0.0, 0.6666667, 0.3333333)) * 6.0 - 3.0) - 1.0, 0.0, 1.0);
        tint = mix(COL, wheel, party);
    }
    vec3 rgb = tint * light;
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
                const decl = `uniform vec3 COL; uniform vec4 U0; uniform vec4 U1; uniform vec4 U2; uniform vec4 P[${MAX_POINTS}];`;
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
        const orb = this.orb, buf = this._buf;
        const {bloom, core, dim, ringR, ringA, party, hue, beams, kick, hop} = orb.sparks(buf, this.maxPoints);
        if (this._loc === null || this._loc.some(l => l < 0)) {
            const loc = ['U0', 'U1', 'P', 'COL', 'U2'].map(n => this.fx.get_uniform_location(n));
            if (loc.some(l => l < 0))
                return;             // the pipeline is built on the first paint
            this._loc = loc;
        }
        this.fx.set_uniform_float(this._loc[0], 4, [bloom, core, dim, 0]);
        this.fx.set_uniform_float(this._loc[1], 4, [ringR, ringA, party, hue]);
        this.fx.set_uniform_float(this._loc[4], 4, [beams, kick, hop, 0]);
        this.fx.set_uniform_float(this._loc[2], 4, buf);
        this.fx.set_uniform_float(this._loc[3], 3, orb.color.map(v => v / 255));
    }
}
