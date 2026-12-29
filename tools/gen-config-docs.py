#!/usr/bin/env python3
"""Generate config.example.toml and docs/configuration.md from DEFAULTS in sparky/daemon.py.

The defaults and their comments live in the code; this keeps the documentation from drifting.
Run from the repository root:  python3 tools/gen-config-docs.py
"""
import ast
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'sparky', 'daemon.py')
source = open(SRC).read()
lines = source.splitlines()
tree = ast.parse(source)

defaults = None
for node in tree.body:
    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'DEFAULTS' for t in node.targets):
        defaults = node.value
assert defaults, 'DEFAULTS not found'
restart = set()
for node in tree.body:
    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'RESTART_KEYS' for t in node.targets):
        restart = set(ast.literal_eval(node.value))


def comment_above(lineno):
    out, i = [], lineno - 2
    while i >= 0 and lines[i].strip().startswith('#'):
        out.append(lines[i].strip().lstrip('#').strip())
        i -= 1
    return ' '.join(reversed(out))


def comment_trailing(lineno):
    m = re.search(r"#\s*(.*)$", lines[lineno - 1].split(',', 1)[-1]) if '#' in lines[lineno - 1] else None
    return m.group(1).strip() if m else ''


def toml(v):
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, str):
        return '"' + v.replace('\\', '\\\\').replace('"', '\\"') + '"'
    if isinstance(v, dict):
        return '{ ' + ', '.join(f'{k} = {toml(x)}' for k, x in v.items()) + ' }'
    if isinstance(v, list):
        return '[' + ', '.join(toml(x) for x in v) + ']'
    return repr(v)


rows = []
for k, v in zip(defaults.keys, defaults.values):
    key = k.value
    if key.startswith('_'):
        continue
    note = ' '.join(x for x in (comment_above(k.lineno), comment_trailing(k.lineno)) if x)
    rows.append((key, ast.literal_eval(v), note))

# ---- config.example.toml: every setting, commented out at its default
out = ['# Sparky settings: copy to ~/.config/sparky/config.toml and uncomment what you want to change.',
       '# Generated from the defaults in sparky/daemon.py by tools/gen-config-docs.py.',
       '# Most settings take effect after `systemctl --user restart sparky`; a few can be changed live',
       '# with `sparky set KEY VALUE` (which also saves them here). Lists are edited in this file.', '']
for key, value, note in rows:
    if note:
        out += [f'# {chunk}' for chunk in re.findall(r'.{1,96}(?:\s|$)', note)]
    out.append(f'# {key} = {toml(value)}' + ('   # restart to apply' if key in restart else ''))
    out.append('')
open(os.path.join(ROOT, 'config.example.toml'), 'w').write('\n'.join(out).rstrip() + '\n')

# ---- docs/configuration.md
md = ['# Configuration', '',
      'Settings live in `~/.config/sparky/config.toml` (see [`config.example.toml`](../config.example.toml) for a',
      'commented template). Only the keys you set are used; everything else keeps its default.', '',
      '- `sparky set KEY VALUE` changes a setting and saves it. Settings marked **restart** apply after',
      '  `systemctl --user restart sparky`; the rest apply at once.',
      '- Extra instructions for the assistant (your own tools, notes, name, preferences) go in',
      '  `~/.config/sparky/persona.local.md`; they are appended to the built-in instructions at the start of every',
      '  new session. See [`docs/personalising.md`](personalising.md).', '',
      '| Setting | Default | Restart | What it does |', '|---|---|---|---|']
for key, value, note in rows:
    md.append(f"| `{key}` | `{toml(value)}` | {'yes' if key in restart else ''} | {note.replace('|', '/')} |")
open(os.path.join(ROOT, 'docs', 'configuration.md'), 'w').write('\n'.join(md) + '\n')
print(f'{len(rows)} settings written')
