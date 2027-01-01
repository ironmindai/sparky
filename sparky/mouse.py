"""The hand mouse's brain, and its command line. No camera, no drawing and no desktop in here.

Hands go in (21 landmarks each, as the tracker sees them), a picture for the overlay and a list of actions
come out. Everything is a pure function of the hands and the clock, so it is tested without hardware
(tests/test_mouse.py). sparky/mouseapp.py carries the actions out.

    one hand, index finger up        the pointer follows the fingertip; hold it still to click
      ... with the thumb out (an L)    hold it still to right click
    index and middle fingers up      move them up, down or sideways to scroll
    fist                             grab the window under the pointer and drag it
      ... let go while moving        throw it: sideways to that half of the screen, up to maximise, down to minimise
    open hand, quick sideways        switch to the next or previous window
    both hands pointing              move them apart or together to zoom
    both hands open and still        close the hand mouse (so does the "close" button, bottom right)

What a zoom and a fist do depends on the application under the pointer (sparky/mouseprofiles.py): in a 3D view
the fist turns the model, in a KiCad editor it pans, and on a title bar it always moves the window.

A click is pressed and released in one go and a window is dragged by moving it, not by holding a button on it. A
button (and modifier) is held only while a fist turns or pans a view, and every way that can end says 'drop'
first: the hand opening or lost, two hands, closing, the screen locking, the keyboard taking over. Should the
process die, the desktop lets go with its session.

Only the pointer and the dwell click are essential. The rest are listed in `mouse_gestures` in the config file.
"""
import json
import math
import os
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass

from sparky.kbdlayout import OneEuro

RUNTIME = os.environ.get('XDG_RUNTIME_DIR') or '/tmp'
SOCKET = os.path.join(RUNTIME, 'sparky-mouse.sock')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNIT = 'sparky-mouse'

GESTURES = ('rightclick', 'scroll', 'grab', 'throw', 'swipe', 'zoom', 'palms')

# The part of the camera picture (mirrored, as fractions) that is stretched over the whole screen: what a hand
# comfortably reaches without the arm moving much.
REGION = (0.22, 0.78, 0.18, 0.66)

# How long a pose must be seen before it counts (seconds). A fist waits longest: it moves things.
SETTLE = {'point': 0.1, 'two': 0.2, 'open': 0.15, 'fist': 0.35, 'other': 0.12}
GRACE = 0.3             # a hand lost for less than this keeps its place
RADIUS = 0.016          # of the screen's width: the pointer staying this close is holding still
REARM = 0.035           # ... and this far from the last click (or from where it appeared) arms the next
RING_AFTER = 0.25       # the progress ring shows after holding still this long
# The thumb stuck out, for a right click. Each is a pair: to count as out, and (looser) to go on counting, so a
# thumb near the line does not flicker. Sizes are of the palm. A relaxed thumb beside a pointing finger is about
# 0.3 to 0.7 from the index knuckle at 0 to 40 degrees to the finger; in an L it is over 1 and 60 to 90 degrees.
THUMB_REACH = (0.8, 0.68)       # thumb tip to the index knuckle
THUMB_ANGLE = (50, 40)          # degrees between the thumb (from its middle joint) and the index finger
THUMB_STRAIGHT = (0.92, 0.85)   # a bent thumb is not stuck out
THUMB_SETTLE = 0.15             # seconds the thumb must stay out, or in, before it counts
SCROLL_STEP = 0.032     # of the picture's height: finger travel for one wheel notch
ZOOM_STEP = 1.18        # the distance between the hands growing or shrinking by this is one zoom step
SWIPE_TIME = 0.35       # a swipe covers SWIPE_TRAVEL of the picture's width within this long
SWIPE_TRAVEL = 0.2
SWIPE_REST = 0.8        # no second swipe sooner than this, nor before the hand has slowed down
PALMS_HOLD = 1.5        # both palms open and still this long closes the mouse
DRAG_START = 0.02       # of the screen's width: a fist must travel this far before the window moves
THROW_SPEED = 0.9       # screen widths a second at release that counts as a throw


def d(lm, a, b, aspect):
    return math.hypot((lm[a][0] - lm[b][0]) * aspect, lm[a][1] - lm[b][1])


def extended(lm, mcp, pip, tip, aspect=4 / 3):
    return d(lm, 0, tip, aspect) > d(lm, 0, pip, aspect) * 1.12 and d(lm, 0, tip, aspect) > d(lm, 0, mcp, aspect) * 1.4


