# Development

## Layout

| Path | What |
|---|---|
| `sparky/` | The assistant: `daemon.py` (rules, socket), `ears.py`, `voice.py`, `brain.py`, `history.py`, `wake*.py` and `train_session.py` (detectors and training), `persona.md`, `systemd/` templates, `aec.conf` |
| `desk/`, `bin/desk`, `extension/desk@iron-mind.ai/`, `skill/desk/` | The desktop-control toolkit |
| `extension/sparky@iron-mind.ai/` | The shell extension: `extension.js`, `face.js` (Cairo orb), `face-gpu.js` (shader orb) |
| `sparky/kbd.py`, `kbdlayout.py`, `desk/inject.py`, `extension/…/keyboard.js` | The virtual keyboard (see [architecture](architecture.md#the-virtual-keyboard)); runs in `.venv-kbd` |
| `sparky/mouse.py`, `mouseapp.py`, `mousetrack.py` | The hand mouse (`sparky mouse`): gestures (tested in `tests/test_mouse.py`), what they mean per application (`mouseprofiles.py`), the process that drives the desktop, the camera reader. `SPARKY_MOUSE_SIM=1` takes made-up hands from its socket, `SPARKY_MOUSE_DRY=1` only logs what it would do |
| `sparky/radio.py`, `radioapp.py`, `radioview.py`, `radiotrack.py` | The radio (see [architecture](architecture.md#the-radio)) |
| `sparky/sessions.py`, `sessionsapp.py`, `sessionsview.py`, `assets/fonts/` | The sessions viewer and its fonts (SIL OFL, licences beside them); look in [brandbook.md](brandbook.md) and [radio-brandbook.md](radio-brandbook.md) |
| `sparky/mail.py` | Requests by email and `sparky mail` (see [architecture](architecture.md#requests-by-email)) |
| `bin/sparky` | The command-line client (system Python, no dependencies) |
| `tools/` | `face-lab.js` (orb test window), `face-bench*.js` (frame cost), `render-images.js` (README images), `gen-config-docs.py`, `make-sounds.py`, `radio-render.py` and `sessions-render.py` (those windows as PNGs) |
| `tests/` | Unit tests that need no audio hardware or desktop |
| `docs/` | These documents. `docs/configuration.md` and `config.example.toml` are generated |

## Running things

```sh
python3 -m unittest discover -s tests          # unit tests
python3 tools/gen-config-docs.py                # after changing DEFAULTS in sparky/daemon.py
gjs -m tools/face-lab.js speaking               # the orb in a window (keys 1-7 change state, p pulses)
gjs -m tools/kbd-lab.js [--sim]                 # the keyboard in a window; start `.venv-kbd/bin/python -m sparky.kbd [--sim] --no-type` first
python3 tools/kbd-scenario.py > k.jsonl && gjs -m tools/kbd-render.js k.jsonl out/   # a scripted session as PNGs
gjs -m tools/face-bench.js                      # real painted cost per frame
gjs -m tools/render-images.js docs/images        # re-render the orb images used in the README
journalctl --user -u sparky -f                  # the daemon
sparky hear "Sparky what time is it"            # inject speech without a microphone
```

Syntax checks that CI also runs: `python3 -m compileall -q sparky desk bin tools`,
`node --check extension/*/*.js`, `bash -n install.sh`.

## Loading an extension without logging out

Wayland cannot restart the shell, and the shell caches extension code per URI. For development you can load a copy
from a new directory (the directory name must equal the extension's uuid):

1. Copy the extension to `/tmp/ext-N/sparky@iron-mind.ai/` (a new N each time).
2. Enable unsafe mode: Alt+F2, `lg`, evaluate `global.context.unsafe_mode = true`.
3. `gdbus call --session --dest org.gnome.Shell --object-path /org/gnome/Shell --method org.gnome.Shell.Eval "..."`
   unloading the old object (`em.unloadExtension(em.lookup(uuid))`), waiting two seconds, then
   `em.createExtensionObject(uuid, Gio.File.new_for_path(dir), 2)` and `em.loadExtension(ext)`. Loading is
   asynchronous: do it in a separate call after the unload.
4. Set `unsafe_mode` back to `false`.

A GObject subclass cannot be registered twice per session; `face-gpu.js` uses a time-stamped type name for that
reason. Passing multi-line strings or `\n` escapes through `gdbus call` mangles them: keep evaluated snippets
on one line.

## Conventions

- No personal data, host names or credentials in the repository. Anything specific to one person belongs in
  `~/.config/sparky/` (`persona.local.md`, `config.toml`) or `~/.local/share/sparky/`.
- New settings go in `DEFAULTS` with a comment above them; run `tools/gen-config-docs.py`.
- Third-party models are downloaded at install time, not committed.
