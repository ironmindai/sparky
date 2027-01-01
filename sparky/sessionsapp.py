"""The sessions viewer's process: the window, the socket and the hand pointer.

    /usr/bin/python3 -m sparky.sessionsapp [--no-hands]      (started by `sparky sessions`; system Python: GTK)

The window is like the radio's (XWayland, above other windows, never takes the keyboard focus) and fills the
screen below the top bar. While it is up it holds the viewer's camera claim, so the radio hides and leaves the
camera to it; the virtual keyboard comes before both, and the viewer hides until the keyboard is done. While the
hand mouse is on, the viewer stays up without the camera and is clicked with that.

The hand moves a cursor; holding it on a row or a button presses it (the same dwell engine as the keyboard and
radio, sparky/kbdlayout.py). It works this window only: nothing is ever clicked elsewhere on the desktop.

For tests: SPARKY_SESSIONS_SIM=1 takes fingertips from the socket ({"cmd": "tips", "tips": [[x, y]]}) and never
touches the camera.
"""
import argparse
import json
import os
import signal
import socket
import sys
import time

if os.environ.get('DISPLAY'):
    os.environ['GDK_BACKEND'] = 'x11'

import cairo                                            # noqa: E402
import gi                                               # noqa: E402

gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
from gi.repository import Gdk, Gio, GLib, Gtk           # noqa: E402

from sparky import radio, sessions                      # noqa: E402
from sparky.kbd import MOUSE_CLAIM, VIEWER_CLAIM, camera_claimed, claim_camera     # noqa: E402
from sparky.kbdlayout import Engine, Key                # noqa: E402
from sparky.radioapp import STALE, Tracker              # noqa: E402
from sparky.sessionsview import HEIGHT, View, targets   # noqa: E402

SIM = bool(os.environ.get('SPARKY_SESSIONS_SIM'))
DWELL = 0.9             # seconds on a row or button to press it: a little longer than the radio, as people read here
SETTLE = 1.2            # no presses this soon after appearing: a hand may already be where a row lands
REPEATING = ('up', 'down')
# The radio looks 10 times a second; a pointer wants to move smoother than a button press does.
LOOK = ('--every', '2', '--idle-every', '8')


