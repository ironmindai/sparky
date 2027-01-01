"""The sessions viewer drawn with Cairo in the IronMind AI brand (docs/brandbook.md): near-black surfaces, white
condensed capitals, one amber accent, sharp corners, flat.

Pure drawing and layout, from a sparky.sessions.Viewer. The picture is HEIGHT units tall and as wide as the
window's shape makes it. `targets()` says where the things a fingertip or a mouse can press are, `draw()` paints
them in the same boxes. tools/sessions-render.py draws it to PNG files.

The fonts are the ones in assets/fonts, loaded for this process only. The company logo is deliberately not in this
(MIT-licensed) repository: it is read from ~/Documents/IronMind-brand/logo.svg (or $SPARKY_BRAND_DIR), and a
plain stacked wordmark is set in type where there is none.
"""
import ctypes
import os
import re

import cairo
import gi

gi.require_version('Pango', '1.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import GLib, Pango, PangoCairo      # noqa: E402

from sparky.radioview import BONES, TAU, fill, rrect      # noqa: E402  (shapes only, none of the radio's look)
from sparky.sessions import ROOT, ROWS, asked, day_name, length, started, title      # noqa: E402

HEIGHT = 900
HEADER = 136            # where the list starts
FOOTER = 78
BAR = 120               # the header bar
STATUS = 64             # the footer bar
RAIL = 150              # the column of scroll buttons
PAD = 34
ROW_GAP = 16


def rgb(code, a=1.0):
    return (*(int(code[i:i + 2], 16) / 255 for i in (0, 2, 4)), a)


BG, SURFACE, ELEVATED = rgb('0E0E0E'), rgb('161616'), rgb('1C1C1C')
AMBER = rgb('E87C2E')
WHITE, TEXT, META = rgb('FFFFFF'), rgb('E8EAED'), rgb('A6A6A6')
LINE, EDGE = (1, 1, 1, 0.08), (1, 1, 1, 0.16)
SEEN = rgb('22C55E')

DISPLAY = 'Barlow Condensed, Bold'      # the comma matters: without it Pango reads "Condensed" as a width
BODY, MEDIUM, MONO = 'DM Sans', 'DM Sans Medium', 'JetBrains Mono'


def load_fonts():
    """Make the repo's fonts known to this process; without them Pango picks something else."""
    try:
        fc = ctypes.CDLL('libfontconfig.so.1')
    except OSError:
        return
    fc.FcConfigAppFontAddDir.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    for name in ('barlowcondensed', 'dmsans', 'jetbrainsmono'):
        fc.FcConfigAppFontAddDir(None, os.path.join(ROOT, 'assets', 'fonts', name).encode())


load_fonts()


def load_logo():
    """The company wordmark from outside the repo, or None (no file, no SVG library, a broken file)."""
    folder = os.environ.get('SPARKY_BRAND_DIR') or os.path.expanduser('~/Documents/IronMind-brand')
    path = os.path.join(folder, 'logo.svg')
    if not os.path.isfile(path):
        return None
    try:
        gi.require_version('Rsvg', '2.0')
        from gi.repository import Rsvg
        return Rsvg, Rsvg.Handle.new_from_file(path)
    except (ImportError, ValueError, GLib.Error):
        return None


def label(cr, s, x, y, size, color, family=BODY, align=0.0, em=0.0, width=0):
    """One line: `x` is its left (align 0), centre (0.5) or right (1) edge, `y` its vertical centre. `em` is the
    tracking; `width` > 0 cuts it there with an ellipsis."""
    layout = PangoCairo.create_layout(cr)
    fd = Pango.FontDescription.from_string(family)
    fd.set_absolute_size(size * Pango.SCALE)
    layout.set_font_description(fd)
    if em:
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_letter_spacing_new(int(size * em * Pango.SCALE)))
        layout.set_attributes(attrs)
    layout.set_text(s, -1)
    if width:
        layout.set_width(int(width * Pango.SCALE))
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_auto_dir(False)
    w, h = layout.get_pixel_size()
    cr.set_source_rgba(*color)
    cr.move_to(x - w * align, y - h / 2)
    PangoCairo.show_layout(cr, layout)
    return w


