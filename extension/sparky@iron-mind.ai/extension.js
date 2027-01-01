// Sparky's face: a top-bar indicator, a small menu to type or reset, and a
// transcript bubble. All the work happens in the sparkyd service; this only
// mirrors its events from $XDG_RUNTIME_DIR/sparky.sock (JSON lines).

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Pango from 'gi://Pango';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

import Cairo from 'cairo';

import {Orb, faceMode} from './face.js';
import {GpuOrb} from './face-gpu.js';
import {keysBox, KeyboardView} from './keyboard.js';
import {GpuKeyboard} from './keyboard-gpu.js';
import {KeyLabels} from './keyboard-labels.js';

const LOOK = {
    offline: ['dialog-warning-symbolic', 'Sparky offline'],
    starting: ['content-loading-symbolic', 'Sparky…'],
    idle: ['audio-input-microphone-symbolic', 'Sparky'],
    hearing: ['microphone-sensitivity-high-symbolic', 'Sparky'],
    attentive: ['microphone-sensitivity-high-symbolic', 'listening'],
    processing: ['content-loading-symbolic', 'Sparky'],
    thinking: ['content-loading-symbolic', 'thinking…'],
    speaking: ['audio-speakers-symbolic', 'speaking'],
    quiet: ['weather-clear-night-symbolic', 'Quiet'],
};
const WORDS = ['sparky', 'stop'];
const TRAIN_STYLE = 'background-color: rgba(24,24,28,0.96); border-radius: 16px; padding: 18px 22px; ' +
    'width: 520px; border: 1px solid rgba(255,255,255,0.14);';
const OSD_STYLE = 'background-color: rgba(24,24,28,0.92); border-radius: 14px; ' +
    'padding: 12px 16px; width: 460px; border: 1px solid rgba(255,255,255,0.12);';

function wrapping(label) {
    label.clutter_text.set({
        line_wrap: true,
        line_wrap_mode: Pango.WrapMode.WORD_CHAR,
        ellipsize: Pango.EllipsizeMode.NONE,
    });
    return label;
}

// A plain wrapper around a stock PanelMenu.Button rather than a GObject
// subclass: nothing to register, so the extension can be reloaded freely.
class Indicator {
    constructor(send) {
        this._send = send;
        this.button = new PanelMenu.Button(0.5, 'Sparky');
        const box = new St.BoxLayout({style_class: 'panel-status-menu-box'});
        this._icon = new St.Icon({icon_name: LOOK.offline[0], style_class: 'system-status-icon'});
        this._label = new St.Label({text: LOOK.offline[1], y_align: Clutter.ActorAlign.CENTER});
        box.add_child(this._icon);
        box.add_child(this._label);
        this.button.add_child(box);
        const menu = this.button.menu;

        this._heard = new PopupMenu.PopupMenuItem('Say “Sparky, …” or type below', {reactive: false});
        this._reply = new PopupMenu.PopupMenuItem('', {reactive: false});
        wrapping(this._heard.label);
        wrapping(this._reply.label);
        this._heard.label.style = 'max-width: 420px; color: rgba(255,255,255,0.65);';
        this._reply.label.style = 'max-width: 420px;';
        menu.addMenuItem(this._heard);
        menu.addMenuItem(this._reply);

        const entryItem = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false});
        this._entry = new St.Entry({hint_text: 'Ask Sparky…', x_expand: true, can_focus: true,
            style: 'min-width: 380px;'});
        this._entry.clutter_text.connect('activate', () => {
            const text = this._entry.get_text().trim();
            if (text) {
                this._send({cmd: 'ask', text});
                this._entry.set_text('');
                menu.close();
            }
        });
        entryItem.add_child(this._entry);
        menu.addMenuItem(entryItem);
        menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this._trainMenu = new PopupMenu.PopupSubMenuMenuItem('Voice training');
        this._trainItems = {};
        this._trainStatus = new PopupMenu.PopupMenuItem('', {reactive: false});
        this._trainMenu.menu.addMenuItem(this._trainStatus);
        this._trainMenu.menu.addAction('Record both words (recommended)', () => this._send({cmd: 'train', words: WORDS}));
        this._trainMenu.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        for (const word of WORDS) {
            this._trainItems[word] = this._trainMenu.menu.addAction('', () => this._send({cmd: 'train', words: [word]}));
        }
        this._trainMenu.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this._retrainItem = this._trainMenu.menu.addAction('', () => this._send({cmd: 'train', words: WORDS, retrain: true}));
        menu.addMenuItem(this._trainMenu);
        this.setTrained([]);
        this.setMined({});
        menu.addAction('Stop', () => this._send({cmd: 'stop'}));
        menu.addAction('New session', () => this._send({cmd: 'reset'}));
        // Quiet: no listening at all, no sound, no orb. Ended by this same item, never by voice.
        this._quietItem = menu.addAction('Go quiet', () => this._send({cmd: 'quiet', on: !this._quiet}));
        this._quietFor = new PopupMenu.PopupSubMenuMenuItem('Quiet for…');
        this._quietFor.menu.addAction('1 hour', () => this._send({cmd: 'quiet', on: true, for: '1h'}));
        this._quietFor.menu.addAction('2 hours', () => this._send({cmd: 'quiet', on: true, for: '2h'}));
        this._quietFor.menu.addAction('8 hours', () => this._send({cmd: 'quiet', on: true, for: '8h'}));
        menu.addMenuItem(this._quietFor);
        this._quiet = false;

        menu.connect('open-state-changed', (_menu, open) => {
            if (open) {
                GLib.idle_add(GLib.PRIORITY_DEFAULT, () => {
                    this._entry.grab_key_focus();
                    return GLib.SOURCE_REMOVE;
                });
            }
        });
    }

    setState(state, detail) {
        const [icon, text] = LOOK[state] ?? LOOK.idle;
        this._icon.icon_name = icon;
        this._label.text = detail ? detail.slice(0, 48) : text;
        if (state === 'quiet' && !this._quiet)
            this.setQuiet(true, null);
        else if (state !== 'quiet' && this._quiet && state !== 'offline' && state !== 'starting')
            this.setQuiet(false, null);
    }

    setQuiet(on, until) {
        this._quiet = on;
        this._quietItem.label.text = on ? (until ? `End quiet (until ${until})` : 'End quiet') : 'Go quiet';
        this._quietFor.visible = !on;
    }

    setTrained(list) {
        const done = WORDS.filter(w => list.includes(w)).length;
        this._trainStatus.label.text = done === WORDS.length
            ? 'Both words trained'
            : done === 0
                ? 'Not trained yet: using speech recognition only'
                : `${done} of ${WORDS.length} trained: the other uses speech recognition. Record both to finish.`;
        this._trainStatus.label.style = 'max-width: 330px; color: rgba(255,255,255,0.65);';
        wrapping(this._trainStatus.label);
        for (const word of WORDS)
            this._trainItems[word].label.text = `Re-record “${word}”  ${list.includes(word) ? '✓' : '○ not trained'}`;
    }

    setMined(mined) {
        const n = Object.values(mined).reduce((a, k) => a + (k.false ?? 0) + (k.positive ?? 0), 0);
        this._retrainItem.label.text = n > 0
            ? `Retrain from my room (${n} new clip${n === 1 ? '' : 's'})`
            : 'Retrain from my room (nothing new yet)';
    }

    setExchange(heard, reply) {
        if (heard !== null)
            this._heard.label.text = heard;
        if (reply !== null)
            this._reply.label.text = reply.slice(-700);
    }

    destroy() {
        this.button.destroy();
    }
}


