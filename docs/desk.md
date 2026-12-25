# desk: desktop control for agents

`desk` lets an agent see and drive the GNOME Wayland desktop: screenshots, a numbered accessibility tree with
true screen coordinates, mouse, keyboard, clipboard and window management, all from one command-line tool.
Sparky uses it as a Claude Code skill (`skill/desk/SKILL.md`, symlinked into `~/.claude/skills` by the
installer), but it is useful on its own. `desk --help` lists every command, `desk doctor` checks the setup.

```sh
desk windows                      # what is open, focused, where
desk tree -w nautilus --grep Open # the elements of a window, numbered, with positions
desk click 14                     # act on element 14 (or `desk click X Y`)
desk type "hello" -w gedit        # type into a window
desk shot -w firefox --marks      # a screenshot with the numbered legend
```

The skill teaches an agent a loop that avoids pictures where it can: ask the shell, then the accessibility
tree, and only take a screenshot when the tree is empty. It also carries a small knowledge base
(`skill/desk/kb/`) of per-application and per-toolkit notes that agents read before driving an app and add to
when they learn something new.

## Install

Part of `./install.sh` (skip with `--no-desk`). It links `bin/desk` onto your PATH, the shell extension into
`~/.local/share/gnome-shell/extensions`, the skill into `~/.claude/skills`, and turns on toolkit
accessibility. It needs `python3-gi`, Pillow, `gir1.2-atspi-2.0` and GStreamer's PipeWire plugin; on a stock
Ubuntu GNOME desktop that is `sudo apt-get install python3-pil gir1.2-atspi-2.0 gstreamer1.0-pipewire`.

A new shell extension needs one logout/login on Wayland. To load it into the running shell for development,
see [development.md](development.md#loading-an-extension-without-logging-out).

## How it works

| Capability | Mechanism |
|---|---|
| Screen frames, absolute pointer, keys, clipboard | `org.gnome.Mutter.RemoteDesktop` + `ScreenCast` on the session bus (no prompt); frames arrive over PipeWire. One short session per command. (`desk/mutter.py`) |
| Elements, roles, text, semantic actions | AT-SPI2 via `gi.repository.Atspi` (`desk/a11y.py`) |
| Window list, geometry, z-order, focus, activate/move/close | the Desk Bridge shell extension, D-Bus `ai.ironmind.Desk` at `/ai/ironmind/Desk` on `org.gnome.Shell` (`extension/desk@iron-mind.ai`) |
| Marks on screenshots | Pillow (`desk/shot.py`) |

Wayland clients do not know where their windows are, so accessibility positions are window-relative;
`a11y.Origin` adds the compositor's origin for the window. Everything the CLI prints or accepts is in logical
screen pixels.

## Quirks worked around

- **GTK4 loses ancestor padding** in reported positions (it sums parent-relative bounds as if relative to
  border boxes), and its hit-test has the same error, so there is no ground truth to query. `a11y.snapshot`
  infers padding where children span their container with a small even gap, and element clicks aim slightly
  down-right of centre. Start-packed lists and grids keep a residual offset (about 6 px in libadwaita sidebars).
- **GTK4 reports every screen position as (0,0)**: only `CoordType.WINDOW` is usable for Wayland clients. X11
  clients use `SCREEN`.
- **Stream coordinates are physical pixels** under fractional scaling: pointer targets are multiplied by the
  monitor scale.
- **Keycodes are layout-dependent**: `desk type` switches to the `us` input source for the duration and
  restores it, or pastes when text is not US-typable. Terminals get Ctrl+Shift+V.
- A person moving the mouse mid-click would redirect it: the pointer position is confirmed through the shell
  before the button goes down.

## Not yet verified

X11/XWayland clients (coordinate scale is derived, never exercised), multi-monitor layouts, Qt applications,
the lock screen and polkit prompts.

## Safety

`desk` can click and type anywhere you can. It has no confirmation step and no kill switch by design: it is a
tool for an agent you already trust with your session. The keyboard goes to whatever has focus, so always pass
`-w WINDOW` to `type` and `key`.
