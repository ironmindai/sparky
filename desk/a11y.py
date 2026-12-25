"""AT-SPI accessibility tree: the structured, clickable view of a window.

Under Wayland an application does not know where its window is on screen,
so the extents AT-SPI reports are relative to the window. `Origin` maps them
into logical screen pixels using the compositor's geometry for that window.
"""
import time

import gi

gi.require_version('Atspi', '2.0')
from gi.repository import Atspi, GLib  # noqa: E402

R = Atspi.Role
S = Atspi.StateType


def _roles(*names):
    return {getattr(R, n) for n in names if hasattr(R, n)}


INTERACTIVE = _roles(
    'PUSH_BUTTON', 'BUTTON', 'TOGGLE_BUTTON', 'CHECK_BOX', 'RADIO_BUTTON', 'SWITCH',
    'MENU', 'MENU_ITEM', 'CHECK_MENU_ITEM', 'RADIO_MENU_ITEM', 'TEAROFF_MENU_ITEM',
    'COMBO_BOX', 'ENTRY', 'PASSWORD_TEXT', 'SPIN_BUTTON', 'SLIDER', 'LINK',
    'PAGE_TAB', 'LIST_ITEM', 'TREE_ITEM', 'TABLE_CELL', 'TABLE_COLUMN_HEADER',
    'TABLE_ROW_HEADER', 'COLUMN_HEADER', 'ROW_HEADER', 'TERMINAL', 'ICON',
    'PUSH_BUTTON_MENU', 'DATE_EDITOR', 'COLOR_CHOOSER', 'AUTOCOMPLETE',
    'EDITBAR', 'DOCUMENT_WEB', 'TABLE_ROW')
TEXTUAL = _roles(
    'LABEL', 'STATIC', 'HEADING', 'PARAGRAPH', 'TEXT', 'STATUS_BAR', 'ALERT',
    'NOTIFICATION', 'INFO_BAR', 'TOOL_TIP', 'CAPTION', 'TITLE_BAR', 'IMAGE',
    'PROGRESS_BAR', 'LEVEL_BAR', 'DIALOG', 'PAGE_TAB_LIST', 'MENU_BAR',
    'TOOL_BAR', 'SECTION', 'BLOCK_QUOTE', 'DESCRIPTION_VALUE', 'DESCRIPTION_TERM')
HAS_TEXT = _roles('ENTRY', 'PASSWORD_TEXT', 'TEXT', 'TERMINAL', 'PARAGRAPH',
                  'SPIN_BUTTON', 'EDITBAR', 'AUTOCOMPLETE', 'DOCUMENT_TEXT')
HAS_VALUE = _roles('SLIDER', 'SPIN_BUTTON', 'PROGRESS_BAR', 'LEVEL_BAR', 'SCROLL_BAR')
CLIPPERS = _roles('SCROLL_PANE', 'VIEWPORT')


class Stale(Exception):
    """A saved element reference no longer matches the live UI."""


def init():
    Atspi.init()
    # A hung application must not hang us.
    Atspi.set_timeout(1500, 4000)


def _safe(fn, default=None):
    try:
        return fn()
    except GLib.Error:
        return default


def _rect(acc, ctype=Atspi.CoordType.WINDOW):
    e = _safe(lambda: acc.get_extents(ctype))
    return (e.x, e.y, e.width, e.height) if e else (0, 0, 0, 0)


def apps():
    desktop = Atspi.get_desktop(0)
    for i in range(desktop.get_child_count()):
        app = _safe(lambda i=i: desktop.get_child_at_index(i))
        if app is not None:
            yield app


def frames():
    """Every top-level accessible: (app, index, frame)."""
    for app in apps():
        for i in range(_safe(app.get_child_count, 0)):
            frame = _safe(lambda i=i: app.get_child_at_index(i))
            if frame is not None:
                yield app, i, frame


def describe_frame(app, index, frame):
    states = _safe(frame.get_state_set)
    return {
        'app': _safe(app.get_name, '') or '',
        'pid': _safe(app.get_process_id, 0),
        'index': index,
        'name': _safe(frame.get_name, '') or '',
        'role': _safe(frame.get_role_name, ''),
        'active': bool(states and states.contains(S.ACTIVE)),
        'showing': bool(states and states.contains(S.SHOWING)),
        'rect': _rect(frame),
    }


