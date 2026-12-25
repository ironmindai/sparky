# Playbook: when something does not work

Work down the ladder; each rung costs more and assumes less about the app.

| Symptom | Try |
|---|---|
| `desk click N` did nothing | `desk act N` (no pointer involved). Then look again: the UI may have changed without you noticing. |
| `desk act N` says "no actions" | `desk click N`; for text fields `desk set N TEXT`, or `desk focus N` then `desk type`. |
| Click landed on a neighbour | The toolkit's positions are off (see toolkit notes). Use `act`, or take `desk shot -w APP` and click by `--img` pixels. |
| "the UI changed since the last snapshot" | Expected: numbers are per snapshot. Run `desk tree`/`desk shot --marks` again and use the new numbers. |
| Element missing from the tree | `desk tree --grep NAME`, then `--all` (anonymous containers) and `--max 800`. Still missing: it is custom-drawn, click by pixels. |
| Tree is empty | The app publishes nothing. `desk shot -w APP`, then `desk click --img X Y`. |
| Menu/popover items have nonsense positions | They are relative to the popover. `desk act N`. Or open the menu and navigate with `desk key Down Return`. |
| Typed text went nowhere or to the wrong app | Focus. Use `-w WIN`; click the field first; confirm with `desk tree --role text` that it shows `[focused]`. |
| A dialog blocks the window | It is its own window: `desk windows` shows it as `[modal_dialog]`; `desk tree -w ID`, then `desk act` its button. |
| Screenshot shows another app | The window is covered: `desk win activate WIN && desk shot -w WIN`. |
| Unsure what a tool or gesture does | Try it once on something harmless, screenshot, and undo (`desk key -w WIN ctrl+z`). Then write down what you learned. |
| Cannot find an installed app | Search every directory in `$XDG_DATA_DIRS` plus `~/.local/share` for `applications/*.desktop` by `Name=`, not just binaries on PATH: Flatpaks (system and per-user) and Snaps live there. The dock (`desk tree --app gnome-shell --role button`) and `gsettings get org.gnome.shell favorite-apps` list pinned apps. |
| Nothing responds at all | `desk doctor`. |

Keyboard is often the most reliable path through an unfamiliar app: `alt+LETTER` mnemonics, `Tab`/`shift+Tab`, `Return`, `Escape`, `F10` for the menu.
