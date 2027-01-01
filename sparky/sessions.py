"""The sessions viewer: what it shows and what its commands do, with no window or camera in it.

    sparky sessions [open [N|ID]|show N|ID|search WORDS|date DAY|clear|back|scroll up|down|top|bottom|
                     hands on|off|status|close]

The viewer is sparky/sessionsapp.py, a small process of its own (the transient user unit `sparky-sessions`)
that draws the list and the conversations (sparky/sessionsview.py) and follows a hand with the radio's tracker
(sparky/radiotrack.py). This module is the list, the filters, the state behind the commands and the command line
that talks to the process over $XDG_RUNTIME_DIR/sparky-sessions.sock, one JSON object per line.

Past conversations are only read. Nothing here writes to the archive or to Claude Code's transcripts: a session
newer than its archived copy is distilled in memory.

Standard library only: the `sparky` command imports this with the system Python.
"""
import datetime
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import time

from sparky import history

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.environ.get('XDG_RUNTIME_DIR') or '/tmp'
SOCKET = os.path.join(RUNTIME, 'sparky-sessions.sock')
DAEMON_SOCKET = os.path.join(RUNTIME, 'sparky.sock')
UNIT = 'sparky-sessions'
ACTIONS = ('open', 'show', 'search', 'date', 'clear', 'back', 'scroll', 'hands', 'status', 'close')
OPENS = ('open', 'show', 'search', 'date')     # these put the viewer on screen when it is not there
ROWS = 5                    # sessions on the list at a time
MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october',
          'november', 'december')
WEEKDAYS = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')
_ORDINALS = {w: i + 1 for i, w in enumerate(
    ('first', 'second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth', 'ninth', 'tenth'))}
_NUMBERS = {w: i + 1 for i, w in enumerate(
    ('one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve'))}


# -- reading the sessions ------------------------------------------------------------------------
def load(workspace=history.WORKSPACE, archive=history.ARCHIVE, cache=None):
    """Every session, newest first, without writing anything. `cache` (path -> (mtime, session)) keeps
    transcripts already distilled from being read again."""
    found = {s['id']: s for s in history.sessions(archive) if s.get('turns') and s.get('id')}
    cache = {} if cache is None else cache
    for path in glob.glob(os.path.join(history.transcripts_dir(workspace), '*.jsonl')):
        sid = os.path.basename(path)[:-len('.jsonl')]
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if sid in found and found[sid].get('source_mtime', 0) >= mtime:
            continue
        if cache.get(path, (None,))[0] != mtime:
            cache[path] = (mtime, history.distil(path))
        if cache[path][1]:
            found[sid] = cache[path][1]
    return sorted(found.values(), key=lambda s: s.get('started') or '', reverse=True)


def asked(turn):
    """What the person said in a turn, without the service's wrapping; '' for the service's own messages."""
    text = ' '.join(str(turn.get('you', '')).split())
    if text.startswith('[email request]'):
        text = text[len('[email request]'):]
        return 'Email: ' + text.split('Their message:', 1)[-1].strip()      # without the service's preamble
    if text.startswith(('[', '<', '/')):        # reports, command echoes
        return ''
    return text


def title(session):
    """The first request that says something: a lone "that's it" or "thank you" does not name a session."""
    said = [a for a in (asked(t) for t in session['turns']) if a]
    text = next((a for a in said if len(a.split()) >= 4), said[0] if said else '')
    text = re.sub(r'^(?:(?:hey|ok|okay|so|um|uh|and)[,.]?\s+)+', '', text, flags=re.I)
    return (text[:1].upper() + text[1:])[:200] or '(no spoken request)'


def started(session):
    try:
        return datetime.datetime.fromisoformat(session.get('started') or '')
    except ValueError:
        return None


def day_name(when, today=None):
    if not when:
        return '?'
    today = today or datetime.date.today()
    ago = (today - when.date()).days
    if ago == 0:
        return 'Today'
    if ago == 1:
        return 'Yesterday'
    text = f'{when:%a} {when.day} {when:%b}'
    return text if when.year == today.year or 0 < ago < 100 else f'{text} {when.year}'


