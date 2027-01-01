"""The radio's hand tracker: the keyboard's camera reader (sparky/kbd.py) on its own, printing one JSON line
of fingertip positions per picture looked at. Run by sparky/radioapp.py while the set is on screen; ending
this process is what releases the camera.

    .venv-kbd/bin/python -m sparky.radiotrack [--camera auto|rgb|ir]

It follows one hand and works much less hard than the keyboard does, since a radio may be left on screen for
hours: it looks 10 times a second while a hand is in view and under 4 times without one, and not even that
while nothing in the picture moves. Pictures are looked at in memory and dropped.
"""
import argparse
import json
import os
import select
import sys
import threading

from sparky.kbd import IR, Camera, preflight

EVERY = 3           # with a hand in view, every third of the camera's 30 pictures a second
IDLE_EVERY = 8      # ... and every eighth while there is none


def main():
    ap = argparse.ArgumentParser(prog='sparky.radiotrack')
    ap.add_argument('--camera', choices=['auto', 'rgb', 'ir'], default='auto')
    ap.add_argument('--every', type=int, default=EVERY, help='with a hand in view, look at every this-many-th picture')
    ap.add_argument('--idle-every', type=int, default=IDLE_EVERY, help='... and without one')
    args = ap.parse_args()
    if args.camera == 'auto' and not os.path.exists(IR['device']):
        args.camera = 'rgb'             # no infrared camera here: a dim room must not leave us looking for one
    problem = preflight(False, args.camera)
    if problem:
        print(json.dumps({'error': problem}), flush=True)
        return 1
    cam = Camera(args.camera, every=max(1, args.every), idle_every=max(1, args.idle_every), hands=1, rest_when_still=True, sparse=True)
    news = threading.Event()
    cam.notify = news.set
    cam.start()
    try:
        while cam.is_alive():
            # the radio holds our stdin open: its end (the radio gone, however) is the end of us too
            if select.select([sys.stdin], [], [], 0)[0] and not os.read(sys.stdin.fileno(), 1024):
                break
            if news.wait(0.2):
                news.clear()
                print(json.dumps({'tips': cam.points, 'skel': cam.skels}), flush=True)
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
