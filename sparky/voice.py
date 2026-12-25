"""The voice: local text-to-speech (Piper or Kokoro), spoken sentence by sentence as text arrives."""
import math
import os
import queue
import re
import struct
import subprocess
import threading
import time

_EMOJI = re.compile('[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0000FE0F\U0000200D\U00002190-\U000021FF\U00002B00-\U00002BFF]')
_SENTENCE = re.compile(r'(.+?(?:[.!?…]+["\')\]]?|\n))(?:\s+|$)', re.S)


def speakable(text):
    """Strip what a synthesizer would read out literally."""
    text = re.sub(r'```.*?```', ' (code is on screen) ', text, flags=re.S)
    text = re.sub(r'https?://\S+', 'a link', text)
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    text = re.sub(r'[*_`#>|~]+', '', text)
    text = _EMOJI.sub('', text)
    return re.sub(r'\s+', ' ', text).strip()


class SentenceStream:
    """Turns a stream of text deltas into whole sentences."""

    def __init__(self):
        self.buf = ''

    def feed(self, delta):
        self.buf += delta
        out = []
        while True:
            m = _SENTENCE.match(self.buf)
            # hold a sentence back until we know it has really ended
            if not m or m.end() == len(self.buf) and not self.buf.endswith('\n'):
                break
            out.append(m.group(1))
            self.buf = self.buf[m.end():]
        return [s for s in (speakable(s) for s in out) if s]

    def flush(self):
        rest, self.buf = speakable(self.buf), ''
        return [rest] if rest else []


def tone(notes, rate=22050, volume=0.25):
    """PCM for a short chime: notes are (frequency_hz, seconds)."""
    pcm = bytearray()
    for freq, secs in notes:
        n = int(rate * secs)
        for i in range(n):
            env = min(1.0, i / (rate * 0.01), (n - i) / (rate * 0.03))
            pcm += struct.pack('<h', int(32767 * volume * env * math.sin(2 * math.pi * freq * i / rate)))
    return bytes(pcm)


def sweep(f0, f1, secs, curve=1.6, harmonics=((1, 1.0), (2, 0.22)), fade=1.4, wobble=None,
          volume=0.2, rate=22050):
    """PCM for a gliding tone: pitch runs f0 -> f1 (curve > 1 starts slowly and
    then lets go), loudness dies away with it. `wobble` = (depth, hz_start,
    hz_end) adds a flutter that slows down, like something spinning to rest."""
    import numpy as np
    t = np.arange(int(rate * secs)) / rate
    x = t / secs
    freq = f0 * (f1 / f0) ** (x ** curve)
    if wobble:
        depth, w0, w1 = wobble
        freq = freq * (1 + depth * np.sin(2 * np.pi * np.cumsum(w0 * (w1 / w0) ** x) / rate))
    phase = 2 * np.pi * np.cumsum(freq) / rate
    wave = sum(a * np.sin(k * phase) for k, a in harmonics) / sum(a for _, a in harmonics)
    env = np.minimum(1.0, t / 0.008) * (1 - x) ** fade
    return (wave * env * volume * 32767).astype('<i2').tobytes()


# Named sound effects. These three are synthesised power-downs; recorded
# ones from sounds/*.raw are added below.
SOUNDS = {
    'glide': sweep(520, 130, 0.45, curve=1.7, fade=1.3),
    'spin': sweep(620, 80, 0.65, curve=1.2, harmonics=((1, 1.0), (2, 0.3), (3, 0.1)),
                  wobble=(0.02, 18, 3), fade=1.1),
    'drop': tone([(660, 0.06)], volume=0.2) + sweep(660, 330, 0.30, curve=0.9, fade=1.6),
}

# Recorded effects join the synthesised ones, by file name. Two places are searched: your own folder
# (~/.local/share/sparky/sounds, which updates never touch) and sparky/sounds in the install.
_USER_SOUNDS = os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'sparky', 'sounds')
_SOUND_DIRS = [_USER_SOUNDS, os.path.join(os.path.dirname(os.path.realpath(__file__)), 'sounds')]


