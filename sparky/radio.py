"""The on-screen radio: what it knows and what its controls do, with no window, sound or camera in it.

    sparky radio [open|play|stop|toggle|next|prev|station|country|volume|place|list|status|close] [WHAT] [--place P]

The radio itself is sparky/radioapp.py, a small process of its own (the systemd user unit `sparky-radio`) that
draws the set (sparky/radioview.py), plays the stream and runs the hand tracker (sparky/radiotrack.py). This
module is the station list, the layout of the controls (pressed the same way as keys of the virtual keyboard,
sparky/kbdlayout.py), the state machine behind them, and the command line that talks to the process over
$XDG_RUNTIME_DIR/sparky-radio.sock, one JSON object per line. It needs no help from the voice service.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import tomllib
import unicodedata

from sparky.kbdlayout import Engine, Key

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.environ.get('XDG_RUNTIME_DIR') or '/tmp'
SOCKET = os.path.join(RUNTIME, 'sparky-radio.sock')
DAEMON_SOCKET = os.path.join(RUNTIME, 'sparky.sock')
CONFIG = os.path.join(os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'), 'sparky', 'config.toml')
STATE = os.path.join(os.environ.get('XDG_STATE_HOME') or os.path.expanduser('~/.local/state'), 'sparky', 'radio.json')
UNIT = 'sparky-radio'
OLD_UNIT = 'radio.service'          # the bare `systemd-run --unit=radio gst-play-1.0 URL` way of playing

PLACES = ('top-left', 'top-right', 'bottom-left', 'bottom-right', 'middle', 'top', 'bottom')
DEFAULT_PLACE = 'bottom-left'       # the assistant's orb sits bottom right
ACTIONS = ('open', 'play', 'stop', 'toggle', 'next', 'prev', 'station', 'country', 'volume', 'place', 'list', 'status',
           'close')

# Official stream addresses: Bauer Media's, Sveriges Radio's (from api.sr.se) and SomaFM's (from its playlists).
STATIONS = [
    {'name': 'NRJ Stockholm', 'short': 'NRJ', 'dial': '105.1', 'kind': 'pop hits',
     'url': 'http://live-bauerse-fm.sharp-stream.com/nrj_instreamtest_se_mp3'},
    {'name': 'Rockklassiker', 'short': 'ROCK', 'kind': 'classic rock',
     'url': 'https://live-bauerse-fm.sharp-stream.com/rockklassiker_instream_se_mp3'},
    {'name': 'Sveriges Radio P3', 'short': 'P3', 'dial': '99.3', 'kind': 'music and talk', 'say': 'P 3',
     'url': 'https://www.sverigesradio.se/topsy/direkt/srapi/164.mp3'},
    {'name': 'P4 Stockholm', 'short': 'P4', 'dial': '103.3', 'kind': 'local news and music', 'say': 'P 4 Stockholm',
     'url': 'https://www.sverigesradio.se/topsy/direkt/srapi/701.mp3'},
    {'name': 'Groove Salad', 'short': 'CHILL', 'dial': 'SomaFM', 'kind': 'chill ambient downtempo',
     'url': 'https://ice6.somafm.com/groovesalad-128-mp3'},
    {'name': 'Underground 80s', 'short': '80s', 'dial': 'SomaFM', 'kind': 'synthpop new wave eighties',
     'say': 'Underground eighties', 'url': 'https://ice4.somafm.com/u80s-128-mp3'},
]
# Global's own stream host (musicradio.com) and the BBC's World Service stream; the BBC's home stations are not
# offered outside the United Kingdom.
STATIONS_UK = [
    {'name': 'Capital FM', 'short': 'CAPITAL', 'dial': '95.8', 'kind': 'pop hits',
     'url': 'https://media-ssl.musicradio.com/CapitalMP3'},
    {'name': 'Radio X', 'short': 'RADIO X', 'dial': '104.9', 'kind': 'rock indie alternative',
     'url': 'https://media-ssl.musicradio.com/RadioXUKMP3'},
    {'name': 'LBC', 'short': 'LBC', 'dial': '97.3', 'kind': 'talk phone-in news', 'say': 'L B C',
     'url': 'https://media-ssl.musicradio.com/LBCUKMP3'},
    {'name': 'BBC World Service', 'short': 'BBC', 'dial': 'BBC', 'kind': 'world news',
     'url': 'http://stream.live.vc.bbcmedia.co.uk/bbc_world_service'},
    {'name': 'Classic FM', 'short': 'CLASSIC', 'dial': '100.9', 'kind': 'classical',
     'url': 'https://media-ssl.musicradio.com/ClassicFMMP3'},
    {'name': 'Smooth Chill', 'short': 'CHILL', 'dial': 'DAB', 'kind': 'chill downtempo',
     'url': 'https://media-ssl.musicradio.com/SmoothChillMP3'},
]
# Kan's addresses are the ones its own station pages play (kan.org.il); Galei Tzahal's are on its CDN, Bynet.
_KAN = 'https://kancdn.medonecdn.net/livehls/oil/kancdn-live/live/radio/{}/live.livx/playlist.m3u8?renditions&fmp4&dvr=7200000'
STATIONS_ISRAEL = [
    {'name': 'Galgalatz', 'short': 'GLGLZ', 'dial': '91.8', 'kind': 'pop hits',
     'url': 'https://glzwizzlv.bynetcdn.com/glglz_mp3'},
    {'name': 'Galei Tzahal', 'short': 'GALATZ', 'dial': '96.6', 'kind': 'news and talk', 'say': 'Galatz',
     'url': 'https://glzwizzlv.bynetcdn.com/glz_mp3'},
    {'name': 'Kan 88', 'short': 'KAN 88', 'dial': '88', 'kind': 'rock alternative jazz', 'say': 'Kan eighty eight',
     'url': _KAN.format('kan_88')},
    {'name': 'Kan Gimel', 'short': 'GIMEL', 'dial': '97.8', 'kind': 'israeli music',
     'url': _KAN.format('kan_gimel')},
    {'name': 'Kan Bet', 'short': 'KAN BET', 'dial': '95.5', 'kind': 'news current affairs',
     'url': _KAN.format('kan_reshet_bet')},
    {'name': 'Kan Kol HaMusica', 'short': 'MUSICA', 'dial': 'Kan', 'kind': 'classical chill',
     'url': _KAN.format('kan_kol_hamuzika')},
]
PRESETS = 6                 # buttons on the set; further stations are reached with previous and next

# The banks of presets, in the order of the flag buttons: key, name, config key, built-ins.
COUNTRIES = ('sweden', 'uk', 'israel')
BANKS = {
    'sweden': ('Sweden', 'radio_stations', STATIONS),
    'uk': ('UK', 'radio_stations_uk', STATIONS_UK),
    'israel': ('Israel', 'radio_stations_israel', STATIONS_ISRAEL),
}
_COUNTRY_WORDS = {
    'sweden': ('sweden', 'swedish', 'se', 'sverige'),
    'uk': ('uk', 'u k', 'united kingdom', 'britain', 'british', 'great britain', 'england', 'english', 'gb'),
    'israel': ('israel', 'israeli', 'il', 'hebrew'),
}


def normal_country(text):
    """'British radio' -> 'uk'; None when it is not a country we have."""
    words = re.sub(r'\b(the|station|stations|radio|music|channel|channels|presets|country|bank)\b', ' ', plain(str(text or '')))
    words = ' '.join(words.split())
    return next((c for c, names in _COUNTRY_WORDS.items() if words in names), None)


# -- settings and memory -------------------------------------------------------------------------
def load_config(path=CONFIG):
    try:
        with open(path, 'rb') as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        if not isinstance(e, FileNotFoundError):
            print(f'sparky-radio: {path}: {e}', file=sys.stderr, flush=True)
        return {}


def stations_from(cfg, country='sweden'):
    """A bank's list from the config file, or the built-in one when it has none that work."""
    _, key, builtin = BANKS[country]
    out = []
    for s in cfg.get(key) or []:
        if isinstance(s, dict) and str(s.get('name', '')).strip() \
                and str(s.get('url', '')).startswith(('http://', 'https://')):
            out.append({k: str(v) for k, v in s.items()})
    return out or [dict(s) for s in builtin]


