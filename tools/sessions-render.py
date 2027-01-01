#!/usr/bin/python3
"""Draws the sessions viewer to PNG files from the real history, without a window or a camera (reads only).

    /usr/bin/python3 tools/sessions-render.py OUTDIR
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cairo

from sparky import sessions
from sparky.sessionsview import HEIGHT, View

out = sys.argv[1] if len(sys.argv) > 1 else '.'
os.makedirs(out, exist_ok=True)
W, H = 1904, 1016
for name, commands in {'list': [], 'search': [('search', 'radio')], 'detail': [('search', 'radio'), ('show', '2')],
                       'empty': [('search', 'zzqqxx')]}.items():
    viewer, view = sessions.Viewer(), View()
    for command in commands:
        viewer.command(*command)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    view.draw(cairo.Context(surf), viewer, W, H, hands='point a finger at the camera')
    surf.write_to_png(f'{out}/sessions-{name}.png')
    print(name, viewer.status().splitlines()[0])
    # the same screen with a hand on it, half way through a dwell
    keys = [k for k in view.boxes if k.startswith('row:')] or [k for k in ('back', 'clear') if k in view.boxes]
    if name in ('list', 'search', 'detail'):
        key = keys[min(1, len(keys) - 1)]
        x, y, w, h = view.boxes[key]
        tip = {'key': key, 'p': 0.65, 'live': True, 'x': (x + w * 0.62) / (W * HEIGHT / H), 'y': (y + h * 0.5) / HEIGHT}
        view.draw(cairo.Context(surf), viewer, W, H, tips=[tip], hands='hand seen: hold still to press')
        surf.write_to_png(f'{out}/sessions-{name}-hand.png')
