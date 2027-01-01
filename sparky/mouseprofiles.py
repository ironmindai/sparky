"""What the hand mouse's gestures mean in each application. One table, no camera and no desktop in here.

The window under the pointer picks the profile: the first in BUILT_IN (after the user's own `mouse_apps` from
the config file) whose `wm_class` and `title` both match. Anything else gets DEFAULT, which is how the mouse has
always behaved. Only two gestures differ between applications:

    zoom (two hands)    the wheel, held with these modifiers
    fist                'window': move the window. 'left', 'middle', 'right': hold that mouse button in the
                        application and move it with the hand (turn a 3D view, pan a drawing). The window is
                        still moved by a fist on its title bar, and dialogs are always moved.

To add an application, add an entry here or in ~/.config/sparky/config.toml:

    [[mouse_apps]]
    name = "blender"
    wm_class = "blender"        # regular expression, searched for in the window's class (`desk windows`)
    title = ""                  # ... and in its title; leave out to match every window of the class
    zoom = []                   # modifiers held while the wheel turns: ctrl, shift, alt, super
    drag = "middle"             # what a fist does inside the window
    hold = []                   # modifiers held during that drag
    verb = "spin"               # the word under the pointer while doing it
    press_at = [0.4, 0.5]       # where in the window the button goes down (fractions); leave out: where pointed
    panel_left = 0              # pixels of a side panel on the left that press_at should start beside
    title_bar = 45              # pixels at the top that still move the window
    warps = false               # true if the pointer sticks after zooming in it (KiCad's recentring zoom)

The bindings below are those of KiCad 10.0.9 and Bambu Studio 02.09.02.65 with their default mouse settings
(KiCad: Preferences, Mouse and Touchpad). Someone who has changed those changes these to match.
"""
import re
import sys
from dataclasses import dataclass

DRAGS = ('window', 'left', 'middle', 'right')
MODIFIERS = ('ctrl', 'shift', 'alt', 'super')


@dataclass(frozen=True)
class Profile:
    name: str
    wm_class: str = ''
    title: str = ''
    zoom: tuple = ('ctrl',)
    drag: str = 'window'
    hold: tuple = ()
    verb: str = 'grab'
    press_at: tuple = None
    title_bar: int = 45
    panel_left: int = 0     # pixels of side panel left of the view: press_at is measured beside it
    warps: bool = False     # zooming makes it warp the pointer, which can leave the pointer held (see mouseapp)

    def matches(self, window):
        return bool(re.search(self.wm_class, window.get('wm_class', ''), re.I)
                    and re.search(self.title, window.get('title', ''), re.I))


DEFAULT = Profile('default')

KICAD = r'kicad|pcbnew|eeschema|gerbview|pl_editor'

BUILT_IN = (
    # The 3D viewer: the left button turns the board, wherever on it the drag starts. It starts well inside the
    # picture, clear of the toolbar above and the Appearance panel on the right.
    Profile('kicad-3d', KICAD, r'3D Viewer$', zoom=(), drag='left', verb='spin', press_at=(0.4, 0.55)),
    # Schematic, board, footprint and symbol editors: the plain wheel zooms (Ctrl and Shift pan), and the middle
    # button pans. The left button would select and move parts, so it is never held here.
    # "Center and warp cursor on zoom" is on by default: `warps`.
    Profile('kicad-editor', KICAD, r'(Schematic|PCB|Footprint|Symbol) (Editor|Library Browser|Viewer)',
            zoom=(), drag='middle', verb='pan', warps=True),
    Profile('kicad', KICAD, zoom=(), warps=True),       # project manager, dialogs, other tools
    # Bambu Studio: the plain wheel zooms, a left drag on empty space turns the view. A left drag on a model MOVES
    # it ("Drag with left mouse button to move"), so Alt is held: Bambu then never starts a move. The drag starts
    # towards the left of the 3D view, usually empty plate; once turning it does not matter what passes under.
    Profile('bambu-studio', r'bambu', zoom=(), drag='left', hold=('alt',), verb='spin', press_at=(0.2, 0.6),
            panel_left=640),
)


def from_config(entry):
    """One `mouse_apps` table from the config file as a Profile; ValueError says what is wrong with it."""
    if not isinstance(entry, dict):
        raise ValueError('not a table')
    unknown = set(entry) - set(Profile.__dataclass_fields__)
    if unknown:
        raise ValueError(f'unknown setting {", ".join(sorted(unknown))}')
    got = dict(entry)
    got.setdefault('name', got.get('wm_class') or 'unnamed')
    if not got.get('wm_class') and not got.get('title'):
        raise ValueError('needs a wm_class or a title')
    for key in ('zoom', 'hold'):
        if key in got:
            if not isinstance(got[key], list) or any(m not in MODIFIERS for m in got[key]):
                raise ValueError(f'{key} is a list out of: {", ".join(MODIFIERS)}')
            got[key] = tuple(got[key])
    if got.get('drag', 'window') not in DRAGS:
        raise ValueError(f'drag is one of: {", ".join(DRAGS)}')
    if 'press_at' in got:
        at = got['press_at']
        if not (isinstance(at, list) and len(at) == 2 and all(isinstance(v, (int, float)) and 0 < v < 1 for v in at)):
            raise ValueError('press_at is two fractions, each between 0 and 1')
        got['press_at'] = tuple(at)
    for key in ('title_bar', 'panel_left'):
        if key in got:
            got[key] = int(got[key])
    for key in ('wm_class', 'title'):
        try:
            re.compile(got.get(key, ''))
        except (re.error, TypeError) as e:
            raise ValueError(f'{key}: {e}') from e
    got['verb'] = str(got.get('verb', 'grab'))[:12]
    return Profile(**got)


def load(cfg):
    """The profiles in the order they are tried: the user's, then the built-in ones. A bad entry is left out."""
    own = []
    entries = cfg.get('mouse_apps', [])
    for entry in entries if isinstance(entries, list) else [entries]:
        try:
            own.append(from_config(entry))
        except (ValueError, TypeError) as e:
            print(f'sparky-mouse: mouse_apps entry ignored: {e}', file=sys.stderr, flush=True)
    return (*own, *BUILT_IN)


def pick(profiles, window):
    """The profile for this window (a Desk Bridge window, or None for the bare desktop)."""
    return next((p for p in profiles if window and p.matches(window)), DEFAULT)
