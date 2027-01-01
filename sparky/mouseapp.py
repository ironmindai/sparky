"""The hand mouse's process: the socket, the hand tracker, the ring round the pointer and the desktop.

    /usr/bin/python3 -m sparky.mouseapp          (started by `sparky mouse`; system Python: GTK and D-Bus)

What a zoom and a fist do in the window under the pointer is set by its profile (sparky/mouseprofiles.py).

The pointer is moved and clicked through the same Mutter RemoteDesktop session `desk` uses (desk/mutter.py);
windows are found, moved and switched through the Desk Bridge shell extension (desk/shell.py). The ring and the
"close" button are small XWayland windows of our own, above everything; clicks pass through the ring.

One or the other, never both: starting closes the on-screen keyboard, and a keyboard that comes up closes this
(for good: it does not come back). While this runs it holds the mouse's camera claim, so the radio and the
sessions viewer let go of the camera but stay on screen, where this pointer can click them.

For tests: SPARKY_MOUSE_SIM=1 takes hands from the socket ({"cmd": "hands", "hands": [...]}) and never touches
the camera; SPARKY_MOUSE_DRY=1 only logs what it would do to the desktop.
"""
import json
import math
import os
import signal
import socket
import sys
import time
import traceback

if os.environ.get('DISPLAY'):
    os.environ['GDK_BACKEND'] = 'x11'

import cairo                                            # noqa: E402
import gi                                               # noqa: E402

gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
from gi.repository import Gdk, Gio, GLib, Gtk           # noqa: E402

from desk import keys, shell                            # noqa: E402
from desk.mutter import Session                         # noqa: E402
from sparky import mouse, mouseprofiles, radio          # noqa: E402
from sparky.kbd import MOUSE_CLAIM, SOCKET as KBD_SOCKET, camera_claimed, claim_camera   # noqa: E402
from sparky.radioapp import Tracker                     # noqa: E402
from sparky.sessionsapp import face_away                # noqa: E402

SIM = bool(os.environ.get('SPARKY_MOUSE_SIM'))
DRY = bool(os.environ.get('SPARKY_MOUSE_DRY'))
STALE = 0.2             # a hand older than this is gone
RING = 140              # the ring's window, pixels square
CHIP = (270, 64)        # the "close" button, bottom right
IDLE = 600              # seconds with no hand before it closes itself (mouse_idle_seconds; 0: never)
TOP_BAR = 32
MOVABLE = ('normal', 'dialog', 'modal_dialog', 'utility')
EDGE = 12               # pixels a held drag keeps inside its window
LOOK = 0.03             # seconds for the compositor to move the pointer before it is read back
HOVER = 0.1             # seconds the pointer rests before a button goes down: the application must see where


def window_under(windows, x, y):
    """The top-most window under (x, y), or None for the bare desktop. `windows` is top-most first."""
    for w in windows:
        f = w['frame']
        if w['visible'] and not w['minimized'] and f['x'] <= x < f['x'] + f['w'] and f['y'] <= y < f['y'] + f['h']:
            return None if w['type'] == 'desktop' else w
    return None


def window_at(windows, x, y):
    """The window under (x, y) if it can be grabbed and moved, else None."""
    w = window_under(windows, x, y)
    return w if w and w['type'] in MOVABLE and not w['fullscreen'] else None