// ---------------------------------------------------------------------------
// The face: Sparky's orb drawn straight onto the desktop, with no window.
// Three looks: hidden, companion (a small orb in the exact middle of the screen) and
// ambient (the whole screen, dimmed, only when asked for). Nothing here takes clicks.
//
// The small orb is part of the desktop: it sits just above the wallpaper, under every
// window, unless "always on top" is on. The full-screen look covers the windows
// either way. While the radio is up there is no full-screen look
// and the small orb stays under the windows, so the radio can always be reached.
// ---------------------------------------------------------------------------
class FaceOverlay {
    constructor(renderer = 'gpu') {
        this._orb = new Orb({points: 460});
        this.mode = 'hidden';
        this._broken = false;
        this._last = GLib.get_monotonic_time();
        this._captionTimer = null;
        this._renderer = renderer;      // 'gpu' (a shader) or 'cairo' (drawn on the processor, the fallback)
        this._gpu = null;
        this._active = 'cairo';         // which of the two views is on screen right now

        this._backdrop = new St.Widget({reactive: false, visible: false, opacity: 0,
            style: 'background-color: rgb(6, 8, 12);'});
        this._area = new St.DrawingArea({reactive: false, visible: false});       // the Cairo view
        this._gpuActor = new St.Widget({reactive: false, visible: false});         // the shader view
        this._text = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, reactive: false,
            visible: false, opacity: 0});
        this._clock = new St.Label({x_align: Clutter.ActorAlign.CENTER,
            style: 'color: rgba(255,236,208,0.80); font-size: 46pt; font-weight: 200;'});
        this._caption = wrapping(new St.Label({x_align: Clutter.ActorAlign.CENTER, text: '',
            style: 'color: rgba(255,214,160,0.86); font-size: 15pt; max-width: 900px; text-align: center; padding-top: 14px;'}));
        this._text.add_child(this._clock);
        this._text.add_child(this._caption);
        this._onTop = false;        // the "always on top" setting
        this._lowered = false;      // asked to step aside for now, despite that setting
        this._radio = false;        // the radio is up: nothing may cover it
        this._raised = false;       // whether the orb is above the windows right now
        this._layerTimer = null;
        for (const a of [this._backdrop, this._text])
            Main.layoutManager.addTopChrome(a);
        // The background group is the bottom of the window stack: what is in it shows on a clear desktop
        // (and through the desktop-icons window) and is covered by any window.
        for (const a of [this._area, this._gpuActor]) {
            Main.layoutManager._backgroundGroup.add_child(a);
            a.connect('destroy', () => this._stopLoop());       // at logout the shell takes the group down itself
        }
        this._monitorsId = Main.layoutManager.connect('monitors-changed', () => this._relayout());

        this._area.connect('repaint', () => this._repaint());
        this._loop = null;          // a plain timer: a Clutter timeline would keep the whole shell redrawing
        this._interval = 33;        // ms between frames for the Cairo view (30 a second)
        this._lastPaint = 0;
        this._cost = 0;             // smoothed milliseconds per Cairo repaint
        this._painted = 0;
        this._clockTimer = null;
        this._frames = 0;
        this._paints = 0;
        this._statTimer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 5, () => {
            if (this._frames)
                console.log(`Sparky face: ${this._active} ${(this._frames / 5).toFixed(0)} frames/s, ${this._cost.toFixed(1)} ms per paint, ` +
                    `interval=${this._interval}ms detail=${this._orb.detail} mode=${this.mode}`);
            this._frames = this._paints = 0;
            return GLib.SOURCE_CONTINUE;
        });
        this._buildGpu();
    }

    _buildGpu() {
        if (this._renderer !== 'gpu' || this._gpu)
            return;
        try {
            this._gpu = new GpuOrb(this._orb);
            this._gpu.attach(this._gpuActor);
        } catch (e) {
            console.error(`Sparky face: the shader renderer is unavailable (${e}); using the Cairo one`);
            this._gpu = null;
        }
    }

    setColor(spec) {
        const named = {amber: [255, 178, 84], cyan: [95, 212, 255], violet: [172, 140, 255], green: [104, 232, 166],
            red: [255, 110, 100], white: [235, 240, 255], pink: [255, 140, 200]};
        let rgb = named[String(spec).toLowerCase()];
        const m = /^#?([0-9a-f]{6})$/i.exec(String(spec));
        if (!rgb && m)
            rgb = [0, 2, 4].map(i => parseInt(m[1].slice(i, i + 2), 16));
        if (rgb && rgb.some((v, i) => v !== this._orb.color[i]))
            this._orb.setColor(rgb);
    }

    setRenderer(name) {
        if (name === this._renderer || !['gpu', 'cairo'].includes(name))
            return;
        this._renderer = name;      // takes effect the next time the face appears
    }

    get _view() { return this._active === 'gpu' ? this._gpuActor : this._area; }

    // -- geometry --------------------------------------------------------------
    // The Cairo view paints small (`inner` pixels) and the compositor scales it up to the size it is shown
    // at (`disp`). The shader view paints every pixel at the size shown, so there `inner` equals `disp`.
    _geometry(mode) {
        const m = Main.layoutManager.primaryMonitor, gpu = this._active === 'gpu';
        if (mode === 'ambient') {
            const d = Math.round(Math.min(m.height * 0.9, m.width * 0.6, 980));
            return {x: Math.round(m.x + (m.width - d) / 2), y: Math.round(m.y + (m.height - d) / 2 - m.height * 0.05), disp: d, inner: gpu ? d : 340};
        }
        // Centred on the monitor, not the work area: the wallpaper is, and its ring has to line up.
        const d = Math.round(Math.max(180, Math.min(230, m.height * 0.2)));
        return {x: Math.round(m.x + (m.width - d) / 2), y: Math.round(m.y + (m.height - d) / 2), disp: d,
            inner: gpu ? d : 160};
    }

    // -- layering ----------------------------------------------------------------
    setOnTop(on) {
        if (on === this._onTop)
            return;
        this._onTop = on;
        this._lowered = false;
        this._updateLayer();
    }

    setLowered(on) {
        if (on === this._lowered)
            return;
        this._lowered = on;
        this._updateLayer();
    }

    setRadio(on) {
        if (on === this._radio)
            return;
        this._radio = on;
        this._updateLayer();
    }

    // `settle` (ms) puts off going down, so leaving full screen is seen to the end above the windows.
    _updateLayer(settle = 0) {
        if (this._layerTimer) {
            GLib.source_remove(this._layerTimer);
            this._layerTimer = null;
        }
        const top = this.mode === 'ambient' || (this._onTop && !this._lowered && !this._radio);
        if (top || !settle) {
            this._setRaised(top);
            return;
        }
        this._layerTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, settle, () => {
            this._layerTimer = null;
            this._setRaised(false);
            return GLib.SOURCE_REMOVE;
        });
    }

    _setRaised(top) {
        if (top === this._raised)
            return;
        this._raised = top;
        let below = this._backdrop;
        for (const a of [this._area, this._gpuActor]) {
            if (top) {
                Main.layoutManager._backgroundGroup.remove_child(a);
                Main.layoutManager.addTopChrome(a);
                Main.layoutManager.uiGroup.set_child_above_sibling(a, below);       // under the clock
                below = a;
            } else {
                Main.layoutManager.removeChrome(a);
                Main.layoutManager._backgroundGroup.add_child(a);
            }
        }
    }

    _relayout() {
        const m = Main.layoutManager.primaryMonitor;
        if (!m)
            return;
        this._view.remove_all_transitions();
        this._place(this._geometry(this.mode === 'hidden' ? 'companion' : this.mode));
        this._backdrop.set({x: m.x, y: m.y, width: m.width, height: m.height});
        if (this.mode === 'ambient')
            this._showText(true);
    }

    _place(g) {
        this._view.set({x: g.x, y: g.y, width: g.inner, height: g.inner});
        this._view.set_scale(g.disp / g.inner, g.disp / g.inner);
    }

    _reinner(inner) {
        // Change how finely the Cairo view is painted without changing how big it looks.
        const v = this._view, disp = v.width * v.scale_x;
        v.set({width: inner, height: inner});
        v.set_scale(disp / inner, disp / inner);
    }

    setMode(mode) {
        if (mode === this.mode)
            return;
        const wasHidden = this.mode === 'hidden', wasAmbient = this.mode === 'ambient';
        if (wasHidden && mode !== 'hidden') {
            // Pick the view for this appearance.
            this._active = this._renderer === 'gpu' && this._gpu && !this._broken ? 'gpu' : 'cairo';
            this._orb.detail = 1;
            if (this._gpu)
                this._gpu.maxPoints = 240;
        }
        this.mode = mode;
        this._updateLayer(wasAmbient || this._layerTimer ? 950 : 0);
        const m = Main.layoutManager.primaryMonitor;
        const g = this._geometry(mode === 'hidden' ? 'companion' : mode);
        const view = this._view;
        if (wasHidden || !view.visible)
            this._place(g);
        if (mode !== 'hidden') {
            view.show();
            this._orb.setPresence(1);
            this._startLoop();
        } else {
            this._orb.setPresence(0);
        }
        if (!wasHidden) {
            if (this._active === 'gpu') {
                view.ease({x: g.x, y: g.y, width: g.inner, height: g.inner, duration: 900,
                    mode: Clutter.AnimationMode.EASE_IN_OUT_CUBIC});
            } else {
                this._reinner(Math.max(g.inner, view.width));       // grow the canvas first, never shrink it mid-flight
                const k = g.disp / view.width;
                view.ease({x: g.x, y: g.y, scale_x: k, scale_y: k, duration: 900,
                    mode: Clutter.AnimationMode.EASE_IN_OUT_CUBIC,
                    onComplete: () => { if (this.mode !== 'ambient') this._reinner(g.inner); }});
            }
        }
        // The shader's cost grows with the number of pixels, so the full-screen look uses fewer sparks.
        if (this._gpu)
            this._gpu.maxPoints = mode === 'ambient' ? 170 : 240;

        const ambient = mode === 'ambient';
        this._backdrop.set({x: m.x, y: m.y, width: m.width, height: m.height});
        if (ambient)
            this._backdrop.show();
        this._backdrop.ease({opacity: ambient ? 236 : 0, duration: ambient ? 1100 : 700,
            mode: Clutter.AnimationMode.EASE_IN_OUT_QUAD,
            onComplete: () => { if (this.mode !== 'ambient') this._backdrop.hide(); }});
        this._showText(ambient);
    }

    _showText(on) {
        const m = Main.layoutManager.primaryMonitor;
        if (on) {
            this._text.set({x: m.x, y: Math.round(m.y + m.height * 0.76), width: m.width});
            this._tickClock();
            this._text.show();
            this._clockTimer ??= GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 15, () => { this._tickClock(); return GLib.SOURCE_CONTINUE; });
        } else if (this._clockTimer) {
            GLib.source_remove(this._clockTimer);
            this._clockTimer = null;
        }
        this._text.ease({opacity: on ? 255 : 0, duration: 800, mode: Clutter.AnimationMode.EASE_IN_OUT_QUAD,
            onComplete: () => { if (this.mode !== 'ambient') this._text.hide(); }});
    }

    _tickClock() {
        this._clock.text = GLib.DateTime.new_now_local().format('%H:%M');
    }

    caption(text) {
        if (this.mode !== 'ambient')
            return;
        this._caption.text = text.slice(-260);
        if (this._captionTimer)
            GLib.source_remove(this._captionTimer);
        this._captionTimer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 14, () => {
            this._captionTimer = null;
            this._caption.text = '';
            return GLib.SOURCE_REMOVE;
        });
    }

    // -- the drawing loop -----------------------------------------------------------
    _startLoop() {
        if (this._loop)
            return;
        this._last = GLib.get_monotonic_time();
        // A party can go on for hours: half the frame rate is plenty for it.
        const ms = this._active !== 'gpu' ? this._interval : this._orb.partyOn ? 33 : 16;
        this._loop = GLib.timeout_add(GLib.PRIORITY_DEFAULT, ms, () => {
            this._frame();
            return this._loop ? GLib.SOURCE_CONTINUE : GLib.SOURCE_REMOVE;
        });
    }

    _stopLoop() {
        if (this._loop) {
            GLib.source_remove(this._loop);
            this._loop = null;
        }
    }

    _frame() {
        const now = GLib.get_monotonic_time(), dt = (now - this._last) / 1e6;
        this._last = now;
        this._frames++;
        this._orb.update(dt);
        if (!this._orb.visible && this.mode === 'hidden') {
            this._stopLoop();
            this._view.hide();
            return;
        }
        if (this._active === 'gpu') {
            try {
                this._gpu.update();
                this._gpuActor.queue_redraw();
            } catch (e) {
                console.error(`Sparky face: shader update failed (${e}); switching to the Cairo view`);
                this._broken = true;
                this._gpuActor.hide();
                this._active = 'cairo';
                this._place(this._geometry(this.mode === 'hidden' ? 'companion' : this.mode));
                this._area.show();
                this._stopLoop();
                this._startLoop();
            }
            return;
        }
        this._paints++;
        this._area.queue_repaint();
    }

    _adapt() {
        // Called every 45 Cairo paints. Painting is the cost, so a slow machine gets fewer frames first, then a thinner cloud.
        const was = this._interval;
        if (this._cost > 9 && this._interval < 50) this._interval = 50;
        else if (this._cost > 14 && this._orb.detail === 1) this._orb.detail = 2;
        else if (this._cost < 4 && this._interval > 33) this._interval = 33;
        if (this._interval !== was && this._loop) {
            this._stopLoop();
            this._startLoop();
        }
    }

    _repaint() {
        // Drawing straight onto the widget's own surface is about four times slower than drawing onto
        // a plain in-memory one, so the orb is drawn offscreen and copied over in a single paint.
        const cr = this._area.get_context();
        try {
            if (this._active === 'cairo') {
                const t0 = GLib.get_monotonic_time();
                const [sw, sh] = this._area.get_surface_size();
                const lw = this._area.width || sw, ds = sw / lw;      // device pixels per logical pixel
                if (!this._off || this._offW !== sw || this._offH !== sh) {
                    this._offCr?.$dispose();
                    this._off = new Cairo.ImageSurface(Cairo.Format.ARGB32, sw, sh);
                    this._off.setDeviceScale(ds, ds);
                    this._offCr = new Cairo.Context(this._off);
                    this._offW = sw; this._offH = sh;
                }
                const o = this._offCr;
                o.setOperator(Cairo.Operator.CLEAR);
                o.paint();
                o.setOperator(Cairo.Operator.OVER);
                this._orb.draw(o, lw, sh / ds, ds);
                cr.setOperator(Cairo.Operator.SOURCE);
                cr.setSourceSurface(this._off, 0, 0);
                cr.paint();
                this._cost += ((GLib.get_monotonic_time() - t0) / 1000 - this._cost) * 0.1;
                if (++this._painted % 45 === 0)
                    this._adapt();
            }
        } catch (e) {
            console.error(`Sparky face: ${e}\n${e.stack}`);
        }
        cr.$dispose();
    }

    // -- inputs --------------------------------------------------------------------
    setState(state) { this._orb.setState(state); }
    setLevels(out, inn) { this._orb.setLevels(out, inn); }
    pulse() { this._orb.pulse(); }
    setMusic(db) { this._orb.setMusic(db); }

    setParty(on) {
        if (on === this._orb.partyOn)
            return;
        this._orb.setParty(on);
        if (this._loop) {
            this._stopLoop();
            this._startLoop();
        }
    }

    destroy() {
        this._stopLoop();
        Main.layoutManager.disconnect(this._monitorsId);
        for (const id of [this._clockTimer, this._captionTimer, this._statTimer, this._layerTimer]) {
            if (id)
                GLib.source_remove(id);
        }
        this._gpu?.detach();
        this._setRaised(true);      // so all four are chrome again, and come out the same way
        for (const a of [this._backdrop, this._area, this._gpuActor, this._text]) {
            Main.layoutManager.removeChrome(a);
            a.destroy();
        }
    }
}

