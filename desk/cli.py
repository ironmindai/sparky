"""desk command line: see and drive the GNOME Wayland desktop.

Coordinates are logical screen pixels everywhere, the same space `desk tree`
and `desk windows` report. Element numbers come from the most recent
`desk tree` / `desk shot --marks` and stay valid until the UI changes.
"""
import argparse
import json
import os
import subprocess
import sys
import time

from . import __version__, keys, shell

STATE_DIR = os.path.join(os.environ.get('XDG_RUNTIME_DIR') or '/tmp', 'desk')
STATE_FILE = os.path.join(STATE_DIR, 'state.json')
CACHE_DIR = os.path.join(os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache'), 'desk')
TERMINALS = ('ptyxis', 'gnome-terminal', 'kgx', 'console', 'kitty', 'alacritty', 'foot',
             'xterm', 'konsole', 'tilix', 'terminator', 'wezterm', 'ghostty')
WIN_STATES = ('maximize', 'unmaximize', 'minimize', 'unminimize', 'fullscreen',
              'unfullscreen', 'above', 'unabove', 'raise')


KB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
                      'skill', 'desk', 'kb')
TOOLKIT_NOTES = {'GTK': 'gtk4', 'gtk': 'gtk3', 'Chromium': 'chromium', 'Qt': 'qt',
                 'clutter': None}


def app_note_path(win):
    """Where the notes for a window's application live (the file may not exist yet)."""
    slug = ''.join(c for c in (win['wm_class'] or win['app_id']).lower() if c.isalnum() or c in '._-')
    return os.path.join(KB_DIR, 'apps', (slug or 'unknown') + '.md')


def notes_hint(win):
    if win and os.path.exists(app_note_path(win)):
        print(f"notes exist for this app: desk notes -w {win['id']}")


class Fail(Exception):
    """An error to show the caller as-is."""


def note(msg):
    print(f'note: {msg}', file=sys.stderr)


# -- state --------------------------------------------------------------------
def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(**updates):
    os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
    state = load_state()
    state.update(updates)
    tmp = STATE_FILE + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(state, f)
    os.replace(tmp, STATE_FILE)


# -- windows ------------------------------------------------------------------
def real_windows():
    return [w for w in shell.windows() if w['type'] != 'desktop']


def pick_window(sel=None):
    """Resolve a selector (id, or text in title/class/app id) to a window.
    No selector means the focused window."""
    wins = real_windows()
    if not sel:
        for w in wins:
            if w['focus']:
                return w
        for w in wins:
            if w['visible'] and w['type'] == 'normal':
                return w
        raise Fail('no windows are open')
    for w in wins:
        if w['id'] == str(sel):
            return w
    needle = str(sel).casefold()
    hits = [w for w in wins if needle in w['title'].casefold()
            or needle in w['wm_class'].casefold() or needle in w['app_id'].casefold()]
    if not hits:
        listing = '\n'.join('  ' + format_window(w) for w in wins)
        raise Fail(f'no window matches {sel!r}. Open windows:\n{listing}')
    hits.sort(key=lambda w: (not w['visible'], w['type'] != 'normal'))
    return hits[0]


def format_window(w):
    f = w['frame']
    flags = [k for k in ('minimized', 'maximized', 'fullscreen') if w[k]]
    if not w['visible'] and not w['minimized']:
        flags.append(f"workspace {w['workspace']}")
    if w['type'] != 'normal':
        flags.append(w['type'])
    if w['client'] == 'x11':
        flags.append('x11')
    mark = '*' if w['focus'] else ' '
    extra = f" [{', '.join(flags)}]" if flags else ''
    return (f"{mark}{w['id']} {w['wm_class'] or '?'} \"{w['title'][:70]}\" "
            f"{f['x']},{f['y']} {f['w']}x{f['h']}{extra}")


def ensure_focused(win):
    """Bring a window forward so synthetic input lands on it."""
    if win is None or win['focus']:
        return
    shell.activate(win['id'])
    time.sleep(0.2)


