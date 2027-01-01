# Bambu Studio (wm_class BambuStudio), wxWidgets, X11 client, user Flatpak

Verified 2026-12-24.

- Launch: `gtk-launch com.bambulab.BambuStudio` (user-level Flatpak: its desktop file is under `~/.local/share/flatpak/exports/share/applications`). A splash window appears first; the main window, titled after the project ("Untitled"), takes about 10 s. Wait, then `desk win activate BambuStudio`.
- No accessibility tree (sandboxed; libatspi prints a harmless `dbind-WARNING` about its socket). Drive it with `desk shot -w BambuStudio` and `--img` coordinates; pointer, typing, scroll and Escape all work.
- Home tab: left sidebar Library / Recently Opened / Online Models / MakerLab; the "Search online models" box at the top searches MakerWorld. Click it, `desk type -w BambuStudio "QUERY" --enter`, results load in about 5 s.
- Results grid: sort links (Relevance, Downloads, Trending, Likes, Newest) above it. Clicking a card opens a detail panel over the grid: title, author, print-profile list on the right (already filtered to the user's printer), description and reviews below, "Download and Open" bottom-right. Scroll the panel with `desk scroll --img X Y --dy N`. "See More" expands the profile list. Escape closes the panel.
- Hovering a print profile pops up its details (nozzle diameter, layer height, plates, time): useful for checking a profile without opening it.
- Not tried: Download and Open, the Prepare/Preview tabs, slicing, sending to the printer.

Verified 2026-12-30 (X2D, AppImage build 02.09.02.65 from ~/Applications):
- Filament preset dropdown: the Bambu/Generic submenu did not open on hover; click the row, move the pointer within it, press Return.
- ctrl+r slices the plate, ctrl+s opens Save As (GTK dialog, defaults to the model's folder).
- One filament goes to the main nozzle by default. To use the auxiliary: after slicing, "Regroup filament" > Custom > drag the chip to Auxiliary Extruder > OK > slice again.
- Printer list (Device tab > "No printer") stays empty while signed out (Home tab shows "Login/Register"), even with a cloud-bound X2D announcing itself on the LAN (SSDP on UDP 1990, "DevConnect: cloud"). Sign-in by the user is needed (2026-12-30).
- X2D Device tab (2026-12-30): right filament panel = auxiliary "Ext" spool; the small spool icons above the left panel switch between AMS and the main-side Ext. An Ext spool's material is a stored setting (pencil icon), so check it after a spool swap.
- Sending a print (verified 2026-12-30, X2D): "Print plate" top-right > "Send print job" dialog > Send; a filament advisory then opens "Pre-print check" (Continue printing). The app switches to the Device tab, which shows progress within about 45 s.
- Opened from an existing .3mf, use ctrl+shift+s for Save As (verified 2026-12-30); ctrl+s would presumably save over it (not tried). The saved project holds no G-code, so re-slice after reopening to see the time.
- "Print plate" exists only on Prepare/Preview, not on Device. Live camera: click the play button on the Device tab image; "Live" appears within 20 s (verified 2026-12-30).

Verified 2027-01-01 (AppImage): opening two STLs as arguments asks "Load these files as a single object with multiple parts?" (No keeps them separate). They load on top of each other; toolbar Arrange icon > Arrange button separates them.
- Verified 2027-01-01 (AppImage): filament submenu opened by clicking the "Bambu" row, then moving the pointer a few px; clicking the entry (e.g. PLA Matte) selected it. Top view is ctrl+1.
- Verified 2027-01-01: on the Preview tab with Process > Objects showing, ctrl+s opened no Save dialog on an unsaved project; the toolbar floppy icon (next to File) did, after about 5 s.