class App:
    def __init__(self, hands=True):
        cfg = radio.load_config()
        self.cache = {}
        self.viewer = sessions.Viewer(lambda: sessions.load(cache=self.cache))
        self.view = View()
        self.engine = Engine(keys=[Key('none', '', '', 'named', x=-1.0, y=-1.0)], aspect=16 / 9,
                             dwell=DWELL, repeat_after=0.7, grow=0.08)
        self.camera = str(cfg.get('keyboard_camera', 'auto'))
        self.tracker = None if SIM else Tracker(self.seen, self.camera, LOOK)
        self.hands = hands
        self.tips, self.skel, self.frame_tips, self.stamp, self.error = [], [], [], 0.0, None
        self.claim = None
        self.yielded = False            # the keyboard is up
        self.by_mouse = False           # the hand mouse is on: it has the camera, and clicks here itself
        self.locked = False
        self.shown_at = 0.0
        self.drawn = None
        self.revision = 0               # of everything under the cursor
        self.size = (1920, 1048)
        self.window = self.make_window()

    # -- window ----------------------------------------------------------------------------------
    def make_window(self):
        win = Gtk.Window(title='Sessions')
        win.set_decorated(False)
        win.set_accept_focus(False)
        win.set_focus_on_map(False)
        win.set_keep_above(True)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        win.stick()
        visual = win.get_screen().get_rgba_visual()
        if visual:
            win.set_visual(visual)
        win.set_app_paintable(True)
        area = Gtk.DrawingArea()
        area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.SCROLL_MASK)
        area.connect('draw', self.draw)
        area.connect('button-press-event', self.click)
        area.connect('scroll-event', self.wheel)
        win.add(area)
        win.connect('delete-event', lambda *a: self.close() or True)
        self.area = area
        return win

    def geometry(self):
        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        a, g = monitor.get_workarea(), monitor.get_geometry()
        top = max(a.y, g.y + 32)
        margin = 8
        w, h = a.width - 2 * margin, a.y + a.height - top - 2 * margin
        w = min(w, int(h * 2.0))                    # on a very wide screen, not a very wide list
        return a.x + (a.width - w) // 2, top + margin, w, h

    def width(self):
        """The picture's width in the view's units."""
        return self.size[0] * HEIGHT / self.size[1]

    def show(self):
        face_away()
        self.shown_at = time.monotonic()
        x, y, w, h = self.geometry()
        self.size = (w, h)
        self.window.set_size_request(w, h)
        self.window.resize(w, h)
        self.window.move(x, y)
        self.window.show_all()
        self.window.move(x, y)
        self.refresh()

    def draw(self, area, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        fresh = time.monotonic() - self.stamp < STALE
        self.view.draw(cr, self.viewer, area.get_allocated_width(), area.get_allocated_height(),
                       self.frame_tips, self.skel if fresh else [], self.hand_line(),
                       self.revision, area.get_scale_factor())
        return True

    def hand_line(self):
        if self.by_mouse:
            return 'click with the hand mouse'
        if not self.hands:
            return 'hand control off'
        if self.error:
            return 'no camera: ' + self.error[:60]
        if not SIM and not self.stamp:
            return 'warming up the camera'
        if time.monotonic() - self.stamp < STALE and self.tips:
            return 'hand seen: hold still to press'
        return 'point a finger at the camera'

    def click(self, area, event):
        """A mouse works too."""
        if event.type != Gdk.EventType.BUTTON_PRESS:
            return True
        scale = area.get_allocated_height() / HEIGHT
        x, y = event.x / scale, event.y / scale
        for name, (bx, by, bw, bh) in targets(self.viewer, self.width()).items():
            if bx <= x < bx + bw and by <= y < by + bh:
                print(f'sparky-sessions: clicked: {name.split(":")[0]}', file=sys.stderr, flush=True)
                self.press(name)
                break
        return True

    def wheel(self, area, event):
        if event.direction in (Gdk.ScrollDirection.UP, Gdk.ScrollDirection.DOWN):
            self.viewer.scroll('up' if event.direction == Gdk.ScrollDirection.UP else 'down', 0.3)
            self.refresh()
        return True

    # -- doing -----------------------------------------------------------------------------------
    def press(self, name):
        """What a fingertip (or a mouse click) on a target does."""
        if name == 'close':
            return self.close()
        if name in REPEATING:
            self.viewer.scroll(name, 0.6)
            self.viewer.note = ''
        elif name == 'back':
            self.viewer.command('back')
        elif name == 'clear':
            self.viewer.command('clear')
        elif name.startswith('day:'):
            self.viewer.command('date', name[4:])
        elif name.startswith('row:'):
            self.viewer.command('show', name[4:])
        self.refresh()

    def refresh(self):
        """Lay out again and put the targets where the picture now has them."""
        width = self.width()
        self.view.layout(self.viewer, width)
        keys = [Key(name, name, name, 'named', name=name, repeat=name in REPEATING,
                    x=x / width, y=y / HEIGHT, w=w / width, h=h / HEIGHT)
                for name, (x, y, w, h) in targets(self.viewer, width).items()]
        before = {p: p.key for p in self.engine.pointers}
        self.engine.keys, self.engine.aspect = keys, width / HEIGHT
        self.engine.by_id = {k.id: k for k in keys}
        # Whatever has just appeared under a resting hand must not be pressed by it: it has to leave first.
        for p in self.engine.pointers:
            hit = self.engine.hit(p.x, p.y)
            if (hit.id if hit else None) != before[p]:
                p.key, p.armed, p.pressed, p.since = hit.id if hit else None, False, None, time.monotonic()
        self.drawn = None
        self.revision += 1
        self.area.queue_draw()

    def seen(self, msg):
        if 'error' in msg:
            self.error = msg['error']
            print(f'sparky-sessions: {self.error}', file=sys.stderr, flush=True)
            return
        self.error = None
        self.tips = [tuple(p) for p in msg.get('tips', [])]
        self.skel = msg.get('skel', [])
        self.stamp = time.monotonic()

    def tick(self):
        if self.viewer.closed:
            return False
        now = time.monotonic()
        claimed = camera_claimed()              # the keyboard comes first
        if claimed != self.yielded:
            self.yielded = claimed
            if claimed:
                self.let_go()
                self.window.hide()
            else:
                self.show()
        if self.yielded:
            return True
        by_mouse = camera_claimed(MOUSE_CLAIM)
        if by_mouse != self.by_mouse:
            self.by_mouse, self.shown_at, self.error, self.drawn = by_mouse, now, None, None
            self.area.queue_draw()
        if self.hands and not self.locked and not by_mouse:
            if self.tracker:
                self.tracker.start()
        else:
            self.let_go()
        points = self.tips if self.hands and now - self.stamp < STALE else []
        frame, actions = self.engine.update(points, now)
        self.frame_tips = frame['tips']
        if now - self.shown_at > SETTLE:
            for a in actions:
                print(f'sparky-sessions: pressed by hand: {a.value.split(":")[0]}', file=sys.stderr, flush=True)
                self.press(a.value)
                if self.viewer.closed:
                    return False
                break                           # one hand, one press: the screen has changed
        fresh = now - self.stamp < STALE
        key = json.dumps([self.frame_tips, self.skel if fresh else [], self.hand_line()])
        if key != self.drawn:
            self.drawn = key
            self.area.queue_draw()
        return True

    def let_go(self):
        """End the camera process and forget the hand."""
        if self.tracker:
            self.tracker.stop()
        self.engine.pointers.clear()
        self.tips, self.skel, self.frame_tips, self.stamp = [], [], [], 0.0

    # -- the screen lock ---------------------------------------------------------------------------
    def watch_screen(self):
        name, path = 'org.gnome.ScreenSaver', '/org/gnome/ScreenSaver'
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            self.bus.signal_subscribe(None, name, 'ActiveChanged', path, None, Gio.DBusSignalFlags.NONE,
                                      lambda *a: self.screen(a[5].unpack()[0]))
            got = self.bus.call_sync(name, path, name, 'GetActive', None, None, Gio.DBusCallFlags.NONE, 1000, None)
            self.screen(got.unpack()[0])
        except GLib.Error as e:
            print(f'sparky-sessions: cannot follow the screen lock: {e.message}', file=sys.stderr, flush=True)

    def screen(self, locked):
        self.locked = bool(locked)
        self.shown_at = time.monotonic()

    # -- the socket --------------------------------------------------------------------------------
    def listen(self):
        if os.path.exists(sessions.SOCKET):
            os.unlink(sessions.SOCKET)
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(sessions.SOCKET)
        os.chmod(sessions.SOCKET, 0o600)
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
                if msg.get('cmd') == 'tips' and SIM:
                    self.seen(msg)
                    continue
                conn.sendall((json.dumps(self.handle(msg)) + '\n').encode())
                if self.viewer.closed:
                    self.close()
            return not self.viewer.closed
        except (OSError, ValueError, AttributeError):
            conn.close()
            return False

    def handle(self, msg):
        cmd, what = str(msg.get('cmd')), str(msg.get('what') or '')
        if cmd == 'geometry':                           # for tests
            x, y, w, h = self.geometry()
            return {'ok': True, 'box': [x, y, w, h], 'visible': self.window.get_visible(),
                    'camera': bool(self.tracker and self.tracker.proc), 'targets': targets(self.viewer, self.width()),
                    'width': self.width(), 'tips': self.frame_tips}
        if cmd == 'hands':
            if what.lower() not in ('on', 'off'):
                return {'ok': False, 'text': 'use: sparky sessions hands on|off'}
            self.hands, self.error = what.lower() == 'on', None
            if self.tracker:
                self.tracker.failed = 0.0
            if not self.hands:
                self.let_go()
            self.drawn = None
            return {'ok': True, 'text': f'hand control {what.lower()}'}
        ok, why = self.viewer.command(cmd, what)
        if self.viewer.closed:
            return {'ok': True, 'text': 'sessions viewer closed: camera released'}
        self.refresh()
        said = self.viewer.status()
        if not ok:
            said = f'{why}\n{said}'
        if cmd == 'status':
            said += f'\nhand control: {self.hand_line()}'
        if self.yielded:
            said += '\n(hidden while the keyboard is up)'
        return {'ok': ok, 'text': said}

    # -- life --------------------------------------------------------------------------------------
    def run(self):
        self.claim = claim_camera(VIEWER_CLAIM)        # the radio hides and lets go of the camera
        self.listen()
        self.watch_screen()
        self.yielded = camera_claimed()
        if not self.yielded:
            self.show()
        GLib.timeout_add(33, self.tick)
        signal.signal(signal.SIGTERM, lambda *a: GLib.idle_add(self.close))
        Gtk.main()

    def close(self):
        """Camera released, window gone."""
        self.viewer.closed = True
        self.let_go()
        self.window.hide()
        if self.claim:
            self.claim.close()
            self.claim = None
        if os.path.exists(sessions.SOCKET):
            os.unlink(sessions.SOCKET)
        GLib.timeout_add(100, Gtk.main_quit)


def face_away():
    """The orb's full-screen look would cover the viewer: ask it to step aside, as for any window opened."""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1)
            s.connect(sessions.DAEMON_SOCKET)
            s.makefile('r').readline()                      # its status greeting
            s.sendall(b'{"cmd": "face", "mode": "away"}\n')
            time.sleep(0.15)                                # ... and let it get there before the window does
    except OSError:
        pass


def main():
    ap = argparse.ArgumentParser(prog='sparky.sessionsapp')
    ap.add_argument('--no-hands', action='store_true', help='no camera: voice and mouse only')
    args = ap.parse_args()
    if sessions.request({'cmd': 'status'}, timeout=2):
        return 0                            # already up
    if not Gtk.init_check()[0]:
        print('sparky-sessions: no display to draw on', file=sys.stderr)
        return 1
    App(hands=not args.no_hands).run()
    return 0


if __name__ == '__main__':
    sys.exit(main())
