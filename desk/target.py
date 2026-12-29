"""Where the person is typing, as one line of JSON, for placing the on-screen keyboard (sparky/kbd.py).

    /usr/bin/python3 -m desk.target
    {"monitor": [x, y, w, h], "window": [x, y, w, h] | null, "field": [x, y, w, h] | null}

The monitor is the one with the focused window. The field is the line with the text cursor when the application
says where that is (AT-SPI), else the focused text field, else null. Nothing of what the field holds is read.
"""
import json
import sys
import time

from . import a11y, shell

DIALOG = (520, 420)         # a shell dialog (password, unlock) sits in the middle, about this size
DEADLINE = 1.5              # seconds spent looking for the text field


def rect(f):
    return [f['x'], f['y'], f['w'], f['h']]


def focused_text(root, deadline):
    """The focused accessible that takes text, or None. Depth first, visible branches only."""
    stack, seen = [root], 0
    while stack and seen < 3000 and time.monotonic() < deadline:
        acc = stack.pop()
        seen += 1
        states = a11y._safe(acc.get_state_set)
        if states is None:
            continue
        if states.contains(a11y.S.FOCUSED):
            role = a11y._safe(acc.get_role)
            if states.contains(a11y.S.EDITABLE) or role in (a11y.R.TERMINAL, a11y.R.PASSWORD_TEXT):
                return acc
        if acc is not root and not states.contains(a11y.S.SHOWING):
            continue
        for i in range(min(a11y._safe(acc.get_child_count, 0), 200)):
            child = a11y._safe(lambda i=i: acc.get_child_at_index(i))
            if child is not None:
                stack.append(child)
    return None


def caret_line(acc, origin, field):
    """The strip of the field around the text cursor, or the field itself when the cursor cannot be located."""
    try:
        text = acc.get_text_iface()
        offset = text.get_caret_offset()
        for i in (offset, offset - 1):
            if i < 0:
                continue
            e = text.get_character_extents(i, origin.ctype)
            if e.height > 0:
                _, y, _, h = origin.to_screen((e.x, e.y, e.width, e.height))
                if field[1] - h <= y <= field[1] + field[3]:
                    return [field[0], y - h, field[2], 3 * h]
    except Exception:       # no text interface, or an application that answers badly: the field will do
        pass
    return field


def find_field(win):
    a11y.init()
    found = a11y.find_frame(win)
    if not found:
        return None
    frame = found[2]
    acc = focused_text(frame, time.monotonic() + DEADLINE)
    if acc is None:
        return None
    origin = a11y.Origin.for_frame(frame, win)
    field = list(origin.rect(acc))
    if field[2] <= 0 or field[3] <= 0:
        return None
    return caret_line(acc, origin, field)


def target():
    info = shell.info()
    monitors = info['monitors']
    mon = next((m for m in monitors if m.get('primary')), monitors[0])
    out = {'monitor': rect(mon), 'window': None, 'field': None}
    if info.get('modal'):
        w, h = DIALOG
        out['window'] = [mon['x'] + (mon['w'] - w) // 2, mon['y'] + (mon['h'] - h) // 2, w, h]
        return out
    win = next((w for w in shell.windows() if w['id'] == info.get('focus') and w['type'] != 'desktop'), None)
    if win is None:
        return out
    mon = next((m for m in monitors if m['index'] == win['monitor']), mon)
    out.update(monitor=rect(mon), window=rect(win['frame']))
    print(json.dumps(out), flush=True)          # the window is enough if the application hangs below
    out['field'] = find_field(win)
    return out


if __name__ == '__main__':
    try:
        print(json.dumps(target()), flush=True)
    except Exception as e:
        print(f'desk.target: {e}', file=sys.stderr)
        sys.exit(1)
