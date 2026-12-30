# Sparky

**A hands-free voice assistant for your Linux desktop, powered by the Claude Code you already have.**

Say "Sparky, what's on my calendar?" or "Sparky, open the 3D printer slicer and load the last file" with
dirty hands, from across the room. It listens, thinks with Claude, acts on your computer, and answers
out loud in a natural voice. A glowing orb on your desktop shows when it is listening, thinking and speaking.
Everything that can run locally does: speech recognition, speech synthesis and the wake word. There is no
extra API bill; it uses your Claude Code login.

![The orb idling, listening, thinking and speaking](docs/images/orb-states.png)
*The orb's four states: idle, listening, thinking, speaking. This image is rendered from the same drawing code the extension uses; on screen the extension draws it on the GPU, sharper and at 60 frames a second.*

- **Hands-free and always on.** Wake word, follow-up conversation without repeating the name, stop words,
  and talking over it to interrupt. Echo cancellation means it does not hear itself or your music.
- **Full control of the machine.** It runs Claude Code with the shell and the bundled
  [`desk`](docs/desk.md) toolkit (screenshots, accessibility trees, mouse, keyboard, windows), so it can use
  any graphical app, not just terminals.
- **Stays available during long tasks.** Installs, downloads and research go to background workers, several
  at once; it tells you when each one is done, or asks when it needs a decision.
