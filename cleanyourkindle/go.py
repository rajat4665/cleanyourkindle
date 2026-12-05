"""`./ckindle` with no arguments: plug in, run, done.

Installs or repairs everything, syncs your ~/Kindle folder (Books, Manga, Comics, Wallpapers),
adds free classics and wallpapers the first time, switches on "open KOReader when the Kindle
starts", cleans up and ejects. Safe to run again any time: it only adds what is missing.

Switching on the start-up needs root on the Kindle. Over USB nothing can run there, so the first
time it leaves a one-shot /mnt/us/emergency.sh, which the jailbreak's boot hook runs as root at
the next restart and which then deletes itself.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from . import books, device, freebooks, ops, slides, wallpapers
from .device import USB, State, Transport

INBOX_DIRS = {"Books": "your ebooks (EPUB, PDF, MOBI, AZW3...)",
              "Manga": "manga: a folder per series/chapter, or CBZ/CBR files (read right-to-left)",
              "Comics": "western comics (read left-to-right)",
              "Wallpapers": "pictures for the sleep screen"}
EMERGENCY = "emergency.sh"
EMERGENCY_MARK = "CleanYourKindle one-time setup"
TAP_LAUNCHER = "documents/CleanYourKindle Setup.run_emergency"
DEFAULT_WALLPAPERS = (("studio ghibli", 8), ("one piece", 4))


def inbox_dir() -> Path:
    return Path.home() / "Kindle"


def ensure_inbox(root: Path) -> None:
    for name, what in INBOX_DIRS.items():
        (root / name).mkdir(parents=True, exist_ok=True)
    readme = root / "README.txt"
    if not readme.exists():
        readme.write_text("Put things here, plug in your Kindle and run ./ckindle. They are copied over.\n\n"
                          + "\n".join(f"{n}/  {w}" for n, w in INBOX_DIRS.items()) + "\n")


def _has_files(d: Path) -> bool:
    return d.is_dir() and any(not p.name.startswith(".") for p in d.iterdir())


def stage_first_boot(t: Transport) -> str:
    """Leave our one-shot emergency.sh, unless someone else's is there. Returns what happened."""
    if t.exists(EMERGENCY):
        if isinstance(t, USB) and EMERGENCY_MARK not in (t.root / EMERGENCY).read_text(errors="ignore"):
            return "foreign"
        t.put(ops.REPO_ROOT / "kual" / "cleanyourkindle" / "bin" / "emergency.sh", EMERGENCY)  # newest copy
        stage_tap_launcher(t)
        return "waiting"   # ours, still there: the last restart did not run it
    t.put(ops.REPO_ROOT / "kual" / "cleanyourkindle" / "bin" / "emergency.sh", EMERGENCY)
    stage_tap_launcher(t)
    return "staged"


def stage_tap_launcher(t: Transport) -> None:
    """The jailbreak (jb.sh 2.x) registers *.run_emergency: tapping one in the library runs
    /mnt/us/emergency.sh as root. A fallback for when the boot job doesn't run it."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / TAP_LAUNCHER.split("/")[-1]
        f.write_text("Tap to finish CleanYourKindle setup. Deleted automatically afterwards.\n")
        t.put(f, TAP_LAUNCHER)


def sync_content(t: Transport, st: State, inbox: Path) -> None:
    ensure_inbox(inbox)
    for sub, manga, coll in (("Books", False, None), ("Manga", True, None), ("Comics", False, "comics")):
        if _has_files(inbox / sub):
            books.add(t, [inbox / sub], st.model, manga=manga, collection=coll, skip_existing=True)
    if _has_files(inbox / "Wallpapers"):
        wallpapers.add(t, [str(inbox / "Wallpapers")], st.model, set_sleep=False)
    if not t.listdir(wallpapers.DEVICE_DIR):
        for query, n in DEFAULT_WALLPAPERS:
            try:
                wallpapers.add(t, [], st.model, search=query, count=n, set_sleep=False)
            except Exception as e:  # noqa: BLE001  (offline: skip, the rest still works)
                print(f"  wallpapers skipped ({e})")
    # Lock-screen slides from ~/Kindle/slides.toml (created the first time): fresh calendar,
    # to-do and reading stats on every run. They become the sleep screen unless you picked another.
    try:
        slides.run(t, st.model, set_sleep=not t.exists(wallpapers.SLEEP_FILE),
                   default_config=inbox / "slides.toml")
    except Exception as e:  # noqa: BLE001  (a bad slides.toml must not stop the sync)
        print(f"  slides skipped ({e})")
    if not t.listdir(freebooks.FOLDER):
        try:
            freebooks.add(t, None, 10)
        except Exception as e:  # noqa: BLE001
            print(f"  free books skipped ({e})")


def run(st: State, via: str = "auto", inbox: Path | None = None) -> None:
    inbox = inbox or inbox_dir()
    t = device.connect(st, via)
    print(f"CleanYourKindle: Kindle found ({'USB' if t.name == 'usb' else 'Wi-Fi'})\n")

    if not st.firmware:
        raise RuntimeError("First tell me the Kindle model and firmware (Settings > Device Options > "
                           "Device Info), e.g.\n  ./ckindle detect --model kt3 --firmware 5.16.2.1.1")
    if not (t.exists("documents/JAILBROKEN.txt") or st.jailbroken or t.name == "ssh"):
        raise RuntimeError("This Kindle is not jailbroken yet. Run, in your own terminal:\n"
                           "  ./ckindle jailbreak --guided")

    print("1/4  Checking and installing")
    if not (device.home() / "backup").is_dir() and isinstance(t, USB):
        ops.backup(t)
    ops.setup(t, st)

    print("\n2/4  Books, manga, wallpapers, lock-screen slides")
    sync_content(t, st, inbox)

    print("\n3/4  Open KOReader when the Kindle starts")
    first_boot = False
    if not st.boot_koreader:
        print("  off (turn on with ./ckindle boot koreader)")
    elif t.exists(ops.BOOT_FLAG):
        print("  already on")
    elif t.name == "ssh":
        ops.boot_into(t, "koreader")
    else:
        r = stage_first_boot(t)
        if r == "foreign":
            print("  ! there is already an emergency.sh on the Kindle that isn't ours: left it alone.\n"
                  f"    Turn it on from the Kindle instead: {ops.OPEN_AT_START}")
        elif r == "waiting":
            first_boot = True
            print("  the last restart didn't run the setup on this Kindle: use the library item instead")
        else:
            first_boot = True
            print("  set up: it switches on at the next restart")

    print("\n4/4  Finishing")
    st.log(f"{dt.date.today()} ckindle run")
    if isinstance(t, USB):
        from . import guided
        guided.clean_macos_metadata(t.root)
        ok = guided.eject(t.root)
        print("  ejected" if ok else "  eject it in Finder before unplugging")

    print("\nDone. Unplug the Kindle." + (
        "\nOne time only: in your library, tap 'CleanYourKindle Setup'. KOReader opens within ~2 minutes,\n"
        "and from then on every time the Kindle starts; your slides show on the sleep screen." if first_boot else ""))
    print(f"Next time: put files in {inbox}/, plug in, tap 'Share with computer' on the Kindle,\n"
          "and run ./ckindle again.")
