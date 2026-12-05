"""Backup, jailbreak staging, post-jailbreak setup, OTA blocking and restore."""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from . import firmware as fwm
from . import device
from .device import SSH, USB, State, Transport

REPO_ROOT = Path(__file__).resolve().parent.parent
OTA_BLOCKER = "update.bin.tmp.partial"  # a *folder* with this name stops OTA downloads


# ----------------------------------------------------------------- downloads
def downloads_dir() -> Path:
    return device.home() / "downloads"


def fetch_release(repo: str, pattern: str) -> Path:
    """Download the newest GitHub release asset matching `pattern` (cached)."""
    DOWNLOADS = downloads_dir()
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    api = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(api, headers={"User-Agent": "cleanyourkindle",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        rel = json.load(r)
    for a in rel.get("assets", []):
        if re.search(pattern, a["name"]):
            dst = DOWNLOADS / repo.replace("/", "_") / rel["tag_name"] / a["name"]
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                print(f"  downloading {a['name']} ({a['size'] // 1024} KB) from github.com/{repo}")
                with urllib.request.urlopen(a["browser_download_url"], timeout=300) as r, \
                        open(dst, "wb") as f:
                    shutil.copyfileobj(r, f)
            return dst
    raise RuntimeError(f"no asset matching {pattern!r} in {repo} {rel.get('tag_name')}")


def fetch_url(url: str, name: str) -> Path:
    """Download a plain URL once into downloads/files/ (cached by name)."""
    dst = downloads_dir() / "files" / name
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        print(f"  downloading {name} from {url.split('/')[2]}")
        req = urllib.request.Request(url, headers={"User-Agent": "cleanyourkindle"})
        with urllib.request.urlopen(req, timeout=300) as r, open(dst, "wb") as f:
            shutil.copyfileobj(r, f)
    return dst


def manual_file(glob: str, what: str, url: str) -> Path | None:
    """A file the user downloaded by hand into downloads/manual (overrides our download)."""
    d = downloads_dir() / "manual"
    d.mkdir(parents=True, exist_ok=True)
    hits = sorted(d.glob(glob))
    if hits:
        return hits[-1]
    print(f"  ! {what} is only published on MobileRead. Download it from\n      {url}\n"
          f"    and put the file in {d}/ then re-run this step.")
    return None


def _safe_extract(archive: Path, into: Path) -> None:
    into = into.resolve()
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            for m in z.namelist():
                if not (into / m).resolve().is_relative_to(into):
                    raise RuntimeError(f"unsafe path in {archive.name}: {m}")
            z.extractall(into)
    else:
        with tarfile.open(archive) as t:
            t.extractall(into, filter="data")


def stage_archive(t: Transport, archive: Path, subdir: str = "") -> list[str]:
    """Extract an archive locally, then copy its top-level entries onto the Kindle."""
    with tempfile.TemporaryDirectory() as tmp:
        _safe_extract(archive, Path(tmp))
        root = Path(tmp)
        # Unwrap a single wrapper folder (e.g. "WinterBreak/…") unless it is a Kindle dir.
        kids = [p for p in root.iterdir() if not p.name.startswith("__MACOSX")]
        if len(kids) == 1 and kids[0].is_dir() and kids[0].name not in ("koreader", "extensions"):
            root = kids[0]
        placed = []
        for p in root.iterdir():
            if p.name.startswith("__MACOSX") or p.name == ".DS_Store":
                continue
            rel = f"{subdir}/{p.name}".lstrip("/")
            t.put(p, rel)
            placed.append(rel)
        return placed


# ------------------------------------------------------------------- backup
def backup(t: Transport) -> Path:
    dst = device.home() / "backup" / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    dst.mkdir(parents=True)
    if isinstance(t, USB):
        for name in t.listdir(""):
            if name in (".Trashes", ".Spotlight-V100", ".fseventsd", "system"):
                continue
            src = t.root / name
            (shutil.copytree if src.is_dir() else shutil.copy2)(src, dst / name)
    else:
        assert isinstance(t, SSH)
        import subprocess
        for name in ("documents", "koreader/settings", "koreader/history", "extensions"):
            if t.exists(name):
                (dst / name).parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(["scp", *t.opts, "-O", "-r", "-P", str(t.port),
                                f"root@{t.host}:/mnt/us/{name}", str(dst / name)], check=False)
    size = sum(f.stat().st_size for f in dst.rglob("*") if f.is_file())
    print(f"  backup: {dst}  ({size / 1e6:.1f} MB)")
    return dst


# --------------------------------------------------------------- OTA blocking
def block_ota(t: Transport, state: State) -> None:
    if t.exists("update.bin") and not t.exists(OTA_BLOCKER):
        t.remove("update.bin")  # a pending, not-yet-installed update
        print("  removed a pending update.bin")
    t.mkdir(OTA_BLOCKER)
    state.ota_blocked = True
    state.log(f"{dt.date.today()} OTA blocked")
    print(f"  OTA updates blocked (folder /{OTA_BLOCKER}). Keep it there to stay jailbroken.")


def unblock_ota(t: Transport, state: State) -> None:
    t.remove(OTA_BLOCKER)
    state.ota_blocked = False
    state.log(f"{dt.date.today()} OTA unblocked")
    print("  OTA updates allowed again. An update may remove the jailbreak.")


# ----------------------------------------------------------------- jailbreak
def jailbreak(t: Transport, state: State, method_key: str | None = None, show_steps: bool = True) -> None:
    methods = fwm.methods_for(state.firmware)
    if not methods:
        raise RuntimeError(f"No known jailbreak for {state.firmware}. Check https://kindlemodding.org")
    if method_key:
        m = next((x for x in methods if x.key == method_key), None)
        if m is None:
            raise RuntimeError(f"{method_key} does not support firmware {state.firmware}. "
                               f"Options: {', '.join(x.key for x in methods)}")
    else:
        m = methods[0]
    print(f"Firmware {state.firmware}: using {m.name}. {m.note}")
    if m.repo is None:
        print(f"  Follow the guide by hand: {m.guide}")
        return
    if m.wipes_device:
        print("  Taking a backup first because this method erases the Kindle…")
        backup(t)
    block_ota(t, state)
    placed = stage_archive(t, fetch_release(m.repo, m.asset))
    print(f"  copied to Kindle: {', '.join(placed)}")
    steps = {
        "winterbreak": [
            "Eject the Kindle and unplug it.",
            "Turn Airplane mode OFF and connect to Wi-Fi (the Kindle must be registered).",
            "Open the Kindle Store, wait for it to load, then tap the WinterBreak banner/button.",
            "Wait for the 'jailbroken' message, then run `ckindle setup`.",
        ],
        "languagebreak": [
            "Eject the Kindle. Keep Airplane mode ON.",
            "Follow the LanguageBreak steps (language switch + ;demo) exactly as written at",
            f"  {m.guide}",
            "When it reports success, plug in again and run `ckindle setup`.",
        ],
    }[m.key]
    if not show_steps:
        return
    print("\nNow on the Kindle:")
    for i, s in enumerate(steps, 1):
        print(f"  {i}. {s}")
    print(f"Full guide: {m.guide}")


# ------------------------------------------------------------------- setup
def used_winterbreak(state: State) -> bool:
    return any("winterbreak" in h.lower() for h in state.history)


def setup(t: Transport, state: State, with_koreader: bool = True) -> None:
    """Post-jailbreak: hotfix, KUAL/MRPI, KOReader, our extension + UI patch, OTA block."""
    if used_winterbreak(state):
        # WinterBreak installs the hotfix itself (kindlemodding.org). A leftover hotfix .bin
        # from an earlier run would only confuse "Update Your Kindle", so take it away.
        for name in t.listdir(""):
            if re.match(r"(?i)^update_hotfix.*\.bin$", name):
                t.remove(name)
                print(f"  removed {name}: WinterBreak already installed the hotfix")
        block_ota(t, state)
    else:
        # The hotfix guide: no update.bin.tmp.partial while "Update Your Kindle" installs it.
        if t.exists(OTA_BLOCKER):
            t.remove(OTA_BLOCKER)
        hot = fetch_release("KindleModding/Hotfix", r"Update_hotfix.*\.bin$")
        t.put(hot, hot.name)
        print(f"  hotfix staged ({hot.name}). Keep Airplane mode ON, eject, then Settings > ⋮ > "
              "Update Your Kindle, then open the 'Run Hotfix' booklet once.\n"
              "  After that, plug in again and run `ckindle block-updates`.")

    install_kual_mrpi(t)

    if with_koreader and t.exists("koreader/koreader.sh") and t.exists("extensions/koreader"):
        print("  KOReader already installed")
    elif with_koreader:
        flav = fwm.koreader_flavour(state.firmware)
        kor = fetch_release("koreader/koreader", rf"koreader-{flav}-v[\d.]+\.zip$")
        stage_archive(t, kor)
        print(f"  KOReader ({flav}) installed: launch it from KUAL > KOReader")

    install_extras(t)
    state.jailbroken = True
    state.log(f"{dt.date.today()} setup done")


KUAL_GUIDE = "https://kindlemodding.org/jailbreaking/Legacy/post-jailbreak/installing-kual-mrpi/"
MRPI_URL = KUAL_GUIDE + "kual-mrinstaller-khf.zip"
PEKI_URL = "https://github.com/KindleTweaks/PEKI/releases/latest/download/PEKI.zip"


def _is_mrpi(p: Path) -> bool:
    n = p.name.lower()
    return "mrinstaller" in n or "mrpi" in n


def _manual(*globs: str, mrpi: bool) -> Path | None:
    d = downloads_dir() / "manual"
    for g in globs:
        hits = sorted(x for x in d.glob(g) if x.is_file() and _is_mrpi(x) == mrpi) if d.is_dir() else []
        if hits:
            return hits[-1]
    return None


def install_kual_mrpi(t: Transport) -> None:
    """As kindlemodding.org describes for K5+: MRPI's extensions/ + mrpackages/ to the root, and
    KUAL (PEKI: KUAL.sh + KUAL.jar) into documents/. Both are public downloads; a file dropped in
    downloads/manual/ wins. An older KUAL Booklet *_install.bin still goes to mrpackages/."""
    mrpi = _manual("*", mrpi=True) or fetch_url(MRPI_URL, "kual-mrinstaller-khf.zip")
    with tempfile.TemporaryDirectory() as tmp:
        _safe_extract(mrpi, Path(tmp))
        found = {p.name: p for p in Path(tmp).rglob("*") if p.is_dir() and p.name in ("extensions", "mrpackages")}
        if "extensions" not in found:
            raise RuntimeError(f"{mrpi.name} has no extensions/ folder: is it really MRPI?")
        for name, p in found.items():
            t.put(p, name)
    print(f"  MRPI installed ({mrpi.name})")

    if t.exists("documents/KUAL.sh") and t.exists("extensions/KUAL.cfg"):
        print("  KUAL already installed (it has run on the Kindle)")
        return
    kual = _manual("PEKI*", "*[Kk][Uu][Aa][Ll]*", mrpi=False) or fetch_url(PEKI_URL, "PEKI.zip")
    if kual.suffix == ".bin":
        t.mkdir("mrpackages")
        t.put(kual, f"mrpackages/{kual.name}")
        print("  KUAL Booklet staged in mrpackages/: type  ;log mrpi  in the Kindle search bar.")
        return
    with tempfile.TemporaryDirectory() as tmp:
        _safe_extract(kual, Path(tmp))
        files = {p.name: p for p in Path(tmp).rglob("*") if p.name in ("KUAL.sh", "KUAL.jar")}
        bins = list(Path(tmp).rglob("*install*.bin"))
        if len(files) == 2:
            for name, p in files.items():
                t.put(p, f"documents/{name}")
            print(f"  KUAL installed ({kual.name}): eject, then open 'KUAL' from your library.")
        elif bins:
            t.mkdir("mrpackages")
            for b in bins:
                t.put(b, f"mrpackages/{b.name}")
            print("  KUAL Booklet staged in mrpackages/: type  ;log mrpi  in the Kindle search bar.")
        else:
            raise RuntimeError(f"{kual.name} has neither KUAL.sh/KUAL.jar nor an *_install.bin. See {KUAL_GUIDE}")


PLUGIN = "cleanyourkindle.koplugin"


def install_extras(t: Transport) -> None:
    """Our KUAL menu + KOReader UI patch + dashboard folder."""
    t.put(REPO_ROOT / "kual" / "cleanyourkindle", "extensions/cleanyourkindle")
    for p in (REPO_ROOT / "koreader" / "patches").glob("*.lua"):
        t.put(p, f"koreader/patches/{p.name}")
    t.put(REPO_ROOT / "koreader" / "plugins" / PLUGIN, f"koreader/plugins/{PLUGIN}")
    t.mkdir("cleanyourkindle")
    print("  CleanYourKindle installed: KOReader > Tools > CleanYourKindle (KUAL menu kept as a backup)")


BOOTCTL = "/mnt/us/extensions/cleanyourkindle/bin/bootctl.sh"
BOOT_FLAG = "cleanyourkindle/boot-koreader"
OPEN_AT_START = "KOReader > Tools > CleanYourKindle > Open KOReader when the Kindle starts"


def boot_into(t: Transport, target: str) -> None:
    """target 'koreader' or 'amazon'. Installing the start-up trigger needs root on the Kindle,
    so over USB only 'amazon' (removing the flag) is possible; 'koreader' is one tap in KOReader."""
    if target not in ("koreader", "amazon"):
        raise ValueError(target)
    if t.name == "ssh":
        print("  " + t.shell(f"/bin/sh {BOOTCTL} {'on' if target == 'koreader' else 'off'}").strip())
    elif target == "amazon":
        t.remove(BOOT_FLAG)
        print("  The Kindle will start on the Amazon home screen.")
    else:
        print(f"  Over USB this has to be switched on from the Kindle: {OPEN_AT_START}.\n"
              "  (Or connect over Wi-Fi with `ckindle connect <ip>` and run this again.)")


def restore(t: Transport, state: State) -> None:
    """Undo what this tool added. The jailbreak itself stays (it is harmless when idle)."""
    if t.name == "ssh" and t.exists(BOOTCTL):
        t.shell(f"/bin/sh {BOOTCTL} remove")   # takes the trigger out of /etc/upstart
        print("  removed the start-up trigger")
    for rel in ("extensions/cleanyourkindle", "cleanyourkindle",
                "koreader/patches/2-cleanyourkindle-ui.lua", f"koreader/plugins/{PLUGIN}"):
        if t.exists(rel):
            t.remove(rel)
            print(f"  removed {rel}")
    unblock_ota(t, state)
    if t.name != "ssh":
        print("  Start-up trigger is now inactive (its flag is gone). To delete it as well, run restore over Wi-Fi.")
    print("  To remove KOReader too: delete /koreader and /extensions/koreader.\n"
          "  A factory reset or firmware update removes the jailbreak.")