def length(session):
    turns = len(session['turns'])
    text = f"{turns} turn{'s' if turns != 1 else ''}"
    try:
        seconds = (datetime.datetime.fromisoformat(session['ended']) - started(session)).total_seconds()
    except (TypeError, ValueError, KeyError):
        return text
    if seconds < 90:
        return text + ' · 1 min'
    minutes = round(seconds / 60)
    return text + (f' · {minutes} min' if minutes < 120 else f' · {round(minutes / 60)} h')


def parse_date(text, today=None):
    """'today', 'yesterday', 'last monday', 'December 30th', '30 Dec 2026', '2026-12-30' -> date.
    A day named without a year is the latest one that has been."""
    today = today or datetime.date.today()
    t = ' '.join(text.lower().replace(',', ' ').split())
    t = re.sub(r'^(?:from |on |the )+', '', t)
    m = re.fullmatch(r'last (\w+)', t)
    if m and m.group(1) in WEEKDAYS:
        day = history.parse_day(m.group(1), today)
        return day - datetime.timedelta(days=7) if day == today else day
    t = re.sub(r'(\d)(?:st|nd|rd|th)\b', r'\1', t)
    t = re.sub(r'\b(?:the|of)\b', ' ', t)
    words = t.split()
    months = {**{name: i + 1 for i, name in enumerate(MONTHS)}, **{name[:3]: i + 1 for i, name in enumerate(MONTHS)}}
    month = next((months[w] for w in words if w in months), None)
    if month:
        numbers = [int(w) for w in words if w.isdigit()]
        day = next((n for n in numbers if n <= 31), None)
        year = next((n for n in numbers if n > 1900), None)
        if day is None:
            raise ValueError(text)
        if year:
            return datetime.date(year, month, day)
        found = datetime.date(today.year, month, day)
        return found if found <= today else datetime.date(today.year - 1, month, day)
    return history.parse_day(t, today)


def words_of(text):
    """The words to look for: those of the request that are not filler (all of them if that leaves none)."""
    words = re.findall(r'[\w\'-]+', str(text).lower())
    return [w for w in words if w not in history._STOP and w != 'about'] or words


def _everything(session):
    return ' '.join(f"{t.get('you', '')} {t.get('sparky', '')} {' '.join(t.get('did') or [])}"
                    for t in session['turns']).lower()


def position(text):
    """'3', 'number three', 'the third one', 'session 3' -> 3; None for anything else (an id)."""
    w = re.sub(r'\b(the|number|session|row|one$)\b|#', ' ', str(text).lower()).split()
    if not w and str(text).strip().lower().endswith('one'):
        return 1
    if len(w) != 1:
        return None
    w = w[0]
    if w in _NUMBERS:
        return _NUMBERS[w]
    if w in _ORDINALS:
        return _ORDINALS[w]
    m = re.fullmatch(r'(\d{1,4})(?:st|nd|rd|th)?', w)          # longer than that is an id made of digits
    return int(m.group(1)) if m else None


