"""sparkyd: ties ears, brain and voice together and serves the UI socket.

Clients (the shell extension, the `sparky` CLI) connect to
$XDG_RUNTIME_DIR/sparky.sock and exchange JSON lines: they send commands,
and every client receives every event.
"""
import asyncio
import json
import os
import re
import signal
import sys
import threading
import time
import tomllib
from datetime import datetime

from .brain import Brain
from .ears import HALLUCINATIONS, plain
from .jobs import JobError, Jobs, listing_line, report_text, show_text
from .kbdplace import PLACES
from .quiet import clock, parse_days, parse_duration, parse_hours, window_end
from .voice import Ambient, SentenceStream, get_sound, speakable

HERE = os.path.dirname(os.path.realpath(__file__))
DATA = os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'sparky')
CONFIG_DIR = os.path.join(os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'), 'sparky')
CONFIG = os.path.join(CONFIG_DIR, 'config.toml')
SOCKET = os.path.join(os.environ.get('XDG_RUNTIME_DIR') or '/tmp', 'sparky.sock')

WAKE_DATA = os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'sparky', 'wake-data')
WAKE_MODELS = os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'sparky', 'wake-models')

def save_clip(word, kind, pcm):
    """Keep a clip of what a detector heard, to learn from at the next retraining (newest 80 per folder)."""
    import numpy as np
    folder = os.path.join(WAKE_DATA, word.replace(' ', '_'), kind)
    try:
        os.makedirs(folder, exist_ok=True)
        np.save(os.path.join(folder, f'live_{int(time.time() * 1000)}.npy'), np.frombuffer(pcm, dtype='<i2'))
        live = sorted(f for f in os.listdir(folder) if f.startswith('live_'))
        for old in live[:-80]:
            os.remove(os.path.join(folder, old))
    except OSError as e:
        print('could not keep clip:', e, flush=True)


def mined_count():
    """How many live clips are waiting to be learned from: {word: {'false': n, 'positive': n}}."""
    out = {}
    try:
        for word in os.listdir(WAKE_DATA):
            for kind in ('false', 'positive'):
                folder = os.path.join(WAKE_DATA, word, kind)
                n = sum(f.startswith('live_') for f in os.listdir(folder)) if os.path.isdir(folder) else 0
                if n:
                    out.setdefault(word.replace('_', ' '), {})[kind] = n
    except OSError:
        pass
    return out


DEFAULTS = {
    # The name it answers to, spelled the ways speech recognition tends to hear it. Add yours here;
    # for the best results also teach the name to the trained detector (see docs/voice-training.md).
    'wake_words': ['sparky', 'sparkie', 'sparkey', 'sparki', 'sparkee', 'spark e', 'sparkly'],
    # near-misses of the name, accepted only as the first word of an utterance
    'wake_words_at_start': ['sparking', 'sparkling', 'sparks', 'parky', 'starkey', 'sporky'],
    # After Sparky asks a question, or after you say just its name, it
    # listens this long for speech that does not start with the wake word.
    'followup_seconds': 6,
    # A loud sound over Sparky's speech with no words in it (a dropped tool, a
    # cough) pauses it this long; if nothing follows, it carries on.
    'noise_hold_seconds': 3.0,
    # Said on their own (with or without the name), these silence Sparky and
    # drop what it was doing. Trailing "please", "a second" etc. are ignored.
    'stop_words': ['stop', 'stop it', 'stop that', 'stop talking', 'cancel', 'abort', 'quiet',
                   'be quiet', 'silence', 'shush', 'shut up', 'enough', "that's enough",
                   'never mind', 'nevermind', 'forget it', 'okay', 'ok', 'alright', 'all right',
                   'thanks', 'thank you', 'okay thanks', 'ok thanks', 'okay thank you',
                   'got it', 'okay stop', 'ok stop'],
    # Like stop words, but Sparky then listens for what you say next.
    # Words that pause Sparky and keep listening for what you say next. Empty by default: a short remark
    # over Sparky already pauses it for noise_hold_seconds, and "stop" ends it.
    'hold_words': [],
    'followup': 'always',        # always | question | never: when that window opens after a reply
    # Talking over Sparky interrupts it, no wake word needed. false (for a noisy room): speech and noise neither
    # pause nor stop it; only "stop" (or another stop command, not a mere "okay" or "thanks") and a sentence with
    # its name cut in.
    'barge_in': True,
    'model': '',                 # Claude model alias; empty = Claude Code's default
    'effort': '',                # low | medium | high; empty = Claude Code's setting
    # Compact Sparky's own session by itself once its context passes this many tokens (at least 100000; 0 = Claude
    # Code's default). Passed to Sparky's Claude process only: your other Claude Code use is never touched.
    'autocompact_tokens': 200000,
    # Browser tools (Claude in Chrome): web pages are read and driven directly
    # instead of by screenshot and pixel clicks.
    'chrome': True,
    # The quietest voice it will notice, on a scale where normal speech is about
    # 1500 and a whisper about 80. In a noisy room the bar rises by itself (2.2 times
    # the background), so this only matters when it is quiet. Higher ignores far-away
    # voices; lower hears you from further away or when you speak softly.
    'min_loudness': 50,
    # A pause this long (milliseconds) ends what you are saying. Longer lets you take a breath
    # mid-sentence; every reply then starts that much later.
    'end_silence_ms': 900,
    # The longest you can talk in one go, in seconds; past it, what you have said so far is acted on.
    'max_talk_seconds': 60,
    # The name and "stop" detectors trained from your recordings tend to misfire on near-silence, so a
    # hit counts only if the sound it fired on was at least this loud (same scale as min_loudness).
    # Quieter speech is still listened to and understood from its words. 0 turns this off.
    'detector_min_loudness': 200,
    # Use the name detector trained from your recordings (sparky train sparky) when it exists.
    'wake_model': True,
    # The face on the desktop (drawn by the extension): auto | companion | ambient | hidden.
    # auto = a small orb in the middle of the desktop while Sparky is engaged (or dancing to the
    # radio), nothing otherwise. ambient = the whole screen.
    'face': 'auto',
    # Keep the small orb above application windows. Off, it is part of the desktop: any window
    # covers it. `sparky face top` and `sparky face under` switch it.
    'face_on_top': False,
    # The orb's colour: amber, cyan, violet, green, red, pink, white, or a hex code like "#ff8800".
    # Applies at once (`sparky set face_color violet`).
    'face_color': 'amber',
    'face_renderer': 'gpu',       # gpu (a shader, sharp and light) or cairo (drawn on the processor)
    # With the name detector running, skip transcribing speech that sounded nothing like the
    # name while Sparky is idle. Saves most of the CPU in a room with talk and noise.
    'skip_room_talk': True,
    # Same, for speaking over Sparky while it talks. Its own voice leaks back through the
    # echo canceller at up to about 235 at the start of a sentence, so keep this above that.
    'min_loudness_speaking': 150,
    # 'parakeet' (or a path to a .gguf model) reuses the Handy app's Parakeet model instead (found in Handy's folder or the Hugging Face cache).
    'whisper_model': 'base.en',  # base.en: ~0.5 s per utterance on a CPU; small.en is more accurate (~1.5 s)
    # CPU by default: it works everywhere and leaves a GPU free for other things.
    # 'cuda' or 'auto' uses an NVIDIA GPU (Whisper needs the nvidia-cublas/cudnn wheels, see the README; Parakeet uses the GPU through Vulkan).
    'whisper_device': 'cpu',     # cpu | auto | cuda
    # A Piper voice file from the voices folder (fastest), or 'kokoro:NAME' for a
    # Kokoro voice (more natural, slower): kokoro:am_puck, kokoro:bm_george ...
    'voice': 'en_GB-alan-medium',
    'voice_speed': 1.0,          # 1.1 = a little quicker; applies from the next sentence
    'voice_fast': False,         # Kokoro only: quantised model, about half the rendering time
    'speak': True,
    # Quiet: times when it does not listen at all, not even for its name, and makes no sound.
    # Write the hours as 22:00-07:00 (several: "22:00-07:00, 13:00-14:30"); empty means no schedule.
    # `quiet_days` limits the schedule to some days ("mon-fri", "sat,sun"); a window belongs to the
    # day it starts on. Quiet can also be switched from the top-bar menu or `sparky quiet on|off|for 2h`.
    'quiet_hours': '',
    'quiet_days': '',
    'chimes': True,
    # Played when it hears its name: a file from sparky/sounds (wake-crystal,
    # wake-ping, wake-holo, wake-core) or '' for the built-in two-note chime.
    'wake_sound': 'wake-crystal',
    # Acknowledge the name about a second into a sentence instead of at its
    # end: 'auto' (only with GPU transcription), true or false.
    'early_wake': 'auto',
    # A quiet sound while it works: think-sonar, think-heartbeat (ticks),
    # think-reactor, think-data (loops), or '' for silence. It starts only once
    # thinking has run this many seconds, and stops when Sparky speaks.
    'working_sound': 'think-softkeys',
    'working_sound_after': 2.0,
    'working_sound_period': 2.0,
    'working_sound_volume': 1.0,
    # On a long job, after this many seconds the sound drops to this share of
    # its level and stays there (0 = never settle).
    'working_sound_settle_after': 8.0,
    'working_sound_settled_volume': 0.4,
    # Played when it stops listening: a file name from sparky/sounds (console,
    # device, standby, reactor), a synthesised one (glide, spin, drop), or ''.
    'dormant_sound': 'console',
    # Background jobs (`sparky job`): how many workers may run at once.
    'jobs_max': 4,
    # A background job still running after this many minutes is killed and reported as failed.
    'job_timeout_minutes': 60,
    # The virtual keyboard (`sparky keyboard`): hand-tracked and typed by holding a fingertip on a key.
    # Seconds to hold a fingertip on a key to press it.
    'keyboard_dwell': 0.7,
    # Which camera tracks the hand: auto (the colour one, or the infrared one when the room is dark), rgb or ir.
    'keyboard_camera': 'auto',
    # It gives up after this many seconds, however far you got.
    'keyboard_seconds': 100,
    # Show each character for a moment as it is typed. Off: only a dot per character appears, and the overlay is
    # never told which keys were pressed. `sparky keyboard --peek` turns it on for one session.
    'keyboard_peek': False,
    # How near the camera a hand must be to press anything on the keyboard or the radio: the smallest palm that
    # counts, as a fraction of the camera picture's height. Raise it if someone far off still presses things,
    # lower it if a hand close by is ignored; 0 turns this off. Read when the hand tracker starts.
    'hand_min_size': 0.07,
    # The on-screen radio (`sparky radio`, worked by hand like the keyboard). Its stations, the first six on the
    # preset buttons; empty means the built-in ones (sparky/radio.py). Each is { name = "...", url = "...",
    # short = "button label", kind = "chill", say = "as spoken", dial = "105.1" }; name and url are required.
    'radio_stations': [],
    # The UK and Israel banks of presets (the flag buttons; radio_stations above is the Sweden one), in the same
    # form; empty means the built-in ones.
    'radio_stations_uk': [],
    'radio_stations_israel': [],
    # Seconds to hold a fingertip on a control of the radio to press it.
    'radio_dwell': 0.8,
    # How wide the radio is on screen, in pixels (a little over half as tall).
    'radio_size': 780,
    # The hand mouse (`sparky mouse`): seconds to hold the pointer still to click.
    'mouse_dwell': 0.9,
    # Its extra gestures; leave one out to turn it off. rightclick: thumb out while pointing. scroll: two fingers. grab: a fist drags a window. throw: let
    # go while moving (half screen, maximise, minimise). swipe: open hand switches windows. zoom: two pointing hands.
    # palms: both hands open and still closes the mouse.
    'mouse_gestures': ['rightclick', 'scroll', 'grab', 'throw', 'swipe', 'zoom', 'palms'],
    # Two-finger scrolling moves the page with the fingers, as on a touch screen; false: like a mouse wheel.
    'mouse_scroll_natural': True,
    # It closes itself after this many seconds without a hand in view (0: never).
    'mouse_idle_seconds': 600,
    # What a two-hand zoom and a fist do in particular applications, on top of the built-in ones for KiCad and
    # Bambu Studio. Each is { name = "...", wm_class = "...", title = "...", zoom = [], drag = "middle",
    # hold = [], verb = "pan" }; wm_class or title is required. All settings: sparky/mouseprofiles.py.
    'mouse_apps': [],
}
# How long a gap must last before a job report is spoken into it.
REPORT_SETTLE = 0.6
# Longer for anything emailed: after an interruption the brain looks idle until the next turn starts, and a
# request sent into that moment would be answered with someone else's words.
MAIL_SETTLE = 5.0