- **Natural local voice.** [Kokoro](https://github.com/thewh1teagle/kokoro-onnx) or
  [Piper](https://github.com/OHF-Voice/piper1-gpl) text-to-speech, spoken sentence by sentence as the answer
  arrives. Speech recognition is [faster-whisper](https://github.com/SYSTRAN/faster-whisper). Runs on a CPU.
- **Learns your voice.** A guided, ten-minute recording session teaches it your wake word and "stop" from
  a handful of samples, and it keeps learning from its own mistakes. No cloud, no huge dataset.
- **A face that lives on the desktop.** A GPU-drawn orb (a shell extension, no window): a small companion
  in the corner, or a full-screen ambient mode when you have been away. Colour is configurable.
- **Remembers, without resuming.** Every conversation is archived and searchable ("what did we decide
  yesterday?"), while each session starts fresh and fast.
- **Yours to extend.** Point it at your own notes, scripts and tools with one markdown file. Nothing about
  any particular setup is built in.

> **Status:** early, used daily by its author on one machine (Ubuntu 26.04, GNOME 50, Wayland). Expect
> rough edges, and read [Safety](#safety-and-privacy) before you install it.

## Requirements

| | |
|---|---|
| OS | Linux with **systemd**, **PipeWire** and **GNOME Shell 49 or newer on Wayland** (developed and tested on GNOME 50). Ubuntu 25.10+ and Fedora 43+ ship GNOME 49 and should work; only Ubuntu 26.04 is tested. The voice assistant itself runs without GNOME, but the orb, the menu and `desk` need it. |
| Claude Code | [Installed and logged in](https://docs.claude.com/en/docs/claude-code) (`claude` on your PATH). A Claude subscription or API access that Claude Code can use. |
| Hardware | A microphone and speakers. Any modern x86-64 CPU; an i5 is plenty with the default models. A GPU is optional (NVIDIA, for faster transcription). |
| Disk | About 1.5 GB: Python environment, speech models (Kokoro voice 450 MB, Whisper 140 MB). |
| Language | English (the models are English-only). |

## Install

```sh
git clone https://github.com/ironmindai/sparky.git
cd sparky
./install.sh            # add --dry-run first to see everything it would do
```

The installer works for your user only and never uses `sudo` by itself. It builds a Python environment,
downloads the models, writes `~/.config/sparky/config.toml`, installs two systemd user services (Sparky and
its echo canceller) and the GNOME extensions. If system packages are missing it tells you which and gives
the `apt-get` command (or run `./install.sh --install-deps`). Useful options:

| Option | Effect |
|---|---|
| `--voice piper` | Smaller, plainer voice (60 MB) instead of Kokoro. |
| `--whisper small.en` | More accurate recognition, about 3x slower on a CPU. |
| `--whisper parakeet` | Use NVIDIA Parakeet instead of Whisper, reusing the model the Handy app downloaded (CPU by default; with `whisper_device = "auto"` on the GPU through Vulkan). |
| `--gpu` | Install the NVIDIA libraries and let Whisper use the GPU. |
| `--no-extensions` / `--no-desk` / `--no-service` | Skip the shell extensions / the desktop toolkit / the background service. |
| `--uninstall [--purge]` | Remove it again; `--purge` also deletes your recordings, history and settings. |

Then **log out and back in** (GNOME on Wayland cannot load new extensions live), make sure `claude` is
logged in, and run:

```sh
sparky doctor           # a checklist of everything it needs
```

Say **"Sparky, what time is it?"** The first answer takes a few seconds while Claude Code starts.

## Using it

| You say | It does |
|---|---|
| "Sparky, ..." | Takes the request. After it answers a question you can reply without the name for a few seconds. |
| "Sparky" (alone) | Chimes and listens for your next sentence. |
| "Stop" (any time, even over its voice) | Stops talking or abandons what it is doing right now, and goes dormant until it hears its name. Background jobs carry on. |
| *anything* while it talks | It pauses while you speak; if it was just a remark it carries on, a question replaces what it was doing. With `barge_in = false` (a noisy room) it talks on: only "stop" or a sentence with its name cuts in. |
| "Sparky, new session" / "start over" | Forgets this conversation, cancels all background jobs and starts fresh (it says "Done."). |
| "That will be all" / "goodbye" | Ends the conversation. |
| "Sparky, show yourself / go full screen / hide" | Controls the orb. |
| "Sparky, start the radio" / "close the radio" | Puts [the radio](#the-radio) on screen, or takes it away. |
| "Sparky, what did we talk about yesterday?" | Searches its archive of past conversations. |
| "Sparky, install Bambu Studio" (anything slow) | Starts a background job, says so, and reports when it is done. |
| "Sparky, what are you working on?" / "cancel the install" | Lists the running jobs / cancels one (or "cancel everything"). |

From a terminal:

```sh
sparky ask "summarise the window I have open"   # text in, answer out
sparky say "dinner is ready"                    # speak any text
sparky status | tail | stop | reset
sparky set voice_speed 1.1                      # change a setting (saved)
sparky quiet on | off | for 2h                  # stop listening entirely, for a while
sparky set quiet_hours 22:00-07:00              # ...or every night
sparky face show | full | hide | auto | away    # the orb
sparky radio [play rock | next | stop | close]  # the on-screen radio
sparky history list --date yesterday            # past conversations
sparky job list | show 3 | cancel 3             # background jobs (also: start, answer)
sparky mail list | read 12 | status             # its own mailbox, if set up (see Email)
sparky train sparky stop                        # guided voice training
sparky doctor
```

## The orb

A shell extension draws it directly on the desktop, with no window, and clicks pass through it.

- **companion:** a small orb in the bottom-right corner while Sparky is listening, thinking or speaking.
- **ambient:** after two minutes without keyboard or mouse input it takes over the screen, dimmed, with a clock
  and Sparky's last words, like a screensaver. It steps aside as soon as you touch the machine or something opens.
- `sparky set face_color violet` (amber, cyan, violet, green, red, pink, white, or `"#ff8800"`),
  `face_idle_seconds`, and `face_renderer` (`gpu` shader, or `cairo` for machines without usable graphics).
  Details in [docs/configuration.md](docs/configuration.md) and [docs/architecture.md](docs/architecture.md).

While it listens to you the orb turns into an ear, and while your words are being turned into text it
becomes lines of writing.

## The radio

`sparky radio` (or ask for it) puts a retro car radio on the screen. You work it without touching anything: hold
a fingertip over a button (presets, play and stop, tuning, volume, off) and the camera sees it; a mouse works
too. It comes with internet stations from Sweden and SomaFM; set your own with `radio_stations`. By voice or
from a terminal: `sparky radio play rock`, `next`, `prev`, `stop`, `volume up`, `place top-right`, `close`.
It uses the same hand tracker as the virtual keyboard (`.venv-kbd`), and hands the camera over while the
keyboard is up. The camera is on only while the set is visible, and its pictures are never stored.

## Email

Optional: give the assistant its own mailbox and it takes requests by email, answering in the same thread.
Put `SPARKY_MAIL_ADDRESS`, `SPARKY_MAIL_HOST` (and optionally `SPARKY_MAIL_NAME`) in
`~/.config/sparky/mail.env` and the password in `~/.config/sparky/mail.password` (`chmod 600`), then run
`sparky mail activate user@example.com` with the address your requests will come from. The inbox is checked
every 5 seconds.

Only your own mail, sent while logged in to the same mail server, is treated as a request; this currently needs
a [Mailcow](https://mailcow.email) server that hosts both mailboxes. Anything else is only read when you ask
(`sparky mail list | search | read`), as untrusted data. Details in
[docs/architecture.md](docs/architecture.md#requests-by-email).

## Quiet

For the night, a sleeping baby, a meeting: **Quiet** makes Sparky stop listening altogether. It does not
listen for its name, transcribes nothing, speaks and chimes nothing, and the orb stays dark. The microphone
is still open, but what it hears is thrown away at once. It is deliberately not a voice command, since a
voice command could not undo itself.

- **Top bar → Sparky → Go quiet** (or *Quiet for 1 hour / 2 hours*), and the same item ends it.
- `sparky quiet on | off | for 90m`, and `sparky quiet` to see where it stands.
- **A schedule:** `sparky set quiet_hours 22:00-07:00` (several windows: `"22:00-07:00, 13:00-14:30"`), and
  optionally `sparky set quiet_days mon-fri`. A window belongs to the day it starts on. Ending Quiet by hand
  inside a window lasts until that window ends; the next one starts as usual.
- It ends silently. Requests typed in a terminal (`sparky ask`) still work while it is quiet; the answer
  arrives as text.

## Teaching it your voice

Out of the box the wake word is found by speech recognition. For a faster, more reliable, hands-free-quiet
detector, record yourself: **top bar → Sparky → Voice training → Record both words**. Sparky leads the
session by voice and a small panel shows progress. It takes about ten minutes, nothing leaves your machine,
and you can re-record any time or choose *Retrain from my room* after it has collected its mistakes.
[docs/voice-training.md](docs/voice-training.md) explains how it works and why a few samples are enough.

## Making it yours

Everything personal lives outside the repository, in `~/.config/sparky/`:

- `config.toml`: settings (see [`config.example.toml`](config.example.toml): every option, commented).
- `persona.local.md`: extra instructions appended to the built-in ones, for your name, your tools, your notes,
  a knowledge base, house rules. See [docs/personalising.md](docs/personalising.md) for examples.
- Your recordings and trained models are in `~/.local/share/sparky/` and are never part of this repository.

## Safety and privacy

**Sparky can do anything you can do on this computer.** It runs Claude Code with permission prompts
disabled (`--dangerously-skip-permissions`) because nobody can click "allow" with dirty hands. Treat it like
giving a very capable assistant your keyboard.

Background workers run with permission prompts disabled too, unattended, possibly several at once, and carry on
after you have stopped talking. They are told to ask before anything destructive or outward-facing.

- Install it on a machine and account where that is acceptable. Do not run it as an administrator.
- It and its workers are told to confirm destructive or outward-facing actions with you, but that is an
  instruction, not a guarantee.
- **Anyone who can speak to the microphone can instruct it.** The trained wake word is tuned to your voice, but
  it is not a security feature.
- With [email](#email) set up, whoever can send from your mail account can instruct it, from anywhere.
- Audio is processed locally. Only the *text of requests addressed to Sparky* (and whatever it reads or does to
  answer them) goes to Anthropic through Claude Code. While idle, room speech is not transcribed unless it
  sounds like the wake word, and is never stored.
- Recordings made for training stay in `~/.local/share/sparky/wake-data/`.
- This project is not affiliated with or endorsed by Anthropic. Check that your use of Claude Code matches your
  plan's terms.

## How it works

```
 microphone ─► echo canceller ─► loudness gate ─► keyword detectors ┐
 (PipeWire, WebRTC AEC)            (who is speaking)   (wake word, stop)  │
                                      └──► Whisper (speech → text) ──────┤
                                                                         ▼
 speakers ◄── Kokoro / Piper (text → speech) ◄── daemon ◄──► Claude Code (headless, desk skill)
                                         │  ▲       └─◄──► background workers (long tasks)
                              level + state events   commands
                                         ▼  │
                         shell extension: top-bar menu · the orb · training panel
```

The daemon (`sparky.service`) owns the microphone, the conversation and the rules for who is speaking to whom;
the shell extension only draws and relays. Details, the event protocol and the measurements behind the design
choices are in [docs/architecture.md](docs/architecture.md).

## Known limits

- English only. GNOME on Wayland only for the orb, menu and desktop control.
- Tested on one machine. Reports and fixes from other setups are very welcome.
- GPU transcription is NVIDIA-only; there is no accelerated path for Intel/AMD graphics (the CPU path is fast enough).
- Desktop control cannot see inside every app (Chrome, Electron and games expose no accessibility tree; it falls
  back to screenshots).
- Voice recognition over its own speech is imperfect, which is why "stop" has a dedicated detector.

## More

[Configuration](docs/configuration.md) · [Voice training](docs/voice-training.md) ·
[Personalising](docs/personalising.md) · [Desktop control (`desk`)](docs/desk.md) ·
[Architecture](docs/architecture.md) · [Troubleshooting](docs/troubleshooting.md) ·
[Development](docs/development.md)

## License and credits

[MIT](LICENSE). Built on Claude Code, faster-whisper, Piper, Kokoro, the
openWakeWord project's speech-feature models (downloaded at install time under their own licence), PipeWire
and GNOME Shell. See [docs/architecture.md](docs/architecture.md#credits).