def load_state(path=STATE):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(data, path=STATE):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + '.tmp', 'w') as f:
            json.dump(data, f)
        os.replace(path + '.tmp', path)
    except OSError as e:
        print(f'sparky-radio: cannot remember settings: {e}', file=sys.stderr, flush=True)


def plain(text):
    text = unicodedata.normalize('NFKD', text.lower())
    return ' '.join(re.findall(r'[a-z0-9]+', text))


def find_station(stations, wanted):
    """The index of the station asked for by number (from 1), name, button label or kind; None if unclear."""
    w = plain(wanted)
    w = re.sub(r'\b(the|station|channel|radio|something|music|preset|number)\b', ' ', w).split()
    w = ' '.join(w) or plain(wanted)
    if not w:
        return None
    if w.isdigit():         # a preset's number; never a piece of some frequency
        return int(w) - 1 if 1 <= int(w) <= len(stations) else None
    fields = [[plain(s.get(k, '')) for k in ('name', 'short', 'say', 'kind', 'dial')] for s in stations]
    for i, f in enumerate(fields):
        if w in (f[0], f[1], f[2], f[4]):
            return i
    squeezed = w.replace(' ', '')
    for test in (lambda f: squeezed in f[0].replace(' ', ''), lambda f: all(x in ' '.join(f).split() for x in w.split()),
                 lambda f: squeezed in ''.join(f).replace(' ', '')):
        hits = [i for i, f in enumerate(fields) if test(f)]
        if hits:
            return hits[0]
    return None


