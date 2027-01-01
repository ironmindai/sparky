"""Mutter RemoteDesktop + ScreenCast session.

One short-lived session gives us everything Wayland otherwise forbids a
client: screen frames (via PipeWire), absolute pointer positioning, keyboard
events and clipboard access. Mutter exposes this on the session bus without
a permission prompt. The session, and anything still held down, is released
when the process exits.

All coordinates taken here are logical screen pixels (the space window
geometry and the accessibility tree are reported in).
"""
import os
import time

from gi.repository import GLib

from . import keys
from .dbus import bus, call, call_fd, get_prop

RD = 'org.gnome.Mutter.RemoteDesktop'
RDS = RD + '.Session'
SC = 'org.gnome.Mutter.ScreenCast'
DC = 'org.gnome.Mutter.DisplayConfig'

BUTTONS = {'left': 272, 'right': 273, 'middle': 274, 'back': 275, 'forward': 276}
TEXT_MIMES = ['text/plain;charset=utf-8', 'text/plain', 'UTF8_STRING', 'STRING', 'TEXT']


def connectors():
    """(connector, stream_scale) of the active logical monitors, primary first.

    Absolute pointer positions are given to Mutter in stream pixels, which
    are physical pixels when the layout is logical (fractional scaling)."""
    _, _, logical, props = call(DC, '/org/gnome/Mutter/DisplayConfig', DC, 'GetCurrentState')
    logical_layout = props.get('layout-mode', 1) == 1
    out = []
    for _x, _y, scale, _transform, primary, mons, _props in logical:
        for connector, *_ in mons:
            out.append((not primary, connector, scale if logical_layout else 1.0))
    return [(c, k) for _, c, k in sorted(out)]


class Stream:
    def __init__(self, path, connector, scale, params):
        self.path = path
        self.connector = connector
        self.scale = scale
        self.x, self.y = params.get('position', (0, 0))
        self.w, self.h = params['size']
        self.node = None

    def contains(self, x, y):
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.h


