"""Quiet: the times when Sparky does not listen at all.

Pure functions, no I/O, so the rules can be tested: reading the schedule from the settings,
finding out whether a moment falls inside it, and parsing "2h" style durations.
"""
import re
from datetime import datetime, timedelta

DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']
_HOURS = re.compile(r'^\s*(\d{1,2})(?::(\d{2}))?\s*-\s*(\d{1,2})(?::(\d{2}))?\s*$')


def parse_hours(text):
    """'22:00-07:00, 13:00-14:30' -> [(1320, 420), (780, 870)] (minutes after midnight)."""
    spans = []
    for part in str(text or '').split(','):
        if not part.strip():
            continue
        m = _HOURS.match(part)
        if not m:
            raise ValueError(f'cannot read {part.strip()!r}: write it like 22:00-07:00')
        h1, m1, h2, m2 = int(m[1]), int(m[2] or 0), int(m[3]), int(m[4] or 0)
        if h1 > 23 or h2 > 24 or m1 > 59 or m2 > 59:
            raise ValueError(f'{part.strip()!r} is not a time of day')
        a, b = h1 * 60 + m1, (h2 * 60 + m2) % 1440
        if a == b:
            raise ValueError(f'{part.strip()!r} starts and ends at the same time')
        spans.append((a, b))
    return spans


def parse_days(text):
    """'mon-fri' or 'sat,sun' -> {0..6}; empty means every day (None)."""
    days = set()
    for part in str(text or '').lower().replace(' ', '').split(','):
        if not part:
            continue
        a, _, b = part.partition('-')
        a, b = a[:3], b[:3]
        if a not in DAYS or (b and b not in DAYS):
            raise ValueError(f'unknown day {part!r}: use mon, tue ... sun, or a range like mon-fri')
        i = DAYS.index(a)
        j = DAYS.index(b) if b else i
        while True:
            days.add(i)
            if i == j:
                break
            i = (i + 1) % 7
    return days or None


def window_end(now, spans, days=None):
    """If `now` is inside a quiet window, the moment it ends; otherwise None.

    A window belongs to the day it starts on, so '22:00-07:00' on 'fri' covers Friday night into Saturday."""
    best = None
    for back in (0, 1):
        day = (now - timedelta(days=back)).replace(hour=0, minute=0, second=0, microsecond=0)
        if days is not None and day.weekday() not in days:
            continue
        for a, b in spans:
            start = day + timedelta(minutes=a)
            end = day + timedelta(minutes=b if b > a else b + 1440)
            if start <= now < end and (best is None or end > best):
                best = end
    return best


def parse_duration(text):
    """'90', '90m', '2h', '1h30m', '1.5h' -> seconds (a bare number is minutes)."""
    s = str(text).strip().lower().replace(' ', '')
    if re.fullmatch(r'\d+(\.\d+)?', s):
        s += 'm'
    parts = re.findall(r'(\d+(?:\.\d+)?)([hm])', s)
    if not parts or ''.join(a + u for a, u in parts) != s:
        raise ValueError(f'cannot read {text!r} as a time: try 30m, 2h or 1h30m')
    return int(sum(float(a) * (3600 if u == 'h' else 60) for a, u in parts))


def clock(moment):
    """A moment as 'HH:MM' for the menu, with the weekday if it is not today or tomorrow morning."""
    if isinstance(moment, (int, float)):
        moment = datetime.fromtimestamp(moment)
    return moment.strftime('%H:%M')
