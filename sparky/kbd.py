"""The virtual keyboard: a hand-tracked, dwell-to-press on-screen keyboard for when there is no
keyboard or mouse to reach for, and for secrets that must not be spoken or shown to the assistant.

    .venv-kbd/bin/python -m sparky.kbd [--json] [--sim] [--no-type] [--seconds N] [--place auto|top|bottom|left|right|middle]

It is its own process, away from the voice daemon: it owns the camera for as long as the keyboard is
up, and a crash in the hand tracker cannot take the listening down. It serves the overlay (the shell
extension, or tools/kbd-lab.js) on $XDG_RUNTIME_DIR/sparky-kbd.sock, one JSON object per line:

    -> {"type": "layout", ...}                  once, on connect: the keys and their boxes, the place on screen
                                                ("place", and "box": [x, y, w, h] when the screen is known)
    -> {"type": "frame", "tips": [...], ...}    about 30 a second: fingertips, the key in focus, the dwell progress
    -> {"type": "end", "reason": "done|cancel|timeout"}
    <- {"tips": [[x, y]]}                       --sim only: fingertips in keyboard units, instead of the camera

Keys are typed into the focused window by `desk.inject` (a relay on a pipe), straight from here. What was typed
is never in the socket protocol, the logs or the result: the overlay is told how many characters there are, not
which, and with --json the only thing printed is one line such as {"result": "done", "characters": 14, "enter": true}.
That line is all the assistant ever learns.
"""
import argparse
import asyncio
import errno
import fcntl
import glob
import json
import os
import subprocess
import sys
import threading
import time
import tomllib

from sparky.kbdlayout import HAND_MIN_SIZE, Engine, HandGate, index_extended, to_keyboard, to_keyboard_free
from sparky.kbdplace import PLACES, choose

SOCKET = os.path.join(os.environ.get('XDG_RUNTIME_DIR') or '/tmp', 'sparky-kbd.sock')
# Locked while the keyboard runs: the on-screen radio (sparky/radioapp.py) then lets go of the camera and hides.
CAMERA_CLAIM = os.path.join(os.environ.get('XDG_RUNTIME_DIR') or '/tmp', 'sparky-camera.lock')
# Locked while the sessions viewer is up (sparky/sessionsapp.py): the radio yields to it in the same way.
VIEWER_CLAIM = os.path.join(os.environ.get('XDG_RUNTIME_DIR') or '/tmp', 'sparky-viewer.lock')
# Locked while the hand mouse is on (sparky/mouseapp.py): the radio and the viewer let go of the camera but stay on
# screen, to be clicked with it. A keyboard closes the mouse: it takes CAMERA_CLAIM, which the mouse watches.
MOUSE_CLAIM = os.path.join(os.environ.get('XDG_RUNTIME_DIR') or '/tmp', 'sparky-mouse.lock')
MODEL = os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'),
                     'sparky', 'models', 'hand_landmarker.task')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'), 'sparky', 'config.toml')
TICK = 1 / 30
IDLE = 45               # seconds with no hand and no press before it gives up
STALE = 0.15            # a camera reading older than this no longer counts as a hand


RGB = {'device': '/dev/video0', 'options': {'video_size': '640x480', 'input_format': 'mjpeg', 'framerate': '30'}}
IR = {'device': '/dev/video2', 'options': {'video_size': '640x360', 'framerate': '30'}}     # a grey infrared camera
STILL = 2.0             # mean change (0..255) between two small copies of the picture under which nothing moved
STILL_LOOK = 1.0        # ... and even then a hand is searched for this often (seconds)
DARK = 22               # mean brightness (0..255) of the colour picture under which the infrared camera is used


def intel_graphics_only(root='/sys/class/drm'):
    """True when every graphics chip is Intel: hand tracking measured slower there than on the processor
    (UHD 630: 50 ms a picture against 22 ms), and it competes with the drawing of the keyboard."""
    vendors = set()
    for path in glob.glob(f'{root}/card*/device/vendor'):
        with open(path) as f:
            vendors.add(f.read().strip())
    return vendors == {'0x8086'}


def hand_min_size(path=CONFIG):
    """`hand_min_size` from the config file. Read by the tracker itself, so the keyboard and the radio agree."""
    try:
        with open(path, 'rb') as f:
            return float(tomllib.load(f).get('hand_min_size', HAND_MIN_SIZE))
    except FileNotFoundError:
        return HAND_MIN_SIZE
    except (OSError, ValueError, TypeError) as e:
        print(f'sparky-kbd: hand_min_size: {e}; using {HAND_MIN_SIZE}', file=sys.stderr, flush=True)
        return HAND_MIN_SIZE


