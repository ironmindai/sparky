#!/usr/bin/env python3
"""Generate Sparky's optional sound effects with ElevenLabs sound generation.

Sparky works with simple built-in tones; this is for making it sound like the film computer of your choice.
You need an ElevenLabs account and API key (generating costs credits; check their terms for what you may do
with the results). Needs `ffmpeg`.

    ELEVENLABS_API_KEY=... python3 tools/make-sounds.py                 # everything in sparky/sounds/prompts.json
    ELEVENLABS_API_KEY=... python3 tools/make-sounds.py wake-crystal    # just one

Writes ~/.local/share/sparky/sounds/NAME.raw (22,050 Hz, mono, signed 16-bit), trimmed and levelled. Then select them:

    sparky set wake_sound wake-crystal
    sparky set working_sound think-softkeys
    sparky set dormant_sound console
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOUNDS = os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'sparky', 'sounds')
RMS = {'think': 600, 'wake': None, 'dormant': None}      # working sounds are kept quiet


def generate(name, spec, key):
    body = {'text': spec['text'], 'duration_seconds': spec['seconds'], 'prompt_influence': 0.6}
    if spec.get('loop'):
        body['loop'] = True
    req = urllib.request.Request('https://api.elevenlabs.io/v1/sound-generation', data=json.dumps(body).encode(),
                                 headers={'xi-api-key': key, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as r:
        audio = r.read()
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, 'in.mp3')
        open(src, 'wb').write(audio)
        raw = os.path.join(tmp, 'out.raw')
        flt = 'silenceremove=start_periods=1:start_threshold=-50dB'
        if not spec.get('loop'):
            flt += ',areverse,silenceremove=start_periods=1:start_threshold=-50dB,areverse'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-af', flt, '-ar', '22050', '-ac', '1',
                        '-f', 's16le', raw], check=True)
        pcm = open(raw, 'rb').read()
    try:
        import numpy as np
        x = np.frombuffer(pcm, dtype='<i2').astype(np.float32)
        target = RMS.get(spec['type'])
        gain = (target / max(1.0, float(np.sqrt((x ** 2).mean())))) if target else 28000 / max(1.0, float(abs(x).max()))
        pcm = np.clip(x * min(gain, 8.0), -32767, 32767).astype('<i2').tobytes()
    except ImportError:
        pass        # without numpy the level is left as generated
    os.makedirs(SOUNDS, exist_ok=True)
    open(os.path.join(SOUNDS, name + '.raw'), 'wb').write(pcm)
    print(f'{name}: {len(pcm) / 2 / 22050:.1f} s')


def main():
    key = os.environ.get('ELEVENLABS_API_KEY')
    if not key:
        sys.exit('set ELEVENLABS_API_KEY')
    if not shutil.which('ffmpeg'):
        sys.exit('ffmpeg is required (sudo apt-get install ffmpeg)')
    prompts = {k: v for k, v in json.load(open(os.path.join(ROOT, 'sparky', 'sounds', 'prompts.json'))).items() if not k.startswith('_')}
    wanted = sys.argv[1:] or list(prompts)
    for name in wanted:
        if name not in prompts:
            sys.exit(f'no prompt called {name!r}; see sparky/sounds/prompts.json')
        generate(name, prompts[name], key)


if __name__ == '__main__':
    main()
