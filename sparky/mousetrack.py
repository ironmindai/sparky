"""The hand mouse's tracker: the keyboard's camera reader (sparky/kbd.py) on its own, printing one JSON line
of hand landmarks per picture looked at. Run by sparky/mouseapp.py; ending this process releases the camera.

    .venv-kbd/bin/python -m sparky.mousetrack [--camera auto|rgb|ir]

Only hands near enough to the camera are passed on (`hand_min_size`, as for the keyboard). Pictures are looked
at in memory and dropped.
"""
import argparse
import json
import os
import select
import sys
import threading

from sparky.kbd import IR, Camera, hand_min_size, preflight
from sparky.kbdlayout import HandGate

IDLE_EVERY = 4      # with no hand in view, look at every fourth of the camera's 30 pictures a second


def line(marks, gate, now, aspect):
    near = gate.update(marks, now, aspect)
    return json.dumps({'hands': [[[round(x, 4), round(y, 4)] for x, y in lm] for lm, ok in zip(marks, near) if ok],
                       'aspect': round(aspect, 3)})


def main():
    ap = argparse.ArgumentParser(prog='sparky.mousetrack')
    ap.add_argument('--camera', choices=['auto', 'rgb', 'ir'], default='auto')
    args = ap.parse_args()
    if args.camera == 'auto' and not os.path.exists(IR['device']):
        args.camera = 'rgb'             # no infrared camera here: a dim room must not leave us looking for one
    problem = preflight(False, args.camera)
    if problem:
        print(json.dumps({'error': problem}), flush=True)
        return 1
    cam = Camera(args.camera, every=1, idle_every=IDLE_EVERY, hands=2, rest_when_still=True, sparse=True)
    news = threading.Event()
    cam.notify = news.set
    cam.start()
    gate = HandGate(hand_min_size())
    try:
        while cam.is_alive():
            # the mouse holds our stdin open: its end (however it ends) is the end of us too
            if select.select([sys.stdin], [], [], 0)[0] and not os.read(sys.stdin.fileno(), 1024):
                break
            if news.wait(0.2):
                news.clear()
                print(line(cam.marks, gate, cam.stamp, cam.aspect), flush=True)
        if cam.error:
            print(json.dumps({'error': cam.error}), flush=True)
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    finally:
        cam.stop.set()
        cam.join(2)
    return 0


if __name__ == '__main__':
    sys.exit(main())
