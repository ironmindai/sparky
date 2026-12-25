# GNOME Shell itself (top bar, dock, overview, shell dialogs)

Verified 2026-12-24 on GNOME 50. It is not a window: use `desk tree --app gnome-shell`.

- Positions are true screen coordinates. Dock launchers are `button`s named by app; "Activities" and "Show Apps" are toggle buttons; the system menu is `menu "System"`.
- `desk key super` opens the overview; typing there searches apps; `Return` launches the first hit.
- `desk key alt+F2` opens the Run dialog (`r` restarts nothing on Wayland; `lg` opens Looking Glass).
- No window has focus while the overview or a shell dialog is up, so use `desk key`/`desk type` without `-w`.