def screen_bounds():
    mons = shell.info()['monitors']
    x0 = min(m['x'] for m in mons)
    y0 = min(m['y'] for m in mons)
    x1 = max(m['x'] + m['w'] for m in mons)
    y1 = max(m['y'] + m['h'] for m in mons)
    return (x0, y0, x1 - x0, y1 - y0)


# -- accessibility snapshot ---------------------------------------------------
def take_snapshot(window=None, app=None, everything=False, max_nodes=300, text_limit=160):
    from . import a11y
    a11y.init()
    win, clip = None, None
    have_shell = shell.available()
    if have_shell:
        clip = screen_bounds()
    if app:
        found = a11y.find_frame(app_name=app)
        if found and have_shell and app.lower() != 'gnome-shell':
            info = found[3]
            win = next((w for w in real_windows()
                        if w['pid'] == info['pid'] and w['title'] == info['name']), None)
    else:
        if have_shell:
            win = pick_window(window)
        elif window:
            raise Fail('selecting a window needs the Desk Bridge extension (see `desk doctor`)')
        found = a11y.find_frame(win)
    if not found:
        what = f'"{win["title"]}" ({win["wm_class"]})' if win else (app or 'the active window')
        raise Fail(
            f'{what} exposes no accessibility tree. Use `desk shot` and click by '
            'coordinates instead. Chromium/Electron apps expose one when started '
            'with --force-renderer-accessibility.')
    app_acc, index, frame, info = found
    if app and app.lower() == 'gnome-shell':
        origin = a11y.Origin.absolute()  # the shell reports true screen coordinates
    else:
        origin = a11y.Origin.for_frame(frame, win)
    if not origin.known:
        note('extension not loaded: coordinates are relative to the window, not the screen')
    nodes, stats = a11y.snapshot(frame, origin, everything=everything, max_nodes=max_nodes,
                                 text_limit=text_limit, clip=clip,
                                 fix_padding=a11y.is_gtk4(app_acc))
    save_state(snap={
        'pid': info['pid'], 'app': info['app'], 'index': index, 'frame': info['name'],
        'win': win['id'] if win else None, 'origin': origin.as_dict(),
        'gtk4': a11y.is_gtk4(app_acc),
        'nodes': {str(n['id']): {'path': n['path'], 'role': n['role'], 'name': n['name'],
                                 'rect': n['rect'], 'off': n['off']} for n in nodes},
    })
    return win, info, nodes, stats


def snapshot_header(win, info):
    if win:
        f = win['frame']
        return (f"window {win['id']} \"{win['title'][:80]}\" ({win['wm_class']}) "
                f"{f['x']},{f['y']} {f['w']}x{f['h']}{' focused' if win['focus'] else ''}")
    return f"{info['role']} \"{info['name'][:80]}\" ({info['app']})"


def resolve_ref(ref):
    """A saved element number -> (accessible, origin, node, window)."""
    from . import a11y
    snap = load_state().get('snap')
    if not snap or str(ref) not in snap['nodes']:
        raise Fail(f'no element {ref} in the last snapshot; run `desk tree` or `desk shot --marks`')
    node = snap['nodes'][str(ref)]
    a11y.init()
    root, fallback = None, None
    for app, index, frame in a11y.frames():
        if app.get_process_id() != snap['pid']:
            continue
        name = frame.get_name() or ''
        if index == snap['index'] and name == snap['frame']:
            root = frame
            break
        if name == snap['frame'] or index == snap['index']:
            fallback = fallback or frame
    root = root or fallback
    if root is None:
        raise Fail('the window from the last snapshot is gone; take a fresh one')
    try:
        acc = a11y.resolve(root, node['path'], node['role'], node['name'])
    except a11y.Stale as e:
        raise Fail(str(e))
    win = None
    if snap['win'] and shell.available():
        win = next((w for w in shell.windows() if w['id'] == snap['win']), None)
    origin = a11y.Origin.for_frame(root, win) if win else a11y.Origin(**snap['origin'])
    return acc, origin, node, win


def pointer_probe():
    """A callable giving the live pointer position, if the bridge is up."""
    return shell.pointer if shell.available() else None


def describe_node(node):
    return f"{node['role']} \"{node['name'][:50]}\"" if node['name'] else node['role']


