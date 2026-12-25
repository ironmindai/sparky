# Chromium / Chrome / Electron apps

- Verified 2026-12-24: Chrome publishes a window frame with no elements, so `desk tree` is empty.
- For web pages you open yourself, use the Chrome extension tools instead of `desk` (verified 2026-12-25 headless: new tab, navigate, read page text, close, 9 s in all).
- Verified 2026-12-25: the Chrome extension tools only see tabs in the session's own tab group. A tab the user already has open (a film, a page they are looking at) is invisible to them: `tabs_context_mcp` reports no tab group. Drive those with `desk`; do not reopen the page in a new tab, which for a streaming site starts a second stream.
- For Electron apps, or Chrome's own UI: `desk shot -w APP` and `desk click --img X Y`, plus keyboard shortcuts.
- Unverified: starting the app with `--force-renderer-accessibility` should make it publish a full tree.