def pointing_tips(hands, gate, now, aspect=4 / 3):
    """Where the hands that may press are pointing, in keyboard units. `hands` as the tracker reports them."""
    marks = [[(q.x, q.y) for q in hand] for hand in hands]
    pts = []
    for lm, near in zip(marks, gate.update(marks, now, aspect)):
        # too small: too far from the camera to mean it. A fist or an edge-on hand: nobody is pointing.
        if near and index_extended(lm):
            p = to_keyboard(*lm[8])         # the tip of the index finger
            if p:
                pts.append(p)
    return pts


def v4l2_set(device, control, value):
    """Best effort: webcams that lower their frame rate in dim light (hand tracking needs a steady one)."""
    try:
        got = subprocess.run(['v4l2-ctl', '-d', device, '--get-ctrl', control], capture_output=True, text=True, timeout=3)
        old = got.stdout.split(':')[-1].strip() if got.returncode == 0 else None
        subprocess.run(['v4l2-ctl', '-d', device, '-c', f'{control}={value}'], capture_output=True, timeout=3)
        return old
    except (OSError, subprocess.SubprocessError):
        return None


def claim_camera(path=CAMERA_CLAIM):
    """Ask whoever else has the camera to let go. Held until the returned file is closed or the process ends."""
    f = open(path, 'a')
    fcntl.flock(f, fcntl.LOCK_EX)
    return f


def camera_claimed(path=CAMERA_CLAIM):
    """Does a keyboard hold the camera right now?"""
    with open(path, 'a') as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False        # closing the file releases our probe


def open_camera(av, cfg, patience=3.0):
    """Open it, giving another user of it (the radio's hand tracker) a moment to close it."""
    give_up = time.monotonic() + patience
    while True:
        try:
            return av.open(cfg['device'], format='v4l2', options=cfg['options'])
        except OSError as e:
            if e.errno != errno.EBUSY or time.monotonic() > give_up:
                raise
            time.sleep(0.1)


