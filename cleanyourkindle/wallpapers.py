"""Wallpapers for the sleep screen: your own images, or a Wallhaven search (SFW only).

Every image is cropped to fill the screen, turned grayscale, contrast-stretched and sharpened
for e-ink, then copied to /mnt/us/cleanyourkindle/wallpapers/. KOReader shows a random one each
time the Kindle sleeps (see koreader/patches/2-cleanyourkindle-ui.lua and the `sleep` file).
"""
from __future__ import annotations

import hashlib
import io
import json
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

from . import device
from . import firmware as fwm
from .device import Transport

DEVICE_DIR = "cleanyourkindle/wallpapers"
SLEEP_FILE = "cleanyourkindle/sleep"   # "wallpapers" or "dashboard": read by the KOReader patch
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
WALLHAVEN = "https://wallhaven.cc/api/v1/search"
UA = {"User-Agent": "cleanyourkindle"}


def prepare(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Fill `size` (crop the overflow, keep the centre), grayscale, tuned for e-ink."""
    img = ImageOps.exif_transpose(img)
    w, h = size
    if (img.width > img.height) != (w > h):   # a landscape picture on a portrait screen: rotate
        img = img.rotate(90, expand=True)
    img = ImageOps.fit(img.convert("RGB"), size, Image.LANCZOS, centering=(0.5, 0.4))
    g = ImageOps.autocontrast(img.convert("L"), cutoff=1)
    return g.filter(ImageFilter.UnsharpMask(radius=1.2, percent=80, threshold=2))


def _fetch(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def search_wallhaven(query: str, count: int, portrait: bool = True) -> list[str]:
    """Image URLs from Wallhaven's public API: anime category, SFW only, best rated first."""
    urls: list[str] = []
    # Best first; widen (all time, then any shape: landscape gets rotated) while too few are found.
    passes = [{"sorting": "toplist", "topRange": "1y", "ratios": "portrait"},
              {"sorting": "favorites", "ratios": "portrait"},
              {"sorting": "favorites"}]
    for extra in passes if portrait else passes[2:]:
        page = 1
        while len(urls) < count and page <= 5:
            q = {"q": query, "categories": "010", "purity": "100", "page": page, **extra}
            data = json.loads(_fetch(f"{WALLHAVEN}?{urllib.parse.urlencode(q)}", 30))
            hits = [d["path"] for d in data.get("data", []) if d.get("purity") in (None, "sfw")]
            urls += [h for h in hits if h not in urls]
            if not hits or page >= data.get("meta", {}).get("last_page", 1):
                break
            page += 1
        if len(urls) >= count:
            break
    return urls[:count]


def collect(sources: list[str]) -> list[str | Path]:
    """Files, folders (images inside, recursively) and http(s) links, in order."""
    out: list[str | Path] = []
    for s in sources:
        if s.startswith(("http://", "https://")):
            out.append(s)
            continue
        p = Path(s).expanduser()
        if p.is_dir():
            out += sorted(f for f in p.rglob("*") if f.suffix.lower() in IMG_EXT and not f.name.startswith("."))
        elif p.is_file() and p.suffix.lower() in IMG_EXT:
            out.append(p)
        else:
            print(f"  skip {s}: not an image, folder or link")
    return out


def add(t: Transport | None, sources: list[str], model: str, *, search: str | None = None,
        count: int = 10, out_dir: Path | None = None, set_sleep: bool = True) -> list[Path]:
    """Convert and send wallpapers. With t=None, only write them to `out_dir` (preview)."""
    size = fwm.MODELS[model][:2]
    items = collect(sources)
    if search:
        print(f"  searching Wallhaven (anime, SFW) for {search!r}…")
        found = search_wallhaven(search, count)
        print(f"  found {len(found)}")
        items += found
    if not items:
        raise RuntimeError("No images. Give image files, folders or links, or --search \"one piece\".")
    out_dir = out_dir or device.home() / "wallpapers"
    out_dir.mkdir(parents=True, exist_ok=True)
    done: list[Path] = []
    for it in items:
        try:
            raw = _fetch(it) if isinstance(it, str) else Path(it).read_bytes()
            img = prepare(Image.open(io.BytesIO(raw)), size)
        except Exception as e:  # noqa: BLE001  (one bad image must not stop the rest)
            print(f"  skip {it}: {e}")
            continue
        name = f"wp-{hashlib.sha1(raw).hexdigest()[:10]}.png"
        dst = out_dir / name
        img.save(dst, optimize=True)
        done.append(dst)
        if t:
            t.put(dst, f"{DEVICE_DIR}/{name}")
    print(f"  {len(done)} wallpaper(s) ready ({size[0]}x{size[1]}, grayscale) in {out_dir}")
    if t and done:
        if set_sleep:
            set_sleep_screen(t, "wallpapers")
        print("  Sent. KOReader shows a random one each time the Kindle sleeps (restart KOReader once).")
    return done


def set_sleep_screen(t: Transport, mode: str) -> None:
    """Tell the KOReader patch what to show on sleep: 'wallpapers', 'slides' or 'dashboard'."""
    if mode not in ("wallpapers", "slides", "dashboard"):
        raise ValueError(mode)
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "sleep"
        f.write_text(mode + "\n")
        t.put(f, SLEEP_FILE)
