// The key letters of the virtual keyboard, as native shell text: one label per key, composited by the graphics
// chip like any other actor. The shader paints everything that moves (outline, countdown, fingertip, hands);
// text is what a shader cannot do, and the shell already renders text, so there is no drawing code here.
// A letter is always fully opaque (focus shows as a whiter colour, shift and caps as green), and a CSS shadow keeps a letter readable over a bright
// window with nothing behind it.

import Clutter from 'gi://Clutter';
import St from 'gi://St';

const AMBER = [255, 178, 84];
const GREEN = [104, 232, 166];
const WHITE = [255, 250, 240];
const mix = (a, b, f) => a.map((v, i) => Math.round(v + (b[i] - v) * f));

export class KeyLabels {
    constructor(parent) {
        this.box = new St.Widget({reactive: false, visible: false});
        parent.addTopChrome(this.box);
        this._parent = parent;
        this.items = [];
        this.status = new St.Label({style: 'font-size: 15px;', opacity: 0});
        this.box.add_child(this.status);
        this._statusText = '';
    }

    // Called once the layout is known and whenever the widget is resized.
    layout(view, x, y, w, h) {
        this.box.set({x, y, width: w, height: h});
        for (const it of this.items)
            it.bin.destroy();
        const kh = w / view.aspect, top = h - kh, U = kh * view.keys[0].h;
        this.U = U;
        this.top = top;
        this.w = w;
        this.items = view.keys.map(k => {
            const label = new St.Label({text: ''});
            const bin = new St.Bin({
                reactive: false, child: label, x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER,
                x: Math.round(k.x * w), y: Math.round(top + k.y * kh), width: Math.round(k.w * w), height: Math.round(k.h * kh),
            });
            this.box.add_child(bin);
            return {bin, label, key: k, text: null, tone: null, opacity: -1};
        });
        this._size = null;
        this._statusText = null;
    }

    show() { this.box.show(); }
    hide() { this.box.hide(); }

    update(view) {
        if (!this.items.length)
            return;
        const p = view.presence, U = this.U;
        for (const it of this.items) {
            const k = it.key;
            const text = view.labelOf(k);
            if (text !== it.text) {
                it.text = text;
                it.label.text = text;
                const size = Math.round(U * (text.length > 2 ? 0.27 : 0.40));
                it.size = size;
                it.tone = null;
            }
            // Colour changes in a few steps (it is a style string); brightness is a plain property, smooth.
            const focus = k.hot > 0.7 ? 2 : k.hot > 0.25 ? 1 : 0, latched = k.latched > 0.5 ? 1 : 0;
            const tone = `${focus}${latched}`;
            if (tone !== it.tone) {
                it.tone = tone;
                const c = mix(mix(AMBER, WHITE, 0.45 + 0.25 * focus), GREEN, latched * 0.5);   // focus shows as a whiter letter
                it.label.style = `font-size: ${it.size}px; color: rgb(${c[0]}, ${c[1]}, ${c[2]}); ` +
                    'text-shadow: 0 0 3px rgba(5, 6, 9, 0.95), 0 1px 4px rgba(5, 6, 9, 0.8);';
            }
            const op = Math.round(Math.max(0, Math.min(1, p)) * 255);        // letters are always fully opaque; only the fade in and out changes it
            if (Math.abs(op - it.opacity) >= 2) {
                it.opacity = op;
                it.bin.opacity = op;
            }
        }
        const msg = view.statusText();
        if (msg !== this._statusText) {
            this._statusText = msg;
            this.status.text = msg;
            this._size = null;
        }
        const sOp = msg ? Math.round((view.typed === 0 ? 0.65 : 0.5) * p * 255) : 0;
        if (sOp !== this.status.opacity)
            this.status.opacity = sOp;
        if (this._size !== this.status.text) {
            this._size = this.status.text;
            const [w] = this.status.get_preferred_width(-1);
            const y = this.top * 0.5 + (view.typed === 0 ? 0 : U * 0.55);
            this.status.set_position(Math.round(this.w / 2 - w / 2), Math.round(y - 10));
        }
    }

    destroy() {
        this._parent.removeChrome(this.box);
        this.box.destroy();
    }
}
