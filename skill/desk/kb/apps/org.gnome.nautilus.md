# Files (org.gnome.Nautilus), GTK4

Verified 2026-12-24.

- Launch: `nautilus --new-window PATH &`. The window title is the current folder name, which makes navigation easy to confirm with `desk windows`.
- Go to a path: `desk key -w nautilus ctrl+l`, `desk type -w nautilus /some/path --enter`.
- Sidebar entries are `list item`s named by target: "/home/USER/Downloads", "Open Trash", "Recent Files". Grep by path.
- Folder contents are `table cell`s named "NAME. Folder" or by file name. `desk click N --double` opens.
- Header buttons "Back"/"Forward" respond to `desk act N`.
- The location entry is `--role text`; `desk set N PATH` then `Return` also navigates.
