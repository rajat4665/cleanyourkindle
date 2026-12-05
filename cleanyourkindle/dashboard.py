"""Customisable e-ink dashboard.

Layout lives in dashboard.toml: a list of rows, each a list of widgets with a
relative `weight`. Rendered on your computer as a 16-level greyscale PNG at the
Kindle's exact resolution, then pushed to /mnt/us/cleanyourkindle/dashboard.png
where the KUAL menu shows it and KOReader uses it as the sleep screen.

Widgets: header, calendar, weather, reading, library, todo, quote, text, image,
agenda (ICS calendars), news (RSS), collage (photo grid).
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import sqlite3
import tomllib
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
except ImportError as e:  # pragma: no cover
    raise SystemExit("The dashboard needs Pillow: pip install -r requirements.txt") from e

from . import firmware as fwm

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = REPO_ROOT / "dashboard" / "dashboard.toml"

INK, MID, SOFT, PAPER = 0, 85, 170, 255


# ------------------------------------------------------------------ fonts
def _font_paths() -> dict[str, list[str]]:
    return {
        "serif": ["/System/Library/Fonts/Supplemental/Georgia.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"],
        "serif-bold": ["/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
                       "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"],
        "sans": ["/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
        "sans-bold": ["/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                      "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    }


_cache: dict[tuple[str, int], ImageFont.ImageFont] = {}


def font(kind: str, size: int, custom: dict | None = None) -> ImageFont.ImageFont:
    key = (kind, size)
    if key not in _cache:
        cands = ([custom[kind]] if custom and kind in custom else []) + _font_paths().get(kind, [])
        for c in cands:
            if Path(c).exists():
                _cache[key] = ImageFont.truetype(c, size)
                break
        else:
            _cache[key] = ImageFont.load_default(size)
    return _cache[key]


# ---------------------------------------------------------------- context
@dataclass
class Ctx:
    cfg: dict
    now: dt.datetime
    scale: float
    fonts: dict
    stats_db: Path | None = None
    library: dict | None = None
    text: float = 1.0          # extra text scale (bigger on low-resolution screens)

    def px(self, v: float) -> int:
        return int(v * self.scale)

    def f(self, kind: str, size: float):
        return font(kind, max(9, int(size * self.scale * self.text)), self.fonts)


def wrap(draw: ImageDraw.ImageDraw, text: str, fnt, width: int, max_lines: int = 99) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split():
            trial = f"{cur} {word}".strip()
            if draw.textlength(trial, font=fnt) <= width:
                cur = trial
            else:
                if cur:
                    lines.append(cur)
                cur = word
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(".,; ") + "…"
    return lines


def title(d: ImageDraw.ImageDraw, ctx: Ctx, box, text: str) -> int:
    x, y, w, _ = box
    d.text((x, y), text.upper(), font=ctx.f("sans-bold", 20), fill=MID)
    d.line((x, y + ctx.px(32), x + w, y + ctx.px(32)), fill=SOFT, width=max(1, ctx.px(2)))
    return y + ctx.px(48)


# ---------------------------------------------------------------- widgets
def w_header(d, img, ctx: Ctx, box, opt):
    x, y, w, h = box
    name = opt.get("name") or ctx.cfg.get("name", "")
    hr = ctx.now.hour
    greet = "Good morning" if hr < 12 else "Good afternoon" if hr < 17 else "Good evening"
    d.text((x, y), ctx.now.strftime("%A"), font=ctx.f("serif-bold", 72), fill=INK)
    d.text((x, y + ctx.px(88)), ctx.now.strftime("%-d %B %Y"), font=ctx.f("serif", 36), fill=MID)
    sub = f"{greet}{', ' + name if name else ''}."
    d.text((x, y + ctx.px(140)), sub, font=ctx.f("sans", 26), fill=MID)
    stamp = f"updated {ctx.now:%H:%M}"
    sw = d.textlength(stamp, font=ctx.f("sans", 18))
    d.text((x + w - sw, y + ctx.px(8)), stamp, font=ctx.f("sans", 18), fill=SOFT)


def w_calendar(d, img, ctx: Ctx, box, opt):
    x, y, w, h = box
    y = title(d, ctx, box, ctx.now.strftime("%B"))
    first = opt.get("first_weekday", 0)
    cal = calendar.Calendar(first).monthdayscalendar(ctx.now.year, ctx.now.month)
    heads = [calendar.day_abbr[(first + i) % 7][:2] for i in range(7)]
    cw = w / 7
    rh = min(ctx.px(52), (box[1] + h - y) / (len(cal) + 1))
    fh, fd = ctx.f("sans-bold", 20), ctx.f("sans", 26)
    for i, hd in enumerate(heads):
        tw = d.textlength(hd, font=fh)
        d.text((x + cw * i + (cw - tw) / 2, y), hd, font=fh, fill=MID)
    for r, week in enumerate(cal, 1):
        for c, day in enumerate(week):
            if not day:
                continue
            s = str(day)
            cx, cy = x + cw * c + cw / 2, y + rh * r + rh / 2
            if day == ctx.now.day:
                rad = min(cw, rh) * 0.45
                d.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=INK)
            tw = d.textlength(s, font=fd)
            d.text((cx - tw / 2, cy - ctx.px(15)), s, font=fd,
                   fill=PAPER if day == ctx.now.day else INK)


WMO = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Fog",
       51: "Drizzle", 53: "Drizzle", 55: "Drizzle", 61: "Light rain", 63: "Rain", 65: "Heavy rain",
       71: "Light snow", 73: "Snow", 75: "Heavy snow", 80: "Showers", 81: "Showers",
       82: "Heavy showers", 95: "Thunderstorm", 96: "Thunderstorm", 99: "Thunderstorm"}


def fetch_weather(lat: float, lon: float, units: str) -> dict:
    q = urllib.parse.urlencode({
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 4,
        "current": "temperature_2m,weather_code,relative_humidity_2m,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min",
        "temperature_unit": "fahrenheit" if units == "imperial" else "celsius"})
    with urllib.request.urlopen(f"https://api.open-meteo.com/v1/forecast?{q}", timeout=15) as r:
        return json.load(r)


def w_weather(d, img, ctx: Ctx, box, opt):
    x, y, w, h = box
    y = title(d, ctx, box, opt.get("label", "Weather"))
    if "lat" not in opt or "lon" not in opt:
        d.text((x, y), "Set lat/lon in dashboard.toml", font=ctx.f("sans", 22), fill=MID)
        return
    try:
        data = opt.get("_data") or fetch_weather(opt["lat"], opt["lon"], opt.get("units", "metric"))
    except Exception as e:  # noqa: BLE001
        d.text((x, y), f"Weather unavailable ({type(e).__name__})", font=ctx.f("sans", 22), fill=MID)
        return
    cur, deg = data["current"], "°"
    d.text((x, y), f"{round(cur['temperature_2m'])}{deg}", font=ctx.f("serif-bold", 84), fill=INK)
    tx = x + d.textlength(f"{round(cur['temperature_2m'])}{deg}", font=ctx.f("serif-bold", 84)) + ctx.px(20)
    d.text((tx, y + ctx.px(14)), WMO.get(cur["weather_code"], "—"), font=ctx.f("sans-bold", 28), fill=INK)
    d.text((tx, y + ctx.px(52)), f"Humidity {cur['relative_humidity_2m']}%  ·  Wind "
           f"{round(cur['wind_speed_10m'])}", font=ctx.f("sans", 20), fill=MID)
    y += ctx.px(120)
    daily = data["daily"]
    n = min(4, len(daily["time"]))
    cw = w / n
    for i in range(n):
        day = dt.date.fromisoformat(daily["time"][i])
        lbl = "Today" if i == 0 else day.strftime("%a")
        cx = x + cw * i
        d.text((cx, y), lbl, font=ctx.f("sans-bold", 22), fill=INK)
        d.text((cx, y + ctx.px(32)), WMO.get(daily["weather_code"][i], "—"), font=ctx.f("sans", 18), fill=MID)
        d.text((cx, y + ctx.px(58)), f"{round(daily['temperature_2m_max'][i])}° / "
               f"{round(daily['temperature_2m_min'][i])}°", font=ctx.f("sans", 22), fill=INK)


def reading_stats(db: Path | None) -> dict:
    """Read KOReader's statistics.sqlite3 (pulled from the Kindle)."""
    out = {"current": None, "today_min": 0, "week_min": 0, "streak": 0}
    if not db or not db.exists():
        return out
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        row = con.execute("""
            SELECT b.title, b.authors, b.pages, MAX(p.start_time), MAX(p.page)
            FROM book b JOIN page_stat_data p ON p.id_book = b.id
            GROUP BY b.id ORDER BY MAX(p.start_time) DESC LIMIT 1""").fetchone()
        if row:
            t, a, pages, _, page = row
            out["current"] = {"title": t, "author": a or "",
                              "pct": min(100, round(100 * (page or 0) / pages)) if pages else 0}
        today = dt.datetime.combine(dt.date.today(), dt.time()).timestamp()
        week = today - 6 * 86400
        for key, since in (("today_min", today), ("week_min", week)):
            s = con.execute("SELECT COALESCE(SUM(duration),0) FROM page_stat_data WHERE start_time>=?",
                            (since,)).fetchone()[0]
            out[key] = round(s / 60)
        days = {r[0] for r in con.execute(
            "SELECT DISTINCT date(start_time,'unixepoch','localtime') FROM page_stat_data")}
        d0 = dt.date.today()
        if d0.isoformat() not in days:  # not read yet today: the streak still counts to yesterday
            d0 -= dt.timedelta(days=1)
        while d0.isoformat() in days:
            out["streak"] += 1
            d0 -= dt.timedelta(days=1)
    except sqlite3.Error:
        pass
    finally:
        con.close()
    return out