def find_frame(win=None, app_name=None):
    """Locate the accessible frame for a compositor window (or the active one).

    Returns (app, index, frame, info) or None if the app exposes no tree.
    """
    best, best_score = None, 0
    for app, index, frame in frames():
        info = describe_frame(app, index, frame)
        if app_name is not None:
            score = 2 if info['app'].lower() == app_name.lower() else 0
            score += info['showing'] and score > 0
        elif win is None:
            score = 3 * info['active'] + (info['active'] and info['showing'])
        else:
            if info['pid'] == win['pid']:
                score = 2
            elif info['name'] and info['name'] == win['title']:
                score = 1
            else:
                continue
            score += 4 * (info['name'] == win['title'])
            score += 2 * (info['active'] == win['focus'])
            _, _, w, h = info['rect']
            if w and (abs(w - win['frame']['w']) <= 2 or abs(w - win['buffer']['w']) <= 2):
                score += 1
            score += info['showing']
        if score > best_score:
            best, best_score = (app, index, frame, info), score
    return best


class Origin:
    """Maps AT-SPI extents to logical screen pixels.

    Wayland clients only know window-relative positions (GTK4 reports every
    screen position as 0,0), so we read WINDOW extents and add the
    compositor's origin for that window. X11 clients and the shell itself
    report true screen positions.
    """

    def __init__(self, ax=0, ay=0, rx=0, ry=0, k=1.0, known=True, screen=False):
        self.ax, self.ay, self.rx, self.ry, self.k = ax, ay, rx, ry, k
        self.known, self.screen = known, screen

    @property
    def ctype(self):
        return Atspi.CoordType.SCREEN if self.screen else Atspi.CoordType.WINDOW

    def rect(self, acc):
        return self.to_screen(_rect(acc, self.ctype))

    @classmethod
    def absolute(cls):
        """For trees that already report screen coordinates (gnome-shell)."""
        return cls(screen=True)

    @classmethod
    def for_frame(cls, frame, win):
        if win is None:
            # No compositor geometry: only X11 clients can be placed.
            ax, ay, _, _ = _rect(frame, Atspi.CoordType.SCREEN)
            return cls(known=bool(ax or ay), screen=True)
        screen = win['client'] == 'x11'
        ax, ay, aw, ah = _rect(frame, Atspi.CoordType.SCREEN if screen else Atspi.CoordType.WINDOW)
        if aw <= 0 or ah <= 0:
            return cls(0, 0, win['frame']['x'], win['frame']['y'], screen=screen)
        # Toolkits differ on whether the frame includes its shadow margin:
        # pick the compositor rect whose size matches. Wayland clients are
        # always in logical pixels; X11 clients may be unscaled, so derive
        # their scale from the width.
        best = None
        for key in ('frame', 'buffer'):
            r = win[key]
            k = r['w'] / aw if screen else 1.0
            err = abs(r['w'] - aw * k) + abs(r['h'] - ah * k)
            if best is None or err < best[0] - 0.5:
                best = (err, r, k)
        _, r, k = best
        return cls(ax, ay, r['x'], r['y'], k, screen=screen)

    def to_screen(self, rect):
        x, y, w, h = rect
        return (round(self.rx + (x - self.ax) * self.k), round(self.ry + (y - self.ay) * self.k),
                round(w * self.k), round(h * self.k))

    def as_dict(self):
        return {'ax': self.ax, 'ay': self.ay, 'rx': self.rx, 'ry': self.ry,
                'k': self.k, 'known': self.known, 'screen': self.screen}


def _state_flags(role, states):
    flags = []
    if states.contains(S.FOCUSED):
        flags.append('focused')
    if states.contains(S.CHECKED):
        flags.append('checked')
    if states.contains(S.PRESSED):
        flags.append('pressed')
    if states.contains(S.SELECTED):
        flags.append('selected')
    if states.contains(S.EXPANDABLE):
        flags.append('expanded' if states.contains(S.EXPANDED) else 'collapsed')
    if states.contains(S.EDITABLE):
        flags.append('editable')
    if not (states.contains(S.SENSITIVE) or states.contains(S.ENABLED)):
        flags.append('disabled')
    return flags