def pose(lm, aspect=4 / 3):
    """point, two, open, fist or other. The thumb is ignored: nothing here is pinched."""
    up = [extended(lm, m, m + 1, m + 3, aspect) for m in (5, 9, 13, 17)]        # index, middle, ring, little
    if up == [True, False, False, False]:
        return 'point'
    if up == [True, True, False, False]:
        return 'two'
    if up[:3] == [True, True, True]:
        return 'open'
    # a fist is all four tips folded back to the palm, not merely "not clearly extended"
    if not any(up) and all(d(lm, 0, m + 3, aspect) < d(lm, 0, m, aspect) * 1.35 for m in (5, 9, 13, 17)):
        return 'fist'
    return 'other'


def thumb_out(lm, aspect=4 / 3, was=False):
    """Is the thumb stuck out from a pointing hand (an L)? `was`: it counted as out a moment ago."""
    k = 1 if was else 0
    # palm length, or its width where the length is foreshortened by a tilted hand
    palm = max(d(lm, 0, 9, aspect), 1.15 * d(lm, 5, 17, aspect), 1e-6)
    if d(lm, 4, 5, aspect) < THUMB_REACH[k] * palm:
        return False
    bones = d(lm, 2, 3, aspect) + d(lm, 3, 4, aspect)
    if d(lm, 2, 4, aspect) < THUMB_STRAIGHT[k] * bones:
        return False
    tx, ty = (lm[4][0] - lm[2][0]) * aspect, lm[4][1] - lm[2][1]
    ix, iy = (lm[8][0] - lm[5][0]) * aspect, lm[8][1] - lm[5][1]
    angle = math.degrees(math.atan2(abs(tx * iy - ty * ix), tx * ix + ty * iy))
    return angle >= THUMB_ANGLE[k]


def mirrored(p):
    """The camera sees you from the front: your right is the picture's left."""
    return 1.0 - p[0], p[1]


@dataclass
class Action:
    kind: str           # move | click | grab | drag | drop | scroll | swipe | zoom | close
    x: float = 0.0      # move/click/grab: where; drag: how far since the grab; scroll: notches
    y: float = 0.0
    value: str = ''     # click: '' (left) | right;  drop: '' | left | right | up | down;  swipe: next | prev;  zoom: in | out


