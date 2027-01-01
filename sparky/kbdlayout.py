"""The on-screen keyboard's brain, with no camera and no drawing in it: the layout, the dwell timer
and the shift / caps rules. Fingertip positions go in, a frame for the overlay and a list of
actions (type this, press that) come out. Everything is a pure function of the positions and
the clock, so it is tested without hardware (tests/test_kbd.py).

Coordinates are normalised to the keyboard box: x and y run 0..1, and the box is `aspect` times
wider than tall, so a key is a rectangle in those units.
"""
import math
from dataclasses import dataclass, field

LETTERS = 'abcdefghijklmnopqrstuvwxyz'
SHIFTED = dict(zip('`1234567890-=[]\\;\',./', '~!@#$%^&*()_+{}|:"<>?'))


@dataclass
class Key:
    id: str
    label: str              # shown unshifted
    alt: str                # shown while shift or caps is on
    kind: str               # char | named | shift | caps | cancel | done
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0
    char: str = ''          # kind == 'char': what it types unshifted
    schar: str = ''         # ... and shifted
    name: str = ''          # kind == 'named': Mutter key name (see desk/keys.py)
    repeat: bool = False    # holding the finger on it repeats the press

    def contains(self, x, y, grow=0.0):
        g = grow * min(self.w, self.h)
        return self.x - g <= x < self.x + self.w + g and self.y - g <= y < self.y + self.h + g

    def as_dict(self):
        return {'id': self.id, 'label': self.label, 'alt': self.alt, 'kind': self.kind,
                'x': round(self.x, 5), 'y': round(self.y, 5), 'w': round(self.w, 5), 'h': round(self.h, 5)}


def build_layout():
    """A full US QWERTY: number row, shifted symbols, Tab/Caps/Shift/Enter/Backspace, arrows and a
    bottom row with Cancel and Done. Returns (keys, aspect). 15 units wide, 5 tall."""
    rows = []

    def char(c, w=1.0):
        up = c.upper() if c in LETTERS else SHIFTED[c]
        return Key(f'k:{c}', c, up, 'char', w=w, char=c, schar=up)

    def named(kid, label, name, w, alt=None, kind='named', repeat=False):
        return Key(kid, label, alt or label, kind, w=w, name=name, repeat=repeat)

    rows.append([char(c) for c in '`1234567890-='] + [named('bksp', 'back', 'backspace', 2.0, repeat=True)])
    rows.append([named('tab', 'tab', 'tab', 1.5)] + [char(c) for c in 'qwertyuiop[]'] + [char('\\', 1.5)])
    rows.append([Key('caps', 'caps', 'caps', 'caps', w=1.75)] + [char(c) for c in "asdfghjkl;'"]
                + [named('enter', 'enter', 'enter', 2.25)])
    rows.append([Key('shiftL', 'shift', 'shift', 'shift', w=2.25)] + [char(c) for c in 'zxcvbnm,./']
                + [Key('shiftR', 'shift', 'shift', 'shift', w=2.75)])
    rows.append([Key('cancel', 'cancel', 'cancel', 'cancel', w=2.5),
                 named('space', 'space', 'space', 7.5),
                 named('left', '<', 'left', 1.0, repeat=True), named('right', '>', 'right', 1.0, repeat=True),
                 Key('done', 'done', 'done', 'done', w=3.0)])
    width = 15.0
    height = float(len(rows))
    keys = []
    for r, row in enumerate(rows):
        assert abs(sum(k.w for k in row) - width) < 1e-6, (r, sum(k.w for k in row))
        x = 0.0
        for k in row:
            k.x, k.y, k.w, k.h = x / width, r / height, k.w / width, 1.0 / height
            x += k.w * width
            keys.append(k)
    return keys, width / height


class OneEuro:
    """Speed-adaptive smoothing: steady when the finger rests, quick when it moves (Casiez et al.)."""

    def __init__(self, mincutoff=2.0, beta=15.0, dcutoff=1.0):
        self.mincutoff, self.beta, self.dcutoff = mincutoff, beta, dcutoff
        self.x = self.dx = self.t = None

    @staticmethod
    def alpha(cutoff, dt):
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x, t):
        if self.x is None:
            self.x, self.dx, self.t = x, 0.0, t
            return x
        dt = max(t - self.t, 1e-3)
        self.t = t
        d = (x - self.x) / dt
        self.dx += self.alpha(self.dcutoff, dt) * (d - self.dx)
        cutoff = self.mincutoff + self.beta * abs(self.dx)
        self.x += self.alpha(cutoff, dt) * (x - self.x)
        return self.x


