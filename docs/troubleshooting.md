# Troubleshooting

Start with `sparky doctor`: it checks everything below and says what to fix. Logs: `journalctl --user -u sparky -f`
(the service) and `journalctl --user -b -t gnome-shell | grep -i sparky` (the extension).

| Symptom | Likely cause and fix |
|---|---|
| `sparky: daemon is not running` | `systemctl --user start sparky`; read the log. First start downloads nothing but loads models, which takes 10 to 20 seconds. |
| It never answers | Claude Code is not logged in. Run `claude` in a terminal once. `sparky ask "hi"` shows the reply path without audio. |
| No sound | Check the default output in your sound settings; `aplay /usr/share/sounds/alsa/Front_Center.wav`. `sparky say hello`. |
| It does not hear me | `pw-cli ls Node \| grep sparky_mic` should list the echo-cancelled microphone (`systemctl --user start sparky-aec`). Without it Sparky falls back to the default microphone, with no echo cancelling. Check the input device and level. `sparky tail` shows what it hears. |
| It hears itself or my music | The echo canceller is not running or the wrong output is monitored. The `libspa-0.2-modules` package provides the WebRTC canceller. |
| It does not react to the name | Say it clearly at normal volume. Lower `min_loudness`. Train the wake word. Check `sparky tail` for what was heard; add that spelling to `wake_words`. |
| It reacts to things that are not its name | Choose *Retrain from my room* in the menu after it has collected some mistakes, or raise `min_loudness`. |
| Slow to react | Use `whisper_model = "base.en"` (the default), `skip_room_talk = true`, and a less busy room. `journalctl` lines starting `->` show the time of each step after you stopped talking. |
| Top-bar menu or orb missing | Extensions load only at login on Wayland: log out and in. Then `gnome-extensions list --enabled`. Errors: `journalctl --user -b -t gnome-shell`. |
| The orb stutters or the desktop is slow | Set `face_renderer = "cairo"` (restart the face by `sparky face hide` then `show`). If CPU stays high in ambient mode, leave it with `sparky face auto` or `sparky face hide`. |
| The hand mouse, radio or sessions viewer ignores my hand | `sparky doctor` shows whether hand tracking is installed (`./install.sh`) and there is a camera. The hand must be near the camera (`hand_min_size`). Logs: `journalctl --user -u sparky-mouse` (or `sparky-radio`, `sparky-sessions`). |
| The hand mouse does not start or cannot drag windows | It needs the `desk` extension: run `./install.sh`, log out and in. |
| A fist or zoom does the wrong thing in an application | Add or override its profile with `mouse_apps` (`sparky/mouseprofiles.py` explains the fields). |
| Voice training says it cannot hear me | The echo-cancelled microphone is not running, or the input is muted. Check `sparky doctor`. |
| `desk` finds no elements in an app | Chrome and Electron publish no accessibility tree by default; use `desk shot` and coordinates. See `skill/desk/kb/`. |
| High CPU in the daemon | A busy room makes it transcribe often. Keep `skip_room_talk = true`, use a smaller Whisper model, or raise `min_loudness`. |

Removing it completely: `./install.sh --uninstall --purge`, then log out and in.
