"""Lock-screen slides: several dashboards, one shown per sleep, in order.

Slides are described in slides.toml (~/Kindle/slides.toml, created from dashboard/slides.toml the
first time) and drawn on the computer as finished e-ink PNGs, so the Kindle only displays files.
They go to /mnt/us/cleanyourkindle/slides/ as 01-…png, 02-…png. KOReader's own screensaver
"cycle images in order" shows the next one each time the Kindle sleeps (zero extra battery).

A `wallpaper` slide is a slot: the CleanYourKindle KOReader plugin puts the next anime wallpaper
from /mnt/us/cleanyourkindle/wallpapers/ into it each time the Kindle wakes.
"""
from __future__ import annotations

import datetime as dt
import re
import shutil
import tempfile
import tomllib
from pathlib import Path

from PIL import Image, ImageDraw

from . import dashboard, device
from . import firmware as fwm
from .device import Transport

DEVICE_DIR = "cleanyourkindle/slides"
TEMPLATE = dashboard.REPO_ROOT / "dashboard" / "slides.toml"
PRESETS = ("today", "agenda", "month", "todo", "collage", "wallpaper", "reading", "news", "custom")


def user_config() -> Path:
    return Path.home() / "Kindle" / "slides.toml"


def config_path(path: str | Path | None = None, *, default: Path | None = None) -> Path:
    """An explicit path as given; else `default` (~/Kindle/slides.toml), created from the
    template the first time."""
    if path:
        return Path(path).expanduser()
    p = default or user_config()
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(TEMPLATE, p)
        print(f"  created {p}: edit it to change your slides")
    return p


def load(path: Path) -> dict:
    try:
        with open(path, "rb") as f:
            cfg = tomllib.load(f)
    except FileNotFoundError:
        raise RuntimeError(f"slides file not found: {path}") from None
    except tomllib.TOMLDecodeError as e:
        raise RuntimeError(f"{path.name} is not valid TOML: {e}") from None
    slides = cfg.get("slide", [])
    if not slides:
        raise RuntimeError(f"{path.name} has no [[slide]] sections")
    for i, s in enumerate(slides, 1):
        kind = s.get("type", "custom" if "rows" in s else None)
        if kind not in PRESETS:
            raise RuntimeError(f"slide {i}: type must be one of {', '.join(PRESETS)} (got {kind!r})")
        s["type"] = kind
    return cfg


# --------------------------------------------------------------------- todo
def _todo_line(ln: str) -> str | None:
    """'x task' / '~task' / '[x] task' -> '~task' (done); '- task' / '[ ] task' -> 'task'."""
    ln = ln.strip()
    if not ln or ln.startswith("#"):
        return None
    m = re.match(r"^(?:-\s*)?\[(x| )\]\s*(.*)$", ln, re.I) or re.match(r"^(x\s+|~\s*)(.*)$", ln, re.I)
    if m:
        done = m.group(1).strip().lower() in ("x", "~")
        return ("~" if done else "") + m.group(2).strip()
    return ln.lstrip("-* ").strip() or None


def todo_items(shared: dict, slide: dict) -> list[str]:
    """Inline `todo = [...]`, or `todo_file` (one task per line; "x " or "~" = done, "#" = comment)."""
    lines = slide.get("todo", shared.get("todo")) or []
    src = slide.get("todo_file", shared.get("todo_file"))
    if src and Path(src).expanduser().exists():
        lines = Path(src).expanduser().read_text(encoding="utf-8").splitlines()
    return [t for t in map(_todo_line, lines) if t]