class Pointer:
    def __init__(self):
        self.fx, self.fy = OneEuro(), OneEuro()
        self.x = self.y = 0.0
        self.key = None             # the key in focus
        self.since = 0.0            # when the focus began
        self.armed = True           # false after a press of a key that must not repeat, until the finger leaves it
        self.pressed = None         # the key last pressed during this stay on it
        self.seen = 0.0

    def move(self, x, y, now):
        self.x, self.y = self.fx(x, now), self.fy(y, now)
        self.seen = now


@dataclass
class Action:
    kind: str                   # type | key | done | cancel
    value: str = ''             # the character, or the key name
    key: str = ''               # the id of the key that caused it


@dataclass
class Engine:
    dwell: float = 0.7              # seconds on a key to press it
    repeat_after: float = 0.5       # seconds between repeats on a repeating key
    grow: float = 0.18              # the focused key keeps the finger this far outside its edge
    grace: float = 0.25             # a hand lost for less than this keeps its place
    keys: list = field(default_factory=list)
    aspect: float = 3.0
    shift: bool = False
    caps: bool = False
    typed: int = 0                  # characters typed so far (never what they were)

    def __post_init__(self):
        if not self.keys:
            self.keys, self.aspect = build_layout()
        self.by_id = {k.id: k for k in self.keys}
        self.pointers = []

    # -- what a key would type right now ------------------------------------------------------
    def effective(self, key):
        if key.kind != 'char':
            return ''
        if key.char in LETTERS:
            return key.schar if (self.shift != self.caps) else key.char
        return key.schar if self.shift else key.char

    def hit(self, x, y):
        for k in self.keys:
            if k.contains(x, y):
                return k
        return None

    # -- one tick -------------------------------------------------------------------------------
    def update(self, points, now):
        """`points`: fingertip positions in keyboard units. Returns (frame, actions)."""
        actions, presses = [], []
        self._assign(points, now)
        tips = []
        for p in list(self.pointers):
            if now - p.seen > self.grace:
                self.pointers.remove(p)
                continue
            live = p.seen == now
            self._focus(p, now)
            progress = 0.0
            if p.key and live and p.armed:
                key = self.by_id[p.key]
                # Staying on a key presses it again after another dwell (hold r for rrr); backspace and the
                # arrows come round faster once the first press has happened.
                need = self.repeat_after if key.repeat and p.pressed == key.id else self.dwell
                progress = min(1.0, (now - p.since) / need)
                if now - p.since >= need:
                    self._press(key, actions, presses, p, now)
                    progress = 0.0
            tips.append({'x': round(p.x, 4), 'y': round(p.y, 4), 'key': p.key, 'p': round(progress, 3),
                         'armed': p.armed, 'live': live})
        frame = {'type': 'frame', 'tips': tips, 'shift': self.shift, 'caps': self.caps, 'typed': self.typed,
                 'press': presses}
        return frame, actions

    def _assign(self, points, now):
        """Match this frame's fingertips to the pointers already known, nearest first."""
        free = list(self.pointers)
        for x, y in points:
            best = min(free, key=lambda p: (p.x - x) ** 2 + ((p.y - y) / 1.0) ** 2, default=None)
            if best is not None and math.hypot(best.x - x, best.y - y) < 0.3:
                free.remove(best)
            elif len(self.pointers) < 2:
                best = Pointer()
                self.pointers.append(best)
            else:
                continue
            best.move(x, y, now)

    def _focus(self, p, now):
        cur = self.by_id.get(p.key) if p.key else None
        if cur and cur.contains(p.x, p.y, self.grow):
            # Still on the key (with some slack): keep the countdown. Re-arm once clear of its real edge.
            if not p.armed and not cur.contains(p.x, p.y):
                p.armed = True
                p.since = now
            return
        hit = self.hit(p.x, p.y)
        nxt = hit.id if hit else None
        if nxt != p.key:
            p.key, p.since, p.armed, p.pressed = nxt, now, True, None

    @staticmethod
    def repeats(key):
        """Keys that press again while the finger stays. Shift, caps, enter, done and cancel must not: staying on
        shift would switch it on and off, and enter or done would fire twice."""
        return key.kind == 'char' or key.repeat or key.name in ('space', 'tab')

    def _press(self, key, actions, presses, p, now):
        p.armed = self.repeats(key)
        p.pressed = key.id
        p.since = now
        presses.append({'id': key.id, 'x': round(key.x + key.w / 2, 4), 'y': round(key.y + key.h / 2, 4)})
        if key.kind == 'char':
            actions.append(Action('type', self.effective(key), key.id))
            self.typed += 1
            self.shift = False
        elif key.kind == 'shift':
            self.shift = not self.shift
        elif key.kind == 'caps':
            self.caps = not self.caps
        elif key.kind == 'named':
            actions.append(Action('key', key.name, key.id))
            if key.name == 'backspace':
                self.typed = max(0, self.typed - 1)
            elif key.name in ('space', 'tab'):
                self.typed += 1
            if key.name in ('enter', 'space', 'tab'):
                self.shift = False
        elif key.kind in ('done', 'cancel'):
            actions.append(Action(key.kind, '', key.id))

    def header(self):
        return {'type': 'layout', 'aspect': round(self.aspect, 4), 'keys': [k.as_dict() for k in self.keys],
                'dwell': self.dwell}


