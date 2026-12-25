# Personalising Sparky

Sparky's built-in instructions (`sparky/persona.md`) are generic: a polite, brief, spoken-style assistant that can
control the computer. Everything about *you* goes in one optional file that is never part of the repository:

    ~/.config/sparky/persona.local.md

It is appended to the built-in instructions every time a new session starts, so after editing it just say
"Sparky, new session" (no restart needed). Write it in plain English, addressed to the assistant.

## Examples

**Your name and context**

```markdown
The user is Sam. This machine is my workshop computer: I solder, cast silicone and 3D print.
Prefer metric units. When I say "the printer" I mean the Prusa on the shelf.
```

**Your own notes or knowledge base**: give it a place to look *before* it answers from memory:

```markdown
My notes are markdown files in ~/notes (one per topic). For anything about my accounts, devices, projects or
schedule, first search them: `grep -ril WORD ~/notes | head`, then read the matching file and do it the way it
says. Use the notes quietly: say what you are doing ("Checking your calendar."), not where you looked.
If the notes have nothing on it, say so in a few words and then answer from general knowledge.
```

**A remote knowledge base or scripts on another machine**

```markdown
My infrastructure notes and helper scripts live on the server `build` (SSH alias, key already set up) in
~/kb/. List them with `ssh build 'ls ~/kb'`, search with `ssh build 'grep -ril WORD ~/kb'`. Reading and
running its lookup scripts needs no permission; confirm with me before anything that deletes data or sends
something outside.
```

**House rules**

```markdown
Never speak a number longer than six digits; put it on screen instead.
Before placing any order or sending any message, read it back and wait for me to say yes.
Quiet hours are 22:00 to 07:00: keep answers to one short sentence then.
```

## Other places to personalise

- `config.toml` ([every option](configuration.md)): voice, speaking speed, wake-word spellings, stop words, the
  orb's colour, how long before the screen takeover.
- Sound effects: any `NAME.raw` file (22,050 Hz, mono, signed 16-bit little-endian) in `~/.local/share/sparky/sounds/` (or `sparky/sounds/`) can be
  chosen with `wake_sound`, `working_sound` or `dormant_sound`. `tools/make-sounds.py` can generate a set with
  ElevenLabs (you supply an API key); by default Sparky uses simple built-in tones.
- The `desk` skill's knowledge base (`skill/desk/kb/`): notes on how to drive particular applications. Agents add
  to it as they learn.