class Hold:
    """A fist inside an application: the button (and modifiers) that follow the hand.

    Nothing is pressed until the fist moves. `release` lets go of exactly what was pressed, may be called at any
    time and any number of times, and carries on if one of the releases fails."""

    def __init__(self, session, profile, pointed, start, bounds):
        self.session, self.profile = session, profile
        self.pointed, self.start, self.bounds = pointed, start, bounds
        self.since = time.monotonic()
        self.first = None               # the fist's travel when the button went down
        self.to = start                 # where the drag has got to
        self.button, self.keys = None, []

    def at(self, dx, dy):
        x0, y0, x1, y1 = self.bounds
        return min(x1, max(x0, self.start[0] + dx)), min(y1, max(y0, self.start[1] + dy))

    def drag(self, dx, dy):
        if self.first is None:
            time.sleep(max(0.0, HOVER - (time.monotonic() - self.since)))
            self.first = dx, dy
            for name in self.profile.hold:
                code = keys.MODIFIERS[name]
                self.keys.append(code)              # noted first: a press that half happened is released too
                self.session._key(code, True)
            self.button = self.profile.drag
            self.session.button(self.button, True)
            time.sleep(0.02)
        # by relative motion: KiCad locks the pointer while panning and takes no notice of absolute positions
        was, self.to = self.to, self.at(dx - self.first[0], dy - self.first[1])
        if self.to != was:
            self.session.nudge(self.to[0] - was[0], self.to[1] - was[1])

    def release(self):
        button, self.button = self.button, None
        held, self.keys = self.keys, []
        try:
            if button:
                self.session.button(button, False)
        finally:
            for code in reversed(held):
                self.session._key(code, False)


def next_window(windows, workspace, step):
    """The window to switch to: the others of this workspace in the order they were opened, so that swiping on
    and on goes round all of them and swiping back returns."""
    ring = sorted((w for w in windows if w['type'] == 'normal' and not w['skip_taskbar']
                   and (w['workspace'] == workspace or w['all_workspaces'])), key=lambda w: int(w['id']))
    if not ring:
        return None
    current = next((w for w in windows if w in ring), None)          # the top-most of them
    focused = next((w for w in ring if w['focus']), current)
    return ring[(ring.index(focused) + step) % len(ring)]


def resized(win_id, was, patience=0.5):
    """The window's frame once it has changed size: the application answers an unmaximise in its own time."""
    give_up = time.monotonic() + patience
    while True:
        f = next((w['frame'] for w in shell.windows() if w['id'] == win_id), was)
        if (f['w'], f['h']) != (was['w'], was['h']) or time.monotonic() > give_up:
            return f
        time.sleep(0.02)