def _text(acc, limit):
    iface = _safe(acc.get_text_iface)
    if iface is None:
        return ''
    n = _safe(lambda: Atspi.Text.get_character_count(iface), 0)
    if not n:
        return ''
    if n > limit:  # keep the tail: for terminals and logs that is the live part
        return '…' + (_safe(lambda: Atspi.Text.get_text(iface, n - limit, n), '') or '')
    return _safe(lambda: Atspi.Text.get_text(iface, 0, n), '') or ''


def _value(acc):
    iface = _safe(acc.get_value_iface)
    if iface is None:
        return ''
    v = _safe(lambda: Atspi.Value.get_current_value(iface))
    return '' if v is None else f'{v:g}'


def snapshot(frame, origin, *, everything=False, max_nodes=300, max_depth=40,
             text_limit=160, clip=None, budget=10.0, fix_padding=False):
    """Walk a frame into a flat list of node dicts in document order.

    Only showing elements are visited. By default only interactive or named
    textual elements are kept, with anonymous containers collapsed.
    """
    nodes = []
    stats = {'visited': 0, 'truncated': False}
    deadline = time.monotonic() + budget

    def inside(rect, clip):
        if clip is None:
            return True
        x, y, w, h = rect
        cx, cy, cw, ch = clip
        return x < cx + cw and x + w > cx and y < cy + ch and y + h > cy

    def intersect(rect, clip):
        if clip is None:
            return rect
        x0, y0 = max(rect[0], clip[0]), max(rect[1], clip[1])
        x1 = min(rect[0] + rect[2], clip[0] + clip[2])
        y1 = min(rect[1] + rect[3], clip[1] + clip[3])
        return (x0, y0, max(0, x1 - x0), max(0, y1 - y0))

    def raw_rect(acc):
        return _rect(acc, origin.ctype)

    def padding(raw, child_raws):
        """Estimate a container's top-left padding from its children.

        GTK4 reports each widget relative to its parent's content box but
        sums those as if they were relative to the border box, so every
        padded ancestor shifts its descendants up and left by its padding.
        Where children span the container with a small even gap, that gap
        is the padding; a start- or end-aligned child shows up as a large
        or negative gap and is left alone.
        """
        boxes = [c for c in child_raws if c[2] > 0 and c[3] > 0]
        if not boxes or raw[2] <= 0 or raw[3] <= 0:
            return 0.0, 0.0
        out = []
        for axis in (0, 1):
            lead = min(c[axis] for c in boxes) - raw[axis]
            trail = raw[axis + 2] - (max(c[axis] + c[axis + 2] for c in boxes) - raw[axis])
            gap = trail - lead
            out.append(gap / 2 if lead >= 0 and 0 < gap <= 48 else 0.0)
        return out[0], out[1]

    def walk(acc, states, raw, path, depth, clip, off, is_root=False):
        if len(nodes) >= max_nodes or time.monotonic() > deadline or len(path) > max_depth:
            stats['truncated'] = True
            return
        stats['visited'] += 1
        role = _safe(acc.get_role)
        if role is None:
            return
        name = _safe(acc.get_name, '') or ''
        interactive = role in INTERACTIVE or states.contains(S.EDITABLE)
        keep = everything or interactive or (role in TEXTUAL and bool(name)) or \
            (states.contains(S.FOCUSED) and not is_root)
        child_depth = depth
        placed = None

        def place():
            nonlocal raw, placed
            if placed is None:
                if raw is None:
                    raw = raw_rect(acc)
                placed = origin.to_screen((raw[0] + off[0], raw[1] + off[1], raw[2], raw[3]))
            return placed

        if keep and not is_root:
            rect = place()
            if (rect[2] > 0 and rect[3] > 0 and inside(rect, clip)) or everything:
                node = {
                    'id': len(nodes) + 1,
                    'depth': depth,
                    'role': _safe(acc.get_role_name, '?'),
                    'name': name,
                    'flags': _state_flags(role, states),
                    'rect': rect,
                    'path': path,
                    'off': [off[0], off[1]],
                    'interactive': interactive,
                }
                if role in HAS_TEXT:
                    text = _text(acc, text_limit)
                    if text and text != name:
                        node['text'] = text
                if role in HAS_VALUE:
                    node['value'] = _value(acc)
                if not name:
                    desc = _safe(acc.get_description, '')
                    if desc:
                        node['desc'] = desc
                nodes.append(node)
                child_depth = depth + 1
        if role in CLIPPERS:
            own = place()
            if own[2] > 0 and own[3] > 0:
                clip = intersect(own, clip)
        limit = 40 if states.contains(S.MANAGES_DESCENDANTS) and not everything else 400
        count = _safe(acc.get_child_count, 0)
        if count > limit:
            stats['truncated'] = True
        children = []
        for i in range(min(count, limit)):
            child = _safe(lambda i=i: acc.get_child_at_index(i))
            if child is None:
                continue
            child_states = _safe(child.get_state_set)
            if child_states is None or not child_states.contains(S.SHOWING):
                continue
            children.append((i, child, child_states, raw_rect(child) if fix_padding else None))
        if fix_padding and children:
            place()
            px, py = padding(raw, [c[3] for c in children])
            off = (off[0] + px, off[1] + py)
        for i, child, child_states, child_raw in children:
            walk(child, child_states, child_raw, path + [i], child_depth, clip, off)

    root_states = _safe(frame.get_state_set)
    if root_states is not None:
        walk(frame, root_states, None, [], 0, clip, (0.0, 0.0), is_root=True)
    return nodes, stats


