"""Past conversations: a small, searchable archive of every Sparky session.

Sessions are never resumed, but they can be looked up by date or by what was
said. The source is the transcript Claude Code keeps for each session; those
are bulky and are cleaned up after a few weeks, so `sync()` distils each one
into a compact JSON file that Sparky owns:

    ~/.local/share/sparky/history/2026-12-25_0825_28611067.json
    ~/.local/share/sparky/history/index.jsonl      one line per session

Standard library only: the `sparky` command imports this with the system Python.
"""
import datetime
import glob
import json
import os
import re

DATA = os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'sparky')
ARCHIVE = os.path.join(DATA, 'history')
WORKSPACE = os.path.join(DATA, 'workspace')
_STOP = set('a an and are at be by can could do for from get have how i in is it me my of on or please so that '
            'the this to up was we what when where which who will with would you your'.split())


def transcripts_dir(workspace=WORKSPACE):
    """Where Claude Code keeps the transcripts of sessions run in `workspace`."""
    return os.path.join(os.path.expanduser('~/.claude/projects'), re.sub(r'[^A-Za-z0-9]', '-', workspace))


def _local(stamp):
    """'2026-12-25T07:25:41.522Z' -> local datetime."""
    try:
        return datetime.datetime.fromisoformat(stamp.replace('Z', '+00:00')).astimezone()
    except (ValueError, AttributeError):
        return None


def _did(block):
    """One short line for a tool call: what was done, not what came back."""
    name, args = block.get('name', '?'), block.get('input') or {}
    if name == 'Bash':
        return 'ran: ' + ' '.join(str(args.get('command', '')).split())[:240]
    if name == 'Skill':
        return 'used skill ' + str(args.get('skill', ''))
    for key in ('file_path', 'url', 'query', 'pattern', 'prompt'):
        if key in args:
            return f'{name}: ' + ' '.join(str(args[key]).split())[:160]
    return name


def distil(path):
    """Read one Claude Code transcript; return the session as plain turns, or None."""
    turns, session = [], None
    try:
        lines = open(path, encoding='utf-8', errors='replace')
    except OSError:
        return None
    with lines:
        for line in lines:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            kind, content = d.get('type'), (d.get('message') or {}).get('content')
            session = session or d.get('sessionId')
            when = _local(d.get('timestamp'))
            if kind == 'user' and isinstance(content, str) and not d.get('isMeta') and content.strip():
                turns.append({'at': when.isoformat(timespec='seconds') if when else None,
                              'you': content.strip(), 'sparky': '', 'did': []})
            elif kind == 'assistant' and isinstance(content, list) and turns:
                turn = turns[-1]
                for block in content:
                    if block.get('type') == 'text' and block.get('text', '').strip():
                        turn['sparky'] = (turn['sparky'] + ' ' + block['text'].strip()).strip()
                    elif block.get('type') == 'tool_use':
                        turn['did'].append(_did(block))
                if when:
                    turn['until'] = when.isoformat(timespec='seconds')
    if not turns:
        return None
    started = turns[0]['at']
    ended = turns[-1].get('until') or turns[-1]['at']
    for turn in turns:
        turn.pop('until', None)
    return {'id': session or os.path.basename(path).split('.')[0], 'started': started, 'ended': ended,
            'turns': turns}


def _topics(session, limit=12):
    """The words that say what a session was about: frequent, not filler."""
    counts = {}
    for turn in session['turns']:
        for word in re.findall(r"[a-z][a-z0-9'-]{2,}", (turn['you'] + ' ' + turn['sparky']).lower()):
            if word not in _STOP:
                counts[word] = counts.get(word, 0) + 1
    return [w for w, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]]


def sync(workspace=WORKSPACE, archive=ARCHIVE):
    """Bring the archive up to date with the transcripts. Returns how many were (re)written."""
    os.makedirs(archive, exist_ok=True)
    known = {}
    for path in glob.glob(os.path.join(archive, '*.json')):
        try:
            with open(path, encoding='utf-8') as f:
                s = json.load(f)
            known[s['id']] = (path, s.get('source_mtime', 0))
        except (OSError, ValueError, KeyError):
            continue
    written = 0
    for path in glob.glob(os.path.join(transcripts_dir(workspace), '*.jsonl')):
        sid, mtime = os.path.basename(path)[:-len('.jsonl')], os.path.getmtime(path)
        if sid in known and known[sid][1] >= mtime:
            continue
        session = distil(path)
        if not session:
            continue
        session.update(source=path, source_mtime=mtime, topics=_topics(session))
        stamp = (session['started'] or '')[:16].replace('T', '_').replace(':', '')
        target = os.path.join(archive, f'{stamp}_{session["id"][:8]}.json')
        if sid in known and known[sid][0] != target:
            os.remove(known[sid][0])
        tmp = target + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(session, f, ensure_ascii=False, indent=1)
        os.replace(tmp, target)
        written += 1
    if written or not os.path.exists(os.path.join(archive, 'index.jsonl')):
        tmp = os.path.join(archive, 'index.jsonl.tmp')
        with open(tmp, 'w', encoding='utf-8') as f:
            for s in sessions(archive):
                f.write(json.dumps({'id': s['id'][:8], 'started': s['started'], 'ended': s['ended'],
                                    'turns': len(s['turns']), 'first': s['turns'][0]['you'][:120],
                                    'topics': s.get('topics', [])}, ensure_ascii=False) + '\n')
        os.replace(tmp, os.path.join(archive, 'index.jsonl'))
    return written


