# Bambu Studio (wm_class BambuStudio), wxWidgets, X11 client, user Flatpak

Verified 2026-12-24.

- Launch: `gtk-launch com.bambulab.BambuStudio` (user-level Flatpak: its desktop file is under `~/.local/share/flatpak/exports/share/applications`). A splash window appears first; the main window, titled after the project ("Untitled"), takes about 10 s. Wait, then `desk win activate BambuStudio`.
- No accessibility tree (sandboxed; libatspi prints a harmless `dbind-WARNING` about its socket). Drive it with `desk shot -w BambuStudio` and `--img` coordinates; pointer, typing, scroll and Escape all work.
- Home tab: left sidebar Library / Recently Opened / Online Models / MakerLab; the "Search online models" box at the top searches MakerWorld. Click it, `desk type -w BambuStudio "QUERY" --enter`, results load in about 5 s.
- Results grid: sort links (Relevance, Downloads, Trending, Likes, Newest) above it. Clicking a card opens a detail panel over the grid: title, author, print-profile list on the right (already filtered to the user's printer), description and reviews below, "Download and Open" bottom-right. Scroll the panel with `desk scroll --img X Y --dy N`. "See More" expands the profile list. Escape closes the panel.
- Hovering a print profile pops up its details (nozzle diameter, layer height, plates, time): useful for checking a profile without opening it.
- Not tried: Download and Open, the Prepare/Preview tabs, slicing, sending to the printer.