def w_reading(d, img, ctx: Ctx, box, opt):
    x, y, w, h = box
    y = title(d, ctx, box, opt.get("label", "Reading"))
    st = opt.get("_data") or reading_stats(ctx.stats_db)
    cur = st.get("current")
    if cur:
        for ln in wrap(d, cur["title"], ctx.f("serif-bold", 34), w, 2):
            d.text((x, y), ln, font=ctx.f("serif-bold", 34), fill=INK)
            y += ctx.px(42)
        if cur["author"]:
            d.text((x, y), cur["author"], font=ctx.f("serif", 24), fill=MID)
            y += ctx.px(38)
        bh = ctx.px(16)
        d.rounded_rectangle((x, y, x + w, y + bh), radius=bh // 2, outline=INK, width=max(1, ctx.px(2)))
        d.rounded_rectangle((x, y, x + max(bh, w * cur["pct"] / 100), y + bh), radius=bh // 2, fill=INK)
        y += bh + ctx.px(10)
        d.text((x, y), f"{cur['pct']}% read", font=ctx.f("sans", 20), fill=MID)
        y += ctx.px(40)
    else:
        d.text((x, y), "Open a book in KOReader to see progress here.", font=ctx.f("sans", 22), fill=MID)
        y += ctx.px(44)
    stats = [("today", f"{st['today_min']}m"), ("this week", f"{st['week_min'] // 60}h {st['week_min'] % 60}m"),
             ("streak", f"{st['streak']}d")]
    cw = w / 3
    for i, (lbl, val) in enumerate(stats):
        d.text((x + cw * i, y), val, font=ctx.f("sans-bold", 34), fill=INK)
        d.text((x + cw * i, y + ctx.px(44)), lbl, font=ctx.f("sans", 18), fill=MID)


def w_library(d, img, ctx: Ctx, box, opt):
    x, y, w, h = box
    y = title(d, ctx, box, opt.get("label", "Library"))
    lib = opt.get("_data") or ctx.library or {}
    items = [(k, lib.get(k, 0)) for k in ("books", "manga", "comics")]
    cw = w / len(items)
    for i, (k, v) in enumerate(items):
        d.text((x + cw * i, y), str(v), font=ctx.f("sans-bold", 44), fill=INK)
        d.text((x + cw * i, y + ctx.px(58)), k, font=ctx.f("sans", 20), fill=MID)


def w_todo(d, img, ctx: Ctx, box, opt):
    x, y, w, h = box
    y = title(d, ctx, box, opt.get("label", "To do"))
    fnt, s = ctx.f("sans", 26), ctx.px(22)
    for item in opt.get("items", []):
        done = item.startswith("~")
        text = item.lstrip("~ ")
        d.rectangle((x, y + ctx.px(4), x + s, y + ctx.px(4) + s), outline=INK, width=max(1, ctx.px(2)))
        if done:
            d.line((x + ctx.px(4), y + ctx.px(16), x + ctx.px(10), y + ctx.px(22), x + ctx.px(19), y + ctx.px(8)),
                   fill=INK, width=max(2, ctx.px(3)))
        for ln in wrap(d, text, fnt, w - s - ctx.px(16), 2):
            d.text((x + s + ctx.px(16), y), ln, font=fnt, fill=MID if done else INK)
            y += ctx.px(36)
        y += ctx.px(6)
        if y > box[1] + h - ctx.px(36):
            break


def w_quote(d, img, ctx: Ctx, box, opt):
    x, y, w, h = box
    quotes = opt.get("quotes") or [["A reader lives a thousand lives before he dies.", "George R. R. Martin"]]
    q, who = quotes[ctx.now.toordinal() % len(quotes)]
    fnt = ctx.f("serif", 32)
    d.text((x, y - ctx.px(10)), "“", font=ctx.f("serif-bold", 80), fill=SOFT)
    y += ctx.px(50)
    for ln in wrap(d, q, fnt, w, 5):
        d.text((x, y), ln, font=fnt, fill=INK)
        y += ctx.px(44)
    d.text((x, y + ctx.px(6)), f"— {who}", font=ctx.f("sans", 22), fill=MID)


def w_text(d, img, ctx: Ctx, box, opt):
    x, y, w, h = box
    if opt.get("label"):
        y = title(d, ctx, box, opt["label"])
    fnt = ctx.f(opt.get("font", "serif"), opt.get("size", 28))
    for ln in wrap(d, opt.get("text", ""), fnt, w):
        d.text((x, y), ln, font=fnt, fill=INK)
        y += int(fnt.size * 1.35)


def w_image(d, img, ctx: Ctx, box, opt):
    x, y, w, h = box
    p = Path(opt.get("path", "")).expanduser()
    if not p.exists():
        d.text((x, y), f"image not found: {p.name}", font=ctx.f("sans", 20), fill=MID)
        return
    pic = ImageOps.contain(Image.open(p).convert("L"), (int(w), int(h)))
    img.paste(pic, (int(x + (w - pic.width) / 2), int(y + (h - pic.height) / 2)))


def _unavailable(d, ctx: Ctx, xy, what: str, e: Exception):
    d.text(xy, f"{what} unavailable ({type(e).__name__})", font=ctx.f("sans", 22), fill=MID)


def _day_label(day: dt.date, today: dt.date) -> str:
    if day == today:
        return "Today"
    if day == today + dt.timedelta(days=1):
        return "Tomorrow"
    return day.strftime("%A %-d %b")


def w_agenda(d, img, ctx: Ctx, box, opt):
    """Upcoming events from Google/Apple/Outlook calendars (ICS links or files)."""
    from . import feeds
    x, y, w, h = box
    y = title(d, ctx, box, opt.get("label", "Agenda"))
    bottom = box[1] + h
    try:
        evs = opt.get("_data")
        if evs is None:
            if not opt.get("ics"):
                d.text((x, y), "Add your calendar's ICS link as  ics = \"…\"", font=ctx.f("sans", 22), fill=MID)
                return
            start = dt.datetime.combine(ctx.now.date(), dt.time())
            evs = feeds.events(opt["ics"], start, opt.get("days", 7))
    except Exception as e:  # noqa: BLE001
        _unavailable(d, ctx, (x, y), "Calendar", e)
        return
    today = ctx.now.date()
    evs = [e for e in evs if e.end > ctx.now or (e.all_day and e.start.date() >= today)]
    if not evs:
        d.text((x, y), opt.get("empty", "Nothing planned. Enjoy your book."), font=ctx.f("serif", 28), fill=MID)
        return
    f_day, f_time, f_ev, f_loc = (ctx.f("sans-bold", 22), ctx.f("sans", 22),
                                  ctx.f("serif", 28), ctx.f("sans", 18))
    tcol = ctx.px(110)
    last_day = None
    for e in evs:
        day = max(e.start.date(), today)
        need = ctx.px(40) + (ctx.px(46) if day != last_day else 0)
        if y + need > bottom:
            more = len(evs) - evs.index(e)
            d.text((x, y), f"+ {more} more", font=f_time, fill=MID)
            break
        if day != last_day:
            if last_day is not None:
                y += ctx.px(8)
            d.text((x, y), _day_label(day, today).upper(), font=f_day, fill=MID)
            y += ctx.px(36)
            last_day = day
        when = "all day" if e.all_day else e.start.strftime("%H:%M")
        d.text((x, y + ctx.px(5)), when, font=f_time, fill=MID)
        line = wrap(d, e.title, f_ev, w - tcol, 1)[0]
        d.text((x + tcol, y), line, font=f_ev, fill=INK)
        y += ctx.px(40)
        if e.location and opt.get("show_location", False) and y + ctx.px(28) <= bottom:
            d.text((x + tcol, y - ctx.px(4)), wrap(d, e.location, f_loc, w - tcol, 1)[0], font=f_loc, fill=MID)
            y += ctx.px(26)


def w_news(d, img, ctx: Ctx, box, opt):
    """Headlines from RSS/Atom feeds."""
    from . import feeds
    x, y, w, h = box
    y = title(d, ctx, box, opt.get("label", "News"))
    bottom = box[1] + h
    try:
        items = opt.get("_data")
        if items is None:
            if not opt.get("feeds"):
                d.text((x, y), "Add RSS links as  feeds = [\"…\"]", font=ctx.f("sans", 22), fill=MID)
                return
            items = feeds.headlines(opt["feeds"], opt.get("limit", 8))
    except Exception as e:  # noqa: BLE001
        _unavailable(d, ctx, (x, y), "News", e)
        return
    f_t, f_s = ctx.f("serif", 28), ctx.f("sans", 18)
    for it in items:
        lines = wrap(d, it.title, f_t, w - ctx.px(24), 2)
        need = len(lines) * ctx.px(38) + ctx.px(34)
        if y + need > bottom:
            break
        d.ellipse((x, y + ctx.px(14), x + ctx.px(9), y + ctx.px(23)), fill=INK)
        for ln in lines:
            d.text((x + ctx.px(24), y), ln, font=f_t, fill=INK)
            y += ctx.px(38)
        if it.source and opt.get("show_source", True):
            d.text((x + ctx.px(24), y), it.source, font=f_s, fill=MID)
        y += ctx.px(34)


COLLAGE_IMG = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}


def _collage_cells(n: int, x: int, y: int, w: int, h: int, gap: int) -> list[tuple[int, int, int, int]]:
    """Cell boxes for n photos: 1 full, 2 stacked, 3 = big + two, 4 = 2x2, 5 = 2 + 3, 6 = 2x3."""
    def row(yy, hh, k):
        cw = (w - gap * (k - 1)) / k
        return [(int(x + i * (cw + gap)), int(yy), int(cw), int(hh)) for i in range(k)]
    if n <= 1:
        return [(x, y, w, h)]
    layouts = {2: [1, 1], 3: [1, 2], 4: [2, 2], 5: [2, 3], 6: [2, 2, 2]}
    rows = layouts.get(n, [2, 2, 2])
    weights = [1.4 if (n == 3 and i == 0) else 1 for i in range(len(rows))]
    avail = h - gap * (len(rows) - 1)
    out, yy = [], y
    for k, wt in zip(rows, weights):
        hh = avail * wt / sum(weights)
        out += row(yy, hh, k)
        yy += hh + gap
    return out


def collage_pool(sources: list[str] | str) -> list[Path]:
    if isinstance(sources, str):
        sources = [sources]
    pool: list[Path] = []
    for s in sources:
        p = Path(s).expanduser()
        if p.is_dir():
            pool += sorted(f for f in p.rglob("*") if f.suffix.lower() in COLLAGE_IMG
                           and not f.name.startswith("."))
        elif p.suffix.lower() in COLLAGE_IMG and p.exists():
            pool.append(p)
    return pool


def w_collage(d, img, ctx: Ctx, box, opt):
    """A grid of 1-6 photos picked from files/folders; a different pick each day (or each render)."""
    import random
    x, y, w, h = box
    pool = collage_pool(opt.get("images", []))
    if not pool:
        d.text((x, y), "Add photos as  images = [\"~/Pictures/Kindle\"]", font=ctx.f("sans", 22), fill=MID)
        return
    n = max(1, min(6, int(opt.get("count", 4)), len(pool)))
    seed = opt.get("seed", "daily")
    rng = random.Random(ctx.now.date().toordinal() if seed == "daily" else
                        None if seed == "random" else seed)
    picks = rng.sample(pool, n)
    gap = ctx.px(opt.get("gap", 12))
    for (cx, cy, cw, ch), p in zip(_collage_cells(n, x, y, w, h, gap), picks):
        try:
            pic = ImageOps.exif_transpose(Image.open(p)).convert("L")
        except Exception:  # noqa: BLE001  (one broken photo must not blank the slide)
            d.rectangle((cx, cy, cx + cw, cy + ch), outline=SOFT, width=max(1, ctx.px(2)))
            continue
        pic = ImageOps.autocontrast(ImageOps.fit(pic, (max(1, cw), max(1, ch)), Image.LANCZOS,
                                                 centering=(0.5, 0.4)), cutoff=1)
        img.paste(pic, (cx, cy))
    if opt.get("caption"):
        cap = ctx.now.strftime(opt["caption"]) if "%" in opt["caption"] else opt["caption"]
        fnt = ctx.f("serif-bold", opt.get("caption_size", 40))
        tw = d.textlength(cap, font=fnt)
        pad = ctx.px(18)
        bx0, by1 = x + pad, y + h - pad
        d.rectangle((bx0, by1 - fnt.size - 2 * pad, bx0 + tw + 2 * pad, by1), fill=PAPER)
        d.text((bx0 + pad, by1 - fnt.size - pad * 1.3), cap, font=fnt, fill=INK)


WIDGETS = {"header": w_header, "calendar": w_calendar, "weather": w_weather, "reading": w_reading,
           "library": w_library, "todo": w_todo, "quote": w_quote, "text": w_text, "image": w_image,
           "agenda": w_agenda, "news": w_news, "collage": w_collage}


# ----------------------------------------------------------------- render
def load_config(path: Path | None) -> dict:
    p = Path(path) if path else DEFAULT_CONFIG
    try:
        with open(p, "rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        raise RuntimeError(f"dashboard layout not found: {p}") from None
    except tomllib.TOMLDecodeError as e:
        raise RuntimeError(f"{p.name} is not valid TOML: {e}") from None


def render(cfg: dict, model: str = "pw4", *, now: dt.datetime | None = None,
           stats_db: Path | None = None, library: dict | None = None) -> Image.Image:
    W, H, _ = fwm.MODELS.get(cfg.get("model", model), fwm.MODELS["pw4"])
    if cfg.get("landscape"):
        W, H = H, W
    scale = W / 1072
    # 600x800 (167 ppi) panels: same layout, text 20% larger so small labels stay readable.
    text = cfg.get("text_size", 1.2 if min(W, H) <= 600 else 1.0)
    ctx = Ctx(cfg, now or dt.datetime.now(), scale, cfg.get("fonts", {}), stats_db, library, text)
    img = Image.new("L", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    margin, gap = ctx.px(cfg.get("margin", 56)), ctx.px(cfg.get("gap", 40))
    rows = cfg.get("rows", [])
    total = sum(r.get("height", 1) for r in rows) or 1
    avail = H - 2 * margin - gap * (len(rows) - 1)
    y = margin
    for r_i, row in enumerate(rows):
        rh = avail * row.get("height", 1) / total
        widgets = row.get("widgets", [])
        wtot = sum(w.get("weight", 1) for w in widgets) or 1
        wavail = W - 2 * margin - gap * (len(widgets) - 1)
        x = margin
        for wd in widgets:
            ww = wavail * wd.get("weight", 1) / wtot
            fn = WIDGETS.get(wd.get("type", ""))
            if fn:
                fn(d, img, ctx, (int(x), int(y), int(ww), int(rh)), wd)
            else:
                d.text((x, y), f"unknown widget: {wd.get('type')}", font=ctx.f("sans", 20), fill=MID)
            x += ww + gap
        y += rh + gap
        if row.get("divider", True) and r_i < len(rows) - 1:
            d.line((margin, y - gap / 2, W - margin, y - gap / 2), fill=SOFT, width=max(1, ctx.px(2)))
    # Quantise to the 16 grey levels the panel shows, so the PNG looks the same on the device.
    img = img.point(lambda v: round(v / 17) * 17)
    if cfg.get("landscape"):
        img = img.rotate(90, expand=True)
    return img
