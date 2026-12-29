// The key letters of the virtual keyboard, as native shell text: one label per key, composited by the graphics
// chip like any other actor. The shader paints everything that moves (outline, countdown, fingertip, hands);
// text is what a shader cannot do, and the shell already renders text, so there is no drawing code here.
// A letter is always fully opaque (focus warms to amber, shift and caps as green), on the shader's solid board.

import Clutter from 'gi://Clutter';
import St from 'gi://St';

import {keysBox} from './keyboard.js';

const AMBER = [255, 178, 84];
const GREEN = [104, 232, 166];
const WHITE = [255, 250, 240];
const PAPER = [246, 240, 230];     // the letters: warm white, easy on the eye
const mix = (a, b, f) => a.map((v, i) => Math.round(v + (b[i] - v) * f));

export class KeyLabels {
    constructor(parent) {
        this.box = new St.Widget({reactive: false, visible: false});
        parent.addTopChrome(this.box);
        this._parent = parent;
        this.items = [];
        this.status = new St.Label({style: 'font-size: 14px; color: rgb(246, 240, 230);', opacity: 0});
        this.box.add_child(this.status);
        this._statusText = '';
        this.peekLabel = new St.Label({style: 'font-size: 20px; font-weight: bold;', opacity: 0});
        this.box.add_child(this.peekLabel);
        this._peekChar = null;
    }

    // Called once the layout is known and whenever the widget is resized.
    layout(view, x, y, w, h) {
        this.box.set({x, y, width: w, height: h});
        for (const it of this.items)
            it.bin.destroy();
        const {x: left, y: top, w: kw, h: kh} = keysBox(w, view.aspect), U = kh * view.keys[0].h;
        this.U = U;
        this.top = top;
        this.w = w;
        this.items = view.keys.map(k => {
            const label = new St.Label({text: ''});
            const bin = new St.Bin({
                reactive: false, child: label, x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER,
                x: Math.round(left + k.x * kw), y: Math.round(top + k.y * kh), width: Math.round(k.w * kw), height: Math.round(k.h * kh),
            });
            this.box.add_child(bin);
            return {bin, label, key: k, text: null, tone: null, opacity: -1};
        });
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
                const size = Math.round(U * (text.length > 2 ? 0.25 : 0.36));
                it.size = size;
                it.tone = null;
            }
            // Colour changes in a few steps (it is a style string); brightness is a plain property, smooth.
            const focus = k.hot > 0.7 ? 2 : k.hot > 0.25 ? 1 : 0, latched = k.latched > 0.5 ? 1 : 0;
            const popped = k.pop > 0.35 ? 1 : 0;
            const tone = `${focus}${latched}${popped}`;
            if (tone !== it.tone) {
                it.tone = tone;
                // warm white; the key under the finger warms to amber; just pressed: green; shift or caps on: soft green
                const c = popped ? mix(GREEN, WHITE, 0.4) : latched ? mix(PAPER, GREEN, 0.6) : mix(PAPER, AMBER, 0.55 * (focus / 2));
                it.label.style = `font-size: ${it.size}px; font-weight: 500; color: rgb(${c[0]}, ${c[1]}, ${c[2]});`;
            }
            // A pressed key's letter swells and settles: the confirmation that this one counted.
            const sc = 1 + 0.45 * k.pop;
            if (sc !== it.scale) {
                it.scale = sc;
                it.bin.set_pivot_point(0.5, 0.5);
                it.bin.set_scale(sc, sc);
            }
            const op = Math.round(Math.max(0, Math.min(1, p)) * 255);        // letters are always fully opaque; only the fade in and out changes it
            if (Math.abs(op - it.opacity) >= 2) {
                it.opacity = op;
                it.bin.opacity = op;
            }
        }
        // With --peek, the last character stands in for the last dot for a moment.
        const pk = view.peek, pa = view.peekA;
        if (pk && pk !== this._peekChar) {
            this._peekChar = pk;
            this.peekLabel.text = pk === ' ' ? '_' : pk;
            const [, pw] = this.peekLabel.get_preferred_width(-1);      // natural width: the minimum is that of an ellipsis
            this._pw = pw;
        }
        const cnt = Math.min(view.typed, 30);
        const popOp = Math.round(Math.max(0, Math.min(1, pa * p)) * 255);
        if (popOp !== this.peekLabel.opacity)
            this.peekLabel.opacity = popOp;
        if (pa > 0.01 && cnt > 0) {
            const x = this.w / 2 + (cnt - 1) / 2 * 0.34 * U;
            this.peekLabel.set_position(Math.round(x - (this._pw ?? 12) / 2), Math.round(this.top * 0.5 - 15));
            this.peekLabel.style = 'font-size: 20px; font-weight: bold; color: rgb(255, 250, 240); ' +
                'text-shadow: 0 0 3px rgba(5, 6, 9, 0.95);';
        }
        const msg = view.statusText();
        if (msg !== this._statusText) {
            this._statusText = msg;
            this.status.text = msg;
        }
        const sOp = msg ? Math.round((view.typed === 0 ? 0.65 : 0.5) * p * 255) : 0;
        if (sOp !== this.status.opacity)
            this.status.opacity = sOp;
        // Alone in the strip it is centred; beside a full row of dots it sits to their right, but never past the
        // edge of a keyboard that placement has shrunk.
        const place = `${msg}|${view.typed === 0}|${this.w}|${this.top}`;
        if (place !== this._statusPlace) {
            this._statusPlace = place;
            const [, w] = this.status.get_preferred_width(-1);
            const x = view.typed === 0 ? this.w / 2 - w / 2 : Math.min(this.w / 2 + 15.5 * 0.34 * U + 14, this.w - w - 12);
            this.status.set_position(Math.round(x), Math.round(this.top * 0.5 - 10));
        }
    }

    destroy() {
        this._parent.removeChrome(this.box);
        this.box.destroy();
    }
}
