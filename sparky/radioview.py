"""The set itself, drawn with Cairo: the dashboard radio of a 1950s American cruiser, in the IronMind palette.
Chrome, near-black lacquer, an amber lit dial, two knurled knobs and a row of dark piano keys. Solid: nothing
behind it shows through. The earlier retro colours are kept whole in radioview_retro.py (docs/radio-brandbook.md).

Pure drawing, in the units of sparky/radio.py (1000 x 556), from a snapshot of what the radio is doing. The
parts that never move are painted once per size and reused. tools/radio-render.py draws it to PNG files.
"""
import math
import time

import cairo
import gi

gi.require_version('Pango', '1.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Pango, PangoCairo      # noqa: E402

from sparky.radio import (BANKS, CONTROLS, COUNTRIES, HEIGHT, KNOB_L, KNOB_R, PRESET_BOXES, PRESETS,     # noqa: E402
                          WIDTH)

TAU = math.pi * 2
SERIF, SCRIPT, SANS = 'C059', 'Z003', 'URW Gothic'
AMBER = (232/255, 124/255, 46/255)
CREAM = (1.0, 1.0, 1.0)
WHITE = (1.0, 1.0, 1.0)
INK = (0.055, 0.055, 0.055)
RED = AMBER
DIAL = (232, 84, 536, 294)          # the glass
SONG = (DIAL[0] + 22, DIAL[1] + 186, DIAL[2] - 44, 50)     # the window on the dial that says what is on
SCROLL = 55             # how fast a long title moves, in the set's units a second
HOLD = 2.5              # ... and how long it rests at its start first, every time round
GAP = 90                # between its end and its coming round again
BONES = [(1 + 4 * f + j, 2 + 4 * f + j) for f in range(5) for j in range(3)] + \
        [(0, 1), (0, 5), (5, 9), (9, 13), (13, 17), (0, 17)]

CHROME = [(0.00, '#ffffff'), (0.10, '#c6c6c6'), (0.24, '#f5f5f5'), (0.42, '#929292'), (0.50, '#545454'),
          (0.56, '#ADADAD'), (0.74, '#eeeeee'), (0.88, '#a0a0a0'), (1.00, '#626262')]


def rgb(h):
    return tuple(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))


def linear(x0, y0, x1, y1, stops):
    g = cairo.LinearGradient(x0, y0, x1, y1)
    _stops(g, stops)
    return g


def _stops(g, stops):
    for off, col, *alpha in stops:
        g.add_color_stop_rgba(off, *(rgb(col) if isinstance(col, str) else col), alpha[0] if alpha else 1)


def radial(cx, cy, r0, r1, stops, fx=None, fy=None):
    g = cairo.RadialGradient(cx if fx is None else fx, cy if fy is None else fy, r0, cx, cy, r1)
    _stops(g, stops)
    return g


def rrect(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -TAU / 4, 0)
    cr.arc(x + w - r, y + h - r, r, 0, TAU / 4)
    cr.arc(x + r, y + h - r, r, TAU / 4, TAU / 2)
    cr.arc(x + r, y + r, r, TAU / 2, TAU * 3 / 4)
    cr.close_path()


def fill(cr, source):
    cr.set_source(source) if isinstance(source, cairo.Pattern) else cr.set_source_rgba(*source)
    cr.fill()


def chrome(cr, x, y, w, h, r, stops=CHROME):
    """A chrome moulding: banded reflections and a dark seam round it."""
    rrect(cr, x, y, w, h, r)
    cr.set_source(linear(0, y, 0, y + h, stops))
    cr.fill_preserve()
    cr.set_source_rgba(0.08, 0.07, 0.07, 0.85)
    cr.set_line_width(1.4)
    cr.stroke()
    rrect(cr, x + 1.6, y + 1.6, w - 3.2, h - 3.2, max(1, r - 1.6))
    cr.set_source_rgba(1, 1, 1, 0.55)
    cr.set_line_width(1)
    cr.stroke()


def shadow(cr, x, y, w, h, r, spread=8, strength=0.45, dy=4):
    for i in range(spread, 0, -1):
        rrect(cr, x - i * 0.6, y + dy - i * 0.4, w + i * 1.2, h + i * 1.1, r + i * 0.6)
        cr.set_source_rgba(0, 0, 0, strength / spread)
        cr.fill()


