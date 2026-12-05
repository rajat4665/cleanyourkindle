# Playbook for coding assistants

You are helping someone jailbreak and customise **their own** Kindle with `./ckindle`.
Work on the real device, one step at a time, and tell the user exactly what to tap on the Kindle
whenever a step needs them. Ask before anything that erases data.

## Ground rules
- **Airplane mode first.** Until `block-updates` has run, an Amazon OTA update can patch the exploit.
- **Never remove DRM.** `ckindle add` skips DRM-protected files on purpose. Don't work around it.
- **Back up before LanguageBreak**: it erases the device. `ckindle jailbreak` does this itself.
- Exploit ceilings change. Before jailbreaking, open https://kindlemodding.org/jailbreaking/ and
  confirm the method `ckindle detect` picked still supports the user's firmware.
- KUAL and MRPI are only published on MobileRead. Don't scrape them: ask the user to download them
  into `~/.cleanyourkindle/downloads/manual/` (the tool prints the link).

## Flow
1. `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
2. `./ckindle detect --model pw4 --firmware 5.16.2.1.1` (user reads both from
   Settings > Device Options > Device Info). Models: pw3 pw4 pw5 pw6 basic oasis scribe.
3. Plug in over USB. PW4 and older mount at `/Volumes/Kindle`. PW5+ are MTP-only on macOS:
   use OpenMTP to copy the staged files, or `--via ssh` once jailbroken.
4. `./ckindle block-updates` then `./ckindle jailbreak` (WinterBreak if supported, else LanguageBreak).
   Walk the user through the on-device steps it prints. WinterBreak needs Wi-Fi and a registered Kindle;
   turn Airplane mode off only for that step.
5. `./ckindle setup` stages the hotfix, KUAL, MRPI and the right KOReader build
   (`kindlepw2` below 5.16.3, `kindlehf` from 5.16.3 on). The user installs the hotfix via
   Settings > Update Your Kindle and runs the "Run Hotfix" booklet once.
6. Wi-Fi: in KOReader, Tools > More tools > SSH server > "Login without password" + Start.
   Then `./ckindle connect <kindle-ip>` (port 2222). From then on everything works without the cable.
7. Books: `./ckindle add ~/Downloads/book.epub ~/Manga/OnePiece/` — manga is optimised with KCC
   (`pip install kindlecomicconverter`). `--ltr` for western comics, `--stock` for the Amazon reader.
8. Dashboard: edit `dashboard/dashboard.toml`, check `./ckindle dashboard --preview`
   (`dashboard/preview.png`, open it and look), then `./ckindle dashboard` to send it.
9. `./ckindle doctor` to verify. `./ckindle restore` undoes this tool's changes.

## Layout
- `cleanyourkindle/firmware.py` – version parsing, which jailbreak, which KOReader build, screen sizes
- `cleanyourkindle/device.py` – USB / SSH transports, saved state (`~/.cleanyourkindle/state.json`)
- `cleanyourkindle/ops.py` – backup, OTA block, jailbreak staging, setup, restore
- `cleanyourkindle/books.py` – book/manga import, DRM check, KCC/Calibre conversion
- `cleanyourkindle/dashboard.py` – widget renderer; add a widget by writing `w_<name>` and adding it to `WIDGETS`
- `kual/cleanyourkindle/` – on-device KUAL menu (shell, busybox only)
- `koreader/patches/2-cleanyourkindle-ui.lua` – KOReader home-screen defaults
- Tests: `.venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest -q tests` (CI runs them on macOS + Linux; tests set `CKINDLE_HOME` so they never touch `~/.cleanyourkindle`)