class Session:
    def __init__(self, streams=True, cursor=True):
        self._want_streams = streams
        self._cursor = cursor
        self.streams = []
        self.rd = None
        self._subs = []
        self._held = []

    # -- lifecycle ---------------------------------------------------------
    def __enter__(self):
        self.rd = call(RD, '/org/gnome/Mutter/RemoteDesktop', RD, 'CreateSession')[0]
        if self._want_streams:
            sid = get_prop(RD, self.rd, RDS, 'SessionId')
            opts = GLib.Variant('(a{sv})', ({'remote-desktop-session-id': GLib.Variant('s', sid)},))
            sc = call(SC, '/org/gnome/Mutter/ScreenCast', SC, 'CreateSession', opts)[0]
            for connector, scale in connectors():
                args = GLib.Variant('(sa{sv})', (connector, {
                    'cursor-mode': GLib.Variant('u', 1 if self._cursor else 0)}))
                path = call(SC, sc, SC + '.Session', 'RecordMonitor', args)[0]
                stream = Stream(path, connector, scale, get_prop(SC, path, SC + '.Stream', 'Parameters'))
                self._subs.append(bus().signal_subscribe(
                    SC, SC + '.Stream', 'PipeWireStreamAdded', path, None, 0,
                    lambda *a, s=stream: setattr(s, 'node', a[5].unpack()[0])))
                self.streams.append(stream)
        call(RD, self.rd, RDS, 'Start')
        time.sleep(0.03)  # let the virtual devices appear
        return self

    def __exit__(self, *exc):
        for code in reversed(self._held):
            self._key(code, False)
        for sub in self._subs:
            bus().signal_unsubscribe(sub)
        try:
            call(RD, self.rd, RDS, 'Stop')
        except GLib.Error:
            pass
        return False

    def _pump(self, until, timeout):
        ctx = GLib.MainContext.default()
        deadline = time.monotonic() + timeout
        while not until() and time.monotonic() < deadline:
            if not ctx.iteration(False):
                time.sleep(0.004)
        return until()

    # -- seeing ------------------------------------------------------------
    def stream_at(self, x, y):
        for s in self.streams:
            if s.contains(x, y):
                return s
        return self.streams[0]

    def frame(self, stream=None):
        """Grab one frame as a PIL image at native (physical) resolution."""
        import gi
        gi.require_version('Gst', '1.0')
        from gi.repository import Gst
        from PIL import Image

        stream = stream or self.streams[0]
        if not self._pump(lambda: stream.node is not None, 3):
            raise RuntimeError('ScreenCast stream never produced a PipeWire node')
        Gst.init(None)
        pipe = Gst.parse_launch(
            f'pipewiresrc path={stream.node} num-buffers=1 ! videoconvert ! '
            'video/x-raw,format=RGBx ! fakesink name=sink signal-handoffs=true sync=false')
        got = {}

        def handoff(_sink, buf, pad):
            caps = pad.get_current_caps().get_structure(0)
            got['size'] = (caps.get_value('width'), caps.get_value('height'))
            got['data'] = buf.extract_dup(0, buf.get_size())

        pipe.get_by_name('sink').connect('handoff', handoff)
        pipe.set_state(Gst.State.PLAYING)
        # Mutter only sends a frame when something on screen changes. A static
        # full-screen window (a paused video, say) never does, so if nothing
        # arrives, nudge the pointer a pixel and back to force a redraw.
        msg, deadline = None, time.monotonic() + 5
        while 'data' not in got and msg is None and time.monotonic() < deadline:
            msg = pipe.get_bus().timed_pop_filtered(
                Gst.SECOND * 4 // 10, Gst.MessageType.EOS | Gst.MessageType.ERROR)
            if msg is None and 'data' not in got:
                for dx in (1.0, -1.0):
                    call(RD, self.rd, RDS, 'NotifyPointerMotionRelative',
                         GLib.Variant('(dd)', (dx, 0.0)))
                    time.sleep(0.02)
        pipe.set_state(Gst.State.NULL)
        if 'data' not in got:
            detail = msg.parse_error()[0].message if msg and msg.type == Gst.MessageType.ERROR else 'timeout'
            raise RuntimeError(f'frame capture failed: {detail}')
        return Image.frombytes('RGB', got['size'], got['data'], 'raw', 'RGBX')

    # -- pointer -----------------------------------------------------------
    def move(self, x, y):
        s = self.stream_at(x, y)
        args = GLib.Variant('(sdd)', (s.path, (x - s.x) * s.scale, (y - s.y) * s.scale))
        call(RD, self.rd, RDS, 'NotifyPointerMotionAbsolute', args)

    def nudge(self, dx, dy):
        """Move the pointer by this much, as a real mouse does: an application that has locked the pointer for
        an endless drag (KiCad's pan) sees only this, never an absolute position."""
        call(RD, self.rd, RDS, 'NotifyPointerMotionRelative', GLib.Variant('(dd)', (float(dx), float(dy))))

    def glide(self, x0, y0, x1, y1, steps=16, duration=0.25):
        for i in range(1, steps + 1):
            t = i / steps
            self.move(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
            time.sleep(duration / steps)

    def button(self, name, down):
        call(RD, self.rd, RDS, 'NotifyPointerButton',
             GLib.Variant('(ib)', (BUTTONS[name], down)))

    def settle(self, x, y, where=None):
        """Move to (x, y) and confirm the pointer is really there. `where`
        returns the live pointer position; a human nudging the mouse at the
        same moment would otherwise send the click somewhere else."""
        for _ in range(6):
            self.move(x, y)
            time.sleep(0.04)
            if where is None:
                return True
            px, py = where()
            if abs(px - x) <= 2 and abs(py - y) <= 2:
                return True
        return False

    def click(self, x, y, button='left', count=1, mods=(), where=None):
        if not self.settle(x, y, where):
            raise RuntimeError('pointer would not stay put (is someone moving the mouse?)')
        for code in mods:
            self._key(code, True)
        for i in range(count):
            self.button(button, True)
            time.sleep(0.03)
            self.button(button, False)
            if i + 1 < count:
                time.sleep(0.06)
        for code in reversed(mods):
            self._key(code, False)
        time.sleep(0.03)

    def drag(self, x0, y0, x1, y1, button='left', where=None):
        if not self.settle(x0, y0, where):
            raise RuntimeError('pointer would not stay put (is someone moving the mouse?)')
        time.sleep(0.05)
        self.button(button, True)
        time.sleep(0.12)
        self.glide(x0, y0, x1, y1)
        time.sleep(0.12)
        self.button(button, False)
        time.sleep(0.03)

    def stroke(self, points, button='left', delay=0.004, where=None):
        """Press at the first point, pass through every other point, release:
        one continuous freehand stroke."""
        x0, y0 = points[0]
        if not self.settle(x0, y0, where):
            raise RuntimeError('pointer would not stay put (is someone moving the mouse?)')
        time.sleep(0.04)
        self.button(button, True)
        time.sleep(0.03)
        for x, y in points[1:]:
            self.move(x, y)
            time.sleep(delay)
        time.sleep(0.03)
        self.button(button, False)
        time.sleep(0.03)

    def scroll(self, dx=0, dy=0):
        """Scroll by wheel notches. Positive dy scrolls down, positive dx right."""
        for axis, steps in ((0, dy), (1, dx)):
            for _ in range(abs(int(steps))):
                call(RD, self.rd, RDS, 'NotifyPointerAxisDiscrete',
                     GLib.Variant('(ui)', (axis, 1 if steps > 0 else -1)))
                time.sleep(0.015)

    # -- keyboard ----------------------------------------------------------
    def _key(self, code, down):
        call(RD, self.rd, RDS, 'NotifyKeyboardKeycode', GLib.Variant('(ub)', (code, down)))
        if down:
            self._held.append(code)
        elif code in self._held:
            self._held.remove(code)

    def combo(self, mods, code, hold=0.02):
        for m in mods:
            self._key(m, True)
            time.sleep(0.01)
        self._key(code, True)
        time.sleep(hold)
        self._key(code, False)
        for m in reversed(mods):
            self._key(m, False)
        time.sleep(0.02)

    def type_keys(self, text, delay=0.006):
        """Type text as raw US-layout keycodes. Caller ensures the layout is US."""
        for ch in text:
            code, shift = keys.CHARS[ch]
            if shift:
                self._key(keys.LSHIFT, True)
            self._key(code, True)
            self._key(code, False)
            if shift:
                self._key(keys.LSHIFT, False)
            time.sleep(delay)

    # -- clipboard ---------------------------------------------------------
    def read_clipboard(self, mime=TEXT_MIMES[0]):
        owner = {}
        sub = bus().signal_subscribe(
            RD, RDS, 'SelectionOwnerChanged', self.rd, None, 0,
            lambda *a: owner.update(a[5].unpack()[0]))
        call(RD, self.rd, RDS, 'EnableClipboard', GLib.Variant('(a{sv})', ({},)))
        self._pump(lambda: bool(owner), 0.4)
        bus().signal_unsubscribe(sub)
        mimes = owner.get('mime-types', [])
        if isinstance(mimes, tuple):  # arrives wrapped as (as,)
            mimes = mimes[0]
        if mimes and mime not in mimes:
            mime = next((m for m in TEXT_MIMES if m in mimes), None)
            if mime is None:
                return None
        try:
            fd = call_fd(RD, self.rd, RDS, 'SelectionRead', GLib.Variant('(s)', (mime,)))
        except GLib.Error:
            return None
        with os.fdopen(fd, 'rb') as f:
            return f.read().decode('utf-8', 'replace')

    def paste(self, text, mods, code):
        """Own the clipboard with `text`, press the paste combo, serve the read."""
        data = text.encode()
        served = []

        def on_transfer(*a):
            _mime, serial = a[5].unpack()
            fd = call_fd(RD, self.rd, RDS, 'SelectionWrite', GLib.Variant('(u)', (serial,)))
            with os.fdopen(fd, 'wb') as f:
                f.write(data)
            call(RD, self.rd, RDS, 'SelectionWriteDone', GLib.Variant('(ub)', (serial, True)))
            served.append(serial)

        sub = bus().signal_subscribe(RD, RDS, 'SelectionTransfer', self.rd, None, 0, on_transfer)
        opts = GLib.Variant('(a{sv})', ({'mime-types': GLib.Variant('as', TEXT_MIMES)},))
        call(RD, self.rd, RDS, 'EnableClipboard', opts)
        time.sleep(0.05)
        self.combo(mods, code)
        ok = self._pump(lambda: bool(served), 2.0)
        self._pump(lambda: False, 0.25)  # serve any follow-up requests
        bus().signal_unsubscribe(sub)
        return ok