# -- targets ------------------------------------------------------------------
def number(token):
    try:
        return float(token)
    except ValueError:
        raise Fail(f'expected a number, got {token!r}')


def point_from_ref(ref):
    from . import a11y
    acc, origin, node, win = resolve_ref(ref)
    x, y, w, h = a11y.rect_of(acc, origin, node.get('off', (0, 0)))
    if w <= 0 or h <= 0:
        raise Fail(f'element {ref} has no on-screen area right now')
    # GTK4 under-reports positions by any padding we could not infer, always
    # up and left, so aim slightly down-right of centre there.
    bias = min(6, w / 5, h / 5) if load_state().get('snap', {}).get('gtk4') else 0
    return (x + w / 2 + bias, y + h / 2 + bias), win, describe_node(node)


def image_to_screen(x, y):
    from .shot import View
    view = load_state().get('view')
    if not view:
        raise Fail('--img needs a previous `desk shot`')
    return View(**view).to_screen(x, y)


def parse_points(tokens, img=False, expect=1):
    """Tokens -> [((x, y), window_or_None, label)].

    Each point is an element number (`14`), `X,Y`, or two bare numbers `X Y`.
    """
    points = []
    i = 0
    bare_pairs = len(tokens) == 2 * expect and all(',' not in t for t in tokens)
    while i < len(tokens):
        tok = tokens[i]
        if ',' in tok:
            x, y = (number(v) for v in tok.split(',', 1))
            i += 1
        elif bare_pairs:
            x, y = number(tok), number(tokens[i + 1])
            i += 2
        else:
            points.append(point_from_ref(tok.lstrip('@#')))
            i += 1
            continue
        if img:
            x, y = image_to_screen(x, y)
        points.append(((x, y), None, f'{round(x)},{round(y)}'))
    if len(points) != expect:
        raise Fail(f'expected {expect} target(s): an element number, X,Y or X Y')
    return points


def mod_codes(spec):
    if not spec:
        return []
    out = []
    for m in spec.split('+'):
        if m.lower() not in keys.MODIFIERS:
            raise Fail(f'unknown modifier {m!r}')
        out.append(keys.MODIFIERS[m.lower()])
    return out


# -- commands: seeing ---------------------------------------------------------
def cmd_windows(args):
    wins = shell.windows() if args.all else real_windows()
    if args.json:
        print(json.dumps(wins, indent=1))
        return
    for w in wins:
        print(format_window(w))


def filter_nodes(nodes, grep=None, role=None):
    if grep:
        needle = grep.casefold()
        nodes = [n for n in nodes if needle in n['name'].casefold()
                 or needle in n.get('text', '').casefold() or needle in n.get('desc', '').casefold()]
    if role:
        nodes = [n for n in nodes if role.casefold() in n['role'].casefold()]
    return nodes


def cmd_tree(args):
    from . import a11y
    win, info, nodes, stats = take_snapshot(args.window, args.app, args.all, args.max, args.text)
    shown = filter_nodes(nodes, args.grep, args.role)
    if args.json:
        print(json.dumps({'window': win, 'frame': info, 'nodes': shown, **stats}, indent=1))
        return
    print(snapshot_header(win, info))
    notes_hint(win)
    flat = bool(args.grep or args.role)
    for n in shown:
        print(a11y.format_node({**n, 'depth': 0} if flat else n))
    if not shown and flat:
        print('(no matching elements)')
    elif not shown:
        print('(empty tree: this app publishes no elements. Use `desk shot` and click by '
              'coordinates; Chromium/Electron apps need --force-renderer-accessibility; '
              'for web pages prefer the browser extension.)')
    if stats['truncated']:
        print(f"… truncated at {len(nodes)} elements; narrow with --grep/--role or raise --max")


