"""A guided recording session that teaches Sparky words in the user's voice.

    sparky train sparky "hang on" stop

Sparky leads it aloud, one short prompt at a time, so no screen is needed.
Recordings are kept in ~/.local/share/sparky/wake-data/<word>/ so a word can be
re-trained later without recording again; models go to wake-models/<word>.npz.
Run with the Sparky environment (bin/sparky does).
"""
import os

for _var in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(_var, '3')      # training is short; do not take every core from the user

import json
import socket
import subprocess
import sys
import time

import numpy as np

from . import wake_train as T
from .wake import ACTIVE_WORDS, RATE, Detector, Features, Head

DATA = os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'sparky')
CLIPS, MODELS = os.path.join(DATA, 'wake-data'), os.path.join(DATA, 'wake-models')
SOCKET = os.path.join(os.environ.get('XDG_RUNTIME_DIR') or '/tmp', 'sparky.sock')
UI = bool(os.environ.get('SPARKY_TRAIN_JSON'))        # started from the extension: report as JSON lines
FAKE = bool(os.environ.get('SPARKY_TRAIN_FAKE'))      # test mode: synthetic "recordings", no microphone
PLAN = [('normally', 6, 'in your normal voice'), ('quietly', 4, 'quietly, as if someone is asleep nearby'),
        ('far', 4, 'from where you usually stand or sit when working, not close to the microphone')]


def ui(**event):
    """Progress for the extension's training panel (one JSON object per line)."""
    if UI:
        print(json.dumps(event), flush=True)


class Progress:
    done = total = 1

    @classmethod
    def plan(cls, words):
        cls.done, cls.total = 0, len(words) * (sum(c for _, c, _ in PLAN) + 2) + 3

    @classmethod
    def step(cls, label=''):
        cls.done += 1
        ui(phase='progress', frac=min(1.0, cls.done / cls.total), label=label)


def slug(word):
    return word.lower().replace(' ', '_')


class Daemon:
    """Talks to the running Sparky service: it speaks the prompts and stays deaf meanwhile."""

    def __init__(self):
        self.ok = False
        if FAKE:
            return
        try:
            self.sock = socket.socket(socket.AF_UNIX)
            self.sock.connect(SOCKET)
            self.reader = self.sock.makefile('r')
            self.reader.readline()
            self.ok = True
        except OSError:
            print('Sparky is not running; prompts will be printed only.')

    def send(self, **msg):
        if self.ok:
            self.sock.sendall((json.dumps(msg) + '\n').encode())

    def status(self):
        s = socket.socket(socket.AF_UNIX)
        s.connect(SOCKET)
        line = s.makefile('r').readline()
        s.close()
        return json.loads(line)

    def say(self, text):
        ui(phase='say', text=text)
        print(f'   sparky: {text}', flush=True)
        if not self.ok:
            return
        self.send(cmd='say', text=text)
        time.sleep(0.8)
        for _ in range(300):        # wait until it has finished speaking
            if not self.status().get('talking'):
                break
            time.sleep(0.15)
        time.sleep(0.25)

    def mute(self, on):
        self.send(cmd='deaf', on=on)
        time.sleep(1.0)