# -- what is on screen ---------------------------------------------------------------------------
class Viewer:
    """The list, its filters, and which conversation is open. The view sets `max_offset`, `page` and `visible`
    after laying a conversation out (they depend on how its lines wrap)."""

    def __init__(self, loader=load, today=None):
        self.loader, self.fixed_today = loader, today
        self.all = []
        self.words, self.day = [], None
        self.loose = False          # no session had all the words: showing those with any
        self.top = 0                # the first row of the list on screen
        self.session = None         # the id of the open conversation
        self.offset = 0.0           # how far down it is scrolled, in the view's units
        self.max_offset, self.page, self.visible = 0.0, 600.0, (1, 1)
        self.seek = None            # a turn the view is to scroll to when it next lays out
        self.note = ''              # a line for the screen: why something did not happen
        self.closed = False
        self.reload()

    @property
    def today(self):
        return self.fixed_today or datetime.date.today()

    def reload(self):
        self.all = self.loader()
        self._filter()

    def _filter(self):
        rows = self.all
        if self.day:
            rows = [s for s in rows if (s.get('started') or '')[:10] == self.day.isoformat()]
        self.loose = False
        if self.words:
            texts = [(s, _everything(s)) for s in rows]
            rows = [s for s, t in texts if all(w in t for w in self.words)]
            if not rows and len(self.words) > 1:
                rows = [s for s, t in texts if any(w in t for w in self.words)]
                self.loose = bool(rows)
        self.rows = rows
        self.top = max(0, min(self.top, len(rows) - ROWS))

    @property
    def view(self):
        return 'detail' if self.session else 'list'

    @property
    def current(self):
        return next((s for s in self.all if s['id'] == self.session), None)

    def number(self, session_id):
        """The session's number on the list as filtered now, or None."""
        return next((i + 1 for i, s in enumerate(self.rows) if s['id'] == session_id), None)

    def filters(self):
        parts = []
        if self.day:
            d = self.day
            exact = f'{d:%a} {d.day} {d:%B %Y}'
            ago = (self.today - d).days
            parts.append(f"{'today, ' if ago == 0 else 'yesterday, ' if ago == 1 else ''}{exact}")
        if self.words:
            parts.append(('any of ' if self.loose else '') + '“' + ' '.join(self.words) + '”')
        return ' · '.join(parts)

    # -- moving about --------------------------------------------------------------------------
    def open(self, what):
        """By number on the list, or by the start of an id."""
        what = str(what).strip()
        n = position(what)
        if n is not None:
            if not 1 <= n <= len(self.rows):
                return False, f'there is no number {n}: the list has {len(self.rows)}'
            session = self.rows[n - 1]
        else:
            prefix = re.sub(r'^(session|id)\s+', '', what.lower())
            matches = [s for s in self.all if s['id'].startswith(prefix)] if prefix else []
            if len(matches) != 1:
                return False, f'no single session starts with {what!r}; use its number on the list'
            session = matches[0]
        self.session, self.offset = session['id'], 0.0
        self.max_offset, self.visible, self.seek = 0.0, (1, 1), None
        if self.words:      # open where the words are
            self.seek = next((i for i, t in enumerate(session['turns'])
                              if any(w in _everything({'turns': [t]}) for w in self.words)), None)
        n = self.number(session['id'])
        if n and not self.top <= n - 1 < self.top + ROWS:
            self.top = max(0, min(n - 1, len(self.rows) - ROWS))
        return True, ''

    def back(self):
        if self.session:
            self.session = None
            return True, ''
        if self.words or self.day:
            self.clear()
            return True, ''
        return False, 'already on the full list'

    def clear(self):
        self.words, self.day = [], None
        self.session, self.top = None, 0
        self._filter()

    def search(self, text):
        words = words_of(text)
        if not words:
            return False, 'search for what?'
        self.words, self.session, self.top = words, None, 0
        self._filter()
        return True, ''

    def set_day(self, text):
        try:
            self.day = parse_date(text, self.today)
        except (ValueError, OverflowError):
            return False, f'not a day I know: {text!r}. Use today, yesterday, a weekday or a date'
        self.session, self.top = None, 0
        self._filter()
        return True, ''

    def scroll(self, how, amount=1.0):
        """up, down, top or bottom. A page is what is on screen less a little, so nothing is skipped."""
        if how not in ('up', 'down', 'top', 'bottom'):
            return False, 'scroll takes up, down, top or bottom'
        if self.session:
            if how in ('top', 'bottom'):
                new = 0.0 if how == 'top' else self.max_offset
            else:
                new = self.offset + (1 if how == 'down' else -1) * amount * self.page * 0.8
            new = max(0.0, min(self.max_offset, new))
            moved, self.offset = new != self.offset, new
        else:
            last = max(0, len(self.rows) - ROWS)
            if how in ('top', 'bottom'):
                new = 0 if how == 'top' else last
            else:
                new = self.top + (1 if how == 'down' else -1) * max(1, round(amount * (ROWS - 1)))
            new = max(0, min(last, new))
            moved, self.top = new != self.top, new
        return (True, '') if moved else (False, f"already at the {'top' if how in ('up', 'top') else 'bottom'}")

    # -- from the command line and the buttons ---------------------------------------------------
    def command(self, action, what=''):
        """-> (ok, text for the assistant, read after the view has laid out: see `status`)."""
        self.reload()
        what = str(what or '').strip()
        self.note = ''
        ok, why = True, ''
        if action == 'close':
            self.closed = True
            return True, 'sessions viewer closed'
        if action == 'open':
            if what:
                ok, why = self.open(what)
        elif action == 'show':
            ok, why = self.open(what) if what else (False, 'which session? give its number or id')
        elif action == 'search':
            ok, why = self.search(what)
        elif action == 'date':
            ok, why = self.set_day(what) if what else (False, 'which day?')
        elif action == 'clear':
            self.clear()
        elif action == 'back':
            ok, why = self.back()
        elif action == 'scroll':
            parts = what.lower().split() or ['down']
            try:
                amount = float(parts[1]) if len(parts) > 1 else 1.0
            except ValueError:
                amount = 1.0
            ok, why = self.scroll(parts[0], max(0.1, min(20.0, amount)))
        elif action != 'status':
            ok, why = False, f'unknown sessions command {action!r}'
        self.note = '' if ok else why
        return ok, why

    def status(self):
        """What is on screen, for the assistant to answer from."""
        lines = []
        if self.session and self.current:
            s, (a, b) = self.current, self.visible
            n, when = self.number(s['id']), started(s)
            lines.append(f"on screen: session {f'number {n}, ' if n else ''}id {s['id'][:8]}, "
                         f"{day_name(when, self.today)} {when:%H:%M}, {length(s)}; showing turns {a} to {b} of "
                         f"{len(s['turns'])}" + (f'; search words highlighted: {" ".join(self.words)}' if self.words else ''))
            for i in range(a, b + 1):
                t = s['turns'][i - 1]
                lines.append(f"[{i}] you: {' '.join(t['you'].split())[:200]}\n"
                             f"    reply: {' '.join(t['sparky'].split())[:300] or '(none)'}")
            lines.append(f"whole conversation as text: sparky history show {s['id'][:8]}")
        else:
            shown = self.rows[self.top:self.top + ROWS]
            filtered = self.filters()
            lines.append(f"on screen: the session list, {len(self.rows)} session{'s' if len(self.rows) != 1 else ''}"
                         + (f' matching {filtered}' if filtered else '')
                         + (f', showing {self.top + 1} to {self.top + len(shown)}' if shown else ''))
            for n, s in enumerate(shown, self.top + 1):
                when = started(s)
                lines.append(f"{n}. {day_name(when, self.today)} {when:%H:%M}  {length(s)}  {title(s)[:100]!r}")
        return '\n'.join(lines)


