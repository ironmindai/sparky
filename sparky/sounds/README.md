# Sound effects

Sparky ships with simple built-in tones (a two-note wake chime, a short "powering down" glide) and **no sound
files**: generated audio would carry its generator's terms, so you make your own.

Put your own files in **`~/.local/share/sparky/sounds/`** (they survive updates and work on any machine you copy that folder to), or in this folder. Any `NAME.raw` (22,050 Hz, mono, signed 16-bit little-endian) can be chosen in the settings:

- `wake_sound`: when it hears its name (`""` = the built-in chime)
- `working_sound`: a quiet loop while it thinks about a long task (`""` = silence)
- `dormant_sound`: when it goes back to waiting (`drop`, `glide` and `spin` are built in)

`tools/make-sounds.py` generates a set from the prompts in `prompts.json` with ElevenLabs sound generation
(bring your own API key and check their terms for the results). Edit `prompts.json` to describe the sounds you
want. Then, for example:

    sparky set wake_sound wake-crystal
    sparky set working_sound think-softkeys
    sparky set dormant_sound console

The `.raw` files are ignored by git. To move a set to another machine, copy the folder:

    rsync -a ~/.local/share/sparky/sounds/ othermachine:.local/share/sparky/sounds/