def to_keyboard_free(cx, cy, region=None):
    """Like to_keyboard, but not limited to the reachable region: for drawing the whole hand."""
    x0, x1, y0, y1 = region or REGION
    return ((1.0 - cx) - x0) / (x1 - x0), (cy - y0) / (y1 - y0)


def index_extended(lm, aspect=4 / 3):
    """Is the index finger pointing out? `lm` is the 21 hand landmarks as (x, y) pairs in picture fractions.
    A fist, or a hand turned edge on, makes the tracker report fingertips that nobody is pointing."""
    def d(a, b):
        return math.hypot((lm[a][0] - lm[b][0]) * aspect, lm[a][1] - lm[b][1])
    return d(0, 8) > d(0, 6) * 1.12 and d(0, 8) > d(0, 5) * 1.5


# -- only a hand near the camera presses -------------------------------------------------------------
HAND_MIN_SIZE = 0.07        # smallest palm, as a fraction of the picture's height, that may press (about 1 to 1.5 m)
HAND_KEEP = 0.8             # ... and a hand already accepted stays so down to this share of it
HAND_MEMORY = 0.5           # seconds an accepted hand is remembered through pictures that miss it
HAND_REACH = 0.25           # how far (in picture heights) its wrist may have moved and still be the same hand


def hand_size(lm, aspect=4 / 3):
    """How big the palm looks, as a fraction of the picture's height. The longest of several spans across the
    palm, so that bending the fingers does not change it and turning the hand changes it little."""
    return max(math.hypot((lm[a][0] - lm[b][0]) * aspect, lm[a][1] - lm[b][1])
               for a, b in ((0, 5), (0, 9), (0, 17), (5, 17)))


class HandGate:
    """Which of the hands in a picture are near enough to press. A person far back in the room can be taken for
    a small hand. With hysteresis, so that a hand at about the limit does not flicker in and out."""

    def __init__(self, min_size=HAND_MIN_SIZE):
        self.min_size = min_size        # 0 lets every hand through
        self.near = []                  # (wrist x, wrist y, when) of the hands accepted lately

    def update(self, hands, now, aspect=4 / 3):
        """`hands` is a list of landmark lists as for hand_size; returns one True or False for each."""
        self.near = [n for n in self.near if now - n[2] <= HAND_MEMORY]
        verdicts, accepted = [], []
        for lm in hands:
            size, x, y = hand_size(lm, aspect), lm[0][0] * aspect, lm[0][1]
            known = [n for n in self.near if math.hypot(n[0] - x, n[1] - y) <= HAND_REACH]
            ok = size >= self.min_size or bool(known) and size >= self.min_size * HAND_KEEP
            verdicts.append(ok)
            self.near = [n for n in self.near if n not in known]       # one that is now too small must earn it again
            if ok:
                accepted.append((x, y, now))
        self.near += accepted
        return verdicts


# -- from the camera to the keyboard -------------------------------------------------------------
# The camera sees you from the front, so the picture is mirrored (your right hand is on the right of the
# keyboard). Only the middle of the picture counts: the keyboard box is stretched over the region a hand
# comfortably reaches, so the whole of it can be touched without leaving the frame.
REGION = (0.10, 0.90, 0.12, 0.72)       # x0, x1, y0, y1 of the camera picture, as fractions


def to_keyboard(cx, cy, region=REGION):
    """Camera picture position (0..1, unmirrored) → keyboard units, or None when the hand is clearly
    outside the reachable region (an arm resting at the side must not type)."""
    x0, x1, y0, y1 = region
    x = ((1.0 - cx) - x0) / (x1 - x0)
    y = (cy - y0) / (y1 - y0)
    if not (-0.06 <= x <= 1.06 and -0.10 <= y <= 1.10):
        return None
    return min(0.9999, max(0.0, x)), min(0.9999, max(0.0, y))