def _find_sound(name):
    for folder in _SOUND_DIRS:
        path = os.path.join(folder, os.path.basename(name) + '.raw')
        if os.path.isfile(path):
            return path
    return None


for _folder in reversed(_SOUND_DIRS):       # the user's folder wins
    for _name in sorted(os.listdir(_folder)) if os.path.isdir(_folder) else []:
        if _name.endswith('.raw'):
            with open(os.path.join(_folder, _name), 'rb') as _f:
                SOUNDS[_name[:-4]] = _f.read()


def get_sound(name):
    """A named effect, picking up files added to the sounds folders after start-up."""
    if name and name not in SOUNDS:
        path = _find_sound(name)
        if path:
            with open(path, 'rb') as f:
                SOUNDS[name] = f.read()
    return SOUNDS.get(name)


def scaled(pcm, volume):
    if abs(volume - 1.0) < 0.01:
        return pcm
    import numpy as np
    a = np.frombuffer(pcm, dtype='<i2').astype(np.float32) * volume
    return np.clip(a, -32767, 32767).astype('<i2').tobytes()


CHIMES = {
    'wake': tone([(660, 0.07), (880, 0.10)]),
    'accept': tone([(880, 0.06)]),
    'done': tone([(880, 0.06), (660, 0.09)]),
    'error': tone([(220, 0.18)]),
}


class Ambient:
    """A quiet sound that keeps going while Sparky works, so silence never
    has to be read as either "busy" or "stuck"."""

    def __init__(self):
        self._stop = threading.Event()
        self._thread = None
        self._proc = None

    @property
    def running(self):
        return bool(self._thread and self._thread.is_alive())

    def start(self, pcm, period=2.0, volume=1.0, settle_after=0, settled_volume=0.5, rate=22050):
        """`settle_after` seconds in, drop to `settled_volume` of the level:
        present at first, then part of the background on a long job."""
        if self.running or not pcm:
            return
        self._stop.clear()
        continuous = len(pcm) / 2 / rate >= 2.0     # a loop rather than a tick
        levels = (scaled(pcm, volume), scaled(pcm, volume * settled_volume))
        self._thread = threading.Thread(
            target=self._run, args=(levels, period, rate, continuous, settle_after),
            daemon=True, name='ambient')
        self._thread.start()

    def stop(self):
        self._stop.set()
        proc = self._proc
        if proc and proc.poll() is None:
            proc.kill()

    def _run(self, levels, period, rate, continuous, settle_after):
        import time
        cmd = ['aplay', '-q', '-t', 'raw', '-f', 'S16_LE', '-r', str(rate), '-c', '1']
        began = time.monotonic()
        current = lambda: levels[1 if settle_after and time.monotonic() - began >= settle_after else 0]
        step = rate * 2 // 2        # feed half a second at a time so level changes land soon
        while not self._stop.is_set():
            self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
            try:
                if continuous:      # one player fed over and over: no gap at the seam
                    pos = 0
                    while not self._stop.is_set():
                        pcm = current()
                        self._proc.stdin.write(pcm[pos:pos + step])
                        pos = (pos + step) % len(pcm)
                else:
                    self._proc.stdin.write(current())
                    self._proc.stdin.close()
                    self._proc.wait()
            except (BrokenPipeError, OSError):
                pass
            if not continuous:
                self._stop.wait(max(0.2, period - len(levels[0]) / 2 / rate))


class PiperEngine:
    """Piper: small and very fast. Voices are single .onnx files in the voices folder."""

    def __init__(self, folder, name):
        from piper_tts import PiperVoice
        self.voice = PiperVoice.load(os.path.join(folder, name + '.onnx'))
        self.rate = self.voice.config.sample_rate

    def synth(self, text, speed=1.0):
        from piper_tts import SynthesisConfig
        cfg = SynthesisConfig(length_scale=1 / speed) if speed != 1.0 else None
        return b''.join(c.audio_int16_bytes for c in self.voice.synthesize(text, cfg))


