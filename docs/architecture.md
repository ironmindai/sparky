# Architecture

Sparky is a small set of cooperating pieces. The **daemon** is the only part that owns state; everything else
reads from it or sends it commands over a Unix socket.

```
 microphone ─► echo canceller ─► loudness gate ─► keyword detectors ┐
 (PipeWire, WebRTC AEC)            (who is speaking)   (wake word, stop)  │
                                      └──► Whisper (speech → text) ──────┤
                                                                         ▼
 speakers ◄── Kokoro / Piper (text → speech) ◄── daemon ◄──► Claude Code (headless, desk skill)
                                         │  ▲
                              level + state events   commands
                                         ▼  │       └─◄──► background workers (more headless Claude Code)
                         shell extension: top-bar menu · the orb · training panel
```

| Part | File(s) | What it is |
|---|---|---|
| Brain | `sparky/brain.py` | The installed `claude` CLI, run headless and long-lived (`-p --input-format stream-json --output-format stream-json`), on whatever it is logged in with. `sparky/persona.md` (plus your `persona.local.md`) is appended to its system prompt. It finds the `desk` skill by itself. |
| Jobs | `sparky/jobs.py`, `sparky/worker.md` | Background workers: one headless `claude` process per long task, started and tracked by the daemon. See [Background jobs](#background-jobs). |
| Ears | `sparky/ears.py` | `pw-record` from the echo-cancelled source → a loudness-gated voice detector → faster-whisper. Everything is transcribed locally; only utterances that address Sparky go on. |
| Detectors | `sparky/wake.py`, `wake_train.py`, `train_session.py` | Small keyword spotters trained from your own recordings (wake word, "stop"); see [voice-training.md](voice-training.md). |
| Voice | `sparky/voice.py` | Local text-to-speech, sentence by sentence as the answer streams; the next sentence is rendered while the current one plays. Meters its own loudness for the orb. |
| Daemon | `sparky/daemon.py` | `python -m sparky.daemon` as the user service `sparky.service`. Serves JSON lines on `$XDG_RUNTIME_DIR/sparky.sock`. |
| Echo canceller | `sparky/aec.conf`, `sparky-aec.service` | A standalone PipeWire client hosting the WebRTC echo canceller; exposes the source `sparky_mic` with everything the computer plays subtracted. |
| History | `sparky/history.py` | Distils every Claude Code session into a small searchable JSON archive. |
| Face | `extension/sparky@iron-mind.ai/` | Shell extension: top-bar state and menu, the orb (`face.js` drawing, `face-gpu.js` shader), the training panel. |
| Virtual keyboard | `sparky/kbd.py`, `kbdlayout.py`, `desk/inject.py`, `extension/…/keyboard.js` | See [The virtual keyboard](#the-virtual-keyboard). |
| Radio | `sparky/radio.py`, `radioapp.py`, `radioview.py`, `radiotrack.py` | See [The radio](#the-radio). |
| Mail | `sparky/mail.py`, `sparky-mail.service` | See [Requests by email](#requests-by-email). |
| Desktop control | `desk/`, `extension/desk@iron-mind.ai/`, `skill/desk/` | See [desk.md](desk.md). |

## The socket protocol

One JSON object per line, both ways, at `$XDG_RUNTIME_DIR/sparky.sock`. A client first receives a `status`
event and a replay of recent events. `sparky/daemon.py` (`Sparky.client`) is the reference.

Commands: `ask`, `say`, `stop`, `reset`, `set`, `hear` (test: act as if this was said), `face`,
`train` / `train_cancel`, `deaf` (used by the training session), `quiet` (`{"on": true, "for": "2h"}`), the job commands behind `sparky job`, `keyboard` (the virtual keyboard: answers with a `note` when it ends), `mail_listen`, `mail` and `mail_detail` (see
[Requests by email](#requests-by-email)), `subscribe` (`{"levels": true}` for the loudness stream), `status`, `fire` (test).
Events: `status`, `state` (idle, hearing, processing, attentive, thinking, speaking, quiet), `heard`, `delta`, `tool`,
`reply`, `mail_reply` (only to the mail service), `reset`, `quiet` (`on`, `until`, `reason`), `jobs` (the job list, on every change), `note`, `error`, `wake`, `face`, `train`, and `level` (voice and microphone loudness, about 30 a
second, only to clients that subscribed).

`sparky hear "text"` injects an utterance as if spoken, which is how the decision rules are tested without a
microphone.

## Who is speaking to whom

Sparky talking and you start talking: it pauses. When you finish:

- a **stop word** stops it and it goes dormant until it hears its name;
- a **request** (three or more words, or one that names Sparky) becomes the new job;
- anything else (a cough, "so", a short remark) lets it carry on after `noise_hold_seconds`;
- a silent job is ended only by "stop".

Detectors count only while the loudness gate hears a person speaking, and only when the last second of sound they
fired on was itself loud enough (`detector_min_loudness`, separate from the listening gate `min_loudness`). A "stop"
detector hit is immediate while Sparky is speaking; while it is working silently, the hit ends the job only once the transcript of the same
utterance contains the word "stop". Each hit is checked against the transcript: right hits and wrong hits are kept as clips
(`wake-data/<word>/positive|false/live_*.npy`, newest 80) and **Retrain from my room** learns from them. While
idle, speech that scored under 0.3 on the name detector is not transcribed at all (`skip_room_talk`).

## Background jobs

The user talks only to the brain, so it must not be tied up: a three-minute install run inside its turn leaves
Sparky unavailable and dies with the next interruption. The brain therefore orchestrates. It does quick things
itself and hands long ones to **workers** with `sparky job start`, then ends its turn (`sparky/persona.md` sets
the line, about ten seconds).

- **Separate processes, not Claude Code subagents.** Sparky interrupts the brain's turn whenever you cut in,
  and Claude Code kills its background subagents when a turn is interrupted, even ones started in earlier turns
  (measured with Claude Code 2.1.358). A separate `claude -p` process owned by the daemon survives.
- **What a worker is.** The shell, files, `desk` and browser tools, but no voice and no way to reach you. Its
  instructions are `sparky/worker.md` plus your `persona.local.md`, and it knows only the task text. It runs with
  permission prompts disabled, so those instructions are what stops it from doing damage. Several run at once
  (`jobs_max`), each with a time limit (`job_timeout_minutes`), in their own working directory so that their
  sessions stay out of `sparky history`.
- **Questions.** A worker that needs a decision ends with one line, `QUESTION: ...`, and exits. The job waits;
  the brain asks you, and `sparky job answer` resumes the same Claude session with your answer.
- **Reports wait for a gap.** A finished, failed or waiting job is handed to the brain as a `[job report]`
  message only when nobody is speaking, the brain is idle, nothing is left to say, no follow-up window is open
  and Sparky is not quiet. The brain then says it in its own words.
- **What halts them.** "Stop" silences Sparky and ends the current turn; jobs carry on. Quiet leaves them
  running and holds their reports until it ends. A new session (or stopping the daemon) kills every job and
  drops the queued reports: reset means everything stops.

## Requests by email

`sparky/mail.py` runs as its own user service, `sparky-mail` (installed by `sparky mail activate`, not by
`install.sh`; standard library only). It looks at the inbox over IMAP every 5 seconds and connects to the daemon
like any other client.

- **Who is believed.** A message is a request only if the two topmost `Received` lines, written by the server,
  show a password login, and the envelope sender and `From` are both the owner. This relies on a Mailcow server
  that hosts both mailboxes. Automatic mail, bounces and lists are never run. Everything else in the inbox is
  data, and is never passed to the assistant by the service.
- **What is passed on.** Only the newly typed text: quoted and forwarded text is left out and attachments are
  not opened.
- **One at a time.** The daemon gives the brain a request on its own at a gap (also during quiet hours, silently),
  and its reply goes back to that thread only, to the owner only. Jobs started for a request report to the same
  thread. Cutting in at the computer, "stop" or a new session ends it, and the reply says so.
- **At most once.** A message is marked handled before it is run. One that waited more than an hour is not run,
  and there is a limit of 30 requests an hour against mail loops. State is in `~/.local/share/sparky/mail/`.
- **`sparky mail`** lists, searches, reads, marks and moves messages. It cannot send to other people or delete
  for good. `sparky mail status` says what happened to recent mail.

## The orb

`face.js` is plain Cairo drawing with no shell dependencies (it also runs in `tools/face-lab.js`).
`face-gpu.js` is the same cloud as a single fragment shader (`Shell.GLSLEffect`): the CPU computes where
about 240 sparks are and uploads them as a uniform array, the GPU paints every pixel, one draw call. If the shader
cannot be built it falls back to Cairo. Measured on the author's laptop: shell CPU 15% with the orb hidden,
27% companion and 22% full-screen with the shader, 36 to 47% with the Cairo version.

Layering: the small orb is centred on the primary monitor and lives in the shell's background group, the bottom of
the window stack, so it shows on a clear desktop (through the desktop-icons window) and any window covers it. It is
not drawn in the overview. It is moved up to the top chrome while full screen, or while `face_on_top` is set
(`sparky face top` / `under`).

The radio comes first: while its process runs (`RadioWatch` is connected) there is no full-screen look, not even
for `sparky face full`, and the small orb stays under the windows even with `face_on_top`. Both
settings are kept and apply again when the radio closes. The rule is `faceMode` in `face.js`, tested in
`tests/test_face.py`.

The full-screen look is only used when asked for (`sparky face full`); time away from the machine changes nothing.

Stepping aside: `sparky face away`, or a window opening while full screen, keeps the orb small (and an on-top one
under the windows). It comes back once the exchange is over and none of the windows opened since is still on screen
(closed or minimised). Keyboard or mouse input also ends the full-screen hold. Only new windows are noticed, not a
new tab in a window that was already open.

Things learned while making it fast, which apply to any shell extension that animates:

- A running `Clutter.Timeline` keeps the whole shell redrawing even with nothing to paint (90% CPU); drive the
  animation with a plain `GLib` timer instead.
- Drawing onto the `St.DrawingArea` surface directly is about four times slower than drawing onto your own
  in-memory surface and copying it over in one paint.
- One actor per point costs a draw call each (70% CPU for 520 at 60 fps); one shader does the same in one call.
- GNOME 50's `addTopChrome` accepts only `trackFullscreen` and `affectsStruts`; a GObject subclass cannot be
  registered twice in one shell session, so reloads need a new class name or a logout.

## The virtual keyboard

For secrets: when something needs a password, the brain runs `sparky keyboard` instead of asking for it aloud.
A hand-tracked keyboard appears over whatever is on screen (drawn in the orb's style); you hold a fingertip on a key
for 0.7 seconds (`keyboard_dwell`) and the ring of sparks around it fills up; at the end the key is pressed.

```
 camera ─► MediaPipe hands ─► index fingertip ─► dwell engine ─► desk.inject ─► the focused window
 (colour, or infrared             (kbdlayout.py)       │            (pipe, never
  when the room is dark)                               ▼             a file or a log)
                                            overlay frames: fingertips, key in focus, progress,
                                            how many characters (never which)
```

- **A process of its own** (`python -m sparky.kbd` in `.venv-kbd`, started by the daemon for each request): it owns the
  camera only while the keyboard is up, and a tracker crash cannot take the listening down. `sparky/kbdlayout.py` is
  the part with no camera in it: the layout, the dwell timer, one-shot Shift and Caps, smoothing, two hands. It is
  unit-tested (`tests/test_kbd.py`).
- **The brain never learns the secret.** Keystrokes go from the tracker down a pipe to `desk/inject.py` (Mutter
  RemoteDesktop) and straight into the focused window. The overlay socket carries a count of characters, not which;
  the only thing the daemon ever learns is how it ended, for example `done: 14 characters typed, Enter pressed`.
  Background workers may not run it, and the brain's instructions forbid reading the field back.
- **Place.** The board is opaque, so where it goes matters: `sparky keyboard --place top|bottom|left|right|middle|auto`.
  `desk/target.py` reports the focused window and the line with the text cursor (AT-SPI), and `sparky/kbdplace.py`
  picks a box clear of them, shrinking the keyboard if needed (`auto`, the default, also picks the side; with nothing
  to avoid it is the bottom). Only the drawing moves: fingertips are tracked in keyboard units.
- **It does not hold the assistant.** `sparky keyboard` starts the tracker and returns at once, so the brain says "go ahead"
  and ends its turn and stays available while you type. `--report` makes the daemon tell the brain how it ended, as a
  `[keyboard report]` message delivered at a gap like a job report; without it nobody is told. `--wait` blocks until it
  ends (for scripts; a hang-up ends it), `--close` closes it. A reset or stopping the service closes it.
- **Cameras.** The built-in webcam lowers its frame rate in dim light (hand tracking needs a steady one), so the
  tracker turns that off with `v4l2-ctl` while it runs and restores it. If the colour picture is too dark it moves to
  the infrared camera (grey, 15 pictures a second, sees in the dark). Hands only count when the index finger is
  extended, which removes most false fingertips.
- **Overlay.** Drawn like the orb, on the graphics chip: `keyboard-gpu.js` is one fragment shader (the outline of the key in
  focus filling toward the press, the fingertip, ripples, the detected hands as a skeleton); `keyboard-labels.js` puts one
  native shell text label on each key, on a solid board of key tiles. `keyboard.js` holds the eased state
  and a Cairo drawing that is used only if the shader cannot be built (and by `tools/kbd-lab.js` and `tools/kbd-render.js`).
  The shell shows it whenever `$XDG_RUNTIME_DIR/sparky-kbd.sock` exists. It is not clickable, so it never takes the focus
  from the field.
- **Staying on a key types it again** after another dwell (hold on `r` for `rrr`); backspace and the arrows repeat
  faster. Shift, Caps, Enter, Done and Cancel do not repeat, so they need the finger to leave first.
- **Hands.** Every detected hand is drawn as a skeleton, pointing or not, so you can see what the tracker sees; only a hand
  with its index finger out becomes a pointer, and only when it is near the camera: the palm must be at least
  `hand_min_size` of the picture's height (with hysteresis, `kbdlayout.HandGate`), so that someone far back in the room
  presses nothing. The radio's tracker is the same code, so both have the gate.

## The radio

`sparky radio` is independent of the voice service. `sparky/radio.py` holds the stations (three banks
of presets: Sweden, UK and Israel, each picked with its own flag button), the controls (pressed
like keys of the virtual keyboard, through `kbdlayout.Engine`) and the command line, which talks JSON lines to
`$XDG_RUNTIME_DIR/sparky-radio.sock`.

- **A process of its own** (`sparky/radioapp.py`, system Python, the transient user unit `sparky-radio`): a GTK 3
  window through XWayland (so it can be put in a corner), a GStreamer player that reconnects a dropped stream, and
  the socket. `radioview.py` draws the set with Cairo; `tools/radio-render.py` renders it to PNG files.
- **Song titles** come from the stream's own metadata. For shoutcast (ICY) streams the player reads them with a pad
  probe on GStreamer's `icydemux`: the tag messages on the bus are merged and go on repeating the first title.
  Other streams (HLS) use the bus. `radio.clean_title` drops titles that say nothing (empty, "-", a bare number,
  the station's own name) and re-reads Hebrew sent as windows-1255. A title too wide for its window scrolls, and
  only that strip is repainted for it. Kan's HLS streams carry no titles; Galgalatz and Galei Tzahal send empty
  ones.
- **Camera.** `sparky/radiotrack.py` runs in `.venv-kbd` only while the set is visible: not while the screen is
  locked, and not while the virtual keyboard is up (the music plays on).
- **Voice.** A station change is announced through the daemon's `say`, with the music turned down meanwhile.
  Background workers may only `list` and `status`.
- **The party.** While music is on air the orb dances: turning colours and light beams in the shader, confetti
  sparks, and a hop and ring on each beat. The shell extension (`RadioWatch`) sends `{"cmd": "subscribe"}` to the
  radio's socket and gets `playing` (`on`) and `level` (`db`, from a GStreamer `level` element ahead of the volume)
  lines; `face.js` finds the beats. Listening, thinking and speaking keep their own looks; `hidden`, `away`, quiet
  and on top / under apply as usual.
- Country, station (also the one each bank was left on), volume and place are remembered in `~/.local/state/sparky/radio.json`. Tested without window, camera
  or sound in `tests/test_radio.py`.

## The sessions viewer

`sparky sessions` is a small process of its own (`sparky/sessionsapp.py`, the transient user unit `sparky-sessions`,
socket `$XDG_RUNTIME_DIR/sparky-sessions.sock`). `sparky/sessions.py` holds the list, filters and commands and is
tested in `tests/test_sessions.py`; `sessionsview.py` draws it. It only reads the archive, and follows a hand with
the radio's tracker.

## The hand mouse

`sparky mouse` is independent of the voice service too.

```
 camera ─► MediaPipe hands ─► pose and gesture engine ─► actions ─► profile of the window ─► Mutter RemoteDesktop
           (mousetrack.py)     (mouse.py, no hardware)              (mouseprofiles.py)       and the Desk Bridge
```

- **Three parts.** `mouse.py` turns landmarks and time into a picture for the overlay and a list of actions, with no
  camera or desktop in it (`tests/test_mouse.py`). `mouseapp.py` (system Python, the user unit `sparky-mouse`) carries
  them out and draws the ring and the close button. `mousetrack.py` (`.venv-kbd`) reads the camera. It needs the
  `desk` extension, to find, move and switch windows.
- **Gestures.** One finger points and holding still clicks; the thumb out as well right clicks; two fingers scroll; a
  fist drags the window, or throws it; a sideways sweep of the open hand switches windows; two pointing hands zoom;
  both palms held open close it. All but pointing and clicking can be turned off (`mouse_gestures`).
- **Per application.** The window under the pointer picks a profile, which changes what a zoom and a fist do: KiCad's
  editors pan and its 3D viewer and Bambu Studio turn the model. Add your own with `mouse_apps`.
- **Safety.** A mouse button is held only while a fist turns or pans a view, and every way that can end releases it,
  including the process dying (the desktop session goes with it). Nothing moves on a locked screen. It closes itself
  after `mouse_idle_seconds` without a hand.
- **One camera.** The mouse and the keyboard are never up together: starting one closes the other. The radio and the
  sessions viewer stay on screen without the camera and can be clicked with the mouse.

## Design findings worth keeping

- Biasing Whisper with `hotwords="Sparky"` made it invent the wake word from film dialogue (7 of 40 clips);
  without the bias, 0 of 40 and real wake phrases still scored 7 of 8. Near-misses ("sparking") are accepted
  only as the first word.
- A voice detector alone never finds the end of an utterance while media is playing; the gate also requires a
  frame to be 2.2× louder than the recent background (`Segmenter`).
- Speech over Sparky's own voice reaches Whisper garbled ("stop" arrives as "stuff"), so the rules never trust
  words there; a dedicated "stop" detector and the loudness gate carry that case.
- The echo canceller leaves its own voice about 19 dB down (about 12 on the loudness scale, up to about 235 in
  the first quarter-second of a sentence), which sets the bar for interrupting while it speaks.
- Whisper hallucinates on short or garbled clips ("Thanks for watching"); transcripts that are impossible for
  their length are discarded (`ears.plausible`).
- Kokoro runs about 2.6× real time on a laptop CPU (5× with `voice_fast`); Piper is near instant but plainer.

## Credits

[Claude Code](https://docs.claude.com/en/docs/claude-code) (the brain) ·
[faster-whisper](https://github.com/SYSTRAN/faster-whisper) (speech recognition) ·
[Piper](https://github.com/OHF-Voice/piper1-gpl) (GPL-3.0) and
[Kokoro](https://github.com/thewh1teagle/kokoro-onnx) (text-to-speech) ·
[openWakeWord](https://github.com/dscripka/openWakeWord)'s speech-feature models, fetched at install time under
their own licence, and its public work on few-shot keyword models ·
[webrtcvad](https://github.com/wiseman/py-webrtcvad) · PipeWire's WebRTC echo canceller · GNOME Shell.
These are installed into a local virtual environment or downloaded on first use; none are bundled in this
repository.