# ------------------------------------------------------------------ presets
def expand(slide: dict, shared: dict) -> dict:
    """Turn a slide entry into a dashboard config (rows of widgets)."""
    get = lambda k, d=None: slide.get(k, shared.get(k, d))  # noqa: E731
    ics, feeds_ = get("ics"), get("feeds")
    todo = {"type": "todo", "label": get("todo_label", "To do"), "items": todo_items(shared, slide)}
    header = {"type": "header", "name": get("name", "")}
    kind = slide["type"]
    base = {"name": get("name", ""), "margin": get("margin", 56), "gap": get("gap", 40)}
    if kind == "custom":
        return base | {k: v for k, v in slide.items() if k not in ("type", "title")}
    rows: list[dict] = {
        "today": [
            {"height": 0.85, "widgets": [header]},
            {"height": 1.6, "widgets": [{"type": "agenda", "ics": ics, "days": 2, "label": "Coming up"}]},
            {"height": 1.4, "divider": False, "widgets": [todo]},
        ],
        "agenda": [
            {"height": 0.85, "widgets": [header]},
            {"height": 3.2, "divider": False,
             "widgets": [{"type": "agenda", "ics": ics, "days": get("days", 7), "label": "This week",
                          "show_location": True}]},
        ],
        "month": [
            {"height": 1.5, "widgets": [{"type": "calendar", "first_weekday": get("first_weekday", 0)}]},
            {"height": 1.6, "divider": False,
             "widgets": [{"type": "agenda", "ics": ics, "days": get("days", 14), "label": "Upcoming"}]},
        ],
        "todo": [
            {"height": 0.85, "widgets": [header]},
            {"height": 3.2, "divider": False, "widgets": [todo]},
        ],
        "news": [
            {"height": 0.85, "widgets": [header]},
            {"height": 3.2, "divider": False,
             "widgets": [{"type": "news", "feeds": feeds_, "limit": get("limit", 8), "label": "Headlines"}]},
        ],
        "reading": [
            {"height": 1.4, "widgets": [{"type": "reading"}]},
            {"height": 1.2, "widgets": [{"type": "quote", **({"quotes": get("quotes")} if get("quotes") else {})}]},
            {"height": 0.6, "divider": False, "widgets": [{"type": "library"}]},
        ],
        "collage": [
            {"height": 1, "divider": False,
             "widgets": [{"type": "collage", "images": get("photos", []), "count": slide.get("count", 4),
                          "caption": slide.get("caption", "%A %-d %B"), "gap": slide.get("gap_px", 10)}]},
        ],
    }.get(kind, [])
    if kind == "collage":
        base |= {"margin": slide.get("margin", 0), "gap": 0}
    return base | {"rows": rows}


# ------------------------------------------------------------------- render
def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:30] or "slide"


def _placeholder(size, lines: list[str]) -> Image.Image:
    img = Image.new("L", size, 255)
    d = ImageDraw.Draw(img)
    s = size[0] / 1072
    y = int(size[1] * 0.4)
    for i, ln in enumerate(lines):
        fnt = dashboard.font("serif-bold" if i == 0 else "sans", int((44 if i == 0 else 26) * s))
        tw = d.textlength(ln, font=fnt)
        d.text(((size[0] - tw) / 2, y), ln, font=fnt, fill=0 if i == 0 else 85)
        y += int(fnt.size * 1.6)
    return img


def wallpaper_pool() -> list[Path]:
    """Wallpapers already converted for e-ink by `ckindle wallpapers`, plus ~/Kindle/Wallpapers."""
    pool = sorted((device.home() / "wallpapers").glob("*.png"))
    raw = Path.home() / "Kindle" / "Wallpapers"
    if raw.is_dir():
        pool += dashboard.collage_pool([str(raw)])
    return pool


