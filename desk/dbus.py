"""Thin synchronous session-bus helpers on top of Gio."""
from gi.repository import Gio, GLib

PROPS = 'org.freedesktop.DBus.Properties'
_bus = None


def bus():
    global _bus
    if _bus is None:
        _bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    return _bus


def call(dest, path, iface, method, args=None, timeout=5000):
    res = bus().call_sync(dest, path, iface, method, args, None,
                          Gio.DBusCallFlags.NONE, timeout, None)
    return res.unpack() if res is not None else ()


def call_fd(dest, path, iface, method, args=None, timeout=5000):
    """Call a method that returns a unix fd handle as its only value."""
    res, fds = bus().call_with_unix_fd_list_sync(
        dest, path, iface, method, args, None,
        Gio.DBusCallFlags.NONE, timeout, None, None)
    return fds.get(res.get_child_value(0).get_handle())


def get_prop(dest, path, iface, name):
    return call(dest, path, PROPS, 'Get', GLib.Variant('(ss)', (iface, name)))[0]