# Stop words that are also just things people mutter. They silence Sparky while
# it is talking, but do not abort a job it is quietly working on.
ACKS = {'okay', 'ok', 'alright', 'all right', 'thanks', 'thank you', 'okay thanks', 'ok thanks',
        'okay thank you', 'got it'}
TRAILING = {'please', 'sparky', 'a', 'sec', 'second', 'seconds', 'minute', 'moment', 'now', 'there',
            'mate', 'for', 'bit', 'then', 'just'}
RESET = {'reset', 'new session', 'start over', 'start a new session', 'fresh start', 'wipe',
         'wipe yourself', 'clear your memory', 'forget everything', 'new chat'}
# "Compact the session": shrink the context in place, keeping what matters (see compact.md).
COMPACT_RE = re.compile(r"^(?:please )?(?:compact|compress|condense|shrink|summari[sz]e)(?: (?:the|your|this))?"
                        r"(?: (?:session|context|memory|conversation|chat))?(?: please)?$")
# A reset asked for in other words. Kept to short utterances, and not when
# the "session" or "chat" is clearly something in another program.
RESET_RE = re.compile(
    r"\b(?:(?:new|fresh|another) (?:session|chat|conversation)|"
    r"start (?:a |an )?(?:new|fresh) one|start (?:over|again|afresh|fresh|from scratch)|"
    r"clean slate|reset (?:yourself|the (?:session|chat|conversation)|your memory|everything)|"
    r"(?:forget|wipe|clear|erase) (?:this |the |our |your |all |that )?"
    r"(?:conversation|chat|session|memory|context|everything|yourself))\b"
    r"(?! (?:in|with|on|for|of|window|tab|to)\b)")
# Ends the conversation: no follow-up window, straight back to waiting for the name.
DISMISS = re.compile(r"\b(that('| wi)ll be all|that s all|that is all|that's all|that will do|"
                     r"we re done|we are done|goodbye|bye( for now)?|dismissed|go dormant)\b")
# Picks speech back up after it was put on hold.
RESUME = {'go on', 'continue', 'carry on', 'keep going', 'go ahead', 'resume', 'as you were',
          'sorry go on', 'sorry continue', 'please continue', 'finish', 'you were saying',
          'gone', 'go on then', 'go on please', 'okay go on', 'ok go on', 'yes go on',
          'yeah go on', 'continue please', 'carry on please'}
FILLER = {'it s', "it's", 'hey', 'hi', 'yo', 'um', 'uh', 'so', 'ok', 'okay', 'oh', 'and', 'yes', 'a', 'hay', 'hey a'}


def says_stop(key):
    """Is "stop" one of the words of a normalised utterance? "non-stop" (plain() gives "non stop") is not."""
    words = key.split()
    return any(w == 'stop' and words[i - 1:i] != ['non'] for i, w in enumerate(words))


RESTART_KEYS = {'model','effort','autocompact_tokens', 'chrome', 'whisper_model', 'whisper_device', 'min_loudness', 'min_loudness_speaking', 'detector_min_loudness', 'wake_model', 'skip_room_talk', 'voice', 'voice_fast',
                'speak', 'early_wake'}


def save_setting(key, value):
    """Persist one scalar setting to the config file, replacing its line."""
    text = 'true' if value is True else 'false' if value is False else \
        json.dumps(value) if isinstance(value, str) else f'{value:g}'
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    try:
        with open(CONFIG) as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        lines = []
    lines = [ln for ln in lines if not re.match(rf'\s*{re.escape(key)}\s*=', ln)]
    lines.append(f'{key} = {text}')
    with open(CONFIG, 'w') as f:
        f.write('\n'.join(lines) + '\n')


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG, 'rb') as f:
            cfg.update(tomllib.load(f))
    except FileNotFoundError:
        pass
    return cfg