def format_node(node):
    parts = [f"{' ' * node['depth']}{node['id']} {node['role']}"]
    if node['name']:
        parts.append(_quote(node['name'], 80))
    elif node.get('desc'):
        parts.append('(' + node['desc'][:60] + ')')
    if node.get('text'):
        parts.append('=' + _quote(node['text'], 400))
    if node.get('value'):
        parts.append('=' + node['value'])
    if node['flags']:
        parts.append('[' + ','.join(node['flags']) + ']')
    x, y, w, h = node['rect']
    parts.append(f'{x},{y} {w}x{h}')
    return ' '.join(parts)


def _quote(text, limit):
    text = ' '.join(text.split()) if limit <= 80 else text.replace('\n', '⏎')
    if len(text) > limit:
        text = text[:limit - 1] + '…'
    return '"' + text + '"'


def resolve(root, path, role=None, name=None):
    """Follow a saved child-index path from a frame, verifying the target."""
    acc = root
    for i in path:
        acc = _safe(lambda acc=acc, i=i: acc.get_child_at_index(i))
        if acc is None:
            raise Stale('element is gone; take a fresh `desk tree` or `desk shot --marks`')
    if role is not None and _safe(acc.get_role_name) != role:
        raise Stale('the UI changed since the last snapshot; take a fresh one')
    if name is not None and (_safe(acc.get_name, '') or '') != name:
        raise Stale('the UI changed since the last snapshot; take a fresh one')
    return acc


def actions(acc):
    iface = _safe(acc.get_action_iface)
    if iface is None:
        return []
    n = _safe(lambda: Atspi.Action.get_n_actions(iface), 0)
    return [_safe(lambda i=i: Atspi.Action.get_action_name(iface, i), '') for i in range(n)]


def do_action(acc, name=None):
    names = actions(acc)
    if not names:
        raise LookupError('element exposes no actions; use `desk click` on it instead')
    if name is None:
        index = 0
    elif name in names:
        index = names.index(name)
    else:
        raise LookupError(f'no action {name!r}; available: {", ".join(names)}')
    Atspi.Action.do_action(acc.get_action_iface(), index)
    return names[index]


def set_text(acc, text):
    iface = _safe(acc.get_editable_text_iface)
    if iface is None:
        raise LookupError('element is not an editable text field')
    if not Atspi.EditableText.set_text_contents(iface, text):
        raise LookupError('the application refused the text')


def grab_focus(acc):
    iface = _safe(acc.get_component_iface)
    if iface is None or not Atspi.Component.grab_focus(iface):
        raise LookupError('element cannot take focus')


def rect_of(acc, origin, off=(0, 0)):
    x, y, w, h = _rect(acc, origin.ctype)
    return origin.to_screen((x + off[0], y + off[1], w, h))


def is_gtk4(app):
    name = _safe(app.get_toolkit_name, '') or ''
    version = _safe(app.get_toolkit_version, '') or ''
    return name == 'GTK' or (name.lower() == 'gtk' and version.startswith('4'))
