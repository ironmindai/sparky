"""Client for the Desk Bridge GNOME Shell extension (extension/desk@iron-mind.ai).

The extension is the only source of global window geometry, stacking order
and focus under Wayland, and the only way to activate or move a window.
"""
import json

from gi.repository import GLib

from .dbus import call

DEST = 'org.gnome.Shell'
PATH = '/ai/ironmind/Desk'
IFACE = 'ai.ironmind.Desk'


class Unavailable(Exception):
    """The extension is not loaded in the running shell."""


class ShellError(Exception):
    pass


def _call(method, args=None):
    try:
        (raw,) = call(DEST, PATH, IFACE, method, args)
    except GLib.Error as e:
        raise Unavailable(
            'Desk Bridge extension is not loaded '
            '(run `desk doctor`; a fresh install needs one logout/login)') from e
    data = json.loads(raw)
    if not data.get('ok'):
        raise ShellError(data.get('error', 'unknown shell error'))
    return data


def available():
    try:
        _call('Info')
        return True
    except Unavailable:
        return False


def info():
    return _call('Info')


def windows():
    """All windows, top-most first."""
    return _call('Windows')['windows']


def pointer():
    data = _call('Pointer')
    return data['x'], data['y']


def activate(win_id):
    return _call('Activate', GLib.Variant('(s)', (str(win_id),)))['window']


def close(win_id):
    _call('Close', GLib.Variant('(s)', (str(win_id),)))


def set_state(win_id, state):
    return _call('SetState', GLib.Variant('(ss)', (str(win_id), state)))['window']


def move_resize(win_id, x, y, w=0, h=0):
    args = GLib.Variant('(siiii)', (str(win_id), int(x), int(y), int(w), int(h)))
    return _call('MoveResize', args)['window']


def set_input_source(source_id):
    _call('InputSource', GLib.Variant('(s)', (source_id,)))