class KokoroEngine:
    """Kokoro: more natural, a few times slower, still faster than real time on a CPU.

    Files live in voices/kokoro/. `fast` picks the quantised model: about half
    the rendering time, at some cost in quality."""
    rate = 24000

    def __init__(self, folder, name, fast=False):
        import numpy
        from kokoro_onnx import Kokoro
        self.np = numpy
        folder = os.path.join(folder, 'kokoro')
        model = 'kokoro-v1.0.int8.onnx' if fast else 'kokoro-v1.0.onnx'
        self.kokoro = Kokoro(os.path.join(folder, model), os.path.join(folder, 'voices-v1.0.bin'))
        if name not in self.kokoro.get_voices():
            raise ValueError(f'no Kokoro voice called {name!r}')
        self.name = name
        self.lang = 'en-gb' if name.startswith('b') else 'en-us'   # bm_/bf_ are the British voices
        self.synth('Ready.')        # the first call is slow; pay for it at start-up

    def synth(self, text, speed=1.0):
        audio, _ = self.kokoro.create(text, voice=self.name, speed=speed, lang=self.lang)
        return (self.np.clip(audio, -1, 1) * 32767).astype('<i2').tobytes()


def load_engine(folder, name, fast=False):
    """'kokoro:am_puck' is a Kokoro voice; anything else is a Piper voice file."""
    if name.startswith('kokoro:'):
        return KokoroEngine(folder, name.split(':', 1)[1], fast)
    return PiperEngine(folder, name)


