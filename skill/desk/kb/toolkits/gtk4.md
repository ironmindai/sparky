# GTK4 / libadwaita apps (Files, Settings, Text Editor, Ptyxis ...)

- Verified 2026-12-24 on GTK 4.22: reported positions sit up-left of the truth wherever an ancestor has padding. `desk` corrects header bars exactly; rows in sidebars and lists stay about 6 px high, grid cells up to about 18 px left. Centre clicks still landed on every row, button and cell tried.
- `desk act N` is exact and works on buttons, list rows and toggles: prefer it for small targets.
- Popovers live in the same tree as the window.
- `ctrl+l`-style shortcuts and `desk set N TEXT` on entries both work.
