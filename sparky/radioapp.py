"""The radio process: the window with the set in it, the player, the socket and the hand tracker.

    /usr/bin/python3 -m sparky.radioapp          (started by `sparky radio`; system Python: GTK and GStreamer)

The window goes through XWayland on purpose: a Wayland client may not say where its window goes, and the radio
must go to a corner when asked. It stays above other windows and never takes the keyboard focus. While the
virtual keyboard or the sessions viewer is up it hides and ends its hand tracker (the camera is theirs);
the music plays on. While the hand mouse is on it stays on screen and ends its tracker: the mouse clicks it.

For tests: SPARKY_RADIO_SIM=1 takes fingertips from the socket ({"cmd": "tips", "tips": [[x, y]]}) and never
touches the camera; SPARKY_RADIO_SILENT=1 plays into nothing and says nothing.
"""
import json
import os
import signal
import socket
import subprocess
import sys
import time

if os.environ.get('DISPLAY'):
    os.environ['GDK_BACKEND'] = 'x11'

import cairo                                            # noqa: E402
import gi                                               # noqa: E402

gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('Gst', '1.0')
from gi.repository import Gdk, Gio, GLib, Gst, Gtk      # noqa: E402

from sparky import radio                                # noqa: E402
from sparky.kbd import MOUSE_CLAIM, VIEWER_CLAIM, camera_claimed      # noqa: E402
from sparky.radioview import SONG, View                 # noqa: E402

SIM = bool(os.environ.get('SPARKY_RADIO_SIM'))
SILENT = bool(os.environ.get('SPARKY_RADIO_SILENT'))
PYTHON = os.path.join(radio.ROOT, '.venv-kbd', 'bin', 'python')
SIZE = 780              # width on screen in logical pixels (radio_size in the config file)
STALE = 0.3             # a hand older than this is gone
SETTLE = 1.0            # no presses this soon after appearing: a hand may already be where a button lands
DUCK = 0.2              # the music's level while the station's name is spoken