class Sparky:
    def __init__(self, cfg):
        self.cfg = cfg
        self.loop = asyncio.get_running_loop()
        self.clients = set()
        self.history = []
        self.state = 'starting'
        self.deaf = False           # a training session is recording: ignore everything for now
        self.quiet = False          # the user's "do not listen at all" (see sparky/quiet.py)
        self.quiet_reason = ''      # 'schedule' or 'manual'
        self.quiet_until = None     # when it ends, as 'HH:MM', or None if it lasts until someone ends it
        self.manual_until = None    # manual quiet: None, a time (epoch seconds) or inf
        self.skip_until = 0.0       # the schedule is overridden until then (quiet ended by hand)
        self._load_quiet()
        self.hearing = False
        self.attentive_until = 0.0
        self.expects_answer = False
        self.onset_in_window = False
        self.onset_over_speech = False   # he started talking while Sparky had speech to deliver
        self.summoned = False            # only the name was said: it is waiting for the request
        self.stopped_by_ear = False      # a "stop" was already acted on while the utterance was still going
        self.processing = False          # he has stopped talking and it is being turned into text
        self.reset_after_reply = False   # Sparky itself asked for a fresh session
        self.floor_open = False          # a follow-up window is running
        self.t_heard, self.t_marks = None, set()
        self.trainer = None
        self.level_clients = set()      # windows that asked for the live loudness stream
        self.woke_at = 0.0
        self.fire = None            # the detector's latest claim, waiting for the transcript to confirm it
        self.kw = None              # (kind, time): what the word detector last did ('stop?': waiting for the words)
        self.heard_end = 0.0
        self.woke_early = self.woke = False  # the name was acknowledged mid-utterance
        self.ambient = Ambient()
        self.ambient_epoch = 0      # invalidates a start that was scheduled before a stop
        self.ambient_held = False   # silenced because he started speaking
        self.halting = False        # a stop was requested; the job is winding down
        self.halt_phrase = ''
        self.on_hold = False        # speech paused mid-sentence, waiting to hear what he wants
        self.soft_hold = False      # paused for a wordless noise; resumes by itself
        self.hold_epoch = 0
        self.reply_text = ''        # everything said in this turn, to recognise our own echo
        self.sentences = SentenceStream()
        self.voice = None
        self.ears = None
        words = sorted(cfg['wake_words'], key=len, reverse=True)
        lead = r"(?:hey|hi|ok|okay|yo)?\s*"
        self.wake = re.compile(r"\b%s(?:%s)\b(?:'s)?|^%s(?:%s)\b" % (
            lead, '|'.join(map(re.escape, words)),
            lead, '|'.join(map(re.escape, cfg['wake_words_at_start']))))
        self.stop_words = {plain(w) for w in cfg['stop_words']}
        self.hold_words = {plain(w) for w in cfg['hold_words']}
        os.makedirs(os.path.join(DATA, 'workspace'), exist_ok=True)
        with open(os.path.join(HERE, 'persona.md')) as f:
            persona = f.read()
        if os.path.isfile(os.path.join(CONFIG_DIR, 'persona.local.md')):
            with open(os.path.join(CONFIG_DIR, 'persona.local.md')) as f:
                persona += '\n\n' + f.read()
        self.brain = Brain(self.on_brain, persona, cfg['model'] or None,
                           os.path.join(DATA, 'workspace'), chrome=cfg['chrome'],
                           effort=cfg['effort'] or None, autocompact=cfg['autocompact_tokens'] or None,
                           compact_file=os.path.join(HERE, 'compact.md'))
        self.brain.persona_file = os.path.join(HERE, 'persona.md')
        self.brain.persona_local = os.path.join(CONFIG_DIR, 'persona.local.md')
        # its own cwd: `sparky history` archives every session of workspace/, and workers are not conversations
        self.kbd = None             # the virtual keyboard's process while one is up
        self.jobs = Jobs(self.jobs_changed, self.on_job_report, model=cfg['model'] or None,
                         effort=cfg['effort'] or None, chrome=cfg['chrome'],
                         workdir=os.path.join(DATA, 'jobs-workspace'),
                         persona_files=[os.path.join(HERE, 'worker.md'), os.path.join(CONFIG_DIR, 'persona.local.md')],
                         max_running=cfg['jobs_max'], timeout_minutes=cfg['job_timeout_minutes'])
        self.reports = []           # (job id, text) waiting for a gap to be told to the brain
        self.report_watch = None
        self.resetting = False
        # Requests by email (sparky/mail.py): waiting, the one in hand, jobs they started, replies to hand over.
        self.mail_queue = []        # {'id', 'thread', 'text'}
        self.mail_turn = None       # {'id', 'thread', 'detail': []} while the brain is answering one
        self.mail_jobs = {}         # job id -> thread
        self.mail_out = []
        self.mail_writer = None

    # -- events out ---------------------------------------------------------
    async def emit(self, event):
        if event['type'] in ('heard', 'reply', 'tool', 'reset', 'error', 'note'):
            self.history = (self.history + [event])[-40:]
        data = (json.dumps(event) + '\n').encode()
        for w in list(self.clients):
            if w.is_closing():
                self.clients.discard(w)
                continue
            try:
                w.write(data)
            except Exception:  # noqa: BLE001
                self.clients.discard(w)

    async def set_state(self, state=None):
        if state is None:
            if self.quiet:
                state = 'quiet'
            elif self.brain.busy:
                state = 'thinking'
            elif self.talking():
                state = 'speaking'
            elif self.processing and self.engaged():    # above 'hearing', which lasts until the words are ready
                state = 'processing'
            elif self.hearing and self.engaged():
                state = 'hearing'
            elif time.monotonic() < self.attentive_until:
                state = 'hearing' if self.summoned else 'attentive'
            else:
                state = 'idle'
        if state != self.state:
            self.state = state
            await self.emit({'type': 'state', 'state': state})

    def engaged(self):
        """Is what the microphone picks up meant for Sparky: its name was heard, or the floor is open. The
        voice detector alone fires on any noise, which must not look like listening."""
        return bool(self.woke_early or self.onset_in_window or time.monotonic() < self.attentive_until
                    or self.on_hold or self.soft_hold or (self.voice and self.voice.paused))

    def only_stop_cuts_in(self):
        """Speech is being delivered that talking over must not pause (barge_in off)."""
        return bool(not self.cfg['barge_in'] and self.voice and self.voice.speaking
                    and not (self.quiet or self.deaf or (self.trainer and self.trainer.returncode is None)))

    async def on_stop_words(self, text, detector=False):
        """Words read from the last moment of sound while Sparky is talking: halt now if they are a stop.
        `detector`: the trained "stop" detector fired on them, so a word or two of what Sparky is saying may be
        mixed in. Any other word makes it talk about stopping, not a stop ("we should stop by the shop")."""
        if not self.only_stop_cuts_in():
            return
        key = plain(text)
        words = set(key.split())
        extra = words - {'stop', 'it', 'that', 'talking', 'please', 'sparky', 'hey', 'okay', 'ok', 'no', 'uh'}
        ours = set(plain(self.reply_text).split())
        near = detector and len(key.split()) <= 4 and extra <= ours and not extra & {"don't", 'not'}
        said = says_stop(key)
        if detector and key == 'stopped':       # how a clipped "stop" tends to be read
            said, extra = True, set()
        if not said or (extra and not near) or (says_stop(plain(self.reply_text)) and self.is_echo(key)):
            return
        print(f'stop heard while talking ({"detector" if detector else "words"}): {text!r}', flush=True)
        if detector and self.fire and self.fire['word'] == 'stop':
            self.judge_fire('stop')
        self.kw = None
        self.stopped_by_ear = True
        await self._kw_halt(True)

    def talking(self):
        """Sound is actually coming out (not paused, not merely queued on hold)."""
        return bool(self.voice and self.voice.pending and not self.voice.paused)

    def speech_outstanding(self):
        """Sparky has speech still to deliver, even if paused for a noise: only "stop" counts as a trigger then.
        (A barge-in with real words still goes through the transcript path.)"""
        return bool(self.voice and self.voice.pending and not self.on_hold) or self.soft_hold

    def is_echo(self, key):
        """Is this 'interruption' just our own voice coming back through the mic?"""
        words, said = key.split(), plain(self.reply_text).split()
        if len(words) < 2:
            return False
        n = min(3, len(words))
        mine = {tuple(said[i:i + n]) for i in range(len(said) - n + 1)}
        theirs = [tuple(words[i:i + n]) for i in range(len(words) - n + 1)]
        return sum(g in mine for g in theirs) / len(theirs) >= 0.5

    def send_level(self, src, value):
        """Live loudness for the face window, only to clients that subscribed (thread-safe)."""
        if self.level_clients:
            self.loop.call_soon_threadsafe(self._broadcast_level, src, value)

    def _broadcast_level(self, src, value):
        data = (json.dumps({'type': 'level', 'src': src, 'v': round(value, 3)}) + '\n').encode()
        for w in list(self.level_clients):
            if w.is_closing():
                self.level_clients.discard(w)
                continue
            try:
                w.write(data)
            except Exception:  # noqa: BLE001
                self.level_clients.discard(w)

    def status(self):
        return {'type': 'status', 'state': self.state, 'quiet': self.quiet, 'quiet_until': self.quiet_until,
                'quiet_reason': self.quiet_reason, 'quiet_hours': self.cfg['quiet_hours'],
                'session': self.brain.session, 'ears': getattr(self.ears, 'backend', None),
                'mic': (getattr(self.ears, 'source', None) or 'default (no echo cancelling)') if self.ears else None,
                'voice': self.cfg['voice'] if self.voice else None,
                'talking': bool(self.voice and self.voice.pending),   # true even while it is held back
                'mined': mined_count(), 'jobs': self.jobs.listing(), 'mail': True,
                'face': self.cfg['face'],
                'face_on_top': self.cfg['face_on_top'],
                'face_renderer': self.cfg['face_renderer'], 'face_color': self.cfg['face_color'],
                'trained': sorted(f[:-4].replace('_', ' ') for f in os.listdir(WAKE_MODELS) if f.endswith('.npz'))
                if os.path.isdir(WAKE_MODELS) else []}

    # -- speech in ----------------------------------------------------------
    def parse(self, text):
        """-> (addressed_to_sparky, command_text)."""
        low = plain(text)
        m = self.wake.search(low)
        if not m:
            return False, text
        after, before = low[m.end():].strip(), low[:m.start()].strip()
        return True, after or before

    def stop_kind(self, key):
        """'stop', 'hold' or None for a normalised utterance."""
        words = [w for i, w in enumerate(key.split()) if i == 0 or w != key.split()[i - 1]]
        while True:
            phrase = ' '.join(words)
            if phrase in self.hold_words:
                self.halt_phrase = phrase
                return 'hold'
            if phrase in self.stop_words:
                self.halt_phrase = phrase
                return 'stop'
            if len(words) > 1 and words[-1] in TRAILING:
                words.pop()
            else:
                return None

    async def on_utterance(self, text, seconds, took, info=None):
        """One finished stretch of speech; `text` is empty if unintelligible."""
        held = bool(self.voice and self.voice.paused)   # our own speech is paused for this
        self.woke = self.woke_early and time.monotonic() - self.woke_at < 10   # wake sound already given?
        self.woke_early = False
        self.processing = False         # the words are here
        if self.stopped_by_ear:         # this is the utterance the "stop" was in: nothing else to do with it
            self.stopped_by_ear = False
            if not self.parse(text)[0]:
                self.fire = self.kw = None
                await self.set_state()
                return
        self.hold_epoch += 1            # whatever was pending, this utterance decides now
        outcome = await self.consider(text, seconds, took, held, info or {})
        self.judge_fire(text)
        self.soft_hold = False
        if held and self.voice.paused:
            if outcome == 'hold':
                self.on_hold = True         # stay quiet and listen
            elif outcome == 'pause':        # a noise: wait a moment, then carry on
                self.soft_hold = True
                epoch = self.hold_epoch
                self.loop.call_later(self.cfg['noise_hold_seconds'],
                                     lambda: asyncio.ensure_future(self.soft_resume(epoch)))
            elif outcome == 'resume' or not outcome:
                self.on_hold = False
                self.voice.resume()         # asked to go on, or it was nothing
            else:
                self.on_hold = False
                self.voice.stop()
        if not outcome:
            await self.floor_expired()
        if self.ambient_held:           # it was nothing: back to work, audibly
            self.ambient_held = False
            if not outcome and self.brain.busy:
                self.working_sound(True, delay=0.3)
        await self.set_state()

    async def soft_resume(self, epoch):
        """The pause for a wordless noise is over: carry on, unless something followed."""
        if epoch != self.hold_epoch or not self.soft_hold or self.hearing:
            return      # superseded, or he is speaking right now and that will decide
        self.soft_hold = False
        if self.voice and self.voice.paused:
            print('   -> nothing followed the noise; carrying on', flush=True)
            self.voice.resume()
        await self.set_state()

    async def consider(self, text, seconds, took, interrupting, info):
        """Decide what an utterance means.

        Returns a false value to ignore it (paused speech resumes), 'hold' to
        stay quiet and listen, 'pause' to stay quiet briefly and then carry
        on, 'resume' to carry on speaking, or True when Sparky acted on it
        (paused speech is dropped)."""
        loud = f"level {info.get('level', '?')} vs gate {info.get('gate', '?')}"
        level, gate = info.get('level'), info.get('gate')
        claimed = False
        barge = self.cfg['barge_in']
        # barge_in off: speech that overlapped Sparky's own leaves it talking unless it is a stop or names it.
        still_talking = not barge and bool(self.voice and self.voice.speaking)
        talked_over = still_talking or (not barge and self.onset_over_speech)
        if self.kw and self.kw[0] == 'stop?':
            # Without the pause the utterance may run on over Sparky's voice, so the claim is kept longer.
            claimed = time.monotonic() - self.kw[1] < (6 if barge else 60)
            self.kw = None      # a claim is about this utterance only
        # Clearly a voice, not a blip: at least twice the bar it had to clear.
        clear = not isinstance(level, (int, float)) or not gate or level >= 2 * gate
        if not text:
            if interrupting and clear and self.cfg['barge_in']:
                # Something loud over us with no words in it: a noise, or
                # speech too garbled to read. Go quiet for a moment. A "stop"
                # said into that silence is heard cleanly; if nothing
                # follows, carry on.
                print(f'interrupt ({seconds:.1f}s audio, {loud}): loud but no words; '
                      f"pausing {self.cfg['noise_hold_seconds']:g}s", flush=True)
                return 'pause'
            if interrupting:
                print(f'interrupt ({seconds:.1f}s audio, {loud}): faint and unintelligible, carrying on', flush=True)
            return False
        addressed, command = self.parse(text)
        key = plain(command)
        if addressed or interrupting:  # journal only what was said to Sparky, never room talk
            print(f"{'interrupt' if interrupting else 'addressed'} ({seconds:.1f}s audio, "
                  f'{took:.2f}s to transcribe, {loud}): {text!r}', flush=True)
        recent = self.kw and time.monotonic() - self.kw[1] < 6
        if recent and self.kw[0] == 'resume' and not addressed and plain(text) in RESUME:
            self.kw = None      # the word detector already carried on
            return False
        if not addressed and plain(text) in RESUME and (self.on_hold or self.soft_hold):
            return 'resume'
        # "stop" confirmed by the words, even with some of our own voice mixed into them (unless we said "stop").
        if talked_over and claimed and says_stop(plain(text)) and not (self.quiet or self.deaf) \
                and not (says_stop(plain(self.reply_text)) and self.is_echo(key)):
            print('   -> stop confirmed by the words', flush=True)
            await self._kw_halt(True)
            return True
        if (interrupting or talked_over) and not addressed and not self.stop_kind(key) and self.is_echo(key):
            print('   -> our own voice coming back; carrying on', flush=True)
            return False
        if self.quiet or self.deaf:
            return addressed
        if claimed and says_stop(plain(text)):
            print('   -> stop confirmed by the words', flush=True)
            await self._kw_halt(True)
            return True
        if talked_over and not addressed:
            if still_talking:
                return await self.over_speech(key, claimed)
            # Our speech ended before he did: an early answer, if it is clearly a voice.
            if not clear and not self.stop_kind(key):
                return False
        speaking = bool(self.voice and self.voice.pending)
        attentive = self.onset_in_window or time.monotonic() < self.attentive_until
        # Words Whisper invents from noise count for nothing unless they are a
        # command. Over Sparky's own voice the same words are what a garbled
        # "stop" turns into, so there a clearly loud one still counts.
        if not addressed and not self.stop_kind(key) and plain(text) in HALLUCINATIONS:
            if not (interrupting and clear):
                if interrupting:
                    print('   -> faint noise word; carrying on', flush=True)
                return False
        # Speech that does not name Sparky counts only when the floor is open:
        # in the follow-up window, or when it cut in on Sparky's own speech.
        # While Sparky is silently working, room talk is ignored.
        open_floor = attentive or (interrupting and self.cfg['barge_in'])
        halt = self.stop_kind(key)
        if halt == 'stop' and recent and self.kw[0] == 'stop':
            self.kw = None      # the word detector already acted on exactly this
            print('   -> already handled by the word detector', flush=True)
            return True
        # A stop or hold word needs no name while Sparky is busy on a job.
        halting_job = bool(halt) and self.brain.busy and self.halt_phrase not in ACKS
        if not addressed and not open_floor and not halting_job:
            # Say why, but never what: room talk stays out of the journal.
            if self.brain.busy:
                why = 'Sparky was working (needs the name)'
            elif self.attentive_until:
                why = f'dormant, window closed {time.monotonic() - self.attentive_until:.0f}s before it ended'
            else:
                why = 'dormant (needs the name)'
            # One or two words are nearly always an attempt at the name, so
            # their text is worth keeping; longer room talk is not recorded.
            # Longer ones show only their loudness, plus their first words when
            # those sound like the name, so a missed wake word can be traced.
            words, head = len(key.split()), key.split()[:3]
            near = any(w.startswith(('spa', 'spo', 'spi', 'spe', 'sba')) or 'ark' in w for w in head)
            what = f' {text!r} ({loud})' if words <= 2 else \
                f" starting {' '.join(head)!r}, possibly the name misheard ({loud})" if near else f' ({loud})'
            print(f'ignored {words}-word utterance ({seconds:.1f}s){what}: {why}', flush=True)
            return False
        if interrupting and barge and not addressed and not halt and len(key.split()) < 3:
            # He spoke over us and it came through as a word or two ("stop" heard as
            # "stuff"; three or more, even quick ones, are a real sentence and go on to be answered). Never talk over him: go quiet and listen. Nothing is
            # done with the words; "go on" picks the speech back up.
            await self.emit({'type': 'heard', 'text': text})
            print(f"   -> not a command; pausing {self.cfg['noise_hold_seconds']:g}s and listening", flush=True)
            self.open_floor()
            return 'pause'
        if addressed and key in FILLER:
            key = command = ''      # "it's Sparky", "hey Sparky": just the name
        if DISMISS.search(key):
            await self.emit({'type': 'heard', 'text': text})
            await self.stop()
            return True
        if halt:
            await self.emit({'type': 'heard', 'text': text})
            if halt == 'hold' and not self.brain.busy:
                # "hang on" while it is talking: keep the rest for "go on".
                if self.voice and self.voice.speaking and not self.voice.paused:
                    self.voice.pause()
                self.working_sound(False)
                self.open_floor()
                return 'hold' if self.voice and self.voice.paused else True
            await self.stop(dormant=halt != 'hold')
            if halt == 'hold':
                self.open_floor()   # "hang on" during a job: dropped, but listening
            return True
        if COMPACT_RE.match(key):
            await self.emit({'type': 'heard', 'text': text})
            await self.compact()
            return True
        if key in RESET or (len(key.split()) <= 12 and RESET_RE.search(key)):
            await self.emit({'type': 'heard', 'text': text})
            await self.reset()
            return True
        if not key:  # just the name: open the floor
            if speaking:
                self.voice.stop()
            if not self.woke:
                self.chime('wake')
            self.open_floor()
            self.summoned = True
            return True
        if speaking:
            self.voice.stop()
        if self.brain.busy and (interrupting or still_talking):
            await self.brain.interrupt()    # he cut in: drop what it was doing
        # The name starts a request with the crystal sound (unless it already
        # sounded mid-sentence); a follow-up, which needs no name, gets the plain tick.
        self.chime('wake' if addressed and not self.woke else 'accept')
        self.t_heard, self.t_marks = info.get('finished') if info else None, set()
        self.trace('chime', f'transcribed in {took:.2f}s')
        await self.ask(command if addressed else text, heard=text)
        return True

    async def over_speech(self, key, claimed):
        """barge_in off, no name, and Sparky is still talking: only a stop gets through."""
        halt = self.stop_kind(key)
        words = key.split()
        # A muttered "okay" or "thanks" is not a stop, unless the trained detector heard "stop" in it.
        stop = halt == 'stop' and (claimed or self.halt_phrase not in ACKS)
        # "stop" heard by the words alone, with a stray word or two around it.
        stop = stop or (says_stop(key) and len(words) <= 3 and not {"don't", 'not'} & set(words))
        hold = halt == 'hold' and self.brain.busy and self.halt_phrase not in ACKS
        if not (stop or hold):
            print('   -> talking on (barge_in is off; say "stop" or the name)', flush=True)
            return False
        await self.emit({'type': 'heard', 'text': 'stop' if stop else 'hang on'})
        await self.stop(dormant=stop)
        if not stop:
            self.open_floor()
        return True

    def trace(self, mark, note=''):
        """Log how long after he stopped talking something happened, once per request."""
        if self.t_heard and mark not in self.t_marks:
            self.t_marks.add(mark)
            print(f'   -> {mark}: {time.monotonic() - self.t_heard:.2f}s after you stopped {note}'.rstrip(), flush=True)

    def chime(self, name):
        if self.voice and self.cfg['chimes'] and not self.quiet:
            custom = get_sound(self.cfg.get(f'{name}_sound') or '')
            if custom:
                self.voice.play(custom)
            else:
                self.voice.chime(name)

    def can_skip_transcribing(self):
        """True while Sparky is idle and nothing is expected of it: room talk without the name can be ignored unheard."""
        if not self.cfg['skip_room_talk'] or self.quiet:
            return False
        busy = self.brain.busy or (self.voice and self.voice.pending) or self.on_hold or self.soft_hold \
            or self.halting or self.floor_open or self.expects_answer or self.onset_in_window \
            or time.monotonic() < self.attentive_until or (self.trainer and self.trainer.returncode is None)
        return not busy

    def load_heads(self):
        """The trained detectors in use (the name and "stop"), from disk."""
        from .wake import ACTIVE_WORDS, Head
        heads = {}
        if self.cfg['wake_model'] and os.path.isdir(WAKE_MODELS):
            for name in sorted(os.listdir(WAKE_MODELS)):
                if name.endswith('.npz'):
                    head = Head.load(os.path.join(WAKE_MODELS, name))
                    word = head.word or name[:-4].replace('_', ' ')
                    if word in ACTIVE_WORDS:
                        heads[word] = head
        return heads

    def reload_models(self):
        """Use freshly trained detectors straight away."""
        try:
            heads = self.load_heads()
            if self.ears:
                self.ears.set_heads(heads)
            print(f'detectors reloaded: {sorted(heads)}', flush=True)
        except Exception as e:  # noqa: BLE001 - keep the old ones if the new ones are unreadable
            print('could not reload detectors:', e, flush=True)

    def keyword(self, word, score=0.0, clip=b''):
        """A word taught from the user's recordings just ended on the microphone."""
        if self.quiet or self.deaf or self.trainer and self.trainer.returncode is None:
            return
        now = time.monotonic()
        # Sparky's own voice can leak through the echo canceller, and rooms make odd noises, so
        # a word only counts while the loudness gate says a person is actually speaking.
        if not (self.hearing or now - self.heard_end < 1.0):
            print(f'{word} detector fired ({score:.2f}) but nobody was speaking; ignored', flush=True)
            return
        self.fire = {'word': word, 'clip': clip, 't': now}      # judged when the transcript arrives
        if word == 'sparky':
            return self.wake_heard(score)
        # Only speech he can hear drowns out the words: queued or rendering speech does not.
        # With barge_in off it talks on until the words confirm it: road noise can fool the detector too.
        if word == 'stop' and self.voice and self.voice.audible and self.cfg['barge_in']:
            # Go quiet this instant, but let the words decide: the detector fires on ordinary speech
            # ("yes let's do it" scored 1.00), and a wrong halt would also throw those words away.
            self.kw = ('stop?', now)
            print(f'word detector: stop ({score:.2f}), paused; waiting for the words', flush=True)
            self.voice.pause()
            epoch = self.hold_epoch
            self.loop.call_later(6, lambda: self._kw_unpause(epoch))
        elif word == 'stop' and (self.brain.busy and not self.halting or self.voice and self.voice.speaking):
            # Working or about to speak, still silent: Whisper hears clearly, and room talk fools the detector: let the words decide.
            self.kw = ('stop?', now)
            print(f'word detector: stop ({score:.2f}), waiting for the words', flush=True)

    def judge_fire(self, text):
        """Did the transcript bear out what the detector claimed? Keep the clip either way, to learn from it."""
        fire, self.fire = self.fire, None
        if not fire or not text or time.monotonic() - fire['t'] > 8 or not fire['clip']:
            if fire and time.monotonic() - fire['t'] <= 8 and not text:
                self.fire = fire        # unintelligible: wait for the next one
            return
        addressed, _ = self.parse(text)
        ok = addressed if fire['word'] == 'sparky' else bool(self.stop_kind(plain(text)))
        if fire['word'] == 'sparky' and not ok and re.search(r'\bspark', plain(text)):
            return      # "Spark", "sparking": most likely the name misheard, so not something to unlearn
        save_clip(fire['word'], 'positive' if ok else 'false', fire['clip'])
        print(f"   -> {fire['word']} detector was {'right' if ok else 'wrong'}; clip kept to learn from", flush=True)

    def _kw_unpause(self, epoch):
        """The detector paused us but no words ever came to confirm it: carry on."""
        if epoch == self.hold_epoch and self.voice and self.voice.paused \
                and not (self.on_hold or self.soft_hold or self.hearing):
            print('   -> nothing followed the stop detector; carrying on', flush=True)
            self.kw = None
            self.voice.resume()

    async def _kw_halt(self, dormant):
        await self.emit({'type': 'heard', 'text': 'stop' if dormant else 'hang on'})
        await self.stop(dormant=dormant)
        if not dormant:
            self.open_floor()

    def wake_heard(self, score=0.0):
        """The trained detector heard the name end: acknowledge it now, mid-sentence."""
        if self.woke_early or self.talking() or self.speech_outstanding():
            return
        self.woke_early, self.woke_at = True, time.monotonic()
        print(f'name detector fired ({score:.2f})', flush=True)
        asyncio.ensure_future(self.emit({'type': 'wake'}))
        self.chime('wake')
        asyncio.ensure_future(self.set_state())

    async def on_partial(self, text):
        """An early look at speech still in progress: acknowledge the name now."""
        if self.quiet or self.deaf or self.woke_early or self.talking() or self.speech_outstanding():
            return
        if text and self.parse(text)[0]:
            self.woke_early = True
            self.woke_at = time.monotonic()
            self.chime('wake')
            await self.set_state()

    def working_sound(self, on, delay=None):
        """Start (after a delay) or stop the quiet 'still working' sound."""
        self.ambient_epoch += 1
        if not on:
            self.ambient_held = False
            return self.ambient.stop()
        epoch = self.ambient_epoch

        def begin():
            pcm = get_sound(self.cfg['working_sound'])
            if epoch == self.ambient_epoch and pcm and self.cfg['chimes'] and self.voice \
                    and self.brain.busy and not self.halting and not self.hearing \
                    and not self.talking() and not self.quiet:
                self.ambient.start(pcm, self.cfg['working_sound_period'],
                                   self.cfg['working_sound_volume'],
                                   self.cfg['working_sound_settle_after'],
                                   self.cfg['working_sound_settled_volume'])
        self.loop.call_later(self.cfg['working_sound_after'] if delay is None else delay, begin)

    def power_down(self):
        """The sound of going dormant: from here on it needs its name."""
        self.floor_open = False
        sound = get_sound(self.cfg['dormant_sound'])
        if self.voice and self.cfg['chimes'] and sound and not self.quiet:
            self.voice.play(sound)

    # -- actions ------------------------------------------------------------
    async def ask(self, text, heard=None):
        # Said or typed here: whatever comes back now is not to be emailed.
        self.mail_abort('A request at the computer cut in while I was working on this, so I have no finished answer '
                        'to send. Reply if you want me to carry on with it.')
        self._new_turn()
        await self.emit({'type': 'heard', 'text': heard or text})
        await self._send(text)

    def _new_turn(self):
        self.floor_open = False     # the conversation goes on; no power-down
        self.summoned = False
        self.halting = False
        self.on_hold = False
        self.reply_text = ''

    async def _send(self, text):
        self.sentences = SentenceStream()
        await self.brain.ask(text)
        self.working_sound(True)
        await self.set_state()

    async def stop(self, dormant=True):
        self.mail_abort('This was stopped at the computer before I finished.')
        self.working_sound(False)
        self.halting = self.brain.busy     # cleared when the job reports back
        self.on_hold = False
        self.expects_answer = False        # a stop does not open the floor
        self.summoned = False
        if self.voice:
            self.voice.stop()
        await self.brain.interrupt()
        self.attentive_until = 0
        if dormant:
            self.power_down()
        await self.set_state()

    # -- the virtual keyboard -------------------------------------------------------------------
    # `sparky keyboard` starts it and returns at once, so the brain can say "go ahead" and end its turn instead of
    # being tied up while the user types. With --report the brain is told how it ended (like a job report); with
    # --wait the call blocks until it ends (for scripts). The tracker types into the focused window itself; all that
    # ever comes back here is how it ended and how many characters, never which.
    def kbd_spawn(self, peek, place='auto'):
        if place not in ('auto', *PLACES):
            return None, 'the keyboard can go: auto, ' + ', '.join(PLACES)
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        python = os.path.join(here, '.venv-kbd', 'bin', 'python')
        if not os.path.exists(python):
            return None, 'the virtual keyboard is not installed: run ./install.sh'
        args = [python, '-m', 'sparky.kbd', '--json', '--camera', str(self.cfg['keyboard_camera']),
                '--dwell', str(self.cfg['keyboard_dwell']), '--seconds', str(self.cfg['keyboard_seconds']),
                '--place', place]
        if peek or self.cfg['keyboard_peek']:
            args.append('--peek')
        return asyncio.create_subprocess_exec(
            *args, cwd=here, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, start_new_session=True), None

    @staticmethod
    def kbd_result(raw):
        """(ok, sentence) from what the tracker printed."""
        try:
            r = json.loads((raw.decode().strip().splitlines() or ['{}'])[-1])
        except ValueError:
            r = {}
        n = r.get('characters', 0)
        how = r.get('result')
        if how == 'done':
            where = f" (keyboard shown at the {r['place']})" if r.get('place') else ''
            return True, (f"done: {n} characters typed" + (', Enter pressed' if r.get('enter') else ', Enter not pressed')
                          + where)
        if how == 'cancel':
            return False, f'cancelled by the user after {n} characters'
        if how == 'timeout':
            return False, f'timed out after {n} characters, the user did not finish'
        return False, 'the keyboard failed: ' + str(r.get('reason') or 'it stopped unexpectedly')

    async def keyboard_busy(self):
        """Is one up? One that was just closed is waited out, so it can be brought back somewhere else at once."""
        if not self.kbd or self.kbd.returncode is not None:
            return False
        if not getattr(self.kbd, 'closed', False):
            return True
        await self.kbd.wait()
        return False

    async def keyboard_start(self, peek=False, report=False, place='auto'):
        """Bring the keyboard up and return immediately."""
        if await self.keyboard_busy():
            return False, 'the keyboard is already up'
        coro, problem = self.kbd_spawn(peek, place)
        if problem:
            return False, problem
        proc = self.kbd = await coro
        asyncio.create_task(self.keyboard_watch(proc, report))
        text = 'the keyboard is up and the user is typing. Say one short line ("Keyboard is up, go ahead.") and end your turn; do not wait for it or check on it.'
        if report:
            text += ' A [keyboard report] message will arrive when they finish.'
        return True, text

    async def keyboard_watch(self, proc, report):
        raw = await proc.stdout.read()
        await proc.wait()
        if self.kbd is proc:
            self.kbd = None
        if not report or getattr(proc, 'closed', False) or self.resetting:
            return                  # closed on purpose, or the session is gone: nobody is waiting for it
        ok, text = self.kbd_result(raw)
        self.reports.append(('keyboard', f'[keyboard report] {text}'))
        if self.report_watch is None or self.report_watch.done():
            self.report_watch = asyncio.create_task(self.watch_reports())

    async def keyboard(self, reader, peek=False, place='auto'):
        """The blocking form (`sparky keyboard --wait`): returns (ok, sentence) when it ends. A hang-up ends it."""
        if await self.keyboard_busy():
            return False, 'the keyboard is already up'
        coro, problem = self.kbd_spawn(peek, place)
        if problem:
            return False, problem
        proc = self.kbd = await coro
        out = asyncio.ensure_future(proc.stdout.read())
        gone = asyncio.ensure_future(reader.read(1))        # the client sends nothing more: this is its hang-up
        try:
            await asyncio.wait({out, gone}, return_when=asyncio.FIRST_COMPLETED)
            if not out.done():
                self.kill_keyboard()
                return False, 'cancelled'
            await proc.wait()
        finally:
            gone.cancel()
            if self.kbd is proc:
                self.kbd = None
        return self.kbd_result(out.result())

    def kill_keyboard(self):
        """Close it now. Returns whether there was one."""
        if self.kbd and self.kbd.returncode is None:
            self.kbd.closed = True
            try:
                os.killpg(self.kbd.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            return True
        return False

    async def compact(self):
        """Compact the session on request: same session, same process, the summary steered by compact.md."""
        self.working_sound(False)
        if self.voice:
            self.voice.stop()
        if not await self.brain.compact():
            return self.say(['Not now, I am in the middle of something.'])
        self.say(['Compacting.'])
        await self.set_state()

    async def reset(self, announce=True):
        self.kill_keyboard()
        self.working_sound(False)
        if self.voice and announce:
            self.voice.stop()
        self.resetting = True       # no report may slip into the session on its way out
        self.mail_abort('A new session was started before I finished this.')
        for thread in set(self.mail_jobs.values()):
            self.mail_reply(thread, 'A new session was started, which stopped the background work for this request.')
        self.mail_jobs = {}
        try:
            await self.jobs.clear()
            await self.brain.reset()
            await self.jobs.clear()     # anything the old session started while it was dying
            self.reports = []
        finally:
            self.resetting = False
        self.archive()
        self.history = []
        self.attentive_until = 0
        self.reset_after_reply = False
        await self.emit({'type': 'reset'})
        if announce:
            self.say(['Done.'])
        await self.set_state()

    # -- background jobs -------------------------------------------------------
    def jobs_changed(self):
        asyncio.ensure_future(self.emit({'type': 'jobs', 'jobs': self.jobs.listing()}))

    async def job_command(self, msg):
        """`sparky job ...` -> (ok, the text the command line prints)."""
        action = msg.get('action')
        self.jobs.max_running = self.cfg['jobs_max']        # both can be changed live with `sparky set`
        self.jobs.timeout_minutes = self.cfg['job_timeout_minutes']
        try:
            if action == 'start':
                task = str(msg.get('task') or '').strip()
                if not task:
                    return False, 'sparky: no task given'
                job = self.jobs.start(task, msg.get('title'))
                if self.mail_turn:
                    self.mail_jobs[job.id] = self.mail_turn['thread']
                return True, f'job {job.id} started: {job.title}'
            if action == 'list':
                now = time.time()
                return True, '\n'.join(listing_line(j, now) for j in self.jobs.listing()) or 'no jobs'
            if action == 'cancel' and msg.get('id') == 'all':
                count = await self.jobs.cancel_all()
                for job_id in list(self.mail_jobs):
                    self.mail_job_cancelled(job_id)
                self.reports = [r for r in self.reports    # a cancelled job reports nothing
                                if not (j := self.jobs.get(r[0])) or j.state != 'cancelled']
                return True, f'cancelled {count} jobs'
            try:
                job_id = int(msg.get('id'))
            except (TypeError, ValueError):
                return False, 'no such job'
            if action == 'show':
                job = self.jobs.get(job_id)
                return (True, show_text(job)) if job else (False, 'no such job')
            if action == 'cancel':
                await self.jobs.cancel(job_id)
                self.mail_job_cancelled(job_id)
                self.reports = [r for r in self.reports if r[0] != job_id]
                return True, f'job {job_id} cancelled'
            if action == 'answer':
                text = str(msg.get('text') or '').strip()
                if not text:
                    return False, 'sparky: no answer given'
                self.jobs.answer(job_id, text)
                if self.mail_turn:          # answered by email: the outcome goes to that thread
                    self.mail_jobs[job_id] = self.mail_turn['thread']
                self.reports = [r for r in self.reports if r[0] != job_id]     # the question is settled
                return True, f'job {job_id} resumed'
            return False, f'sparky: unknown job command {action!r}'
        except JobError as e:
            return False, str(e)

    # -- requests by email ---------------------------------------------------------
    def mail_reply(self, thread, text, request_id=None):
        self.mail_out.append({'type': 'mail_reply', 'thread': thread, 'text': text, 'id': request_id})
        self.mail_flush()

    def mail_flush(self):
        w = self.mail_writer
        while self.mail_out and w and not w.is_closing():
            w.write((json.dumps(self.mail_out.pop(0)) + '\n').encode())

    def mail_abort(self, why):
        turn, self.mail_turn = self.mail_turn, None
        if turn:
            self.mail_reply(turn['thread'], why, turn['id'])

    def mail_done(self, text):
        turn, self.mail_turn = self.mail_turn, None
        self.mail_reply(turn['thread'], '\n\n'.join([text.strip(), *turn['detail']]).strip(), turn['id'])

    def mail_job_cancelled(self, job_id):
        thread = self.mail_jobs.pop(job_id, None)
        if thread and not (self.mail_turn and self.mail_turn['thread'] == thread):
            self.mail_reply(thread, 'The background work for this request was cancelled.')

    def on_mail(self, msg):
        self.mail_queue.append({'id': str(msg.get('id')), 'thread': str(msg.get('thread')), 'text': str(msg['text'])})
        self.watch()

    def watch(self):
        if self.report_watch is None or self.report_watch.done():
            self.report_watch = asyncio.create_task(self.watch_reports())

    async def deliver_mail(self):
        """Give the brain the oldest emailed request, on its own, so the reply is that request's alone."""
        if not self.mail_queue or not self.at_gap(even_quiet=True):
            return False
        request = self.mail_queue.pop(0)
        self._new_turn()
        self.t_heard = None
        self.mail_turn = {'id': request['id'], 'thread': request['thread'], 'detail': []}
        said = request['text'].split('Their message:\n', 1)[-1]
        await self.emit({'type': 'heard', 'text': 'Email: ' + said[:300]})
        try:
            await self._send(request['text'])
        except Exception:
            self.brain.busy = False
            self.mail_turn = None
            self.mail_queue.insert(0, request)
            raise
        return True

    async def on_job_report(self, job):
        self.reports.append((job.id, report_text(job)))
        self.watch()

    def at_gap(self, even_quiet=False):
        """May Sparky speak up unasked: nobody is talking or expected to, and it has nothing else in hand.
        `even_quiet`: emailed work goes on during quiet hours (silently)."""
        return not (self.quiet and not even_quiet or self.deaf or self.resetting or self.brain.busy or self.hearing
                    or (self.voice and self.voice.pending) or time.monotonic() < self.attentive_until)

    async def watch_reports(self):
        """Runs while reports or emailed requests are queued. The gap has to last: "stopped hearing" comes just
        before the words themselves, and the end of speech just before the follow-up window opens."""
        since = None
        while self.reports or self.mail_queue:
            emailed = bool(self.mail_queue) or any(r[0] in self.mail_jobs for r in self.reports)
            if not self.at_gap(even_quiet=emailed):
                since = None
            elif since is None:
                since = time.monotonic()
            elif time.monotonic() - since >= (MAIL_SETTLE if emailed else REPORT_SETTLE):
                since = None
                try:
                    if not await self.deliver_mail():
                        await self.deliver_reports()
                except Exception as e:  # noqa: BLE001 - still queued; try again shortly
                    print('could not deliver a job report or email:', e, flush=True)
                    await asyncio.sleep(5)
            await asyncio.sleep(0.2)

    async def deliver_reports(self):
        """Tell the brain what is queued, in one message, if this is a gap. Reports belonging to an email
        thread go on their own, one thread at a time, so that only they are emailed."""
        if not self.reports:
            return False
        tags = [self.mail_jobs.get(r[0]) for r in self.reports]
        thread = next((t for t in tags if t), None)     # emailed ones first: they may go during quiet hours
        if not self.at_gap(even_quiet=thread is not None):
            return False
        queued = [r for r, t in zip(self.reports, tags) if t == thread]
        self.reports = [r for r, t in zip(self.reports, tags) if t != thread]
        text = '\n\n'.join(t for _, t in queued)
        if thread:
            text += '\n\n(This work was requested by email: your reply is also emailed to the user.)'
            self.mail_turn = {'id': None, 'thread': thread, 'detail': []}
        self._new_turn()
        self.t_heard = None         # nobody spoke: nothing to time the reply against
        await self.emit({'type': 'job_report', 'text': text})     # not 'heard', and no chime
        try:
            await self._send(text)
        except Exception:
            self.brain.busy = False
            self.mail_turn = None
            self.reports = queued + self.reports
            raise
        for job_id, _ in queued:
            job = self.jobs.get(job_id) if thread else None
            if job and job.state not in ('waiting', 'running'):
                self.mail_jobs.pop(job_id, None)
            print(f'job {job_id} report delivered', flush=True)
        return True

    def archive(self):
        """Distil finished sessions into the searchable archive (`sparky history`)."""
        def run():
            try:
                from . import history
                history.sync()
            except Exception as e:  # noqa: BLE001 - never let bookkeeping hurt the assistant
                print('history sync failed:', e, flush=True)
        threading.Thread(target=run, daemon=True, name='history').start()

    async def train(self, words, retrain=False):
        """Run the guided recording session; its progress goes to the extension's panel."""
        if self.trainer and self.trainer.returncode is None:
            return
        words = [str(w)[:40] for w in words if str(w).strip()][:8]
        env = {**os.environ, 'SPARKY_TRAIN_JSON': '1'}
        self.trainer = await asyncio.create_subprocess_exec(
            sys.executable, '-W', 'ignore', '-m', 'sparky.train_session', *words, *(['--retrain'] if retrain else []),
            env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,      # its own process group, so cancelling takes its helpers too
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        asyncio.ensure_future(self._train_events(self.trainer))

    async def _train_events(self, proc):
        async def pump():
            while line := await proc.stdout.readline():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                await self.emit({'type': 'train', **event})
        reader = asyncio.ensure_future(pump())
        code = await proc.wait()        # the process ending is what counts, not the pipe closing
        try:
            await asyncio.wait_for(reader, 1.0)
        except (asyncio.TimeoutError, TimeoutError):
            reader.cancel()
        self._kill_group(proc, signal.SIGKILL)      # nothing of it may outlive it
        if code == 0:
            self.reload_models()        # the new detectors take effect now
        self.deaf = False       # a session that died must not leave it deaf
        if code != 0:
            await self.emit({'type': 'train', 'phase': 'done', 'cancelled': True})

    @staticmethod
    def _kill_group(proc, sig):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    async def train_cancel(self):
        proc = self.trainer
        if proc and proc.returncode is None:
            self._kill_group(proc, signal.SIGTERM)
            self.loop.call_later(2.0, lambda: self._kill_group(proc, signal.SIGKILL) if proc.returncode is None else None)

    # -- quiet ----------------------------------------------------------------
    def _quiet_file(self):
        return os.path.join(DATA, 'quiet.json')

    def _load_quiet(self):
        """Pick up a manual quiet (or an override of the schedule) that a restart interrupted."""
        try:
            with open(self._quiet_file()) as f:
                saved = json.load(f)
            self.manual_until = float(saved['manual_until']) if saved.get('manual_until') is not None else None
            self.skip_until = float(saved.get('skip_until') or 0.0)
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save_quiet(self):
        try:
            os.makedirs(DATA, exist_ok=True)
            with open(self._quiet_file(), 'w') as f:
                json.dump({'manual_until': self.manual_until, 'skip_until': self.skip_until}, f)
        except OSError:
            pass

    def _schedule_end(self):
        """The end of the scheduled quiet window we are in, as a datetime, or None."""
        try:
            spans = parse_hours(self.cfg['quiet_hours'])
            return window_end(datetime.now(), spans, parse_days(self.cfg['quiet_days'])) if spans else None
        except ValueError as e:
            if getattr(self, '_quiet_warned', None) != str(e):
                self._quiet_warned = str(e)
                print(f'quiet_hours ignored: {e}', flush=True)
            return None

    def quiet_now(self):
        """(is it quiet, why, until when as HH:MM or None)."""
        now = time.time()
        end = self._schedule_end()
        scheduled = end is not None and now >= self.skip_until
        manual = self.manual_until is not None and now < self.manual_until
        if self.manual_until is not None and not manual:
            self.manual_until = None        # it has run out
            self._save_quiet()
        if manual and (self.manual_until == float('inf') or not scheduled):
            return True, 'manual', None if self.manual_until == float('inf') else clock(self.manual_until)
        if manual or scheduled:
            until = max(t for t in ((self.manual_until if manual else None), end.timestamp() if scheduled else None) if t)
            return True, 'schedule' if scheduled else 'manual', clock(until)
        return False, '', None

    async def apply_quiet(self, announce=False):
        """Bring Sparky in line with the schedule and any manual setting. Runs every few seconds."""
        on, reason, until = self.quiet_now()
        if self.ears:
            self.ears.paused = on       # the microphone is read and thrown away
        changed = (on, reason, until) != (self.quiet, self.quiet_reason, self.quiet_until)
        self.quiet, self.quiet_reason, self.quiet_until = on, reason, until
        if changed or announce:
            if on and changed:
                self.floor_open = self.hearing = self.processing = self.on_hold = self.soft_hold = False
                self.working_sound(False)
                if self.voice:
                    self.voice.stop()
            print(f'quiet: {"on" if on else "off"}' + (f' ({reason}, until {until})' if on and until else f' ({reason})' if on else ''),
                  flush=True)
            await self.emit({'type': 'quiet', 'on': on, 'until': until, 'reason': reason})
            await self.set_state()

    async def set_quiet(self, on, seconds=None):
        """The user's switch (menu or command line). Ending quiet during a scheduled window lasts until that window ends."""
        now = time.time()
        if on:
            self.manual_until = now + seconds if seconds else float('inf')
            self.skip_until = 0.0
        else:
            self.manual_until = None
            end = self._schedule_end()
            self.skip_until = end.timestamp() if end else 0.0
        self._save_quiet()
        await self.apply_quiet(announce=True)

    async def watch_quiet(self):
        while True:
            await self.apply_quiet()
            await asyncio.sleep(10)

    def say(self, sentences):
        if self.quiet:
            return
        if self.voice and self.cfg['speak']:
            self.voice.say(sentences)

    # -- brain events -------------------------------------------------------
    async def on_brain(self, e):
        kind = e['type']
        if kind == 'turn':          # one nobody asked for (the brain's own background command ended)
            self.floor_open = False
            self.reply_text = ''
            self.sentences = SentenceStream()
            self.working_sound(True)
            await self.set_state()
        elif kind == 'delta':
            if self.halting:
                return
            self.trace('first words from Claude')
            await self.emit(e)
            self.reply_text += e['text']
            self.say(self.sentences.feed(e['text']))
        elif kind == 'tool':
            await self.emit(e)
        elif kind == 'compact':
            await self.emit(e)
        elif kind == 'compacted':
            self.say([f"Done. Context is down to {(self.brain.context or 0) // 1000}k."])
            await self.set_state()
        elif kind == 'done':
            if self.brain.context:
                print(f'context: {self.brain.context // 1000}k tokens', flush=True)
            halted, self.halting = self.halting, False
            self.working_sound(False)
            emailed = bool(self.mail_turn) and not halted
            if emailed:
                self.mail_done(f"Something went wrong: {e['text']}" if e.get('error') else e['text'])
            if halted:
                # The job he stopped has wound down: say nothing more about it
                # and stay dormant rather than opening the floor.
                self.sentences = SentenceStream()
                await self.emit({'type': 'reply', 'text': '', 'error': False})
                return await self.set_state()
            self.say(self.sentences.flush())
            await self.emit({'type': 'reply', 'text': e['text'], 'error': e.get('error', False)})
            # Only a question earns an answer without the wake word; otherwise
            # a radio or a film in the room would be taken for a command.
            mode = self.cfg['followup']
            if emailed and mode == 'always':
                mode = 'question'       # nobody may be in the room: do not open the floor to chatter
            self.expects_answer = mode == 'always' or \
                (mode == 'question' and e['text'].rstrip().endswith('?'))
            if not (self.voice and self.voice.pending):
                if self.reset_after_reply:
                    await self.reset(announce=False)
                elif self.expects_answer:
                    self.open_floor()
            await self.set_state()
        elif kind == 'error':
            await self.emit(e)
            self.chime('error')
        elif kind == 'ready':
            await self.emit({'type': 'note', 'text': f"session {e['session'][:8]} on {e['model']}"})

    # -- threads calling in ---------------------------------------------------
    def from_thread(self, coro):
        asyncio.run_coroutine_threadsafe(coro, self.loop)

    async def on_speaking(self, on):
        if on:
            self.trace('Sparky starts speaking')
        # Quiet while talking; if it then goes back to work, the sound returns.
        self.working_sound(not on and self.brain.busy)
        if not on:
            self.on_hold = False
        if not on and self.reset_after_reply and not self.brain.busy:
            await self.reset(announce=False)
        elif not on and self.expects_answer and not self.brain.busy:
            self.open_floor()
        await self.set_state()

    def open_floor(self):
        """Accept speech without the wake word for a few seconds."""
        self.expects_answer = False
        self.summoned = False
        self.floor_open = True
        self.attentive_until = time.monotonic() + self.cfg['followup_seconds']
        self.loop.call_later(self.cfg['followup_seconds'] + 0.1,
                             lambda: asyncio.ensure_future(self.floor_expired(update=True)))

    async def floor_expired(self, update=False):
        """Close a follow-up window that ran out unused, audibly."""
        expired = time.monotonic() >= self.attentive_until
        if expired and self.on_hold and not self.hearing:
            self.on_hold = False            # he never came back to it: drop the rest
            self.expects_answer = False
            if self.voice:
                self.voice.stop()
        quiet = not (self.hearing or self.brain.busy or self.talking())
        if self.floor_open and expired and quiet:
            self.power_down()
        if update:
            await self.set_state()

    async def on_hearing(self, on):
        self.hearing = on
        if not on:
            self.heard_end = time.monotonic()
        if on:  # judge the window by when he started talking, not when he finished
            self.processing = False
            self.stopped_by_ear = False
            if time.monotonic() - self.woke_at > 2:
                self.woke_early = False     # left over from a detector hit after the last utterance
            self.onset_over_speech = bool(self.voice and self.voice.speaking)
            self.onset_in_window = time.monotonic() < self.attentive_until
            if self.ambient.running:    # he is speaking: go quiet at once
                self.ambient.stop()
                self.ambient_held = True
        if on and self.cfg['barge_in'] and self.voice and self.voice.speaking and not (self.quiet or self.deaf):
            self.voice.pause()      # someone is talking over us: hold and listen
        await self.set_state()

    async def on_processing(self, on):
        """He stopped talking and it is being turned into text (or, off: he went on, or it was nothing)."""
        self.processing = on and not (self.quiet or self.deaf)
        await self.set_state()

    def start_speech(self):
        """Load the speech models off the event loop; Sparky works by text meanwhile."""
        def load():
            try:
                if self.cfg['speak']:
                    from .voice import Voice, load_engine
                    folder = os.path.join(DATA, 'voices')
                    try:
                        engine = load_engine(folder, self.cfg['voice'], self.cfg['voice_fast'])
                    except Exception as e:  # noqa: BLE001 - a broken voice must not leave Sparky mute
                        print(f"voice {self.cfg['voice']!r} failed ({e}); using {DEFAULTS['voice']}", flush=True)
                        engine = load_engine(folder, DEFAULTS['voice'])
                    self.voice = Voice(engine, lambda on: self.from_thread(self.on_speaking(on)),
                                       lambda: self.from_thread(self.set_state()),
                                       speed=lambda: self.cfg['voice_speed'],
                                       on_level=lambda v: self.send_level('out', v))
                from .ears import Ears
                heads = {}
                if self.cfg['wake_model'] and os.path.isdir(WAKE_MODELS):
                    from .wake import Head
                    heads = self.load_heads()
                self.ears = Ears(
                    lambda *a: self.from_thread(self.on_utterance(*a)),
                    lambda on: self.from_thread(self.on_hearing(on)),
                    self.cfg['whisper_model'], self.cfg['whisper_device'],
                    is_speaking=self.talking,
                    on_processing=lambda on: self.from_thread(self.on_processing(on)),
                    on_partial=lambda text: self.from_thread(self.on_partial(text)),
                    early=self.cfg['early_wake'],
                    min_rms=self.cfg['min_loudness'], speak_rms=self.cfg['min_loudness_speaking'],
                    end_silence_ms=self.cfg['end_silence_ms'], max_seconds=self.cfg['max_talk_seconds'],
                    on_level=lambda v: self.send_level('in', v),
                    skip_check=self.can_skip_transcribing,
                    stop_wanted=self.only_stop_cuts_in,
                    on_stop_words=lambda text, hit: self.from_thread(self.on_stop_words(text, hit)),
                    detector_min_loudness=self.cfg['detector_min_loudness'],
                    wake_heads=heads, on_wake=lambda word, score, clip: self.loop.call_soon_threadsafe(self.keyword, word, score, clip))
                self.ears.paused = self.quiet
                self.ears.start()
                self.ears.ready.wait(300)
                self.from_thread(self.emit({'type': 'note', 'text': f'speech ready: {getattr(self.ears, "backend", None)}'}))
                self.from_thread(self.set_state())
            except Exception as e:  # noqa: BLE001
                self.from_thread(self.emit({'type': 'error', 'text': f'speech unavailable: {e}'}))
        import threading
        threading.Thread(target=load, daemon=True, name='speech-loader').start()

    # -- socket -------------------------------------------------------------
    async def client(self, reader, writer):
        self.clients.add(writer)
        try:
            writer.write((json.dumps(self.status()) + '\n').encode())
            for event in self.history:
                writer.write((json.dumps({**event, 'replay': True}) + '\n').encode())
            while line := await reader.readline():
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                cmd = msg.get('cmd')
                if cmd == 'ask' and msg.get('text'):
                    if self.voice:
                        self.voice.stop()
                    await self.ask(msg['text'])
                elif cmd == 'say' and msg.get('text'):
                    stream = SentenceStream()   # sentence by sentence: one long render delays the first word
                    self.say(stream.feed(msg['text']) + stream.flush())
                elif cmd == 'fire':
                    # For testing without a voice: act as if a detector had just fired.
                    await self.on_hearing(True)
                    await asyncio.sleep(0.2)
                    self.keyword(msg.get('word', 'sparky'), float(msg.get('score', 0.95)), b'\x01\x00' * 16000)
                    await asyncio.sleep(0.2)
                    await self.on_hearing(False)
                elif cmd == 'face' and msg.get('mode') in ('auto', 'companion', 'ambient', 'hidden', 'away'):
                    mode = msg['mode']
                    if mode != 'away':          # "away" is for now only; the rest is remembered
                        self.cfg['face'] = mode
                        save_setting('face', mode)
                    await self.emit({'type': 'face', 'mode': mode})
                elif cmd == 'face' and msg.get('mode') in ('top', 'under'):
                    self.cfg['face_on_top'] = msg['mode'] == 'top'
                    save_setting('face_on_top', self.cfg['face_on_top'])
                    await self.emit({'type': 'face', 'on_top': self.cfg['face_on_top']})
                elif cmd == 'subscribe':
                    if msg.get('levels'):
                        self.level_clients.add(writer)
                elif cmd == 'stop':
                    await self.stop()
                elif cmd == 'job':
                    ok, text = await self.job_command(msg)
                    writer.write((json.dumps({'type': 'note', 'ok': ok, 'text': text}) + '\n').encode())
                elif cmd == 'mail_listen':
                    self.mail_writer = writer
                    self.mail_flush()
                elif cmd == 'mail' and msg.get('text'):
                    self.on_mail(msg)
                elif cmd == 'mail_detail':
                    ok = bool(self.mail_turn and msg.get('text'))
                    if ok:
                        self.mail_turn['detail'].append(str(msg['text']).strip()[:50000])
                    note = 'added to the email reply' if ok else 'there is no emailed request in hand'
                    writer.write((json.dumps({'type': 'note', 'ok': ok, 'text': note}) + '\n').encode())
                elif cmd == 'keyboard':
                    place = msg.get('place') or 'auto'
                    if msg.get('wait'):
                        ok, text = await self.keyboard(reader, peek=bool(msg.get('peek')), place=place)
                        writer.write((json.dumps({'type': 'note', 'ok': ok, 'text': text}) + '\n').encode())
                        break
                    ok, text = await self.keyboard_start(peek=bool(msg.get('peek')), report=bool(msg.get('report')),
                                                         place=place)
                    writer.write((json.dumps({'type': 'note', 'ok': ok, 'text': text}) + '\n').encode())
                elif cmd == 'keyboard_close':
                    closed = self.kill_keyboard()
                    writer.write((json.dumps({'type': 'note', 'ok': True,
                                              'text': 'keyboard closed' if closed else 'the keyboard was not up'}) + '\n').encode())
                elif cmd == 'train':
                    await self.train(msg.get('words') or ['sparky', 'stop'], retrain=bool(msg.get('retrain')))
                elif cmd == 'train_cancel':
                    await self.train_cancel()
                elif cmd == 'reset':
                    if msg.get('after_reply') and self.brain.busy:
                        self.reset_after_reply = True
                    else:
                        await self.reset()
                elif cmd == 'quiet':
                    try:
                        secs = parse_duration(msg['for']) if msg.get('for') else None
                        await self.set_quiet(bool(msg.get('on', True)), secs)
                        reply = None
                    except ValueError as e:
                        reply = f'cannot set quiet: {e}'
                    if reply:
                        writer.write((json.dumps({'type': 'note', 'text': reply}) + '\n').encode())
                elif cmd == 'deaf':        # used by the training session while it records
                    self.deaf = bool(msg.get('on', True))
                    await self.set_state()
                elif cmd == 'set' and msg.get('key') in self.cfg:
                    key, old = msg['key'], self.cfg[msg['key']]
                    value = msg.get('value')
                    try:
                        if isinstance(old, bool):
                            value = str(value).lower() in ('1', 'true', 'yes', 'on')
                        elif isinstance(old, (int, float)):
                            value = float(value)
                        elif isinstance(old, list):
                            raise ValueError('edit lists in the config file')
                        if key == 'quiet_hours':
                            parse_hours(value)
                        elif key == 'quiet_days':
                            parse_days(value)
                        self.cfg[key] = value
                        save_setting(key, value)
                        reply = f'{key} = {value!r}' + (' (takes effect at the next restart)' if key in RESTART_KEYS else '')
                        if key in ('quiet_hours', 'quiet_days'):
                            await self.apply_quiet(announce=True)
                        if key.startswith('face'):
                            await self.emit({'type': 'face', 'mode': self.cfg['face'],
                                             'color': self.cfg['face_color'], 'on_top': self.cfg['face_on_top']})
                    except ValueError as e:
                        reply = f'cannot set {key}: {e}'
                    writer.write((json.dumps({'type': 'note', 'text': reply}) + '\n').encode())
                elif cmd == 'hear':
                    # For testing without a microphone: behave exactly as if
                    # this had just been said aloud.
                    await self.on_hearing(True)
                    await asyncio.sleep(0.4)
                    await self.on_hearing(False)
                    await self.on_utterance(msg.get('text', ''), float(msg.get('seconds', 1.0)), 0.0,
                                            {'level': 'test', 'gate': 'test', 'finished': time.monotonic()})
                elif cmd == 'status':
                    writer.write((json.dumps(self.status()) + '\n').encode())
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self.clients.discard(writer)
            self.level_clients.discard(writer)
            writer.close()


async def main():
    sparky = Sparky(load_config())
    if os.path.exists(SOCKET):
        os.unlink(SOCKET)
    server = await asyncio.start_unix_server(sparky.client, SOCKET)
    os.chmod(SOCKET, 0o600)
    await sparky.brain.start()
    sparky.start_speech()
    sparky.archive()
    await sparky.set_state()
    asyncio.ensure_future(sparky.watch_quiet())
    loop = asyncio.get_running_loop()

    def terminate():
        sparky.jobs.kill_now()      # workers have process groups of their own
        sparky.kill_keyboard()
        loop.remove_signal_handler(signal.SIGTERM)      # back to the default, and die of it
        os.kill(os.getpid(), signal.SIGTERM)

    loop.add_signal_handler(signal.SIGTERM, terminate)
    try:
        async with server:
            await server.serve_forever()
    finally:
        await sparky.jobs.clear()
        await sparky.brain.stop()


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