class Engine:
    def __init__(self, screen=(0, 0, 1920, 1080), dwell=0.9, gestures=GESTURES, natural=True, region=REGION):
        self.screen, self.dwell, self.region = tuple(screen), dwell, region
        self.gestures = {g for g in gestures if g in GESTURES}
        self.natural = natural          # scroll as on a touch screen: the page follows the fingers
        self.x, self.y = screen[0] + screen[2] / 2, screen[1] + screen[3] / 2
        self.reset()

    def reset(self):
        """Forget the hand. Anything under way ends where it is (a grabbed window is simply let go)."""
        self.mode, self.raw, self.raw_since = 'none', 'none', 0.0
        self.seen = -1e9
        self.palm = None                # where the followed hand's palm last was (mirrored picture)
        self.history = []               # (time, x, y) of the pointer while pointing
        self.fx = self.fy = None
        self.grabbing = self.dragged = False
        self.grab_from = None
        self.track = []                 # (time, x, y) of the palm, for swipes and throws
        self.swiped, self.swipe_ready = -1e9, True
        self.scroll_ref = None
        self.zoom_ref, self.two_since, self.two_kind, self.palms_still = None, 0.0, None, None
        self.armed, self.anchor, self.since, self.progress = False, None, 0.0, 0.0
        self.thumb = self.thumb_raw = False     # the thumb stuck out: what counts, and what is seen
        self.thumb_since = 0.0

    # -- geometry -------------------------------------------------------------------------------
    def to_screen(self, p, clamp=True):
        """A mirrored picture position to screen pixels."""
        x0, x1, y0, y1 = self.region
        u, v = (p[0] - x0) / (x1 - x0), (p[1] - y0) / (y1 - y0)
        if clamp:
            u, v = min(1.0, max(0.0, u)), min(1.0, max(0.0, v))
        sx, sy, w, h = self.screen
        return sx + u * (w - 1 if clamp else w), sy + v * (h - 1 if clamp else h)

    def near(self, a, b, share):
        return math.hypot(a[0] - b[0], a[1] - b[1]) <= share * self.screen[2]

    def disarm(self):
        """Whatever the pointer rests on now is not clicked until it has moved away."""
        self.armed, self.anchor, self.progress = False, (self.x, self.y), 0.0

    # -- one tick -------------------------------------------------------------------------------
    def update(self, hands, now, aspect=4 / 3):
        """`hands`: a list of 21 (x, y) landmarks in picture fractions, unmirrored. -> (view, actions)."""
        actions = []
        if not hands:
            if now - self.seen > GRACE and self.mode != 'none':
                if self.grabbing:
                    actions.append(Action('drop'))          # lost, not thrown
                self.reset()
            self.progress = 0.0
            return self.view(0), actions
        if now - self.seen > GRACE:
            if self.grabbing:               # a stalled loop: still say that the fist is gone
                actions.append(Action('drop'))
            self.reset()
        self.seen = now
        poses = [pose(h, aspect) for h in hands]
        if len(hands) >= 2 and self.two_hands(hands[:2], poses[:2], now, aspect, actions):
            return self.view(len(hands)), actions
        self.two_kind, self.zoom_ref, self.palms_still = None, None, None
        if self.mode in ('zoom', 'palms'):
            self.mode, self.raw = 'none', 'none'
            self.disarm()
        # follow the hand we were following, else the biggest
        palms = [mirrored(h[9]) for h in hands]
        if self.palm:
            i = min(range(len(hands)), key=lambda i: math.dist(palms[i], self.palm))
        else:
            i = max(range(len(hands)), key=lambda i: d(hands[i], 0, 9, aspect))
        self.one_hand(hands[i], poses[i], palms[i], now, aspect, actions)
        return self.view(len(hands)), actions

    def two_hands(self, hands, poses, now, aspect, actions):
        """Zoom and the closing palms. True when the two hands are doing one of these."""
        if all(p in ('point', 'two') for p in poses) and 'zoom' in self.gestures:
            kind = 'zoom'
        elif all(p == 'open' for p in poses) and 'palms' in self.gestures:
            kind = 'palms'
        else:
            return False
        if kind != self.two_kind:
            self.two_kind, self.two_since, self.zoom_ref, self.palms_still = kind, now, None, None
        if self.grabbing:
            actions.append(Action('drop'))
            self.grabbing = False
        self.disarm()
        self.track, self.scroll_ref = [], None
        if kind == 'zoom':
            self.mode, self.raw = 'zoom', 'none'
            span = math.hypot((hands[0][8][0] - hands[1][8][0]) * aspect, hands[0][8][1] - hands[1][8][1])
            if now - self.two_since >= 0.3:
                if self.zoom_ref is None:
                    self.zoom_ref = max(span, 0.05)
                elif span > self.zoom_ref * ZOOM_STEP:
                    actions.append(Action('zoom', value='in'))
                    self.zoom_ref *= ZOOM_STEP
                elif span < self.zoom_ref / ZOOM_STEP:
                    actions.append(Action('zoom', value='out'))
                    self.zoom_ref /= ZOOM_STEP
        else:
            self.mode, self.raw = 'palms', 'none'
            at = sorted(mirrored(h[9]) for h in hands)
            if self.palms_still is None or any(math.dist(a, b) > 0.05 for a, b in zip(at, self.palms_still[0])):
                self.palms_still = (at, now)
            self.progress = min(1.0, (now - self.palms_still[1]) / PALMS_HOLD)
            if self.progress >= 1.0:
                actions.append(Action('close'))
                self.palms_still = (at, now + 1e6)          # once
                self.progress = 0.0
        return True

    def one_hand(self, lm, raw, palm, now, aspect, actions):
        self.palm = palm
        if raw != self.raw:
            self.raw, self.raw_since = raw, now
        if raw != self.mode and now - self.raw_since >= SETTLE[raw]:
            self.enter(raw, now, actions)
        self.progress = 0.0
        if raw != self.mode:            # changing pose: nothing moves, and no countdown carries over
            if self.mode == 'point':
                self.since = now
            return
        if raw == 'point':
            self.thumbed(lm, now, aspect)
            self.point(lm, now, actions)
        elif raw == 'two':
            self.scroll(lm, now, actions)
        elif raw == 'fist':
            self.drag(palm, now, actions)
        elif raw == 'open':
            self.swipe(palm, now, actions)

    def enter(self, pose_name, now, actions):
        if self.mode == 'fist' and self.grabbing:
            actions.append(Action('drop', value=self.thrown()))
            self.grabbing = False
        self.mode = pose_name
        self.track, self.scroll_ref = [], None
        if pose_name == 'point':
            self.fx, self.fy = None, None
            self.history = []
            self.thumb = self.thumb_raw = False
            self.disarm()
            self.anchor = None          # set at the first position of this spell
        elif pose_name == 'fist' and 'grab' in self.gestures:
            # Curling the fingers drags the fingertip down: grab what was pointed at a moment before.
            then = now - SETTLE['fist'] - 0.2
            before = [p for p in self.history if p[0] <= then]
            if before:
                self.x, self.y = before[-1][1], before[-1][2]
                actions.append(Action('move', self.x, self.y))
            self.grabbing, self.dragged, self.grab_from = True, False, self.to_screen(self.palm, clamp=False)
            actions.append(Action('grab', self.x, self.y))

    def thumbed(self, lm, now, aspect):
        """Left or right click. A change of thumb that lasts starts the countdown again."""
        if 'rightclick' not in self.gestures:
            return
        seen = thumb_out(lm, aspect, was=self.thumb)
        if seen != self.thumb_raw:
            self.thumb_raw, self.thumb_since = seen, now
        if seen != self.thumb and now - self.thumb_since >= THUMB_SETTLE:
            self.thumb, self.since = seen, now

    def point(self, lm, now, actions):
        tip = mirrored(lm[8])
        x, y = self.to_screen(tip)
        if self.fx is None:
            self.fx, self.fy = OneEuro(mincutoff=1.2, beta=0.012), OneEuro(mincutoff=1.2, beta=0.012)
        x, y = self.fx(x, now), self.fy(y, now)
        if math.hypot(x - self.x, y - self.y) >= 1.5:      # do not fight a real mouse over jitter
            self.x, self.y = x, y
            actions.append(Action('move', x, y))
        self.history = [p for p in self.history if now - p[0] < 1.5] + [(now, self.x, self.y)]
        here = (self.x, self.y)
        if self.anchor is None:
            self.anchor, self.since, self.armed = here, now, False
        elif not self.armed:
            if not self.near(here, self.anchor, REARM):
                self.armed, self.anchor, self.since = True, here, now
        elif not self.near(here, self.anchor, RADIUS):
            self.anchor, self.since = here, now
        else:
            held = now - self.since
            if held >= self.dwell and self.thumb == self.thumb_raw:      # not while the thumb is on its way
                # where it has been resting lately, not where the countdown happened to begin
                last = [p for p in self.history if now - p[0] <= 0.3]
                actions.append(Action('click', sum(p[1] for p in last) / len(last), sum(p[2] for p in last) / len(last),
                                      'right' if self.thumb else ''))
                self.armed = False
            elif held >= RING_AFTER:
                self.progress = min(1.0, (held - RING_AFTER) / (self.dwell - RING_AFTER))

    def scroll(self, lm, now, actions):
        if 'scroll' not in self.gestures:
            return
        tips = mirrored(((lm[8][0] + lm[12][0]) / 2, (lm[8][1] + lm[12][1]) / 2))
        if self.scroll_ref is None:
            self.scroll_ref = tips
            return
        dx, dy = tips[0] - self.scroll_ref[0], tips[1] - self.scroll_ref[1]
        axis = 1 if abs(dy) >= abs(dx) * 0.8 else 0       # one direction at a time, up and down preferred
        notches = int((dy if axis else dx) / SCROLL_STEP)
        if notches:
            ref = list(self.scroll_ref)
            ref[axis] += notches * SCROLL_STEP
            ref[1 - axis] = tips[1 - axis]
            self.scroll_ref = tuple(ref)
            wheel = max(-4, min(4, notches)) * (-1 if self.natural else 1)
            actions.append(Action('scroll', 0 if axis else wheel, wheel if axis else 0))

    def drag(self, palm, now, actions):
        if not self.grabbing:
            return
        x, y = self.to_screen(palm, clamp=False)
        self.track = [p for p in self.track if now - p[0] < 0.3] + [(now, x, y)]
        dx, dy = x - self.grab_from[0], y - self.grab_from[1]
        if not self.dragged and math.hypot(dx, dy) < DRAG_START * self.screen[2]:
            return
        self.dragged = True
        actions.append(Action('drag', dx, dy))

    def thrown(self):
        """The direction the window was moving in when it was let go, if fast enough."""
        if 'throw' not in self.gestures or not self.dragged or len(self.track) < 3:
            return ''
        (t0, x0, y0), (t1, x1, y1) = self.track[0], self.track[-1]
        dt = t1 - t0
        if dt < 0.1:
            return ''
        vx, vy = (x1 - x0) / dt / self.screen[2], (y1 - y0) / dt / self.screen[2]
        if math.hypot(vx, vy) < THROW_SPEED:
            return ''
        if abs(vx) > abs(vy):
            return 'right' if vx > 0 else 'left'
        return 'down' if vy > 0 else 'up'

    def swipe(self, palm, now, actions):
        if 'swipe' not in self.gestures:
            return
        self.track = [p for p in self.track if now - p[0] <= SWIPE_TIME] + [(now, palm[0], palm[1])]
        dx, dy = palm[0] - self.track[0][1], palm[1] - self.track[0][2]
        if not self.swipe_ready:
            if now - self.swiped >= SWIPE_REST and now - self.track[0][0] >= 0.2 and math.hypot(dx, dy) < 0.06:
                self.swipe_ready = True
                self.track = []
        elif abs(dx) >= SWIPE_TRAVEL and abs(dy) < abs(dx) * 0.6:
            actions.append(Action('swipe', value='next' if dx > 0 else 'prev'))
            self.swiped, self.swipe_ready = now, False

    def view(self, hands):
        return {'x': round(self.x), 'y': round(self.y), 'mode': self.mode, 'p': round(self.progress, 3),
                'right': self.mode == 'point' and self.thumb, 'armed': self.armed, 'grabbing': self.grabbing, 'hands': hands}


