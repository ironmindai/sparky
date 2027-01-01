#!/usr/bin/python3
"""Draws the on-screen radio to PNG files, for looking at it without a window, a camera or sound.

    /usr/bin/python3 tools/radio-render.py OUTDIR
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cairo

from sparky import radio
from sparky.radioview import View

out = sys.argv[1] if len(sys.argv) > 1 else '.'
os.makedirs(out, exist_ok=True)
base = {'stations': radio.STATIONS, 'index': 0, 'playing': True, 'volume': 60, 'state': 'on air',
        'title': 'Dire Straits - Brothers In Arms', 'tips': [], 'skel': [],
        'status': 'hold a finger up to the camera'}


def tip(control, p):
    x, y, w, h = radio.CONTROLS[control]
    return {'x': (x + w / 2) / radio.WIDTH, 'y': (y + h / 2) / radio.HEIGHT, 'key': control, 'p': p, 'live': True}


shots = {
    'playing': {},
    'stopped': {'playing': False, 'state': 'stopped', 'index': 4, 'title': '', 'volume': 30},
    'preset': {'tips': [tip('preset:2', 0.65)], 'status': 'hover on a control'},
    'knob': {'tips': [tip('volup', 0.7)], 'index': 5, 'status': 'hover on a control', 'volume': 90},
    'uk': {'country': 'uk', 'stations': radio.STATIONS_UK, 'index': 3, 'tips': [tip('country:israel', 0.6)]},
    'israel': {'country': 'israel', 'stations': radio.STATIONS_ISRAEL, 'index': 0, 'title': 'עידן רייכל - ממעמקים (Live)'},
    'long': {'title': 'P3 med Annie Widman, nu spelas Axel Ruby & Knut - Sweat Lodge'},
    'off': {'tips': [tip('close', 0.6)], 'state': 'tuning', 'index': 1, 'title': ''},
}
W = 1000
for name, change in shots.items():
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, W * radio.HEIGHT // radio.WIDTH)
    cr = cairo.Context(surf)
    view = View()
    t = time.monotonic()
    view.draw(cr, W, W * radio.HEIGHT // radio.WIDTH, {**base, **change})
    print(f'{name}: {1000 * (time.monotonic() - t):.0f} ms first draw', end='')
    t = time.monotonic()
    view.draw(cr, W, W * radio.HEIGHT // radio.WIDTH, {**base, **change})
    print(f', {1000 * (time.monotonic() - t):.1f} ms after')
    surf.write_to_png(f'{out}/radio-{name}.png')
