"""A keystroke relay for the on-screen keyboard: `python3 -m desk.inject` reads one key per line on stdin and
types it into whatever has the focus, through the same Mutter RemoteDesktop session the rest of desk uses.

    T<char>      type that character (US layout)
    K<name>      press a named key or combo: enter, backspace, tab, space, left, right, ctrl+a ...

It prints `ready` once the session is up and exits when stdin closes. It exists as its own process because it
needs the system Python (GObject bindings) while the hand tracker lives in an environment of its own, and
because the keys arrive on a pipe: never in a command line, a file or a log.
"""
import sys

from . import keys


def main():
    from .mutter import Session
    with Session(streams=False, cursor=False) as session:
        print('ready', flush=True)
        for line in sys.stdin:
            line = line.rstrip('\n')
            kind, value = line[:1], line[1:]
            try:
                if kind == 'T' and len(value) == 1 and value in keys.CHARS:
                    session.type_keys(value, delay=0.002)
                elif kind == 'K':
                    mods, code = keys.parse_combo(value)
                    session.combo(mods, code)
            except (ValueError, KeyError):
                pass            # an unknown key is dropped, and never echoed anywhere


if __name__ == '__main__':
    main()