# -- the command line ----------------------------------------------------------------------------
def request(msg, path=SOCKET, timeout=5):
    """Send one message to the running mouse; its reply, or None when there is none running."""
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(timeout)
    try:
        s.connect(path)
        s.sendall((json.dumps(msg) + '\n').encode())
        return json.loads(s.makefile('r').readline())
    except (OSError, ValueError):
        return None
    finally:
        s.close()


def preflight():
    """Why it cannot run, in words for the person, or None."""
    from sparky.kbd import IR, MODEL, RGB
    if os.environ.get('SPARKY_MOUSE_SIM'):
        return None
    if not os.path.isfile(MODEL) or not os.path.exists(os.path.join(ROOT, '.venv-kbd', 'bin', 'python')):
        return 'hand tracking is not installed: run ./install.sh'
    if not os.path.exists(RGB['device']) and not os.path.exists(IR['device']):
        return 'there is no camera'
    return None


def spawn():
    """Start the mouse, detached from whoever asked (it outlives the assistant's session)."""
    env = {k: os.environ[k] for k in ('DISPLAY', 'XAUTHORITY', 'WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR',
                                      'XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'XDG_DATA_HOME',
                                      'SPARKY_MOUSE_SIM', 'SPARKY_MOUSE_DRY') if os.environ.get(k)}
    args = ['/usr/bin/python3', '-m', 'sparky.mouseapp']
    if shutil.which('systemd-run'):
        got = subprocess.run(['systemd-run', '--user', '--collect', '--quiet', f'--unit={UNIT}',
                              f'--working-directory={ROOT}', *[f'--setenv={k}={v}' for k, v in env.items()], *args],
                             capture_output=True, text=True, timeout=10)
        if got.returncode == 0:
            return
    with open(os.path.join(RUNTIME, 'sparky-mouse.log'), 'ab') as log:      # no user systemd: detach by hand
        subprocess.Popen(args, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)


def client(action='open'):
    """`sparky mouse [--close]`: returns (exit code, text). Returns at once."""
    if action == 'close':
        reply = request({'cmd': 'close'})
        return 0, reply.get('text', '') if reply else 'the hand mouse is not on'
    reply = request({'cmd': action})
    if reply is None:
        if action == 'status':
            return 0, 'the hand mouse is off'
        problem = preflight()
        if problem:
            return 1, problem
        spawn()
        give_up = time.monotonic() + 10
        while reply is None and time.monotonic() < give_up:
            time.sleep(0.1)
            reply = request({'cmd': 'open'})
        if reply is None:
            return 1, f'the hand mouse did not start (journalctl --user -u {UNIT})'
    return (0 if reply.get('ok') else 1), reply.get('text', '')
