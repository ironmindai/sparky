"""Keyword spotting trained on the user's own voice.

Whisper turns speech into text, which is slow and makes words up when the audio
is short or garbled. This does something narrower and much faster: it answers
"did the word I was taught just end?" for every 80 ms of audio, with no text
involved, in about 2 ms of one CPU core.

How it works:
  1. A general speech-feature network (Google's `speech_embedding`, packaged by
     the openWakeWord project, two ONNX files in sparky/wake/) turns audio into
     one 96-number summary per 80 ms. It was trained by others on a huge amount
     of real speech and is never changed here.
  2. A tiny classifier (logistic regression) looks at the last ~1 s of those
     summaries and says yes or no. This is the only thing trained on the user's
     recordings, so a few dozen samples are enough.

The feature maths follows openWakeWord exactly (checked: identical output).
Needs only numpy and onnxruntime.
"""
import os

import numpy as np

ACTIVE_WORDS = ('sparky', 'stop')   # the words Sparky listens for; other recordings only serve as 'not this'
MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'wake')
RATE = 16000
CHUNK = 1280        # 80 ms: one new feature frame per chunk
CONTEXT = 480       # samples of history the mel-spectrogram needs
MEL_WINDOW = 76     # mel frames per embedding
WINDOW = 12         # embeddings the classifier looks at (about 1 s)
EMB_SECONDS = 0.785   # audio an embedding covers; embedding i ends at 0.08 * i + this


RELEASE = 'https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/'
FILES = ('melspectrogram.onnx', 'embedding_model.onnx')


def fetch(folder=MODELS, quiet=False):
    """Download the two small speech-feature models (about 2.4 MB, from the openWakeWord project) if missing.

    They are not part of this repository so that their own licence stays with them."""
    import urllib.request
    os.makedirs(folder, exist_ok=True)
    for name in FILES:
        path = os.path.join(folder, name)
        if os.path.isfile(path) and os.path.getsize(path) > 100_000:
            continue
        if not quiet:
            print(f'downloading {name} ...', flush=True)
        tmp = path + '.part'
        with urllib.request.urlopen(RELEASE + name, timeout=60) as r, open(tmp, 'wb') as f:
            f.write(r.read())
        os.replace(tmp, path)


def _session(path):
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    options.log_severity_level = 3
    return ort.InferenceSession(path, options, providers=['CPUExecutionProvider'])


class Features:
    """Audio (16 kHz, 16-bit) -> speech embeddings, one 96-number vector per 80 ms."""

    def __init__(self, folder=MODELS):
        if not all(os.path.isfile(os.path.join(folder, n)) for n in FILES):
            fetch(folder)
        self.melspec = _session(os.path.join(folder, 'melspectrogram.onnx'))
        self.embedding = _session(os.path.join(folder, 'embedding_model.onnx'))
        self._mel_in = self.melspec.get_inputs()[0].name
        self._emb_in = self.embedding.get_inputs()[0].name

    def mel(self, audio):
        out = self.melspec.run(None, {self._mel_in: audio.astype(np.float32)[None, :]})[0]
        return out.reshape(-1, 32) / 10 + 2

    def embed(self, windows):
        out = self.embedding.run(None, {self._emb_in: windows.astype(np.float32)[..., None]})[0]
        return out.reshape(len(windows), -1)

    def clip(self, audio):
        """A whole clip at once: every embedding it contains, in order."""
        mel = self.mel(audio)
        starts = range(0, len(mel) - MEL_WINDOW + 1, 8)
        if not starts:
            return np.zeros((0, 96), dtype=np.float32)
        return self.embed(np.stack([mel[i:i + MEL_WINDOW] for i in starts]))


def windows(emb):
    """(n, 96) embeddings -> (n - WINDOW + 1, WINDOW * 96): what the classifier sees."""
    if len(emb) < WINDOW:
        return np.zeros((0, WINDOW * 96), dtype=np.float32)
    return np.stack([emb[i:i + WINDOW].ravel() for i in range(len(emb) - WINDOW + 1)])


def window_end(i):
    """Audio time (s) at which classifier window `i` of a clip ends."""
    return 0.08 * (i + WINDOW - 1) + EMB_SECONDS