def box(cr, x, y, w, h, r, color, edge=None, line=1.5):
    rrect(cr, x, y, w, h, r)
    fill(cr, color)
    if edge:
        rrect(cr, x + line / 2, y + line / 2, w - line, h - line, r)
        cr.set_source_rgba(*edge)
        cr.set_line_width(line)
        cr.stroke()


def body_box(width):
    """Where the list or the conversation is."""
    return PAD, HEADER, width - 2 * PAD - RAIL - 22, HEIGHT - HEADER - FOOTER


def header_buttons(viewer, width):
    """(id, label, box) of the buttons along the top, right to left. Which ones there are depends on the view."""
    items = [('close', 'OFF', 118)]
    if viewer.session:
        items.append(('back', '◀  BACK', 206))
    else:
        if viewer.day or viewer.words:
            items.append(('clear', 'SHOW ALL', 210))
        items += [('day:yesterday', 'YESTERDAY', 212), ('day:today', 'TODAY', 150)]
    out, x = [], width - PAD
    for name, label, w in items:
        x -= w
        out.append((name, label, (x, 16, w, 88)))
        x -= 18
    return out


def targets(viewer, width):
    """id -> (x, y, w, h) of everything that can be pressed now. Scroll buttons only while they would do something."""
    boxes = {name: box for name, _, box in header_buttons(viewer, width)}
    x, y, w, h = body_box(width)
    rail_x = width - PAD - RAIL
    up, down = (rail_x, y, RAIL, h / 2 - 9), (rail_x, y + h / 2 + 9, RAIL, h / 2 - 9)
    if viewer.session:
        if viewer.offset > 0.5:
            boxes['up'] = up
        if viewer.offset < viewer.max_offset - 0.5:
            boxes['down'] = down
    else:
        if viewer.top > 0:
            boxes['up'] = up
        if viewer.top + ROWS < len(viewer.rows):
            boxes['down'] = down
        rh = (h - (ROWS - 1) * ROW_GAP) / ROWS
        for i, s in enumerate(viewer.rows[viewer.top:viewer.top + ROWS]):
            boxes[f"row:{s['id']}"] = (x, y + i * (rh + ROW_GAP), w, rh)
    return boxes


def primary(viewer):
    """The one amber button of the view, or None."""
    if viewer.session:
        return 'back'
    return 'clear' if viewer.day or viewer.words else None


def layout_of(cr, s, size, width, family=BODY, words=(), lines=0, leading=0.0):
    """A Pango layout of `s` wrapped to `width`, the search words marked; `lines` > 0 cuts it there."""
    layout = PangoCairo.create_layout(cr)
    fd = Pango.FontDescription.from_string(family)
    fd.set_absolute_size(size * Pango.SCALE)
    layout.set_font_description(fd)
    layout.set_width(int(width * Pango.SCALE))
    layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    if lines:
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_height(-lines)
    if leading:
        layout.set_line_spacing(leading)
    markup = GLib.markup_escape_text(s)
    if words:
        pattern = '|'.join(re.escape(GLib.markup_escape_text(w)) for w in sorted(words, key=len, reverse=True))
        markup = re.sub(f'(?i)({pattern})(?![a-z]*;)',
                        r'<span background="#E87C2E" background_alpha="45%" foreground="#FFFFFF">\1</span>', markup)
    layout.set_markup(markup, -1)
    return layout


def paint(cr, layout, x, y, color):
    cr.set_source_rgba(*color)
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, layout)