# -- the command line ----------------------------------------------------------------------------
def request(msg, path=SOCKET, timeout=10):
    """Send one message to the running viewer; its reply, or None when there is none running."""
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


def spawn(hands=True):
    """Start the viewer, detached from whoever asked (it outlives the assistant's session)."""
    env = {k: os.environ[k] for k in ('DISPLAY', 'XAUTHORITY', 'WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR',
                                      'XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'XDG_DATA_HOME',
                                      'SPARKY_SESSIONS_SIM') if os.environ.get(k)}
    args = ['/usr/bin/python3', '-m', 'sparky.sessionsapp'] + ([] if hands else ['--no-hands'])
    if shutil.which('systemd-run'):
        got = subprocess.run(['systemd-run', '--user', '--collect', '--quiet', f'--unit={UNIT}',
                              f'--working-directory={ROOT}', *[f'--setenv={k}={v}' for k, v in env.items()], *args],
                             capture_output=True, text=True, timeout=10)
        if got.returncode == 0:
            return
    with open(os.path.join(RUNTIME, 'sparky-sessions.log'), 'ab') as log:      # no user systemd: detach by hand
        subprocess.Popen(args, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)


def client(action='open', what='', hands=True):
    """`sparky sessions ...`: returns (exit code, text). Only the commands that show something start the viewer."""
    action = (action or 'open').lower()
    if action not in ACTIONS:               # "sparky sessions 3" and "sparky sessions yesterday" mean what they say
        what = f'{action} {what}'.strip()
        if position(what) is not None:
            action = 'open'
        else:
            try:
                parse_date(what)
                action = 'date'
            except (ValueError, OverflowError):
                return 1, f'unknown sessions command {what!r}: use ' + ', '.join(ACTIONS)
    msg = {'cmd': action, 'what': what, 'hands': hands}
    reply = request(msg)
    if reply is None:
        if action not in OPENS:
            return 0, 'the sessions viewer is not open'
        spawn(hands and action != 'hands')
        give_up = time.monotonic() + 10
        while reply is None and time.monotonic() < give_up:
            time.sleep(0.1)
            reply = request(msg)
        if reply is None:
            return 1, f'the sessions viewer did not start (journalctl --user -u {UNIT})'
    return (0 if reply.get('ok') else 1), reply.get('text', '')