// Decides which look the face has: your preference, whether Sparky is engaged and whether
// the radio is up.
class FaceController {
    constructor(overlay) {
        this._overlay = overlay;
        this._pref = 'auto';        // auto | companion | ambient | hidden
        this._state = 'offline';
        this._engaged = false;
        this._away = false;         // Sparky asked the face to get out of the way
        this._askedAway = false;    // in so many words (`sparky face away`), not just because a window opened
        this._party = false;        // the radio is playing
        this._radio = false;        // the radio is up, playing or not
        this._opened = new Set();   // the windows it stepped aside for, while they are open
        this._engagedTimer = null;
        this._monitor = global.backend.get_core_idle_monitor();
        this._activeWatch = null;
        this._armActive();
        this._windowSignal = global.display.connect('window-created', (_display, window) => {
            // Something was opened on the screen: stop covering it, for as long as it is there.
            if (!this._away && this._overlay.mode !== 'ambient')
                return;
            this._away = true;
            this._opened.add(window);
            window.connectObject(
                'notify::minimized', () => this._recover(),
                'unmanaged', () => {
                    this._opened.delete(window);
                    this._recover();
                }, this);
            this._evaluate();
        });
        this._evaluate();
    }

    _armActive() {
        this._activeWatch = this._monitor.add_user_active_watch(() => {
            this._activeWatch = null;
            this._away = this._askedAway = false;
            this._evaluate();
            this._armActive();
        });
    }