def text(cr, s, x, y, size, color, family=SERIF, weight='', align=0.5, width=None, spacing=0, style=''):
    """`x` is the centre (align 0.5), left (0) or right (1) edge; `y` the vertical centre."""
    layout = PangoCairo.create_layout(cr)
    fd = Pango.FontDescription.from_string(f'{family} {weight} {style}')
    fd.set_absolute_size(size * Pango.SCALE)
    layout.set_font_description(fd)
    if spacing:
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_letter_spacing_new(int(spacing * Pango.SCALE)))
        layout.set_attributes(attrs)
    layout.set_text(s, -1)
    if width:
        layout.set_width(int(width * Pango.SCALE))
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_alignment(Pango.Alignment.CENTER)
    w, h = layout.get_pixel_size()
    if width:
        w = width
    cr.set_source_rgba(*color) if len(color) == 4 else cr.set_source_rgb(*color)
    cr.move_to(x - w * align, y - h / 2)
    PangoCairo.show_layout(cr, layout)


def fit_size(cr, s, size, width, family=SERIF, weight='Bold'):
    layout = PangoCairo.create_layout(cr)
    while size > 10:
        fd = Pango.FontDescription.from_string(f'{family} {weight}')
        fd.set_absolute_size(size * Pango.SCALE)
        layout.set_font_description(fd)
        layout.set_text(s, -1)
        if layout.get_pixel_size()[0] <= width:
            break
        size -= 1
    return size


def flag(cr, country, w, h):
    """The national flag, filling (0, 0, w, h); the caller clips to it."""
    def box(color, x, y, bw, bh):
        cr.rectangle(x, y, bw, bh)
        cr.set_source_rgb(*rgb(color))
        cr.fill()

    def lines(color, width, *paths):
        cr.set_source_rgb(*rgb(color))
        cr.set_line_width(width)
        for first, *rest in paths:
            cr.move_to(*first)
            for point in rest:
                cr.line_to(*point)
            if len(rest) > 1:
                cr.close_path()
        cr.stroke()

    cr.save()
    if country == 'sweden':             # 16 x 10, the cross towards the hoist
        cr.scale(w / 16, h / 10)
        box('#006aa7', 0, 0, 16, 10)
        box('#fecc02', 5, 0, 2, 10)
        box('#fecc02', 0, 4, 16, 2)
    elif country == 'uk':               # 60 x 30, the red saltire off centre within the white one
        cr.scale(w / 60, h / 30)
        box('#012169', 0, 0, 60, 30)
        diagonals = ([(0, 0), (60, 30)], [(60, 0), (0, 30)])
        lines('#ffffff', 6, *diagonals)
        cr.save()
        for corners in (((30, 15), (60, 15), (60, 30)), ((30, 15), (30, 30), (0, 30)),
                        ((30, 15), (0, 15), (0, 0)), ((30, 15), (30, 0), (60, 0))):
            cr.move_to(*corners[0])
            cr.line_to(*corners[1])
            cr.line_to(*corners[2])
            cr.close_path()
        cr.clip()
        lines('#c8102e', 4, *diagonals)
        cr.restore()
        box('#ffffff', 25, 0, 10, 30)
        box('#ffffff', 0, 10, 60, 10)
        box('#c8102e', 27, 0, 6, 30)
        box('#c8102e', 0, 12, 60, 6)
    else:                               # two blue stripes and the Star of David
        box('#ffffff', 0, 0, w, h)
        box('#0038b8', 0, h * 0.09, w, h * 0.15)
        box('#0038b8', 0, h * 0.76, w, h * 0.15)
        cx, cy, r = w / 2, h / 2, h * 0.225
        lines('#0038b8', h * 0.055, *([(cx + r * math.cos(a + i * TAU / 3), cy + r * math.sin(a + i * TAU / 3))
                                       for i in range(3)] for a in (-TAU / 4, TAU / 4)))
    cr.restore()


def marks(n):
    """Where on the dial each station's mark is."""
    x0, x1 = DIAL[0] + 52, DIAL[0] + DIAL[2] - 52
    return [(x0 + x1) / 2] if n == 1 else [x0 + (x1 - x0) * i / (n - 1) for i in range(n)]


