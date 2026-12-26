#!/usr/bin/env python3
"""Plays a scripted fingertip through the keyboard engine and prints the protocol, for tools/kbd-render.js."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sparky.kbdlayout import Engine

e = Engine()
out = [e.header()]
t = 0.0


def centre(kid):
    k = e.by_id[kid]
    return k.x + k.w / 2, k.y + k.h / 2


def run(points, seconds, snap=None):
    global t
    end = t + seconds
    while t < end:
        frame, _ = e.update(points() if callable(points) else points, t)
        frame['hands'] = len(frame['tips'])
        out.append(frame)
        t += 1 / 30
    if snap:
        out.append({'snap': snap})


def glide(a, b, seconds):
    n = int(seconds * 30)
    for i in range(1, n + 1):
        run([(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)], 1 / 30)


run([], 1.0, 'idle')
glide((0.5, 0.9), centre('k:h'), 0.4)
run([centre('k:h')], 0.45, 'focus')
run([centre('k:h')], 0.2, 'almost')
run([centre('k:h')], 0.1, 'pressed')
glide(centre('k:h'), centre('shiftL'), 0.5)
run([centre('shiftL')], 0.9, 'shift')
glide(centre('shiftL'), centre('k:i'), 0.5)
run([centre('k:i')], 0.4, 'shifted')
for kid in ('k:3', 'k:o', 'k:p'):
    glide(centre('k:i'), centre(kid), 0.3)
    run([centre(kid)], 0.85)
glide(centre('k:p'), (0.30, 0.62), 0.4)
a, b = centre('k:f'), centre('k:j')
run([a, b], 0.35, 'two')
for line in out:
    print(json.dumps(line))