def clip_around(s, words, room=150):
    """The part of a long line that has the search words in it."""
    low = s.lower()
    at = min((i for i in (low.find(w) for w in words) if i >= 0), default=0)
    start = max(0, at - room // 3)
    return ('…' if start else '') + s[start:]


class View:
    def __init__(self):
        self.cache_key, self.blocks, self.total = None, [], 0.0
        self.scene, self.scene_key, self.boxes = None, None, {}
        self.logo = load_logo()

    # -- the conversation's layout ---------------------------------------------------------------
    def layout(self, viewer, width):
        """Wrap the open conversation, and tell the viewer how far it scrolls and which turns are in sight."""
        session = viewer.current
        if not session:
            self.cache_key = None
            return
        x, y, w, h = body_box(width)
        key = (session['id'], len(session['turns']), session['turns'][-1].get('sparky'), round(w), tuple(viewer.words))
        if key != self.cache_key:
            cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 8, 8))
            blocks, top = [], 18.0
            inner = w - 250
            for turn in session['turns']:
                said = asked(turn)
                you = layout_of(cr, said or ' '.join(turn['you'].split())[:600], 31 if said else 24, inner,
                                MEDIUM if said else BODY, words=viewer.words, leading=1.15)
                reply = layout_of(cr, turn['sparky'] or '(no spoken reply)', 29, inner, words=viewer.words,
                                  leading=1.2)
                did = None
                if turn.get('did'):
                    n = len(turn['did'])
                    notes = [d for d in turn['did'] if any(v in d.lower() for v in viewer.words)]
                    note = f'{n} action{"s" if n != 1 else ""} taken' + \
                        (' — ' + clip_around(notes[0], viewer.words) if notes else '')
                    did = layout_of(cr, note, 22, inner, words=viewer.words, lines=1)
                hy, hr = you.get_pixel_size()[1], reply.get_pixel_size()[1]
                hd = did.get_pixel_size()[1] + 10 if did else 0
                height = 20 + hy + 38 + hd + hr + 24
                blocks.append({'top': top, 'h': height, 'you': you, 'reply': reply, 'did': did, 'hy': hy, 'hd': hd,
                               'spoken': bool(said)})
                top += height + 18
            self.blocks, self.total, self.cache_key = blocks, top, key
        viewer.page = h
        viewer.max_offset = max(0.0, self.total - h)
        if viewer.seek is not None:
            viewer.offset = self.blocks[viewer.seek]['top'] - 18
            viewer.seek = None
        viewer.offset = max(0.0, min(viewer.max_offset, viewer.offset))
        seen = [i + 1 for i, b in enumerate(self.blocks)
                if b['top'] < viewer.offset + h - 30 and b['top'] + b['h'] > viewer.offset + 30]
        viewer.visible = (seen[0], seen[-1]) if seen else (1, 1)

    # -- the parts -------------------------------------------------------------------------------
    def frame(self, cr, width):
        box(cr, 0, 0, width, HEIGHT, 8, BG)
        cr.save()
        rrect(cr, 0, 0, width, HEIGHT, 8)
        cr.clip()
        for y, h, line in ((0, BAR, BAR - 1), (HEIGHT - STATUS, STATUS, HEIGHT - STATUS)):
            cr.rectangle(0, y, width, h)
            fill(cr, SURFACE)
            cr.rectangle(0, line, width, 1.5)
            fill(cr, EDGE)
        cr.restore()
        rrect(cr, 0.75, 0.75, width - 1.5, HEIGHT - 1.5, 8)
        cr.set_source_rgba(*EDGE)
        cr.set_line_width(1.5)
        cr.stroke()

    def wordmark(self, cr, x, y, h):
        """The stacked IRON / MIND, `h` high; returns how wide it came out."""
        if self.logo:
            Rsvg, handle = self.logo
            _, w0, h0 = handle.get_intrinsic_size_in_pixels()
            if w0 > 0 and h0 > 0:
                area = Rsvg.Rectangle()
                area.x, area.y, area.width, area.height = x, y, h * w0 / h0, h
                try:
                    handle.render_document(cr, area)
                    return area.width
                except GLib.Error:
                    self.logo = None
        size = h * 0.62
        return max(label(cr, word, x, y + h * at, size, WHITE, DISPLAY) for word, at in (('IRON', 0.25), ('MIND', 0.75)))

    def heading(self, cr, viewer, width):
        buttons = header_buttons(viewer, width)
        edge = min(b[2][0] for b in buttons) - 28
        x = PAD + self.wordmark(cr, PAD, 29, 62) + 30
        cr.rectangle(x, 24, 1.5, BAR - 48)
        fill(cr, EDGE)
        x += 30
        room = max(60, edge - x)
        label(cr, 'SESSIONS', x, 44, 58, WHITE, DISPLAY, em=0.02, width=room)
        color = META
        if viewer.note:
            line, color = viewer.note, TEXT
        elif viewer.session and viewer.current:
            s = viewer.current
            when, n = started(s), viewer.number(s['id'])
            line = (f'#{n}  ·  ' if n else '') + f'{day_name(when, viewer.today)} {when:%H:%M}  ·  {length(s)}'
        else:
            n, filtered = len(viewer.rows), viewer.filters()
            line = f'{n} session{"s" if n != 1 else ""}' + (f'  ·  {filtered}' if filtered else '')
            color = TEXT if filtered else META
        label(cr, line, x, 92, 24, color, MEDIUM, width=room)
        for name, text, (x, y, w, h) in buttons:
            lit = name.startswith('day:') and viewer.day is not None and \
                name == {0: 'day:today', 1: 'day:yesterday'}.get((viewer.today - viewer.day).days)
            main = name == primary(viewer)
            box(cr, x, y, w, h, 3, AMBER if main else ELEVATED, None if main else EDGE)
            label(cr, text, x + w / 2, y + h / 2, 26, BG if main else WHITE, MEDIUM, 0.5, 0.1)
            if lit:             # the active filter: the brand's amber underline
                cr.rectangle(x + 16, y + h - 12, w - 32, 4)
                fill(cr, AMBER)

    def rail(self, cr, viewer, width, boxes):
        x, y, w, h = body_box(width)
        rx = width - PAD - RAIL
        for name, by, up in (('up', y, True), ('down', y + h / 2 + 9, False)):
            bh, on = h / 2 - 9, name in boxes
            box(cr, rx, by, RAIL, bh, 4, ELEVATED if on else BG, EDGE if on else LINE)
            cx, cy = rx + RAIL / 2, by + bh / 2
            s = -1 if up else 1
            cr.move_to(cx - 36, cy - 16 * s)
            cr.line_to(cx, cy + 20 * s)
            cr.line_to(cx + 36, cy - 16 * s)
            cr.set_source_rgba(1, 1, 1, 1 if on else 0.16)
            cr.set_line_width(9)
            cr.set_line_cap(cairo.LINE_CAP_BUTT)
            cr.set_line_join(cairo.LINE_JOIN_MITER)
            cr.stroke()

    def rows(self, cr, viewer, width, boxes):
        x, y, w, h = body_box(width)
        if not viewer.rows:
            box(cr, x, y, w, h, 4, SURFACE)
            label(cr, 'NO SESSIONS MATCH', x + w / 2, y + h / 2 - 34, 64, WHITE, DISPLAY, 0.5, 0.02)
            cr.rectangle(x + w / 2 - 40, y + h / 2 + 16, 80, 4)
            fill(cr, AMBER)
            label(cr, 'Say “clear the filter”, or press SHOW ALL', x + w / 2, y + h / 2 + 62, 30, TEXT, BODY, 0.5)
        for n, s in enumerate(viewer.rows[viewer.top:viewer.top + ROWS], viewer.top + 1):
            bx, by, bw, bh = boxes[f"row:{s['id']}"]
            box(cr, bx, by, bw, bh, 4, SURFACE, LINE)
            # the number, as it is said
            label(cr, f'{n:02d}', bx + 62, by + bh / 2, 56 if n < 100 else 44, AMBER, DISPLAY, 0.5, 0.02)
            cr.rectangle(bx + 124, by + 22, 1.5, bh - 44)
            fill(cr, EDGE)
            when = started(s)
            label(cr, f'{when:%H:%M}' if when else '', bx + 150, by + bh * 0.35, 34, WHITE, MONO)
            label(cr, day_name(when, viewer.today).upper(), bx + 150, by + bh * 0.70, 22, META, MEDIUM, em=0.06,
                  width=175)
            tx, tw = bx + 344, bw - 344 - 200
            first = title(s)
            under = next((t['sparky'] for t in s['turns'] if t['sparky']), '')
            if viewer.words:        # show where it matched
                hit = next((v for t in s['turns'] for v in (asked(t), t['sparky'], *(t.get('did') or []))
                            if any(a in v.lower() for a in viewer.words)), '')
                if hit:
                    under = clip_around(' '.join(hit.split()), viewer.words, 80)
            for s_, size, family, color, at in ((first, 32, MEDIUM, WHITE, 0.35),
                                                (' '.join(under.split())[:300], 24, BODY, META, 0.70)):
                lay = layout_of(cr, s_, size, tw, family, words=viewer.words, lines=1)
                paint(cr, lay, tx, by + bh * at - lay.get_pixel_size()[1] / 2, color)
            count, _, minutes = length(s).partition(' · ')
            label(cr, count.upper(), bx + bw - 28, by + bh * 0.35, 24, TEXT, MEDIUM, 1.0, 0.08)
            label(cr, minutes, bx + bw - 28, by + bh * 0.70, 22, META, MONO, 1.0)

    def conversation(self, cr, viewer, width):
        x, y, w, h = body_box(width)
        cr.save()
        cr.rectangle(x, y, w, h)
        cr.clip()
        cw = w - 22             # the scroll mark has the rest
        for i, b in enumerate(self.blocks, 1):
            top = y + b['top'] - 18 - viewer.offset
            if top > y + h or top + b['h'] < y:
                continue
            box(cr, x, top, cw, b['h'], 4, SURFACE, LINE)
            who = 'YOU' if b['spoken'] else 'SERVICE'
            label(cr, f'{i:02d}', x + 24, top + 38, 30, AMBER, DISPLAY, em=0.05)
            label(cr, who, x + 72, top + 38, 22, WHITE if b['spoken'] else META, MEDIUM, em=0.1)
            paint(cr, b['you'], x + 212, top + 20, WHITE if b['spoken'] else META)
            at = top + 20 + b['hy'] + 18
            cr.rectangle(x + 212, at, cw - 236, 1.5)
            fill(cr, EDGE)
            at += 20
            label(cr, 'REPLY', x + 72, at + 20, 22, META, MEDIUM, em=0.1)
            if b['did']:
                paint(cr, b['did'], x + 212, at, META)
                at += b['hd']
            paint(cr, b['reply'], x + 212, at, TEXT)
        cr.restore()
        # how far down
        if viewer.max_offset > 0:
            bar = max(40, h * h / self.total)
            box(cr, x + w - 10, y, 8, h, 3, ELEVATED)
            box(cr, x + w - 10, y + (h - bar) * viewer.offset / viewer.max_offset, 8, bar, 3, META)

    def footer(self, cr, viewer, width, hands):
        say = '“back”  ·  “scroll down”  ·  “scroll up”  ·  “close sessions”' if viewer.session else \
            '“open three”  ·  “search radio”  ·  “show yesterday”  ·  “scroll down”  ·  “close sessions”'
        y = HEIGHT - STATUS / 2
        seen = hands.startswith('hand seen')
        taken = label(cr, hands, width - PAD, y, 22, TEXT if seen else META, BODY, 1.0, width=0)
        dot = width - PAD - taken - 26
        cr.rectangle(dot, y - 6, 12, 12)
        fill(cr, SEEN if seen else rgb('888888'))
        label(cr, 'SAY', PAD, y, 22, META, MEDIUM, em=0.1)
        label(cr, say, PAD + 76, y, 24, TEXT, BODY, width=max(60, dot - PAD - 106))

    def pointer(self, cr, viewer, width, boxes, tips, skel):
        """The target under the hand lit up, and the cursor with the ring that fills until it presses."""
        x0, y0, x1, y1 = width - 306, HEIGHT - 244, width - 46, HEIGHT - 79       # the hand as the camera sees it
        if skel:
            box(cr, x0, y0, x1 - x0, y1 - y0, 8, (*SURFACE[:3], 0.9), EDGE)
            cr.save()
            rrect(cr, x0, y0, x1 - x0, y1 - y0, 8)
            cr.clip()
            cr.set_line_width(3)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.set_source_rgba(1, 1, 1, 0.8)
            for hand in skel:
                if len(hand) < 42:
                    continue
                for i, j in BONES:
                    cr.move_to(x0 + hand[2 * i] * (x1 - x0), y0 + hand[2 * i + 1] * (y1 - y0))
                    cr.line_to(x0 + hand[2 * j] * (x1 - x0), y0 + hand[2 * j + 1] * (y1 - y0))
                cr.stroke()
            cr.restore()
        for tip in tips:
            if tip.get('key') in boxes:
                bx, by, bw, bh = boxes[tip['key']]
                main = tip['key'] == primary(viewer)
                if not main:            # a light veil: the card turns "elevated" and stays readable
                    rrect(cr, bx, by, bw, bh, 4)
                    fill(cr, (1, 1, 1, 0.05))
                out = 5 if main else -1.5           # on the amber button the border stands off it
                rrect(cr, bx - out, by - out, bw + 2 * out, bh + 2 * out, 4)
                cr.set_line_width(3)
                cr.set_source_rgba(*AMBER)
                cr.stroke()
                if tip['p'] > 0:        # the dwell bar along the bottom
                    ink = BG if main else AMBER
                    cr.rectangle(bx + 3, by + bh - 9, bw - 6, 6)
                    fill(cr, (*ink[:3], 0.25))
                    cr.rectangle(bx + 3, by + bh - 9, (bw - 6) * min(1.0, tip['p']), 6)
                    fill(cr, ink)
        for tip in tips:
            cx, cy, a = tip['x'] * width, tip['y'] * HEIGHT, 1.0 if tip.get('live') else 0.45
            cr.new_sub_path()
            cr.arc(cx, cy, 36, 0, TAU)
            fill(cr, (*BG[:3], 0.25 * a))
            cr.new_sub_path()
            cr.arc(cx, cy, 9, 0, TAU)
            fill(cr, (1, 1, 1, a))
            for lw, col in ((11, (*BG[:3], 0.9 * a)), (4, (1, 1, 1, a))):
                cr.new_sub_path()
                cr.arc(cx, cy, 28, 0, TAU)
                cr.set_line_width(lw)
                cr.set_source_rgba(*col)
                cr.stroke()
            if tip['p'] > 0.01:
                cr.new_sub_path()
                cr.arc(cx, cy, 28, -TAU / 4, -TAU / 4 + TAU * tip['p'])
                cr.set_line_width(8)
                cr.set_line_cap(cairo.LINE_CAP_BUTT)
                cr.set_source_rgba(*AMBER[:3], a)
                cr.stroke()

    def draw(self, cr, viewer, w, h, tips=(), skel=(), hands='', revision=None, ds=1):
        """Paint into a window of w x h pixels. `tips` are the engine's, in fractions of the picture.
        With a `revision`, everything under the hand is painted once and reused until the revision, the size
        or the hand line changes: a moving cursor must not cost a whole screen of text each time."""
        scale = h / HEIGHT
        width = w / scale
        key = (revision, w, h, ds, hands)
        if revision is None or key != self.scene_key:
            self.layout(viewer, width)
            self.boxes = targets(viewer, width)
            self.scene = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(w * ds), int(h * ds))
            self.scene.set_device_scale(ds, ds)
            c = cairo.Context(self.scene)
            c.scale(scale, scale)
            self.still(c, viewer, width, self.boxes, hands)
            self.scene_key = key
        cr.set_source_surface(self.scene, 0, 0)
        cr.paint()
        cr.save()
        cr.scale(scale, scale)
        self.pointer(cr, viewer, width, self.boxes, tips, skel)
        cr.restore()

    def still(self, cr, viewer, width, boxes, hands):
        self.frame(cr, width)
        self.heading(cr, viewer, width)
        if viewer.session:
            self.conversation(cr, viewer, width)
        else:
            self.rows(cr, viewer, width, boxes)
        self.rail(cr, viewer, width, boxes)
        self.footer(cr, viewer, width, hands)