class Head:
    """The trained part: a standardised logistic regression."""

    def __init__(self, w, b, mean, scale, threshold=0.5, word=''):
        self.w, self.b, self.mean, self.scale = w, float(b), mean, scale
        self.threshold, self.word = float(threshold), word

    def score(self, x):
        z = ((x - self.mean) / self.scale) @ self.w + self.b
        return 1 / (1 + np.exp(-np.clip(z, -30, 30)))

    def save(self, path):
        np.savez(path, w=self.w, b=self.b, mean=self.mean, scale=self.scale,
                 threshold=self.threshold, word=self.word)

    @classmethod
    def load(cls, path):
        d = np.load(path, allow_pickle=False)
        return cls(d['w'], d['b'], d['mean'], d['scale'], d['threshold'], str(d['word']))


class Detector:
    """Streaming detection: feed raw microphone bytes, get the moments the word ended."""

    def __init__(self, head, features=None, lockout=1.2, patience=2):
        self.head, self.features = head, features or Features()
        self.lockout, self.patience = lockout, patience
        self.reset()

    def reset(self):
        rng = np.random.default_rng(0)
        self._pending = np.zeros(0, dtype=np.int16)
        self._tail = np.zeros(CONTEXT, dtype=np.int16)
        self._mels = np.ones((MEL_WINDOW, 32), dtype=np.float32)
        quiet = rng.integers(-100, 100, RATE * 3).astype(np.int16)
        self._feats = self.features.clip(quiet)[-WINDOW:].astype(np.float32)
        self._above, self._quiet_until, self.t = 0, 0.0, 0.0
        self.last_score = 0.0

    def feed(self, pcm):
        """bytes or int16 array, any length. Returns a list of (time, score) detections."""
        samples = np.frombuffer(pcm, dtype=np.int16) if isinstance(pcm, (bytes, bytearray)) else pcm
        self._pending = np.concatenate([self._pending, samples])
        found = []
        while len(self._pending) >= CHUNK:
            block = np.concatenate([self._tail, self._pending[:CHUNK]])
            self._pending = self._pending[CHUNK:]
            self._tail = block[-CONTEXT:]
            self.t += CHUNK / RATE
            self._mels = np.vstack([self._mels, self.features.mel(block)])[-MEL_WINDOW:]
            self._feats = np.vstack([self._feats, self.features.embed(self._mels[None])])[-WINDOW:]
            self.last_score = float(self.head.score(self._feats.ravel()[None])[0])
            self._above = self._above + 1 if self.last_score >= self.head.threshold else 0
            if self._above >= self.patience and self.t >= self._quiet_until:
                found.append((self.t, self.last_score))
                self._quiet_until = self.t + self.lockout
        return found


class MultiDetector:
    """Several trained words over one shared feature pipeline (the expensive part)."""

    def __init__(self, heads, features=None, lockout=1.2, patience=2):
        self.heads = dict(heads)
        self.features = features or Features()
        self.lockout, self.patience = lockout, patience
        self.reset()

    def reset(self):
        rng = np.random.default_rng(0)
        self._pending = np.zeros(0, dtype=np.int16)
        self._tail = np.zeros(CONTEXT, dtype=np.int16)
        self._mels = np.ones((MEL_WINDOW, 32), dtype=np.float32)
        quiet = rng.integers(-100, 100, RATE * 3).astype(np.int16)
        self._feats = self.features.clip(quiet)[-WINDOW:].astype(np.float32)
        self._above = {w: 0 for w in self.heads}
        self._quiet_until = {w: 0.0 for w in self.heads}
        self.t = 0.0
        self.scores = {w: 0.0 for w in self.heads}

    def feed(self, pcm):
        """Returns [(word, time, score)] for every word that just ended."""
        samples = np.frombuffer(pcm, dtype=np.int16) if isinstance(pcm, (bytes, bytearray)) else pcm
        self._pending = np.concatenate([self._pending, samples])
        found = []
        while len(self._pending) >= CHUNK:
            block = np.concatenate([self._tail, self._pending[:CHUNK]])
            self._pending = self._pending[CHUNK:]
            self._tail = block[-CONTEXT:]
            self.t += CHUNK / RATE
            self._mels = np.vstack([self._mels, self.features.mel(block)])[-MEL_WINDOW:]
            self._feats = np.vstack([self._feats, self.features.embed(self._mels[None])])[-WINDOW:]
            x = self._feats.ravel()[None]
            for word, head in self.heads.items():
                score = float(head.score(x)[0])
                self.scores[word] = score
                self._above[word] = self._above[word] + 1 if score >= head.threshold else 0
                if self._above[word] >= self.patience and self.t >= self._quiet_until[word]:
                    found.append((word, self.t, score))
                    self._quiet_until[word] = self.t + self.lockout
        return found


if __name__ == '__main__':      # python -m sparky.wake : fetch the feature models
    fetch()
    print('feature models are in', MODELS)
