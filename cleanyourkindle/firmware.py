"""Firmware parsing and jailbreak-method selection.

The firmware ceilings below come from kindlemodding.org and the exploit READMEs
(checked December 2026). Amazon patches these regularly, so `ckindle doctor`
always prints the source links and asks the user to double-check.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

Version = tuple[int, ...]


def parse(fw: str) -> Version:
    m = re.search(r"\d+(?:\.\d+)+", fw or "")
    if not m:
        raise ValueError(f"not a firmware version: {fw!r}")
    return tuple(int(p) for p in m.group(0).split("."))


def cmp(a: Version, b: Version) -> int:
    n = max(len(a), len(b))
    a2, b2 = a + (0,) * (n - len(a)), b + (0,) * (n - len(b))
    return (a2 > b2) - (a2 < b2)


LANGUAGEBREAK_MAX = parse("5.16.2.1.1")   # inclusive
WINTERBREAK_BELOW = parse("5.18.1")       # exclusive
HARDFLOAT_FROM = parse("5.16.3")          # KOReader needs the "kindlehf" build from here on


@dataclass
class Method:
    key: str
    name: str
    wipes_device: bool
    needs_wifi: bool
    repo: str | None
    asset: str | None
    guide: str
    note: str


WINTERBREAK = Method(
    "winterbreak", "WinterBreak", False, True,
    "KindleModding/WinterBreak", r"WinterBreak.*\.tar\.gz$",
    "https://kindlemodding.org/jailbreaking/WinterBreak/",
    "Runs from the Kindle Store page. Device must be registered to an Amazon account. Keeps your books.",
)
LANGUAGEBREAK = Method(
    "languagebreak", "LanguageBreak", True, False,
    "notmarek/LanguageBreak", r"LanguageBreak.*\.tar\.gz$",
    "https://github.com/notmarek/LanguageBreak",
    "Works offline but ERASES everything on the Kindle. Back up first.",
)
ADBREAK = Method(
    "adbreak", "AdBreak", False, True, None, None,
    "https://kindlemodding.org/jailbreaking/",
    "Newer exploit for firmware above 5.18.1 (not Scribe/Colorsoft). Follow the wiki by hand; may be patched.",
)


def methods_for(fw: str) -> list[Method]:
    """Return usable jailbreak methods, best first."""
    v = parse(fw)
    out: list[Method] = []
    if cmp(v, WINTERBREAK_BELOW) < 0:
        out.append(WINTERBREAK)
    if cmp(v, LANGUAGEBREAK_MAX) <= 0:
        out.append(LANGUAGEBREAK)
    if cmp(v, WINTERBREAK_BELOW) >= 0:
        out.append(ADBREAK)
    return out


def koreader_flavour(fw: str) -> str:
    """KOReader package name for this firmware (soft-float vs hard-float userland)."""
    return "kindlehf" if cmp(parse(fw), HARDFLOAT_FROM) >= 0 else "kindlepw2"


# Paperwhite generations -> (screen w, h, KCC profile)
MODELS = {
    "pw3": (1072, 1448, "KV"),     # 7th gen 2015
    "pw4": (1072, 1448, "KV"),     # 10th gen 2018
    "pw5": (1236, 1648, "KPW5"),   # 11th gen 2021 / Signature
    "pw6": (1264, 1680, "KPW5"),   # 12th gen 2024 (closest KCC profile)
    "kt3": (600, 800, "K810"),     # Kindle 8th gen 2016 (basic, 167 ppi)
    "kt4": (600, 800, "K810"),     # Kindle 10th gen 2019
    "basic": (1072, 1448, "KV"),   # Kindle 11th gen 2022+ (300 ppi)
    "oasis": (1264, 1680, "KO"),
    "scribe": (1860, 2480, "KS"),
}
