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
- `setup` downloads KUAL (PEKI, github.com/KindleTweaks/PEKI) and MRPI (kindlemodding.org) itself.
  A file the user puts in `~/.cleanyourkindle/downloads/manual/` overrides the download.

## Flow
**Normal case: plain `./ckindle`** (`cleanyourkindle/go.py`) does steps 5-10 in one go and is safe to
re-run. It needs model+firmware recorded and a jailbroken Kindle. The steps below are for first-time
jailbreaks and debugging.

1. `./ckindle status` (the launcher creates `.venv` and installs requirements on first run)
2. `./ckindle detect --model pw4 --firmware 5.16.2.1.1` (user reads both from
   Settings > Device Options > Device Info). Models: pw3 pw4 pw5 pw6 basic oasis scribe.
3. Plug in over USB. PW4 and older mount at `/Volumes/Kindle`. PW5+ are MTP-only on macOS:
   use OpenMTP to copy the staged files, or `--via ssh` once jailbroken.
4. `./ckindle block-updates` then `./ckindle jailbreak` (WinterBreak if supported, else LanguageBreak).
   Prefer `./ckindle jailbreak --guided`: it ejects, waits for the user's tap and replug, then runs `setup`;
   it asks the user a y/N question, so have them run it in their own terminal.
   Walk the user through the on-device steps it prints. WinterBreak needs Wi-Fi and a registered Kindle;
   turn Airplane mode off only for that step.
5. `./ckindle setup` installs KUAL (PEKI: `documents/KUAL.sh` + `KUAL.jar`), MRPI and the right KOReader
   build (`kindlepw2` below 5.16.3, `kindlehf` from 5.16.3 on). After WinterBreak the hotfix is already
   installed, so setup skips it and blocks OTA. After LanguageBreak it stages the hotfix *without* the OTA
   blocker (the hotfix guide requires that); the user runs Settings > Update Your Kindle and the
   "Run Hotfix" booklet, then `block-updates`. KUAL then appears in the library; KOReader is in KUAL.
6. Wi-Fi: in KOReader, Tools > More tools > SSH server > "Login without password" + Start.
   Then `./ckindle connect <kindle-ip>` (port 2222). From then on everything works without the cable.
7. Books: `./ckindle add ~/Downloads/book.epub ~/Manga/OnePiece/` — manga is optimised with KCC
   (`pip install kindlecomicconverter`). `--ltr` for western comics, `--stock` for the Amazon reader.
8. Dashboard: edit `dashboard/dashboard.toml`, check `./ckindle dashboard --preview`
   (`dashboard/preview.png`, open it and look), then `./ckindle dashboard` to send it.
8b. Slides (the main lock screen): edit `~/Kindle/slides.toml`, `./ckindle slides --preview --open`,
   then `./ckindle slides`. The Kindle cycles them with KOReader's own "cycle images in order"
   screensaver; `NN-wallpaper.png` slots are refilled by the KOReader plugin on wake (`onResume`).
   Single images on the sleep screen use `screensaver_type = "document_cover"` pointed at the PNG:
   KOReader has no "image_file" mode.
9. Wallpapers: `./ckindle wallpapers --search "<series>"` or local images/folders; `./ckindle sleep dashboard`
   switches back. Free books: `./ckindle free-books ["query"]`.
10. Everyday use is one app: KOReader > Tools > CleanYourKindle (`koreader/plugins/cleanyourkindle.koplugin`).
    "Open KOReader when the Kindle starts" installs `kual/cleanyourkindle/upstart/cleanyourkindle-boot.conf`
    into `/etc/upstart` via `bin/bootctl.sh` (root, `mntroot rw`). Ask the user before switching it on.
    It is a one-shot task (never `respawn`), skipped if `/mnt/us/STOCK` exists, logic in `bin/boot.sh`
    (crash guard: 3 boots with KOReader closing within 20 s switch it off).
11. `./ckindle status` at any point: the checklist and the next step. `./ckindle doctor` for raw checks. `./ckindle restore` undoes this tool's changes.

## Layout
- `cleanyourkindle/firmware.py` – version parsing, which jailbreak, which KOReader build, screen sizes
- `cleanyourkindle/device.py` – USB / SSH transports, saved state (`~/.cleanyourkindle/state.json`)
- `cleanyourkindle/ops.py` – backup, OTA block, jailbreak staging, setup, restore
- `cleanyourkindle/guided.py` – `jailbreak --guided`: stage, eject, wait for replug, cleanup, setup
- `cleanyourkindle/books.py` – book/manga import, DRM check, KCC/Calibre conversion
- `cleanyourkindle/wallpapers.py` – e-ink wallpaper conversion, Wallhaven search, `sleep` mode file
- `cleanyourkindle/freebooks.py` – Project Gutenberg (Gutendex) download into `documents/Free Books`
- `cleanyourkindle/checklist.py` – `ckindle status`
- `koreader/plugins/cleanyourkindle.koplugin/` – the CleanYourKindle menu inside KOReader
- `cleanyourkindle/dashboard.py` – widget renderer; add a widget by writing `w_<name>` and adding it to `WIDGETS`
- `cleanyourkindle/slides.py` – slides.toml presets -> PNGs -> /mnt/us/cleanyourkindle/slides
- `cleanyourkindle/feeds.py` – ICS calendar events (recurring expanded) and RSS/Atom headlines
- `kual/cleanyourkindle/` – on-device KUAL menu (shell, busybox only)
- `koreader/patches/2-cleanyourkindle-ui.lua` – KOReader home-screen defaults
- Tests: `.venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest -q tests` (CI runs them on macOS + Linux; tests set `CKINDLE_HOME` so they never touch `~/.cleanyourkindle`)