def half(area, side):
    x, y, w, h = area
    return (x if side == 'left' else x + w // 2), y, w // 2, h


class Desktop:
    """Everything done to the desktop, in one place."""

    profiles = mouseprofiles.BUILT_IN
    win = hold = origin = session = None
    warped = False                  # the last zoom may have left the pointer held

    def __init__(self, area, profiles=mouseprofiles.BUILT_IN):
        self.area = area                # the work area: where a thrown window goes
        self.profiles = profiles
        self.win = None                 # the window in the fist, to be moved
        self.hold = None                # ... or the drag inside an application
        self.origin = None
        self.session = None
        if not DRY:
            self.session = Session(streams=True, cursor=False).__enter__()

    def release(self):
        """Let go of the fist's window or button, wherever things stand."""
        hold, self.hold, self.win = self.hold, None, None
        if hold and self.session:
            hold.release()

    def close(self):
        if self.session:
            try:
                self.release()
                self.settle()
            except (GLib.Error, shell.Unavailable, shell.ShellError) as e:  # ending the session below lets go too
                print(f'sparky-mouse: {e}', file=sys.stderr, flush=True)
            finally:
                session, self.session = self.session, None
                session.__exit__(None, None, None)

    def do(self, a):
        """Carry out one action; the text, if any, is shown by the button for a moment."""
        if DRY:
            print(f'sparky-mouse: {a.kind} {a.value} {a.x:.0f} {a.y:.0f}', file=sys.stderr, flush=True)
            return None
        return getattr(self, 'do_' + a.kind)(a)

    def goto(self, x, y):
        """Put the pointer at (x, y).

        KiCad recentres a zoom by warping the pointer. XWayland emulates that by locking the pointer, and for
        an absolute pointer like ours the lock stays: every move is ignored. One large relative move, off the
        drawing, ends it. Checked only after such a zoom."""
        self.session.move(x, y)
        if not self.warped:
            return
        time.sleep(LOOK)
        px, py = shell.pointer()
        if abs(px - x) <= 2 and abs(py - y) <= 2:
            return                          # free, or asked for where it already is: look again next time
        _, _, width, height = self.area
        self.session.nudge(-width, -height)
        time.sleep(LOOK)
        self.session.move(x, y)
        self.warped = False

    def settle(self):
        """Once zooming is over, make sure the pointer is not left held (by a step aside and back)."""
        if not (self.warped and self.session):
            return
        x, y = shell.pointer()
        side = x - 4 if x > self.area[0] + 4 else x + 4
        self.goto(side, y)
        self.session.move(x, y)
        self.warped = False

    def do_move(self, a):
        self.goto(a.x, a.y)

    def do_click(self, a):
        button = 'right' if a.value == 'right' else 'left'
        self.goto(a.x, a.y)
        time.sleep(0.02)
        try:
            self.session.button(button, True)
            time.sleep(0.03)
        finally:
            self.session.button(button, False)

    def do_scroll(self, a):
        self.session.scroll(a.x, a.y)

    def profile_under_pointer(self):
        """The profile of the window a turn of the wheel would reach."""
        try:
            return mouseprofiles.pick(self.profiles, window_under(shell.windows(), *shell.pointer()))
        except (shell.Unavailable, shell.ShellError):
            return mouseprofiles.DEFAULT

    def do_zoom(self, a):
        profile = self.profile_under_pointer()
        self.warped = self.warped or profile.warps
        held = [keys.MODIFIERS[m] for m in profile.zoom]
        try:
            for code in held:
                self.session._key(code, True)
            if held:
                time.sleep(0.01)
            self.session.scroll(0, -1 if a.value == 'in' else 1)
            if held:
                time.sleep(0.01)
        finally:
            for code in reversed(held):
                self.session._key(code, False)

    def do_grab(self, a):
        self.release()
        self.origin = None
        windows = shell.windows()
        w = window_under(windows, a.x, a.y)
        profile = mouseprofiles.pick(self.profiles, w)
        if w and profile.drag != 'window' and w['type'] == 'normal' and a.y >= w['frame']['y'] + profile.title_bar:
            return self.take(profile, w, (a.x, a.y))
        self.win = window_at(windows, a.x, a.y)
        return f"grabbed {self.win['title'][:28] or 'a window'}" if self.win else 'nothing to grab there'

    def take(self, profile, w, pointed):
        """A fist inside an application that the profile says to drag in: get ready, press nothing yet."""
        f = w['frame']
        shell.activate(w['id'])             # modifiers go to the focused window
        x, y, width, height = self.area
        bounds = (max(x, f['x']) + EDGE, max(y, f['y'] + profile.title_bar),
                  min(x + width, f['x'] + f['w']) - EDGE, min(y + height, f['y'] + f['h']) - EDGE)
        if profile.press_at:
            left = profile.panel_left if profile.panel_left < f['w'] else 0
            start = f['x'] + left + profile.press_at[0] * (f['w'] - left), f['y'] + profile.press_at[1] * f['h']
        else:
            start = pointed
        self.hold = Hold(self.session, profile, pointed, start, bounds)
        self.hold.start = self.hold.to = self.hold.at(0, 0)
        self.goto(*self.hold.start)
        return f"{profile.verb}: {w['title'][:28]}"

    def do_drag(self, a):
        if self.hold:
            self.hold.drag(a.x, a.y)
            return None
        if not self.win:
            return None
        if self.origin is None:         # the first movement: only now is the window touched
            shell.activate(self.win['id'])
            f = self.win['frame']
            if self.win['maximized']:
                px, py = shell.pointer()
                share = (px - f['x']) / max(1, f['w'])          # keep the same part of it under the pointer
                shell.set_state(self.win['id'], 'unmaximize')
                g = resized(self.win['id'], f)
                self.origin = px - share * g['w'], py - min(py - f['y'], 30)
            else:
                self.origin = f['x'], f['y']
        shell.move_resize(self.win['id'], self.origin[0] + a.x, self.origin[1] + a.y)

    def do_drop(self, a):
        hold, self.hold = self.hold, None
        if hold:
            hold.release()
            self.goto(*hold.pointed)                # back where the hand pointed
            return None
        win, self.win, moved = self.win, None, self.origin is not None
        if not win or not moved or not a.value:
            return None
        if a.value in ('left', 'right'):
            shell.move_resize(win['id'], *half(self.area, a.value))
        else:
            shell.set_state(win['id'], 'maximize' if a.value == 'up' else 'minimize')
        return {'left': 'left half', 'right': 'right half', 'up': 'maximised', 'down': 'minimised'}[a.value]

    def do_swipe(self, a):
        target = next_window(shell.windows(), shell.info()['workspace'], 1 if a.value == 'next' else -1)
        if not target:
            return 'no window to switch to'
        shell.activate(target['id'])
        return target['title'][:32]


def overlay_window(title, w, h, through):
    """A window of ours above everything, never focused. With `through`, clicks fall to what is underneath."""
    win = Gtk.Window(type=Gtk.WindowType.POPUP, title=title)
    visual = win.get_screen().get_rgba_visual()
    if visual:
        win.set_visual(visual)
    win.set_app_paintable(True)
    win.set_size_request(w, h)
    area = Gtk.DrawingArea()
    win.add(area)
    if through:                                     # an empty input shape: clicks go through
        win.realize()
        win.input_shape_combine_region(cairo.Region())
    return win, area


def clear(cr):
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.set_source_rgba(0, 0, 0, 0)
    cr.paint()
    cr.set_operator(cairo.OPERATOR_OVER)


AMBER, GREEN, DARK, WHITE = (1.0, 0.71, 0.28), (0.41, 0.91, 0.65), (0.055, 0.063, 0.09), (1.0, 0.98, 0.94)
BLUE = (0.36, 0.72, 1.0)        # a right click
LABELS = {'two': 'scroll', 'fist': 'grab', 'open': 'swipe', 'zoom': 'zoom', 'palms': 'hold to close'}


def label(view):
    """The word under the pointer: a fist says what it is doing in this application."""
    if view['mode'] == 'point' and view.get('right'):
        return 'right click'
    return view.get('verb') if view['mode'] == 'fist' and view.get('verb') else LABELS.get(view['mode'])


def draw_ring(cr, view):
    """Round the pointer: a thin ring (dim while a click is not armed), the dwell filling it, the mode below."""
    c, r = RING / 2, 26
    right = view['mode'] == 'point' and view.get('right')
    colour = BLUE if right else GREEN if view['mode'] in ('fist', 'zoom', 'two') else AMBER
    alpha = 0.95 if view['armed'] or view['mode'] != 'point' else 0.45
    for width, rgb, a in ((6, DARK, 0.55 * alpha), (2.5, colour, alpha)):
        cr.set_line_width(width)
        cr.set_source_rgba(*rgb, a)
        cr.arc(c, c, r, 0, 2 * math.pi)
        cr.stroke()
    if right:                                       # a second, broken ring: told apart without the colour too
        cr.set_dash([9, 7])
        for width, rgb in ((7, DARK), (3.5, BLUE)):
            cr.set_line_width(width)
            cr.set_source_rgba(*rgb, alpha)
            cr.arc(c, c, r + 11, 0, 2 * math.pi)
            cr.stroke()
        cr.set_dash([])
    if view['p'] > 0:
        cr.set_line_width(7)
        cr.set_source_rgba(*(AMBER if view['mode'] == 'palms' else BLUE if right else GREEN), 1)
        cr.arc(c, c, r, -math.pi / 2, -math.pi / 2 + view['p'] * 2 * math.pi)
        cr.stroke()
    text = label(view)
    if text:
        cr.select_font_face('Sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(15)
        e = cr.text_extents(text)
        x, y = c - e.width / 2, c + r + (32 if right else 24)
        cr.set_source_rgba(*DARK, 0.85)
        cr.rectangle(x - 7, y - 15, e.width + 14, 21)
        cr.fill()
        cr.set_source_rgba(*WHITE, 1)
        cr.move_to(x, y)
        cr.show_text(text)


def draw_chip(cr, status):
    w, h = CHIP
    cr.new_sub_path()
    for x, y, a in ((w - 14, 14, -0.5), (w - 14, h - 14, 0), (14, h - 14, 0.5), (14, 14, 1)):
        cr.arc(x, y, 13, a * math.pi, (a + 0.5) * math.pi)
    cr.close_path()
    cr.set_source_rgba(*DARK, 0.94)
    cr.fill_preserve()
    cr.set_source_rgba(*AMBER, 0.9)
    cr.set_line_width(2)
    cr.stroke()
    cr.select_font_face('Sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_source_rgba(*WHITE, 1)
    cr.set_font_size(18)
    cr.move_to(42, 28)
    cr.show_text('Close hand mouse')
    for a, b in (((18, 16), (30, 28)), ((30, 16), (18, 28))):       # a cross, drawn: not every font has one
        cr.move_to(*a)
        cr.line_to(*b)
    cr.set_line_width(2.5)
    cr.stroke()
    cr.set_font_size(12)
    cr.set_source_rgba(*WHITE, 0.65)
    cr.move_to(18, 49)
    cr.show_text(status[:40])


class App:
    def __init__(self):
        cfg = radio.load_config()
        self.area = self.work_area()
        self.screen = self.monitor()
        gestures = cfg.get('mouse_gestures', mouse.GESTURES)
        self.engine = mouse.Engine(self.screen, dwell=max(0.4, float(cfg.get('mouse_dwell', 0.9))),
                                   gestures=gestures, natural=bool(cfg.get('mouse_scroll_natural', True)))
        self.idle = float(cfg.get('mouse_idle_seconds', IDLE))
        self.profiles = mouseprofiles.load(cfg)
        self.tracker = None if SIM else Tracker(self.seen, str(cfg.get('keyboard_camera', 'auto')),
                                                module='sparky.mousetrack')
        self.hands, self.aspect, self.stamp, self.error = [], 4 / 3, 0.0, None
        self.view = self.engine.view(0)
        self.note, self.noted = '', 0.0
        self.active = time.monotonic()
        self.locked = False
        self.closed = False
        self.desktop = None
        self.claim = None
        self.drawn = self.chip_drawn = None
        self.ring, ring_area = overlay_window('Hand mouse pointer', RING, RING, through=True)
        ring_area.connect('draw', lambda a, cr: (clear(cr), draw_ring(cr, self.view), True)[-1])
        self.ring_area = ring_area
        self.chip, chip_area = overlay_window('Hand mouse', *CHIP, through=False)
        chip_area.connect('draw', lambda a, cr: (clear(cr), draw_chip(cr, self.status()), True)[-1])
        chip_area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        chip_area.connect('button-press-event', lambda *a: self.close() or True)     # a real mouse works too
        self.chip_area = chip_area
        x, y, w, h = self.screen
        self.chip_box = (x + w - CHIP[0] - 16, y + h - CHIP[1] - 16, *CHIP)

    @staticmethod
    def primary():
        display = Gdk.Display.get_default()
        return display.get_primary_monitor() or display.get_monitor(0)

    def monitor(self):
        g = self.primary().get_geometry()
        return g.x, g.y, g.width, g.height

    def work_area(self):
        a, g = self.primary().get_workarea(), self.primary().get_geometry()
        top = max(a.y, g.y + TOP_BAR)
        return a.x, top, a.width, a.y + a.height - top

    # -- what is shown -------------------------------------------------------------------------
    def status(self):
        if self.error:
            return 'no camera: ' + self.error
        if time.monotonic() - self.noted < 2.5:
            return self.note
        if not SIM and not self.stamp:
            return 'warming up the camera'
        if not self.view['hands']:
            return 'raise your index finger'
        if self.view['mode'] == 'point':
            return 'hold still to right click' if self.view.get('right') else 'hold still to click'
        return label(self.view) or 'index finger up to point'

    def say(self, text):
        self.note, self.noted = text, time.monotonic()

    def seen(self, msg):
        if 'error' in msg:
            self.error = msg['error']
            print(f'sparky-mouse: {self.error}', file=sys.stderr, flush=True)
            return
        self.error = None
        self.hands = msg.get('hands', [])
        self.aspect = msg.get('aspect', 4 / 3)
        self.stamp = time.monotonic()

    # -- the beat ------------------------------------------------------------------------------
    def in_chip(self, x, y):
        cx, cy, w, h = self.chip_box
        return cx <= x < cx + w and cy <= y < cy + h

    def act(self, a):
        if a.kind == 'close' or a.kind == 'click' and self.in_chip(a.x, a.y):
            print(f'sparky-mouse: closed by hand ({a.kind})', file=sys.stderr, flush=True)
            self.close()
            return
        try:
            text = self.desktop.do(a)
        except shell.Unavailable:
            text = 'windows: desk extension not loaded'
        except shell.ShellError as e:
            text = str(e)
        except GLib.Error as e:             # the desktop session is gone (stopped from the top bar)
            print(f'sparky-mouse: {e.message}', file=sys.stderr, flush=True)
            self.close()
            return
        if text:
            self.say(text)

    def tick(self):
        """One beat. A surprise ends the mouse: a timer that died of it could leave a button held."""
        try:
            return self.beat()
        except Exception:
            traceback.print_exc()
            self.close()
            return False

    def beat(self):
        if self.closed:
            return False
        now = time.monotonic()
        if camera_claimed():                # a keyboard: one or the other, never both
            print('sparky-mouse: the keyboard is up: closing', file=sys.stderr, flush=True)
            self.close()
            return False
        if self.locked:                     # nothing is moved or clicked on a locked screen
            return True
        if self.tracker:
            self.tracker.start()
        hands = self.hands if now - self.stamp < STALE else []
        self.view, actions = self.engine.update(hands, now, self.aspect)
        if hands:
            self.active = now
        for a in actions:
            self.act(a)
            if self.closed:
                return False
        if self.desktop and self.desktop.warped and self.view['mode'] != 'zoom':
            try:
                self.desktop.settle()
            except (shell.Unavailable, shell.ShellError):
                self.desktop.warped = False
        hold = self.desktop and self.desktop.hold
        self.view['verb'] = hold.profile.verb if hold else ''
        if self.idle and now - self.active > self.idle:
            print('sparky-mouse: no hand for a long time: closing', file=sys.stderr, flush=True)
            self.close()
            return False
        self.paint()
        return True

    def paint(self):
        view = self.view
        if view['hands']:
            self.ring.move(view['x'] - RING // 2, view['y'] - RING // 2)
            if not self.ring.get_visible():
                self.ring.show_all()
            key = (view['mode'], view['p'], view['armed'], view['right'])
            if key != self.drawn:
                self.drawn = key
                self.ring_area.queue_draw()
        elif self.ring.get_visible():
            self.ring.hide()
        status = self.status()
        if status != self.chip_drawn:
            self.chip_drawn = status
            self.chip_area.queue_draw()

    def show_chip(self):
        self.chip.move(*self.chip_box[:2])
        self.chip.show_all()

    def screen_locked(self, locked):
        self.locked = bool(locked)
        self.engine.reset()
        self.hands, self.stamp, self.active = [], 0.0, time.monotonic()
        if self.locked:
            if self.desktop:
                self.desktop.release()
            if self.tracker:
                self.tracker.stop()
            self.ring.hide()
            self.chip.hide()
        else:
            self.show_chip()

    def watch_screen(self):
        name, path = 'org.gnome.ScreenSaver', '/org/gnome/ScreenSaver'
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            self.bus.signal_subscribe(None, name, 'ActiveChanged', path, None, Gio.DBusSignalFlags.NONE,
                                      lambda *a: self.screen_locked(a[5].unpack()[0]))
            got = self.bus.call_sync(name, path, name, 'GetActive', None, None, Gio.DBusCallFlags.NONE, 1000, None)
            if got.unpack()[0]:
                self.screen_locked(True)
        except GLib.Error as e:
            print(f'sparky-mouse: cannot follow the screen lock: {e.message}', file=sys.stderr, flush=True)

    # -- the socket ----------------------------------------------------------------------------
    def listen(self):
        if os.path.exists(mouse.SOCKET):
            os.unlink(mouse.SOCKET)
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(mouse.SOCKET)
        os.chmod(mouse.SOCKET, 0o600)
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
                cmd = msg.get('cmd')
                if cmd == 'hands' and SIM:
                    self.seen(msg)
                    continue
                conn.sendall((json.dumps(self.handle(cmd)) + '\n').encode())
                if cmd == 'close':
                    self.close()
            return True
        except (OSError, ValueError, AttributeError):
            conn.close()
            return False

    def handle(self, cmd):
        if cmd == 'close':
            return {'ok': True, 'text': 'hand mouse closed: camera released'}
        if cmd == 'geometry':           # for tests
            return {'ok': True, 'screen': list(self.screen), 'chip': list(self.chip_box), 'view': self.view,
                    'camera': bool(self.tracker and self.tracker.proc), 'locked': self.locked}
        if cmd == 'open':
            return {'ok': True, 'text': 'the hand mouse is on: index finger moves the pointer, hold still to click '
                                        '(thumb out for a right click). '
                                        'Say one short line and end your turn; do not wait for it or check on it.'}
        if cmd == 'status':
            return {'ok': True, 'text': f'the hand mouse is on: {self.status()}'}
        return {'ok': False, 'text': f'unknown mouse command {cmd!r}'}

    # -- life ----------------------------------------------------------------------------------
    def run(self):
        close_keyboard()
        self.claim = claim_camera(MOUSE_CLAIM)          # the radio and the viewer let go of the camera
        self.desktop = Desktop(self.area, self.profiles)
        self.listen()
        face_away()
        self.show_chip()
        self.watch_screen()
        GLib.timeout_add(16, self.tick)
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            GLib.unix_signal_add(GLib.PRIORITY_HIGH, s, lambda *a: self.close())
        Gtk.main()

    def close(self):
        """Camera released, overlays gone, desktop session ended (which lets go of anything it held)."""
        if self.closed:
            return
        self.closed = True
        if self.tracker:
            self.tracker.stop()
        self.ring.hide()
        self.chip.hide()
        if self.desktop:
            self.desktop.close()
        if self.claim:
            self.claim.close()
            self.claim = None
        if os.path.exists(mouse.SOCKET):
            os.unlink(mouse.SOCKET)
        GLib.timeout_add(100, Gtk.main_quit)


def send(path, msg, timeout=2):
    """One line to another process's socket; its first line back, or None."""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(timeout)
            s.connect(path)
            f = s.makefile('r')
            if path == radio.DAEMON_SOCKET:
                f.readline()                    # its status greeting
            s.sendall((json.dumps(msg) + '\n').encode())
            return f.readline()
    except OSError:
        return None


def close_keyboard(patience=4.0):
    """Close the on-screen keyboard, if one is up, and wait until it has gone."""
    if not camera_claimed():
        return
    send(radio.DAEMON_SOCKET, {'cmd': 'keyboard_close'})       # it knows, so no "cancelled" report follows
    give_up = time.monotonic() + patience
    asked = time.monotonic() + 1.0
    while camera_claimed() and time.monotonic() < give_up:
        if time.monotonic() > asked:                            # one started by hand, not by the service
            send(KBD_SOCKET, {'cmd': 'cancel'}, timeout=0.3)
            asked += 1.0
        time.sleep(0.05)


def main():
    if mouse.request({'cmd': 'status'}, timeout=2):
        return 0                            # already on
    if not Gtk.init_check()[0]:
        print('sparky-mouse: no display to draw on', file=sys.stderr)
        return 1
    App().run()
    return 0


if __name__ == '__main__':
    sys.exit(main())