def cmd_shot(args):
    from . import a11y, mutter
    from .shot import draw_marks, render
    have_shell = shell.available()
    win = None
    if args.window is not None or args.marks:
        if have_shell:
            win = pick_window(args.window or None)
        elif args.window:
            raise Fail('selecting a window needs the Desk Bridge extension (see `desk doctor`)')
    nodes, legend_head = [], None
    if args.marks:
        win, info, nodes, stats = take_snapshot(args.window or None, None, False, args.max_marks)
        nodes = [n for n in nodes if n['interactive']]
        legend_head = snapshot_header(win, info)
    crop = args.window is not None and win is not None
    with mutter.Session(cursor=not args.no_cursor) as s:
        if win:
            f = win['frame']
            stream = s.stream_at(f['x'] + f['w'] / 2, f['y'] + f['h'] / 2)
        else:
            stream = s.streams[min(args.monitor, len(s.streams) - 1)]
        frame = s.frame(stream)
    region = (win['frame']['x'], win['frame']['y'], win['frame']['w'], win['frame']['h']) if crop else None
    img, view = render(frame, stream, region, args.max)
    if nodes:
        drawn = set(draw_marks(img, view, nodes))
        nodes = [n for n in nodes if n['id'] in drawn]
    path = os.path.abspath(args.output or os.path.join(CACHE_DIR, 'shot.png'))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path)
    save_state(view=view.as_dict())
    print(path)
    if abs(view.scale - 1) < 1e-6 and not (view.x or view.y):
        mapping = 'image pixels = screen coordinates'
    else:
        mapping = (f'screen = ({view.x},{view.y}) + image / {view.scale:.4f}; '
                   'or click with --img X Y')
    print(f'{img.width}x{img.height}, {mapping}')
    if crop and not win['focus']:
        note('that window is not focused and may be partly covered; `desk win activate` it first')
    if legend_head:
        print(legend_head)
        notes_hint(win)
        for n in nodes:
            print(a11y.format_node({**n, 'depth': 0}))
        if not nodes:
            print('(no interactive elements exposed)')


def cmd_pointer(args):
    x, y = shell.pointer()
    print(f'{round(x)},{round(y)}')


def cmd_clip(args):
    from . import mutter
    with mutter.Session(streams=False) as s:
        text = s.read_clipboard()
    if text is None:
        raise Fail('clipboard holds no text')
    sys.stdout.write(text)
    if text and not text.endswith('\n'):
        sys.stdout.write('\n')


# -- commands: pointer --------------------------------------------------------
def cmd_click(args):
    from . import mutter
    ((x, y), win, label), = parse_points(args.target, args.img)
    ensure_focused(win)
    count = 2 if args.double else 3 if args.triple else args.count
    with mutter.Session() as s:
        s.click(x, y, args.button, count, mod_codes(args.mods), pointer_probe())
    print(f"clicked {label} at {round(x)},{round(y)}")


def cmd_move(args):
    from . import mutter
    ((x, y), win, label), = parse_points(args.target, args.img)
    with mutter.Session() as s:
        s.move(x, y)
        time.sleep(args.hold)
    print(f'pointer at {round(x)},{round(y)}')


def cmd_drag(args):
    from . import mutter
    (a, win, la), (b, _, lb) = parse_points(args.points, args.img, expect=2)
    ensure_focused(win)
    with mutter.Session() as s:
        s.drag(a[0], a[1], b[0], b[1], args.button, pointer_probe())
    print(f'dragged {la} -> {lb}')


