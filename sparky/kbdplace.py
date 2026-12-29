"""Where the on-screen keyboard goes: a pure function of the screen and of what the person is typing into.

Everything is in logical screen pixels, as (x, y, w, h). The keyboard only ever moves and changes size:
fingertips are tracked in keyboard units (sparky/kbdlayout.py), so a key is as easy to hit wherever and however
large it is drawn, and a smaller one only reads worse.
"""

PLACES = ('top', 'bottom', 'left', 'right', 'middle')

# The widget's shape, the same numbers as extension/sparky@iron-mind.ai/keyboard.js (tests compare them):
# the panel has a PAD margin round the keys (a fraction of its width) and a BAND above them for the readout.
PAD = 0.012
BAND = 0.17
ASPECT = 3.0

TOP_BAR = 40                # pixels kept clear for the shell's panel
EDGE = 16                   # ... and at the sides
BOTTOM = 28
MAX_WIDTH = 1600
SIDE_WIDTH = 960            # left and right: at most half the screen, so there is room beside it
MIN_WIDTH = 640             # shrunk no further than this to get out of the way
BIG = 0.5                   # a window over this fraction of the screen cannot usefully be avoided


def height(width, aspect=ASPECT):
    """The height of the whole widget at this width."""
    return width * ((1 - 2 * PAD) / aspect * (1 + BAND) + 2 * PAD)


def full_width(place, monitor, aspect=ASPECT):
    _, _, mw, mh = monitor
    w = min(mw * 0.5, SIDE_WIDTH) if place in ('left', 'right') else min(mw * 0.88, MAX_WIDTH)
    tallest = mh - TOP_BAR - BOTTOM
    return min(w, mw - 2 * EDGE, w * tallest / height(w, aspect))


def box(place, width, monitor, aspect=ASPECT):
    mx, my, mw, mh = monitor
    w, h = width, height(width, aspect)
    x = {'left': mx + EDGE, 'right': mx + mw - EDGE - w}.get(place, mx + (mw - w) / 2)
    if place == 'top':
        y = my + TOP_BAR
    elif place == 'bottom':
        y = my + mh - BOTTOM - h
    else:
        y = my + TOP_BAR + (mh - TOP_BAR - BOTTOM - h) / 2
    return round(x), round(y), round(w), round(h)


def overlap(a, b):
    """How much of `a` is under `b`, 0..1."""
    if not a or a[2] <= 0 or a[3] <= 0:
        return 0.0
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return max(0, w) * max(0, h) / (a[2] * a[3])


def fit(place, monitor, targets, aspect=ASPECT):
    """The box at `place`: full size, or as large as still leaves the targets visible. Returns (cost, box); the cost
    is how much of each target is covered, most important first. Where no size clears them it stays full size."""
    full = full_width(place, monitor, aspect)
    least = min(full, MIN_WIDTH)
    widths = [full - i * 8 for i in range(int((full - least) // 8) + 1)] + [least]

    def cost(w):
        return tuple(round(overlap(t, box(place, w, monitor, aspect)), 3) for t in targets)

    best = min(widths, key=lambda w: (cost(w) != (0.0,) * len(targets), -w))
    if any(cost(best)):
        # Nothing clears everything: keep the first target (the text field) clear if some size does.
        best = min(widths, key=lambda w: (cost(w)[:1] != (0.0,), -w))
        if cost(best)[:1] != (0.0,):
            best = full
    return cost(best), box(place, best, monitor, aspect)


def targets_for(monitor, window=None, field=None):
    """What must stay visible, most important first: the line being typed on, then a window small enough to clear."""
    out = []
    if field and field[2] * field[3] <= BIG * monitor[2] * monitor[3]:       # a whole-screen editor says nothing
        out.append(tuple(field))
    if window and window[2] * window[3] <= BIG * monitor[2] * monitor[3]:
        out.append(tuple(window))
    return out


def choose(place, monitor, window=None, field=None, aspect=ASPECT):
    """(place, box) for the keyboard. `place` is one of PLACES or 'auto'. With nothing known to avoid, or a window
    that fills the screen and no text field found in it, auto means the bottom."""
    targets = targets_for(monitor, window, field)
    if place != 'auto':
        return place, fit(place, monitor, targets, aspect)[1]
    if not targets:
        return 'bottom', fit('bottom', monitor, [], aspect)[1]
    order = ('bottom', 'top', 'right', 'left', 'middle')
    found = {p: fit(p, monitor, targets, aspect) for p in order}
    best = min(order, key=lambda p: (found[p][0], -found[p][1][2], order.index(p)))
    return best, found[best][1]