def find_anywhere(banks, country, wanted):
    """(country, index) of a station in any bank, the current one first; None if unclear. A number is a preset of
    the current bank; a full name wins over a near match in the current one ("galatz" is inside "galgalatz")."""
    if plain(wanted).isdigit():
        i = find_station(banks[country], wanted)
        return None if i is None else (country, i)
    order = [country] + [c for c in banks if c != country]
    w = plain(wanted)
    forms = {w, ' '.join(re.sub(r'\b(the|station|channel)\b', ' ', w).split())} - {''}
    for c in order:
        keys = ('name', 'short', 'say', 'dial') if c == country else ('name', 'say')
        for i, s in enumerate(banks[c]):
            if any(plain(s.get(k, '')) in forms for k in keys):
                return c, i
    for c in order:
        i = find_station(banks[c], wanted)
        if i is not None:
            return c, i
    return None


def spoken(station, wake_words=()):
    """What to say for a station, or '' for a name that would wake the assistant."""
    text = station.get('say') or station['name']
    low = plain(text).replace(' ', '')
    if any(plain(w).replace(' ', '') in low for w in ('spark', *wake_words) if plain(w)):
        return ''
    return text


# -- what the stream says is on ------------------------------------------------------------------
def clean_title(raw, station=None):
    """A stream's StreamTitle as a line for the dial, or '' when it says nothing: blank, a bare "-" between
    songs, a number (Kan's HLS segments are "titled" so) or only the station's own name."""
    s = ''.join(' ' if unicodedata.category(c) == 'Cc' else c for c in str(raw or ''))
    s = ' '.join(s.split())
    # Hebrew sent as windows-1255 arrives read as Latin-1: letters nearly all accented ones. Read it again.
    letters = [c for c in s if c.isalpha()]
    if len(letters) > 2 and sum('\u00e0' <= c <= '\u00fa' for c in letters) > 0.8 * len(letters):
        try:
            again = s.encode('latin-1').decode('cp1255')
            if any('\u05d0' <= c <= '\u05ea' for c in again):
                s = again
        except UnicodeError:
            pass
    s = re.sub(r'^[\s\-\u2013|]+|[\s\-\u2013|]+$', '', s)          # "Artist - " with the song missing
    if not any(c.isalnum() for c in s) or re.fullmatch(r'\d{6,}', s):
        return ''
    if station and plain(s) and plain(s) in (plain(station['name']), plain(station['name'] + ' online')):
        return ''
    return s[:200]


