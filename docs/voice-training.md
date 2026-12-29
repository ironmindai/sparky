# Voice training

Sparky can learn two words from your own voice: its **name** and **stop**. Trained words are found by a tiny
detector that listens to the microphone all the time, reacts the moment the word ends (the wake chime plays
mid-sentence), and costs almost no CPU. Without training, Sparky still works: it finds its name in the
speech-recognition transcript, which is just slower and a little less reliable.

## Why a few recordings are enough

There are two kinds of "training" in speech, and this is the cheap kind.

1. A general-purpose speech-feature network (Google's `speech_embedding`, as packaged by the openWakeWord
   project; two small ONNX files that `./install.sh` downloads) turns every 80 ms of audio into 96 numbers.
   It was trained by others on a huge amount of real speech and is never changed here.
2. A very small classifier (logistic regression) looks at the last second of those numbers and answers
   "did the word just end?". Only this part is trained, from your recordings: about 14 clips of the word,
   15 seconds of you talking about anything, and 10 seconds of the room. Each clip is stretched, scaled and mixed
   into the room noise a few dozen ways, so 14 recordings become several hundred examples. Training takes under a
   minute on a CPU.

Because it learns *your* voice and *your room*, it is also a little less likely to fire for other people and for
noise, but it is **not speaker verification** and not a security feature.

## Recording

**Top bar → Sparky → Voice training → Record both words (recommended)**, or `sparky train sparky stop`. Sparky stops listening to everything else
itself, leads the session aloud and shows progress in a panel:

1. For each word: six times normally, four times quietly, four times from where you usually sit or stand. Say it
   right after each tick.
2. Fifteen seconds of ordinary talking (what you are working on; anything).
3. Ten seconds of silence, so it hears the room.
4. A live check: say the word a few times, then talk about something else; it reports how many it caught and how
   many false triggers there were.

Do it in the conditions you will really use it in (the room, the distance, the background noise). Recordings are
kept in `~/.local/share/sparky/wake-data/<word>/`, so retraining never needs re-recording. **Every run trains all
words together**: a word that has never heard the others as "not me" fires on them and on ordinary speech.

If the microphone hears nothing four times in a row the session stops and tells you.

## Learning from mistakes

Whenever a detector fires, Sparky checks it against what speech recognition heard a moment later. Hits that were
right are kept as extra examples of your voice in real conditions; hits that were wrong are kept as "not this".
Choose **Retrain from my room** (it shows how many clips are waiting) to learn from them. New models take effect
immediately, with no restart.

## Moving to another room or another person

Recordings accumulate, they are not replaced. Record again in the new room (or have a second person record) and
the models learn both. To start completely fresh, delete `~/.local/share/sparky/wake-data/` and
`~/.local/share/sparky/wake-models/`, then record again. Nothing is shipped in this repository: a fresh install
starts untrained, and everything you record stays on your machine.

## Tuning

| Setting | Effect |
|---|---|
| `min_loudness` (default 50) | The quietest voice it notices when it is quiet. Lower hears you from further away; higher ignores distant voices. |
| `min_loudness_speaking` (150) | The same, while Sparky is talking, kept above the leak of its own voice. |
| `skip_room_talk` (true) | While idle, do not transcribe speech that sounds nothing like the name. Saves most of the CPU in a noisy room. |
| `wake_model` (true) | Use the trained detectors at all. |

## Limits

English words only (the feature network is language-agnostic, but the wake-word spelling list and the speech
models are English). Two words are active, "sparky" and "stop": every extra word is another chance to fire by
mistake, and an earlier version that also had "hang on" and "go on" was less predictable without being more useful. The detector threshold is fixed (0.95 for the name, which also learns made-up noises, and 0.8 for "stop") with two
consecutive frames; measured false triggers on its own training audio were zero, but the long-run rate in your
room is something only you can tell, which is what the mistake-keeping is for.