class Camera(threading.Thread):
    """Reads the webcam and keeps the latest index-fingertip positions (keyboard units).

    `source` is rgb, ir or auto: auto starts with the colour camera and moves to the infrared one if the
    room is too dark for it to see a hand (the infrared camera sees in the dark, at 15 pictures a second)."""

    def __init__(self, source='auto', every=1, idle_every=3, hands=2, rest_when_still=False, sparse=False):
        super().__init__(daemon=True)
        self.source = source
        self.every = every                  # with a hand in view, look at every this-many-th picture
        self.idle_every = idle_every        # ... and without one
        self.hands = hands                  # how many to follow (with 2, one hand in view still pays for the search)
        self.gate = HandGate(hand_min_size())
        self.rest_when_still = rest_when_still      # no hand and nothing moving: do not search, but for now and then
        self.sparse = sparse                # decode only the pictures looked at (every one stands alone: MJPEG, raw)
        self.used = None
        self.delegate = None
        self.points, self.skels, self.stamp, self.fps, self.error = [], [], 0.0, 0.0, None
        self.marks, self.aspect = [], 4 / 3     # every hand's 21 landmarks in picture fractions (sparky/mousetrack.py)
        self.notify = None          # called (from this thread) after each picture is read: the engine runs at once
        self.lag = 0.0              # seconds from the camera taking a picture to its hand being known
        self.stop = threading.Event()

    def run(self):
        try:
            self.track()
        except Exception as e:      # the overlay shows "no camera"; nothing else is at stake
            self.error = f'{type(e).__name__}: {e}'
            print(f'sparky-kbd: camera: {self.error}', file=sys.stderr, flush=True)

    def track(self):
        import av
        import mediapipe as mp
        from mediapipe.tasks import python as mpt
        from mediapipe.tasks.python import vision

        def landmarker():
            """On the graphics chip when it will (about four times quicker and far lighter on the processor), else on the CPU."""
            def make(delegate):
                return vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
                    base_options=mpt.BaseOptions(model_asset_path=MODEL, delegate=delegate),
                    running_mode=vision.RunningMode.VIDEO, num_hands=self.hands,
                    min_hand_detection_confidence=0.6, min_hand_presence_confidence=0.6,
                    min_tracking_confidence=0.5))
            if not os.environ.get('SPARKY_KBD_CPU') and not intel_graphics_only():
                try:
                    lm = make(mpt.BaseOptions.Delegate.GPU)
                    self.delegate = 'gpu'
                    return lm
                except Exception as e:
                    print(f'sparky-kbd: no GPU for hand tracking ({type(e).__name__}); using the CPU', file=sys.stderr, flush=True)
            self.delegate = 'cpu'
            return make(mpt.BaseOptions.Delegate.CPU)

        # The model first, the camera second: a camera opened before the model has loaded queues pictures all the
        # while, and when the two run at the same speed that backlog never drains (half a second of delay).
        lm = landmarker()
        kind = 'ir' if self.source == 'ir' else 'rgb'
        while not self.stop.is_set():
            cfg = IR if kind == 'ir' else RGB
            old = v4l2_set(cfg['device'], 'exposure_dynamic_framerate', 0) if kind == 'rgb' else None
            cam = open_camera(av, cfg)
            self.used = kind
            n, t0, last_ms, dark, seen = 0, time.monotonic(), 0, [], 0.0
            switch, looked, before = False, 0.0, None
            try:
                if self.sparse:
                    cam.streams.video[0].codec_context.thread_count = 1     # no pictures held back in the decoder
                # packets or decoded pictures: both carry the time the camera took them
                for frame in cam.demux(video=0) if self.sparse else cam.decode(video=0):
                    if self.stop.is_set():
                        break
                    # A picture that is already old is dropped, not processed: stay on the present, never a queue.
                    age = time.monotonic() - float(frame.pts * frame.time_base) if frame.pts is not None else 0.0
                    if 0.07 < age < 5.0:
                        n += 1
                        continue
                    # With no hand in view the palm search is the expensive part: look only now and then until
                    # one appears. Pictures not looked at are not even converted.
                    measuring = kind == 'rgb' and self.source == 'auto' and n < 12
                    idle = time.monotonic() - seen > 0.8
                    stride = self.idle_every if idle else self.every
                    if not measuring and (n + 1) % stride:
                        n += 1
                        continue
                    if self.sparse:
                        decoded = frame.decode()
                        if not decoded:
                            continue
                        frame = decoded[0]
                    rgb = frame.to_ndarray(format='rgb24')
                    if measuring:
                        dark.append(rgb.mean())
                        if n == 11 and sum(dark[4:]) / len(dark[4:]) < DARK:
                            switch = True
                            break
                    n += 1
                    if n % stride:
                        continue
                    if self.rest_when_still and idle:
                        small = rgb[::16, ::16, 1].astype('int16')
                        now = time.monotonic()
                        if before is not None and now - looked < STILL_LOOK and abs(small - before).mean() < STILL:
                            continue
                        before, looked = small, now
                    ms = max(int(time.monotonic() * 1000), last_ms + 1)
                    last_ms = ms
                    res = lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ms)
                    # Every detected hand, pointing or not, near or far, goes to the overlay as a skeleton: it shows
                    # what the tracker sees, which is how you know why a key is not reacting.
                    skels = [[round(v, 3) for q in hand for v in to_keyboard_free(q.x, q.y)] for hand in res.hand_landmarks]
                    pts = pointing_tips(res.hand_landmarks, self.gate, time.monotonic(), rgb.shape[1] / rgb.shape[0])
                    self.marks = [[(q.x, q.y) for q in hand] for hand in res.hand_landmarks]
                    self.aspect = rgb.shape[1] / rgb.shape[0]
                    self.points, self.skels, self.stamp = pts, skels, time.monotonic()
                    if self.notify:
                        self.notify()
                    if frame.pts is not None:
                        self.lag += (self.stamp - float(frame.pts * frame.time_base) - self.lag) * 0.2
                    if res.hand_landmarks:
                        seen = self.stamp
                    if n % 30 == 0:
                        now = time.monotonic()
                        self.fps, t0 = 30 / (now - t0), now
            finally:
                cam.close()
                if old is not None:
                    v4l2_set(cfg['device'], 'exposure_dynamic_framerate', old)
            if not switch:
                break
            kind = 'ir'
            print('sparky-kbd: the room is dark, using the infrared camera', file=sys.stderr, flush=True)


