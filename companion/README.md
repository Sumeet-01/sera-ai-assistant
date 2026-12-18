# DONNA Companion (macOS)

Tiny native menu-bar app that gives DONNA the Hex superpower a browser
tab cannot have: a **global Option (⌥) key** and **paste-at-cursor in
any app**.

## What it does
- **Default mode — talk to DONNA:** press ⌥ → pill + mic opens instantly
  (owner verdict is cached locally, refreshed in the background) →
  speak → release → command goes straight to DONNA, reply spoken aloud.
- **Dictation mode (menu toggle "⌥ Mode: Dictate"):** hold ⌥ → speak →
  release → text is pasted where your cursor is (Chrome search box,
  Mail, Slack, editor — anywhere), via clipboard + simulated ⌘V.
  Your previous clipboard contents are restored afterwards.
- **Double-tap ⌥** (either mode) → toggle-talk: speak, tap ⌥ again to send.
- **Esc-equivalent**: a quick tap⌥⌥⌥… just release fast — a very short
  (<150ms) press with no speech transcribes to nothing and pastes
  nothing. (Dictation debounce: quick taps wait 420ms so a second tap
  can convert to talk mode; holds >420ms paste immediately on release.)
- **Owner-lock**: before recording anything it asks the local backend
  `GET /api/v1/owner-face/status`. Unless you are enrolled *and* were
  face-verified by the browser app within the last 60 seconds, it
  records nothing and flashes the pill red. A stranger holding ⌥ gets
  no paste.

## Build & run (recommended: .app bundle)
```bash
cd companion
./build-app.sh                          # builds + ad-hoc signs build/DonnaCompanion.app
open build/DonnaCompanion.app            # menu-bar app "DONNA ⌥", listens for ⌥ globally
build/DonnaCompanion.app/Contents/MacOS/DonnaCompanion --check
# ^ prints {accessibility_trusted, enrolled, owner_recently_seen, backend} JSON and exits
```
The .app bundle gives the companion a stable identity (`com.donna.companion`)
so the Accessibility grant survives rebuilds. Grants are per-bundle:
if you rebuild, re-check the toggle in System Settings.

Raw binary (dev only):
```bash
swift build -c release
.build/release/DonnaCompanion            # menu-bar app, listens for ⌥
.build/release/DonnaCompanion --check    # prints {accessibility_trusted, enrolled, backend} JSON and exits
```

## Permissions (one-time, like Hex's first run)
1. **Accessibility** — System Settings → Privacy & Security →
   Accessibility → enable DonnaCompanion. Required for the global ⌥
   listener and ⌘V paste. The app prompts for this on first launch.
2. **Microphone** — macOS will ask when you first dictate; allow it.
   The mic is open only while the pill is visible.

## Config (env)
- `DONNA_BACKEND_URL` (default `http://localhost:8000`)
- `DONNA_API_TOKEN` (only if the backend was started with one)

## Honest limitations
- Paste uses clipboard + ⌘V, so apps that block synthetic keystrokes
  or secure fields (password inputs) will not receive text — same
  class of limitation as other dictation tools.
- `--check` verifies trust/enrollment/backend, but a real global-key
  test needs the Accessibility grant + a running backend + an enrolled,
  recently-recognized owner (browser chat screen open with camera on).
- This binary is unsigned (local dev build). For distribution, sign &
  notarize with a Developer ID and ship a `.app` bundle.
