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


def manual_file(glob: str, what: str, url: str) -> Path | None:
    """Files only distributed on MobileRead (KUAL, MRPI): user drops them in downloads/manual."""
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
def jailbreak(t: Transport, state: State, method_key: str | None = None) -> None:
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
    print("\nNow on the Kindle:")
    for i, s in enumerate(steps, 1):
        print(f"  {i}. {s}")
    print(f"Full guide: {m.guide}")


# ------------------------------------------------------------------- setup
def setup(t: Transport, state: State, with_koreader: bool = True) -> None:
    """Post-jailbreak: hotfix, KUAL/MRPI, KOReader, our extension + UI patch, OTA block."""
    block_ota(t, state)

    hot = fetch_release("KindleModding/Hotfix", r"Update_hotfix.*\.bin$")
    t.put(hot, hot.name)
    print(f"  hotfix staged ({hot.name}): Settings > ⋮ > Update Your Kindle, then run the "
          "'Run Hotfix' booklet once. It keeps the jailbreak across reboots.")

    # KUAL and MRPI go in together (kindlemodding.org): MRPI's extensions/ + mrpackages/ to the
    # root, the KUAL Booklet *_install.bin into mrpackages/, then `;log mrpi` in the Kindle search.
    guide = "https://kindlemodding.org/jailbreaking/post-jailbreak/installing-kual-mrpi/"
    mrpi = manual_file("*MRPI*", "MRPI (package installer)", guide)
    kual = manual_file("*KUAL*", "KUAL Booklet (coplate build, for firmware 5.9+)", guide)
    if mrpi:
        stage_archive(t, mrpi)
        print("  MRPI staged")
    if kual:
        t.mkdir("mrpackages")
        if kual.suffix == ".bin":
            t.put(kual, f"mrpackages/{kual.name}")
        else:  # a zip/tar that contains the *_install.bin
            with tempfile.TemporaryDirectory() as tmp:
                _safe_extract(kual, Path(tmp))
                for b in Path(tmp).rglob("*install*.bin"):
                    t.put(b, f"mrpackages/{b.name}")
        print("  KUAL staged in mrpackages/")
    if mrpi and kual:
        print("  On the Kindle: type  ;log mrpi  in the search bar and press Enter. KUAL appears in the library.")

    if with_koreader:
        flav = fwm.koreader_flavour(state.firmware)
        kor = fetch_release("koreader/koreader", rf"koreader-{flav}-v[\d.]+\.zip$")
        stage_archive(t, kor)
        print(f"  KOReader ({flav}) installed: launch it from KUAL > KOReader")

    install_extras(t)
    state.jailbroken = True
    state.log(f"{dt.date.today()} setup done")


def install_extras(t: Transport) -> None:
    """Our KUAL menu + KOReader UI patch + dashboard folder."""
    t.put(REPO_ROOT / "kual" / "cleanyourkindle", "extensions/cleanyourkindle")
    for p in (REPO_ROOT / "koreader" / "patches").glob("*.lua"):
        t.put(p, f"koreader/patches/{p.name}")
    t.mkdir("cleanyourkindle")
    print("  CleanYourKindle KUAL menu + KOReader UI patch installed")


def restore(t: Transport, state: State) -> None:
    """Undo what this tool added. The jailbreak itself stays (it is harmless when idle)."""
    for rel in ("extensions/cleanyourkindle", "cleanyourkindle",
                "koreader/patches/2-cleanyourkindle-ui.lua"):
        if t.exists(rel):
            t.remove(rel)
            print(f"  removed {rel}")
    unblock_ota(t, state)
    print("  To remove KOReader too: delete /koreader and /extensions/koreader.\n"
          "  A factory reset or firmware update removes the jailbreak.")
