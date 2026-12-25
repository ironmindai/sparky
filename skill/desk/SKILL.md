---
name: desk
description: See and control the GNOME desktop on this machine (any GUI app, the shell, dialogs) with the `desk` CLI - screenshots, numbered accessibility trees, mouse, keyboard, clipboard and window management. Use when a task needs a desktop application rather than the terminal - "click", "open the app and...", "what's on my screen", GUI settings, native dialogs, installers, anything with no CLI or API. Not for web pages in Chrome when the Chrome extension tools are available, and not when a shell command, D-Bus call or config file does the job.
---

# desk: drive the desktop

`desk` is on PATH (installed from the Sparky repository checkout). It talks to GNOME Shell on Wayland directly; there is nothing to start. Run `desk doctor` if anything misbehaves.

Prefer, in this order: a shell command > `desk act`/`desk set` (semantic, no pointer) > `desk click N` (element number) > `desk click X Y` (pixels from a screenshot). For web pages use the Chrome browser tools when you have them.

## The loop: text first, pixels only when needed

Reading a screenshot is the slowest thing you can do. Most tasks need none.

1. **Can the shell do it?** `nautilus --select FILE`, `gtk-launch`, `gsettings`, `xdg-open`, `wpctl`, `playerctl`. Then you are done.
2. **Look with text.** `desk windows` says what is open and focused. `desk tree -w APP` lists the window's elements with numbers, names and positions; add `--grep TEXT` to find one thing. This is the programmatic view of the screen, and it is enough to click, type and verify.
3. **Act** on a number: `desk act 14` (exact, no pointer), `desk click 14`, `desk set 14 "text"`.
4. **Verify with text** too: the window title in `desk windows`, or `desk tree --grep`.
5. **Take a screenshot only when** the tree is empty (video players, games, canvases, remote desktops), or the question is about what something looks like. Then `desk shot -w APP --marks` gives the picture plus the numbered legend in one go, and `desk click --img X Y` clicks by pixels.

Numbers belong to the latest `tree`/`shot --marks` only and go stale when the UI changes. A stale number is refused with an error, never misfired.

## Commands

| See | |
|---|---|
| `desk windows` | all windows, top-most first, `*` = focused, with id and geometry |
| `desk tree [-w WIN] [--grep TEXT] [--role ROLE]` | numbered elements with screen rects |
| `desk tree --app gnome-shell` | top bar, dock, overview, shell dialogs |
| `desk shot [-w [WIN]] [--marks] [-o PATH]` | screenshot; `-w` crops to a window |
| `desk clip`, `desk pointer` | clipboard text, pointer position |

| Act | |
|---|---|
| `desk click N` / `desk click X Y` | `--double`, `-b right`, `--mods ctrl` |
| `desk act N [ACTION]` | the element's own action; `--list` shows them |
| `desk set N TEXT` | replace a text field's contents directly |
| `desk type TEXT [-w WIN] [--enter]` | types into the focused widget; any Unicode |
| `desk key ctrl+l Return alt+F4 [-w WIN]` | combos, pressed in order |
| `desk scroll [N \| X Y] --dy 3` | wheel notches, positive = down |
| `desk drag A B`, `desk move N` | each end is a number or `X,Y`; straight line |
| `desk stroke X,Y X,Y ...` | freehand path in one press; `-` reads points from stdin, blank line = pen up |
| `desk win activate\|close\|maximize\|minimize\|move WIN [X Y [W H]]` | window management |
| `desk wait -w WIN [--text T] [--gone]` | block until it appears or goes |

`WIN` is a window id or any text from its title or class (`-w nautilus`). With no `-w`, commands use the focused window.

## Rules that prevent mistakes

- **Keyboard input goes to whatever has focus.** Always pass `-w WIN` to `type` and `key` (it activates that window first and fails if it is missing), or chain `desk win activate X && desk type ...` with `&&`, never `;`.
- **Coordinates are logical screen pixels** (1920x1200 here), the same numbers `tree` and `windows` print. Screenshot pixels differ when the image is scaled or cropped: the second output line of `shot` gives the mapping, or pass `--img` to click in image pixels of the last shot.
- **The user may be using the machine.** Activating a window steals their focus; say what you are about to drive, and put focus back when done if you moved it.
- **Launch apps from the shell** (`gtk-launch org.gnome.Nautilus`, or the binary with `&`), then `desk wait -w NAME`.
- An **empty tree** means the app publishes no accessibility data (Chrome and Electron without `--force-renderer-accessibility`, games, remote-desktop viewers, Wine). Fall back to `desk shot -w APP` and `desk click X Y`.
- After anything that animates (maximize, dialogs opening) look again before acting; `desk win` already waits for geometry to settle.

## Knowledge base: read before, write after

What earlier sessions learned about specific apps and toolkits lives in `kb/` next to this file. It is how you avoid re-discovering quirks.

- **Before driving an app:** `desk notes -w APP` prints the notes for that app and for its toolkit, or tells you where to start them. (`desk tree` and `desk shot --marks` remind you when notes exist.)
- **When stuck:** read `kb/playbook.md`, a symptom-to-workaround ladder. Being blocked on the first approach is normal; switch rung rather than retry.
- **After overcoming something new, write it down** before you finish: app behaviour in `kb/apps/<wm_class>.md` (the path `desk notes` prints), toolkit-wide behaviour in `kb/toolkits/`, a new general workaround as a row in the playbook. Record only what you verified, with the date, and mark anything not tried as such. Fix or delete a note that turns out wrong.

## Known limits

Toolkit-specific limits are in `kb/toolkits/`. Beyond those:

- X11 (XWayland) apps: pointer, keyboard and screenshots are verified (Bambu Studio); element coordinates from an X11 app's tree are not, as none has exposed a tree yet.
- Untested so far: Qt apps, multi-monitor layouts, the lock screen and system password (polkit) prompts. Check the first click with a screenshot.