# -- the set: where the controls are -------------------------------------------------------------
WIDTH, HEIGHT = 1000, 556           # the drawing's own units; radioview.py draws to the same boxes
KNOB_L, KNOB_R = (122, 214), (878, 214)
PRESET_BOXES = [(197 + i * 130.5, 408, 122, 116) for i in range(PRESETS)]
CONTROLS = {
    'voldown': (28, 112, 94, 232), 'volup': (122, 112, 94, 232),
    'prev': (784, 112, 94, 232), 'next': (878, 112, 94, 232),
    'play': (30, 408, 155, 116),
    'close': (880, 14, 98, 60),
    **{f'country:{c}': (24 + i * 75, 14, 66, 64) for i, c in enumerate(COUNTRIES)},     # the flags
    **{f'preset:{i}': b for i, b in enumerate(PRESET_BOXES)},
}
REPEATING = ('voldown', 'volup')    # holding the finger there keeps going


def build_controls():
    return [Key(name, name, name, 'named', name=name, repeat=name in REPEATING,
                x=x / WIDTH, y=y / HEIGHT, w=w / WIDTH, h=h / HEIGHT) for name, (x, y, w, h) in CONTROLS.items()]


def engine(dwell=0.8):
    return Engine(keys=build_controls(), aspect=WIDTH / HEIGHT, dwell=dwell)


def geometry(place, area, width):
    """(x, y, w, h) of the set on a screen whose free area is `area`."""
    ax, ay, aw, ah = area
    margin = 16
    w = min(width, aw - 2 * margin, (ah - 2 * margin) * WIDTH / HEIGHT)
    h = w * HEIGHT / WIDTH
    x = ax + (margin if place.endswith('left') else aw - margin - w if place.endswith('right') else (aw - w) / 2)
    y = ay + (margin if place.startswith('top') else ah - margin - h if place.startswith('bottom') else (ah - h) / 2)
    return round(x), round(y), round(w), round(h)


def normal_place(place):
    p = str(place or '').lower().replace('_', '-').replace(' ', '-').replace('centre', 'middle').replace('center', 'middle')
    p = '-'.join(sorted(p.split('-'), key=lambda w: w in ('left', 'right')))       # "left-top" -> "top-left"
    return p if p in PLACES else None