    setPref(pref) {
        if (pref === 'away') {
            this._away = this._askedAway = true;
            this._overlay.setLowered(true);     // even when always on top
            if (!this._engaged && !this._engagedTimer)
                this._endExchangeSoon();        // asked outside an exchange (a background job)
        } else if (['auto', 'companion', 'ambient', 'hidden'].includes(pref)) {
            this._pref = pref;
            this._away = this._askedAway = false;
            this._overlay.setLowered(false);
        }
        this._evaluate();
    }

    setOnTop(on) {
        this._overlay.setOnTop(on);
    }

    setRadio(on) {
        this._radio = on;
        this._overlay.setRadio(on);
        this._evaluate();
    }

    setParty(on) {
        this._party = on;
        this._overlay.setParty(on);
        this._evaluate();
    }

    // Whether the orb comes out to dance: with the radio playing, unless asked away or something other than
    // the radio's own window was opened while it had stepped aside.
    _dancing() {
        if (!this._party || this._askedAway)
            return false;
        return !this._away || [...this._opened].every(w => w.minimized || w.get_title() === 'Radio');
    }

    setState(state) {
        this._state = state;
        const active = ['hearing', 'processing', 'attentive', 'thinking', 'speaking'].includes(state);
        if (this._engagedTimer) {
            GLib.source_remove(this._engagedTimer);
            this._engagedTimer = null;
        }
        if (active) {
            this._engaged = true;
        } else {
            this._endExchangeSoon();
        }
        this._evaluate();
    }

