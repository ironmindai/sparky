"""The ears: microphone -> voice-activity segments -> local Whisper transcripts.

Nothing leaves the machine: audio is transcribed locally and only the text of
an utterance addressed to Sparky is ever passed on.
"""
import array
import collections
import glob
import os
import re
import subprocess
import threading
import time

RATE = 16000
FRAME_MS = 30
FRAME_BYTES = RATE * FRAME_MS // 1000 * 2
# This long without speech and he has probably finished: the face shows "processing" while the segmenter
# waits out the rest of its end silence and the words are transcribed.
PAUSE_FRAMES = 500 // FRAME_MS
# Listening for "stop" while Sparky talks (see Ears._watch_for_stop), all in frames.
STOP_AFTER_HIT = (8, 20)    # after the detector fires: read the words 240 ms later, and once more 600 ms after that
STOP_EVERY = 20             # without a hit, read them every 600 ms for as long as someone is talking
STOP_WINDOW = 50            # how much is read each time (1.5 s)

# Things Whisper invents from noise or silence.
HALLUCINATIONS = {'', 'you', 'thank you', 'thanks', 'thanks for watching', 'bye', 'okay', 'so',
                  'the', 'i', 'uh', 'um', 'hmm', 'thank you for watching', 'thank you very much'}


def plain(text):
    return ' '.join(re.sub(r'[^a-z0-9\' ]+', ' ', text.lower()).split())


def plausible(text, seconds):
    """Could a person have said this in that time? Whisper answers a short or
    garbled clip with stock phrases from its training data ("Thanks for
    watching. Bye. Bye."), often far more words than fit."""
    return len(text.split()) <= 2 + 5 * seconds


