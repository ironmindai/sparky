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
| Desktop control | `desk/`, `extension/desk@iron-mind.ai/`, `skill/desk/` | See [desk.md](desk.md). |

## The socket protocol

One JSON object per line, both ways, at `$XDG_RUNTIME_DIR/sparky.sock`. A client first receives a `status`
event and a replay of recent events. `sparky/daemon.py` (`Sparky.client`) is the reference.

Commands: `ask`, `say`, `stop`, `reset`, `set`, `hear` (test: act as if this was said), `face`,
`train` / `train_cancel`, `deaf` (used by the training session), `quiet` (`{"on": true, "for": "2h"}`), the job commands behind `sparky job`, `subscribe` (`{"levels": true}` for the loudness stream), `status`, `fire` (test).
Events: `status`, `state` (idle, hearing, attentive, thinking, speaking, quiet), `heard`, `delta`, `tool`,
`reply`, `reset`, `quiet` (`on`, `until`, `reason`), `jobs` (the job list, on every change), `note`, `error`, `wake`, `face`, `train`, and `level` (voice and microphone loudness, about 30 a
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

## The orb

`face.js` is plain Cairo drawing with no shell dependencies (it also runs in `tools/face-lab.js`).
`face-gpu.js` is the same cloud as a single fragment shader (`Shell.GLSLEffect`): the CPU computes where
about 240 sparks are and uploads them as a uniform array, the GPU paints every pixel, one draw call. If the shader
cannot be built it falls back to Cairo. Measured on the author's laptop: shell CPU 15% with the orb hidden,
27% companion and 22% full-screen with the shader, 36 to 47% with the Cairo version.

Things learned while making it fast, which apply to any shell extension that animates:

- A running `Clutter.Timeline` keeps the whole shell redrawing even with nothing to paint (90% CPU); drive the
  animation with a plain `GLib` timer instead.
- Drawing onto the `St.DrawingArea` surface directly is about four times slower than drawing onto your own
  in-memory surface and copying it over in one paint.
- One actor per point costs a draw call each (70% CPU for 520 at 60 fps); one shader does the same in one call.
- GNOME 50's `addTopChrome` accepts only `trackFullscreen` and `affectsStruts`; a GObject subclass cannot be
  registered twice in one shell session, so reloads need a new class name or a logout.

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
