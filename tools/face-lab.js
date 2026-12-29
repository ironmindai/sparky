// A test window for the orb: gjs -m tools/face-lab.js [state] [--fullscreen]
// Shows the same drawing module the shell extension uses, with simulated loudness,
// and prints how long each frame takes to draw.
import Cairo from 'cairo';
import Gdk from 'gi://Gdk?version=4.0';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk?version=4.0';
import {Orb} from '../extension/sparky@iron-mind.ai/face.js';

const TAU = Math.PI * 2;
const state = ARGV.find(a => !a.startsWith('--')) ?? 'speaking';
const orb = new Orb();
orb.setState(state);
const smooth = x => { x = Math.min(1, Math.max(0, x)); return x * x * (3 - 2 * x); };
function voice(t) {
    const syl = Math.pow(Math.max(0, Math.sin(TAU * (4.1 * t + 0.35 * Math.sin(TAU * 0.31 * t)))), 1.4);
    const phrase = smooth(Math.sin(TAU * 0.62 * t + 0.8 * Math.sin(TAU * 0.17 * t)) * 1.6 + 0.5);
    return syl * phrase * (0.72 + 0.28 * Math.sin(TAU * 0.23 * t + 1));
}
Gtk.init();
const win = new Gtk.Window({title: 'Sparky face lab', default_width: 700, default_height: 700});
const css = new Gtk.CssProvider();
css.load_from_string('window { background-color: #090b10; }');
Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION);
const area = new Gtk.DrawingArea({hexpand: true, vexpand: true});
let drawMs = 0, frames = 0, spent = 0, last = GLib.get_monotonic_time();
area.set_draw_func((a, cr, w, h) => {
    const t0 = GLib.get_monotonic_time();
    orb.draw(cr, w, h);
    spent += (GLib.get_monotonic_time() - t0) / 1000; frames++;
});
area.add_tick_callback((w, clock) => {
    const now = GLib.get_monotonic_time(), dt = (now - last) / 1e6; last = now;
    orb.setLevels(voice(orb.t), 900 * (0.3 + 0.7 * voice(orb.t * 0.8 + 3)));
    orb.update(dt);
    area.queue_draw();
    return GLib.SOURCE_CONTINUE;
});
GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 3, () => {
    print(`draw ${(spent / Math.max(1, frames)).toFixed(2)} ms/frame, ${(frames / 3).toFixed(0)} fps (${orb.state})`);
    spent = 0; frames = 0;
    return GLib.SOURCE_CONTINUE;
});
// Keys 1-8 switch state, p pulses, q quits.
const names = ['idle', 'hearing', 'attentive', 'thinking', 'speaking', 'quiet', 'offline', 'processing'];
const keys = new Gtk.EventControllerKey();
keys.connect('key-pressed', (c, keyval) => {
    const name = Gdk.keyval_name(keyval);
    if (name >= '1' && name <= '8') orb.setState(names[Number(name) - 1]);
    else if (name === 'p') orb.pulse();
    else if (name === 'q') loop.quit();
    return true;
});
win.add_controller(keys);
win.set_child(area);
if (ARGV.includes('--fullscreen')) win.fullscreen();
const loop = GLib.MainLoop.new(null, false);
win.connect('close-request', () => { loop.quit(); return false; });
win.present();
loop.run();
