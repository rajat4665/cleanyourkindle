# CleanYourKindle

Jailbreak your Kindle, block Amazon's updates, swap the cluttered home screen for KOReader's cover
grid, load any DRM-free books and manga over Wi-Fi, and get a customisable e-ink dashboard.

Same idea as [CleanYourTV](https://github.com/Gathin23/cleanyourtv): a coding assistant runs the
steps for you (paste [PROMPT.md](PROMPT.md)), or you run `./ckindle` yourself.

![dashboard](docs/dashboard.png)

## What you get
| | |
|---|---|
| **Jailbreak** | Picks the right exploit for your firmware (WinterBreak / LanguageBreak), stages it, takes a backup first, blocks OTA updates so it sticks, and installs the hotfix so it survives reboots. |
| **Hidden features** | KUAL launcher + MRPI installer, so you can add extensions: KOReader, SSH over Wi-Fi, custom screensavers, fonts. |
| **Any books** | EPUB, PDF, MOBI, AZW3, FB2, DJVU, CBZ/CBR. Manga folders and archives are cropped and resized for your screen with Kindle Comic Converter, right-to-left by default. |
| **Dashboard** | Date, calendar, weather, what you're reading + progress, reading streak, to-dos, quote of the day, library counts, your own text or image. Rows and widgets in one TOML file. Shown from KUAL and as your sleep screen. |
| **New UI** | KOReader opens to a cover grid of your library, with stats on, and the dashboard as the lock screen. |

## Quick start
```bash
./ckindle status                                     # checklist: what's done, what to do next
./ckindle detect --model pw4 --firmware 5.16.2.1.1   # from Settings > Device Options > Device Info
./ckindle block-updates                              # Kindle plugged in via USB, Airplane mode on
./ckindle jailbreak --guided                         # stages, ejects, you tap once, it runs setup
./ckindle connect 192.168.1.42                       # KOReader > Tools > SSH server, then go cable-free
./ckindle add ~/Books ~/Manga/Berserk                # books + manga
./ckindle wallpapers --search "one piece"            # anime wallpapers on the sleep screen
./ckindle free-books                                 # 10 popular free classics (Project Gutenberg)
./ckindle dashboard --preview && ./ckindle dashboard # design, then send
```
`./ckindle` sets up its own Python environment on first run; nothing to activate.

| Command | Does |
|---|---|
| `status` | Checklist of every step, ticked from what's really on the Kindle, plus the next thing to do |
| `detect` | Saves model + firmware, says which jailbreak and KOReader build fit |
| `backup` | Copies books and settings to `~/.cleanyourkindle/backup/<date>` |
| `block-updates` / `allow-updates` | Creates / removes the `update.bin.tmp.partial` folder that stops OTA |
| `jailbreak [--method] [--guided]` | Downloads and stages the exploit, prints the on-device steps. `--guided` also ejects, waits for you to tap the exploit and plug back in, then runs `setup` |
| `setup` | Post-jailbreak installs |
| `connect <ip> [--port]` | Use SSH over Wi-Fi from now on (2222 KOReader, 22 USBNetLite) |
| `add <paths…> [--ltr] [--stock] [--into]` | Add books / comics / manga |
| `dashboard [--preview] [--config]` | Render and push the dashboard |
| `wallpapers [files/folders/links] [--search Q] [--count N]` | Convert images to e-ink sleep-screen wallpapers (Wallhaven search: anime, SFW only) |
| `sleep wallpapers\|dashboard` | Choose what KOReader shows when the Kindle sleeps (also in the KUAL menu) |
| `free-books [query] [--count] [--language]` | Free public-domain EPUBs from Project Gutenberg into *Free Books* |
| `doctor` | What's installed |
| `restore` | Remove this tool's additions and re-allow updates |

## Which jailbreak?
| Firmware | Method |
|---|---|
| ≤ 5.16.2.1.1 | WinterBreak (keeps books) or LanguageBreak (offline, **erases device**) |
| 5.16.3 – 5.18.0.x | WinterBreak |
| ≥ 5.18.1 | AdBreak, by hand from kindlemodding.org |

Amazon patches these. Always check [kindlemodding.org](https://kindlemodding.org/jailbreaking/) first.

## Dashboard
Edit [dashboard/dashboard.toml](dashboard/dashboard.toml). Rows go top to bottom with a relative
`height`; widgets go left to right with a relative `weight`. Weather uses Open-Meteo (no API key).
The Reading widget reads KOReader's statistics database from the Kindle. To refresh it on a schedule,
run `ckindle dashboard` from cron/launchd while the Kindle's SSH server is on.

## Wallpapers and free books
- Sleep-screen wallpapers are shown by KOReader, so they appear when you lock the Kindle while
  KOReader is open. The stock Amazon reader keeps its own sleep screen.
- A specific search (`"studio ghibli"`, `"one piece"`) gives better pictures than plain `"anime"`.
- On the Kindle itself, with Wi-Fi on: KOReader > Search (magnifier) > OPDS catalog has Project
  Gutenberg, Standard Ebooks, ManyBooks and the Internet Archive built in.

## Notes
- Paperwhite 5 and newer don't mount on macOS (MTP). Use [OpenMTP](https://openmtp.ganeshrvel.com)
  for the jailbreak files, then Wi-Fi for everything else.
- This tool never removes DRM. Books bought from Amazon stay readable in the stock reader as before.
- Jailbreaking may void warranty support. You're modifying your own device; you can undo with a
  factory reset plus a firmware update.

Credits: KindleModding (WinterBreak, Hotfix), notmarek (LanguageBreak), the KOReader team,
NiLuJe (FBInk, KUAL tooling), ciromattia (KCC).