def render_all(cfg: dict, model: str, *, now: dt.datetime | None = None, stats_db: Path | None = None,
               library: dict | None = None, pool: list[Path] | None = None) -> list[tuple[str, Image.Image]]:
    """[(file name, image)] in show order."""
    from . import wallpapers
    shared = cfg.get("shared", {})
    model = cfg.get("model", model)
    size = fwm.MODELS.get(model, fwm.MODELS["pw4"])[:2]
    now = now or dt.datetime.now()
    pool = wallpaper_pool() if pool is None else pool
    out: list[tuple[str, Image.Image]] = []
    wp_i = 0
    for i, slide in enumerate(cfg["slide"], 1):
        if slide.get("enabled", True) is False:
            continue
        n = len(out) + 1
        if slide["type"] == "wallpaper":
            if pool:
                src = pool[(now.toordinal() + wp_i) % len(pool)]
                wp_i += 1
                img = wallpapers.prepare(Image.open(src), size)
            else:
                img = _placeholder(size, ["Anime wallpaper", "On your computer run:",
                                          './ckindle wallpapers --search "one piece"'])
            out.append((f"{n:02d}-wallpaper.png", img.point(lambda v: round(v / 17) * 17)))
            continue
        dcfg = expand(slide, shared) | {"model": model}
        img = dashboard.render(dcfg, model, now=now, stats_db=stats_db, library=library)
        out.append((f"{n:02d}-{_slug(slide.get('title', slide['type']))}.png", img))
    if not out:
        raise RuntimeError("all slides are disabled")
    return out


def save(slides: list[tuple[str, Image.Image]], out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("[0-9][0-9]-*.png"):
        old.unlink()
    paths = []
    for name, img in slides:
        p = out_dir / name
        img.save(p, optimize=True)
        paths.append(p)
    return paths


def send(t: Transport, files: list[Path], set_sleep: bool = True) -> None:
    """Replace the slides on the Kindle and (by default) make them the sleep screen."""
    from . import wallpapers
    t.mkdir(DEVICE_DIR)
    keep = {f.name for f in files}
    for name in t.listdir(DEVICE_DIR):
        if name not in keep and name.endswith(".png"):
            t.remove(f"{DEVICE_DIR}/{name}")
    for f in files:
        t.put(f, f"{DEVICE_DIR}/{f.name}")
    if set_sleep:
        wallpapers.set_sleep_screen(t, "slides")


def device_data(t: Transport) -> tuple[Path | None, dict]:
    """KOReader's reading statistics and the library counts, read from the Kindle."""
    from . import books
    stats = Path(tempfile.mkdtemp()) / "stats.sqlite3"
    got = t.get("koreader/settings/statistics.sqlite3", stats)
    return (stats if got else None), books.library(t)


def run(t: Transport | None, model: str, *, config: str | None = None, out_dir: Path | None = None,
        stats_db: Path | None = None, library: dict | None = None, set_sleep: bool = True,
        default_config: Path | None = None) -> list[Path]:
    if t is not None and stats_db is None and library is None:
        stats_db, library = device_data(t)
    path = config_path(config, default=default_config)
    cfg = load(path)
    rendered = render_all(cfg, model, stats_db=stats_db, library=library)
    out_dir = out_dir or (device.home() / "slides")
    files = save(rendered, out_dir)
    print(f"  {len(files)} slide(s) from {path} -> {out_dir}")
    for f in files:
        print(f"    {f.name}")
    if t:
        send(t, files, set_sleep)
        print("  Sent. The Kindle shows the next slide each time it sleeps."
              if set_sleep else "  Sent (sleep screen left as you set it).")
    return files


def preview_sheet(files: list[Path], cols: int = 3) -> Image.Image:
    """All slides side by side, for checking on the computer."""
    ims = [Image.open(f) for f in files]
    w, h = ims[0].size
    s = 360 / w
    tw, th = int(w * s), int(h * s)
    rows = (len(ims) + cols - 1) // cols
    sheet = Image.new("L", (cols * tw + (cols + 1) * 16, rows * th + (rows + 1) * 16), 200)
    for i, im in enumerate(ims):
        r, c = divmod(i, cols)
        sheet.paste(im.resize((tw, th), Image.LANCZOS), (16 + c * (tw + 16), 16 + r * (th + 16)))
    return sheet
