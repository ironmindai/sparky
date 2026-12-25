# GTK3 apps (Drawing, Remmina ...)

- Verified 2026-12-24: element positions in the main window are pixel-exact.
- Popover and dropdown contents report positions relative to the popover, so `desk click N` on them goes to the wrong place. `desk act N` works. The numbers appear only in a tree taken while the popover is open.
- Close a popover with `desk key -w WIN Escape`.
- Seen once: a pointer click on a just-opened modal dialog was ignored, cause unknown. `desk tree -w DIALOG_ID` then `desk act N` on its button worked.
- Unnamed icon-only controls show their tooltip in brackets, e.g. `list item (Shape (Alt+H))`: grep for that text.