    _endExchangeSoon() {
        this._engagedTimer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 8, () => {
            this._engagedTimer = null;
            this._engaged = false;
            this._recover();
            return GLib.SOURCE_REMOVE;
        });
    }

    // Come back once the exchange is over and nothing it stepped aside for is still on screen.
    _recover() {
        const onScreen = w => !w.minimized && w.window_type !== Meta.WindowType.DESKTOP;
        if (!this._engaged && ![...this._opened].some(onScreen)) {
            this._away = this._askedAway = false;
            this._overlay.setLowered(false);
        }
        this._evaluate();
    }

    _evaluate() {
        this._overlay.setMode(faceMode({pref: this._pref, state: this._state,
            away: this._away, engaged: this._engaged, dancing: this._dancing(), radio: this._radio}));
    }

    destroy() {
        for (const id of [this._engagedTimer])
            if (id)
                GLib.source_remove(id);
        if (this._activeWatch)
            this._monitor.remove_watch(this._activeWatch);
        global.display.disconnect(this._windowSignal);
        for (const window of this._opened)
            window.disconnectObject(this);
    }
}

// ---------------------------------------------------------------------------
// The radio (sparky/radioapp.py) is a process of its own. While it runs, this follows that it is up (the face
// must not cover it), whether it is playing and how loud the music is, so that the orb can dance to it.
// Nothing is drawn here.
// ---------------------------------------------------------------------------
class RadioWatch {
    constructor(onUp, onPlaying, onLevel) {
        this._onUp = onUp;
        this._onPlaying = onPlaying;
        this._onLevel = onLevel;
        this._path = GLib.build_filenamev([GLib.get_user_runtime_dir(), 'sparky-radio.sock']);
        this._cancellable = new Gio.Cancellable();
        this._conn = null;
        this._connecting = false;
        this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 2, () => {
            this._connect();
            return GLib.SOURCE_CONTINUE;
        });
        this._connect();
    }

    _connect() {
        if (this._conn || this._connecting || !GLib.file_test(this._path, GLib.FileTest.EXISTS))
            return;
        this._connecting = true;
        new Gio.SocketClient().connect_async(Gio.UnixSocketAddress.new(this._path), this._cancellable, (c, res) => {
            this._connecting = false;
            try {
                this._conn = c.connect_finish(res);
                this._conn.get_output_stream().write_all(new TextEncoder().encode('{"cmd": "subscribe"}\n'), null);
            } catch (e) {
                this._close();      // left behind by a radio that is gone, or not there yet: tried again soon
                return;
            }
            this._onUp(true);
            this._read(new Gio.DataInputStream({base_stream: this._conn.get_input_stream()}));
        });
    }

    _read(input) {
        input.read_line_async(GLib.PRIORITY_DEFAULT, this._cancellable, (stream, res) => {
            let line;
            try {
                [line] = stream.read_line_finish_utf8(res);
            } catch (e) {
                line = null;
            }
            if (this._cancellable.is_cancelled())
                return;
            if (line === null) {
                this._close();
                return;
            }
            try {
                const m = JSON.parse(line);
                if (m.type === 'playing')
                    this._onPlaying(!!m.on);
                else if (m.type === 'level')
                    this._onLevel(m.db);
            } catch (e) {
                console.error(`Sparky radio: ${e}`);
            }
            this._read(input);
        });
    }

    _close() {
        this._conn?.close(null);
        this._conn = null;
        this._onPlaying(false);
        this._onUp(false);
    }

    destroy() {
        this._cancellable.cancel();
        GLib.source_remove(this._timer);
        this._conn?.close(null);
        this._conn = null;
    }
}