# -- what it is doing ----------------------------------------------------------------------------
class Radio:
    """Country, station, playing or not, volume and place. `player` has play(url), stop(), volume(0..100) and
    `title`, what the stream says is on;
    `announce(text)` speaks a station's name."""

    def __init__(self, player, announce=lambda text: None, config=CONFIG, state=STATE):
        self.player, self.announce = player, announce
        self.config_path, self.state_path = config, state
        self.closed = False
        self.playing = False
        self.index = 0
        self.stations = []
        saved = load_state(state)
        self.volume = max(0, min(100, int(saved.get('volume', 60))))
        self.place = normal_place(saved.get('place')) or DEFAULT_PLACE
        self.current = str(saved.get('station', ''))
        self.country = saved.get('country') if saved.get('country') in COUNTRIES else 'sweden'
        last = saved.get('last')                                    # the station each other bank was left on
        self.last = {c: str(n) for c, n in last.items() if c in COUNTRIES} if isinstance(last, dict) else {}
        self.reload()
        self.player.volume(self.volume)

    def reload(self):
        """Read the station list again (it may have been edited), staying on the same station by name."""
        self.cfg = load_config(self.config_path)
        self.stations = stations_from(self.cfg, self.country)
        names = [s['name'] for s in self.stations]
        self.index = names.index(self.current) if self.current in names else min(self.index, len(names) - 1)
        self.current = names[self.index]

    @property
    def station(self):
        return self.stations[self.index]

    def remember(self):
        save_state({'station': self.current, 'volume': self.volume, 'place': self.place, 'country': self.country,
                    'last': {**self.last, self.country: self.current}}, self.state_path)

    def play(self):
        self.playing = True
        self.player.play(self.station['url'])

    def stop(self):
        self.playing = False
        self.player.stop()

    def tune(self, index):
        """Switch to a station (and play it), saying its name if it is a different one."""
        index %= len(self.stations)
        changed = index != self.index
        self.index, self.current = index, self.stations[index]['name']
        if changed or not self.playing:
            self.play()
        if changed:
            text = spoken(self.station, self.cfg.get('wake_words') or ())
            if text:
                self.announce(text)
        self.remember()

    def banks(self):
        return {c: stations_from(self.cfg, c) for c in COUNTRIES}

    def switch(self, country, index=None):
        """Put another bank on the presets, on the station it was left on (or `index`). Music that was on goes on
        with the new station; a stopped radio stays stopped."""
        if country == self.country:
            if index is not None:
                self.tune(index)
            return
        self.last[self.country] = self.current
        self.country = country
        self.stations = stations_from(self.cfg, country)
        names = [s['name'] for s in self.stations]
        left = self.last.get(country)
        self.index = index if index is not None else names.index(left) if left in names else 0
        self.current = names[self.index]
        if self.playing or index is not None:
            self.play()
            text = spoken(self.station, self.cfg.get('wake_words') or ())
            if text:
                self.announce(text)
        self.remember()

    def set_volume(self, value):
        self.volume = max(0, min(100, int(value)))
        self.player.volume(self.volume)
        self.remember()

    def set_place(self, place):
        self.place = normal_place(place) or self.place
        self.remember()

    @property
    def song(self):
        """What the station says is on, or ''."""
        return clean_title(getattr(self.player, 'title', ''), self.station) if self.playing else ''

    def describe(self):
        s = self.station
        doing = 'playing' if self.playing else 'stopped on'
        return f"{doing} {s['name']} ({BANKS[self.country][0]} presets), volume {self.volume}, on screen at the {self.place}"

    def listing(self):
        lines = [f'{BANKS[self.country][0]} presets:']
        lines += [f"{i + 1}. {s['name']}" + (f" ({s['kind']})" if s.get('kind') else '')
                  for i, s in enumerate(self.stations)]
        lines += [f"{BANKS[c][0]}: " + ', '.join(s['name'] for s in bank)
                  for c, bank in self.banks().items() if c != self.country]
        return '\n'.join(lines)

    def command(self, action, what='', place=None):
        """-> (ok, one line for the assistant)."""
        self.reload()
        if place:
            if not normal_place(place):
                return False, 'the radio can go: ' + ', '.join(PLACES)
            self.set_place(place)
        if action == 'close':
            self.stop()
            self.closed = True
            return True, 'radio closed: music stopped and camera released'
        if action == 'stop':
            self.stop()
        elif action == 'toggle':
            self.stop() if self.playing else self.play()
        elif action in ('open', 'play', 'station'):
            if what and normal_country(what):
                self.switch(normal_country(what))
                if not self.playing:
                    self.play()
                    self.remember()
            elif what:
                found = find_anywhere(self.banks(), self.country, what)
                if found is None:
                    return False, f'no station like {what!r}. Stations:\n{self.listing()}'
                if found[0] == self.country:
                    self.tune(found[1])
                else:
                    self.switch(*found)
            elif action == 'station':
                return False, 'which station?\n' + self.listing()
            elif not self.playing:
                self.play()
        elif action in ('next', 'prev'):
            self.tune(self.index + (1 if action == 'next' else -1))
        elif action == 'country':
            if what.strip().lower() in ('', 'next', 'toggle'):
                country = COUNTRIES[(COUNTRIES.index(self.country) + 1) % len(COUNTRIES)]
            else:
                country = normal_country(what)
            if not country:
                return False, 'the radio has: sweden, uk, israel (or next)'
            self.switch(country)
        elif action == 'volume':
            step = {'up': self.volume + 10, 'louder': self.volume + 10,
                    'down': self.volume - 10, 'quieter': self.volume - 10}.get(what.lower())
            if step is None:
                try:
                    step = int(what.rstrip('%'))
                except ValueError:
                    return False, 'volume takes up, down or a number from 0 to 100'
            self.set_volume(step)
        elif action == 'place':
            if not place and not normal_place(what):
                return False, 'the radio can go: ' + ', '.join(PLACES)
            self.set_place(place or what)
        elif action == 'list':
            return True, self.listing()
        elif action != 'status':
            return False, f'unknown radio command {action!r}'
        if action == 'status' and self.song:
            return True, f'{self.describe()}, now on air: "{self.song}"'
        return True, self.describe()

    def press(self, control):
        """What a fingertip (or a mouse click) on a control does."""
        if control == 'close':
            self.command('close')
        elif control.startswith('country:'):
            self.command('country', control.split(':')[1])
        elif control == 'play':
            self.command('toggle')
        elif control in ('next', 'prev'):
            self.command(control)
        elif control in ('volup', 'voldown'):
            self.command('volume', 'up' if control == 'volup' else 'down')
        elif control.startswith('preset:'):
            self.reload()
            i = int(control.split(':')[1])
            if i < len(self.stations):
                self.tune(i)