class Injector:
    """The relay that types for us (desk/inject.py, on the system Python). Keys go down a pipe, one per line."""

    def __init__(self):
        self.proc = subprocess.Popen(['/usr/bin/python3', '-m', 'desk.inject'], cwd=ROOT, text=True,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        ready = threading.Event()
        threading.Thread(target=lambda: (self.proc.stdout.readline(), ready.set()), daemon=True).start()
        if not ready.wait(5) or self.proc.poll() is not None:
            self.close()
            raise RuntimeError('cannot type: no keyboard session with the desktop')

    def send(self, kind, value):
        try:
            self.proc.stdin.write(f'{kind}{value}\n')
            self.proc.stdin.flush()
        except (OSError, ValueError):
            raise RuntimeError('cannot type: the keyboard relay stopped')

    def close(self):
        try:
            self.proc.stdin.close()
        except (OSError, ValueError, AttributeError):
            pass
        try:
            self.proc.wait(2)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def typing_target():
    """The screen, the focused window and the text cursor (desk/target.py, on the system Python), or None."""
    try:
        out = subprocess.run(['/usr/bin/python3', '-m', 'desk.target'], cwd=ROOT, capture_output=True, text=True,
                             timeout=4).stdout
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode() if isinstance(e.stdout, bytes) else e.stdout
    except OSError:
        return None
    try:
        return json.loads((out or '').strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None


def placement(place):
    """(place, box or None). Without the screen's geometry the overlay anchors the named place itself."""
    seen = typing_target()
    if not seen:
        return ('bottom' if place == 'auto' else place), None
    return choose(place, seen['monitor'], seen.get('window'), seen.get('field'))


def preflight(sim, camera):
    """Why it cannot run, in words for the person, or None."""
    if sim:
        return None
    if not os.path.isfile(MODEL):
        return 'the hand tracking model is missing: run ./install.sh'
    try:
        import av          # noqa: F401
        import mediapipe   # noqa: F401
    except ImportError:
        return 'the hand tracking packages are missing: run ./install.sh'
    dev = IR['device'] if camera == 'ir' else RGB['device']
    if not os.path.exists(dev):
        return f'no camera at {dev}'
    if not os.access(dev, os.R_OK):
        return f'no permission to read the camera {dev}'
    return None


class Keyboard:
    def __init__(self, sim=False, camera='auto', seconds=100, dwell=0.7, injector=None, peek=False,
                 place='bottom', box=None):
        self.place, self.box = place, box
        self.engine = Engine(dwell=dwell)
        self.sim = sim
        self.camera = None if sim else Camera(camera)
        self.sim_points, self.sim_skel, self.sim_stamp = [], [], 0.0
        self.clients = set()
        self.seconds = seconds
        self.reason = None
        self.last_activity = time.monotonic()
        self.injector = injector
        self.peek = peek                # tell the overlay the last character typed (never for secrets unless asked)
        self.peeked = ('', 0.0)
        self.enters = 0
        self.failure = None

    async def serve(self, reader, writer):
        self.clients.add(writer)
        try:
            header = {**self.engine.header(), 'place': self.place}
            if self.box:
                header['box'] = list(self.box)
            writer.write((json.dumps(header) + '\n').encode())
            while line := await reader.readline():
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if self.sim and 'tips' in msg:
                    self.sim_points = [tuple(p) for p in msg['tips']]
                    self.sim_skel = msg.get('skel', [])
                    self.sim_stamp = time.monotonic()
                elif msg.get('cmd') == 'cancel':
                    self.reason = 'cancel'
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self.clients.discard(writer)
            writer.close()

    def broadcast(self, obj):
        data = (json.dumps(obj) + '\n').encode()
        for w in list(self.clients):
            try:
                w.write(data)
            except (ConnectionError, RuntimeError):
                self.clients.discard(w)

    def points(self, now):
        if self.sim:
            return self.sim_points if now - self.sim_stamp < STALE else []
        cam = self.camera
        return cam.points if now - cam.stamp < STALE else []

    def act(self, a):
        """What a press does: type it (down the pipe to the relay), or end the session."""
        if a.kind in ('done', 'cancel'):
            self.reason = a.kind
            return
        if a.kind == 'key' and a.value == 'enter':
            self.enters += 1
        if a.kind == 'type':
            self.peeked = (a.value, time.monotonic())
        if self.injector:
            try:
                self.injector.send('T' if a.kind == 'type' else 'K', a.value)
            except RuntimeError as e:
                self.failure, self.reason = str(e), 'error'

    def peeking(self, now):
        """The character to show for a moment in place of the last dot, or None. Only ever set with --peek."""
        char, at = self.peeked
        return char if self.peek and char and now - at < 0.9 else None

    def summary(self):
        r = {'result': self.reason, 'characters': self.engine.typed, 'enter': self.enters > 0, 'place': self.place}
        if self.failure:
            r['reason'] = self.failure
        return r

    async def run(self):
        wake = asyncio.Event()
        loop = asyncio.get_running_loop()
        if self.camera:
            self.camera.notify = lambda: loop.call_soon_threadsafe(wake.set)
            self.camera.start()
        t_start = time.monotonic()
        while self.reason is None:
            # Run as soon as the camera has a new picture (not on a fixed beat, which adds up to a tick of delay),
            # and at least every tick so dwell timers and the sim path keep moving.
            try:
                await asyncio.wait_for(wake.wait(), TICK)
            except asyncio.TimeoutError:
                pass
            wake.clear()
            now = time.monotonic()
            pts = self.points(now)
            frame, actions = self.engine.update(pts, now)
            frame['hands'] = len(pts)
            if self.peek:
                frame['peek'] = self.peeking(now)
            fresh = self.sim and now - self.sim_stamp < STALE or self.camera and now - self.camera.stamp < STALE
            frame['skel'] = (self.sim_skel if self.sim else self.camera.skels) if fresh else []
            if self.camera:
                frame['fps'] = round(self.camera.fps, 1)
                frame['camera'] = self.camera.used
                frame['lag'] = round(self.camera.lag * 1000)
                frame['delegate'] = self.camera.delegate
                if self.camera.error:
                    frame['error'] = self.camera.error
            if actions or pts:
                self.last_activity = now
            for a in actions:
                self.act(a)
            self.broadcast(frame)
            if now - self.last_activity > IDLE or now - t_start > self.seconds:
                self.reason = 'timeout'
        self.broadcast({'type': 'end', 'reason': self.reason})
        if self.camera:
            self.camera.stop.set()
        if self.injector:
            self.injector.close()
        await asyncio.sleep(0.3)        # let the overlay read the last line
        return self.reason


def finish(args, result):
    print(f"sparky-kbd: {result.get('result')}, {result.get('characters', 0)} characters", file=sys.stderr)
    if args.json:
        print(json.dumps(result), flush=True)


async def main():
    ap = argparse.ArgumentParser(prog='sparky.kbd')
    ap.add_argument('--sim', action='store_true', help='fingertips come from the socket, not the camera')
    ap.add_argument('--no-type', action='store_true', help='do not type anything (try the keyboard out)')
    ap.add_argument('--peek', action='store_true', help='show each character for a moment as it is typed (not for secrets)')
    ap.add_argument('--json', action='store_true', help='print one result line when it ends')
    ap.add_argument('--camera', choices=['auto', 'rgb', 'ir'], default='auto',
                    help='auto: the colour camera, or the infrared one when the room is dark')
    ap.add_argument('--seconds', type=float, default=100, help='give up after this long')
    ap.add_argument('--dwell', type=float, default=0.7, help='seconds to hold a fingertip on a key')
    ap.add_argument('--place', choices=['auto', *PLACES], default='auto',
                    help='where on the screen; auto: clear of the text field or window being typed into')
    args = ap.parse_args()
    claim = None if args.sim else claim_camera()        # noqa: F841 - held for as long as we run
    problem = preflight(args.sim, args.camera)
    injector = None
    if not problem and not args.no_type:
        try:
            injector = Injector()
        except (RuntimeError, OSError) as e:
            problem = str(e)
    if problem:
        finish(args, {'result': 'error', 'reason': problem})
        return 1
    place, box = placement(args.place)
    kb = Keyboard(sim=args.sim, camera=args.camera, seconds=args.seconds, dwell=args.dwell, injector=injector,
                  peek=args.peek, place=place, box=box)
    if os.path.exists(SOCKET):
        os.unlink(SOCKET)
    server = await asyncio.start_unix_server(kb.serve, SOCKET)
    os.chmod(SOCKET, 0o600)
    try:
        await kb.run()
    finally:
        server.close()
        if os.path.exists(SOCKET):
            os.unlink(SOCKET)
        if injector:
            injector.close()
    finish(args, kb.summary())
    return 0 if kb.reason in ('done', 'cancel') else 1


if __name__ == '__main__':
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        pass