// ---------------------------------------------------------------------------
// The virtual keyboard: shown while sparky.kbd is running (its socket exists), drawn from the frames it
// streams. Nothing here is clickable and nothing here knows what a key types.
// ---------------------------------------------------------------------------
class KeyboardOverlay {
    constructor() {
        this._view = new KeyboardView();
        this._area = new St.DrawingArea({reactive: false, visible: false});         // the Cairo drawing: the fallback
        this._gpuActor = new St.Widget({reactive: false, visible: false});          // the shader: keys, sparks, fingertips
        for (const a of [this._area, this._gpuActor])
            Main.layoutManager.addTopChrome(a);
        this._labels = new KeyLabels(Main.layoutManager);                            // the letters: native shell text, on top
        this._area.connect('repaint', () => this._repaint());
        this._gpu = null;
        this._active = 'cairo';
        try {
            this._gpu = new GpuKeyboard(this._view);
            this._gpu.attach(this._gpuActor);
        } catch (e) {
            console.error(`Sparky keyboard: the shader is unavailable (${e}); using the Cairo drawing`);
            this._gpu = null;
        }
        this._cancellable = new Gio.Cancellable();
        this._conn = null;
        this._loop = null;
        this._last = 0;
        this._connecting = false;
        const dir = GLib.get_user_runtime_dir();
        this._path = GLib.build_filenamev([dir, 'sparky-kbd.sock']);
        this._monitor = Gio.File.new_for_path(dir).monitor_directory(Gio.FileMonitorFlags.NONE, null);
        this._monitorId = this._monitor.connect('changed', (_m, file, _o, event) => {
            if (file.get_basename() === 'sparky-kbd.sock' && event === Gio.FileMonitorEvent.CREATED)
                GLib.timeout_add(GLib.PRIORITY_DEFAULT, 150, () => { this._connect(); return GLib.SOURCE_REMOVE; });
        });
        if (GLib.file_test(this._path, GLib.FileTest.EXISTS))
            this._connect();
    }

    _connect() {
        if (this._conn || this._connecting)
            return;
        this._connecting = true;
        new Gio.SocketClient().connect_async(Gio.UnixSocketAddress.new(this._path), this._cancellable, (c, res) => {
            this._connecting = false;
            try {
                this._conn = c.connect_finish(res);
            } catch (e) {
                return;
            }
            this._view = new KeyboardView({color: this._view.color});
            if (this._gpu)
                this._gpu.view = this._view;
            this._read(new Gio.DataInputStream({base_stream: this._conn.get_input_stream()}));
        });
    }

    _read(input) {
        input.read_line_async(GLib.PRIORITY_DEFAULT, this._cancellable, (stream, res) => {
            let line;
            try {
                [line] = stream.read_line_finish_utf8(res);
            } catch (e) {
                return;
            }
            if (line === null) {
                this._close();
                return;
            }
            try {
                const m = JSON.parse(line);
                if (m.type === 'layout') {
                    this._view.setLayout(m);
                    this._show(m.box, m.place);
                } else if (m.type === 'frame') {
                    this._view.setFrame(m);
                } else if (m.type === 'end') {
                    this._view.end();
                }
            } catch (e) {
                console.error(`Sparky keyboard: ${e}`);
            }
            this._read(input);
        });
    }

    _close() {
        this._conn?.close(null);
        this._conn = null;
        this._view.end();
    }

    // `box` ([x, y, w, h]) is chosen by sparky/kbdplace.py, clear of what is being typed into. It is missing only
    // when the screen's geometry could not be read; then the named place is simply anchored on the primary monitor.
    _geometry(box, place) {
        if (box) {
            const [x, y, width] = box;
            return {x, y, width, height: Math.round(keysBox(width, this._view.aspect).height)};
        }
        const m = Main.layoutManager.primaryMonitor, side = place === 'left' || place === 'right';
        const width = Math.round(Math.min(m.width * (side ? 0.5 : 0.88), side ? 960 : 1600));
        const height = Math.round(keysBox(width, this._view.aspect).height);
        const x = place === 'left' ? 16 : place === 'right' ? m.width - width - 16 : (m.width - width) / 2;
        const y = place === 'top' ? 40 : place === 'bottom' || !place ? m.height - height - 28 : (m.height - height) / 2;
        return {x: Math.round(m.x + x), y: Math.round(m.y + y), width, height};
    }

    _show(box, place) {
        const geom = this._geometry(box, place), {width: w, height: h} = geom;
        this._w = w; this._h = h;
        this._active = this._gpu && !this._broken ? 'gpu' : 'cairo';
        for (const a of [this._area, this._gpuActor])
            a.set(geom);
        this._geom = geom;
        this._view.presence = 0;
        this._view.setPresence(1);
        this._rise = null;
        if (this._active === 'gpu') {
            this._labels.layout(this._view, geom.x, geom.y, w, h);
            this._gpuActor.show();
            this._labels.show();
            this._area.hide();
        } else {
            this._area.show();
        }
        if (!this._loop) {
            this._last = GLib.get_monotonic_time();
            this._loop = GLib.timeout_add(GLib.PRIORITY_DEFAULT, this._active === 'gpu' ? 16 : 33, () => {
                const now = GLib.get_monotonic_time();
                this._view.update((now - this._last) / 1e6);
                this._last = now;
                if (!this._view.visible && !this._conn) {
                    for (const a of [this._area, this._gpuActor])
                        a.hide();
                    this._labels.hide();
                    this._loop = null;
                    return GLib.SOURCE_REMOVE;
                }
                // It rises into place as it appears and sinks as it goes.
                const rise = Math.round((1 - this._view.presence) * 22);
                if (rise !== this._rise) {
                    this._rise = rise;
                    for (const a of [this._area, this._gpuActor, this._labels.box])
                        a.translation_y = rise;
                }
                if (this._active === 'gpu') {
                    // 60 a second while something moves; 30 when the keyboard is just sitting there shimmering.
                    const calm = this._view.tips.length === 0 && this._view.ripples.length === 0;
                    if (calm && (this._tick = !this._tick))
                        return GLib.SOURCE_CONTINUE;
                    try {
                        this._gpu.update(this._w, this._h);
                        this._gpuActor.queue_redraw();
                        this._labels.update(this._view);
                    } catch (e) {
                        console.error(`Sparky keyboard: shader update failed (${e}); using the Cairo drawing`);
                        this._broken = true;
                        this._gpuActor.hide();
                        this._labels.hide();
                        this._active = 'cairo';
                        this._area.show();
                    }
                } else {
                    this._area.queue_repaint();
                }
                return GLib.SOURCE_CONTINUE;
            });
        }
    }

