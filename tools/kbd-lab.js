// A test window for the virtual keyboard: shows what the shell overlay shows, without touching the shell.
//   .venv-kbd/bin/python -m sparky.kbd [--sim] &        # the tracker (the camera, or --sim for the mouse)
//   gjs -m tools/kbd-lab.js [--sim]                      # with --sim the mouse pointer is the fingertip
import Gdk from 'gi://Gdk?version=4.0';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk?version=4.0';
import {KeyboardView, keysBox} from '../extension/sparky@iron-mind.ai/keyboard.js';

const SIM = ARGV.includes('--sim');
const view = new KeyboardView();
let conn = null, W = 1400, H = 560;

Gtk.init();
const win = new Gtk.Window({title: 'Sparky keyboard lab', default_width: W, default_height: H});
const css = new Gtk.CssProvider();
css.load_from_string('window { background-color: #090b10; }');
Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION);
const area = new Gtk.DrawingArea({hexpand: true, vexpand: true});
let box = null;                      // where the keys are inside the window
area.set_draw_func((a, cr, w, h) => {
    const ww = Math.min(w, h * 100 / keysBox(100, view.aspect).height);
    const g = keysBox(ww, view.aspect), hh = g.height;
    box = {x: (w - ww) / 2 + g.x, y: (h - hh) / 2 + g.y, w: g.w, h: g.h};
    cr.translate((w - ww) / 2, (h - hh) / 2);
    view.draw(cr, ww, hh, 1);
});
let last = GLib.get_monotonic_time();
area.add_tick_callback(() => {
    const now = GLib.get_monotonic_time();
    view.update((now - last) / 1e6); last = now;
    area.queue_draw();
    return GLib.SOURCE_CONTINUE;
});
if (SIM) {
    const motion = new Gtk.EventControllerMotion();
    motion.connect('motion', (c, x, y) => {
        if (!box || !conn) return;
        const tip = [(x - box.x) / box.w, (y - box.y) / box.h];
        send({tips: [tip]});
    });
    area.add_controller(motion);
}
function send(msg) {
    try { conn?.get_output_stream().write_all(new TextEncoder().encode(`${JSON.stringify(msg)}\n`), null); } catch (e) { /* closed */ }
}
const quit = new Gtk.EventControllerKey();
quit.connect('key-pressed', (c, keyval) => { if (Gdk.keyval_name(keyval) === 'q') loop.quit(); return true; });
win.add_controller(quit);
win.set_child(area);

function read(input) {
    input.read_line_async(GLib.PRIORITY_DEFAULT, null, (s, res) => {
        let line;
        try { [line] = s.read_line_finish_utf8(res); } catch (e) { return; }
        if (line === null) { view.end(); return; }
        const m = JSON.parse(line);
        if (m.type === 'layout') { view.setLayout(m); view.presence = 1; }
        else if (m.type === 'frame') view.setFrame(m);
        else if (m.type === 'end') view.end();
        read(input);
    });
}
const path = GLib.build_filenamev([GLib.get_user_runtime_dir(), 'sparky-kbd.sock']);
new Gio.SocketClient().connect_async(Gio.UnixSocketAddress.new(path), null, (c, res) => {
    conn = c.connect_finish(res);
    read(new Gio.DataInputStream({base_stream: conn.get_input_stream()}));
});
const loop = GLib.MainLoop.new(null, false);
win.connect('close-request', () => { loop.quit(); return false; });
win.present();
loop.run();