def sessions(archive=ARCHIVE):
    """Every archived session, oldest first."""
    out = []
    for path in sorted(glob.glob(os.path.join(archive, '*.json'))):
        try:
            with open(path, encoding='utf-8') as f:
                s = json.load(f)
            s['file'] = path
            out.append(s)
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda s: s.get('started') or '')


def parse_day(text, today=None):
    """'today', 'yesterday', '3 days ago', 'monday', '2026-12-24' -> date."""
    today = today or datetime.date.today()
    t = text.strip().lower()
    if t == 'today':
        return today
    if t == 'yesterday':
        return today - datetime.timedelta(days=1)
    m = re.fullmatch(r'(\d+)\s*days?\s*ago', t)
    if m:
        return today - datetime.timedelta(days=int(m.group(1)))
    days = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
    if t in days:   # the most recent such day, today included
        return today - datetime.timedelta(days=(today.weekday() - days.index(t)) % 7)
    return datetime.date.fromisoformat(t)


def _in_range(session, day=None, since=None):
    started = (session.get('started') or '')[:10]
    if day and started != day.isoformat():
        return False
    return not (since and started < since.isoformat())


def _clock(stamp):
    return (stamp or '?')[:16].replace('T', ' ')


def listing(day=None, since=None, last=None, archive=ARCHIVE):
    rows = [s for s in sessions(archive) if _in_range(s, day, since)]
    if last:
        rows = rows[-last:]
    return [f"{_clock(s['started'])}  {s['id'][:8]}  {len(s['turns']):2d} turns  {s['turns'][0]['you'][:90]!r}"
            for s in rows]


def search(words, day=None, since=None, limit=8, archive=ARCHIVE):
    """Turns that mention the words, best matches first, newest first among equals."""
    words = [w.lower() for w in words if w.strip()]
    hits = []
    for s in sessions(archive):
        if not _in_range(s, day, since):
            continue
        whole = ' '.join(t['you'] + ' ' + t['sparky'] + ' ' + ' '.join(t['did']) for t in s['turns']).lower()
        in_session = sum(w in whole for w in words)
        if not in_session:
            continue
        for n, turn in enumerate(s['turns'], 1):
            text = (turn['you'] + ' ' + turn['sparky'] + ' ' + ' '.join(turn['did'])).lower()
            in_turn = sum(w in text for w in words)
            if in_turn:
                hits.append(((in_turn, in_session, turn['at'] or ''), s, n, turn))
    hits.sort(key=lambda h: h[0], reverse=True)
    out = []
    for (in_turn, _, _), s, n, turn in hits[:limit]:
        out.append(f"{_clock(turn['at'])}  session {s['id'][:8]} turn {n} of {len(s['turns'])}"
                   f"  ({in_turn}/{len(words)} words)\n   you: {turn['you'][:300]}\n   sparky: {turn['sparky'][:400]}")
    return out


def find(prefix, archive=ARCHIVE):
    matches = [s for s in sessions(archive) if s['id'].startswith(prefix)]
    return matches[0] if len(matches) == 1 else None


def show(session, actions=True):
    lines = [f"session {session['id']}  {_clock(session['started'])} to {_clock(session['ended'])[11:]}"
             f"  ({len(session['turns'])} turns)"]
    if session.get('source') and os.path.exists(session['source']):
        lines.append(f"raw transcript with tool output: {session['source']}")
    for n, turn in enumerate(session['turns'], 1):
        lines.append(f"\n[{n}] {_clock(turn['at'])[11:]}  you: {turn['you']}")
        if actions:
            lines += [f'      - {d}' for d in turn['did']]
        lines.append(f"    sparky: {turn['sparky'] or '(no spoken reply)'}")
    return '\n'.join(lines)