    _repaint() {
        const cr = this._area.get_context();
        try {
            const [sw, sh] = this._area.get_surface_size();
            const lw = this._area.width || sw, ds = sw / lw;
            if (!this._off || this._offW !== sw || this._offH !== sh) {
                this._offCr?.$dispose();
                this._off = new Cairo.ImageSurface(Cairo.Format.ARGB32, sw, sh);
                this._off.setDeviceScale(ds, ds);
                this._offCr = new Cairo.Context(this._off);
                this._offW = sw; this._offH = sh;
            }
            const o = this._offCr;
            o.setOperator(Cairo.Operator.CLEAR);
            o.paint();
            o.setOperator(Cairo.Operator.OVER);
            this._view.draw(o, lw, sh / ds, ds);
            cr.setOperator(Cairo.Operator.SOURCE);
            cr.setSourceSurface(this._off, 0, 0);
            cr.paint();
        } catch (e) {
            console.error(`Sparky keyboard: ${e}\n${e.stack}`);
        }
        cr.$dispose();
    }

    destroy() {
        this._gpu?.detach();
        this._cancellable.cancel();
        if (this._loop)
            GLib.source_remove(this._loop);
        this._monitor.disconnect(this._monitorId);
        this._monitor.cancel();
        this._conn?.close(null);
        this._labels.destroy();
        for (const a of [this._area, this._gpuActor]) {
            Main.layoutManager.removeChrome(a);
            a.destroy();
        }
    }
}