def loudness(frames, seconds=1.0, percentile=85):
    """How loud the last `seconds` of a run of frames were: a high percentile of
    the per-frame RMS (int16), so the pause around a short word does not dilute it."""
    levels = []
    for frame in list(frames)[-int(seconds * 1000 // FRAME_MS):]:
        samples = array.array('h', frame)
        levels.append((sum(s * s for s in samples) / len(samples)) ** 0.5)
    return sorted(levels)[len(levels) * percentile // 100] if levels else 0.0


def gated(frames, floor=0.1, hang=8):
    """The frames with everything far quieter than the loudest of them turned to silence. What is left of
    Sparky's own voice after echo cancelling sits well below a person, but is still words to Whisper."""
    levels = [loudness([f]) for f in frames]
    limit = floor * max(levels, default=0)
    return b''.join(f if max(levels[max(0, i - hang):i + hang + 1]) >= limit else bytes(len(f)) for i, f in enumerate(frames))


def find_handy_parakeet():
    """The Parakeet .gguf the Handy app downloaded: its own models folder, else the Hugging Face cache."""
    data = os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
    hf = os.environ.get('HF_HUB_CACHE') or os.path.join(
        os.environ.get('HF_HOME') or os.path.expanduser('~/.cache/huggingface'), 'hub')
    for pattern in (os.path.join(glob.escape(data), 'com.pais.handy/models/parakeet*.gguf'),
                    os.path.join(glob.escape(hf), 'models--*parakeet*/snapshots/*/*.gguf')):
        found = sorted(glob.glob(pattern))
        if found:
            return found[-1]
    return None


class Segmenter:
    """Cuts a stream of 30 ms frames into utterances.

    A frame counts as speech only if the voice detector says so AND it is
    clearly louder than the recent background. That background may itself be
    speech (a radio, a film, shop chatter), which a voice detector alone would
    follow forever; a person addressing the machine is louder than the room.
    """

    def __init__(self, vad_level=2, end_silence_ms=900, max_seconds=60, min_rms=120, ratio=2.2, speak_rms=300):
        import webrtcvad
        self.vad = webrtcvad.Vad(vad_level)
        self.end_frames = end_silence_ms // FRAME_MS
        self.max_frames = int(max_seconds * 1000 // FRAME_MS)
        self.min_rms, self.ratio, self.speak_rms = min_rms, ratio, speak_rms
        self.floor = collections.deque(maxlen=200)   # ~6 s of background level
        self.echo = collections.deque(maxlen=200)    # what is left of Sparky's own voice
        self.active = False
        self.last_rms = 0.0
        self.reset()

    def reset(self):
        self.pre = collections.deque(maxlen=10)       # 300 ms of lead-in
        self.recent = collections.deque(maxlen=8)
        self.voiced, self.silence, self.active = [], 0, False
        self.levels, self.onset_limit = [], 0.0   # loudness of the current utterance, for tuning

    def threshold(self, speaking=False):
        floor = sorted(self.floor)[len(self.floor) // 2] if len(self.floor) >= 30 else 0
        level = max(self.min_rms, floor * self.ratio)
        if speaking:
            # Echo cancellation leaves a residue of Sparky's own voice; a
            # person has to be clearly above its louder moments to count.
            echo = sorted(self.echo)[len(self.echo) * 9 // 10] if len(self.echo) >= 15 else 0
            level = max(level, self.speak_rms, echo * 1.6)
        return level

    def push(self, frame, speaking=False):
        """Feed one frame; returns the PCM of a finished utterance, or None.
        `speaking` is true while Sparky's own voice is playing."""
        import numpy as np
        rms = float(np.sqrt(np.mean(np.frombuffer(frame, dtype=np.int16).astype(np.float32) ** 2)))
        self.last_rms = rms
        limit = self.threshold(speaking)
        speech = rms > limit and self.vad.is_speech(frame, RATE)
        if not self.active:
            (self.echo if speaking else self.floor).append(rms)
            self.pre.append(frame)
            self.recent.append(speech)
            if sum(self.recent) >= 5:
                self.active, self.silence = True, 0
                self.voiced = list(self.pre)
                self.recent.clear()
                self.levels, self.onset_limit = [rms], limit
            return None
        # Once he is talking, what counts as still talking is judged against how
        # loud he is: the tail of a sentence and the room's murmur are far below
        # a spoken word, and must not keep the utterance open (and delay the reply).
        if speech and self.levels and rms < 0.2 * sorted(self.levels)[len(self.levels) // 2]:
            speech = False
        self.voiced.append(frame)
        self.silence = 0 if speech else self.silence + 1
        if speech:
            self.levels.append(rms)
        if self.silence >= self.end_frames or len(self.voiced) >= self.max_frames:
            pcm = b''.join(self.voiced[:len(self.voiced) - self.silence + 8])
            self.reset()
            return pcm if len(pcm) >= RATE * 2 * 0.35 else None
        return None


class Ears(threading.Thread):
    def __init__(self, on_utterance, on_hearing=lambda on: None, model='small.en', device='auto',
                 hint=None, is_speaking=lambda: False, mic_target='sparky_mic',
                 on_partial=None, early='auto', wake_heads=None, on_wake=None, on_level=None, skip_check=None,
                 detector_min_loudness=200, on_processing=lambda on: None,
                 stop_wanted=lambda: False, on_stop_words=None, **segmenter):
        super().__init__(daemon=True, name='ears')
        self.on_utterance = on_utterance
        self.on_hearing = on_hearing
        self.on_processing = on_processing
        self.processing = False
        # True while only a stop may cut in on Sparky's speech: then short pieces are read as they are spoken.
        self.stop_wanted, self.on_stop_words = stop_wanted, on_stop_words
        self.stop_due = []               # frames left until each read that a "stop" detector hit asked for
        self.stop_wait = 0               # frames until the next read without a hit
        self.model_name, self.device = model, device
        self.parakeet = False            # set once Parakeet has actually loaded
        self.hint = hint
        self.is_speaking = is_speaking   # true while Sparky itself is talking
        self.mic_target = mic_target
        self.source = None
        # Peek at an utterance while it is still being spoken, so the name
        # can be acknowledged at once. Only worth it where transcription is
        # near-instant ('auto' = when running on the GPU).
        self.on_partial = on_partial
        self.early = early
        self.segmenter_options = segmenter
        # A keyword spotter taught from the user's own recordings (sparky/wake.py):
        # it hears the name the moment it ends, without waiting for the sentence or Whisper.
        self.wake_heads, self.on_wake = wake_heads, on_wake
        self.detector_min_loudness = detector_min_loudness  # a detector hit on quieter sound does not count; 0 = off
        self.on_level = on_level        # microphone loudness, every 30 ms frame
        self.skip_check = skip_check    # may idle room talk be dropped unheard when the name detector heard nothing?
        self.name_peak = 0.0            # highest 'sparky' score during the utterance in progress
        self.skipped = 0
        self.ring = collections.deque(maxlen=90)     # the last ~2.7 s of audio, kept so a detector hit can be saved
        self.detector = None
        self.paused = False
        self.ready = threading.Event()
        self.backend = None

    @staticmethod
    def _preload_cuda():
        """Make the pip-installed CUDA libraries findable: CTranslate2 opens
        them by name, and a library already loaded satisfies that."""
        import ctypes
        import glob
        import site
        for base in site.getsitepackages():
            for pattern in ('nvidia/cublas/lib/libcublas*.so.*', 'nvidia/cudnn/lib/libcudnn*.so.*'):
                for lib in sorted(glob.glob(f'{base}/{pattern}')):
                    try:
                        ctypes.CDLL(lib, mode=ctypes.RTLD_GLOBAL)
                    except OSError:
                        pass

    def _load_parakeet(self):
        """A transcribe.cpp session on a .gguf model: by default the Parakeet the Handy app downloaded."""
        import numpy as np
        import transcribe_cpp
        if self.model_name == 'parakeet':
            path = find_handy_parakeet()
            if not path:
                raise FileNotFoundError('no Parakeet .gguf from Handy found (Handy folder or Hugging Face cache)')
        else:
            path = os.path.expanduser(self.model_name)
        # The library logs many debug lines per utterance; keep only its errors (level 3).
        transcribe_cpp.set_log_callback(
            lambda level, msg: print(f'transcribe.cpp: {msg.rstrip()}', flush=True) if level == 3 else None)
        threads = min(4, os.cpu_count() or 4)
        session, where = None, 'cpu'
        if self.device != 'cpu':     # Vulkan on the discrete GPU (like Handy), else any GPU, else the CPU
            try:
                devs = [d for d in transcribe_cpp.backends() if d.kind == 'vulkan']
                devs.sort(key=lambda d: d.device_type != 'gpu')
                if devs:
                    session = transcribe_cpp.Model(path, backend='vulkan', device=devs[0]).session(n_threads=threads)
                    session.run(np.zeros(RATE, dtype=np.float32))  # warm-up doubles as a check
                    where = devs[0].description
            except Exception as e:  # noqa: BLE001 - no usable GPU: the CPU still works
                print(f'parakeet on GPU unavailable, using cpu: {str(e)[:200]}', flush=True)
                session = None
        if session is None:
            session = transcribe_cpp.Model(path, backend='cpu').session(n_threads=threads)
            where = 'cpu'
        session.run(np.zeros(RATE, dtype=np.float32))  # warm-up
        self.parakeet = True
        self.backend = f'{os.path.splitext(os.path.basename(path))[0]} on {where}'
        return session

    def _load(self):
        import numpy as np
        if self.model_name == 'parakeet' or self.model_name.endswith('.gguf'):
            try:
                return self._load_parakeet()
            except Exception as e:  # noqa: BLE001 - no file or package, bad model: never end up deaf
                print(f'parakeet unavailable, using whisper base.en: {str(e)[:200]}', flush=True)
                self.model_name = 'base.en'
        from faster_whisper import WhisperModel
        if self.device in ('auto', 'cuda'):
            self._preload_cuda()
        attempts = [('cuda', 'float16'), ('cpu', 'int8')] if self.device == 'auto' else \
            [(self.device, 'float16' if self.device == 'cuda' else 'int8')]
        for device, compute in attempts:
            try:
                model = WhisperModel(self.model_name, device=device, compute_type=compute)
                list(model.transcribe(np.zeros(RATE, dtype=np.float32), beam_size=1)[0])  # warm-up
                self.backend = f'{self.model_name} on {device}'
                return model
            except Exception as e:  # noqa: BLE001 - e.g. missing CUDA libraries
                print(f'whisper on {device} unavailable: {str(e)[:120]}', flush=True)
        raise RuntimeError('no usable Whisper backend')

    def transcribe(self, pcm, fast=False):
        import numpy as np
        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        if self.parakeet:    # no beam size, hotwords or no-speech score to work with
            text = self.model.run(audio).text.strip()
            return text if plausible(text, len(audio) / RATE) else ''
        segments, _ = self.model.transcribe(
            audio, language='en' if self.model_name.endswith('.en') else None,
            beam_size=1 if fast else 2,
            hotwords=self.hint, condition_on_previous_text=False, vad_filter=False)
        parts = []
        for seg in segments:
            if seg.no_speech_prob > 0.6 and seg.avg_logprob < -0.8:
                continue
            parts.append(seg.text.strip())
        text = ' '.join(parts).strip()
        return text if plausible(text, len(audio) / RATE) else ''

    def run(self):
        self.model = self._load()
        seg = Segmenter(**self.segmenter_options)
        if self.wake_heads:
            try:
                from .wake import MultiDetector
                self.detector = MultiDetector(self.wake_heads)
            except Exception as e:  # noqa: BLE001 - Whisper still finds the name without it
                print('wake detector unavailable:', e, flush=True)
        self.ready.set()
        while True:
            self.source = self._source()
            mic = subprocess.Popen(self._capture_command(self.source),
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            try:
                self._listen(mic, seg)
            finally:
                mic.kill()
            time.sleep(1)  # microphone went away; try again

    def set_heads(self, heads):
        """Swap in newly trained models without a restart."""
        self.wake_heads = heads
        if self.detector is not None and heads:
            from .wake import MultiDetector
            self.detector = MultiDetector(heads, self.detector.features)

    def _source(self):
        """The echo-cancelled source if it is up, else the default microphone."""
        try:
            nodes = subprocess.run(['pw-cli', 'ls', 'Node'], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            nodes = ''
        return self.mic_target if f'"{self.mic_target}"' in nodes else None

    @staticmethod
    def _capture_command(source):
        if source:
            return ['pw-record', '--target', source, '--rate', str(RATE), '--channels', '1',
                    '--format', 's16', '--raw', '-']
        return ['arecord', '-q', '-t', 'raw', '-f', 'S16_LE', '-r', str(RATE), '-c', '1']

    def _set_processing(self, on):
        if on != self.processing:
            self.processing = on
            self.on_processing(on)

    def _will_transcribe(self):
        """False only for idle room talk that sounded nothing like the name: not worth the CPU."""
        return not (self.detector and 'sparky' in self.detector.heads and self.skip_check
                    and self.name_peak < 0.3 and self.skip_check())

    def _detector_hit(self, word, score):
        """Pass a detector hit on, unless the sound it fired on was near-silence."""
        if self.detector_min_loudness:
            level = loudness(self.ring)
            if level < self.detector_min_loudness:
                print(f'{word} detector fired ({score:.2f}) on quiet sound '
                      f'(level {int(level)} < {self.detector_min_loudness:g}); ignored', flush=True)
                return
        if word == 'stop' and self.on_stop_words and self.stop_wanted():
            self.stop_due = list(STOP_AFTER_HIT[:1]) + [sum(STOP_AFTER_HIT)]
        self.on_wake(word, score, b''.join(self.ring))

    def _watch_for_stop(self, talking):
        """Sparky is speaking and speech may not pause it, so a "stop" has to be read while it is still being
        said: the utterance it is part of may run on until Sparky has finished. Reads the last 1.5 s when the
        "stop" detector fired, and every 600 ms while someone talks, in case the detector missed it."""
        if not (self.on_stop_words and self.stop_wanted()):
            self.stop_due, self.stop_wait = [], 0
            return
        self.stop_due = [n - 1 for n in self.stop_due]
        hit = bool(self.stop_due) and self.stop_due[0] <= 0
        if hit:
            self.stop_due.pop(0)
        self.stop_wait = self.stop_wait + 1 if talking else 0
        if not hit and (self.stop_wait < STOP_EVERY or self.stop_due):
            return
        self.stop_wait = 0
        frames = list(self.ring)[-STOP_WINDOW:]
        if not hit and loudness(frames) < self.detector_min_loudness:
            return
        # Read as it came, and again with the quiet parts cut out: each catches what the other misses. Half a
        # second of silence goes after it, as a word cut off at the very end is often not recognised.
        for audio in (b''.join(frames), gated(frames)):
            try:
                text = self.transcribe(audio + bytes(RATE), fast=True)
            except Exception as e:  # noqa: BLE001
                print('stop transcribe error:', e, flush=True)
                return
            if text:
                self.on_stop_words(text, hit)

    def _listen(self, mic, seg):
        was_active = False
        early = self.early if self.early == 'auto' else str(self.early).lower() in ('true', '1', 'yes', 'on')
        peek = self.on_partial and (early is True or (early == 'auto' and 'cuda' in (self.backend or '')))
        while True:
            frame = mic.stdout.read(FRAME_BYTES)
            if len(frame) < FRAME_BYTES:
                return
            self.ring.append(frame)
            if self.on_level and seg.last_rms is not None and not self.paused:
                self.on_level(seg.last_rms)
            if self.detector and not self.paused:
                try:
                    for word, _, score in self.detector.feed(frame):
                        self._detector_hit(word, score)
                    # Counted however quiet it was: a name too quiet for the detector gate
                    # must still be transcribed (see skip_check below), not dropped unheard.
                    self.name_peak = max(self.name_peak, self.detector.scores.get('sparky', 0.0))
                except Exception as e:  # noqa: BLE001
                    print('wake detector error:', e, flush=True)
                    self.detector = None
            if self.paused:
                if was_active:
                    seg.reset()
                    was_active = False
                    self._set_processing(False)
                    self.on_hearing(False)
                continue
            loud = (sorted(seg.levels)[len(seg.levels) // 2] if seg.levels else 0.0, seg.onset_limit)
            pcm = seg.push(frame, self.is_speaking())
            finished = was_active and not seg.active
            self._watch_for_stop(seg.active)
            # 0.9 s and 1.8 s into an utterance, take an early look at it.
            if peek and seg.active and len(seg.voiced) in (40, 70):
                try:
                    self.on_partial(self.transcribe(b''.join(seg.voiced), fast=True))
                except Exception as e:  # noqa: BLE001
                    print('early transcribe error:', e, flush=True)
            if seg.active and not was_active:
                self.processing = False      # the daemon clears its own flag when speech starts
                self.on_hearing(True)
            if seg.active:
                self._set_processing(seg.silence >= PAUSE_FRAMES and self._will_transcribe())
            if not seg.active and not finished:
                self.name_peak = 0.0        # between utterances; the finished one still needs its peak below
            was_active = seg.active
            if finished:
                text, started = '', time.monotonic()
                if pcm and not self._will_transcribe():
                    pcm = None      # nothing like the name was heard and nothing is expected: do not spend CPU on it
                    self.skipped += 1
                self.name_peak = 0.0
                self._set_processing(bool(pcm))
                if pcm:
                    try:
                        text = self.transcribe(pcm)
                    except Exception as e:  # noqa: BLE001
                        print('transcribe error:', e, flush=True)
                # Always report, even with nothing intelligible, so a paused
                # voice knows to carry on.
                self.on_hearing(False)
                self.on_utterance(text, len(pcm or b'') / 2 / RATE, time.monotonic() - started,
                                  {'level': round(loud[0]), 'gate': round(loud[1]), 'finished': started})
                self.processing = False      # the utterance handler clears the daemon's flag
