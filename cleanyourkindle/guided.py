"""`ckindle jailbreak --guided`: everything around the one tap that has to happen on the Kindle.

A stock Kindle on USB is only a drive: nothing can run on it until the exploit is started from its
own screen. So the CLI stages the files, ejects, tells the user what to tap, waits for the Kindle
to be plugged back in, then cleans up and runs `setup` on its own.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

from . import device
from . import firmware as fwm
from . import ops
from .device import USB, State

TAPS = {
    "winterbreak": [
        "Make sure the Kindle is registered (Settings > Your Account).",
        "Tap the cart icon to open the Kindle Store. If it asks to turn off Airplane mode, tap Yes.",
        "When the store page has loaded, tap the WinterBreak icon.",
        "Wait ~30 seconds: some text appears and the screen restarts.",
        "Turn Airplane mode back ON, then plug the Kindle back in.",
    ],
    "languagebreak": [
        "Keep Airplane mode ON.",
        "Do the LanguageBreak steps (language switch + ;demo) exactly as written at",
        "  https://kindlemodding.org/jailbreaking/LanguageBreak/",
        "When it reports success, plug the Kindle back in.",
    ],
}
TROUBLESHOOT = {
    "winterbreak": (
        "If the store showed 'Unexpected error' or just its normal home page, see the troubleshooting\n"
        "section of https://kindlemodding.org/jailbreaking/WinterBreak/ , then run this again.\n"
        "If nothing happened after tapping WinterBreak: reboot the Kindle and try again."),
    "languagebreak": "See https://kindlemodding.org/jailbreaking/LanguageBreak/ and run this again.",
}
# Amazon update packages the guide says to delete after the jailbreak. Never our hotfix.
_AMAZON_UPDATE = re.compile(r"^update.*\.bin$", re.IGNORECASE)


def clean_macos_metadata(root: Path) -> int:
    """Delete the `._*` AppleDouble files macOS writes to FAT drives. Returns how many."""
    n = 0
    for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: None):
        dirnames[:] = [d for d in dirnames if d not in (".Spotlight-V100", ".fseventsd", ".Trashes")]
        for f in filenames:
            if f.startswith("._"):
                try:
                    (Path(dirpath) / f).unlink()
                    n += 1
                except OSError:
                    pass
    return n


def remove_amazon_updates(t: USB) -> list[str]:
    gone = []
    for name in t.listdir(""):
        if _AMAZON_UPDATE.match(name) and "hotfix" not in name.lower() and (t.root / name).is_file():
            t.remove(name)
            gone.append(name)
    return gone


def eject(root: Path) -> bool:
    """Unmount the Kindle cleanly. False if the OS tool is missing or refused."""
    if shutil.which("diskutil"):
        cmd = ["diskutil", "eject", str(root)]
    elif shutil.which("udisksctl"):
        dev = _block_device(root)
        cmd = ["udisksctl", "unmount", "-b", dev] if dev else None
    else:
        cmd = None
    if not cmd:
        return False
    try:
        return subprocess.run(cmd, capture_output=True, timeout=60).returncode == 0
    except (subprocess.SubprocessError, OSError):
        return False


def _block_device(root: Path) -> str:
    try:
        for line in Path("/proc/mounts").read_text().splitlines():
            dev, mnt, *_ = line.split()
            if mnt == str(root):
                return dev
    except OSError:
        pass
    return ""


def wait_for(cond: Callable[[], object], timeout: float, poll: float = 2.0,
             sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
    """Poll `cond` until it returns something truthy, or raise after `timeout` seconds."""
    end = clock() + timeout
    while True:
        v = cond()
        if v:
            return v
        if clock() >= end:
            raise RuntimeError("timed out waiting for the Kindle. Run `ckindle jailbreak --guided` again.")
        sleep(poll)


def ask(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def run(t: USB, state: State, method_key: str | None = None, *, timeout: float = 1800,
        with_koreader: bool = True, confirm: Callable[[str], bool] = ask,
        do_eject: Callable[[Path], bool] = eject, find_usb: Callable[[], Path | None] = device.usb_root,
        sleep: Callable[[float], None] = time.sleep, do_setup=ops.setup) -> None:
    if not isinstance(t, USB):
        raise RuntimeError("--guided needs the Kindle plugged in over USB (it is not jailbroken yet).")
    methods = fwm.methods_for(state.firmware)
    m = next((x for x in methods if x.key == method_key), None) if method_key else (methods or [None])[0]
    if m is None or m.repo is None:
        raise RuntimeError(f"No guided jailbreak for firmware {state.firmware}. "
                           "Check https://kindlemodding.org/jailbreaking/")

    print("Step 1/4  Staging the jailbreak on the Kindle")
    ops.jailbreak(t, state, m.key, show_steps=False)
    n = clean_macos_metadata(t.root)
    if n:
        print(f"  removed {n} macOS '._' files")

    print("\nStep 2/4  Ejecting")
    root = t.root
    if do_eject(root):
        print("  ejected. You can unplug the Kindle now.")
    else:
        print("  could not eject automatically: eject it in Finder / your file manager, then unplug it.")
    wait_for(lambda: find_usb() is None, timeout, sleep=sleep)

    print("\nStep 3/4  On the Kindle:")
    for i, s in enumerate(TAPS[m.key], 1):
        print(f"  {i}. {s}")
    print(f"\nWaiting for the Kindle to be plugged back in (up to {int(timeout // 60)} min, Ctrl+C to stop)…")
    new_root = wait_for(find_usb, timeout, sleep=sleep)
    t = USB(new_root)
    print(f"  Kindle is back at {new_root}")

    if not confirm(f"Did {m.name} show its text and restart the Kindle's screen?"):
        raise RuntimeError(f"{m.name} did not run.\n{TROUBLESHOOT[m.key]}")

    print("\nStep 4/4  Post-jailbreak setup")
    state.jailbroken = True
    state.log(f"jailbroken with {m.key} (guided)")
    for name in remove_amazon_updates(t):
        print(f"  removed Amazon update file {name}")
    do_setup(t, state, with_koreader=with_koreader)
    clean_macos_metadata(t.root)
    first = ("install the hotfix and run the 'Run Hotfix' booklet as printed above, then\n"
             if m.key != "winterbreak" else "")
    print(f"\nDone. Eject the Kindle. Next: {first}open KUAL from your library > KOReader.\n"
          "Then in KOReader: Tools > More tools > SSH server > Start, and `ckindle connect <kindle-ip>`.\n"
          "Run `ckindle status` any time to see what is left.")