def beep():
    if FAKE:
        return
    t = np.arange(int(0.12 * 22050)) / 22050
    tone = (np.sin(2 * np.pi * 1320 * t) * 0.35 * np.hanning(len(t)) * 32767).astype('<i2').tobytes()
    # Never let the tick hang the session (an aplay once stuck inside the audio
    # system for minutes): give it a few seconds, then kill it and carry on.
    try:
        subprocess.run(['aplay', '-q', '-t', 'raw', '-f', 'S16_LE', '-r', '22050', '-c', '1'], input=tone,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
    except subprocess.TimeoutExpired:
        pass


_voice = None


def _fake_audio(kind, word, seconds):
    """Test mode only: what a person would have recorded, made by a speech synthesizer."""
    global _voice
    from piper_tts import PiperVoice, SynthesisConfig
    rng = np.random.default_rng(int(time.time() * 1000) % 2 ** 32)
    _voice = _voice or PiperVoice.load(os.path.join(DATA, 'voices', 'en_GB-alan-medium.onnx'))
    def say(t):
        pcm = b''.join(c.audio_int16_bytes for c in _voice.synthesize(t, SynthesisConfig(
            length_scale=float(rng.uniform(0.85, 1.25)), noise_scale=float(rng.uniform(0.4, 0.9)))))
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
        return np.interp(np.linspace(0, len(x) - 1, int(len(x) * RATE / _voice.config.sample_rate)), np.arange(len(x)), x)
    n = int(seconds * RATE)
    noise = rng.normal(0, 25, n)
    if kind == 'room':
        return noise.astype(np.int16)
    if kind == 'word':
        x = say(word)
        out = np.zeros(n); at = int(rng.uniform(0.2, 0.6) * RATE); out[at:at + len(x)] = x[:n - at]
        return np.clip(out + noise, -32768, 32767).astype(np.int16)
    talk = ["I was thinking about moving the bench closer to the window.", "The silicone needs another twenty minutes before it sets.",
            "Where did I put the small pliers, they were here a minute ago.", "Can you check whether the order has arrived yet?"]
    out = np.concatenate([say(t) for t in talk])[:n]
    return np.clip(np.pad(out, (0, n - len(out))) + noise, -32768, 32767).astype(np.int16)


def record(seconds, kind='word', word='', tick=True):
    """Seconds of audio from the echo-cancelled microphone, as int16. The tick that
    says "speak now" plays once the microphone is already running."""
    if FAKE:
        return _fake_audio(kind, word, seconds)
    cmd = ['pw-record', '--target', 'sparky_mic', '--rate', str(RATE), '--channels', '1', '--format', 's16', '--raw', '-']
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    time.sleep(0.35)
    if tick:
        beep()
    want = int(seconds * RATE) * 2
    data = b''
    while len(data) < want:
        chunk = proc.stdout.read(want - len(data))
        if not chunk:
            break
        data += chunk
    proc.kill()
    return np.frombuffer(data[:len(data) // 2 * 2], dtype='<i2')


def save(word, kind, clips):
    folder = os.path.join(CLIPS, slug(word), kind)
    os.makedirs(folder, exist_ok=True)
    stamp = int(time.time())
    for i, clip in enumerate(clips):
        np.save(os.path.join(folder, f'{stamp}_{i:02d}.npy'), clip)


def load(word, kind):
    folder = os.path.join(CLIPS, slug(word), kind)
    if not os.path.isdir(folder):
        return []
    return [np.load(os.path.join(folder, f)) for f in sorted(os.listdir(folder)) if f.endswith('.npy')]


def collect_word(d, word):
    """Record the word in a few ways. Returns how many clips were kept."""
    kept = []
    for label, count, how in PLAN:
        d.say(f'Say {word}, {how}. {count} times. Wait for each tick.')
        got = misses = 0
        for attempt in range(count * 3):
            if got == count:
                break
            ui(phase='record', on=True)
            clip = record(2.6, 'word', word)
            ui(phase='record', on=False)
            span = T.speech_span(clip)
            if span is None:
                misses += 1
                if misses == 1:
                    d.say("I didn't catch that. Again.")
                elif misses >= 4 and not got:
                    d.say("I can't hear you at all. Check the microphone and try again.")
                    raise SystemExit(2)
                continue
            if span[1] - span[0] > 1.9:
                d.say('That ran long. Just the word, please.')
                continue
            kept.append(clip)
            got += 1
            Progress.step(f'{word}: {label} {got}/{count}')
            print(f'      {label} {got}/{count}  (word {span[1] - span[0]:.1f}s, level {np.abs(clip).max()})')
    save(word, 'positive', kept)
    return len(kept)


def collect_background(d, word):
    d.say('Now talk normally about anything, like what you are working on. Fifteen seconds. Wait for the tick.')
    ui(phase='record', on=True)
    talk = record(15, 'talk')
    ui(phase='record', on=False)
    Progress.step()
    save(word, 'speech', [talk])
    d.say('Now stay quiet while I listen to the room. Ten seconds.')
    ui(phase='record', on=True)
    room = record(10, 'room')
    ui(phase='record', on=False)
    Progress.step()
    save(word, 'room', [room])


def known_words():
    """Every word that has recordings on disk."""
    if not os.path.isdir(CLIPS):
        return []
    return sorted(d.replace('_', ' ') for d in os.listdir(CLIPS) if load(d.replace('_', ' '), 'positive'))


def train(words):
    """Train the active words from the clips on disk.

    Every word with recordings counts as "not this word" for the others (including words no longer
    in use, like "hang on"), and so do the clips of mistakes kept while Sparky ran. All active words
    are trained together, whichever were just recorded: a word that has never heard the others as
    "not me" fires on them and on ordinary speech."""
    everyone = sorted(set(words) | set(known_words()))
    targets = [w for w in everyone if w in ACTIVE_WORDS and load(w, 'positive')]
    os.makedirs(MODELS, exist_ok=True)
    features = Features()
    rooms = [c for w in everyone for c in load(w, 'room')]
    room = np.concatenate(rooms) if rooms else np.zeros(0, dtype=np.int16)
    speech = [c for w in everyone for c in load(w, 'speech')]
    results = {}
    for word in targets:
        positives = load(word, 'positive')
        others = [c for w in everyone if w != word for c in load(w, 'positive')]
        mistakes = load(word, 'false')
        # The name wakes the machine from silence and noise alike, so it also learns made-up noises
        # and has to be surer than "stop", which only counts while it is talking or working.
        name = word != 'stop'
        pos, neg = T.examples(features, positives, speech + others + mistakes + (T.noises() if name else []), room)
        if not len(pos) or not len(neg):
            results[word] = None
            continue
        head = T.fit(pos, neg, word)
        head.threshold = 0.95 if name else 0.8
        head.save(os.path.join(MODELS, slug(word) + '.npz'))
        results[word] = (len(positives), len(pos), len(neg), len(mistakes))
    return results


def live_check(d, word):
    """Stream the microphone through the new detector so the user can see it work."""
    head = Head.load(os.path.join(MODELS, slug(word) + '.npz'))
    features = Features()
    out = {}
    for kind, prompt, seconds in (('hits', f'Say {word} a few times now. Eight seconds.', 8),
                                  ('false', 'Now say other things. Eight seconds.', 8)):
        d.say(prompt)
        ui(phase='record', on=True)
        audio = record(seconds, 'word' if kind == 'hits' else 'talk', word)
        ui(phase='record', on=False)
        Progress.step()
        det, hits = Detector(head, features), 0
        for i in range(0, len(audio), 480):
            hits += len(det.feed(audio[i:i + 480]))
        out[kind] = hits
        print(f'      {kind}: {hits}')
    return out


def main(argv):
    words = [a for a in argv if not a.startswith('-')]
    if not words:
        sys.exit('usage: sparky train WORD [WORD ...]   (add --retrain to rebuild from saved recordings)')
    d = Daemon()
    Progress.plan(words)
    if '--retrain' in argv:
        ui(phase='start', words=['learning from your room'])
        ui(phase='training')
        print(train(words))
        ui(phase='done')
        return
    d.mute(True)  # ignore everything else while recording
    try:
        ui(phase='start', words=words)
        d.say(f'Training session. {len(words)} word{"s" if len(words) > 1 else ""}. I am deaf to commands until we finish.')
        for word in words:
            n = collect_word(d, word)
            print(f'   {word}: {n} recordings kept')
        collect_background(d, words[0])
        d.say('Learning your voice. A few seconds.')
        ui(phase='training')
        results = train(words)
        Progress.step('trained')
        for word in words:
            if not results.get(word):
                d.say(f'I could not learn {word}. Try again in a quieter moment.')
                continue
            check = live_check(d, word)
            ui(phase='result', word=word, hits=check['hits'], false=check['false'])
            d.say(f'{word}: heard {check["hits"]} times when you said it, and {check["false"]} false triggers.')
    finally:
        d.mute(False)
        ui(phase='done')


if __name__ == '__main__':
    main(sys.argv[1:])
