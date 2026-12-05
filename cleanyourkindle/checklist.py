"""`ckindle status`: what is done on the Kindle, and the one thing to do next, in plain words."""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import ops, wallpapers
from .device import State, Transport


@dataclass
class Item:
    title: str
    done: bool | None   # None = can't tell from here
    todo: str           # what to do if not done


def _count(t: Transport, rel: str, exts: tuple[str, ...]) -> int:
    return sum(1 for n in t.listdir(rel) if n.lower().endswith(exts))


def items(t: Transport | None, st: State) -> list[Item]:
    on = t is not None
    ex = (lambda rel: t.exists(rel)) if on else (lambda rel: None)
    # PEKI's KUAL.sh copies KUAL.jar into the system on first launch and deletes it; KUAL writes
    # extensions/KUAL.cfg whenever it runs. So .sh + .cfg = installed and used.
    kual = (ex("documents/KUAL.sh") and (ex("extensions/KUAL.cfg") or ex("documents/KUAL.jar"))
            or ex("extensions/kual")) if on else None
    ssh = st.host != "" and (t.name == "ssh" if on else None)
    # Your own DRM-free files only: Amazon purchases (.kfx, *_B0XXXXXXXX*) open only in the stock reader.
    skip = re.compile(r"(?i)(\.(kfx|sdr|txt|sh|jar)$|_B0[0-9A-Z]{8}|^\.|^(dictionaries|updates|Free Books)$)")
    books = len([n for n in t.listdir("documents") if not skip.search(n)]) if on else None
    jb_proof = on and ex("documents/JAILBROKEN.txt")
    walls = _count(t, wallpapers.DEVICE_DIR, (".png", ".jpg")) if on else None
    free = _count(t, "documents/Free Books", (".epub",)) if on else None
    return [
        Item("Model and firmware recorded", bool(st.firmware),
             "Settings > Device Options > Device Info, then: ./ckindle detect --model kt3 --firmware 5.x"),
        Item("Amazon updates blocked", ex(ops.OTA_BLOCKER), "./ckindle block-updates"),
        Item("Jailbroken" + ("" if ssh or jb_proof else " (as you confirmed)" if st.jailbroken else ""),
             True if ssh or jb_proof else st.jailbroken,
             "./ckindle jailbreak --guided  (in your own terminal; it tells you what to tap)"),
        Item("KUAL (launcher) installed", kual,
             "./ckindle setup, then eject: 'KUAL' appears in your Kindle library"),
        Item("MRPI (package installer) installed", ex("extensions/MRInstaller"), "./ckindle setup"),
        Item("KOReader installed", (ex("koreader/koreader.sh") and ex("extensions/koreader")) if on else None,
             "./ckindle setup   (then open it: Library > KUAL > KOReader)"),
        Item("CleanYourKindle menu in KOReader (Tools > CleanYourKindle)",
             (ex(f"koreader/plugins/{ops.PLUGIN}/main.lua") and ex("koreader/patches/2-cleanyourkindle-ui.lua"))
             if on else None,
             "./ckindle install-extras"),
        Item("Kindle opens straight into KOReader", ex(ops.BOOT_FLAG), f"On the Kindle: {ops.OPEN_AT_START}"),
        Item("Wi-Fi (no cable) connection", ssh,
             "In KOReader: Tools (wrench) > More tools > SSH server > Login without password + Start, "
             "then ./ckindle connect <ip shown there>"),
        Item("Your own books / manga added (DRM-free)", (books > 0) if on else None, "./ckindle add ~/Downloads/book.epub ~/Manga/Series/"),
        Item("Free classics added", (free > 0) if on else None, "./ckindle free-books   or   ./ckindle free-books \"sherlock\""),
        Item(f"Anime wallpapers on sleep screen{f' ({walls})' if walls else ''}", (walls > 0) if on else None,
             "./ckindle wallpapers --search \"anime\"   or   ./ckindle wallpapers ~/Pictures/anime/"),
        Item("Dashboard", ex("cleanyourkindle/dashboard.png"),
             "edit dashboard/dashboard.toml, then ./ckindle dashboard --preview && ./ckindle dashboard"),
    ]


def show(t: Transport | None, st: State) -> None:
    where = {None: "no Kindle connected: showing what this computer remembers",
             "usb": "Kindle on USB", "ssh": f"Kindle over Wi-Fi ({st.host})"}[t.name if t else None]
    print(f"CleanYourKindle checklist  ({where})\n")
    nxt = None
    for it in items(t, st):
        mark = {True: "[x]", False: "[ ]", None: "[?]"}[it.done]
        print(f"  {mark} {it.title}")
        if it.done is False and nxt is None:
            nxt = it
    print()
    if nxt:
        print(f"Next: {nxt.title}\n  -> {nxt.todo}")
    elif t is None:
        print("Plug the Kindle in (or start KOReader's SSH server) to check the rest.")
    else:
        print("All done. Free books on the Kindle itself: KOReader > Search (magnifier) > OPDS catalog.")