def densify(points, step):
    """Insert points so neighbours are at most `step` pixels apart."""
    out = [points[0]]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        n = max(1, int(max(abs(x1 - x0), abs(y1 - y0)) // step))
        out.extend((x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(1, n + 1))
    return out


def cmd_stroke(args):
    from . import mutter
    if args.points == ['-']:
        blocks = [b.split() for b in sys.stdin.read().replace(';', '\n\n').split('\n\n')]
    else:
        blocks = [args.points]
    strokes = []
    for tokens in blocks:
        pts = []
        for tok in tokens:
            if ',' not in tok:
                raise Fail(f'stroke points are X,Y pairs, got {tok!r}')
            x, y = (number(v) for v in tok.split(',', 1))
            pts.append(image_to_screen(x, y) if args.img else (x, y))
        if len(pts) == 1:
            pts.append(pts[0])
        if pts:
            strokes.append(densify(pts, args.step))
    if not strokes:
        raise Fail('no points given')
    focus_window_arg(args)
    probe = pointer_probe()
    with mutter.Session() as s:
        for pts in strokes:
            s.stroke(pts, args.button, args.delay / 1000, probe)
    print(f'drew {len(strokes)} stroke(s), {sum(len(p) for p in strokes)} points')


def cmd_scroll(args):
    from . import mutter
    target = None
    if args.target:
        ((x, y), win, _), = parse_points(args.target, args.img)
        ensure_focused(win)
        target = (x, y)
    with mutter.Session() as s:
        if target:
            s.move(*target)
            time.sleep(0.05)
        s.scroll(args.dx, args.dy)
    print(f'scrolled dx={args.dx} dy={args.dy}')


# -- commands: keyboard -------------------------------------------------------
def current_layout():
    """(current input source id, all source ids)."""
    try:
        info = shell.info()
        return info['input_source'], info['input_sources']
    except shell.Unavailable:
        pass
    from gi.repository import Gio
    settings = Gio.Settings.new('org.gnome.desktop.input-sources')
    sources = [s[1] for s in settings.get_value('sources').unpack()]
    mru = [s[1] for s in settings.get_value('mru-sources').unpack()]
    return (mru or sources or ['us'])[0], sources


def focus_window_arg(args):
    if getattr(args, 'window', None):
        ensure_focused(pick_window(args.window))


def paste_combo(spec=None):
    if spec:
        return keys.parse_combo(spec)
    try:
        win = pick_window()
        if any(t in win['wm_class'].casefold() for t in TERMINALS):
            return keys.parse_combo('ctrl+shift+v')
    except (shell.Unavailable, Fail):
        pass
    return keys.parse_combo('ctrl+v')


def cmd_type(args):
    from . import mutter
    text = sys.stdin.read() if args.text == ['-'] else ' '.join(args.text)
    focus_window_arg(args)
    layout, sources = current_layout()
    use_keys = not args.paste and keys.typable(text)
    restore = None
    if use_keys and layout != 'us':
        if 'us' in sources and shell.available():
            shell.set_input_source('us')
            restore = layout
            time.sleep(0.15)
        else:
            use_keys = False
    try:
        with mutter.Session(streams=False) as s:
            if use_keys:
                s.type_keys(text, args.delay / 1000)
                how = 'typed'
            else:
                if not s.paste(text, *paste_combo(args.paste_key)):
                    raise Fail('nothing accepted the paste; is a text field focused?')
                how = 'pasted'
            if args.enter:
                time.sleep(0.05)
                s.combo([], keys.NAMED['enter'])
    finally:
        if restore:
            shell.set_input_source(restore)
    print(f'{how} {len(text)} chars' + (' + Enter' if args.enter else ''))


def cmd_key(args):
    from . import mutter
    try:
        combos = [keys.parse_combo(c) for c in args.combo]
    except ValueError as e:
        raise Fail(str(e))
    focus_window_arg(args)
    with mutter.Session(streams=False) as s:
        for _ in range(args.repeat):
            for mods, code in combos:
                s.combo(mods, code)
                time.sleep(args.gap / 1000)
    print('pressed ' + ' '.join(args.combo) + (f' x{args.repeat}' if args.repeat > 1 else ''))


# -- commands: accessibility actions ------------------------------------------
def cmd_act(args):
    from . import a11y
    acc, _, node, _ = resolve_ref(args.ref.lstrip('@#'))
    if args.list:
        print(', '.join(a11y.actions(acc)) or '(no actions)')
        return
    try:
        done = a11y.do_action(acc, args.action)
    except LookupError as e:
        raise Fail(str(e))
    print(f'{done}: {describe_node(node)}')


def cmd_set(args):
    from . import a11y
    acc, _, node, _ = resolve_ref(args.ref.lstrip('@#'))
    try:
        a11y.set_text(acc, ' '.join(args.text))
    except LookupError as e:
        raise Fail(f'{e}; try `desk click {args.ref}` then `desk type`')
    print(f'set {describe_node(node)}')


def cmd_focus(args):
    from . import a11y
    acc, _, node, win = resolve_ref(args.ref.lstrip('@#'))
    ensure_focused(win)
    try:
        a11y.grab_focus(acc)
    except LookupError as e:
        raise Fail(str(e))
    print(f'focused {describe_node(node)}')


# -- commands: window management ----------------------------------------------
def cmd_win(args):
    win = pick_window(args.window)
    if args.action == 'activate':
        win = shell.activate(win['id'])
    elif args.action == 'close':
        shell.close(win['id'])
        print(f"closed {win['id']} \"{win['title'][:60]}\"")
        return
    elif args.action == 'move':
        if len(args.geometry) not in (2, 4):
            raise Fail('move takes X Y or X Y WIDTH HEIGHT')
        win = shell.move_resize(win['id'], *(int(number(v)) for v in args.geometry))
    else:
        win = shell.set_state(win['id'], args.action)
    # Wait out the animation: report geometry only once it stops changing.
    last = None
    for _ in range(15):
        time.sleep(0.12)
        now = next((w for w in shell.windows() if w['id'] == win['id']), None)
        if now is None or (last and now['frame'] == last['frame']):
            break
        last = now
    print(format_window(now or last or win))


def cmd_wait(args):
    deadline = time.monotonic() + args.timeout
    while True:
        try:
            if args.text:
                _, _, nodes, _ = take_snapshot(args.window, None, False, 600)
                found = bool(filter_nodes(nodes, args.text))
            else:
                pick_window(args.window)
                found = True
        except Fail:
            found = False
        if found != args.gone:
            print('gone' if args.gone else 'found')
            return
        if time.monotonic() > deadline:
            what = f'text {args.text!r}' if args.text else f'window {args.window!r}'
            raise Fail(f"timed out after {args.timeout:g}s waiting for {what}"
                       f"{' to go away' if args.gone else ''}")
        time.sleep(0.25)


# -- knowledge base -----------------------------------------------------------
def cmd_notes(args):
    """Print what earlier sessions learned about this app and its toolkit."""
    from . import a11y
    if args.window == 'gnome-shell':
        win, toolkit = None, None
        app_path = os.path.join(KB_DIR, 'apps', 'gnome-shell.md')
        label = 'gnome-shell'
    else:
        win = pick_window(args.window)
        app_path = app_note_path(win)
        label = win['wm_class'] or win['title']
        a11y.init()
        found = a11y.find_frame(win)
        toolkit = found[0].get_toolkit_name() if found else None
        if toolkit == 'gtk' and found and (found[0].get_toolkit_version() or '').startswith('4'):
            toolkit = 'GTK'
    paths = [('app', app_path)]
    kit = TOOLKIT_NOTES.get(toolkit, (toolkit or '').lower() or None)
    if kit:
        paths.append((f'toolkit {toolkit}', os.path.join(KB_DIR, 'toolkits', kit + '.md')))
    for kind, path in paths:
        if os.path.exists(path):
            print(f'=== {kind}: {path}')
            with open(path) as f:
                print(f.read().rstrip())
            print()
        else:
            print(f'=== {kind}: no notes yet for {label}. Record what you learn in {path}\n')
    print(f"=== when stuck: {os.path.join(KB_DIR, 'playbook.md')}")


# -- doctor -------------------------------------------------------------------
def cmd_doctor(args):
    from gi.repository import Gio
    ok = True

    def check(label, fn, fix=''):
        nonlocal ok
        try:
            detail = fn()
            print(f'ok    {label}: {detail}')
        except Exception as e:  # noqa: BLE001 - report anything
            ok = False
            print(f'FAIL  {label}: {e}' + (f'\n      fix: {fix}' if fix else ''))

    def session():
        kind = os.environ.get('XDG_SESSION_TYPE', '?')
        if kind != 'wayland':
            raise RuntimeError(f'{kind} session; desk targets GNOME on Wayland')
        return f"wayland, {os.environ.get('XDG_CURRENT_DESKTOP', '?')}"

    def bridge():
        info = shell.info()
        mons = ', '.join(f"{m['w']}x{m['h']}@{m['scale']:g}" for m in info['monitors'])
        return f"api {info['api']}, monitors {mons}, layout {info['input_source']}"

    def capture():
        from . import mutter
        t = time.monotonic()
        with mutter.Session() as s:
            frame = s.frame()
        return f'{frame.width}x{frame.height} frame in {time.monotonic() - t:.2f}s'

    def tree():
        from . import a11y
        a11y.init()
        names = [a.get_name() for a in a11y.apps()]
        if not names:
            raise RuntimeError('no applications on the accessibility bus')
        return f'{len(names)} applications'

    def toolkit():
        if not Gio.Settings.new('org.gnome.desktop.interface').get_boolean('toolkit-accessibility'):
            raise RuntimeError('off, so Qt and Chromium apps will not expose a tree')
        return 'on'

    check('session', session)
    check('shell extension', bridge,
          'run install.sh, then log out and back in (Wayland loads new extensions at login)')
    check('screen capture + input', capture)
    check('accessibility bus', tree)
    check('toolkit accessibility', toolkit,
          'gsettings set org.gnome.desktop.interface toolkit-accessibility true')
    if not ok:
        raise Fail('some checks failed')


# -- argument parsing ---------------------------------------------------------
def build_parser():
    p = argparse.ArgumentParser(
        prog='desk', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--version', action='version', version=f'desk {__version__}')
    sub = p.add_subparsers(dest='cmd', metavar='COMMAND', required=True)

    def add(name, fn, help_, **kw):
        sp = sub.add_parser(name, help=help_, description=help_, **kw)
        sp.set_defaults(fn=fn)
        return sp

    def target_opts(sp):
        sp.add_argument('--img', action='store_true',
                        help='X Y are pixels of the last `desk shot` image')

    sp = add('windows', cmd_windows, 'List windows, top-most first (* = focused).')
    sp.add_argument('--all', action='store_true', help='include desktop/dock surfaces')
    sp.add_argument('--json', action='store_true')

    sp = add('tree', cmd_tree, 'Numbered accessibility tree of a window, with screen rects.')
    sp.add_argument('-w', '--window', help='window id or text in title/class (default: focused)')
    sp.add_argument('--app', help='accessibility app name instead of a window, e.g. gnome-shell')
    sp.add_argument('--grep', help='only elements whose name/text contains this')
    sp.add_argument('--role', help='only elements whose role contains this')
    sp.add_argument('--all', action='store_true', help='include anonymous containers')
    sp.add_argument('--max', type=int, default=300, help='element cap (default 300)')
    sp.add_argument('--text', type=int, default=160, help='chars of field text to include')
    sp.add_argument('--json', action='store_true')

    sp = add('shot', cmd_shot, 'Screenshot to a PNG; prints its path and coordinate mapping.')
    sp.add_argument('-w', '--window', nargs='?', const='',
                    help='crop to a window (no value: the focused one)')
    sp.add_argument('-m', '--marks', action='store_true',
                    help='number the interactive elements and print their legend')
    sp.add_argument('--max', type=int, default=1568, help='longest image edge (default 1568)')
    sp.add_argument('--max-marks', type=int, default=150)
    sp.add_argument('--monitor', type=int, default=0)
    sp.add_argument('--no-cursor', action='store_true')
    sp.add_argument('-o', '--output', help=f'default {CACHE_DIR}/shot.png')

    add('pointer', cmd_pointer, 'Print the pointer position.')
    add('clip', cmd_clip, 'Print the clipboard text.')

    sp = add('click', cmd_click, 'Click an element number, or X Y.')
    sp.add_argument('target', nargs='+', metavar='TARGET')
    sp.add_argument('-b', '--button', choices=['left', 'right', 'middle'], default='left')
    sp.add_argument('--double', action='store_true')
    sp.add_argument('--triple', action='store_true')
    sp.add_argument('--count', type=int, default=1)
    sp.add_argument('--mods', help='modifiers held during the click, e.g. ctrl+shift')
    target_opts(sp)

    sp = add('move', cmd_move, 'Move the pointer to an element number, or X Y (hover).')
    sp.add_argument('target', nargs='+', metavar='TARGET')
    sp.add_argument('--hold', type=float, default=0.3, help='seconds to rest there')
    target_opts(sp)

    sp = add('drag', cmd_drag, 'Drag between two targets: element numbers or X,Y pairs.')
    sp.add_argument('points', nargs='+', metavar='POINT')
    sp.add_argument('-b', '--button', choices=['left', 'right', 'middle'], default='left')
    target_opts(sp)

    sp = add('stroke', cmd_stroke,
             'Freehand: press, pass through every X,Y point, release. "-" reads points from '
             'stdin, a blank line or ";" starting a new stroke.')
    sp.add_argument('points', nargs='+', metavar='X,Y')
    sp.add_argument('-w', '--window', help='activate this window first')
    sp.add_argument('-b', '--button', choices=['left', 'right', 'middle'], default='left')
    sp.add_argument('--step', type=float, default=4, help='max pixels between samples (default 4)')
    sp.add_argument('--delay', type=float, default=4, help='ms between samples (default 4)')
    target_opts(sp)

    sp = add('scroll', cmd_scroll, 'Scroll by wheel notches, optionally over a target.')
    sp.add_argument('target', nargs='*', metavar='TARGET')
    sp.add_argument('--dy', type=int, default=0, help='notches down (negative = up)')
    sp.add_argument('--dx', type=int, default=0, help='notches right (negative = left)')
    target_opts(sp)

    sp = add('type', cmd_type, 'Type text into the focused widget ("-" reads stdin).')
    sp.add_argument('text', nargs='+')
    sp.add_argument('-w', '--window', help='activate this window first')
    sp.add_argument('--enter', action='store_true', help='press Enter afterwards')
    sp.add_argument('--paste', action='store_true', help='always go through the clipboard')
    sp.add_argument('--paste-key', help='paste shortcut (default ctrl+v; ctrl+shift+v in terminals)')
    sp.add_argument('--delay', type=float, default=6, help='ms between keystrokes')

    sp = add('key', cmd_key, 'Press key combos in order, e.g. ctrl+l Return alt+F4 super.')
    sp.add_argument('combo', nargs='+')
    sp.add_argument('-w', '--window', help='activate this window first')
    sp.add_argument('--repeat', type=int, default=1)
    sp.add_argument('--gap', type=float, default=40, help='ms between combos')

    sp = add('act', cmd_act, "Invoke an element's own action (no pointer involved).")
    sp.add_argument('ref')
    sp.add_argument('action', nargs='?', help='default: its first action')
    sp.add_argument('--list', action='store_true', help='list available actions')

    sp = add('set', cmd_set, "Replace an editable element's text directly.")
    sp.add_argument('ref')
    sp.add_argument('text', nargs='+')

    sp = add('focus', cmd_focus, 'Give an element keyboard focus.')
    sp.add_argument('ref')

    sp = add('win', cmd_win, 'Manage a window: ' + ', '.join(('activate', 'close', 'move') + WIN_STATES) + '.')
    sp.add_argument('action', choices=('activate', 'close', 'move') + WIN_STATES)
    sp.add_argument('window', nargs='?', help='window id or text in title/class (default: focused)')
    sp.add_argument('geometry', nargs='*', help='for move: X Y [WIDTH HEIGHT]')

    sp = add('wait', cmd_wait, 'Wait for a window, or for text in a window, to appear (or go).')
    sp.add_argument('-w', '--window', help='window id or text in title/class')
    sp.add_argument('--text', help='text to look for in the window\'s tree')
    sp.add_argument('--gone', action='store_true', help='wait for it to disappear instead')
    sp.add_argument('--timeout', type=float, default=10)

    sp = add('notes', cmd_notes, 'Show recorded know-how for a window\'s app and toolkit.')
    sp.add_argument('-w', '--window', help='window id or text in title/class, or gnome-shell')

    add('doctor', cmd_doctor, 'Check that every capability works.')
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.cmd == 'wait' and not (args.window or args.text):
        print('desk: wait needs --window and/or --text', file=sys.stderr)
        return 2
    try:
        args.fn(args)
    except (Fail, shell.Unavailable, shell.ShellError, RuntimeError) as e:
        print(f'desk: {e}', file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 0
    return 0


if __name__ == '__main__':
    sys.exit(main())
