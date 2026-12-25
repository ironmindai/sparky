# Ptyxis (terminal)

- Verified 2026-12-25: `desk tree -w Ptyxis` exposes one `terminal` element whose text is only the last few lines; to read a full screen of output use `desk shot -w Ptyxis`.
- Verified 2026-12-25: `desk type "text" -w Ptyxis --enter` submits a prompt to a Claude Code session running in the terminal. Dim text already in its prompt box is a suggestion, not typed input, and typing replaces it.