class Voice:
    """Speaks sentences and plays effects, in order.

    Two threads: one turns text into sound, the other plays it, so the next
    sentence is rendered while the current one is being spoken."""

    LATENCY = 0.12      # the player takes a moment to start sounding
    REWIND = 0.15       # repeated on resume, so that no syllable is lost

    def __init__(self, engine, on_speaking=lambda on: None, on_idle=lambda: None, speed=lambda: 1.0,
                 on_level=lambda v: None):
        self.engine = engine
        self.on_level = on_level    # loudness (0..1) of the speech as it plays, 30 times a second
        self.rate = engine.rate
        self.speed = speed          # read for every sentence, so it can change live
        self.on_speaking = on_speaking
        self.on_idle = on_idle      # nothing left to play, speech or effect
        self._q = queue.Queue()                 # waiting to be rendered
        self._ready = queue.Queue(maxsize=4)    # rendered, waiting to be played
        self._gen = 0
        self._count = 0     # items of this generation not yet finished
        self._texts = 0     # of those, how many are speech
        self._owed = False  # speech was queued: on_speaking(False) is owed when it ends
        self.audible = False    # speech has started to sound (a pause keeps it; more may still be rendering)
        self._player = None
        self._cut = None     # (player, when) for the one pause() killed, as opposed to stop()
        self._lock = threading.Lock()
        self._go = threading.Event()   # cleared while paused
        self._go.set()
        threading.Thread(target=self._render, daemon=True, name='voice-render').start()
        threading.Thread(target=self._run, daemon=True, name='voice').start()

    def _put(self, kind, payload):
        with self._lock:
            self._count += 1
            if kind == 'text':
                self._texts += 1
                self._owed = True
            self._q.put((self._gen, kind, payload))

    def say(self, text):
        for sentence in ([text] if isinstance(text, str) else text):
            if sentence:
                self._put('text', sentence)

    def chime(self, name):
        self.play(CHIMES[name])

    def play(self, pcm):
        """Queue raw 22.05 kHz mono PCM (a sound effect)."""
        self._put('pcm', pcm)

    def stop(self):
        """Fall silent now and forget anything queued."""
        with self._lock:
            old = self._gen
            self._gen += 1
            self._count = self._texts = 0
            self.audible = False
            if self._player and self._player.poll() is None:
                self._player.kill()
        self._go.set()
        try:    # wake the player so it reports the end of speech at once
            self._ready.put_nowait((old, 'skip', None, 0))
        except queue.Full:
            pass    # it has stale items to work through and will notice anyway

    def pause(self):
        """Hold mid-sentence (someone started talking); resume() or stop() follows."""
        # Kill, never freeze: a stopped aplay stalls the audio graph and the sound card
        # loops its last fragment as a loud buzz. _play() starts a new one on resume.
        with self._lock:
            self._go.clear()
            if self._player and self._player.poll() is None:
                self._cut = (self._player, time.monotonic())
                self._player.kill()

    def resume(self):
        self._go.set()

    @property
    def paused(self):
        return not self._go.is_set()

    @property
    def speaking(self):
        """There is speech to deliver: being rendered, playing, or queued."""
        return self._texts > 0

    @property
    def pending(self):
        return self.speaking or not self._q.empty() or not self._ready.empty()

    def _meter(self, pcm, rate, done):
        """Report how loud the speech is at each moment, paced with the playback and held while paused."""
        import numpy as np
        x = np.frombuffer(pcm, dtype='<i2').astype(np.float32)
        n = max(1, rate // 30)
        frames = x[:len(x) // n * n].reshape(-1, n)
        env = np.clip(np.sqrt((frames ** 2).mean(axis=1)) / 7000.0, 0.0, 1.0)
        played, last = -self.LATENCY, time.monotonic()
        while not done.is_set():
            time.sleep(1 / 30)
            now = time.monotonic()
            going = self._go.is_set()
            if going:
                played += now - last
            last = now
            i = int(played * 30)
            if i >= len(env):
                break
            if i >= 0:
                self.on_level(float(env[i]) if going else 0.0)
        self.on_level(0.0)

    def _play(self, pcm, rate, gen, meter=False):
        """Play one piece to the end, picking up where it left off after each pause; stop() ends it."""
        done = threading.Event()    # one meter for the whole piece, however many players it takes
        if meter:
            threading.Thread(target=self._meter, args=(pcm, rate, done), daemon=True, name='meter').start()
        try:
            offset = 0
            while offset < len(pcm):
                self._go.wait()
                with self._lock:        # pause() and stop() see the new player, or we see them
                    if gen != self._gen:
                        return
                    if not self._go.is_set():
                        continue
                    player = self._player = subprocess.Popen(
                        ['aplay', '-q', '-t', 'raw', '-f', 'S16_LE', '-r', str(rate), '-c', '1'],
                        stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
                    began = time.monotonic()
                    if meter:           # speech, not an effect
                        self.audible = True
                try:
                    player.stdin.write(pcm[offset:])
                except BrokenPipeError:
                    pass
                try:
                    player.stdin.close()
                except BrokenPipeError:
                    pass
                player.wait()
                with self._lock:
                    cut, self._cut = self._cut, None
                # a return code of 0 or more: it finished by itself just as the pause arrived
                if not cut or cut[0] is not player or player.returncode >= 0:
                    return
                heard = cut[1] - began - self.LATENCY - self.REWIND
                # whole samples only: an odd offset would turn the rest into noise
                offset = min(len(pcm), offset + 2 * max(0, int(heard * rate)))
        finally:
            done.set()

    def _render(self):
        while True:
            gen, kind, payload = self._q.get()
            pcm, rate = payload, 22050
            if kind == 'text':
                pcm, rate = None, self.rate
                if gen == self._gen:
                    try:
                        pcm = self.engine.synth(payload, self.speed())
                    except Exception as e:  # noqa: BLE001 - never let the voice thread die
                        print('voice error:', e, flush=True)
            self._ready.put((gen, kind, pcm, rate))

    def _run(self):
        live = False    # on_speaking(True) has been sent for the speech now playing
        while True:
            gen, kind, pcm, rate = self._ready.get()
            self._go.wait()
            if gen == self._gen and pcm:
                if kind == 'text' and not live:
                    live = True
                    self.on_speaking(True)
                try:
                    self._play(pcm, rate, gen, meter=(kind == 'text'))
                except Exception as e:  # noqa: BLE001
                    print('voice error:', e, flush=True)
            with self._lock:
                if gen == self._gen:
                    self._count -= 1
                    if kind == 'text':
                        self._texts -= 1
                if self._texts == 0:
                    self.audible = False
                ended = self._owed and self._texts == 0
                if ended:
                    self._owed = False
                idle = self._count == 0
            if ended:
                live = False
                self.on_speaking(False)
            elif idle:
                self.on_idle()