class Player:
    """A live stream through GStreamer, started again if it drops."""

    def __init__(self):
        Gst.init(None)
        self.bin = Gst.ElementFactory.make('playbin3') or Gst.ElementFactory.make('playbin')
        self.bin.set_property('flags', 0x02 | 0x10)         # audio and software volume only
        if SILENT:
            self.bin.set_property('audio-sink', Gst.ElementFactory.make('fakesink'))
        self.on_level = None                                # told the loudness, about 20 times a second
        meter = Gst.ElementFactory.make('level')            # before the volume: beats show however quiet it is
        if meter:
            meter.set_property('interval', 50 * Gst.MSECOND)
            self.bin.set_property('audio-filter', meter)
        self.bin.connect('source-setup', self._source)
        self.bin.connect('deep-element-added', self._element)
        bus = self.bin.get_bus()
        bus.add_signal_watch()
        bus.connect('message', self._message)
        self.url = None
        self.title, self.state, self.level = '', 'stopped', 60
        self.icy, self.stream = False, 0    # titles come from the ICY demuxer; which start of a stream this is
        self.duck_until, self.retries, self.retry_id = 0.0, 0, 0

    def _source(self, playbin, source):
        if source.find_property('user-agent'):
            source.set_property('user-agent', 'sparky-radio (GStreamer)')

    def _element(self, playbin, sub_bin, element):
        """A shoutcast stream's song titles are read where they are taken out of it: the tags that reach the bus
        are merged on the way and keep the first title for ever."""
        factory = element.get_factory()
        if factory and factory.get_name() == 'icydemux':
            self.icy = True
            element.connect('pad-added', lambda demux, pad: pad.add_probe(
                Gst.PadProbeType.EVENT_DOWNSTREAM, self._event, self.stream))

    def _event(self, pad, info, stream):
        """On the streaming thread: hand a new title over to the main loop."""
        event = info.get_event()
        if event.type == Gst.EventType.TAG:
            ok, title = event.parse_tag().get_string('title')
            GLib.idle_add(self._titled, stream, title if ok else '')
        return Gst.PadProbeReturn.OK

    def _titled(self, stream, title):
        if stream == self.stream and self.url:      # not a late one from the station just left
            self.title = title
        return False

    def play(self, url):
        self.url, self.retries = url, 0
        self._start()

    def _start(self):
        self._cancel_retry()
        self.title, self.state = '', 'tuning'
        self.bin.set_state(Gst.State.NULL)
        self.icy, self.stream = False, self.stream + 1
        self.bin.set_property('uri', self.url)
        self._apply()
        self.bin.set_state(Gst.State.PLAYING)

    def stop(self):
        self._cancel_retry()
        self.url, self.title, self.state = None, '', 'stopped'
        self.stream += 1
        self.bin.set_state(Gst.State.NULL)

    def volume(self, value):
        self.level = value
        self._apply()

    def duck(self, seconds):
        self.duck_until = time.monotonic() + seconds
        self._apply()
        GLib.timeout_add(int(seconds * 1000) + 50, lambda: self._apply() and False)

    def _apply(self):
        v = (self.level / 100) ** 2                          # an even-sounding knob
        self.bin.set_property('volume', v * (DUCK if time.monotonic() < self.duck_until else 1))
        return True

    def _cancel_retry(self):
        if self.retry_id:
            GLib.source_remove(self.retry_id)
            self.retry_id = 0

    def _message(self, bus, msg):
        t = msg.type
        # Never read msg.src: it may be the audio sink playbin is still setting up, not yet given a parent, and
        # Python taking a reference to such an object frees it under playbin (a segfault). Ask playbin instead.
        if t == Gst.MessageType.STATE_CHANGED:
            if self.url and self.bin.get_state(0)[1] == Gst.State.PLAYING:
                self.state, self.retries = 'on air', 0
        elif t == Gst.MessageType.ELEMENT and self.on_level:
            data = msg.get_structure()
            if data and data.get_name() == 'level':
                rms = data.get_value('rms')
                if rms:
                    self.on_level(max(-90.0, sum(rms) / len(rms)))
        elif t == Gst.MessageType.TAG and not self.icy:     # HLS and the like; shoutcast: see _element
            ok, title = msg.parse_tag().get_string('title')
            if ok:
                self.title = title
        elif t in (Gst.MessageType.ERROR, Gst.MessageType.EOS) and self.url:
            try:
                why = msg.parse_error()[0].message if t == Gst.MessageType.ERROR else 'the stream ended'
            except UnicodeDecodeError:                      # the retry below must happen whatever the text is
                why = 'an error that cannot be read'
            print(f'sparky-radio: {self.url}: {why}', file=sys.stderr, flush=True)
            self.bin.set_state(Gst.State.NULL)
            self.state = 'no signal'
            if not self.retry_id:
                wait = (2, 4, 8, 15, 30)[min(self.retries, 4)]
                self.retries += 1
                self.retry_id = GLib.timeout_add_seconds(wait, self._retry)

    def _retry(self):
        self.retry_id = 0
        if self.url:
            self._start()
        return False


def announce(player, text):
    """The station's name in the assistant's own voice. Speaking is not listening: this does not wake it."""
    if SILENT:
        return
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1)
            s.connect(radio.DAEMON_SOCKET)
            s.makefile('r').readline()                      # its status greeting
            s.sendall((json.dumps({'cmd': 'say', 'text': text + '.'}) + '\n').encode())
    except OSError:
        return                                              # no voice service: the dial shows the name anyway
    player.duck(1.6 + 0.08 * len(text))


