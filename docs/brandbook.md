# IronMind AI brandbook

The company brand, as the website applies it, with notes for an on-screen desktop UI. The radio's look is a
separate thing, described in [radio-brandbook.md](radio-brandbook.md); nothing there is part of this brand.

This is the public subset: what the sessions viewer and the radio's colours are built from. It is taken from the
company website (<https://iron-mind.ai>). Sections marked **Adaptation** are recommendations for this project, not
company rules.

## Character

Dark, restrained, technical. Near-black surfaces, white condensed capitals, one amber accent, sharp corners,
flat. "No noise, no decoration for its own sake." There is **no light mode**.

## Colour

| Token | Value | Use |
|---|---|---|
| `bg-primary` | `#0E0E0E` | Page or window background |
| `bg-surface` | `#161616` | Cards, header bar, footer, panels |
| `bg-elevated` | `#1C1C1C` | Hover, inputs, code, raised blocks |
| `accent` (Iron Amber) | `#E87C2E` | The one accent |
| `accent-hover` | `#F08C3E` | Accent under the pointer |
| `accent-subtle` | `rgba(232,124,46,0.12)` | Tint behind ghost buttons and tags |
| `text-primary` | `#FFFFFF` | Headings, main text |
| `text-secondary` | `#E8EAED` | Body copy, sublines |
| `text-muted` | `#888888` | Metadata, nav links, placeholders |
| `border` | `rgba(255,255,255,0.08)` | Hairlines, 1 px |
| `border-hover` | `rgba(255,255,255,0.16)` | Hairlines under the pointer |

Status colours, used sparingly: error `#E05252` (invalid field border `#C0392B`); admin success `#22C55E`, fall
`#EF4444`; code strings `#7ECA9C`. Footer legal text is `#B0B0B0`.

**The amber rule.** At most about 10 % of any screen. Amber is for: the single primary button, the active or hover
underline, section numbers, icon accents, focus rings, a short accent line under a hero headline. Never for large
fills, body text, card borders or dividers, decoration, or a second button competing with the first.

## Type

| Role | Family | Weights |
|---|---|---|
| Display | Barlow Condensed | 700 |
| Body and UI | DM Sans | 300, 400, 500 |
| Code, times, figures | JetBrains Mono | 400 |

Web scale (desktop / mobile, px):

| Element | Family, weight | Size | Case, tracking, leading |
|---|---|---|---|
| Hero H1 | Barlow 700 | 80 / 48 | capitals, 0.02em, 1.05 |
| Section H2 | Barlow 700 | 48 / 32 | capitals, 0.04em, 1.05 |
| H3, card title | DM 500 | 22–26 / 20 | sentence case |
| Body large | DM 400 | 18 / 16 | 1.7, `text-secondary` |
| Body | DM 400 | 16 | 1.6 |
| Small | DM 300 | 15 / 14 | muted |
| Nav link | DM 400 | 13 | capitals, 0.1em |
| Button, form label | DM 500 | 13 | capitals, 0.1em |
| Section number ("01") | Barlow 700 | 14 | 0.05em, amber |
| Tag | DM 400 | 11 | capitals, 0.08em |
| Code | JetBrains 400 | 14 | |

### Font files

All three are under the SIL Open Font License 1.1, which allows bundling with the licence text, so full desktop
TTFs are in the repo, fetched from [google/fonts](https://github.com/google/fonts/tree/main/ofl):

- `assets/fonts/barlowcondensed/BarlowCondensed-Bold.ttf`
- `assets/fonts/dmsans/DMSans[opsz,wght].ttf` (variable)
- `assets/fonts/jetbrainsmono/JetBrainsMono[wght].ttf` (variable)

Each folder has its `OFL.txt`.

## Logo

The mark is the stacked wordmark **IRON / MIND** in heavy block capitals (an outlined shape, not set in a font).

- Colour: pure white or pure black only. No amber, shadow, glow, gradient or distortion, and no tagline under it.
- Clear space: the cap height of the "I" on every side. Minimum width: 60 px stacked.
- The sessions viewer reads it from `~/Documents/IronMind-brand/logo.svg` (or `$SPARKY_BRAND_DIR`) and does without
  when it is not there.

**The logo is deliberately not in the repo.** This repository is MIT-licensed, which would appear to license the
company mark along with the code. Add it only on an explicit decision, with a note excluding it from the licence.

## Spacing, layout, corners

- Spacing, on an 8 px base: 8, 16, 24, 32, 48, 64, 96, 128. Card padding 32 (24 small), section padding 96.
- Content width at most 1200 px, centred. Header bar 64 px (56 mobile) with a 1 px bottom hairline.
- Corner radius: **3** buttons, inputs, tags; **4** cards and menus; **8** large panels and modals. Circles only
  for round things (avatars, dots, the chat launcher). No pill buttons.

## Effects and motion

- Flat. No gradients on components, no glass or blur.
- Shadows only on things that float: `0 8px 24px rgba(0,0,0,0.4)` for menus, `0 4px 16px rgba(0,0,0,0.4)` for the
  chat launcher. Modal backdrop `rgba(0,0,0,0.75)`, lightbox `0.92`.
- Atmosphere, hero only: a radial amber glow at 4 % opacity fading out by 65 %, and the logo as a huge watermark at
  1.5 % opacity.
- Transitions 150 ms (hover), 200 ms (underline, card), 300 ms ease-out (entry). Entry is a fade with a 12–16 px
  rise, staggered 150 ms. No bounce, lift or scale on hover. Honour reduced motion.

## Components

| Component | Spec |
|---|---|
| Primary button | Amber fill, `#0E0E0E` text, padding 12 × 28, radius 3, DM 500 13 capitals 0.1em; hover brightness 1.08. One per screen |
| Ghost button | Transparent, 1 px amber border, amber text; hover `accent-subtle`. One per section |
| Text link | Muted, white on hover |
| Focus | 2 px amber outline, 2 px offset. Inputs: amber border plus `0 0 0 2px rgba(232,124,46,0.25)` |
| Header / nav | `bg-surface`, bottom hairline; links muted capitals; active is white with a 1 px amber underline |
| Card | `bg-surface`, radius 4, padding 32; hover `bg-elevated` and a 1 px border of `rgba(232,124,46,0.3)` |
| Accent-bar card | 3 px amber bar on the left (stacked lists) or top (grids) |
| Tag | DM 400 11 capitals, muted on `bg-elevated`, hairline, radius 3 |
| Input | `bg-elevated`, hairline, radius 3, DM 15; label above in muted capitals |
| Panel / modal | `bg-surface`, hairline, radius 8 |
| Chat bubbles | Yours: amber with dark text, right. Theirs: `bg-elevated` with hairline, left |
| Icons | Inline line icons, 24 × 24, amber |

## Adaptation: a desktop UI read from a distance

For Cairo/Pango windows such as the sessions viewer, drawn 900 units tall (`sparky/sessionsview.py`). These are
recommendations derived from the rules above, not company rules.

**Surfaces.** Window `#0E0E0E`, opaque, radius 8, 1 px `rgba(255,255,255,0.16)` edge so it separates from a dark
desktop. Header and footer `#161616` with hairlines. Rows are cards: `#161616`, radius 4, 12–16 apart. Drop the
chrome, lacquer, ivory, bevels, reflections, screws and script lettering.

**Type sizes** (drawing units; web sizes are far too small here):

| Role | Style | Size |
|---|---|---|
| Window title | Barlow 700 capitals, 0.02em | 56–64 |
| Row title | DM 500 | 30–34 |
| Conversation text | DM 400, leading 1.5, `#E8EAED` | 28–32 |
| Button label | DM 500 capitals, 0.1em (Barlow 700 at 30+ also works) | 24–28 |
| Metadata, times | DM 400 or JetBrains 400 | 22 minimum |

Do not use DM 300, and do not go below 22.

**Contrast** on `#0E0E0E`: white 19:1, `#E8EAED` 16:1, amber 6.8:1, `#888888` 5.4:1. The muted grey passes on a
monitor at arm's length but fades across a room: use it only for what can be missed,
and `#A6A6A6` (7.9:1) for metadata that matters. Put `#0E0E0E` on amber (6.8:1), never white (2.9:1). The 8 % hairline
is nearly invisible at distance, so separate rows by the surface change and the gap, and use 16 % where a line must
be seen.

**Pointing (fingertip and mouse).** Targets at least 88 units high with 16 between them, larger than web padding.
Under the fingertip: `#1C1C1C` fill with a 3 px amber border. Dwell progress: a 6 px amber bar along the bottom of
the target (or a ring). That is the "active" amber, so keep everything else neutral.

**Amber budget.** One filled amber element at most (the primary action in the current view), plus the hover or
dwell mark, plus small row numbers. Scroll, back and close are neutral: `#1C1C1C`, 16 % border, white label.
Off and close need no red.

**Loading the fonts** without installing them, before the first Pango layout (checked on this machine):

```python
import ctypes
fc = ctypes.CDLL('libfontconfig.so.1')
fc.FcConfigAppFontAddDir.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
for name in ('barlowcondensed', 'dmsans', 'jetbrainsmono'):
    fc.FcConfigAppFontAddDir(None, os.path.join(ROOT, 'assets', 'fonts', name).encode())
```

Write the display face as `'Barlow Condensed, Bold'`, **with the comma**: without it Pango reads "Condensed" as a
width of a family called "Barlow" and falls back to another font. `'DM Sans Medium'` and `'JetBrains Mono'` work as
written. Tracking in Pango is `size × em` (0.1em at 26 is 2.6). Capitals are applied in code (`str.upper()`). They are read
from the checkout, so `install.sh` has nothing to install.

Text in other scripts (Hebrew, for one) is not in these faces; leave Pango's fallback on.
