# Configuration

Settings live in `~/.config/sparky/config.toml` (see [`config.example.toml`](../config.example.toml) for a
commented template). Only the keys you set are used; everything else keeps its default.

- `sparky set KEY VALUE` changes a setting and saves it. Settings marked **restart** apply after
  `systemctl --user restart sparky`; the rest apply at once.
- Extra instructions for the assistant (your own tools, notes, name, preferences) go in
  `~/.config/sparky/persona.local.md`; they are appended to the built-in instructions at the start of every
  new session. See [`docs/personalising.md`](personalising.md).

| Setting | Default | Restart | What it does |
|---|---|---|---|
| `wake_words` | `["sparky", "sparkie", "sparkey", "sparki", "sparkee", "spark e", "sparkly"]` |  | The name it answers to, spelled the ways speech recognition tends to hear it. Add yours here; for the best results also teach the name to the trained detector (see docs/voice-training.md). |
| `wake_words_at_start` | `["sparking", "sparkling", "sparks", "parky", "starkey", "sporky"]` |  | near-misses of the name, accepted only as the first word of an utterance |
| `followup_seconds` | `6` |  | After Sparky asks a question, or after you say just its name, it listens this long for speech that does not start with the wake word. |
| `noise_hold_seconds` | `3.0` |  | A loud sound over Sparky's speech with no words in it (a dropped tool, a cough) pauses it this long; if nothing follows, it carries on. |
| `stop_words` | `["stop", "stop it", "stop that", "stop talking", "cancel", "abort", "quiet", "be quiet", "silence", "shush", "shut up", "enough", "that's enough", "never mind", "nevermind", "forget it", "okay", "ok", "alright", "all right", "thanks", "thank you", "okay thanks", "ok thanks", "okay thank you", "got it", "okay stop", "ok stop"]` |  | Said on their own (with or without the name), these silence Sparky and drop what it was doing. Trailing "please", "a second" etc. are ignored. |
| `hold_words` | `[]` |  | Like stop words, but Sparky then listens for what you say next. Words that pause Sparky and keep listening for what you say next. Empty by default: a short remark over Sparky already pauses it for noise_hold_seconds, and "stop" ends it. |
| `followup` | `"always"` |  | always / question / never: when that window opens after a reply |
| `barge_in` | `true` |  | Talking over Sparky interrupts it, no wake word needed. false (for a noisy room): speech and noise neither pause nor stop it; only "stop" (or another stop command, not a mere "okay" or "thanks") and a sentence with its name cut in. |
| `model` | `""` | yes | Claude model alias; empty = Claude Code's default |
| `effort` | `""` | yes | low / medium / high; empty = Claude Code's setting |
| `autocompact_tokens` | `200000` | yes | Compact Sparky's own session by itself once its context passes this many tokens (at least 100000; 0 = Claude Code's default). Passed to Sparky's Claude process only: your other Claude Code use is never touched. |
| `chrome` | `true` | yes | Browser tools (Claude in Chrome): web pages are read and driven directly instead of by screenshot and pixel clicks. |
| `min_loudness` | `50` | yes | The quietest voice it will notice, on a scale where normal speech is about 1500 and a whisper about 80. In a noisy room the bar rises by itself (2.2 times the background), so this only matters when it is quiet. Higher ignores far-away voices; lower hears you from further away or when you speak softly. |
| `end_silence_ms` | `900` |  | A pause this long (milliseconds) ends what you are saying. Longer lets you take a breath mid-sentence; every reply then starts that much later. |
| `max_talk_seconds` | `60` |  | The longest you can talk in one go, in seconds; past it, what you have said so far is acted on. |
| `detector_min_loudness` | `200` | yes | The name and "stop" detectors trained from your recordings tend to misfire on near-silence, so a hit counts only if the sound it fired on was at least this loud (same scale as min_loudness). Quieter speech is still listened to and understood from its words. 0 turns this off. |
| `wake_model` | `true` | yes | Use the name detector trained from your recordings (sparky train sparky) when it exists. |
| `face` | `"auto"` |  | The face on the desktop (drawn by the extension): auto / companion / ambient / hidden. auto = a small orb in the middle of the desktop while Sparky is engaged (or dancing to the radio), nothing otherwise. ambient = the whole screen. |
| `face_on_top` | `false` |  | Keep the small orb above application windows. Off, it is part of the desktop: any window covers it. `sparky face top` and `sparky face under` switch it. |
| `face_color` | `"amber"` |  | The orb's colour: amber, cyan, violet, green, red, pink, white, or a hex code like "#ff8800". Applies at once (`sparky set face_color violet`). |
| `face_renderer` | `"gpu"` |  | gpu (a shader, sharp and light) or cairo (drawn on the processor) |
| `skip_room_talk` | `true` | yes | With the name detector running, skip transcribing speech that sounded nothing like the name while Sparky is idle. Saves most of the CPU in a room with talk and noise. |
| `min_loudness_speaking` | `150` | yes | Same, for speaking over Sparky while it talks. Its own voice leaks back through the echo canceller at up to about 235 at the start of a sentence, so keep this above that. |
| `whisper_model` | `"base.en"` | yes | 'parakeet' (or a path to a .gguf model) reuses the Handy app's Parakeet model instead (found in Handy's folder or the Hugging Face cache). base.en: ~0.5 s per utterance on a CPU; small.en is more accurate (~1.5 s) |
| `whisper_device` | `"cpu"` | yes | CPU by default: it works everywhere and leaves a GPU free for other things. 'cuda' or 'auto' uses an NVIDIA GPU (Whisper needs the nvidia-cublas/cudnn wheels, see the README; Parakeet uses the GPU through Vulkan). cpu / auto / cuda |
| `voice` | `"en_GB-alan-medium"` | yes | A Piper voice file from the voices folder (fastest), or 'kokoro:NAME' for a Kokoro voice (more natural, slower): kokoro:am_puck, kokoro:bm_george ... |
| `voice_speed` | `1.0` |  | 1.1 = a little quicker; applies from the next sentence |
| `voice_fast` | `false` | yes | Kokoro only: quantised model, about half the rendering time |
| `speak` | `true` | yes |  |
| `quiet_hours` | `""` |  | Quiet: times when it does not listen at all, not even for its name, and makes no sound. Write the hours as 22:00-07:00 (several: "22:00-07:00, 13:00-14:30"); empty means no schedule. `quiet_days` limits the schedule to some days ("mon-fri", "sat,sun"); a window belongs to the day it starts on. Quiet can also be switched from the top-bar menu or `sparky quiet on/off/for 2h`. |
| `quiet_days` | `""` |  |  |
| `chimes` | `true` |  |  |
| `wake_sound` | `"wake-crystal"` |  | Played when it hears its name: a file from sparky/sounds (wake-crystal, wake-ping, wake-holo, wake-core) or '' for the built-in two-note chime. |
| `early_wake` | `"auto"` | yes | Acknowledge the name about a second into a sentence instead of at its end: 'auto' (only with GPU transcription), true or false. |
| `working_sound` | `"think-softkeys"` |  | A quiet sound while it works: think-sonar, think-heartbeat (ticks), think-reactor, think-data (loops), or '' for silence. It starts only once thinking has run this many seconds, and stops when Sparky speaks. |
| `working_sound_after` | `2.0` |  |  |
| `working_sound_period` | `2.0` |  |  |
| `working_sound_volume` | `1.0` |  |  |
| `working_sound_settle_after` | `8.0` |  | On a long job, after this many seconds the sound drops to this share of its level and stays there (0 = never settle). |
| `working_sound_settled_volume` | `0.4` |  |  |
| `dormant_sound` | `"console"` |  | Played when it stops listening: a file name from sparky/sounds (console, device, standby, reactor), a synthesised one (glide, spin, drop), or ''. |
| `jobs_max` | `4` |  | Background jobs (`sparky job`): how many workers may run at once. |
| `job_timeout_minutes` | `60` |  | A background job still running after this many minutes is killed and reported as failed. |
| `keyboard_dwell` | `0.7` |  | The virtual keyboard (`sparky keyboard`): hand-tracked and typed by holding a fingertip on a key. Seconds to hold a fingertip on a key to press it. |
| `keyboard_camera` | `"auto"` |  | Which camera tracks the hand: auto (the colour one, or the infrared one when the room is dark), rgb or ir. |
| `keyboard_seconds` | `100` |  | It gives up after this many seconds, however far you got. |
| `keyboard_peek` | `false` |  | Show each character for a moment as it is typed. Off: only a dot per character appears, and the overlay is never told which keys were pressed. `sparky keyboard --peek` turns it on for one session. |
| `hand_min_size` | `0.07` |  | How near the camera a hand must be to press anything on the keyboard or the radio: the smallest palm that counts, as a fraction of the camera picture's height. Raise it if someone far off still presses things, lower it if a hand close by is ignored; 0 turns this off. Read when the hand tracker starts. |
| `radio_stations` | `[]` |  | The on-screen radio (`sparky radio`, worked by hand like the keyboard). Its stations, the first six on the preset buttons; empty means the built-in ones (sparky/radio.py). Each is { name = "...", url = "...", short = "button label", kind = "chill", say = "as spoken", dial = "105.1" }; name and url are required. |
| `radio_stations_uk` | `[]` |  | The UK and Israel banks of presets (the flag buttons; radio_stations above is the Sweden one), in the same form; empty means the built-in ones. |
| `radio_stations_israel` | `[]` |  |  |
| `radio_dwell` | `0.8` |  | Seconds to hold a fingertip on a control of the radio to press it. |
| `radio_size` | `780` |  | How wide the radio is on screen, in pixels (a little over half as tall). |
| `mouse_dwell` | `0.9` |  | The hand mouse (`sparky mouse`): seconds to hold the pointer still to click. |
| `mouse_gestures` | `["rightclick", "scroll", "grab", "throw", "swipe", "zoom", "palms"]` |  | Its extra gestures; leave one out to turn it off. rightclick: thumb out while pointing. scroll: two fingers. grab: a fist drags a window. throw: let go while moving (half screen, maximise, minimise). swipe: open hand switches windows. zoom: two pointing hands. palms: both hands open and still closes the mouse. |
| `mouse_scroll_natural` | `true` |  | Two-finger scrolling moves the page with the fingers, as on a touch screen; false: like a mouse wheel. |
| `mouse_idle_seconds` | `600` |  | It closes itself after this many seconds without a hand in view (0: never). |
| `mouse_apps` | `[]` |  | What a two-hand zoom and a fist do in particular applications, on top of the built-in ones for KiCad and Bambu Studio. Each is { name = "...", wm_class = "...", title = "...", zoom = [], drag = "middle", hold = [], verb = "pan" }; wm_class or title is required. All settings: sparky/mouseprofiles.py. |
