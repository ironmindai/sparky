# The radio's own style

The look of the on-screen radio: the dashboard set of a 1950s American cruiser, coloured with the IronMind palette.
Only the colours follow the company brand (see [brandbook.md](brandbook.md)); the shapes, materials and type are the
radio's own and should not be carried into company-branded screens.

Source: `sparky/radioview.py` (drawing), `sparky/radio.py` (layout and controls), `sparky/radioapp.py` (window);
`tools/radio-render.py OUTDIR` renders it to PNG.

## Idea

A solid, physical, skeuomorphic appliance: chrome, near-black lacquer, an amber lit dial, knurled knobs, dark piano
keys. Nothing behind it shows through. Depth, reflections and lamps are the point.

## Colour

| Material | Values |
|---|---|
| Chrome (top to bottom bands) | `#FFFFFF` `#C6C6C6` `#F5F5F5` `#929292` `#545454` `#ADADAD` `#EEEEEE` `#A0A0A0` `#626262` |
| Near-black lacquer (top to bottom) | `#2A2A2A` `#1C1C1C` `#161616` `#0E0E0E` |
| Lit dial (centre to edge) | `#FFD3A8` `#FBAE68` `#E87C2E` `#7C3C10` |
| Unlit dial | `#A58A74` `#80654F` `#33251A` |
| Dark key | `#343434` `#222222` `#181818` `#0E0E0E`; pressed `#1A1A1A` `#121212` `#050505` |
| Song strip | `#0E0E0E` `#1C1C1C` `#161616`, white text |
| Key tray | `#000000` to `#222222` |
| `AMBER`, `RED` (lamps, hover, dwell, pointers) | `#E87C2E`, IronMind's amber |
| `CREAM`, `WHITE` (lettering on dark, needle) | `#FFFFFF` |
| `INK` (lettering on the dial and chrome) | `#0E0E0E` |

The flags keep their national colours.

### The earlier retro palette

Oxblood lacquer, cream and ivory, lamp amber `#FFAD38`. The whole drawing module with those colours is kept in
`sparky/radioview_retro.py`; nothing imports it. To go back, copy
it over `sparky/radioview.py`, then reopen the radio.

## Type

| Constant | Family | Use |
|---|---|---|
| `SERIF` | C059 | Station names, dial scale, key legends, song |
| `SCRIPT` | Z003 | The "Sparky" nameplate |
| `SANS` | URW Gothic | Captions, state, small names; "DE LUXE" is spaced out |

These are the URW base35 system fonts; none is bundled. Sizes are in the set's 1000 × 556 units: nameplate 52,
station up to 46 (shrinks to fit), preset legend up to 31, song 27, frequency 16, captions 12.5–13.5.

## Shape and layout

- Canvas 1000 × 556, default window width 780 px (`radio_size`), undecorated, always on top, default bottom left.
- Corners are generous: outer shell 58, face 46, dial bezel 34, glass 24, tray 22, keys 12, captions 18.
- Three flag buttons top left, nameplate and chrome speed lines top centre, round red OFF top right.
- A knob on each side over chrome speaker slats (volume left with 11 amber jewels, tuning right).
- The dial in the middle; along the bottom, PLAY · STOP and six numbered preset keys.

## Effects

- Chrome: banded vertical gradient, dark seam, inner white highlight (`chrome()`).
- Soft shadows built from stacked translucent rounded rectangles (`shadow()`).
- Glossy sweep on the lacquer and the dial glass; radial lamp glows behind the dial and around lit lamps.
- Screws, 96-tooth knurled knobs with a spun face and a dark cap.

## Behaviour

- The tuning needle eases to the station (time constant 0.12 s); a pushed key sits 5 units lower and darker, with a
  flash of about 0.35 s.
- Long titles scroll at 55 units/s after a 2.5 s rest; right to left for Hebrew.
- Dwell pointing (`radio_dwell`, 0.8 s): amber rim with a countdown bar, or an arc round a knob or the power button.
  Fingertips are glowing dots with a progress ring; the hand is drawn as a faint skeleton.