export default class SparkyExtension extends Extension {
    enable() {
        this._cancellable = new Gio.Cancellable();
        this._reply = '';
        this._state = 'offline';
        this._indicator = new Indicator(msg => this._send(msg));
        Main.panel.addToStatusArea('sparky', this._indicator.button, 0, 'right');

        this._osd = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            visible: false,
            reactive: false,
            style: OSD_STYLE,
        });
        this._osdHeard = wrapping(new St.Label({style: 'color: rgba(255,255,255,0.6); font-size: 10.5pt;'}));
        this._osdReply = wrapping(new St.Label({style: 'color: white; font-size: 12pt; padding-top: 4px;'}));
        this._osd.add_child(this._osdHeard);
        this._osd.add_child(this._osdReply);
        Main.layoutManager.addTopChrome(this._osd);
        this._osd.connect('notify::height', () => this._place());
        this._buildTrainPanel();
        this._face = new FaceOverlay();     // a shader by default; `face_renderer = cairo` in Sparky's config forces the fallback
        this._faceCtl = new FaceController(this._face);
        this._keyboard = new KeyboardOverlay();
        this._radio = new RadioWatch(up => this._faceCtl?.setRadio(up), on => this._faceCtl?.setParty(on),
            db => this._face?.setMusic(db));

        this._connect();
    }

    disable() {
        this._radio?.destroy();
        this._radio = null;
        this._keyboard?.destroy();
        this._keyboard = null;
        this._faceCtl?.destroy();
        this._faceCtl = null;
        this._face?.destroy();
        this._face = null;
        this._cancellable.cancel();
        for (const id of [this._retry, this._hideTimer]) {
            if (id)
                GLib.source_remove(id);
        }
        this._retry = this._hideTimer = null;
        this._conn?.close(null);
        this._conn = null;
        Main.layoutManager.removeChrome(this._osd);
        this._osd.destroy();
        this._osd = null;
        if (this._trainHide)
            GLib.source_remove(this._trainHide);
        this._trainHide = null;
        Main.layoutManager.removeChrome(this._train);
        this._train.destroy();
        this._train = null;
        this._indicator.destroy();
        this._indicator = null;
    }

    // -- connection --------------------------------------------------------
    _connect() {
        const path = GLib.build_filenamev([GLib.get_user_runtime_dir(), 'sparky.sock']);
        const client = new Gio.SocketClient();
        client.connect_async(Gio.UnixSocketAddress.new(path), this._cancellable, (c, res) => {
            try {
                this._conn = c.connect_finish(res);
            } catch (e) {
                this._offline(e);
                return;
            }
            const input = new Gio.DataInputStream({base_stream: this._conn.get_input_stream()});
            this._send({cmd: 'subscribe', levels: true});
            this._read(input);
        });
    }

    _read(input) {
        input.read_line_async(GLib.PRIORITY_DEFAULT, this._cancellable, (stream, res) => {
            let line;
            try {
                [line] = stream.read_line_finish_utf8(res);
            } catch (e) {
                this._offline(e);
                return;
            }
            if (line === null) {
                this._offline();
                return;
            }
            try {
                this._onEvent(JSON.parse(line));
            } catch (e) {
                console.error(`Sparky: bad event: ${e}`);
            }
            this._read(input);
        });
    }

    _offline(error) {
        if (error?.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED) || !this._indicator)
            return;
        this._conn = null;
        this._setState('offline');
        this._retry = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 3, () => {
            this._retry = null;
            this._connect();
            return GLib.SOURCE_REMOVE;
        });
    }

    _send(msg) {
        try {
            this._conn?.get_output_stream().write_all(
                new TextEncoder().encode(`${JSON.stringify(msg)}\n`), null);
        } catch (e) {
            console.error(`Sparky: send failed: ${e}`);
        }
    }

    // -- events ------------------------------------------------------------
    _onEvent(e) {
        switch (e.type) {
        case 'status':
            this._indicator.setQuiet(!!e.quiet, e.quiet_until ?? null);
            this._indicator.setTrained(e.trained ?? []);
            this._indicator.setMined(e.mined ?? {});
            this._face?.setRenderer(e.face_renderer);
            if (e.face_color)
                this._face?.setColor(e.face_color);
            this._faceCtl?.setPref(e.face);
            this._faceCtl?.setOnTop(!!e.face_on_top);
            this._setState(e.state);
            break;
        case 'level':
            if (e.src === 'out')
                this._face?.setLevels(e.v, null);
            else
                this._face?.setLevels(null, e.v);
            break;
        case 'wake':
            this._face?.pulse();
            break;
        case 'face':
            if (e.color)
                this._face?.setColor(e.color);
            this._faceCtl?.setPref(e.mode);
            if ('on_top' in e)
                this._faceCtl?.setOnTop(!!e.on_top);
            break;
        case 'state':
            this._setState(e.state);
            break;
        case 'quiet':
            this._indicator.setQuiet(!!e.on, e.until ?? null);
            break;
        case 'train':
            this._onTrain(e);
            break;
        case 'heard':
            this._reply = '';
            this._indicator.setExchange(`You: ${e.text}`, '');
            if (!e.replay)
                this._show(`You: ${e.text}`, '');
            break;
        case 'delta':
            this._reply += e.text;
            this._show(null, this._reply.trim());
            break;
        case 'tool':
            // Stay out of the way (and out of screenshots) while it works.
            this._indicator.setState('thinking', e.text || e.name);
            this._hide();
            break;
        case 'reply':
            if (e.text)
                this._reply = e.text;
            this._indicator.setExchange(null, this._reply.trim());
            if (!e.replay)
                this._show(null, this._reply.trim());
            break;
        case 'reset':
            this._reply = '';
            this._indicator.setExchange('New session', '');
            this._show('New session', '');
            break;
        case 'error':
            this._show(null, e.text);
            break;
        }
    }

    _setState(state) {
        this._state = state;
        this._face?.setState(state);
        this._faceCtl?.setState(state);
        this._indicator.setState(state);
        if (state === 'idle' || state === 'attentive' || state === 'quiet' || state === 'offline')
            this._hideLater(state === 'attentive' ? 12 : 7);
    }

    // -- training panel --------------------------------------------------------
    _buildTrainPanel() {
        this._train = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, visible: false,
            reactive: true, style: TRAIN_STYLE});
        this._trainTitle = new St.Label({style: 'color: rgba(255,255,255,0.6); font-size: 10.5pt;'});
        this._trainPrompt = wrapping(new St.Label({style: 'color: white; font-size: 15pt; padding: 10px 0 12px 0;'}));
        const track = new St.Widget({style: 'background-color: rgba(255,255,255,0.12); border-radius: 3px; ' +
            'height: 6px; width: 476px;'});
        this._trainBar = new St.Widget({style: 'background-color: #5fb4ff; border-radius: 3px; height: 6px;', width: 0});
        track.add_child(this._trainBar);
        this._trainStep = new St.Label({style: 'color: rgba(255,255,255,0.6); font-size: 10pt; padding-top: 6px;'});
        this._trainRec = new St.Label({text: '●  recording: speak now', visible: false,
            style: 'color: #ff5f5f; font-size: 11pt; padding-top: 8px;'});
        this._trainResults = wrapping(new St.Label({style: 'color: #9be29b; font-size: 10.5pt; padding-top: 8px;'}));
        this._trainButton = new St.Button({label: 'Cancel', style_class: 'button', can_focus: true,
            x_align: Clutter.ActorAlign.END, style: 'margin-top: 12px; padding: 6px 18px;'});
        this._trainButton.connect('clicked', () => {
            if (this._training)
                this._send({cmd: 'train_cancel'});
            else
                this._train.visible = false;
        });
        for (const w of [this._trainTitle, this._trainPrompt, track, this._trainStep, this._trainRec,
            this._trainResults, this._trainButton])
            this._train.add_child(w);
        Main.layoutManager.addTopChrome(this._train);
        this._train.connect('notify::width', () => this._placeTrain());
    }

    _placeTrain() {
        const m = Main.layoutManager.primaryMonitor;
        if (m && this._train)
            this._train.set_position(Math.floor(m.x + (m.width - this._train.width) / 2),
                Math.floor(m.y + Main.panel.height + 16));
    }

    _onTrain(e) {
        if (this._trainHide) {
            GLib.source_remove(this._trainHide);
            this._trainHide = null;
        }
        switch (e.phase) {
        case 'start':
            this._training = true;
            this._trainTitle.text = `Training: ${e.words.join(', ')}`;
            this._trainPrompt.text = 'Starting…';
            this._trainStep.text = '';
            this._trainResults.text = '';
            this._trainBar.width = 0;
            this._trainButton.label = 'Cancel';
            this._train.visible = true;
            this._hide();
            break;
        case 'say':
            this._trainPrompt.text = e.text;
            break;
        case 'progress':
            this._trainBar.width = Math.round(476 * e.frac);
            this._trainStep.text = e.label ?? '';
            break;
        case 'record':
            this._trainRec.visible = e.on;
            break;
        case 'training':
            this._trainPrompt.text = 'Learning your voice…';
            break;
        case 'result':
            this._trainResults.text += `${this._trainResults.text ? '\n' : ''}✓ ${e.word}: caught ${e.hits}, ` +
                `${e.false} false trigger${e.false === 1 ? '' : 's'}`;
            break;
        case 'done':
            this._training = false;
            this._trainRec.visible = false;
            this._trainTitle.text = e.cancelled ? 'Training cancelled' : 'Training finished';
            if (e.cancelled)
                this._trainPrompt.text = 'Nothing was changed.';
            this._trainBar.width = e.cancelled ? this._trainBar.width : 476;
            this._trainButton.label = 'Close';
            this._send({cmd: 'status'});
            this._trainHide = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 20, () => {
                this._trainHide = null;
                if (this._train)
                    this._train.visible = false;
                return GLib.SOURCE_REMOVE;
            });
            break;
        }
        this._placeTrain();
    }

    // -- transcript bubble ---------------------------------------------------
    _show(heard, reply) {
        if (this._state === 'quiet')
            return;
        if (this._face?.mode === 'ambient') {
            if (reply)
                this._face.caption(reply);
            return;
        }
        if (heard !== null)
            this._osdHeard.text = heard;
        if (reply !== null) {
            this._osdReply.text = reply.slice(-600);
            this._osdReply.visible = reply.length > 0;
        }
        if (this._hideTimer) {
            GLib.source_remove(this._hideTimer);
            this._hideTimer = null;
        }
        this._osd.visible = true;
        this._place();
    }

    _hide() {
        if (this._osd)
            this._osd.visible = false;
    }

    _hideLater(seconds) {
        if (this._hideTimer)
            GLib.source_remove(this._hideTimer);
        this._hideTimer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, seconds, () => {
            this._hideTimer = null;
            this._hide();
            return GLib.SOURCE_REMOVE;
        });
    }

    _place() {
        const m = Main.layoutManager.primaryMonitor;
        if (!m || !this._osd)
            return;
        this._osd.set_position(
            Math.floor(m.x + m.width - this._osd.width - 16),
            Math.floor(m.y + Main.panel.height + 12));
    }
}