# -- the command line ----------------------------------------------------------------------------
def request(msg, path=SOCKET, timeout=5):
    """Send one message to the running radio; its reply, or None when there is none running."""
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(timeout)
    try:
        s.connect(path)
        s.sendall((json.dumps(msg) + '\n').encode())
        return json.loads(s.makefile('r').readline())
    except (OSError, ValueError):
        return None
    finally:
        s.close()


def spawn():
    """Start the radio process, detached from whoever asked (it outlives the assistant's session)."""
    env = {k: os.environ[k] for k in ('DISPLAY', 'XAUTHORITY', 'WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR',
                                      'XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'XDG_DATA_HOME',
                                      'SPARKY_RADIO_SIM', 'SPARKY_RADIO_SILENT') if os.environ.get(k)}
    args = ['/usr/bin/python3', '-m', 'sparky.radioapp']
    if shutil.which('systemd-run'):
        got = subprocess.run(['systemd-run', '--user', '--collect', '--quiet', f'--unit={UNIT}',
                              f'--working-directory={ROOT}', *[f'--setenv={k}={v}' for k, v in env.items()], *args],
                             capture_output=True, text=True, timeout=10)
        if got.returncode == 0:
            return
    with open(os.path.join(RUNTIME, 'sparky-radio.log'), 'ab') as log:      # no user systemd: detach by hand
        subprocess.Popen(args, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)


def stop_old_unit():
    if shutil.which('systemctl'):
        try:
            return subprocess.run(['systemctl', '--user', 'stop', OLD_UNIT], capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            pass
    return False


def client(action='open', what='', place=None):
    """`sparky radio ...`: returns (exit code, text). Starts the radio only for commands that need it on screen."""
    if action not in ACTIONS:       # "sparky radio rock" means: play rock
        action, what = 'play', f'{action} {what}'.strip()
    if place and not normal_place(place):
        return 1, 'the radio can go: ' + ', '.join(PLACES)
    msg = {'cmd': action, 'what': what, 'place': place}
    reply = request(msg)
    if reply is None:
        if action in ('stop', 'close', 'status', 'list'):
            if action in ('stop', 'close'):
                stop_old_unit()
                return 0, 'the radio is not on'
            radio = Radio(_Mute())
            return 0, radio.listing() if action == 'list' else \
                f"the radio is off (last station {radio.station['name']}, {BANKS[radio.country][0]} presets)"
        spawn()
        give_up = time.monotonic() + 10
        while reply is None and time.monotonic() < give_up:
            time.sleep(0.1)
            reply = request(msg)
        if reply is None:
            return 1, f'the radio did not start (journalctl --user -u {UNIT})'
        if action == 'country' and reply.get('ok'):     # asked for by voice with the radio off: they want to hear it
            reply = request({'cmd': 'play', 'what': '', 'place': None}) or reply
    return (0 if reply.get('ok') else 1), reply.get('text', '')


class _Mute:
    def play(self, url):
        pass

    def stop(self):
        pass

    def volume(self, value):
        pass