class Tracker:
    """The camera process, running only while the set is on screen."""

    def __init__(self, on_line, camera='auto', options=(), module='sparky.radiotrack'):
        self.on_line, self.camera, self.options, self.module = on_line, camera, list(options), module
        self.proc, self.watch, self.buf = None, 0, b''
        self.failed = 0.0

    def start(self):
        if self.proc or time.monotonic() - self.failed < 5:
            return
        if not os.path.exists(PYTHON):
            self.on_line({'error': 'hand tracking is not installed: run ./install.sh'})
            self.failed = time.monotonic()
            return
        self.proc = subprocess.Popen([PYTHON, '-m', self.module, '--camera', self.camera, *self.options], cwd=radio.ROOT,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.buf = b''
        self.watch = GLib.io_add_watch(self.proc.stdout.fileno(), GLib.PRIORITY_DEFAULT,
                                       GLib.IOCondition.IN | GLib.IOCondition.HUP, self._read)

    def _read(self, fd, cond):
        data = os.read(fd, 65536)
        if not data:
            self.watch = 0
            self.stop()
            self.failed = time.monotonic()
            return False
        *lines, self.buf = (self.buf + data).split(b'\n')
        for line in lines:
            try:
                self.on_line(json.loads(line))
            except ValueError:
                pass
        return True

    def stop(self):
        """Returns once the process is gone, so the camera is free for whoever asked."""
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        proc, self.proc = self.proc, None
        if not proc:
            return
        try:
            proc.stdin.close()
            proc.wait(1)
        except (OSError, subprocess.TimeoutExpired):
            proc.kill()
            proc.wait()
        proc.stdout.close()


class App:
    def __init__(self):
        cfg = radio.load_config()
        self.player = Player()
        self.radio = radio.Radio(self.player, lambda text: announce(self.player, text))
        self.engine = radio.engine(float(cfg.get('radio_dwell', 0.8)))
        self.view = View()
        self.size = int(cfg.get('radio_size', SIZE))
        self.tracker = None if SIM else Tracker(self.seen, str(cfg.get('keyboard_camera', 'auto')))
        self.tips, self.skel, self.stamp, self.error = [], [], 0.0, None
        self.yielded = False                # the keyboard or the sessions viewer has the camera
        self.locked = False                 # the screen is locked or blanked: nobody can see the set
        self.by_mouse = False               # the hand mouse is on: it has the camera, and clicks the set itself
        self.shown_at = 0.0
        self.placed = None
        self.drawn = None
        self.followers = []                 # the shell extension: told when music plays, and how loud
        self.told = False
        self.player.on_level = self.level
        self.window = self.make_window()

    # -- window --------------------------------------------------------------------------------
    def make_window(self):
        win = Gtk.Window(title='Radio')
        win.set_decorated(False)
        win.set_resizable(False)
        win.set_accept_focus(False)
        win.set_focus_on_map(False)
        win.set_keep_above(True)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        win.stick()
        visual = win.get_screen().get_rgba_visual()
        if visual:
            win.set_visual(visual)                  # only for the rounded corners: the set itself is solid
        win.set_app_paintable(True)
        area = Gtk.DrawingArea()
        area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        area.connect('draw', self.draw)
        area.connect('button-press-event', self.click)
        win.add(area)
        win.connect('delete-event', lambda *a: self.close() or True)
        self.area = area
        return win

    def free_area(self):
        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        a = monitor.get_workarea()
        g = monitor.get_geometry()
        top = max(a.y, g.y + 32)                    # clear of the shell's top bar even if it is not reserved
        return a.x, top, a.width, a.y + a.height - top

    def place(self):
        x, y, w, h = radio.geometry(self.radio.place, self.free_area(), self.size)
        if (x, y, w, h) != self.placed:
            self.placed = (x, y, w, h)
            self.window.set_size_request(w, h)
            self.window.resize(w, h)
        self.window.move(x, y)

    def show(self):
        self.shown_at = time.monotonic()
        self.place()
        self.window.show_all()
        self.window.move(*self.placed[:2])

    def draw(self, area, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        self.view.draw(cr, area.get_allocated_width(), area.get_allocated_height(), self.snapshot(),
                       area.get_scale_factor())
        return True

    def click(self, area, event):
        """A mouse works too."""
        w, h = area.get_allocated_width(), area.get_allocated_height()
        hit = self.engine.hit(event.x / w, event.y / h)
        if hit:
            self.view.pressed(hit.id)
            self.press(hit.id)
        return True

    # -- what is shown -------------------------------------------------------------------------
    def status(self, fresh):
        if self.by_mouse:
            return 'click a control with the hand mouse'
        if self.error:
            return 'no camera'
        if not SIM and not self.stamp:
            return 'warming up the camera'
        if not fresh or not self.tips:
            return 'hold a finger up to the camera'
        return 'hover on a control'

    def snapshot(self):
        r = self.radio
        fresh = time.monotonic() - self.stamp < STALE
        return {'stations': r.stations, 'country': r.country, 'index': r.index, 'playing': r.playing, 'volume': r.volume,
                'state': self.player.state if r.playing else 'stopped', 'title': r.song,
                'tips': getattr(self, 'frame_tips', []), 'skel': self.skel if fresh else [],
                'status': self.status(fresh)}

    def seen(self, msg):
        if 'error' in msg:
            self.error = msg['error']
            print(f"sparky-radio: {self.error}", file=sys.stderr, flush=True)
            return
        self.error = None
        self.tips = [tuple(p) for p in msg.get('tips', [])]
        self.skel = msg.get('skel', [])
        self.stamp = time.monotonic()

    # -- the beat ------------------------------------------------------------------------------
    def press(self, control):
        self.radio.press(control)
        self.after_command()

    def after_command(self):
        if self.radio.closed:
            self.close()
        elif not self.yielded:
            self.place()

    def claimed(self):
        """The virtual keyboard and the sessions viewer come before the set."""
        return camera_claimed() or camera_claimed(VIEWER_CLAIM)

    def tick(self):
        now = time.monotonic()
        self.party()
        claimed = self.claimed()
        if claimed != self.yielded:
            self.yielded = claimed
            if claimed:
                if self.tracker:
                    self.tracker.stop()
                self.window.hide()
                self.engine.pointers.clear()
                self.stamp = 0.0
            else:
                self.show()
        if self.yielded or self.radio.closed:
            return True
        if self.locked:                     # the camera is only for a set that can be seen; the music plays on
            if self.tracker:
                self.tracker.stop()
            return True
        by_mouse = camera_claimed(MOUSE_CLAIM)
        if by_mouse != self.by_mouse:
            self.by_mouse = by_mouse
            self.engine.pointers.clear()
            self.tips, self.skel, self.stamp, self.error = [], [], 0.0, None
            self.shown_at = now             # a hand may still be up when the camera comes back
        if self.tracker:
            self.tracker.stop() if by_mouse else self.tracker.start()
        points = self.tips if now - self.stamp < STALE else []
        frame, actions = self.engine.update(points, now)
        self.frame_tips = frame['tips']
        if now - self.shown_at > SETTLE:
            for a in actions:
                self.view.pressed(a.key)
                self.press(a.value)
                if self.radio.closed:
                    return False
        # Redraw only when the picture would differ: the set sits there for hours.
        snap = self.snapshot()
        key = json.dumps({**snap, 'stations': len(snap['stations'])})
        if key != self.drawn or self.view.animating(now):
            self.drawn = key
            self.area.queue_draw()
        elif self.view.scrolling(now):      # a long song title moving: only its strip needs painting
            sx, sy = self.area.get_allocated_width() / radio.WIDTH, self.area.get_allocated_height() / radio.HEIGHT
            x, y, w, h = SONG
            self.area.queue_draw_area(int(x * sx), int(y * sy), int(w * sx) + 2, int(h * sy) + 2)
        return True

    def watch_screen(self):
        """Follow the screen lock (and blanking), which GNOME tells on the session bus."""
        name, path = 'org.gnome.ScreenSaver', '/org/gnome/ScreenSaver'
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            self.bus.signal_subscribe(None, name, 'ActiveChanged', path, None, Gio.DBusSignalFlags.NONE,
                                      lambda *a: self.screen(a[5].unpack()[0]))
        except GLib.Error as e:
            print(f'sparky-radio: cannot follow the screen lock: {e.message}', file=sys.stderr, flush=True)
            return
        try:        # it may be locked already (asked for by voice from across the room)
            got = self.bus.call_sync(name, path, name, 'GetActive', None, None, Gio.DBusCallFlags.NONE, 1000, None)
            self.screen(got.unpack()[0])
        except GLib.Error:
            pass    # no such service here: the signal, if it ever comes, is enough

    def screen(self, locked):
        self.locked = bool(locked)
        self.engine.pointers.clear()
        self.stamp, self.shown_at = 0.0, time.monotonic()

    # -- the party -----------------------------------------------------------------------------
    def sounding(self):
        return self.radio.playing and not self.radio.closed and self.player.state == 'on air'

    def tell(self, conn, event):
        """Without ever waiting: a follower that does not keep up is dropped (it connects again)."""
        line = (json.dumps(event) + '\n').encode()
        try:
            if conn.send(line, socket.MSG_DONTWAIT) == len(line):
                return
        except OSError:
            pass
        self.followers.remove(conn)
        try:
            conn.shutdown(socket.SHUT_RDWR)     # its watch in receive() sees the end and closes it
        except OSError:
            pass

    def follow(self, conn):
        self.followers.append(conn)
        self.told = self.sounding()
        self.tell(conn, {'type': 'playing', 'on': self.told})

    def party(self):
        on = self.sounding()
        if on != self.told:
            self.told = on
            for conn in list(self.followers):
                self.tell(conn, {'type': 'playing', 'on': on})

    def level(self, db):
        for conn in list(self.followers):
            self.tell(conn, {'type': 'level', 'db': round(db, 1)})

    # -- the socket ----------------------------------------------------------------------------
    def listen(self):
        if os.path.exists(radio.SOCKET):
            os.unlink(radio.SOCKET)
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(radio.SOCKET)
        os.chmod(radio.SOCKET, 0o600)
        self.server.listen(8)
        GLib.io_add_watch(self.server.fileno(), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN, self.accept)

    def accept(self, fd, cond):
        conn, _ = self.server.accept()
        conn.settimeout(1)
        GLib.io_add_watch(conn.fileno(), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP,
                          self.receive, conn, [b''])
        return True

    def receive(self, fd, cond, conn, buf):
        try:
            data = conn.recv(65536)
            if not data:
                raise OSError
            *lines, buf[0] = (buf[0] + data).split(b'\n')
            for line in lines:
                msg = json.loads(line)
                if msg.get('cmd') == 'subscribe':
                    self.follow(conn)
                    continue
                if msg.get('cmd') == 'tips' and SIM:
                    self.seen(msg)
                    continue
                if msg.get('cmd') == 'geometry':            # for tests
                    reply = {'ok': True, 'box': self.placed, 'visible': self.window.get_visible(), 'locked': self.locked,
                             'camera': bool(self.tracker and self.tracker.proc)}
                else:
                    ok, text = self.radio.command(str(msg.get('cmd')), str(msg.get('what') or ''), msg.get('place'))
                    if ok and msg.get('cmd') in ('open', 'place') and not self.yielded:
                        self.show()
                    if ok and self.yielded and msg.get('cmd') in ('open', 'play', 'station', 'next', 'prev'):
                        by = 'keyboard' if camera_claimed() else 'sessions viewer'
                        text += f' (the set is hidden while the {by} is up)'
                    reply = {'ok': ok, 'text': text}
                conn.sendall((json.dumps(reply) + '\n').encode())
                self.after_command()
            return not self.radio.closed
        except (OSError, ValueError, AttributeError):
            if conn in self.followers:
                self.followers.remove(conn)
            conn.close()
            return False

    # -- life ----------------------------------------------------------------------------------
    def run(self):
        self.listen()
        self.watch_screen()
        radio.stop_old_unit()               # never two stations at once
        self.yielded = self.claimed()
        if not self.yielded:
            self.show()
        GLib.timeout_add(33, self.tick)
        signal.signal(signal.SIGTERM, lambda *a: GLib.idle_add(self.close))
        Gtk.main()

    def close(self):
        """Music off, camera released, window gone."""
        self.radio.closed = True
        self.player.stop()
        if self.tracker:
            self.tracker.stop()
        self.window.hide()
        if os.path.exists(radio.SOCKET):
            os.unlink(radio.SOCKET)
        GLib.timeout_add(100, Gtk.main_quit)


def main():
    if radio.request({'cmd': 'status'}, timeout=2):
        return 0                            # already on
    if not Gtk.init_check()[0]:
        print('sparky-radio: no display to draw on', file=sys.stderr)
        return 1
    App().run()
    return 0


if __name__ == '__main__':
    sys.exit(main())
