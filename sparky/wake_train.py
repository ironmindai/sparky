"""Teach the keyword spotter a word from a few recordings of the user's voice.

    positives: clips of the word (each contains the word once, with a little
               silence around it)
    negatives: ordinary speech without the word, and the sound of the room

Each positive is stretched, scaled and mixed into room noise a few dozen ways,
so thirty recordings become several hundred examples. Training takes seconds.
"""
import numpy as np

from .wake import RATE, WINDOW, Features, Head, window_end, windows


def speech_span(audio, floor_ratio=0.12):
    """(start, end) in seconds of the loud part of a clip, or None if it is silent."""
    frame = 320
    n = len(audio) // frame
    if n < 3:
        return None
    level = np.sqrt((audio[:n * frame].astype(np.float32).reshape(n, frame) ** 2).mean(axis=1))
    if level.max() < 80:
        return None
    loud = np.where(level > max(40.0, level.max() * floor_ratio))[0]
    return loud[0] * frame / RATE, (loud[-1] + 1) * frame / RATE


def retime(audio, factor):
    """Speed up (factor > 1) or slow down, by plain resampling."""
    n = int(len(audio) / factor)
    return np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio.astype(np.float32))


def variants(audio, room, rng, count):
    """`count` altered copies of a clip: faster, slower, quieter, louder, noisier."""
    out = []
    for _ in range(count):
        x = retime(audio, rng.uniform(0.85, 1.18))
        x = x * np.exp(rng.uniform(np.log(0.15), np.log(2.0)))
        if len(room):
            start = rng.integers(0, max(1, len(room) - len(x)))
            noise = room[start:start + len(x)]
            if len(noise) < len(x):
                noise = np.resize(noise, len(x))
            x = x + noise.astype(np.float32) * rng.uniform(0.0, 2.0)
        out.append(np.clip(x, -32768, 32767).astype(np.int16))
    return out


def noises(seed=2, seconds=4):
    """Made-up garage sounds that are never the word: hiss, road rumble, and clunks, clicks and squeaks, each from
    near silence to loud. A room recording of a few seconds does not cover what a day brings."""
    rng = np.random.default_rng(seed)
    n = seconds * RATE
    out = []
    for level in (5, 30, 120, 400, 1200):
        for _ in range(3):
            hiss = rng.standard_normal(n)
            rumble = np.cumsum(rng.standard_normal(n))
            rumble -= np.convolve(rumble, np.ones(400) / 400, 'same')
            rumble *= (1 + 0.6 * np.sin(2 * np.pi * rng.uniform(0.1, 0.6) * np.arange(n) / RATE)) / rumble.std()
            clunks = rng.standard_normal(n) * 0.03
            for _ in range(int(seconds * 1.5)):
                m = int(rng.integers(400, 4000))
                at = int(rng.integers(0, n - m))
                t = np.arange(m)
                pitch = rng.uniform(80, 3500) * (1 + rng.uniform(-0.2, 0.2) * t / m)
                hit = rng.standard_normal(m) * rng.uniform(0, 1) + np.sin(2 * np.pi * pitch * t / RATE)
                clunks[at:at + m] += hit * np.exp(-t / (m / 5)) * rng.uniform(1, 8)
            for x in (hiss, rumble, clunks):
                out.append(np.clip(x / np.sqrt(np.mean(x ** 2)) * level, -32768, 32767).astype(np.int16))
    return out


def examples(features, positives, negatives, room, seed=1, copies=24):
    """Turn recordings into (X, y) rows for the classifier."""
    rng = np.random.default_rng(seed)
    pos, neg = [], []
    pad = np.zeros(int(0.6 * RATE), dtype=np.int16)
    for clip in positives:
        span = speech_span(clip)
        if span is None:
            continue
        for v in [clip] + variants(clip, room, rng, copies):
            # re-find the word in the altered clip (its timing moved)
            s = speech_span(v)
            if s is None:
                continue
            w = windows(features.clip(np.concatenate([pad, v, pad])))
            for i in range(len(w)):
                t = window_end(i) - len(pad) / RATE      # where this window ends, in the clip
                if s[1] - 0.15 <= t <= s[1] + 0.45:
                    pos.append(w[i])
                elif t < s[0] - 0.1 or t > s[1] + 1.8:
                    neg.append(w[i])     # before the word, or long after it: not the moment
    for clip in negatives:
        for v in [clip] + variants(clip, room, rng, 2):
            neg.extend(windows(features.clip(np.concatenate([pad, v, pad]))))
    if len(room):       # the room on its own, in slices
        for start in range(0, len(room) - 3 * RATE, 2 * RATE):
            neg.extend(windows(features.clip(room[start:start + 3 * RATE])))
    return np.array(pos, dtype=np.float32), np.array(neg, dtype=np.float32)


def fit(pos, neg, word='', epochs=400, lr=0.05, l2=1e-3, neg_weight=3.0, seed=0):
    """Logistic regression by gradient descent (numpy only)."""
    X = np.vstack([pos, neg])
    y = np.concatenate([np.ones(len(pos)), np.zeros(len(neg))])
    mean, scale = X.mean(axis=0), X.std(axis=0) + 1e-3
    X = (X - mean) / scale
    weight = np.where(y == 1, len(neg) / max(1, len(pos)) / neg_weight, 1.0)
    weight /= weight.mean()
    w, b = np.zeros(X.shape[1]), 0.0
    m, v, m_b, v_b = np.zeros_like(w), np.zeros_like(w), 0.0, 0.0
    rng = np.random.default_rng(seed)
    for step in range(1, epochs + 1):
        batch = rng.choice(len(X), size=min(len(X), 4096), replace=False)
        p = 1 / (1 + np.exp(-np.clip(X[batch] @ w + b, -30, 30)))
        err = (p - y[batch]) * weight[batch]
        g, gb = X[batch].T @ err / len(batch) + l2 * w, err.mean()
        m, v = 0.9 * m + 0.1 * g, 0.999 * v + 0.001 * g * g
        m_b, v_b = 0.9 * m_b + 0.1 * gb, 0.999 * v_b + 0.001 * gb * gb
        w -= lr * (m / (1 - 0.9 ** step)) / (np.sqrt(v / (1 - 0.999 ** step)) + 1e-8)
        b -= lr * (m_b / (1 - 0.9 ** step)) / (np.sqrt(v_b / (1 - 0.999 ** step)) + 1e-8)
    return Head(w, b, mean, scale, 0.5, word)


def pick_threshold(head, held_out_negatives, seconds, per_hour=1.0):
    """Lowest threshold that stays under `per_hour` false triggers on audio the model never saw."""
    scores = head.score(held_out_negatives) if len(held_out_negatives) else np.zeros(1)
    for t in np.arange(0.5, 0.995, 0.005):
        # each run of high scores counts once
        above = scores >= t
        fires = int(np.sum(above[1:] & ~above[:-1])) + int(above[0]) if len(above) else 0
        if fires / max(seconds, 1) * 3600 <= per_hour:
            return float(t)
    return 0.99


def stream_test(head, features, audio):
    """Run a clip through the real streaming detector; returns detection times."""
    from .wake import Detector
    d = Detector(head, features)
    hits = []
    for i in range(0, len(audio), 480):
        hits += d.feed(audio[i:i + 480])
    return [t for t, _ in hits]