class View:
    def __init__(self):
        self.cache = None
        self.cache_key = None
        self.needle = None
        self.needle_to = 0.0
        self.last = time.monotonic()
        self.presses = {}
        self.song, self.song_since = '', 0.0
        self.song_round = 0.0       # seconds one round of a long title takes; 0 while it fits

    def scrolling(self, now):
        return bool(self.song_round) and (now - self.song_since) % self.song_round > HOLD

    def pressed(self, control):
        self.presses[control] = time.monotonic()

    def animating(self, now):
        moving = self.needle is not None and abs(self.needle - self.needle_to) > 0.3
        return moving or any(now - t < 0.4 for t in self.presses.values())

    def flash(self, control, now):
        return max(0.0, 1 - (now - self.presses.get(control, -9)) / 0.35)

    # -- the parts that never change -----------------------------------------------------------
    def body(self, cr):
        # the chrome surround
        chrome(cr, 3, 3, 994, HEIGHT - 8, 58, [(0, '#ffffff'), (0.06, '#c0c0c0'), (0.14, '#f1f1f1'), (0.35, '#868686'),
                                          (0.52, '#dadada'), (0.70, '#747474'), (0.90, '#ececec'), (1, '#4f4f4f')])
        # the lacquered face
        rrect(cr, 15, 13, 970, HEIGHT - 28, 46)
        cr.set_source(linear(0, 13, 0, HEIGHT - 15, [(0, '#2a2a2a'), (0.18, '#1C1C1C'), (0.55, '#161616'), (1, '#0E0E0E')]))
        cr.fill_preserve()
        cr.set_source_rgba(0, 0, 0, 0.8)
        cr.set_line_width(2.5)
        cr.stroke()
        # the shine on the paint
        cr.save()
        rrect(cr, 15, 13, 970, HEIGHT - 28, 46)
        cr.clip()
        cr.move_to(15, 13)
        cr.line_to(985, 13)
        cr.line_to(985, 62)
        cr.curve_to(700, 92, 300, 64, 15, 120)
        cr.close_path()
        fill(cr, linear(0, 13, 0, 110, [(0, (1, 1, 1), 0.10), (1, (1, 1, 1), 0.01)]))
        cr.restore()
        # speaker slats behind the knobs
        for cx in (KNOB_L[0], KNOB_R[0]):
            for i in range(21):
                y = 92 + i * 13.6
                rrect(cr, cx - 90, y, 180, 4.2, 2)
                fill(cr, linear(0, y, 0, y + 4.2, [(0, '#8a8a8a'), (0.5, '#505050'), (1, '#222222')]))
                rrect(cr, cx - 90, y + 4.6, 180, 2, 1)
                fill(cr, (0, 0, 0, 0.45))
        # the two chrome speed lines and the name
        for i, y in enumerate((36, 47)):
            for x0, x1 in ((250, 392), (608, 750)):
                chrome(cr, x0 + i * 14 * (x0 < 500), y, x1 - x0 - i * 14, 5.5, 2.7)
        shade = (0, 0, 0, 0.7)
        text(cr, 'Sparky', 501.5, 44.5, 52, shade, SCRIPT)
        text(cr, 'Sparky', 500, 42, 52, WHITE, SCRIPT)
        text(cr, 'D E   L U X E', 500, 71, 10.5, AMBER, SANS, 'Bold')
        # bezel of the dial
        x, y, w, h = DIAL
        shadow(cr, x - 14, y - 6, w + 28, h + 18, 34, 10, 0.6, 6)
        chrome(cr, x - 13, y - 7, w + 26, h + 20, 34)
        chrome(cr, x - 5, y + 1, w + 10, h + 4, 27, [(0, '#505050'), (0.5, '#cecece'), (1, '#ffffff')])
        # the knobs' seats, captions and the arrows on the targets
        for (cx, cy), caption, left, right in ((KNOB_L, 'VOLUME', '−', '+'), (KNOB_R, 'TUNING', '◀', '▶')):
            cr.new_sub_path()
            cr.arc(cx, cy + 3, 82, 0, TAU)
            fill(cr, radial(cx, cy + 3, 56, 82, [(0, (0, 0, 0), 0.75), (1, (0, 0, 0), 0.0)]))
            chrome(cr, cx - 88, cy + 92, 176, 36, 18)
            text(cr, caption, cx, cy + 110.5, 13.5, INK, SANS, 'Bold', spacing=2)
            text(cr, left, cx - 65, cy + 109.5, 20 if left in '−+' else 14, INK, SANS, 'Bold')
            text(cr, right, cx + 65, cy + 109.5, 20 if right in '−+' else 14, INK, SANS, 'Bold')
        # the tray the piano keys sit in
        shadow(cr, 24, 400, 952, 132, 20, 6, 0.4)
        chrome(cr, 24, 399, 952, 134, 22)
        rrect(cr, 29, 405, 942, 122, 16)
        fill(cr, linear(0, 405, 0, 527, [(0, '#000000'), (1, '#222222')]))
        # little screws
        for x, y in ((40, 382), (960, 382), (236, 390), (764, 390)):
            cr.new_sub_path()
            cr.arc(x, y, 5.2, 0, TAU)
            fill(cr, radial(x, y, 0, 6, [(0, '#ffffff'), (0.6, '#b0b0b0'), (1, '#444444')], x - 2, y - 2))
            cr.set_source_rgba(0.1, 0.08, 0.08, 0.8)
            cr.set_line_width(1.2)
            cr.move_to(x - 3, y + 2)
            cr.line_to(x + 3, y - 2)
            cr.stroke()

    def dial_glass(self, cr, lit, stations):
        x, y, w, h = DIAL
        rrect(cr, x, y + 4, w, h - 2, 24)
        cr.save()
        cr.clip()
        if lit:
            cr.set_source(radial(x + w / 2, y + h * 0.42, 10, w * 0.62,
                                 [(0, '#ffd3a8'), (0.35, '#fbae68'), (0.72, '#E87C2E'), (1, '#7c3c10')]))
        else:
            cr.set_source(radial(x + w / 2, y + h * 0.42, 10, w * 0.62,
                                 [(0, '#a58a74'), (0.5, '#80654f'), (1, '#33251a')]))
        cr.paint()
        # two lamps behind the glass
        if lit:
            for lx in (x + 70, x + w - 70):
                cr.set_source(radial(lx, y + h + 10, 0, 170, [(0, (1, 0.86, 0.70), 0.55), (1, AMBER, 0.0)]))
                cr.paint()
        # the scale
        cr.set_source_rgba(*INK, 0.85)
        x0, x1 = x + 34, x + w - 34
        for i in range(81):
            tx = x0 + (x1 - x0) * i / 80
            long = i % 8 == 0
            cr.set_line_width(1.8 if long else 0.9)
            cr.move_to(tx, y + 80)
            cr.line_to(tx, y + 80 - (15 if long else 9 if i % 4 == 0 else 5))
            cr.stroke()
        cr.set_line_width(1.4)
        cr.move_to(x0, y + 80)
        cr.line_to(x1, y + 80)
        cr.stroke()
        # station marks, on two staggered lines so that the names have room
        shown = stations[:10]
        pos = marks(len(shown))
        room = min(130, (pos[1] - pos[0]) * 1.9 if len(pos) > 1 else 130)
        for i, (mx, s) in enumerate(zip(pos, shown)):
            ly = y + (24 if i % 2 == 0 else 45)
            text(cr, (s.get('short') or s['name']).upper(), mx, ly, 16.5, INK, SERIF, 'Bold', width=room)
            cr.set_source_rgba(*INK, 0.9)
            cr.arc(mx, y + 80, 3.4, 0, TAU)
            cr.fill()
            text(cr, str(i + 1), mx, y + 95, 13.5, (*INK, 0.8), SERIF, 'Bold')
        # a fine line under the scale
        cr.set_source_rgba(*INK, 0.35)
        cr.set_line_width(1)
        cr.move_to(x + 60, y + 108)
        cr.line_to(x + w - 60, y + 108)
        cr.stroke()
        cr.restore()

    def knob(self, cr, cx, cy, angle):
        # knurled chrome skirt
        cr.save()
        cr.translate(cx, cy)
        cr.new_sub_path()
        for i in range(96):
            a = i / 96 * TAU + angle
            r = 72 if i % 2 else 68
            cr.line_to(math.cos(a) * r, math.sin(a) * r)
        cr.close_path()
        cr.set_source(linear(-60, -60, 60, 60, [(0, '#ffffff'), (0.35, '#b0b0b0'), (0.52, '#ececec'),
                                                  (0.72, '#616161'), (1, '#cacaca')]))
        cr.fill_preserve()
        cr.set_source_rgba(0.1, 0.09, 0.09, 0.9)
        cr.set_line_width(1.2)
        cr.stroke()
        cr.arc(0, 0, 58, 0, TAU)
        fill(cr, linear(40, 50, -40, -50, [(0, '#ffffff'), (0.4, '#c8c8c8'), (0.6, '#727272'), (1, '#444444')]))
        # spun face: alternating light and dark sweeps
        cr.arc(0, 0, 51, 0, TAU)
        fill(cr, (0.77, 0.77, 0.77, 1))
        for i in range(120):
            a = i / 120 * TAU
            v = 0.5 + 0.5 * math.cos(2 * (a + 0.9))
            shade = 0.36 + 0.62 * v ** 2
            cr.move_to(0, 0)
            cr.arc(0, 0, 51, a, a + TAU / 110)
            cr.close_path()
            fill(cr, (shade, shade, shade, 1))
        for r in range(12, 50, 4):
            cr.new_sub_path()
            cr.arc(0, 0, r, 0, TAU)
            cr.set_source_rgba(1, 1, 1, 0.16)
            cr.set_line_width(0.8)
            cr.stroke()
        # the dark centre cap and the pointer
        cr.new_sub_path()
        cr.arc(0, 0, 20, 0, TAU)
        fill(cr, radial(0, 0, 0, 22, [(0, '#4a4a4a'), (0.7, '#1C1C1C'), (1, '#0E0E0E')], -7, -8))
        cr.rotate(angle)
        rrect(cr, -3.4, -50, 6.8, 26, 3.4)
        fill(cr, (*RED, 1))
        cr.restore()

    def background(self, cr, w, h, ds, lit, stations):
        key = (w, h, ds, lit, tuple((s['name'], s.get('short')) for s in stations))
        if key != self.cache_key:
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(w * ds), int(h * ds))
            surf.set_device_scale(ds, ds)
            c = cairo.Context(surf)
            c.scale(w / WIDTH, h / HEIGHT)
            self.body(c)
            self.dial_glass(c, lit, stations)
            self.cache, self.cache_key = surf, key
        cr.set_source_surface(self.cache, 0, 0)
        cr.paint()

    # -- the parts that move -------------------------------------------------------------------
    def draw(self, cr, w, h, snap, ds=1):
        now = time.monotonic()
        dt, self.last = min(0.1, now - self.last), now
        stations, index, playing = snap['stations'], snap['index'], snap['playing']
        station = stations[index]
        hover = {}
        for tip in snap.get('tips', []):
            if tip.get('key'):
                hover[tip['key']] = max(hover.get(tip['key'], 0.0), tip['p'] if tip.get('live') else 0.0)
        self.background(cr, w, h, ds, playing, stations)
        cr.save()
        cr.scale(w / WIDTH, h / HEIGHT)
        self.dial(cr, snap, station, index, stations, playing, dt)
        self.knob(cr, *KNOB_L, (snap['volume'] / 100 - 0.5) * TAU * 0.75)
        self.knob(cr, *KNOB_R, (index / max(1, len(stations) - 1) - 0.5) * TAU * 0.75)
        # the volume, as jewels round its knob
        lit = round(snap['volume'] / 10)
        for i in range(11):
            a = TAU / 4 * 3 + (i / 10 - 0.5) * TAU * 0.62
            x, y = KNOB_L[0] + math.cos(a) * 85, KNOB_L[1] + math.sin(a) * 85
            cr.new_sub_path()
            cr.arc(x, y, 4.6, 0, TAU)
            fill(cr, (0.03, 0.03, 0.03, 1))
            cr.new_sub_path()
            cr.arc(x, y, 3.2, 0, TAU)
            fill(cr, (*AMBER, 1) if i <= lit and snap['volume'] > 0 else (0.24, 0.24, 0.24, 1))
        self.keys(cr, snap, stations, index, playing, now)
        self.power(cr, now)
        self.flags(cr, snap.get('country', 'sweden'), now)
        self.glows(cr, hover, now)
        self.hands(cr, snap)
        cr.restore()

    def dial(self, cr, snap, station, index, stations, playing, dt):
        x, y, w, h = DIAL
        pos = marks(min(10, len(stations)))
        self.needle_to = pos[min(index, len(pos) - 1)]
        if self.needle is None:
            self.needle = self.needle_to
        self.needle += (self.needle_to - self.needle) * (1 - math.exp(-dt / 0.12))
        nx = self.needle
        rrect(cr, x, y + 4, w, h - 2, 24)
        cr.save()
        cr.clip()
        rrect(cr, nx - 9, y, 18, 110, 9)
        fill(cr, linear(nx - 9, 0, nx + 9, 0, [(0, RED, 0.0), (0.5, WHITE, 0.45), (1, RED, 0.0)]))
        cr.rectangle(nx - 1.9, y + 3, 5.4, 104)
        fill(cr, (0, 0, 0, 0.45))
        cr.rectangle(nx - 1.8, y + 2, 3.6, 104)
        fill(cr, (*WHITE, 1))
        # what is on
        name = station['name']
        size = fit_size(cr, name, 46, w - 90)
        ink = INK if playing else (0.10, 0.10, 0.10)
        song = snap.get('title') if playing else ''
        ny = y + (138 if song else 160)         # without a song the station has the glass to itself
        text(cr, name, x + w / 2 + 1.2, ny + 1.5, size, (1, 1, 1, 0.30), SERIF, 'Bold')
        text(cr, name, x + w / 2, ny, size, ink, SERIF, 'Bold')
        dial = station.get('dial', '')
        under = '  ·  '.join(v for v in (f'{dial} FM' if dial.replace('.', '').isdigit() else dial,
                                           station.get('kind', '')) if v)
        text(cr, under, x + w / 2, ny + 33, 16, (*ink, 0.85), SERIF, style='Italic', width=w - 80)
        self.song_window(cr, song or '')
        # the lamp and what the set is doing
        state = snap['state'].upper()
        cr.new_sub_path()
        cr.arc(x + 34, y + h - 22, 7, 0, TAU)
        on = snap['state'] == 'on air'
        fill(cr, radial(x + 34, y + h - 22, 0, 7.5, [(0, '#fff0e2' if on else '#777777'),
                                                  (0.55, '#E87C2E' if on else '#444444'), (1, '#1C1C1C')],
                        x + 32, y + h - 24))
        text(cr, state, x + 48, y + h - 21.5, 12.5, (*ink, 0.9), SANS, 'Bold', align=0, spacing=1.5)
        text(cr, snap['status'], x + w - 28, y + h - 21.5, 13, (*ink, 0.8), SERIF, style='Italic', align=1)
        cr.restore()
        # reflection on the glass
        rrect(cr, x, y + 4, w, h - 2, 24)
        cr.save()
        cr.clip()
        cr.move_to(x, y)
        cr.line_to(x + w, y)
        cr.line_to(x + w, y + 34)
        cr.curve_to(x + w * 0.7, y + 62, x + w * 0.3, y + 40, x, y + 92)
        cr.close_path()
        fill(cr, linear(0, y, 0, y + 80, [(0, (1, 1, 1), 0.34), (1, (1, 1, 1), 0.03)]))
        rrect(cr, x, y + 4, w, h - 2, 24)
        cr.set_source_rgba(0.06, 0.04, 0.02, 0.6)
        cr.set_line_width(5)
        cr.stroke()
        cr.restore()

    def song_window(self, cr, song):
        """Artist and title on a dark strip. One too long for it goes round like a ticker, the way it is read:
        towards the left, or towards the right for Hebrew."""
        now = time.monotonic()
        if song != self.song:
            self.song, self.song_since = song, now
        self.song_round = 0.0
        if not song:
            return
        x, y, w, h = SONG
        rrect(cr, x, y, w, h, 11)
        fill(cr, linear(0, y, 0, y + h, [(0, '#0E0E0E'), (0.18, '#1C1C1C'), (1, '#161616')]))
        rrect(cr, x, y, w, h, 11)
        cr.set_source_rgba(1, 1, 1, 0.22)
        cr.set_line_width(1.6)
        cr.stroke()
        text(cr, '♪', x + 22, y + h / 2, 27, RED, SERIF, 'Bold')
        layout = PangoCairo.create_layout(cr)
        fd = Pango.FontDescription.from_string(f'{SERIF} Bold')
        fd.set_absolute_size(27 * Pango.SCALE)
        layout.set_font_description(fd)
        layout.set_text(song, -1)
        tw, th = layout.get_pixel_size()
        left, room = x + 42, w - 54
        rtl = Pango.find_base_dir(song, -1) == Pango.Direction.RTL
        cr.save()
        cr.rectangle(left, y + 2, room, h - 4)
        cr.clip()
        cr.set_source_rgb(*WHITE)
        if tw <= room:
            cr.move_to(left + (room - tw) / 2, y + (h - th) / 2)
            PangoCairo.show_layout(cr, layout)
        else:
            span = tw + GAP
            self.song_round = HOLD + span / SCROLL
            moved = max(0.0, (now - self.song_since) % self.song_round - HOLD) * SCROLL
            for copy in (0, 1):
                at = left + room - tw + moved - copy * span if rtl else left - moved + copy * span
                cr.move_to(at, y + (h - th) / 2)
                PangoCairo.show_layout(cr, layout)
        cr.restore()

    def piano_key(self, cr, x, y, w, h, down):
        """One chunky button: chrome cap above, dark face below; a pushed one sits lower and darker."""
        y += 5 if down else 0
        h -= 5 if down else 0
        shadow(cr, x, y, w, h, 12, 5, 0.5, 1 if down else 5)
        rrect(cr, x, y, w, h, 12)
        fill(cr, linear(0, y, 0, y + h, [(0, '#1a1a1a'), (0.55, '#121212'), (1, '#050505')] if down else
                        [(0, '#343434'), (0.6, '#222222'), (0.93, '#181818'), (1, '#0E0E0E')]))
        rrect(cr, x + 0.7, y + 0.7, w - 1.4, h - 1.4, 11.5)
        cr.set_source_rgba(0, 0, 0, 0.9)
        cr.set_line_width(1.4)
        cr.stroke()
        chrome(cr, x + 4, y + 4, w - 8, 27, 9)
        return y, h

    def keys(self, cr, snap, stations, index, playing, now):
        for i in range(PRESETS):
            x, y, w, h = PRESET_BOXES[i]
            used = i < len(stations)
            down = used and i == index and playing or self.flash(f'preset:{i}', now) > 0.2
            y, h = self.piano_key(cr, x, y + 1, w, h - 2, down)
            text(cr, str(i + 1), x + 17, y + 17.5, 15, INK, SERIF, 'Bold')
            # the pilot lamp
            on = used and i == index
            if on and playing:
                cr.new_sub_path()
                cr.arc(x + w - 20, y + 17.5, 15, 0, TAU)
                fill(cr, radial(x + w - 20, y + 17.5, 3, 15, [(0, AMBER, 0.85), (1, AMBER, 0.0)]))
            cr.new_sub_path()
            cr.arc(x + w - 20, y + 17.5, 6, 0, TAU)
            fill(cr, radial(x + w - 20, y + 17.5, 0, 6.5, [(0, '#ffe6d1' if on else '#8a8a8a'),
                                                           (0.7, '#E87C2E' if on else '#444444'), (1, '#5a2c08' if on else '#1C1C1C')]))
            if used:
                s = stations[i]
                short = (s.get('short') or s['name']).upper()
                text(cr, short, x + w / 2, y + 62, fit_size(cr, short, 31, w - 16), WHITE, SERIF, 'Bold')
                text(cr, s['name'], x + w / 2, y + 90, 12, (*WHITE, 0.75), SANS, width=w - 10)
        x, y, w, h = CONTROLS['play']
        y, h = self.piano_key(cr, x + 2, y + 1, w - 4, h - 2, self.flash('play', now) > 0.2)
        text(cr, 'PLAY · STOP', x + (w - 4) / 2, y + 18, 13, INK, SANS, 'Bold')
        cx, cy = x + (w - 4) / 2, y + 68
        cr.set_source_rgb(*(AMBER if playing else WHITE))
        if playing:
            rrect(cr, cx - 19, cy - 19, 38, 38, 5)
        else:
            cr.move_to(cx - 16, cy - 23)
            cr.line_to(cx + 24, cy)
            cr.line_to(cx - 16, cy + 23)
            cr.close_path()
        cr.fill()

    def power(self, cr, now):
        x, y, w, h = CONTROLS['close']
        down = self.flash('close', now)
        cx, cy = x + w - 46, y + h / 2 + 3 + 2 * down
        cr.new_sub_path()
        cr.arc(cx, cy + 3, 27, 0, TAU)
        fill(cr, (0, 0, 0, 0.45))
        cr.new_sub_path()
        cr.arc(cx, cy, 25, 0, TAU)
        fill(cr, linear(cx - 20, cy - 24, cx + 20, cy + 24, [(0, '#ffffff'), (0.4, '#b5b5b5'), (0.65, '#f0f0f0'),
                                                             (1, '#5b5b5b')]))
        cr.new_sub_path()
        cr.arc(cx, cy, 18, 0, TAU)
        fill(cr, radial(cx, cy, 0, 19, [(0, '#4a4a4a'), (0.55, '#1C1C1C'), (1, '#080808')], cx - 6, cy - 7))
        text(cr, 'OFF', cx, cy + 0.5, 12.5, CREAM, SANS, 'Bold')

    def flags(self, cr, country, now):
        """A flag button for each bank of presets; the one in use sits in a lit amber frame, the others are dimmed."""
        for c in COUNTRIES:
            name, on = f'country:{c}', c == country
            x, y, w, h = CONTROLS[name]
            y += 2 if self.flash(name, now) > 0.2 else 0
            shadow(cr, x, y, w, h, 12, 5, 0.5, 4)
            if on:
                for i in range(6, 0, -1):
                    rrect(cr, x - i, y - i, w + 2 * i, h + 2 * i, 12 + i)
                    fill(cr, (*AMBER, 0.09))
                rrect(cr, x, y, w, h, 12)
                fill(cr, linear(0, y, 0, y + h, [(0, '#ffc590'), (0.5, '#E87C2E'), (1, '#b95c17')]))
                rrect(cr, x, y, w, h, 12)
                cr.set_source_rgba(0.05, 0.05, 0.05, 0.9)
                cr.set_line_width(1.4)
                cr.stroke()
            else:
                chrome(cr, x, y, w, h, 12)
            fw, fh = w - 12, (w - 12) * 2 / 3
            fx, fy = x + 6, y + (h - fh) / 2
            cr.save()
            cr.translate(fx, fy)
            cr.rectangle(0, 0, fw, fh)
            cr.clip()
            flag(cr, c, fw, fh)
            if not on:
                cr.set_source_rgba(0.06, 0.06, 0.06, 0.42)
                cr.paint()
            cr.restore()
            cr.rectangle(fx, fy, fw, fh)
            cr.set_source_rgba(0.05, 0.05, 0.05, 0.9)
            cr.set_line_width(1.4)
            cr.stroke()

    def glows(self, cr, hover, now):
        """The control under a fingertip: an amber rim that fills clockwise as the dwell runs."""
        for name in set(hover) | {n for n in self.presses if now - self.presses[n] < 0.35}:
            if name not in CONTROLS:
                continue
            p, flash = hover.get(name, 0.0), self.flash(name, now)
            x, y, w, h = CONTROLS[name]
            cr.save()
            if name in ('voldown', 'volup', 'prev', 'next'):        # half a ring round the knob
                cx, cy = KNOB_L if name.startswith('vol') else KNOB_R
                a0, a1 = (TAU / 4, TAU * 3 / 4) if name in ('voldown', 'prev') else (TAU * 3 / 4, TAU * 5 / 4)
                rrect(cr, x + 2, y + 2, w - 4, h - 4, 20)
                fill(cr, (*AMBER, 0.13 + 0.3 * flash))
                cr.set_line_width(9)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.set_source_rgba(*AMBER, 0.3)
                cr.arc(cx, cy, 77, a0, a1)
                cr.stroke()
                if p > 0 or flash > 0:
                    cr.set_source_rgba(1, 0.85, 0.4, 1)
                    cr.arc(cx, cy, 77, a0, a0 + (a1 - a0) * (p if p > 0 else 1))
                    cr.stroke()
            else:
                if name == 'close':
                    x, y, w, h = x + w - 77, y + 2, 62, 62
                r = 31 if name == 'close' else 13
                rrect(cr, x, y, w, h, r)
                fill(cr, (*AMBER, 0.14 + 0.35 * flash))
                rrect(cr, x, y, w, h, r)
                cr.set_line_width(4)
                cr.set_source_rgba(*AMBER, 0.75)
                cr.stroke()
                if p > 0:           # the countdown bar (the power button: a ring)
                    if name == 'close':
                        cr.set_line_width(6)
                        cr.set_source_rgba(1, 0.95, 0.6, 1)
                        cr.arc(x + w / 2, y + h / 2, 31, -TAU / 4, -TAU / 4 + TAU * p)
                        cr.stroke()
                    else:
                        rrect(cr, x + 8, y + h - 13, w - 16, 9, 4.5)
                        fill(cr, (0.1, 0.04, 0.02, 0.85))
                        rrect(cr, x + 9.5, y + h - 11.5, max(6, (w - 19) * p), 6, 3)
                        fill(cr, (1, 0.72, 0.18, 1))
            cr.restore()

    def hands(self, cr, snap):
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        for hand in snap.get('skel', []):
            if len(hand) < 42:
                continue
            for width, col in ((4.5, (0, 0, 0, 0.25)), (2, (1, 0.9, 0.68, 0.6))):
                cr.set_line_width(width)
                cr.set_source_rgba(*col)
                for i, j in BONES:
                    cr.move_to(hand[2 * i] * WIDTH, hand[2 * i + 1] * HEIGHT)
                    cr.line_to(hand[2 * j] * WIDTH, hand[2 * j + 1] * HEIGHT)
                cr.stroke()
        for tip in snap.get('tips', []):
            x, y, a = tip['x'] * WIDTH, tip['y'] * HEIGHT, 1.0 if tip.get('live') else 0.4
            cr.new_sub_path()
            cr.arc(x, y, 26, 0, TAU)
            fill(cr, radial(x, y, 0, 26, [(0, (1, 0.95, 0.75), 0.85 * a), (0.45, AMBER, 0.45 * a), (1, AMBER, 0.0)]))
            cr.new_sub_path()
            cr.arc(x, y, 7, 0, TAU)
            fill(cr, (1, 0.98, 0.9, a))
            cr.set_line_width(5)
            cr.new_sub_path()
            cr.arc(x, y, 18, 0, TAU)
            cr.set_source_rgba(0.1, 0.03, 0.0, 0.55 * a)
            cr.stroke()
            if tip['p'] > 0.01:
                cr.set_line_width(3.5)
                cr.new_sub_path()
                cr.arc(x, y, 18, -TAU / 4, -TAU / 4 + TAU * tip['p'])
                cr.set_source_rgba(1, 0.85, 0.35, a)
                cr.stroke()
